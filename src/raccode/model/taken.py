"""What code outside a view does with the serializer of the view. Part of the project model (model/api.py).

taken_serializers(model)   every such place: exporter(view.serializer_class), view_class.serializer_class(rows, many=True)"""
import ast
import re

from raccode.model.base import all_nodes, FUNCTION_NODES, constant_value, dotted_text, is_test_path, place_of
from raccode.model.loading import _Loader
from raccode.model.reach import named_nodes, parents_of, reach_of

VIEW = "rest_framework.generics.GenericAPIView"
NAMES = ("serializer_class", "get_serializer_class", "get_serializer")
ASKING = {"isinstance", "issubclass", "hasattr", "callable", "bool", "str", "repr", "print"}   # they make no serializer
ASKED = {"fields", "get_fields", "Meta", "_declared_fields", "_writable_fields", "_readable_fields", "get_extra_kwargs", "get_field_names"}
COPYING = re.compile(r"\b__class__\b|\btype\(")
MAX_STEPS = 6


def taken_serializers(model):
    """[(ClassInfo of the view or None: not known, file, call that makes the serializer or None: the class goes where the model cannot follow it)]"""
    kept = model.__dict__.setdefault("_facts", {})
    if "taken serializers" not in kept:
        kept["taken serializers"] = _taken(model)
    return kept["taken serializers"]


def _taken(model):
    found = []
    for file in model.passing(model.files):
        if is_test_path(file) or not any(name in model.source(file) for name in NAMES) or model.tree(file) is None:
            continue
        for name in NAMES:
            for node in named_nodes(model, file).get(name, ()):
                if not isinstance(node, ast.Attribute) or dotted_text(node.value) == "self" or isinstance(node.value, ast.Call) and dotted_text(node.value.func) == "super":
                    continue   # the own code of a view is read with the view
                owner = model.type_of(node.value, file)
                cls = model.class_info(owner.definition) if owner is not None and owner.definition is not None else None
                if owner is not None and (cls is None or not model.may_be_subclass(cls, VIEW)):
                    continue
                places = _Way(model)
                if name == "serializer_class":
                    places.follow(node, file, 0)
                else:
                    places.called(node, file, name)
                found += [(cls, *place) for place in places.found]
    return found + _taken_by_text(model)


def _taken_by_text(model):
    """getattr(view, "serializer_class"), attrgetter("serializer_class")."""
    found = []
    for name in ("getattr", "attrgetter", "methodcaller"):
        for site in model.calls_named(name, tests=False):
            if is_test_path(site.file) or not any(constant_value(item) in NAMES for item in site.node.args):
                continue
            places = _Way(model)
            if name == "getattr" and constant_value(site.node.args[1]) == "serializer_class":
                places.follow(site.node, site.file, 0)
            else:
                places.found.append((site.file, None))
            found += [(None, *place) for place in places.found]
    return found


def copied_classes(model):
    """{name of a class or None: any class} of the serializers whose object is made once more: type(serializer)(rows, many=True)."""
    kept = model.__dict__.setdefault("_facts", {})
    if "copied classes" not in kept:
        found = kept["copied classes"] = set()
        for file in model.passing(list(dict.fromkeys([*model.files_with("many"), *model.files_with("child")]))):
            if is_test_path(file) or not COPYING.search(model.source(file)) or model.tree(file) is None:
                continue
            nodes = all_nodes(model.tree(file))
            children = {id(node.value) for node in nodes if isinstance(node, ast.keyword) and node.arg == "child"}   # ListSerializer(rows, child=type(serializer)())
            for node in nodes:
                func = node.func if isinstance(node, ast.Call) and (id(node) in children or any(word.arg in ("many", None) for word in node.keywords)) else None
                made = func.value if isinstance(func, ast.Attribute) and func.attr == "__class__" else None
                if isinstance(func, ast.Call) and dotted_text(func.func) == "type" and len(func.args) == 1:
                    made = func.args[0]
                if made is None and isinstance(func, ast.Name):   # kind = type(serializer); kind(rows, many=True)
                    frames = model.frames(func, file)
                    values = [binding.value for binding in model.scope(frames[-1].node).all_bindings(func.id)] if len(frames) > 1 else []
                    made = next((value.args[0] if isinstance(value, ast.Call) else value.value for value in values if isinstance(value, ast.Call) and dotted_text(value.func) == "type" and len(value.args) == 1
                                 or isinstance(value, ast.Attribute) and value.attr == "__class__"), None)
                if made is not None:
                    owner = model.type_of(made, file)
                    found.add(owner.name if owner is not None else None)
    return kept["copied classes"]


class _Way:
    """The places a serializer class gets to from one expression."""

    def __init__(self, model):
        self.model, self.found, self.seen = model, [], set()

    def called(self, node, file, name):
        """view.get_serializer(...) and view.get_serializer_class(): the method itself may be given away too."""
        node = self.model.current(node, file)
        parents = parents_of(self.model.tree(file), node)
        if not parents or not isinstance(parents[0], ast.Call) or parents[0].func is not node:
            if not (parents and isinstance(parents[0], (ast.If, ast.UnaryOp, ast.Compare))):
                self.found.append((file, None))
        elif name == "get_serializer_class":
            self.follow(parents[0], file, 0)
        elif parents[0].args or parents[0].keywords:
            self.found.append((file, parents[0]))
        elif not self._is_only_asked(parents, file):
            self.found.append((file, None))

    def _is_only_asked(self, parents, file):
        """view.get_serializer().fields: a serializer without rows that only tells its fields. It may get rows later: again.instance = rows."""
        around = parents[1] if len(parents) > 1 else None
        if isinstance(around, ast.Attribute):
            return around.attr in ASKED
        if isinstance(around, ast.Assign) and len(around.targets) == 1 and isinstance(around.targets[0], ast.Name):
            name, place = around.targets[0].id, next((item for item in parents if isinstance(item, FUNCTION_NODES)), None)
            nodes = [node for node in ast.walk(place) if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == name] if place is not None else []
            named = [node for node in ast.walk(place) if isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Load)] if place is not None else [None]
            return len(nodes) == len(named) and all(node.attr in ASKED and isinstance(node.ctx, ast.Load) for node in nodes)
        return isinstance(around, ast.Expr)

    def follow(self, node, file, step):
        """The node is the class."""
        node = self.model.current(node, file)
        key = file, place_of(node)
        if key in self.seen:
            return
        self.seen.add(key)
        parents = parents_of(self.model.tree(file), node) if step <= MAX_STEPS else ()
        parent = parents[0] if parents else None
        if isinstance(parent, ast.Attribute):   # serializer_class.Meta
            if len(parents) > 1 and isinstance(parents[1], ast.Call) and parents[1].func is parent:
                self.found.append((file, None))
        elif isinstance(parent, ast.Call) and parent.func is node:
            if parent.args or parent.keywords:
                self.found.append((file, parent))
        elif isinstance(parent, ast.Call) or isinstance(parent, ast.keyword) and isinstance(parents[1], ast.Call):
            self._argument(parent if isinstance(parent, ast.Call) else parents[1], node, file, step)
        elif isinstance(parent, (ast.Compare, ast.UnaryOp, ast.If, ast.While, ast.Assert, ast.Expr, ast.FormattedValue)) or isinstance(parent, ast.IfExp) and parent.test is node:
            return
        elif isinstance(parent, (ast.BoolOp, ast.IfExp)):
            self.follow(parent, file, step + 1)
        elif isinstance(parent, (ast.Assign, ast.NamedExpr)) and all(isinstance(target, ast.Name) for target in getattr(parent, "targets", None) or [parent.target]):
            place = next((item for item in parents if isinstance(item, FUNCTION_NODES)), None)
            for target in getattr(parent, "targets", None) or [parent.target]:
                self._name(target.id, place, file, step)
            if isinstance(parent, ast.NamedExpr):
                self.follow(parent, file, step + 1)
        elif isinstance(parent, ast.Return):
            self._returned(node, file, step)
        else:
            self.found.append((file, None))

    def _name(self, name, place, file, step):
        if place is None or any(isinstance(node, (ast.Global, ast.Nonlocal)) and name in node.names for node in ast.walk(place)):
            self.found.append((file, None))
            return
        for node in ast.walk(place):
            if isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Load):
                self.follow(node, file, step + 1)

    def _argument(self, call, node, file, step):
        if dotted_text(call.func) in ASKING:
            return
        if dotted_text(call.func) == "getattr" and len(call.args) > 1 and isinstance(constant_value(call.args[1]), str) and node is call.args[0]:   # getattr(kind, "Meta", None)
            around = parents_of(self.model.tree(file), call)
            if around and isinstance(around[0], ast.Call) and around[0].func is call:
                self.found.append((file, None))
            return
        functions = self.model.resolve_call(call, file)
        if not functions:
            self.found.append((file, None))
        for function in functions:
            names = [name for name, (value, _file, _place) in _Loader(self.model).arguments(function, call, file, None).items() if value is node]
            if not names or not hasattr(function, "node"):
                self.found.append((file, None))
            for name in names:
                self._name(name, function.node, function.file, step)

    def _returned(self, node, file, step):
        function = self.model.enclosing_function(node, file)
        if function is None or any(dotted_text(item) not in ("staticmethod", "classmethod") for item in function.node.decorator_list) or reach_of(self.model).is_given_away(function):
            self.found.append((file, None))
            return
        for site in self.model.calls_named(function.name, tests=False):   # by the name: more than the calls of this function
            if not is_test_path(site.file):
                self.follow(site.node, site.file, step + 1)
