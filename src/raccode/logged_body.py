"""What the project knows about the body of a request that a log call prints whole.

    body_proof(function_node, file, origin, names)
        "private"   a key of the body is a password, a token, a key, or tells about a person: the code reads it, or a form or a serializer takes it
        "unknown"   the project does not show such a key: often the body of a webhook
    origin: "request.data"; names: the local names that hold the same body."""
import ast
import re

from raccode.model import base
from raccode.secret_names import is_log_secret_name
from raccode.serializer_input import possible_fields
from raccode.shared import node_in_model, project_model
from raccode.syntax import called_name

FORM_CLASS = "django.forms.BaseForm"
READING_CALLS = {"get", "pop", "getlist", "setdefault"}
# the head of a request always carries the session or the key of the one who asks
PRIVATE_PARTS = {"headers", "META"}
PERSONAL_NAME = re.compile(r"(?:^|_)(?:e_?mail(?:_address)?|phone(?:_number)?|mobile(?:_number)?|(?:first|last|full|family|given)_?name|surname"
                           r"|birth_?(?:date|day)|date_of_birth|(?:home|street|billing|shipping|postal)_address|postal_code|passport(?:_number)?"
                           r"|iban|card_number|ssn)$")


def is_private_name(name):
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name)   # SecretKey, firstName
    return is_log_secret_name(words, bare_token=True) or bool(PERSONAL_NAME.search(words.lower().replace("-", "_")))


def body_proof(function_node, file, origin, names):
    if origin.rsplit(".", 1)[-1] in PRIVATE_PARTS:
        return "private"
    keys, takers = set(), []
    for node in ast.walk(function_node):
        if isinstance(node, ast.Subscript) and is_body(node.value, origin, names):
            keys.add(base.constant_value(node.slice))
        elif isinstance(node, ast.Call):
            if called_name(node) in READING_CALLS and node.args and isinstance(node.func, ast.Attribute) and is_body(node.func.value, origin, names):
                keys.add(base.constant_value(node.args[0]))
            elif any(is_body(value, origin, names) for value in node.args[:1] + [word.value for word in node.keywords if word.arg == "data"]):
                taker = fields_of_taker(node, file)
                if taker is not False:
                    takers.append(taker)
    fields = set().union(*[taker for taker in takers if taker])
    if any(isinstance(name, str) and is_private_name(name) for name in keys | fields):
        return "private"
    return "unknown"


def is_body(node, origin, names):
    return isinstance(node, ast.Name) and node.id in names or isinstance(node, ast.Attribute) and base.dotted_text(node) == origin


def fields_of_taker(call, file):
    """Names of the fields of the form or serializer the call makes; None: they are not known; False: it makes neither."""
    model, own = project_model(), node_in_model(call, file)
    if own is None or not model.django.used:
        return False
    definition = model.resolve(own.func, file)
    info = model.class_info(definition) if definition is not None and definition.kind == "class" else None
    if info is None and called_name(call) == "get_serializer":
        cls = model.enclosing_class(own, file)
        view = model.django.view(cls) if cls is not None else None
        info = model.class_info(view.serializer) if view is not None and view.serializer else None
        if info is None:
            return None
    if info is None:
        return False
    if model.django.serializer(info) is not None:
        return possible_fields(info.node, info.file)
    return fields_of_form(info) if model.is_subclass(info, FORM_CLASS) else False


def fields_of_form(info):
    model = project_model()
    if info.unknown_base:
        return None
    found = {name for name, attribute in info.attributes.items() if isinstance(attribute.value, ast.Call) and called_name(attribute.value).endswith("Field")}
    meta = next((meta for meta in (model.django.meta_class(item) for item in info.mro if hasattr(item, "own_attributes")) if meta is not None), None)
    if meta is None or "model" not in meta.attributes:
        return found
    listed = meta.attributes.get("fields")
    names = model.django.texts(listed.value, listed.file) if listed is not None else None
    if names is None:   # "__all__" or only exclude: every field of the model
        definition = model.resolve(meta.attributes["model"].value, meta.attributes["model"].file)
        table = model.django.model(definition.name) if definition is not None else None
        if table is None or table.unknown_base:
            return None
        names = [*table.fields, *table.relations]
    return found | set(names)
