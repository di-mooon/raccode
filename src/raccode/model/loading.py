"""Which relations a queryset has loaded already: select_related() and prefetch_related() along the whole way
of its rows. Part of the project model (model/api.py).

loading(model, node, file)               of an expression: through local names, functions, managers and methods of the project
view_loading(model, view, action=None)   of the rows a class based view works with: get_queryset() of its mro, super(), attributes that
                                         a base class of the project applies (prefetch_related(*self.prefetch_fields))"""
import ast
import re

from raccode.model.base import (
    all_nodes, BASE_MANAGER, FUNCTION_NODES, ExternalClass, QUERYSET, Record, constant_value, dotted_text, is_test_path, keyword_value, last_part, own_nodes,
)
from raccode.model.changes import attribute_changes, local_changes, replaced, uses_of_container
from raccode.model.reach import may_lead_to, names_leading_to
from raccode.model.scopes import Scope, comprehension_binding, is_reached

LOADERS = {"select_related", "prefetch_related"}
LATER_LOADERS = {"prefetch_related_objects", "aprefetch_related_objects"}
SAME_ROWS = {"all", "filter", "exclude", "order_by", "distinct", "annotate", "alias", "reverse", "using", "only", "defer", "select_for_update",
             "iterator", "union", "intersection", "difference", "extra", "none", "values", "values_list", "get", "first", "last", "earliest",
             "latest", "aiterator", "aget", "afirst", "alast"}
PASS_ON = {"list", "tuple", "sorted", "reversed", "iter", "enumerate", "django.shortcuts.get_object_or_404", "django.shortcuts.get_list_or_404",
           "rest_framework.generics.get_object_or_404"}
VIEW_STEPS = {"filter_queryset", "paginate_queryset"}   # of DRF and Django views: the same rows, fewer of them
METHOD_OF_ACTION = {"list": "GET", "retrieve": "GET", "create": "POST", "update": "PUT", "partial_update": "PATCH", "destroy": "DELETE"}
OWN_READERS = {"__init__", "__iter__", "_fetch_all", "_clone", "_chain", "iterator", "filter", "order_by", "distinct", "__getitem__"}   # of a queryset class: it may load what the rows need
JOIN_LEVELS = 5   # QuerySet.select_related() without names
MAX_DEPTH = 12
PATH_TEXT = re.compile(r"""["']((?:[A-Za-z]\w*?__)+[A-Za-z]\w*)["']""")
PATH_PART = re.compile(r"""LOOKUP_SEP|["']__["']|["']__\w*[a-zA-Z0-9](?<!__)["']|["'](?!__)\w+__["'{]|\}__""")
UNREAD = "?"   # «lines__?»: the queryset of a Prefetch("lines", queryset=...) may load more than is known
SINGLE_OBJECT, NEW_OBJECT = "django.views.generic.detail.SingleObjectMixin", "django.views.generic.edit.BaseCreateView"
BY_HAND = ("_prefetched_objects_cache", "fields_cache", "set_cached_value")   # code that puts a related object into a row itself
MAX_CLASSES = 60
KEEPS_LIST = {"sort", "reverse", "pop", "remove", "clear"}   # the list gets no other rows
QUIET_CALLS = {"getattr", "hasattr", "len", "str", "int", "bool", "list", "tuple", "set", "dict", "isinstance", "super", "print"}


class Loading(Record):
    """always: relations loaded on every way, sometimes: on at least one («lines», «lines__product»). complete: every step is known,
    so what is not in sometimes is not loaded. joined: those of select_related(), which select_related(None) takes away. known: line.order of
    order.lines.all(), Django sets it whatever the query loads. cached: loaded by the prefetch of the parent, which only .all() of the manager uses. by_hand: the only reason for complete=False is code
    somewhere in the project that puts related objects into a row it holds, under a computed name: rows a query has just made have none of them."""
    __slots__ = ("always", "sometimes", "complete", "joined", "known", "cached", "by_hand")

    def loads(self, name):
        """True, False or None: not known."""
        if name in self.always:
            return True
        if "__" in name and name.rpartition("__")[0] + "__" + UNREAD in self.sometimes:
            return None
        return False if self.complete and name not in self.sometimes else None


def made(always=frozenset(), sometimes=frozenset(), complete=True, joined=frozenset(), known=frozenset(), cached=frozenset(), by_hand=False):
    return Loading(always=frozenset(always), sometimes=frozenset(sometimes), complete=complete, joined=frozenset(joined), known=frozenset(known), cached=frozenset(cached), by_hand=by_hand)


def changed(found, **parts):
    return made(**{**{name: getattr(found, name) for name in Loading.__slots__}, **parts})


def unknown():
    return made(complete=False)


def nothing():
    return made()


def join(ways):
    if not ways:
        return unknown()
    return made(frozenset.intersection(*(way.always for way in ways)), frozenset().union(*(way.sometimes for way in ways)),
                all(way.complete for way in ways), frozenset().union(*(way.joined for way in ways)),
                frozenset.intersection(*(way.known for way in ways)), frozenset().union(*(way.cached for way in ways)))


class Place(Record):
    """Where an expression runs. cls: class of self; owner: class whose method runs, for super(); me: Loading of self when self is a
    queryset; arguments: {parameter: (node, file, Place)}; action: action of a view set, when the question is about one."""
    __slots__ = ("cls", "owner", "me", "arguments", "action", "function")


def loading(model, node, file):
    node = model.current(node, file)
    function = model.enclosing_function(node, file)
    while function is not None and function.cls is None and function.outer is not None:
        function = function.outer
    cls = function.cls if function is not None else None
    loader = _Loader(model)
    if cls is None or not any(isinstance(item, ast.Name) and item.id == "self" for item in ast.walk(function.node)):
        return _with_hand_made(model, loader.of(node, file, Place(function=function), 0))
    classes = [cls] + model.subclasses(cls)   # self may be an object of a subclass
    if len(classes) > MAX_CLASSES:
        return unknown()
    return _with_hand_made(model, join([loader.of(node, file, Place(cls=item, owner=cls, function=function), 0) for item in classes]))


def view_loading(model, view, action=None):
    """Loading of get_queryset() after the filters of the view; None when the view has no rows of its own."""
    found = queryset_loading(model, view, action)
    if found is None:
        return None
    found = _with_hand_made(model, found)
    return changed(found, complete=False, by_hand=False) if _filters_load(model, view.cls if hasattr(view, "cls") else view) else found


def queryset_loading(model, view, action=None):
    """Loading of get_queryset() alone, before the filters and the pages; None when the view has no rows of its own."""
    cls = view.cls if hasattr(view, "cls") else view
    if cls is None or not ({"queryset", "model"} & set(cls.attributes) or {"get_queryset", "queryset"} & set(cls.methods)):
        return None
    if any(name is None or not name.startswith(("django.", "rest_framework.", "drf_spectacular.")) for name in cls.decorators) \
            or replaced(model, cls, "queryset") or replaced(model, cls, "get_queryset"):
        return unknown()   # a class decorator, as_view(queryset=...), View.queryset = ...
    return _Loader(model).own_rows(Place(cls=cls, owner=cls, action=action), 0)


def _with_hand_made(model, found):
    """order._prefetched_objects_cache["lines"] = ... somewhere in the project: the rows of any query may have that relation."""
    kept = model.__dict__.setdefault("_facts", {})
    if "made by hand" not in kept:
        kept["made by hand"] = _hand_made(model)
    names, known = kept["made by hand"]
    return changed(found, sometimes=found.sometimes | names, complete=found.complete and known, by_hand=found.complete and not known) if names or not known else found


def _hand_made(model):
    names = set()
    for file in model.passing(model.files):
        if is_test_path(file) or not any(word in model.source(file) for word in BY_HAND) or model.tree(file) is None:
            continue
        for node in all_nodes(model.tree(file)):
            keys = []
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Subscript) and getattr(target.value, "attr", None) in BY_HAND:
                        keys.append(constant_value(target.slice))
                    elif isinstance(target, ast.Attribute) and target.attr in BY_HAND:
                        keys += [constant_value(key) for key in node.value.keys] if isinstance(node.value, ast.Dict) else [None]
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and (
                    node.func.attr == "set_cached_value" or node.func.attr in ("update", "setdefault") and getattr(node.func.value, "attr", None) in BY_HAND):
                function = model.enclosing_function(node, file)
                fields = [item for item in own_nodes(function.node if function is not None else model.tree(file)) if isinstance(item, ast.Call)
                          and isinstance(item.func, ast.Attribute) and item.func.attr == "get_field" and item.args]
                keys += [constant_value(item.args[0]) for item in fields] or [None]
            if None in keys:
                return names, False
            names.update(keys)
    return names, True


def _filters_load(model, cls):
    """A step between get_queryset() and the answer may load relations: filter_queryset(), a filter backend, a filter set, the pages."""
    if any(not _is_quiet(model, cls.methods.get(name)) for name in ("filter_queryset", "paginate_queryset", "get_object")):
        return True
    for name, key in (("filter_backends", "DEFAULT_FILTER_BACKENDS"), ("filterset_class", None), ("filter_class", None), ("pagination_class", "DEFAULT_PAGINATION_CLASS")):
        if name in cls.methods or replaced(model, cls, name):
            return True
        attribute = cls.attributes.get(name)
        if attribute is None and key is None or not model.is_subclass(cls, "rest_framework.generics.GenericAPIView") and key is not None:
            continue
        classes = _classes_of(model, attribute.value, attribute.file) if attribute is not None else _classes_of_setting(model, key)
        if classes is None:
            return True
        for info in classes:
            if any(not _is_quiet(model, method) for item in info.mro if not isinstance(item, ExternalClass) for method in item.own_methods.values()):
                return True
    return False


def filter_classes(model, cls):
    """([ClassInfo] of the filters, the filter set and the pages of the project a view puts its rows through, all of them are known)"""
    found, known = [], True
    for name, key in (("filter_backends", "DEFAULT_FILTER_BACKENDS"), ("filterset_class", None), ("filter_class", None), ("pagination_class", "DEFAULT_PAGINATION_CLASS")):
        attribute = cls.attributes.get(name)
        if attribute is None and key is None:
            continue
        classes = _classes_of(model, attribute.value, attribute.file) if attribute is not None else _classes_of_setting(model, key)
        known = known and classes is not None and name not in cls.methods and not replaced(model, cls, name)
        found += classes or []
    return found, known


def _classes_of(model, node, file):
    """[ClassInfo] of the project classes in a list; None when a part of it is not known."""
    if node is None or constant_value(node, "") is None:
        return []
    if isinstance(node, (ast.List, ast.Tuple)):
        parts = [_classes_of(model, item, file) for item in node.elts]
        return [info for part in parts for info in part] if None not in parts else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _classes_of(model, node.left, file), _classes_of(model, node.right, file)
        return left + right if left is not None and right is not None else None
    definition = model.lookup(node.value) if isinstance(node, ast.Constant) and isinstance(node.value, str) else model.resolve(node, file) if dotted_text(node) else None
    if definition is None:
        return None
    if definition.external:
        return []
    if definition.kind == "class":
        info = model.class_info(definition)
        return [info] if info is not None and not info.unknown_base else None
    value = model.value_of(definition)
    return _classes_of(model, value, definition.file) if value is not None else None


def _classes_of_setting(model, key):
    if model.django.setting_unknown("REST_FRAMEWORK", key) or model.django.settings_elsewhere:
        return None
    found = []
    for setting in model.django.setting("REST_FRAMEWORK"):
        if not isinstance(setting.node, ast.Dict) or None in setting.node.keys:
            return None
        for name, value in zip(setting.node.keys, setting.node.values):
            classes = _classes_of(model, value, setting.file) if constant_value(name) == key else []
            if classes is None:
                return None
            found += classes
    return found


def _is_quiet(model, method):
    """The method is the one of the library, or the code of the project in it loads nothing and calls nothing that might."""
    if method is None or not hasattr(method, "parameters"):
        return True
    for node in own_nodes(method.node):
        if isinstance(node, ast.Attribute) and node.attr in LOADERS:
            return False
        if isinstance(node, ast.Call):
            if model.resolve_call(node, method.file):
                return False
            definition = model.resolve(node.func, method.file) if dotted_text(node.func) else None
            if isinstance(node.func, ast.Name) and node.func.id not in QUIET_CALLS and (definition is None or not definition.external):
                return False
    return True


class _Loader:
    def __init__(self, model):
        self.model, self._open, self._scopes = model, set(), {}

    # ---- expressions ----
    def of(self, node, file, place, depth):
        if node is None or depth > MAX_DEPTH:
            return unknown()
        node = self.model.current(node, file)
        if isinstance(node, ast.Call):
            return self._call(node, file, place, depth + 1)
        if isinstance(node, ast.Name):
            return self._name(node, file, place, depth + 1)
        if isinstance(node, ast.Attribute):
            return self._attribute(node, file, place, depth + 1)
        if isinstance(node, (ast.Subscript, ast.Await, ast.NamedExpr)):
            return self.of(node.value, file, place, depth + 1)
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.BitOr, ast.BitAnd)):
            return self.of(node.left, file, place, depth + 1)
        if isinstance(node, ast.IfExp):
            answer = self._decided(node.test, place)
            ways = [node.body, node.orelse] if answer is None else [node.body if answer else node.orelse]
            return join([self.of(item, file, place, depth + 1) for item in ways])
        if isinstance(node, ast.BoolOp):
            return join([self.of(item, file, place, depth + 1) for item in node.values])
        if isinstance(node, (ast.ListComp, ast.GeneratorExp)) and isinstance(node.elt, ast.Name):   # [order for order in orders if order.open]
            return self.of(node.elt, file, place, depth + 1)
        return unknown()

    def _is_self(self, node, place):
        if not isinstance(node, ast.Name) or place.function is None or place.cls is None and place.me is None:
            return False
        parameters = place.function.parameters
        return bool(parameters) and not place.function.is_static and parameters[0].name == node.id

    def _name(self, node, file, place, depth):
        if self._is_self(node, place):
            return place.me or unknown()
        frames = self.model.frames(node, file)
        if not frames:
            return unknown()
        around = self.model.around(frames, node)
        inner = comprehension_binding(around, node.id)
        if inner is not None:
            return self._bound(inner, file, place, depth)
        for frame in reversed(frames[1:]):
            scope = self._scope(frame.node, place)
            if isinstance(frame.node, ast.ClassDef) and frame is not frames[-1] or not scope.binds(node.id):
                continue
            if frame is frames[-1]:
                bindings = [binding for binding, _flag in scope.reaching(node.id, frame.steps, around)]
            else:
                bindings = scope.all_bindings(node.id)
            ways = [self._bound(binding, file, place, depth) for binding in bindings if id(binding.value) not in self._open or binding.value is None]
            if self._gets_more(node.id, frame.node, file, 0):
                return unknown()
            found = join(ways)
            later, known = self._loaded_later(node.id, frame.node, file, place)
            return changed(found, sometimes=found.sometimes | later, complete=found.complete and known) if later or not known else found
        definition = self.model.resolve(node, file)
        value = self.model.value_of(definition)
        return self.of(value, definition.file, Place(), depth) if value is not None else unknown()

    def _bound(self, binding, file, place, depth):
        if binding.kind == "parameter":
            given = place.arguments.get(binding.name) if place.arguments else None
            return self.of(*given, depth) if given is not None else unknown()
        value, path = binding.value, binding.path
        if binding.kind == "for" and path == (1,) and isinstance(value, ast.Call) and dotted_text(value.func) == "enumerate" and value.args:
            value, path = value.args[0], ()
        if binding.kind not in ("assign", "annotation", "for") or path != () or value is None:
            return unknown()
        self._open.add(id(binding.value))
        try:
            return self.of(value, file, place, depth)   # a row of the loop has loaded what the rows have
        finally:
            self._open.discard(id(binding.value))

    def _gets_more(self, name, function, file, depth):
        """rows.extend(...), rows[0:0] = ..., add_more(rows): the list holds rows of another way too."""
        if depth > MAX_DEPTH:
            return True
        for node, parents in uses_of_container(self.model, function, name, file):
            found = self.model.type_of(node, file)
            if found is not None and (found.kind != "instance" or not found.name.startswith("builtins.")) or isinstance(parents[0], ast.Attribute) and parents[0].attr in KEEPS_LIST:
                continue
            if isinstance(parents[0], ast.Attribute):
                outer = parents[1] if len(parents) > 1 else None
                if isinstance(outer, ast.Call) and outer.func is parents[0] and found is None and parents[0].attr in SAME_ROWS | LOADERS:
                    continue   # a queryset whose type is not known
                return True
            call = next((item for item in parents if isinstance(item, ast.Call)), None)
            if call is None or not isinstance(parents[0], (ast.Call, ast.keyword)):
                if isinstance(parents[0], (ast.List, ast.Tuple, ast.Dict)) and call is not None and not self.model.resolve_call(call, file):
                    continue   # render(request, "a.html", {"rows": rows})
                return True
            functions = self.model.resolve_call(call, file)
            if len(functions) == 1 and functions[0].name != "__init__":
                given = self.arguments(functions[0], call, file, None)
                inner = [key for key, (value, _file, _place) in given.items() if value is node]
                if len(inner) != 1 or self._gets_more(inner[0], functions[0].node, functions[0].file, depth + 1):
                    return True
            elif functions and functions[0].name != "__init__" or not functions and self._is_unknown_call(call, file):
                return True
        return False

    def _is_unknown_call(self, call, file):
        definition = self.model.resolve(call.func, file) if dotted_text(call.func) else None
        return (definition is None or not definition.external and definition.kind != "class") and not self._is_rows_method(call, file)

    def _loaded_later(self, name, function, file, place):
        """(relations of prefetch_related_objects(rows, "lines") in the function, every such call is known). The order of the calls is not
        followed, so these are only loaded sometimes. A function that gets the rows, or a second name of them, may do the same."""
        found, known = set(), True
        if not self._later_loaders():
            return found, known
        leading = names_leading_to(self.model, LATER_LOADERS)
        for item in _takers_of(function).get(name, ()):
            if isinstance(item, ast.Assign):   # a second name
                known = False
                continue
            if last_part(dotted_text(item.func) or "") in LATER_LOADERS:
                for argument in item.args[1:]:
                    names = self._names(argument, file, place, 0)
                    found, known = found | (names or set()), known and names is not None
                known = known and not item.keywords
            elif known and may_lead_to(self.model, item, file, leading) and not self._is_rows_method(item, file):
                known = False
        return found, known

    def _later_loaders(self):
        """Files of the project that use prefetch_related_objects()."""
        kept = self.model.__dict__.setdefault("_facts", {})
        if "later loaders" not in kept:
            kept["later loaders"] = [file for file in self.model.files if "prefetch_related_objects" in self.model.source(file)]
        return kept["later loaders"]

    def _is_rows_method(self, call, file):
        """order_ids.filter(pk__in=rows): the rows are an argument of a query."""
        owner = self.model.type_of(call.func.value, file) if isinstance(call.func, ast.Attribute) else None
        return owner is not None and (owner.kind in ("queryset", "manager") or owner.name.startswith("builtins."))

    def _scope(self, node, place):
        if place.action is None:
            return self.model.scope(node)
        key = (id(node), place.action)
        if key not in self._scopes:
            model = self.model   # not self: the scope holds the function, a circle would keep its tree
            self._scopes[key] = Scope(node, decide=lambda test: _Loader(model)._decided(test, place))
        return self._scopes[key]

    def _decided(self, test, place):
        """Answer of a test about the action of the view set, None when it is about something else."""
        if place.action is None or place.cls is not None and "action" in place.cls.attributes:   # self.action = "retrieve"
            return None
        if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
            answer = self._decided(test.operand, place)
            return None if answer is None else not answer
        if isinstance(test, ast.BoolOp):
            answers = [self._decided(value, place) for value in test.values]
            decisive = isinstance(test.op, ast.Or)
            return decisive if decisive in answers else None if None in answers else not decisive
        if dotted_text(test) == "self.detail" and place.action in ("list", "create") and place.cls is not None \
                and not any("detail" in item.own_attributes for item in place.cls.mro if not isinstance(item, ExternalClass)):
            return False   # a router sets it to False for these two, as_view() leaves None
        if not isinstance(test, ast.Compare) or len(test.ops) != 1:
            return None
        text = dotted_text(test.left) or ""
        mine = place.action if text == "self.action" else self._method_of(place) if text in ("self.request.method", "request.method") else None
        if mine is None:
            return None
        operator, right = test.ops[0], test.comparators[0]
        if isinstance(operator, (ast.Eq, ast.NotEq)) and isinstance(right, ast.Constant):
            return (right.value == mine) == isinstance(operator, ast.Eq)
        if isinstance(operator, (ast.In, ast.NotIn)) and isinstance(right, (ast.List, ast.Tuple, ast.Set)):
            texts = [constant_value(item) for item in right.elts]
            if mine in texts or None not in texts:
                return (mine in texts) == isinstance(operator, ast.In)
        return None

    def _method_of(self, place):
        """HTTP method that runs the action: of the router, or the one as_view({"post": "list"}) gives it; None when it is not one."""
        found = set()
        for site in self.model.calls_named("as_view"):
            given = site.node.args[0] if site.node.args else keyword_value(site.node, "actions")
            info = self.model.class_info(self.model.resolve(site.node.func.value, site.file)) if isinstance(site.node.func, ast.Attribute) and dotted_text(site.node.func.value) else None
            if given is None or info is not None and place.cls is not None and info.key != place.cls.key:
                continue
            if not isinstance(given, ast.Dict):
                return None
            found |= {constant_value(key, "").upper() for key, value in zip(given.keys, given.values) if constant_value(value) == place.action}
        found.discard("")
        usual = METHOD_OF_ACTION.get(place.action)
        return usual if not found - {usual} else None

    # ---- attributes ----
    def _attribute(self, node, file, place, depth):
        if node.attr == "object" and self._is_self(node.value, place) and place.cls is not None and self.model.is_subclass(place.cls, SINGLE_OBJECT) \
                and not self.model.is_subclass(place.cls, NEW_OBJECT) and isinstance(place.cls.find("object")[0], (ExternalClass, type(None))):
            return self._view_object(place, depth)
        if self._is_self(node.value, place) and place.cls is not None and place.cls.find(node.attr)[0] is not None \
                and self.model.django.model_of_class(place.cls) is None:
            return self._own_attribute(node.attr, place, depth)
        found, owner = self.model.type_of(node, file), self.model.type_of(node.value, file)
        parent = self.model.django.model(owner) if owner is not None and owner.kind == "instance" else None
        relation = parent.relations.get(node.attr) if parent is not None else None
        if found is None or found.kind != "manager":
            if relation is None or relation.many or found is None or found.kind != "instance":
                return unknown()
            behind = _behind(self.of(node.value, file, place, depth), node.attr)   # line.order: what the line loaded behind it
            return self._with_back(behind, relation) if relation.kind == "reverse_o2o" else behind
        info = self.model.class_info(found.definition) if found.definition is not None else None
        rows = self._rows_of_manager(info, place, depth) if info is not None else nothing() if self._plain_manager(found) else unknown()
        if relation is None:
            return rows
        before = self.of(node.value, file, place, depth)
        behind = _behind(before, node.attr)
        if not before.complete:
            names, known = self._prefetched_elsewhere(relation)
            behind = changed(behind, sometimes=behind.sometimes | names, complete=known)
        rows = changed(rows, always=rows.always | behind.always, sometimes=rows.sometimes | behind.sometimes, complete=rows.complete and behind.complete,
                       cached=behind.always - rows.always)
        return self._with_back(rows, relation) if relation.kind == "reverse_fk" else rows

    @staticmethod
    def _with_back(rows, relation):
        """line.order of order.lines.all() is the order itself."""
        back = {relation.field.name} if relation.field is not None else set()
        return changed(rows, always=rows.always | back, sometimes=rows.sometimes | back, known=back)

    def _prefetched_elsewhere(self, relation):
        """(relations that some prefetch of the project loads behind this one, every such prefetch is known): order.lines.all() of an order that
        a caller hands over may have the products of the lines."""
        kept = self.model.__dict__.setdefault("_facts", {})
        key = ("prefetched", relation.name, relation.target)
        if key not in kept:
            kept[key] = set(), False   # a prefetch whose own rows need the same answer
            paths, known = self._paths()
            names = set(paths.get(relation.name, ()))
            for site in self.model.calls_named("Prefetch", tests=False):
                rows = site.node.args[1] if len(site.node.args) > 1 else keyword_value(site.node, "queryset")
                if rows is None or is_test_path(site.file) or not known:
                    continue
                place = Place(function=site.function, cls=site.function.cls if site.function is not None else None)
                lookup = self.model.django.constant(site.node.args[0] if site.node.args else keyword_value(site.node, "lookup"), site.file)
                kind = self.model.type_of(rows, site.file)
                other = kind is not None and kind.kind in ("queryset", "manager") and kind.params and kind.params[0] is not None and kind.params[0].name != relation.target
                if isinstance(lookup, str) and lookup.split("__")[-1] != relation.name or not isinstance(lookup, str) and other:
                    continue
                found = self.of(rows, site.file, place, 1)
                names, known = names | found.sometimes, known and found.complete and UNREAD not in found.sometimes
            kept[key] = names, known
        return kept[key]

    def _paths(self):
        """({relation: what follows it in a text like "orders__lines__product"}, no loader gets a path that is put together from parts)."""
        kept = self.model.__dict__.setdefault("_facts", {})
        if "paths" not in kept:
            found, known = {}, True
            for file in self.model.files:
                text = self.model.source(file) if not is_test_path(file) else ""
                for path in PATH_TEXT.findall(text) if "__" in text else ():
                    parts = path.split("__")
                    for index in range(1, len(parts)):
                        found.setdefault(parts[index - 1], set()).update("__".join(parts[index:end]) for end in range(index + 1, len(parts) + 1))
                known = known and not (any(word in text for word in ("prefetch_related", "Prefetch(")) and PATH_PART.search(text) and self._has_unread(file))
            kept["paths"] = found, known
        return kept["paths"]

    def _has_unread(self, file):
        for name in ("prefetch_related", *LATER_LOADERS):
            for site in self.model.calls_named(name):
                place = Place(function=site.function, cls=site.function.cls if site.function is not None else None)
                if site.file == file and any(self._names(item, file, place, 0) is None for item in site.node.args[name != "prefetch_related":]):
                    return True
        return False

    def _view_object(self, place, depth):
        """What self.get_object() gives."""
        owner, member = place.cls.find("get_object")
        if owner is None or not isinstance(owner, ExternalClass):
            return self._run(member, Place(cls=place.cls, owner=owner, action=place.action), depth) if hasattr(member, "parameters") else unknown()
        found = self.own_rows(place, depth)
        return changed(found, complete=False) if _filters_load(self.model, place.cls) else found

    @staticmethod
    def _plain_manager(found):
        return found.name.startswith("django.")

    def _manager_of_self(self, node, place):
        """The manager self.model.objects names; None when the model of the class is not known."""
        return None

    def _rows_of_manager(self, info, place, depth):
        owner, member = info.find("get_queryset")
        if "_queryset_class" in info.attributes or info.unknown_base and (owner is None or isinstance(owner, ExternalClass)) or OWN_READERS & {name for item in info.mro if not isinstance(item, ExternalClass)
                                                                                                     for name in item.own_methods}:
            return unknown()   # a base that is not installed, or the class changes how the rows are read
        if owner is None:   # OrderQuerySet.as_manager(): all rows
            return self._made_rows(info)
        if isinstance(owner, ExternalClass):
            return nothing()
        return self._run(member, Place(cls=info, owner=owner), depth)

    def _made_rows(self, info):
        """OrderQuerySet(self.model, using=self._db): all rows; unknown when the class changes how they are made or read."""
        if not self.model.is_subclass(info, QUERYSET):
            return unknown()
        own = {name for item in getattr(info, "mro", ()) if not isinstance(item, ExternalClass) for name in item.own_methods}
        return unknown() if own & OWN_READERS else nothing()

    def _own_attribute(self, name, place, depth):
        """self.queryset: the attribute of the class that is asked about, not of the one whose method runs."""
        owner, member = place.cls.find(name)
        if owner is None or isinstance(owner, ExternalClass):
            return unknown()
        if hasattr(member, "assignments"):
            if member.computed or member.in_init or len(member.assignments) != 1 or member.value is None:
                return unknown()
            return self.of(member.value, member.file, Place(cls=place.cls, owner=owner, action=place.action), depth)
        return self._run(member, Place(cls=place.cls, owner=owner, action=place.action), depth) if getattr(member, "is_property", False) else unknown()

    # ---- calls ----
    def _call(self, node, file, place, depth):
        func = node.func
        made_class = self.model.class_info(self.model.resolve(func, file)) if dotted_text(func) else None
        if made_class is not None and self.model.is_subclass(made_class, QUERYSET):
            return self._made_rows(made_class)
        if isinstance(func, ast.Name):
            definition = self.model.resolve(func, file)
            name = definition.name.replace("builtins.", "") if definition is not None else ""
            if name in PASS_ON and node.args:
                return self.of(node.args[0], file, place, depth)
            return self._project_call(node, file, place, depth, None)
        if not isinstance(func, ast.Attribute):
            return unknown()
        if isinstance(func.value, ast.Call) and dotted_text(func.value.func) == "super":
            return self._super(func.attr, node, file, place, depth)
        if self._is_self(func.value, place) and place.cls is not None and place.me is None:
            return self._own_method(node, file, place, depth)
        owner = self.model.type_of(func.value, file)
        if func.attr == "get_queryset" and not node.args and (owner is not None and owner.kind == "manager" or self._manager_of_self(func.value, place)):
            return self.of(func.value, file, place, depth)   # Order.objects.get_queryset(): the rows of the manager
        info = self.model.class_info(owner.definition) if owner is not None and owner.definition is not None else None
        custom = info.find(func.attr) if info is not None else (None, None)
        rows = place.me is not None and self._is_self(func.value, place) or owner is not None and owner.kind in ("queryset", "manager")
        if rows and place.me is not None and self._is_self(func.value, place) and place.cls is not None:
            custom = place.cls.find(func.attr)
        if custom[0] is not None and not isinstance(custom[0], ExternalClass) and hasattr(custom[1], "parameters"):
            if rows:
                me = self.of(func.value, file, place, depth)
                inner = Place(cls=place.cls if self._is_self(func.value, place) else info, owner=custom[0], me=me,
                              arguments=self.arguments(custom[1], node, file, place))
                return self._run(custom[1], inner, depth)
            return self._project_call(node, file, place, depth, info)
        if func.attr in LOADERS:
            return self._load(node, file, place, depth)
        if func.attr in SAME_ROWS and (rows or owner is None):
            found = self.of(func.value, file, place, depth)
            if func.attr != "all":   # a new query: the rows that the parent has loaded are not used
                found = changed(found, always=found.always - found.cached, cached=frozenset())
            if func.attr in ("iterator", "aiterator") and not node.args and not node.keywords:   # no prefetching without chunk_size
                return changed(found, always=found.always & (found.joined | found.known))
            return found
        return self._project_call(node, file, place, depth, info) if not rows else unknown()

    def _load(self, node, file, place, depth):
        before, joins = self.of(node.func.value, file, place, depth), node.func.attr == "select_related"
        if not node.args and not joins:
            return before
        before = changed(before, always=before.always - before.cached, cached=frozenset())   # a new query
        always, sometimes, complete, joined = before.always, before.sometimes, before.complete, before.joined
        names = set()
        if not node.args:   # every foreign key that is never empty
            rows = self.model.type_of(node.func.value, file)
            info = self.model.django.model(rows) if rows is not None and rows.kind in ("queryset", "manager") else None
            complete = complete and info is not None
            names = joined_without_names(self.model.django, info) if info else set()
        elif len(node.args) == 1 and isinstance(node.args[0], ast.Constant) and node.args[0].value is None:   # takes the earlier ones away
            left = (always - joined, sometimes - joined) if joins else (always & (joined | before.known), sometimes & (joined | before.known))
            return changed(before, always=left[0], sometimes=left[1], joined=frozenset() if joins else joined)
        for item in node.args:
            more = self._names(item, file, place, 0)
            if more is None:   # the value may be None, which takes the earlier ones away
                complete, always = False, always - joined if joins else always & (joined | before.known)
            names |= more or set()
        return changed(before, always=always | {name for name in names if not name.endswith(UNREAD)}, sometimes=sometimes | names, complete=complete,
                       joined=joined | names if joins else joined - names)

    def _names(self, node, file, place, depth):
        """Relations an argument of a loader names; None when it is computed."""
        if depth > MAX_DEPTH or node is None:
            return None
        if isinstance(node, ast.Starred):
            return self._names(node.value, file, place, depth + 1)
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            parts = [self._names(item, file, place, depth + 1) for item in node.elts]
            return set().union(*parts) if None not in parts else None
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left, right = self._names(node.left, file, place, depth + 1), self._names(node.right, file, place, depth + 1)
            return left | right if left is not None and right is not None else None
        if isinstance(node, ast.Call) and last_part(dotted_text(node.func) or "") == "Prefetch" and (node.args or keyword_value(node, "lookup")):
            names = self._names(node.args[0] if node.args else keyword_value(node, "lookup"), file, place, depth + 1)
            attribute = constant_value(keyword_value(node, "to_attr"))
            if names is None or len(node.args) > 2:
                return None
            whole = max(names, key=len, default="")
            if keyword_value(node, "to_attr") is not None:   # the rows are in another attribute, the relation itself is not loaded
                if not isinstance(attribute, str):
                    return None
                names, whole = names - {whole} | {"__".join(whole.split("__")[:-1] + [attribute])}, ""
            rows = node.args[1] if len(node.args) > 1 else keyword_value(node, "queryset")
            if rows is not None and whole:
                inner = self.of(rows, file, place, depth + 1)
                names = names | {whole + "__" + name for name in inner.always}
                if not inner.complete or inner.always != inner.sometimes:
                    names.add(whole + "__" + UNREAD)
            return names
        if isinstance(node, ast.Attribute) and self._is_self(node.value, place) and place.cls is not None:
            owner, member = place.cls.find(node.attr)
            if not hasattr(member, "assignments") or member.computed or member.in_init or len(member.assignments) != 1 \
                    or attribute_changes(self.model, [place.cls, owner], node.attr):
                return None
            return self._names(member.value, member.file, Place(cls=place.cls, owner=owner), depth + 1)
        text = self.model.django.constant(node, file)
        if isinstance(text, str):
            parts = text.split("__")
            return {"__".join(parts[:count]) for count in range(1, len(parts) + 1)}
        if isinstance(node, ast.Name):
            frames = self.model.frames(node, file)
            if len(frames) > 1 and self.model.scope(frames[-1].node).binds(node.id):
                bindings = self.model.scope(frames[-1].node).reaching(node.id, frames[-1].steps, self.model.around(frames, node))
                single = bindings[0][0] if len(bindings) == 1 else None
                if single is not None and single.kind == "parameter" and place.arguments and node.id in place.arguments:
                    value, other, outer = place.arguments[node.id]
                    return self._names(value, other, outer, depth + 1)
                plain = single is not None and single.kind == "assign" and single.path == ()
                changed = plain and not isinstance(single.value, (ast.Tuple, ast.Constant)) and local_changes(self.model, frames[-1].node, node.id, file)
                return self._names(single.value, file, place, depth + 1) if plain and not changed else None
        definition = self.model.resolve(node, file) if dotted_text(node) else None
        value = self.model.value_of(definition)
        return self._names(value, definition.file, Place(), depth + 1) if value is not None else None

    def arguments(self, function, call, file, place):
        parameters = [parameter for parameter in function.parameters if parameter.kind not in ("vararg", "kwarg")]
        if function.cls is not None and not function.is_static and not is_unbound(self.model, function, call, file):
            parameters = parameters[1:]
        if any(isinstance(item, ast.Starred) for item in call.args):
            return {}
        found = {parameter.name: (value, file, place) for parameter, value in zip([item for item in parameters if item.kind == "positional"], call.args)}
        found.update({word.arg: (word.value, file, place) for word in call.keywords if word.arg})
        return found

    def _project_call(self, node, file, place, depth, info):
        functions = self.model.resolve_call(node, file)
        if len(functions) != 1 or functions[0].name == "__init__":
            return unknown()
        function = functions[0]
        return self._run(function, Place(cls=info if function.cls is not None else None, owner=function.cls,
                                         arguments=self.arguments(function, node, file, place)), depth)

    def _own_method(self, node, file, place, depth):
        """self.get_queryset(), self.with_lines(rows)."""
        name = node.func.attr
        owner, member = place.cls.find(name)
        if owner is None:
            return unknown()
        if isinstance(owner, ExternalClass):
            if name in VIEW_STEPS and node.args:
                found = self.of(node.args[0], file, place, depth)
                return changed(found, complete=False) if _filters_load(self.model, place.cls) else found
            return self._framework_rows(place, depth) if name == "get_queryset" else self._view_object(place, depth) if name == "get_object" else unknown()
        if not hasattr(member, "parameters"):
            return unknown()
        return self._run(member, Place(cls=place.cls, owner=owner, action=place.action, arguments=self.arguments(member, node, file, place)), depth)

    def _super(self, name, node, file, place, depth):
        order = place.cls.mro if place.cls is not None else []
        position = next((index for index, item in enumerate(order) if item == place.owner), len(order))
        for item in order[position + 1:]:
            if isinstance(item, ExternalClass):
                if not item.known:
                    return unknown()
                if name not in item.members:
                    continue
                if place.me is not None:
                    return place.me if name in SAME_ROWS else unknown()
                if name in VIEW_STEPS and node.args:   # the filter backends may load more
                    return changed(self.of(node.args[0], file, place, depth), complete=False)
                return self._framework_rows(place, depth) if name == "get_queryset" else unknown()
            member = item.own_methods.get(name)
            if member is not None:
                return self._run(member, Place(cls=place.cls, owner=item, me=place.me, action=place.action,
                                               arguments=self.arguments(member, node, file, place)), depth)
        return unknown()

    # ---- rows of a view or a manager ----
    def own_rows(self, place, depth):
        """What self.get_queryset() gives for an object of the class."""
        owner, member = place.cls.find("get_queryset")
        if owner is not None and not isinstance(owner, ExternalClass) and hasattr(member, "parameters"):
            return self._run(member, Place(cls=place.cls, owner=owner, action=place.action), depth)
        return self._framework_rows(place, depth) if owner is not None else unknown()

    def _framework_rows(self, place, depth):
        """get_queryset() of the library: of a manager all rows, of a view the attribute queryset or all rows of the model."""
        if self.model.is_subclass(place.cls, BASE_MANAGER):
            return nothing()
        if "queryset" in place.cls.attributes or "queryset" in place.cls.methods:
            return self._own_attribute("queryset", place, depth)
        row = self.model.django.view_row(place.cls)
        info = self.model.django.model(row) if row is not None else None
        manager = info.default_manager if info is not None else None
        if manager is None:
            return unknown()
        cls = self.model.class_info(manager.definition) if manager.definition is not None else None
        return self._rows_of_manager(cls, place, depth) if cls is not None else nothing() if self._plain_manager(manager) else unknown()

    def _run(self, function, place, depth):
        """What a function of the project returns."""
        if depth > MAX_DEPTH or not isinstance(function.node, FUNCTION_NODES) or not self.model.keeps_result(function):
            return unknown()
        inner = Place(cls=place.cls, owner=place.owner, me=place.me, arguments=place.arguments or {}, action=place.action, function=function)
        ways, scope = [], self._scope(function.node, inner)
        for item in own_nodes(function.node):
            if isinstance(item, (ast.Yield, ast.YieldFrom)):
                return unknown()
            if isinstance(item, ast.Return) and item.value is not None and constant_value(item.value, "") is not None:
                frames = self.model.frames(item, function.file)
                if not frames or is_reached(scope, frames[-1].steps):
                    ways.append(self.of(item.value, function.file, inner, depth + 1))
        return join(ways)


def _behind(found, name):
    """Loading of the objects behind a relation: «lines__product» of the orders is «product» of their lines."""
    start = name + "__"
    always, sometimes, joined = ({item[len(start):] for item in names if item.startswith(start)} for names in (found.always, found.sometimes, found.joined))
    return made(always, sometimes, found.complete and UNREAD not in sometimes and name not in found.known, joined)


def is_unbound(model, function, call, file):
    """Order.set_note(order, text): a method called through its class, the object is the first argument."""
    if function.cls is None or function.is_static or function.is_classmethod or not isinstance(call.func, ast.Attribute):
        return False
    owner = model.type_of(call.func.value, file)
    return owner is not None and owner.kind == "class"


def _takers_of(function):
    """{name: [calls that get it in an argument, assignments that give it a second name]} of a function, read once."""
    if not hasattr(function, "takers"):
        function.takers = {}
        for item in own_nodes(function):
            names = {item.value.id} if isinstance(item, ast.Assign) and isinstance(item.value, ast.Name) else set()
            if isinstance(item, ast.Call):
                names = {part.id for argument in item.args + [word.value for word in item.keywords] for part in ast.walk(argument) if isinstance(part, ast.Name)}
            for name in names:
                function.takers.setdefault(name, []).append(item)
    return function.takers


def serializers_of_view(model, view, action):
    """Dotted names of the serializers a view uses for an action; None when they are computed."""
    owner, method = view.cls.find("get_serializer_class")
    if owner is None or isinstance(owner, ExternalClass) or not hasattr(method, "parameters"):
        return {view.serializer} if view.serializer else set() if "serializer_class" not in view.cls.attributes else None
    scope, found = _Loader(model)._scope(method.node, Place(cls=view.cls, action=action)), set()
    for item in own_nodes(method.node):
        if not isinstance(item, ast.Return) or item.value is None:
            continue
        frames = model.frames(item, method.file)
        if frames and not is_reached(scope, frames[-1].steps):
            continue
        text = dotted_text(item.value)
        if text == "self.serializer_class" or isinstance(item.value, ast.Call) and ast.unparse(item.value) == "super().get_serializer_class()":
            names = {view.serializer} if view.serializer else None
        else:
            definition = model.resolve(item.value, method.file) if text else None
            names = {definition.name} if definition is not None and definition.kind == "class" else None
        if names is None:
            return None
        found |= names
    return found


def joined_without_names(facts, table, level=1):
    """What select_related() without names joins: every key that is never empty, JOIN_LEVELS deep."""
    found = set()
    for name, relation in table.relations.items():
        if relation.kind in ("fk", "o2o") and relation.null is not True:
            found.add(name)
            below = facts.model(relation.target) if relation.target and level < JOIN_LEVELS else None
            found |= {name + "__" + path for path in joined_without_names(facts, below, level + 1)} if below is not None else set()
    return found


def admin_loading(model, cls, info):
    """Loading of the rows of an admin list: get_queryset() of the admin class, all rows of the default manager when it has none. What the list
    page joins for its columns is not in it. cls: ClassInfo or None; info: ModelInfo of the registered model."""
    loader = _AdminLoader(model, info)
    place = Place(cls=cls, owner=cls)
    own = cls.find("get_queryset")[0] if cls is not None else None
    return _with_hand_made(model, loader.own_rows(place, 0) if own is not None and not isinstance(own, ExternalClass) else loader.registered_rows(place, 0))


class _AdminLoader(_Loader):
    """super().get_queryset(request) of an admin class are all rows of the model it is registered for, also behind a base class of a package that is
    not installed (ImportExportModelAdmin)."""

    def __init__(self, model, info):
        super().__init__(model)
        self.info = info

    def _manager_of_self(self, node, place):
        """self.model.all_objects of the admin class; the model may have no name for it when a base of a package gives it."""
        if not (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Attribute) and node.value.attr == "model" and self._is_self(node.value.value, place)
                and self._is_admin(place)):
            return None
        return self.info.managers.get(node.attr) if node.attr != "objects" or not self.info.unknown_manager else None

    def _attribute(self, node, file, place, depth):
        manager = self._manager_of_self(node, place)
        return self.rows_of(manager, place, depth) if manager is not None else super()._attribute(node, file, place, depth)

    def registered_rows(self, place, depth):
        manager = self.info.default_manager
        return self.rows_of(manager, place, depth) if manager is not None else unknown()

    def rows_of(self, manager, place, depth):
        cls = self.model.class_info(manager.definition) if manager.definition is not None else None
        return self._rows_of_manager(cls, place, depth) if cls is not None else nothing() if self._plain_manager(manager) else unknown()

    def _framework_rows(self, place, depth):
        return self.registered_rows(place, depth) if self._is_admin(place) else super()._framework_rows(place, depth)

    @staticmethod
    def _is_admin(place):
        return place.cls is not None and place.me is None

    def _super(self, name, node, file, place, depth):
        order = place.cls.mro if place.cls is not None else []
        position = next((index for index, item in enumerate(order) if item == place.owner), len(order))
        later = [item for item in order[position + 1:] if not isinstance(item, ExternalClass) and name in item.own_methods]
        if name == "get_queryset" and self._is_admin(place) and not later:
            return self.registered_rows(place, depth)
        return super()._super(name, node, file, place, depth)
