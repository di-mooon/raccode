"""What becomes of the data a client sent: possible_fields(class_node, file), is_checked_by_class(call, file)."""
import ast

from raccode.model import base
from raccode.shared import project_model


def possible_fields(class_node, file, seen=()):
    """Every name the data of the serializer may have, also when get_fields() changes the list, with those of the serializers nested in it;
    None when it is not known."""
    model = project_model()
    serializer = serializer_at(class_node, file)
    if serializer is None or serializer.cls.name in seen:
        return None if serializer is None else set()
    written = [item for item in serializer.cls.mro if hasattr(item, "own_attributes")]
    found = serializer.fields
    if found is None:
        table = model.django.model(serializer.model) if serializer.model else None
        if table is None or table.unknown_base or serializer.cls.unknown_base:
            return None
        found = set(table.fields) | set(table.relations) | {name for item in written for name in item.own_attributes} | {
            node.value for item in written for node in ast.walk(item.node) if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.isidentifier()}
    found = set(found) | {   # self.fields["api_key"] = CharField() in __init__
        base.constant_value(node.slice) for item in written for node in ast.walk(item.node) if isinstance(node, ast.Subscript)
        and isinstance(node.ctx, ast.Store) and base.dotted_text(node.value) == "self.fields" and isinstance(base.constant_value(node.slice), str)}
    for name, attribute in ((name, item.own_attributes[name]) for item in written for name in item.own_attributes):
        inner = nested_serializer(attribute.value, attribute.file or serializer.cls.file) if name in found else None
        if inner is not None:
            below = possible_fields(inner.cls.node, inner.cls.file, (*seen, serializer.cls.name))
            if below is None:
                return None
            found |= below
    return found


def serializer_at(node, file):
    """The class of the model at the place of a class node of another parse of the same file."""
    model = project_model()
    info = model.function_at(node, file) if model.django.used else None
    return model.django.serializer(info) if info is not None else None


def nested_serializer(value, file):
    """account = AccountSerializer(many=True)"""
    model = project_model()
    definition = model.resolve(value.func, file) if isinstance(value, ast.Call) else None
    info = model.class_info(definition) if definition is not None and definition.kind == "class" else None
    return model.django.serializer(info) if info is not None else None


def is_checked_by_class(call, file):
    """LoginRequest(**request.data) where LoginRequest is a pydantic model: it checks every value and drops or refuses a name it has no field for."""
    model = project_model()
    made = model.type_of(call, file)
    info = model.class_of_definition(made.definition) if made is not None and made.kind != "function" else None
    return info is not None and model.is_subclass(info, "pydantic.BaseModel") and not any(
        "allow" in ast.unparse(node) for item in info.mro if hasattr(item, "own_attributes") for node in item.node.body
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and "model_config" in ast.unparse(node) or isinstance(node, ast.ClassDef) and node.name == "Config")
