"""The row that a form or a serializer has found by the id the client sent: product = form.cleaned_data["product"].

    row_of_checked(model, node, file)   ModelInfo of form.cleaned_data["product"], serializer.validated_data.get("product"), validated_data.pop("product") and of a
                                        name that holds one of them; None when the class of the form or its field is not certain

The type of the value is the table of the field: queryset= of a ModelChoiceField or a PrimaryKeyRelatedField, else the link of Meta.model. It is a row somebody else
may be reading at this moment, as one the view has read itself."""
from raccode.model import base
from raccode.syntax import ast

CHECKED = {"cleaned_data", "validated_data"}
READS_KEY = {"get", "pop"}
ONE_ROW_FIELDS = {"ModelChoiceField", "PrimaryKeyRelatedField", "SlugRelatedField", "HyperlinkedRelatedField"}
REST_SERIALIZER = "rest_framework.serializers.BaseSerializer"
GIVES_VALUES = {"create", "update", "save", "validate"}   # methods of a serializer that get the checked values as a parameter
GIVEN_CLASS = {"get_form": "form_class", "get_serializer": "serializer_class"}   # what self.get_form() of a view makes
GETS_FORM = {"form_valid": "form_class", "perform_create": "serializer_class", "perform_update": "serializer_class"}
NAMES_FOLLOWED = 3


def row_of_checked(model, node, file, steps=NAMES_FOLLOWED):
    if isinstance(node, ast.Name):
        values = bound_values(model, node, file) if steps else []
        rows = [row_of_checked(model, value, file, steps - 1) for value in values]
        return rows[0] if rows and all(row is not None and row is rows[0] for row in rows) else None
    key, values = key_and_values(node)
    info = class_of_values(model, values, file, steps) if key else None
    return row_of_field(model, info, key) if info is not None else None


def key_and_values(node):
    """("product", the node of form.cleaned_data) of form.cleaned_data["product"]"""
    if isinstance(node, ast.Subscript):
        key, values = node.slice, node.value
    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in READS_KEY and node.args:
        key, values = node.args[0], node.func.value
    else:
        return None, None
    text = base.constant_value(key)
    return (text, values) if isinstance(text, str) else (None, None)


def bound_values(model, name, file, kind="assign"):
    """What the name may hold; [] for a parameter and for a name that is filled in another way than by an assignment (or by a loop, kind="for")."""
    from raccode.row_access import row_access   # it reads the index of all rows, which most files never need
    found = row_access().bindings(name, file)
    return [item.value for item in found] if found and all(item.kind == kind and item.value is not None and not item.path for item in found) else []


def class_of_values(model, node, file, steps):
    """ClassInfo of the form or the serializer whose checked values the node is."""
    if isinstance(node, ast.Attribute):
        return class_of_holder(model, node.value, file) if node.attr in CHECKED else None
    if isinstance(node, ast.Call):   # cleaned_data = super().clean()
        around = model.enclosing_class(node, file)
        return around if around is not None and ast.unparse(node.func) in ("super().clean", "super().validate") else None
    if not isinstance(node, ast.Name) or not steps:
        return None
    function = model.enclosing_function(node, file)
    if function is not None and function.cls is not None and function.name.rpartition(".")[2] in GIVES_VALUES and [
            item.name for item in function.parameters if item.name not in ("self", "instance")][:1] == [node.id]:
        return function.cls if model.is_subclass(function.cls, REST_SERIALIZER) else None
    found = {class_of_values(model, value, file, steps - 1) for value in bound_values(model, node, file)} \
        or {class_of_parts(model, value, file, steps) for value in bound_values(model, node, file, "for")}
    return found.pop() if len(found) == 1 else None


def class_of_parts(model, node, file, steps):
    """ClassInfo of the nested serializer, for item in validated_data["items"]: the field is items = ItemSerializer(many=True)."""
    if isinstance(node, ast.Name):
        found = {class_of_parts(model, value, file, steps - 1) for value in bound_values(model, node, file)} if steps else set()
        return found.pop() if len(found) == 1 else None
    key, values = key_and_values(node)
    around = class_of_values(model, values, file, steps) if key else None
    field = field_of(model, around, key) if around is not None else None
    if field is None or base.constant_value(base.keyword_value(field.value, "many")) is not True:
        return None
    definition = model.resolve(field.value.func, field.file or around.file)
    nested = model.class_info(definition) if definition is not None else None
    return nested if nested is not None and model.is_subclass(nested, REST_SERIALIZER) else None


def class_of_holder(model, node, file):
    """ClassInfo of form in form.cleaned_data: the class itself, the class that was called, or the one the view names."""
    function = model.enclosing_function(node, file)
    if isinstance(node, ast.Name) and function is not None and function.cls is not None:
        if node.id == "self":
            return function.cls
        name = GETS_FORM.get(function.name.rpartition(".")[2])
        if name and [item.name for item in function.parameters if item.name != "self"][:1] == [node.id]:
            return class_of_view(model, function.cls, name)
        made = {ast.unparse(value.func) if isinstance(value, ast.Call) else "" for value in bound_values(model, node, file)}
        name = GIVEN_CLASS.get(made.pop().rpartition("self.")[2]) if len(made) == 1 else None
        if name:
            return class_of_view(model, function.cls, name)
    found = model.type_of(node, file)
    return model.class_info(found) if found is not None and found.kind == "instance" else None


def class_of_view(model, view, name):
    attribute = view.attributes.get(name)
    if hasattr(view.methods.get("get_" + name), "node") or attribute is None or attribute.value is None:
        return None   # the view chooses among several
    definition = model.resolve(attribute.value, attribute.file or view.file)
    return model.class_info(definition) if definition is not None else None


def field_of(model, info, key):
    """The declared field that fills the key: the one with source="key", else the one of this name. None when no field or more than one does."""
    found = []
    for name, declared in info.attributes.items():
        call = declared.value
        if isinstance(call, ast.Call) and base.constant_value(base.keyword_value(call, "read_only")) is not True:
            source = base.keyword_value(call, "source")
            if (base.constant_value(source) if source is not None else name) == key:
                found.append(declared)
    return found[0] if len(found) == 1 else None


def row_of_field(model, info, key):
    declared = field_of(model, info, key)
    if declared is not None:
        call = declared.value
        if base.last_part(base.dotted_text(call.func) or "") not in ONE_ROW_FIELDS or base.keyword_value(call, "many") is not None:
            return None
        rows = base.keyword_value(call, "queryset") or (call.args[0] if call.args else None)
        found = model.type_of(rows, declared.file or info.file) if rows is not None else None
        return model.django.model(found) if found is not None and found.kind in ("queryset", "manager") else None
    if key in info.attributes:
        return None
    meta = model.django.meta_class(info)
    named = meta.attributes.get("model") if meta is not None else None
    table = model.django.model_named(named.value, named.file) if named is not None and named.value is not None else None
    relation = table.relations.get(key) if table is not None else None
    return model.django.model(relation.target) if relation is not None and relation.forward and not relation.many and relation.target else None
