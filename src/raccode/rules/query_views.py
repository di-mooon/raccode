"""query_views.py - what the list action of a view reads: the serializer get_serializer_class() gives for it, and the single
objects the methods of a serializer take from each row (def get_who(self, order): order.customer.name).

gives_rows(facts, view name, file, line) -> True: some request gets a list of rows, False: every request gets one object, None: not known.
serializer_of_list(facts, view name, file, line) -> the name of the class, "" when it is not known or depends on more than the action.
relations_of_methods(facts, serializer name, file, line) -> [{"name", "line", "many", "model"}]. facts: QueryFacts."""
import ast
import re

from raccode.rules.query_facts import attribute_of, holds_for_list, last_name, last_part, list_value
from raccode.index import QUERYSET_METHODS
from raccode.model.base import ExternalClass
from raccode.model.reach import answers
from raccode.syntax import is_false_constant, keyword_value, own_nodes

UNKNOWN = object()
EVERY = object()
ROW_CACHES = ("__dict__", "fields_cache", "_prefetched_objects_cache")   # where Django keeps what a row has loaded
MAX_HELPERS = 40   # functions read on the way to the rows of one view
MAX_SAME_NAME = 4
MAX_CALLS = 2   # functions between the method and the read: get_who() -> label(order) -> title(order)


LIST_MIXIN = "rest_framework.mixins.ListModelMixin"
LIST_CLASS = re.compile(r"^List\w*APIView$|ListModelMixin$|ModelViewSet$")   # of a package that is not installed here
OWN_SERIALIZER = ("self.get_serializer", "self.serializer_class", "self.get_serializer_class()")


def gives_rows(facts, view_name, file, line):
    cls = facts.class_at(view_name, file, line)
    view = facts.model.django.view(cls) if cls is not None else None
    if view is None and cls is not None and "list" not in methods_of_project(cls) and is_named_list(cls):
        return True   # BulkModelViewSet of a package that is not installed: a ModelViewSet by its name
    if view is None or view.kind not in ("viewset", "api"):
        return None
    if serializes_rows(facts, view):
        return True
    methods, unknown = methods_of_project(cls), None if cls.unknown_base else False
    for name in ("get", "list"):   # the first one of the project decides: get() of a ListAPIView calls list()
        if name in methods and (name == "list" or view.kind == "api"):
            method = methods[name]
            nodes = list(own_nodes(method.node))
            texts = {ast.unparse(item) for item in nodes if isinstance(item, ast.Attribute)}
            if texts & {"self.get_queryset", "self.filter_queryset", "self.queryset"} and not takes_one(nodes):
                return True if name == "list" else None
            if any(is_list_of_base(item) for item in nodes):
                continue   # self.list(request), super().list(request), ModelViewSet.list(self, request)
            is_seen = not method.node.decorator_list and not any(text.split(".")[1] in methods for text in texts if text.startswith("self."))
            return unknown if is_seen and not hands_itself_on(nodes) else None
    if facts.model.is_subclass(cls, LIST_MIXIN) or is_named_list(cls):
        return answers(facts.model, view, "list") is not False
    return unknown


def is_named_list(cls):
    return any(LIST_CLASS.search(item.short_name) for item in cls.mro if isinstance(item, ExternalClass))


def rows_are_serialized(facts, view_name, file, line):
    cls = facts.class_at(view_name, file, line)
    view = facts.model.django.view(cls) if cls is not None else None
    return view is not None and serializes_rows(facts, view)


def methods_of_project(cls):
    return {name: method for name, method in cls.methods.items() if getattr(method, "node", None) is not None}


def is_list_of_base(call):
    """self.list(request), super().get(request), ModelViewSet.list(self, request)"""
    if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute) or call.func.attr not in ("list", "get"):
        return False
    owner = call.func.value
    return is_super(owner) or call.func.attr == "list" and (ast.unparse(owner) == "self" or bool(call.args) and ast.unparse(call.args[0]) == "self")


def takes_one(nodes):
    """get_object_or_404(self.get_queryset(), pk=pk), self.get_queryset().get(pk=pk): every use of the rows takes one of them."""
    read = [item for item in nodes if isinstance(item, ast.Attribute) and ast.unparse(item) in ("self.get_queryset", "self.filter_queryset", "self.queryset")]
    inside = {id(part) for call in nodes if isinstance(call, ast.Call) and (
        last_name(call.func) in ("get_object_or_404", "aget_object_or_404") or isinstance(call.func, ast.Attribute) and call.func.attr in ("get", "aget", "first", "last", "latest", "earliest"))
        for part in ast.walk(call)}
    return all(id(item) in inside for item in read)


def is_super(node):
    return isinstance(node, ast.Call) and last_name(node.func) == "super"


def hands_itself_on(nodes):
    """answer(self, request): another function answers for the view."""
    return any(isinstance(item, ast.Name) and item.id == "self" for call in nodes if isinstance(call, ast.Call) and not is_super(call)
               for item in call.args + [keyword.value for keyword in call.keywords])


def serializes_rows(facts, view):
    """A method that requests reach gives many rows to the serializer of the view."""
    chosen = view.cls.find("get_serializer_class")[1]
    by_action = getattr(chosen, "node", None) is not None and any(isinstance(item, ast.Attribute) and item.attr == "action" for item in ast.walk(chosen.node))
    return any(is_rows_call(facts, call, view, method, by_action and name not in ("list", "get")) and (name not in (view.actions or {}) or answers(facts.model, view, name) is not False)
               for name, method in methods_of_project(view.cls).items() if not has_own_serializer(method) for call in own_nodes(method.node))


def is_rows_call(facts, call, view, method, is_other):
    """self.get_serializer(rows, many=True), OrderSerializer(rows, many=True) of the serializer of the view, also under a name:
    kind = self.get_serializer_class(); [OrderSerializer(row).data for row in rows]
    is_other: get_serializer_class() asks for the action, this one may have a serializer of its own"""
    if not isinstance(call, ast.Call) or keyword_value(call, "data") is not None:
        return False
    made = facts.assigned_value(call.func, method.file) if isinstance(call.func, ast.Name) else None
    is_own = ast.unparse(call.func) in OWN_SERIALIZER or made is not None and ast.unparse(made) in OWN_SERIALIZER
    if last_name(call.func) != last_part(view.serializer or "?") and (is_other or not is_own):
        return False
    many = keyword_value(call, "many")
    if many is not None:
        return not is_false_constant(many)
    given = {item.id for argument in call.args for item in ast.walk(argument) if isinstance(item, ast.Name)}
    targets = [target for parent, _child in facts.around(call, method.file) for target in (
        [parent.target] if isinstance(parent, (ast.For, ast.AsyncFor)) else [part.target for part in getattr(parent, "generators", [])])]
    return any(isinstance(item, ast.Name) and item.id in given for target in targets for item in ast.walk(target))


def has_own_serializer(method):
    """@action(detail=True, serializer_class=LineSerializer)"""
    return any(isinstance(node, ast.Call) and keyword_value(node, "serializer_class") is not None for node in method.node.decorator_list)


def names_loaded_for_itself(facts, view_name, file, line, serializer):
    """The names that code of the project between the rows and the fields fills: get_serializer() of a mixin that reads the related rows
    in bulk, many_init() that gives a list another serializer. EVERY for names that are computed."""
    cls = facts.class_at(view_name, file, line)
    own = cls.find("get_serializer")[1] if cls is not None else None
    found = facts.model.resolve(serializer, file) if serializer else None
    info = facts.model.class_info(found) if found is not None else None
    many = info.find("many_init")[1] if info is not None else None
    if getattr(many, "node", None) is not None and any(
            isinstance(child, ast.Call) and last_name(child.func) not in ("cls", "self", info.short_name) for child in given_children(many.node)):
        return EVERY
    return names_filled_in(own.node) if getattr(own, "node", None) is not None else set()


def names_filled_in(method):
    """prefetch_related_objects(rows, "customer"), row.customer = found[row.customer_id], setattr(row, name, found[key])"""
    names, reads = set(), False
    for node in ast.walk(method):
        if isinstance(node, ast.Call):
            name = last_name(node.func) or ""
            if name.endswith(("select_related", "prefetch_related", "prefetch_related_objects")):
                names.update(item.value.split("__")[0] for item in ast.walk(node) if isinstance(item, ast.Constant) and isinstance(item.value, str))
            reads = reads or name == "in_bulk" or any((keyword.arg or "").endswith("__in") for keyword in node.keywords)
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store) and last_name(node.value) != "self":
            names.add(node.attr)
    computed = [node for node in ast.walk(method) if isinstance(node, ast.Call) and last_name(node.func) == "setattr"
                or isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store) and last_name(node.value) in ROW_CACHES and not isinstance(node.slice, ast.Constant)]
    return EVERY if reads and computed else names


def given_children(method):
    """kwargs["child"] = OrderRowSerializer(), OrderList(child=OrderRowSerializer())"""
    for node in ast.walk(method):
        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Subscript) and isinstance(target.slice, ast.Constant)
                                                and target.slice.value == "child" for target in node.targets):
            yield node.value
        elif isinstance(node, ast.Call):
            yield keyword_value(node, "child")


def paths_loaded_by_helpers(facts, view_name, file, line):
    """The relations a function on the way to the rows loads: Order.objects.full_fetch(), with_customers(rows), super().get_queryset().
    What get_queryset() itself loads is known elsewhere, with the condition it stands under."""
    cls = facts.class_at(view_name, file, line)
    own = [item for item in cls.mro if getattr(item, "own_methods", None) is not None] if cls is not None else []
    methods = [item.own_methods["get_queryset"] for item in own if "get_queryset" in item.own_methods]
    kept = cls.attributes.get("queryset") if cls is not None else None
    pending = [(kept.value, kept.file, 0)] if kept is not None and kept.value is not None else []
    pending += [(method.node, method.file, min(place, 1)) for place, method in enumerate(methods)]
    view = facts.model.django.view(cls) if cls is not None else None
    table = facts.model.django.model(view.model) if view is not None and view.model else None
    asked = {item.attr for node, _file, _depth in pending for item in ast.walk(node) if isinstance(item, ast.Attribute)}
    managers = facts.model.django.own_managers(table.cls) if table is not None else {}
    for manager in [item for name in managers if name in asked for item in managers[name]]:
        method = manager.find("get_queryset")[1] if hasattr(manager, "find") else None
        pending += [(method.node, method.file, 1)] if getattr(method, "node", None) is not None else []
    found, seen = set(), set()
    while pending and len(seen) < MAX_HELPERS:
        node, place, depth = pending.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        for call in ast.walk(node):
            if not isinstance(call, ast.Call):
                continue
            if depth and (last_name(call.func) or "").endswith(("select_related", "prefetch_related", "Prefetch")):
                found.update(item.value for item in ast.walk(call) if isinstance(item, ast.Constant) and isinstance(item.value, str))
            elif isinstance(call.func, ast.Attribute) and last_name(call.func.value) == "self" and isinstance(call.func.value, ast.Name) and depth <= 1:
                method = cls.find(call.func.attr)[1]   # get_queryset() of a base class asks a method the view brings
                pending += [(method.node, method.file, 1)] if getattr(method, "node", None) is not None else []
            elif depth < MAX_CALLS:
                pending += [(function.node, function.file, depth + 1) for function in functions_called(facts, call, place)]
    return found


def functions_called(facts, call, file):
    """The functions of the project a call may reach; by the name alone when the receiver is not known: rows.full_fetch()"""
    found = facts.model.resolve_call(call, file)
    name = call.func.attr if isinstance(call.func, ast.Attribute) else ""
    if found or not name or name in QUERYSET_METHODS:
        return found
    by_name = [facts.model.function_at(node, path) for path in facts.model.files_with(name) if "def " + name in facts.model.source(path)
               for node in ast.walk(facts.model.tree(path) or ast.Module(body=[], type_ignores=[])) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name]
    return [function for function in by_name if function is not None] if len(by_name) <= MAX_SAME_NAME else []


def names_set_by_prefetch(facts, view_name, file, line):
    """Prefetch("notes", queryset=..., to_attr="open_notes"): the names the rows get."""
    cls = facts.class_at(view_name, file, line)
    view = facts.model.django.view(cls) if cls is not None else None
    others = set(view.actions or ()) - {"list"} if view is not None else set()   # what an action of one object loads is not on the rows of the list
    nodes = [method.node for name, method in methods_of_project(cls).items() if name not in others] if cls is not None else []
    kept = cls.attributes.get("queryset") if cls is not None else None
    nodes += [kept.value] if kept is not None and kept.value is not None else []
    return {value.value for node in nodes for call in ast.walk(node) if isinstance(call, ast.Call) and last_name(call.func) == "Prefetch"
            for value in [keyword_value(call, "to_attr")] if isinstance(value, ast.Constant)}


def serializer_of_list(facts, view_name, file, line):
    cls = facts.class_at(view_name, file, line)
    view = facts.model.django.view(cls) if cls is not None else None
    if view is None or getattr(cls.find("get_serializer_class")[1], "node", None) is None:
        return ""
    found = class_of_list(facts, cls, view)
    return last_part(getattr(found, "name", None) or found) if found is not None else ""


def class_of_list(facts, cls, view):
    """The serializer class of the list, as a definition or as its dotted name; None: not known."""
    method = cls.find("get_serializer_class")[1]
    if getattr(method, "node", None) is None:
        return view.serializer
    chosen = Choice(facts, view, method).answer(method.node.body, {})
    if chosen is None or chosen is UNKNOWN:
        return None
    if is_own_serializer(chosen):
        return view.serializer
    definition = facts.model.resolve(chosen, method.file) if isinstance(chosen, (ast.Name, ast.Attribute)) else None
    return definition if definition is not None and definition.kind == "class" else None


def is_own_serializer(node):
    """self.serializer_class, super().get_serializer_class()"""
    return isinstance(node, ast.Attribute) and node.attr == "serializer_class" \
        or isinstance(node, ast.Call) and last_name(node.func) == "get_serializer_class"


class Choice:
    """The statements of get_serializer_class() read for one request: GET of the list."""
    def __init__(self, facts, view, method):
        self.facts, self.view, self.method = facts, view, method

    def answer(self, statements, names):
        """The returned expression, None: the statements end without a return, UNKNOWN: it depends on something else."""
        for statement in statements:
            if isinstance(statement, ast.Return):
                return self.value(statement.value, names)
            if isinstance(statement, ast.If):
                holds = holds_for_list(statement.test)
                if holds is not None:
                    found = self.answer(statement.body if holds else statement.orelse, names)
                    if found is not None:
                        return found
                    continue
            if isinstance(statement, ast.Assign) and len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Name):
                names[statement.targets[0].id] = self.value(statement.value, names)
                continue
            for node in ast.walk(statement):
                if isinstance(node, ast.Return):
                    return UNKNOWN
                if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                    names[node.id] = UNKNOWN
        return None

    def value(self, node, names, depth=0):
        if depth > 6 or node is None:
            return UNKNOWN
        if isinstance(node, ast.Name) and node.id in names:
            return names[node.id]   # a value read before, the names in it are answered
        if isinstance(node, ast.IfExp):
            holds = holds_for_list(node.test)
            return UNKNOWN if holds is None else self.value(node.body if holds else node.orelse, names, depth + 1)
        if isinstance(node, ast.BoolOp):
            return UNKNOWN
        if isinstance(node, ast.Subscript):
            return self.entry(node.value, node.slice, None, names, depth)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get" and node.args:
            return self.entry(node.func.value, node.args[0], node.args[1] if len(node.args) > 1 else None, names, depth)
        return node

    def entry(self, table, key, default, names, depth):
        """classes[self.action], classes.get(self.request.method, OrderSerializer)"""
        rows, wanted = self.table(table, names), list_value(key)
        if rows is None or wanted is None or not all(isinstance(item, ast.Constant) for item in rows.keys):
            return UNKNOWN
        listed = [value for item, value in zip(rows.keys, rows.values) if item.value == wanted]
        return self.value(listed[-1] if listed else default, names, depth + 1)

    def table(self, node, names):
        """The dict display behind a name of the method, of the class or of the module."""
        if isinstance(node, ast.Name) and node.id in names:
            node = names[node.id]
        elif isinstance(node, ast.Attribute) and last_name(node.value) in ("self", "cls"):
            attribute = self.view.cls.attributes.get(node.attr)
            node = attribute.value if attribute is not None and attribute.file == self.method.file else None
        elif isinstance(node, ast.Name):
            definition = self.facts.model.resolve(node, self.method.file)
            kept = definition.node if definition is not None and definition.file == self.method.file else None
            node = kept.value if isinstance(kept, (ast.Assign, ast.AnnAssign)) else kept
        return node if isinstance(node, ast.Dict) else None


def relations_of_methods(facts, serializer_name, file, line):
    cls = facts.class_at(serializer_name, file, line)
    info = facts.model.django.serializer(cls) if cls is not None else None
    table = facts.model.django.model(info.model) if info is not None and info.model else None
    found = {}
    for method in row_methods(cls) if table is not None else ():
        if method.file == file:   # the finding names a line of this file
            for name, read_line in single_objects(facts, method, 0 if method.is_static else 1, table, MAX_CALLS):
                found.setdefault(name, read_line)
    return [{"name": name, "line": read_line, "many": False, "model": table.short_name}
            for name, read_line in sorted(found.items(), key=lambda item: item[1])]


def row_methods(cls):
    """to_representation() and the methods of the SerializerMethodFields: each runs once per row."""
    names = ["to_representation"]
    for attribute in cls.attributes.values():
        call = attribute.value
        if isinstance(call, ast.Call) and last_name(call.func) == "SerializerMethodField":
            given = keyword_value(call, "method_name") or next(iter(call.args), None)
            names.append(given.value if isinstance(given, ast.Constant) else "get_" + attribute.name)
    return [method for method in map(cls.methods.get, names) if getattr(method, "node", None) is not None]


def single_objects(facts, function, place, table, calls):
    """[(relation, line)] of the foreign keys the function reads from the row it gets at that place, also in a function it hands the row to."""
    arguments = [*function.node.args.posonlyargs, *function.node.args.args]
    if place >= len(arguments):
        return []
    row, nodes, found = arguments[place].arg, list(own_nodes(function.node)), []
    if any(isinstance(item, ast.Name) and item.id == row and isinstance(item.ctx, ast.Store) for item in nodes):
        return []
    relations = table.relations
    for item in nodes:
        relation = relations.get(attribute_of(item, row))
        given = [index for index, value in enumerate(item.args) if isinstance(value, ast.Name) and value.id == row] if isinstance(item, ast.Call) else []
        if not (relation is not None and not relation.many or given and calls) or not facts.is_reached_by_list(item, function.node, function.file):
            continue
        if relation is not None:
            found.append((attribute_of(item, row), item.lineno))
            continue
        for callee in facts.model.resolve_call(item, function.file) or ():
            is_bound = callee.cls is not None and not callee.is_static
            found += [(name, item.lineno) for name, _line in single_objects(facts, callee, given[0] + is_bound, table, calls - 1)]
    return found
