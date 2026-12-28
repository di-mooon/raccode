"""Where a thing of the project is used. Part of the project model (model/api.py).

serializer_uses(model, serializer)       every place that uses a DRF serializer: for one object or for many, with which rows and which
                                         relations of them loaded"""
import ast
import re

from raccode.model.base import (
    FUNCTION_NODES, ExternalClass, Record, dotted_text, is_test_path, keyword_value, last_part,
)
from raccode.model.loading import Place, _Loader, loading, serializers_of_view, view_loading
from raccode.model.reach import answers, found_by_name, named_by_text, references
from raccode.model.taken import copied_classes, taken_serializers

SERIALIZER = "rest_framework.serializers.BaseSerializer"
MODEL_SERIALIZER = "rest_framework.serializers.ModelSerializer"
MANY_ACTIONS = {"list"}
SAME_CLASS = re.compile(r"(?:\btype\(self\)|\bself\.__class__|\bcls)\(")   # one more object of the class, inside the class
PARENT_CLASS = re.compile(r"\bparent\.__class__|\btype\([\w.]*\bparent\)")
SCHEMA_LIBRARIES = ("drf_spectacular.", "drf_yasg.")
OWN_NAMES = re.compile(r"\b(?:globals|locals|vars)\(\)(?:\[|\.get\()")   # globals()[name + "Serializer"]
VIEW_ACTIONS = ("list", "create", "retrieve", "update", "partial_update")   # destroy() answers without a serializer


# ---------- serializers ----------
class SerializerUse(Record):
    """how: call, view (serializer_class or get_serializer_class of a view), nested (a field of another serializer: parent).
    many: True, False or None: not known. rows: node of what is serialized. loading: Loading of these rows (model/loading.py), None: not known.
    sure: False when get_serializer_class() may give another class there. serializer: name of the class that is used: this one or one below it."""
    __slots__ = ("how", "many", "rows", "loading", "view", "action", "parent", "field", "function", "file", "line", "node", "sure", "serializer")


class SerializerUses(Record):
    """complete: False when the class also goes where the model cannot follow it (a dictionary, an argument of a function)."""
    __slots__ = ("uses", "complete")


def serializer_uses(model, serializer):
    """SerializerUses of a serializer class (name, ClassInfo or SerializerInfo); None when it is not a serializer."""
    info = getattr(serializer, "cls", None) or model.class_info(serializer)
    if info is None or not model.is_subclass(info, SERIALIZER):
        return None
    kept = model.__dict__.setdefault("_facts", {}).setdefault("serializer uses", {})
    if info.key not in kept:
        found = kept[info.key] = _serializer_uses(model, info)
        for item in model.subclasses(info):   # fields and methods of the class work for the classes below it
            if not is_test_path(item.file) and item.key != info.key:
                below = _serializer_uses(model, item)
                found.uses += below.uses
                found.complete = found.complete and below.complete
    return kept[info.key]


def _serializer_uses(model, info):
    uses, complete = [], not (named_by_text(model, info.name) or found_by_name(model, info) or _is_listed(model, info) or _is_registered(model, info)
                              or OWN_NAMES.search(model.source(info.file)))
    copied = copied_classes(model)
    complete = complete and None not in copied and info.name not in copied
    for file, node, parents in references(model, info):
        if is_test_path(file):
            continue
        found = _use_at(model, info, file, node, parents)
        if found is None:
            complete = False
        elif found is not True:
            uses.append(found)
    views, sure = _uses_of_views(model, info)
    uses += views
    own_rows = _has_own_list(model, info)
    for use in uses:
        use.serializer = info.name
        use.sure = use.sure is not False
        if own_rows and use.many is not False:
            use.loading = None
    return SerializerUses(uses=uses, complete=complete and sure and not SAME_CLASS.search(_text_of_class(model, info)) and not _has_field_of_itself(model, info))


def _has_field_of_itself(model, info):
    """A field of the class makes the serializer it stands in once more: self.parent.parent.__class__(value, many=True)."""
    for cls in (item for item in info.mro if not isinstance(item, ExternalClass)):
        for attribute in cls.own_attributes.values():
            made = attribute.value.func if isinstance(attribute.value, ast.Call) else None
            field = model.class_info(model.resolve(made, attribute.file)) if made is not None and dotted_text(made) else None
            if field is not None and PARENT_CLASS.search(_text_of_class(model, field)):
                return True
    return False


def _is_registered(model, info):
    """A decorator of the class or __init_subclass__() may put it into a table: @register."""
    if any("__init_subclass__" in item.own_methods for item in info.mro if not isinstance(item, ExternalClass)):
        return True
    names = [model.resolve(node.func if isinstance(node, ast.Call) else node, info.file) for node in info.node.decorator_list]
    return any(item is None or not item.external or not item.name.startswith(SCHEMA_LIBRARIES + ("typing.",)) for item in names)


def _is_listed(model, info):
    """Code goes through the subclasses of a class above this one: ModelSerializer.__subclasses__()."""
    kept = model.__dict__.setdefault("_facts", {})
    if "listed classes" not in kept:
        names = set()
        for site in model.calls_named("__subclasses__", tests=False):
            if not is_test_path(site.file) and isinstance(site.node.func, ast.Attribute):
                names.add(_walked(model, site.node.args[0] if site.node.args else site.node.func.value, site.file))   # type.__subclasses__(Base)
        kept["listed classes"] = names
    names = kept["listed classes"]
    return any(item.name in names or None in names and not item.name.startswith("builtins.") and _is_a_value(model, item) for item in info.mro)


def _walked(model, node, file):
    """Name of the class whose subclasses are asked for, None when it is not written there: what a parameter or a variable gets has too many ways."""
    if dotted_text(node) in ("cls", "self.__class__"):
        function = model.enclosing_function(node, file)
        first = function.parameters[0].name if function is not None and function.cls is not None and not function.is_static and function.parameters else None
        return function.cls.name if first == dotted_text(node).split(".")[0] else None
    found = model.resolve(node, file) if dotted_text(node) else None
    return found.name if found is not None and found.kind == "class" else None


def _is_a_value(model, info):
    """The class is given to a function or kept somewhere: a function that walks the subclasses of its argument may get it."""
    kept = model.__dict__.setdefault("_facts", {}).setdefault("classes as values", {})
    if info.name not in kept:
        kept[info.name] = named_by_text(model, info.name) or any(_is_given(model, node, parents, file) for file, node, parents in references(model, info) if not is_test_path(file))
    return kept[info.name]


def _is_given(model, node, parents, file):
    """The place hands the class on. It does not where the class is a base, is called, is asked for an attribute, stands in an annotation or in a comparison."""
    child = node
    for step, parent in enumerate(parents):
        if isinstance(parent, (ast.ClassDef, ast.arg)) or isinstance(parent, FUNCTION_NODES) and parent.returns is child or isinstance(parent, ast.AnnAssign) and parent.annotation is child:
            return False
        if not step and (isinstance(parent, (ast.Attribute, ast.Compare, ast.Expr)) or isinstance(parent, ast.Call) and parent.func is node or isinstance(parent, ast.keyword) and parent.arg == "metaclass"):
            return False
        if not isinstance(parent, (ast.Subscript, ast.Tuple, ast.List, ast.BinOp)):   # an annotation: list[Base], Base | None
            break
        child = parent
    return not _describes(model, node, parents, file)


def _has_own_list(model, info):
    """The class makes the list of rows itself: Meta.list_serializer_class or many_init() of the project may load relations."""
    meta = model.django.meta_class(info)
    return hasattr(info.methods.get("many_init"), "node") or meta is not None and "list_serializer_class" in meta.attributes


def _many_of(call):
    """many=True of a call: True, False or None: not known."""
    many = keyword_value(call, "many")
    if many is None:
        return None if any(word.arg is None for word in call.keywords) else False
    return bool(many.value) if isinstance(many, ast.Constant) else None


def _use_at(model, info, file, node, parents):
    """SerializerUse, True for a place that serializes nothing, None for one the model cannot follow."""
    parent = parents[0] if parents else None
    if isinstance(parent, ast.Attribute):   # LineSerializer.Meta; LineSerializer.many_init(rows); a path made of the names of the class
        if parent.attr in ("__module__", "__name__", "__qualname__"):
            return None
        return True if len(parents) < 2 or not isinstance(parents[1], ast.Call) or parents[1].func is not parent else None
    if isinstance(parent, ast.ClassDef):   # a subclass
        return True
    around, function = model.enclosing_class(node, file), model.enclosing_function(node, file)
    called = isinstance(parent, ast.Call) and parent.func is node
    if _describes(model, node, parents[1:] if called else parents, file):
        return True
    if called:
        child = isinstance(parents[1], ast.keyword) and parents[1].arg == "child"   # ListField(child=LineSerializer())
        if around is not None and function is None and model.may_be_subclass(around, SERIALIZER):
            statement = next((item for item in parents if isinstance(item, (ast.Assign, ast.AnnAssign))), None)
            target = statement.targets[0] if isinstance(statement, ast.Assign) else getattr(statement, "target", None)
            return SerializerUse(how="nested", many=True if child else _many_of(parent), parent=around, field=target.id if isinstance(target, ast.Name) else None,
                                 function=None, file=file, line=parent.lineno, node=parent)
        rows = parent.args[0] if parent.args else keyword_value(parent, "instance")
        return SerializerUse(how="call", many=True if child else _many_of(parent), rows=rows, loading=loading(model, rows, file) if rows is not None else None, function=function,
                             file=file, line=parent.lineno, node=parent)
    if isinstance(parent, (ast.Assign, ast.AnnAssign)) and function is None and around is not None:   # serializer_class = X, read by _uses_of_views()
        targets = parent.targets if isinstance(parent, ast.Assign) else [parent.target]
        if any(dotted_text(target) == "serializer_class" for target in targets) and _is_view(model, around):
            return True
    if isinstance(parent, ast.keyword) and parent.arg == "serializer_class" and len(parents) > 1 and isinstance(parents[1], ast.Call):
        definition = model.resolve(parents[1].func, file) if dotted_text(parents[1].func) else None
        return True if definition is not None and definition.name == "rest_framework.decorators.action" else None
    if function is not None and function.name == "get_serializer_class" and function.cls is not None and _is_view(model, function.cls):
        return True
    return None


def _is_view(model, cls):
    return model.is_subclass(cls, "rest_framework.generics.GenericAPIView")


def _describes(model, node, parents, file):
    """isinstance(x, LineSerializer), extend_schema(responses={200: LineSerializer(many=True)}): the class serializes nothing there."""
    child = node
    for parent in parents:
        if isinstance(parent, ast.Call) and parent.func is not child:
            definition = model.resolve(parent.func, file) if dotted_text(parent.func) else None
            name = definition.name if definition is not None else ""
            if name.startswith(SCHEMA_LIBRARIES):
                return True
            return last_part(name) in ("isinstance", "issubclass", "super") and name.startswith("builtins.") and child in parent.args
        if isinstance(parent, ast.stmt):
            return False
        child = parent
    return False


def _uses_of_views(model, info):
    uses, sure = [], True
    for view in model.django.views.values() if model.django.used else ():
        if view.cls is None or is_test_path(view.file) or not _is_view(model, view.cls) \
                or not any(info.short_name in model.source(item.file) for item in view.cls.mro if not isinstance(item, ExternalClass)):
            continue   # a view that has the class under another name counts: the import spells it
        actions, by_action = view.actions or {}, {}
        for action in [name for name in VIEW_ACTIONS if name in actions] + [name for name in actions if name not in VIEW_ACTIONS and actions[name] is not None] or [None]:
            given = _own_serializer(model, actions.get(action))
            names = serializers_of_view(model, view, action) if given is None else given
            by_action[action] = names
            if action is not None and not answers(model, view, action):
                by_action[action] = set()
                continue
            if names is None:
                sure = sure and info.short_name not in _text_of_class(model, view.cls)
            elif info.name in names:
                own = action is not None and hasattr(actions.get(action), "node") and not isinstance(view.cls.find(action)[0], ExternalClass)
                own = own or hasattr(view.cls.methods.get("get_serializer"), "node")
                only = len(names) == 1
                uses.append(SerializerUse(how="view", many=_many_of_action(model, view, action) if only else None, view=view, action=action, function=actions.get(action),
                                          loading=None if own else view_loading(model, view, action), file=view.file, line=view.line, sure=only))
        found, followed = _calls_in_view(model, info, view, by_action)
        uses += found
        sure = sure and followed
        if any(names and info.name in names for names in by_action.values()):
            taken = [(cls, file, call) for cls, file, call in taken_serializers(model) if cls is None or cls.key in {item.key for item in view.cls.mro if not isinstance(item, ExternalClass)}
                     or model.is_subclass(cls, view.cls.name)]
            sure = sure and all(call is not None for _cls, _file, call in taken)
            uses += [_use_outside(model, view, file, call) for _cls, file, call in taken if call is not None]
    unique = {}
    for use in uses:
        unique.setdefault((use.how, use.view.name, use.action, use.file, use.line), use)
    return list(unique.values()), sure


def _use_outside(model, view, file, call):
    """Other code makes the serializer of the view: view_class.serializer_class(rows, many=True)."""
    rows = call.args[0] if call.args else keyword_value(call, "instance")
    return SerializerUse(how="call", many=_many_of(call), rows=rows, loading=loading(model, rows, file) if rows is not None else None, view=view, action=None,
                         function=model.enclosing_function(call, file), file=file, line=call.lineno, node=call, sure=False)


def _own_serializer(model, method):
    """{name} of @action(detail=True, serializer_class=LineSerializer); None: the action has no own one; an empty set: not known."""
    for node in method.node.decorator_list if method is not None and hasattr(method, "node") else ():
        given = keyword_value(node, "serializer_class") if isinstance(node, ast.Call) else None
        if given is not None:
            definition = model.resolve(given, method.file) if dotted_text(given) else None
            return {definition.name} if definition is not None else set()
    return None


def _many_of_action(model, view, action):
    if action is None:
        if view.cls.unknown_base or hasattr(view.cls.methods.get("get_serializer"), "node"):
            return None
        if not model.is_subclass(view.cls, "rest_framework.mixins.ListModelMixin"):   # RetrieveAPIView: one object, unless its own code does more
            return None if any(hasattr(method, "node") and "serializer" in ast.unparse(method.node) for method in view.cls.methods.values()) else False
        if any(hasattr(view.cls.methods.get(name), "node") for name in ("list", "get", "dispatch")):   # its calls are seen on their own
            return None
        others = ("CreateModelMixin", "RetrieveModelMixin", "UpdateModelMixin")
        return None if any(model.is_subclass(view.cls, "rest_framework.mixins." + name) for name in others) else True
    owner, _method = view.cls.find(action)
    if hasattr(view.cls.methods.get("get_serializer"), "node"):   # it may add many=True
        return None
    if action not in VIEW_ACTIONS or owner is not None and not isinstance(owner, ExternalClass):
        return None   # what a method of the project does is seen by its calls
    return action in MANY_ACTIONS


def _calls_in_view(model, info, view, by_action):
    """(uses, True when no other code takes the serializer of the view): self.get_serializer(rows, many=True), self.serializer_class(rows),
    self.get_serializer_class()(rows) in the methods of a view."""
    uses, own, followed = [], view.cls.methods.get("get_serializer"), True
    every = set().union(*(names for names in by_action.values() if names))
    for method in view.cls.methods.values():
        action = method.name if method.name in by_action else None
        names = by_action[action] if action is not None else every
        if info.name not in (names or ()):
            continue
        followed = followed and not _gives_serializer_away(model, method)
        for node in ast.walk(method.node):
            if not isinstance(node, ast.Call):
                continue
            text = ast.unparse(node.func)
            if text not in ("self.get_serializer", "self.serializer_class", "self.get_serializer_class()"):
                continue
            rows = node.args[0] if node.args else keyword_value(node, "instance")
            place = Place(cls=view.cls, owner=method.cls, function=method, action=action)
            uses.append(SerializerUse(how="call", many=None if own is not None and hasattr(own, "node") and text == "self.get_serializer" else _many_of(node), rows=rows,
                                      loading=_Loader(model).of(rows, method.file, place, 0) if rows is not None else None, view=view, action=method.name,
                                      function=method, file=method.file, line=node.lineno, node=node, sure=len(names) == 1))
    return uses, followed


def _gives_serializer_away(model, method):
    """make = self.get_serializer; kind = self.get_serializer_class(); render(self): the calls are somewhere else."""
    kept = model.__dict__.setdefault("_facts", {}).setdefault("serializers given away", {})
    if method.key not in kept:   # many views share the methods of a mixin
        kept[method.key] = _is_given_away(model, method)
    return kept[method.key]


def _is_given_away(model, method):
    function = method.node
    if function.name in ("get_serializer", "get_serializer_class"):
        return False
    taken = set()   # nodes that are called at once or belong to a longer name
    for node in ast.walk(function):
        if isinstance(node, ast.Call):
            taken.add(id(node.func))
        elif isinstance(node, ast.Attribute):
            taken.add(id(node.value))
    for node in ast.walk(function):
        if isinstance(node, ast.Attribute) and dotted_text(node) in ("self.get_serializer", "self.get_serializer_class", "self.serializer_class") and id(node) not in taken:
            return True
        if isinstance(node, ast.Call):
            if dotted_text(node.func) == "self.get_serializer_class" and id(node) not in taken:
                return True
            if any(isinstance(item, ast.Name) and item.id == "self" for item in node.args + [word.value for word in node.keywords]) \
                    and dotted_text(node.func) not in ("super", "getattr", "hasattr", "isinstance") and _may_ask_view(model, node, method.file):
                return True
    return False


def _may_ask_view(model, call, file):
    """The function that gets the view uses its serializer, or is not known."""
    functions = model.resolve_call(call, file)
    if not functions:
        definition = model.resolve(call.func, file) if dotted_text(call.func) else None
        return definition is None or not definition.external
    return any("serializer" in ast.unparse(function.cls.node if function.name == "__init__" else function.node) for function in functions)


def _text_of_class(model, cls):
    """Source of the class and of the classes of the project above it."""
    texts = []
    for item in cls.mro:
        if not isinstance(item, ExternalClass):
            texts += model.source(item.file).split("\n")[item.node.lineno - 1:item.node.end_lineno]
    return "\n".join(texts)
