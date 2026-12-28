"""Links a client sets by the id of a row that nobody checks: the project keeps the table of that row to its users everywhere else.

    serializer_links(class_node, file)   [Link]: relations in Meta.fields and related fields with an open queryset that take the id of any row
    form_links(class_node, file)         [Link]: the same for a ModelForm, and ModelChoiceField(queryset=Shop.objects.all()) of any form
    written_link(node, file)             Link or None: orders.update(shop_id=request.data["shop"]), order.shop_id = request.data["shop"]

Link(field, table, place, model, node): table is the short name of the model, place is "file:line" of code that shows the rows of the table to its users only, node is where to report it,
declared: the field is written out in the serializer. searched: the form only reads the address, so nothing is linked: its choices show the rows.
A table that everybody reads and few people edit is no secret: a link to its rows gives nothing away.
The permission of the view does not answer the question: it looks at the row of the address, not at the ids in the body."""
import ast
import collections

from raccode import guards
from raccode.link_checks import (
    belongs_to_people, checks_link, gives_own_keys, locks_field, narrowed_by_call, narrows_fields, view_checks_link,
)
from raccode.model import base
from raccode.model.reach import references
from raccode.access_doubts import body_doubts, is_read, link_doubts, only_staff_comes, shown_to_all, view_doubts, way_doubts
from raccode.addresses import rights_read
from raccode.row_access import NOT_KNOWN, row_access
from raccode.serializer_ways import STORING_CALLS, serializer_input
from raccode.shared import files_with
from raccode.syntax import called_name

Link = collections.namedtuple("Link", "field table place model node declared searched doubts", defaults=(False, False, ()))
FORM = "django.forms.BaseForm"
CHOICE_FIELDS = {"ModelChoiceField", "ModelMultipleChoiceField"}
BODY_PARTS = {"data", "POST", "body", "cleaned_data", "validated_data", "initial_data", "GET", "query_params"}
RELATED_FIELD = "rest_framework.relations.RelatedField"
RELATED_FIELDS = {"PrimaryKeyRelatedField", "SlugRelatedField", "HyperlinkedRelatedField"}
FORM_MACHINERY = {"cleaned_data", "fields", "base_fields", "data", "files", "initial", "errors", "add_error", "prefix", "is_bound", "has_error"}
FORM_PARTS = {"fields", "base_fields", "cleaned_data"}
VALUE_STEPS = 4


def serializer_links(class_node, file):
    inputs = serializer_input()
    serializer = inputs.serializer_at(class_node, file)
    ways = [way for way in inputs.ways(serializer) if not way.staff and stores_data(way, serializer)] if serializer is not None and serializer.model else []
    fields = inputs.open_fields(serializer) if ways else {}
    found = []
    for name, field in fields.items():
        stored = (field.source or name).split(".")[0]
        link = open_relation(serializer.model, stored) if not field.declared and serializer.model else declared_link(field, serializer.cls.file)
        link = link or link_to_own_rows(serializer, field, stored, ways)
        names = {name, stored}
        if link is None or checks_link(serializer, names) or checked_beside(serializer, names, link[2]):
            continue
        locked = locks_field(serializer, names)
        opened = [way for way in ways if not (in_permissions(way, names) or locked and way.action in ("update", "partial_update") or inputs.set_by_server(
            serializer, way, names) or view_checks_link(way, names) or gives_own_keys(way, names))]
        if opened:
            place, home = (field.node, field.file) if field.declared else field_place(serializer.meta, name)
            found.append(Link(name, *link, place if (home or file) == file else class_node, field.declared,
                              doubts=tuple(shown_to_all(link[2]) + link_doubts(serializer.cls, names) + min((way_doubts(way, serializer, names) for way in opened), key=len))))   # it may stand in a base class of another file
    return found if found and any(is_of_user(serializer.model, way.view) for way in ways) else []   # asked last: it looks through the project


def link_to_own_rows(serializer, field, stored, ways):
    """parent of a tag in the view of tags: the view shows the client his own tags only, so a parent out of all tags is one it hides from him."""
    access = row_access()
    table = access.model.django.model(serializer.model) if serializer.model else None
    view = next((way.view for way in ways if way.view is not None and way.view.cls is not None and access.table_of(way.view) is table
                 and access.narrowed_view(way.view.cls)), None) if table is not None and belongs_to_people(table) else None
    if view is None:
        return None
    if field.declared:
        queryset = base.keyword_value(field.node, "queryset") if called_name(field.node) in RELATED_FIELDS else None
        read = next((found for found in (access.read_at(item, field.file or serializer.cls.file) for item in ast.walk(queryset)) if found is not None),
                    None) if queryset is not None else None
        same = read is not None and read.model is table and "none" not in {step for step, _ in access.steps(read)} and not access.guard(read)
    else:
        relation = table.relations.get(stored)
        same = relation is not None and relation.forward and relation.kind != "generic" and relation.target == table.name and not access.manager_asks(table)
    return (table.cls.short_name, "{}:{}, {}".format(view.cls.file, view.cls.line, access.narrowed_view(view.cls)), table.name) if same else None


def declared_link(field, file):
    """shop = PrimaryKeyRelatedField(queryset=Shop.objects.all()), also of a class the project made from it."""
    info = row_access().model.lookup(field.class_name) if field.declared and field.class_name else None
    if info is None or not (called_name(field.node) in RELATED_FIELDS or row_access().model.is_subclass(info, RELATED_FIELD)):
        return None
    cls = row_access().model.class_info(info)
    narrowed = cls.methods.get("get_queryset") if cls is not None else None   # class OwnField(PrimaryKeyRelatedField): get_queryset() asks self.context["request"].user
    return None if hasattr(narrowed, "node") and row_access().asks_somewhere(narrowed) else open_queryset(base.keyword_value(field.node, "queryset"), field.file or file)


def open_queryset(queryset, file):
    """(name of the table, place, model) when the choices are all rows of a table the project keeps to its users."""
    access = row_access()
    read = next((found for found in (access.read_at(item, file) for item in ast.walk(queryset)) if found is not None), None) if queryset is not None else None
    if read is None or "none" in {step for step, _ in access.steps(read)} or access.is_user_model(read.model.name) or access.guard(read):
        return None
    place = (access.private(read.model) or access.first_owner(read.model)) if belongs_to_people(read.model) else ""
    return (read.model.cls.short_name, place, read.model.name) if place else None


def stores_data(way, serializer):
    """Shop(**serializer.data): the ids of the many-to-many fields are lost there; save() and validated_data keep them."""
    if way.function is None:
        return True
    model = row_access().model
    for node in ast.walk(way.function.node):
        if isinstance(node, ast.Attribute) and node.attr == "validated_data":
            return True
        if isinstance(node, ast.Attribute) and node.attr == "save":
            kind = model.type_of(node.value, way.function.file)
            if kind is None or kind.kind != "instance" or kind.name == serializer.name:
                return True
    return False


def is_of_user(model_name, view):
    """The row that gets the link is a row of a user as well. A row of settings for everybody is written by those who see all."""
    access, inputs = row_access(), serializer_input()
    table = access.model.django.model(model_name) if model_name else None
    if not model_name:
        return True   # a plain serializer: the id names the row to work with
    if table is not None and (access.private(table, changes=True) or access.practice(model_name).named or any(
            inputs.written_as_author(model_name, name) or inputs.holds_requester(model_name, name) for name in table.relations if inputs.leads_to_user(table, name))):
        return True
    if view is None or view.cls is None:
        return False
    method = view.cls.methods.get("get_queryset")
    kept = method is not None and access.narrows_by_itself(method) or access.filter_backend(view.cls) or access.class_guard(view.cls)
    return bool(kept) and kept != NOT_KNOWN


def open_relation(model_name, field):
    """(name of the table, place, model) when the relation leads to a table the project keeps to its users; None for others.
    A link to a user is another question: whose is the object. A GenericRelation is the other side of a link: nobody can send it."""
    access = row_access()
    table = access.model.django.model(model_name)
    relation = table.relations.get(field) if table is not None else None
    target = access.model.django.model(relation.target) if relation is not None and relation.forward and relation.kind != "generic" and relation.target else None
    if target is None or access.is_user_model(relation.target) or access.manager_asks(target):
        return None
    place = (access.private(target) or access.first_owner(target)) if belongs_to_people(target) else ""
    return (target.cls.short_name, place, target.name) if place else None


def field_place(meta, name):
    """(node, file) of the text of the field in Meta.fields, or of Meta.fields."""
    attribute = next((meta.attributes[key] for key in ("fields", "exclude") if key in meta.attributes), None)
    value = attribute.value if attribute is not None else meta.node
    return next((item for item in ast.walk(value) if isinstance(item, ast.Constant) and item.value == name), value), attribute.file if attribute is not None else meta.file


def in_permissions(way, names):
    """A permission class of the view names the field of the body: request.data["project"], or a table {"project": Project} of its own."""
    return any(text in names and action in ("", way.action) for text, action in rights_read(way.view))


def checked_beside(serializer, names, table):
    """class ShopAccess: model = Shop; ... check_related("region", Region, data): the class that answers for the rows of this serializer asks
    whether the user may use the row of the field."""
    model = row_access().model
    own, target = (serializer.model or "").rsplit(".", 1)[-1], table.rsplit(".", 1)[-1]
    for name in names:
        for file in files_with(target, "*.py"):
            if base.is_test_path(file) or name not in model.source(file) or own not in model.source(file):
                continue
            for call in base.all_nodes(model.tree(file) or ast.Module([], [])):
                if not isinstance(call, ast.Call) or len(call.args) < 2 or not any(base.constant_value(item) == name for item in call.args) or not any(
                        (base.dotted_text(item) or "").rsplit(".", 1)[-1] == target for item in call.args):
                    continue
                around = model.enclosing_class(call, file)
                if around is not None and any(isinstance(item, ast.Name) and item.id == own for value in around.own_attributes.values() if value.value is not None
                                              for item in ast.walk(value.value)) and any(row_access().asks_somewhere(target) for target in model.resolve_call(call, file)[:2]):
                    return True
    return False


# ---- forms ----

def form_links(class_node, file):
    access = row_access()
    info = access.model.function_at(class_node, file)
    if info is None or not access.model.django.used or not access.model.is_subclass(info, FORM):
        return []
    meta = next((item for item in ast.walk(class_node) if isinstance(item, ast.ClassDef) and item.name == "Meta"), None)
    calls = {name: attribute.value for name, attribute in info.own_attributes.items() if isinstance(attribute.value, ast.Call) and is_choice_field(attribute.value, file)}
    if not calls and meta is None or any(narrows_fields(method) for method in info.methods.values()):
        return []
    asked = [item for item in form_users(info, set()) if not guards.asks_a_right(access.model, item[0])]

    def stays_open(name):
        return any(still_open(form, info, name) and not any(looked_at(part, name) or narrowed_by_call(part) for part in parts) for _, parts, form, _ in asked)

    doubts = tuple(min((view_doubts(place if isinstance(place.node, ast.ClassDef) else place.cls, None if isinstance(place.node, ast.ClassDef) else place) + [
        text for part in parts for text in body_doubts(part)] for place, parts, _, _ in asked), key=len, default=()))
    links = {}
    if meta is not None and asked:
        links.update(meta_links(info, access.model.function_at(meta, file), stays_open, class_node))
    for name, call in calls.items():
        link = open_queryset(base.keyword_value(call, "queryset") or (call.args[0] if call.args else None), file) if stays_open(name) else None
        if link is not None:
            links[name] = Link(name, *link, call, searched=all(item[3] for item in asked))
    return [link._replace(doubts=tuple(shown_to_all(link.model) + link_doubts(info, {link.field}) + (
        [] if is_read(info, link.field) else ["nobody reads the field after the form is checked"])) + doubts) for link in links.values()]


def is_choice_field(call, file):
    """ModelChoiceField(...), or a class made from it: AjaxModelChoiceField(queryset=...)."""
    if called_name(call) in CHOICE_FIELDS:
        return True
    model = row_access().model
    definition = model.resolve(call.func, file) if base.keyword_value(call, "queryset") is not None else None
    info = model.class_info(definition) if definition is not None and definition.kind == "class" else None
    return info is not None and any((name if isinstance(name, str) else name.name).rsplit(".", 1)[-1] in CHOICE_FIELDS for name in info.mro)


def still_open(form, info, name):
    """The form the view takes may be a subclass: it can leave the field out, or narrow it."""
    if form_mentions(form, name) or form is not info and any(narrows_fields(method) for method in form.methods.values()):
        return False
    meta = next((meta for meta in (row_access().model.django.meta_class(item) for item in form.mro if hasattr(item, "own_attributes")) if meta is not None), None)
    listed = meta.attributes.get("fields") if meta is not None else None
    names = base.string_elements(listed.value) if listed is not None and listed.value is not None else None
    return name in info.attributes and name in form.attributes or names is None or name in names


def meta_links(info, meta, wanted, class_node):
    model = row_access().model
    named = meta.attributes.get("model") if meta is not None else None
    table = model.django.model(model.resolved_name(base.dotted_text(named.value) or "", named.file)) if named is not None and named.value is not None else None
    listed = meta.attributes.get("fields") if table is not None else None
    names = base.string_elements(listed.value) if listed is not None and listed.value is not None else None
    if names is None and listed is not None and base.constant_value(listed.value) == "__all__":
        names = [name for name, relation in table.relations.items() if relation.forward]
    found = {}
    for name in names or ():
        link = open_relation(table.name, name) if name not in info.attributes and wanted(name) else None
        if link is not None:
            place, home = field_place(meta, name)
            found[name] = Link(name, *link, place if home == info.file else class_node)
    return found if found and is_of_user(table.name, None) else {}   # asked last: it looks through the project


def form_mentions(info, name):
    """self.fields["shop"].queryset = ..., clean_shop(), data["shop"] looked at in clean()."""
    return any(hasattr(method, "node") and (method.node.name == "clean_" + name and looks_at_own_data(method) or method.node.name != "clean_" + name and any(
        is_part(node, name, FORM_PARTS) for node in ast.walk(method.node))) for method in info.methods.values())


def looks_at_own_data(method):
    """clean_device() that asks self.user or compares with self.instance; one that only looks at the row itself lets every row of others pass."""
    return row_access().asks_somewhere(method) or any(
        isinstance(node, ast.Attribute) and getattr(node.value, "id", "") == "self" and node.attr not in FORM_MACHINERY for node in ast.walk(method.node))


def is_part(node, name, parts):
    return isinstance(node, ast.Subscript) and base.constant_value(node.slice) == name and isinstance(node.value, ast.Attribute) and node.value.attr in parts


def looked_at(function, name):
    """The code that uses the form sets form.fields["shop"].queryset, or compares form.cleaned_data["shop"]."""
    for node in ast.walk(function.node):
        if is_part(node, name, {"fields", "base_fields"}):
            return True
        test = node if isinstance(node, ast.Compare) else node.test if isinstance(node, (ast.If, ast.IfExp, ast.Assert)) else None
        if test is not None and any(is_part(part, name, FORM_PARTS) for part in ast.walk(test)):
            return True
    return False


def form_users(info, seen):
    """[(function or view class, [its functions], the form or its subclass)] that give the form the body of a request and are open to others than the staff.
    A form made inside another form gets values that the outer one has checked."""
    access = row_access()
    model, found = access.model, []
    if info in seen:
        return found
    seen.add(info)
    for file, node, around in references(model, info):
        if base.is_test_path(file) or not around:
            continue
        cls, function, child = model.enclosing_class(node, file), model.enclosing_function(node, file), subclass_of_it(model, file, node, around)
        if isinstance(around[0], ast.Call) and around[0].func is node:
            if function is not None and (around[0].args or base.keyword_value(around[0], "data") is not None) and not (
                    function.cls is not None and model.is_subclass(function.cls, FORM)) and not guards.staff_only(model, function) and not only_staff_comes(function):
                found.append((function, [function], info, reads_address(around[0])))
        elif child is not None:
            found += form_users(child, seen)
        elif cls is not None and function is None and isinstance(around[0], ast.Assign) and model.django.view(cls) is not None and not guards.class_is_staff(model, cls):
            names, methods = {target.id for target in around[0].targets if isinstance(target, ast.Name)}, with_overridden(cls)
            made = [node for method in methods for node in base.own_nodes(method.node) if isinstance(node, ast.Call) and base.dotted_text(node.func) in {
                "self." + name for name in names}]
            found.append((cls, methods, info, bool(made) and all(map(reads_address, made))))
    return found


def reads_address(call):
    """ShopFilter(request.GET): the form of a search."""
    data = call.args[0] if call.args else base.keyword_value(call, "data")
    return data is not None and any(isinstance(part, ast.Attribute) and part.attr in ("GET", "query_params") for part in ast.walk(data)) and not any(
        isinstance(part, ast.Attribute) and part.attr == "POST" for part in ast.walk(data))


def with_overridden(cls):
    """The methods of a view, and the ones below them that super().post() runs."""
    found = []
    for method in cls.methods.values():
        while hasattr(method, "node"):
            found.append(method)
            below = method.cls.mro[1:] if method.cls is not None and any(
                isinstance(node, ast.Call) and called_name(node) == "super" for node in base.own_nodes(method.node)) else ()
            method = next((item.own_methods[method.name] for item in below if hasattr(item, "own_methods") and method.name in item.own_methods), None)
    return found


def subclass_of_it(model, file, node, around):
    """class ShopForm(BaseShopForm) at the name of the base: the name itself still stands outside of the new class."""
    return model.class_info(around[0], file) if around and isinstance(around[0], ast.ClassDef) and node in around[0].bases else None


# ---- ids written as they came ----

def written_link(node, file):
    names = [word.arg for word in node.keywords] if isinstance(node, ast.Call) \
        else [target.attr for target in node.targets if isinstance(target, ast.Attribute)] if isinstance(node, ast.Assign) else []
    if not any(name and name.endswith("_id") for name in names):
        return None
    access = row_access()
    own = access.own_node(node, file)
    function = access.model.enclosing_function(own, file) if own is not None and access.model.django.used else None
    if function is None:
        return None
    for table, name, value in written_ids(own, file):
        link = open_relation(table.name, name[:-3]) if name.endswith("_id") and from_body(value, file) else None
        if link is None or guards.staff_only(access.model, function):
            continue
        texts = {base.dotted_text(value) or ast.unparse(value)} | other_names(function, value)
        key = last_key(value)
        if access.checked_in(function, texts) or used_elsewhere(function, own, texts) or key and files_with("def validate_{}(".format(key), "*.py") or not (
                row_is_kept(own, file) or is_of_user(table.name, None)):
            continue
        return Link(name, *link, node, doubts=tuple(shown_to_all(link[2]) + view_doubts(function.cls, function) + body_doubts(function)))
    return None


def row_is_kept(node, file):
    """orders.update(...), order.shop_id = ...: the order was read for the one who asks."""
    access = row_access()
    start = node.func if isinstance(node, ast.Call) else node.targets[0].value if isinstance(node.targets[0], ast.Attribute) else None
    values = [item.value for item in access.bindings(start, file) if item.value is not None] if isinstance(start, ast.Name) else [start]
    reads = [read for value in values if value is not None for read in (access.read_at(part, file) for part in ast.walk(value)) if read is not None]
    return any(access.guard(read) not in ("", NOT_KNOWN, "staff only") for read in reads)


def written_ids(node, file):
    """[(table, name, value)] a call or an assignment stores."""
    access, inputs = row_access(), serializer_input()
    made = access.model_named(node.func, file) if isinstance(node, ast.Call) else None
    if made is not None:   # Order(owner=request.user, shop_id=request.data["shop"])
        return [(made, word.arg, word.value) for word in node.keywords if word.arg]
    if isinstance(node, ast.Call) and called_name(node) in STORING_CALLS:
        read = access.read_at(node, file) or inputs.chained_read(node, file)
        table = read.model if read is not None else None
        if table is None and isinstance(node.func, ast.Attribute):
            kind = access.model.type_of(node.func.value, file)
            rows = kind.params[0] if kind is not None and kind.kind in ("queryset", "manager") and kind.params else None
            table = access.model.django.model(rows.name) if rows is not None and rows.name else None
        return [(table, word.arg, word.value) for word in node.keywords if word.arg] if table is not None else []
    if isinstance(node, ast.Assign):
        found = []
        for target in node.targets:
            if isinstance(target, ast.Attribute) and target.attr.endswith("_id"):
                kind = access.model.type_of(target.value, file)
                table = access.model.django.model(kind.name) if kind is not None and kind.kind == "instance" and kind.name else None
                if table is not None:
                    found.append((table, target.attr, node.value))
        return found
    return []


def from_body(value, file, steps=0):
    """The value is a part of the body, taken as it came: request.data["shop"], serializer.validated_data.get("shop"), a name for one."""
    access = row_access()
    if isinstance(value, ast.Name) and steps < VALUE_STEPS:
        found = [item.value for item in access.bindings(value, file)]
        return bool(found) and all(item is not None and from_body(item, file, steps + 1) for item in found)
    if isinstance(value, ast.Call) and called_name(value) in ("get", "int", "str", "UUID", "pop", "loads"):
        inner = value.func.value if isinstance(value.func, ast.Attribute) and called_name(value) in ("get", "pop") else value.args[0] if value.args else None
        return inner is not None and from_body(inner, file, steps)
    if isinstance(value, ast.Subscript):
        return from_body(value.value, file, steps)
    return isinstance(value, ast.Attribute) and value.attr in BODY_PARTS and access.from_client(value, file) is True


def last_key(value):
    """"shop" of request.data["shop"]."""
    if isinstance(value, ast.Subscript):
        return base.constant_value(value.slice)
    return base.constant_value(value.args[0]) if isinstance(value, ast.Call) and value.args else None


def other_names(function, value):
    """shop = request.data.get("shop"); check(shop); Order(shop_id=request.data.get("shop", None)): the same part of the body."""
    wanted, found = body_part(value), set()
    for node in base.own_nodes(function.node) if wanted is not None else ():
        if isinstance(node, ast.expr) and body_part(node) == wanted:
            found.add(ast.unparse(node))
        elif isinstance(node, ast.Assign) and body_part(node.value) == wanted:
            found |= {target.id for target in node.targets if isinstance(target, ast.Name)}
    return found


def body_part(node):
    """("request.data", "shop") of request.data["shop"] and request.data.get("shop", None)."""
    holder = node.value if isinstance(node, ast.Subscript) else node.func.value if isinstance(node, ast.Call) and called_name(node) in (
        "get", "pop") and isinstance(node.func, ast.Attribute) else None
    text, key = base.dotted_text(holder) if holder is not None else None, last_key(node) if holder is not None else None
    return (text, key) if text and key is not None else None


def used_elsewhere(function, node, texts):
    """The function reads or checks something else by the same value."""
    inside = set(ast.walk(node))
    for item in base.own_nodes(function.node):
        if isinstance(item, (ast.Call, ast.Compare)) and item not in inside and node not in ast.walk(item):
            for part in ast.walk(item):
                if isinstance(part, ast.expr) and part is not item and (base.dotted_text(part) or "") in texts or isinstance(part, (ast.Subscript, ast.Call)) \
                        and part is not item and ast.unparse(part) in texts:
                    return True
    return False
