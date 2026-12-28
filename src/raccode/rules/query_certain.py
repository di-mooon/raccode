"""query_certain.py - what is proven about a relation that a DRF answer reads for each row, step by step.

open_step_of_view(facts, view name, file, line, serializer name, path) -> "" when every step is proven: a request gets a list, the list goes
through this serializer, the serializer reads the relation of each row, the queryset does not load it. Else the first open step, as a text.
open_step_of_call(facts, call, file, path) -> the same for OrderSerializer(orders, many=True).
is_certain_step(facts, code, node, file) -> the same for a query or a relation in a loop, True or False. facts: QueryFacts; path: customer, lines__product."""
import ast

from raccode.model.api import ClassInfo, FunctionInfo
from raccode.model.loading import filter_classes, loading, queryset_loading
from raccode.model.reach import answers
from raccode.rules.query_facts import RARE, attribute_of, last_name
from raccode.rules.query_loaders import has_fetch_mode, nobody_loads
from raccode.rules.query_size import has_no_sign_of_growth, KEYS, can_be_many, chooses_few, narrows, nodes_of_every_answer, view_has_many
from raccode.rules.query_views import class_of_list
from raccode.syntax import is_true_constant, keyword_value, own_nodes

LIST, SERIALIZER_CLASS = "rest_framework.mixins.ListModelMixin", "rest_framework.serializers.BaseSerializer"
NO_LIST = "whether a request gets a list from this view"
NO_CLASS = "which serializer the list goes through"
NO_READ = "whether the serializer reads it for each row"
NO_ROWS = "what the queryset gives and loads"
SHORT_LIST = "that the rows are more than a short list kept by hand"
ONLY_ONE_ROW = "whether more than one row can come"
FEW_ROWS = "whether the rows can become many"
OWN_ANSWERS = {"to_representation", "__init__", "__new__", "get_fields", "many_init", "fields", "data", "_readable_fields", "build_field", "build_relational_field", "build_nested_field", "get_field_names"}
READS_ROW = {"rest_framework.relations.StringRelatedField", "rest_framework.relations.SlugRelatedField"}
RELATED = READS_ROW | {"rest_framework.relations.PrimaryKeyRelatedField", "rest_framework.relations.HyperlinkedRelatedField"}
DOCUMENTED_BY = ("drf_spectacular.", "drf_yasg.", "django.utils.decorators.method_decorator")
NO_MODEL_ROWS = {"values", "values_list", "raw", "dates", "datetimes"}
KEPT_ROWS = {"all", "filter", "exclude", "order_by", "distinct"}
ROW_STEPS = KEPT_ROWS | {"iterator", "only", "defer", "annotate", "select_related", "prefetch_related", "using", "select_for_update", "reverse", "values", "values_list"}
QUIET_PACKAGES = ("rest_framework.", "django_filters.", "rest_framework_gis.", "django.")   # their filters and pages load no relations
BY_HAND = {"fields_cache", "set_cached_value", "in_bulk", "_prefetched_objects_cache"}   # code that puts a related object into a row
USUAL_KEYWORDS = {"instance", "data", "many", "context", "partial", "read_only", "write_only", "required", "allow_null", "allow_empty", "default", "source", "validators",
                  "error_messages", "help_text", "label", "style", "initial", "min_length", "max_length"}   # of a serializer; fields=("id",) or omit= ask for less than every field
KEEP_FIELDS = ("rest_framework.", "taggit.", "drf_writable_nested.", "rest_flex_fields.", "drf_queryfields.", "django.", "builtins.")   # serializer bases: every declared field stays in the answer
KEEP_LIST = ("rest_framework.", "rest_framework_extensions.", "rest_framework_nested.", "rest_framework_bulk.", "rest_flex_fields.", "drf_spectacular.", "drf_yasg.", "django.", "builtins.")
LONGEST_CHAIN = 30   # calls and names from the loop back to the manager
MAX_NESTED, MAX_REACHED = 6, 60


def open_step_of_view(facts, view_name, file, line, serializer, path, serializer_file=None):
    cls = facts.class_at(view_name, file, line)
    view = facts.model.django.view(cls) if cls is not None else None
    rows = facts.model.django.model(view.model) if view is not None and view.model else None
    if rows is not None and (can_be_many(facts, rows) is False or has_no_sign_of_growth(facts, rows)):
        return SHORT_LIST
    if view is None or not is_list_answered(facts, cls, view):
        return NO_LIST
    chosen = class_of_list(facts, cls, view)
    info = facts.model.django.serializer(chosen) if chosen is not None else None
    if info is None or info.cls.short_name != serializer or serializer_file is not None and info.cls.file != serializer_file or has_own_method(cls, "get_serializer"):
        return NO_CLASS
    is_model, table = rows_of_view(facts, cls, view)
    if not is_model or not is_table_of(facts, info, table):
        return NO_ROWS
    if not reads_each_row(facts, info, path.split("__"), 0):
        return NO_READ
    rows = queryset_loading(facts.model, view, "list")   # new rows: what other code puts by hand into rows it holds is not in them
    table = table or facts.model.django.model(info.model)
    if has_fetch_mode(facts):
        return NO_ROWS
    is_loaded, is_one = rows.loads(path) if rows is not None else None, asks_for_one_row(facts, cls, table)
    has_many = not is_one and view_has_many(facts, cls, table)
    is_free = is_loaded is not True and has_many and nobody_loads(facts, table, path.split("__"), cls, nodes_of_view(facts, cls, info))   # asked last: it reads the loaders of the whole project
    if is_loaded is not False and not is_free or may_load_on_the_way(facts, cls, path.split("__"), is_free) or is_made_with_relations(facts, info):
        return NO_ROWS
    return ONLY_ONE_ROW if is_one else "" if has_many else FEW_ROWS


def open_step_of_call(facts, call, file, path):
    call = facts.own_node(call, file)
    if call is None or keyword_value(call, "data") is not None or asks_for_less(call) or len(call.args) > 1 or not is_true_constant(keyword_value(call, "many")):
        return NO_CLASS
    found = facts.model.resolve(call.func, file)
    info = facts.model.django.serializer(found) if found is not None and found.kind == "class" else None
    if info is None:
        return NO_CLASS
    table = facts.model.django.model(info.model) if info.model else None
    if table is not None and can_be_many(facts, table) is False:
        return SHORT_LIST
    given = call.args[0] if call.args else keyword_value(call, "instance")
    rows = facts.model.type_of(given, file)
    row = rows.params[0] if rows is not None and rows.params else None
    if row is not None and row.kind != "instance" or not is_table_of(facts, info, facts.model.django.model(row) if row is not None else None):
        return NO_ROWS
    if not reads_each_row(facts, info, path.split("__"), 0):
        return NO_READ
    if has_fetch_mode(facts) or is_made_with_relations(facts, info) or sets_relation(facts, [facts.model.enclosing_function(call, file)], path.split("__")):
        return NO_ROWS
    start, steps = chain_of(facts, given, file)
    if takes_one_row(steps, table):
        return ONLY_ONE_ROW
    answer = loading(facts.model, given, file)
    is_plain = answer is not None and answer.by_hand and path not in answer.sometimes and facts.is_plain_query(given, file)
    if not is_plain and (answer is None or answer.loads(path) is not False):
        return NO_ROWS
    return "" if is_manager(facts, start, file, table) and can_be_many(facts, table) and not narrows(facts, table, steps) else FEW_ROWS


def has_own_method(cls, name):
    return isinstance(cls.find(name)[1], FunctionInfo)


def is_list_answered(facts, cls, view):
    """The list() of DRF answers, itself or called by a list() of the project as its last step."""
    if has_other_base(cls, KEEP_LIST) or not facts.model.is_subclass(cls, LIST) or answers(facts.model, view, "list") is False:
        return False
    for name in ("list", "get"):
        method = cls.find(name)[1]
        if method is None and name == "list":
            return False
        if isinstance(method, FunctionInfo) and not ends_in_base(method, name) and not (name == "list" and serializes_own_rows(facts, method)):
            return False
    dispatch = cls.find("dispatch")[1]   # may answer before list(): return Response([])
    return not isinstance(dispatch, FunctionInfo) or not any(isinstance(item, ast.Return) and isinstance(item.value, ast.Call) and last_name(item.value.func) != "dispatch"
                                                             for item in own_nodes(dispatch.node))


def has_other_base(cls, packages):
    """A base class is not known: neither of the project nor of a package whose classes are known to leave the list and its fields alone."""
    return cls.unknown_base and any(isinstance(item, ClassInfo) and any(base is None for base in item.bases)
                                    or not isinstance(item, ClassInfo) and not item.known and not item.name.startswith(packages) for item in cls.mro)


def serializes_own_rows(facts, method):
    """A list() of the project that does what the one of DRF does: page = self.paginate_queryset(self.filter_queryset(self.get_queryset())),
    self.get_serializer(page, many=True), and no code it reaches loads relations."""
    nodes = list(own_nodes(method.node))
    calls = [item for item in nodes if isinstance(item, ast.Call) and ast.unparse(item.func) == "self.get_serializer"]
    if not calls or any(text is None or not text.startswith(DOCUMENTED_BY) for text in method.decorators) or names_a_loader(facts, [method]):
        return False
    if any(isinstance(item, ast.Raise) or isinstance(item, ast.Return) and ".data" not in ast.unparse(item) for item in nodes):
        return False
    values = {}
    for item in nodes:
        if isinstance(item, ast.Assign) and len(item.targets) == 1 and isinstance(item.targets[0], ast.Name):
            values.setdefault(item.targets[0].id, []).append(item.value)
    return all(call.args and is_true_constant(keyword_value(call, "many")) and not asks_for_less(call) and comes_from_view(call.args[0], values, 0) for call in calls)


def comes_from_view(node, values, depth):
    if isinstance(node, ast.Name):
        return depth < MAX_NESTED and node.id in values and all(comes_from_view(value, values, depth + 1) for value in values[node.id])
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
        return False
    if ast.unparse(node.func) == "self.get_queryset":
        return True
    if ast.unparse(node.func) in ("self.filter_queryset", "self.paginate_queryset"):
        return bool(node.args) and comes_from_view(node.args[0], values, depth + 1)
    return node.func.attr in KEPT_ROWS and comes_from_view(node.func.value, values, depth + 1)


def nodes_of_view(facts, cls, info):
    """What the methods and the attributes of the view and of the serializer say, and the functions they call."""
    kept = facts.__dict__.setdefault("nodes_of_views", {})
    if (cls.key, info.cls.key) not in kept:
        methods = [method for owner in (cls, info.cls) for method in owner.methods.values() if isinstance(method, FunctionInfo)]
        values = [attribute.value for owner in (cls, info.cls) for attribute in owner.attributes.values() if getattr(attribute, "value", None) is not None]
        kept[cls.key, info.cls.key] = [node for method in methods for node in reached_nodes(facts, [method]) or ast.walk(method.node)] + [node for value in values for node in ast.walk(value)]
    return kept[cls.key, info.cls.key]


def may_load_on_the_way(facts, cls, names, is_free=False):
    """Between get_queryset() and the answer: a filter, the pages, a method of the view that loads relations or puts them into the rows, or such a step that is not known.
    is_free: no code of the project loads the relation, whatever loaders it calls."""
    kept = facts.__dict__.setdefault("loads_on_the_way", {})
    if cls.key not in kept:
        classes, known = filter_classes(facts.model, cls)
        methods = [cls.find(name)[1] for name in ("filter_queryset", "paginate_queryset", "get_paginated_response", "list")]
        methods += [method for info in classes for item in info.mro if isinstance(item, ClassInfo) for method in item.own_methods.values()]
        methods += steps_of_project(facts) if not known else []
        methods = [method for method in methods if isinstance(method, FunctionInfo)]
        kept[cls.key] = methods, has_outside_step(facts, cls), names_a_loader(facts, methods), names_a_loader(facts, methods, BY_HAND)
    methods, is_outside, loads, fills = kept[cls.key]
    own = cls.find("get_queryset")[1]
    return is_outside or (fills if is_free else loads) or sets_relation(facts, methods + ([own] if isinstance(own, FunctionInfo) else []), names)


def has_outside_step(facts, cls):
    """filter_backends = [ExpandFilterBackend] of a package that is not known: it may load relations."""
    lists = [(attribute.value, attribute.file) for attribute in (cls.attributes.get(name) for name in ("filter_backends", "pagination_class")) if attribute is not None]
    for setting in facts.model.django.setting("REST_FRAMEWORK") if len(lists) < 2 else ():
        if isinstance(setting.node, ast.Dict):
            lists += [(value, setting.file) for key, value in zip(setting.node.keys, setting.node.values)
                      if isinstance(key, ast.Constant) and key.value in ("DEFAULT_FILTER_BACKENDS", "DEFAULT_PAGINATION_CLASS")]
    for value, file in lists:
        for item in value.elts if isinstance(value, (ast.List, ast.Tuple)) else [value]:
            found = facts.model.lookup(item.value) if isinstance(item, ast.Constant) and isinstance(item.value, str) \
                else facts.model.resolve(item, file) if isinstance(item, (ast.Name, ast.Attribute)) else None
            if found is not None and found.external and not found.name.startswith(QUIET_PACKAGES):
                return True
    return False


def is_made_with_relations(facts, info):
    """The model has a from_db() of its own: it may fill a relation of every row."""
    table = facts.model.django.model(info.model) if info.model else None
    return table is not None and isinstance(table.cls.find("from_db")[1], FunctionInfo)


def steps_of_project(facts):
    """Every filter and every page class of the project: one of them is behind a setting that is not known."""
    found = []
    for word in ("filter_queryset", "paginate_queryset", "FilterSet"):
        for file in facts.model.files_with(word):
            for node in ast.walk(facts.model.tree(file) or ast.Module(body=[], type_ignores=[])):
                if isinstance(node, ast.FunctionDef) and (node.name == word or word == "FilterSet" and node.name in ("qs", "filter")):
                    found.append(facts.model.function_at(node, file))
    return found


def reached_nodes(facts, functions):
    """The nodes of the functions and of the ones of the project they call; None when there are too many to follow."""
    pending, seen, nodes = [(function, 0) for function in functions if function is not None], set(), []
    while pending:
        function, depth = pending.pop()
        if function.key in seen:
            continue
        seen.add(function.key)
        if len(seen) > MAX_REACHED:
            return None
        for item in ast.walk(function.node):
            nodes.append(item)
            if isinstance(item, ast.Call) and depth < MAX_NESTED:
                pending += [(callee, depth + 1) for callee in facts.model.resolve_call(item, function.file) or ()]
    return nodes


def names_a_loader(facts, functions, by_hand=None):
    """select_related, prefetch_related_objects, Prefetch or a hand-made cache of a row in the functions or in the ones of the project they call."""
    nodes = reached_nodes(facts, functions)
    if nodes is None:
        return True
    for item in nodes:
        name = item.attr if isinstance(item, ast.Attribute) else item.id if isinstance(item, ast.Name) else ""
        if name in BY_HAND or by_hand is None and ("_related" in name or "prefetch" in name.lower()):
            return True
    return False


def sets_relation(facts, functions, names):
    """order.customer = customers[order.customer_id], setattr(order, name, value): the row gets the relation from other code."""
    nodes = reached_nodes(facts, functions)
    return nodes is None or any(
        isinstance(item, ast.Attribute) and isinstance(item.ctx, ast.Store) and item.attr in names and getattr(item.value, "id", "") != "self"
        or isinstance(item, ast.Call) and last_name(item.func) == "setattr" and len(item.args) > 1 and not (isinstance(item.args[1], ast.Constant) and item.args[1].value not in names)
        for item in nodes)


def ends_in_base(method, name):
    """def list(self, request): ...; return super().list(request), and nothing before it answers or changes the rows."""
    if any(text is None or not text.startswith(DOCUMENTED_BY) for text in method.decorators) or not method.node.body:
        return False
    last = method.node.body[-1]
    call = last.value if isinstance(last, ast.Return) else None
    if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute) or call.func.attr not in (name, "list"):
        return False
    if sum(isinstance(item, (ast.Return, ast.Raise)) for item in own_nodes(method.node)) > 1:
        return False   # an answer before the one of the base
    owner = call.func.value
    is_base = isinstance(owner, ast.Call) and last_name(owner.func) == "super" or name != "list" and isinstance(owner, ast.Name) and owner.id == "self"
    return is_base and not any(isinstance(item, ast.Attribute) and isinstance(item.ctx, ast.Store) and last_name(item.value) == "self" for item in own_nodes(method.node))


def rows_of_view(facts, cls, view):
    """(the list has model instances and no dicts, their ModelInfo or None when the type is not known)"""
    method = cls.find("get_queryset")[1]
    if not isinstance(method, FunctionInfo):
        kept = cls.attributes.get("queryset")
        is_model = kept is not None and kept.value is not None and not NO_MODEL_ROWS & set(steps_of(kept.value))
        return is_model, facts.model.django.model(view.model) if view.model else None
    values = [item.value for item in own_nodes(method.node) if isinstance(item, (ast.Assign, ast.Return, ast.AugAssign)) and item.value is not None]
    if any(NO_MODEL_ROWS & set(steps_of(value)) for value in values):
        return False, None
    rows = facts.model.return_type(method)
    row = rows.params[-1] if rows is not None and rows.kind in ("queryset", "manager") and rows.params else None
    return row is None or row.kind == "instance", facts.model.django.model(row) if row is not None and row.kind == "instance" else None


def steps_of(node):
    """filter, values for Order.objects.filter(...).values("total"): the calls of the chain itself, not those in the arguments."""
    names = []
    while isinstance(node, (ast.Call, ast.Attribute, ast.Subscript)):
        if isinstance(node, ast.Attribute):
            names.append(node.attr)
        node = node.func if isinstance(node, ast.Call) else node.value
    return names


def is_table_of(facts, info, table):
    """The rows are instances of the model of the serializer; a type that is not known (None) says nothing against it."""
    own = facts.model.django.model(info.model) if info.model else None
    return own is not None and (table is None or own.name == table.name or facts.model.is_subclass(table.cls, own.name))


def asks_for_one_row(facts, cls, table):
    """Order.objects.filter(id=self.kwargs["order_id"])"""
    method, kept = cls.find("get_queryset")[1], cls.attributes.get("queryset")
    nodes = nodes_of_every_answer(method.node) if isinstance(method, FunctionInfo) else ast.walk(kept.value) if kept is not None and kept.value is not None else ()
    return takes_one_row(nodes, table)


def takes_one_row(nodes, table):
    """filter(pk=1), filter(Q(id__exact=key)), filter(number=number) of a unique column, filter(**names), rows[:50]: the code bounds the rows"""
    for node in nodes:
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice) and node.slice.upper is not None:
            return True
        if isinstance(node, ast.Call) and last_name(node.func) in ("filter", "Q"):
            for item in node.keywords:
                name = (item.arg or "pk").removesuffix("__exact").removesuffix("__iexact")
                field = table.fields.get(name) if table is not None else None
                if name in KEYS or field is not None and field.unique:
                    return True
    return False


def chain_of(facts, node, file):
    """(the manager a chain of query steps starts from or None, the nodes of the chain, names followed)"""
    found = []
    for _ in range(LONGEST_CHAIN):
        if isinstance(node, ast.Name):
            node = facts.assigned_value(node, file)
        elif isinstance(node, ast.Subscript):
            found.append(node)
            node = node.value
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ROW_STEPS:
            found += [node] + [item for argument in node.args for item in ast.walk(argument)]
            node = node.func.value
        else:
            break
    return node, found


# ---------- does the serializer read the relation of each row ----------
def reads_each_row(facts, info, parts, depth):
    """A field that every answer has reads parts[0] of the row, then parts[1] of that one: customer = CustomerSerializer()."""
    if depth > MAX_NESTED or not is_standard(facts, info) or sets_relation(facts, own_functions(info), parts):
        return False
    table = facts.model.django.model(info.model) if info.model else None
    if table is None or not is_django_relation(table, parts[0]):
        return False
    for field in fields_of_every_answer(facts, info).values():
        if field.write_only is not False:
            continue
        if last_name(field.node.func) == "SerializerMethodField" if field.declared and field.node is not None else False:
            if len(parts) == 1 and is_read_by_method(facts, info.cls, field, parts[0]):
                return True
            continue
        if field.declared and field.source is None and keyword_value(field.node, "source") is not None:
            continue   # source=NAME
        steps = (field.source or field.name).split(".")
        if steps[:len(parts)] == parts and len(steps) > len(parts):
            if field.class_name is not None and field.class_name.startswith("rest_framework.") and is_path_of_relations(facts, table, parts):
                return True
        elif steps == parts:
            if is_path_of_relations(facts, table, parts) and is_row_read(facts, field, table_behind(facts, table, parts[:-1]), parts[-1], has_depth(info)):
                return True
        elif parts[:len(steps)] == steps:
            nested = serializer_behind(facts, field)
            if nested is not None and not asks_for_less(field.node) and is_path_of_relations(facts, table, steps) and reads_each_row(facts, nested, parts[len(steps):], depth + 1):
                return True
    return False


def asks_for_less(call):
    """OrderSerializer(orders, many=True, fields=("id", "total")): a keyword that is not one of every serializer."""
    return any(item.arg not in USUAL_KEYWORDS for item in call.keywords) if isinstance(call, ast.Call) else False


def own_functions(info):
    return [method for method in info.cls.methods.values() if isinstance(method, FunctionInfo)]


def is_standard(facts, info):
    """Every answer of the class has all its fields: no code of the project between the row and the answer."""
    if has_other_base(info.cls, KEEP_FIELDS) or any(not keeps_fields(facts, info.cls.methods[name]) for name in OWN_ANSWERS & set(info.cls.methods)):
        return False
    meta = info.meta.attributes if info.meta is not None else {}
    return "list_serializer_class" not in meta and not {"serializer_related_field", "default_list_serializer_class"} & set(info.cls.attributes)


def fields_of_every_answer(facts, info):
    """The fields of the class; of a list that is computed (fields = Base.Meta.fields + [...]) those the class itself declares: DRF demands them in it."""
    if info.fields is not None:
        return info.fields
    own = {name for name, attribute in info.cls.own_attributes.items() if attribute.owner.key == info.cls.key}
    if info.exclude is None or not own:
        return {}
    above = {name for item in info.cls.mro[1:] if isinstance(item, ClassInfo) for name in item.own_attributes}   # DRF demands only those no base class has
    return {name: field for name, field in facts.model.django.declared_fields(info.cls).items() if name in own - above}


def keeps_fields(facts, method):
    """An __init__() that leaves the fields alone; a to_representation() that starts from the answer of DRF for the same row."""
    if method.name not in ("__init__", "to_representation") or method.decorators:
        return False
    if method.name == "__init__":
        return changes_fields_when_asked(facts, method)
    if names_a_loader(facts, [method]):
        return False
    nodes = reached_nodes(facts, [method])
    if nodes is None or any(names_the_fields(item) for item in nodes):
        return False
    names = [item.arg for item in method.node.args.args]
    return any(isinstance(item, ast.Call) and isinstance(item.func, ast.Attribute) and item.func.attr == "to_representation" and isinstance(item.func.value, ast.Call)
               and last_name(item.func.value.func) == "super" and [getattr(value, "id", "") for value in item.args] == names[1:2]
               for item in nodes_of_every_call(method.node.body))


def changes_fields_when_asked(facts, method):
    """fields = kwargs.pop("fields", None); if fields is not None: self.fields.pop(name): an answer nobody asked otherwise for has every field."""
    names = {target.id for item in ast.walk(method.node) if isinstance(item, ast.Assign) and is_asked_value(item.value) for target in item.targets if isinstance(target, ast.Name)}
    asked = {id(node) for item in ast.walk(method.node) if isinstance(item, ast.If) and is_asked_for(item.test, names) for statement in item.body for node in ast.walk(statement)}
    free = [item for item in ast.walk(method.node) if id(item) not in asked]
    called = [callee for item in free if isinstance(item, ast.Call) for callee in facts.model.resolve_call(item, method.file) or ()]
    nodes = reached_nodes(facts, called)
    return nodes is not None and not any(names_the_fields(item) for item in free + nodes)


def is_asked_value(node):
    """kwargs.pop("fields", None), request.query_params.get("fields")"""
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute) or node.func.attr not in ("pop", "get", "getlist"):
        return False
    if len(node.args) > 1 and not (isinstance(node.args[1], ast.Constant) and not node.args[1].value):
        return False   # with a default of its own the name is always set
    return last_name(node.func.value) in ("kwargs", "query_params", "GET")


def is_asked_for(test, names):
    """True only when the caller or the address of the page gives more than usual: if fields, if fields is not None, if expand and request."""
    if isinstance(test, ast.BoolOp):
        return (any if isinstance(test.op, ast.And) else all)(is_asked_for(item, names) for item in test.values)
    if isinstance(test, ast.NamedExpr):
        return is_asked_value(test.value)
    if isinstance(test, ast.Compare):
        return len(test.ops) == 1 and isinstance(test.ops[0], ast.IsNot) and getattr(test.comparators[0], "value", "") is None and is_asked_for(test.left, names)
    return isinstance(test, ast.Name) and test.id in names or is_asked_value(test)


def names_the_fields(node):
    return isinstance(node, ast.Attribute) and node.attr in ("fields", "_declared_fields", "exclude")


def is_django_relation(table, name):
    relation = table.relations.get(name)
    if relation is None or relation.kind == "generic":
        return False
    field = relation.field
    return field is None or field.class_name is None or field.class_name.startswith(("django.", "taggit."))


def table_behind(facts, table, names):
    for name in names:
        relation = table.relations.get(name) if table is not None else None
        table = facts.model.django.model(relation.target) if relation is not None and relation.target else None
    return table


def is_path_of_relations(facts, table, names):
    for index, name in enumerate(names):
        owner = table_behind(facts, table, names[:index])
        if owner is None or not is_django_relation(owner, name):
            return False
    return True


def has_depth(info):
    """class Meta: depth = 1: a foreign key without a field of its own is answered as a whole object."""
    given = info.meta.attributes.get("depth") if info.meta is not None else None
    return given is not None and isinstance(given.value, ast.Constant) and bool(given.value.value)


def is_row_read(facts, field, table, name, is_deep=False):
    """The field of a relation asks the database for the related rows; the key alone (PrimaryKeyRelatedField of a foreign key) does not."""
    if table is None:
        return False
    is_many = table.relations[name].many
    if not field.declared:
        return is_many or is_deep
    if serializer_behind(facts, field) is not None:
        return not asks_for_less(field.node) and is_many is is_true_constant(keyword_value(field.node, "many"))
    if field.class_name == "taggit.serializers.TagListSerializerField":
        return is_many
    if field.class_name not in RELATED:
        return False
    return is_many if is_true_constant(keyword_value(field.node, "many")) else not is_many and field.class_name in READS_ROW


def serializer_behind(facts, field):
    if not field.declared or not field.class_name:
        return None
    return facts.model.django.serializer(field.class_name)


def is_read_by_method(facts, cls, field, name):
    """def get_who(self, order): return order.customer.name: read in every call, not after a condition."""
    given = keyword_value(field.node, "method_name") or next(iter(field.node.args), None)
    method = cls.methods.get(given.value if isinstance(given, ast.Constant) else "get_" + field.name)
    if method is None or method.decorators or len(method.node.args.args) < 2:
        return False
    row = method.node.args.args[1].arg
    if any(isinstance(item, ast.Name) and item.id == row and isinstance(item.ctx, ast.Store) for item in ast.walk(method.node)):
        return False
    return any(attribute_of(item, row) == name for item in nodes_of_every_call(method.node.body))


def nodes_of_every_call(body):
    """The nodes that run in every call of the function: up to the first statement that may leave it, without the branches."""
    for statement in body:
        if isinstance(statement, (ast.If, ast.While)):
            yield from nodes_without_choice(statement.test)
        elif isinstance(statement, (ast.For, ast.AsyncFor)):
            yield from nodes_without_choice(statement.iter)
        elif isinstance(statement, (ast.With, ast.AsyncWith)):
            yield from nodes_of_every_call(statement.body)
        elif not isinstance(statement, (ast.Try, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Match)):
            yield from nodes_without_choice(statement)
        if any(isinstance(item, (ast.Return, ast.Raise)) for item in ast.walk(statement)):
            return


def nodes_without_choice(node):
    """Not the right side of «and» and «or», not the branches of «a if b else c», not what a lambda or a comprehension runs per item."""
    pending = [node]
    while pending:
        item = pending.pop()
        yield item
        if isinstance(item, ast.BoolOp):
            pending.append(item.values[0])
        elif isinstance(item, ast.IfExp):
            pending.append(item.test)
        elif isinstance(item, ast.Assert):
            pending.append(item.test)
        elif isinstance(item, ast.Compare):   # 0 < a < b: b is not read when 0 < a is false
            pending += [item.left, item.comparators[0]]
        elif isinstance(item, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            pending.append(item.generators[0].iter)
        elif not isinstance(item, ast.Lambda):
            pending.extend(ast.iter_child_nodes(item))


# ---------- a query in a loop ----------
def is_certain_step(facts, code, node, file):
    """The query of the loop runs in every pass, a pass per row of a table that requests fill, and nothing else in the pass holds it there."""
    node = facts.own_node(node, file)
    if node is None or not runs_in_every_pass(facts, node, file):
        return False
    step = facts.step(node, file) if code == "QUERY_IN_LOOP" else facts.row_read(node, file)
    if step is None or step.passes != "grows" or step.heavy or step.foreign or step.contexts and set(step.contexts) <= RARE:
        return False
    if code == "N_PLUS_ONE":
        return bool(step.relation) and step.loaded is False and not step.by_hand and not step.parent \
            and is_asked(facts, node, file) and not is_filled_before(facts, node, file) and goes_over_table(facts, node, file)
    if is_made_in_passing(facts, node, file) or may_be_prefetched(facts, node, file) or has_own_answer(facts, step.table, node) or not goes_over_table(facts, node, file):
        return False
    return bool(step.runs and step.database) and not (step.of_row or step.upsert or step.transaction or step.needed or step.own_logic)


def is_asked(facts, node, file):
    """order.lines alone builds a manager and asks nothing."""
    table = facts.row_table(node.value, file)
    relation = table.relations.get(node.attr) if table is not None else None
    return relation is not None and (not relation.many or isinstance(facts.parent(node, file), ast.Attribute))


def is_filled_before(facts, node, file):
    """for order in orders: order.customer = customers[order.customer_id], or a from_db() that does it"""
    table = facts.row_table(node.value, file)
    return isinstance(table.cls.find("from_db")[1], FunctionInfo) or sets_relation(facts, [facts.model.enclosing_function(node, file)], [node.attr])


def has_own_answer(facts, name, node):
    """The manager of the project has a get() of its own: it may keep the rows."""
    table = facts.model.django.model(name) if name else None
    return table is not None and isinstance(node.func, ast.Attribute) and any(
        isinstance(cls.find(node.func.attr)[1], FunctionInfo) for cls in facts.manager_classes(table) if isinstance(cls, ClassInfo))


def may_be_prefetched(facts, node, file):
    """ticket.programs.first(): a prefetched relation of a table with an ordering answers it without a query."""
    rows = node.func.value if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "first" else None
    if isinstance(rows, ast.Call) and last_name(rows.func) == "all" and isinstance(rows.func, ast.Attribute):
        rows = rows.func.value
    read = facts.row_read(rows, file) if isinstance(rows, ast.Attribute) else None
    return read is not None and bool(read.relation) and read.loaded is not False


def is_short_loop(facts, node, file):
    """The loop next to the node goes over a table somebody keeps by hand, over the rows of one parent or over chosen rows."""
    node = facts.own_node(node, file)
    loops = facts.loops(node, file) if node is not None else []
    if not loops or loops[0][2] is None:
        return False
    start, steps = chain_of(facts, facts.queryset_behind(loops[0][2], file), file)
    table = table_of(facts, loops[0][2], file) or table_of(facts, start, file)
    return table is not None and (can_be_many(facts, table) is False or chooses_few(facts, table, steps))


def goes_over_whole_table(facts, node, file):
    """The loop next to the node goes over a table by a query of the same function that leaves many rows: Line.objects.all(),
    filter(status="open"), filter(created__gte=day); not one parent, not a slice, not a short table. That the table is large is not proven."""
    node = facts.own_node(node, file)
    loops = facts.loops(node, file) if node is not None else []
    if not loops or loops[0][2] is None:
        return False
    start, steps = chain_of(facts, facts.queryset_behind(loops[0][2], file), file)
    table = table_of(facts, start, file) if isinstance(start, ast.Attribute) else None
    return table is not None and is_manager(facts, start, file, table) and can_be_many(facts, table) is not False \
        and not narrows(facts, table, steps) and not takes_one_row(steps, table)


def table_of(facts, node, file):
    """The table of the rows of a queryset, a manager or a list."""
    rows = facts.model.type_of(node, file) if node is not None else None
    row = rows.params[0] if rows is not None and rows.params else None
    return facts.model.django.model(row) if row is not None and row.kind == "instance" else None


def is_made_in_passing(facts, node, file):
    """for job in create_jobs(rows): each pass also runs a step of the function of the project behind the loop."""
    source = facts.queryset_behind(facts.loops(node, file)[0][2], file)
    return isinstance(source, ast.Call) and any(isinstance(item, (ast.Yield, ast.YieldFrom)) for callee in facts.model.resolve_call(source, file) or ()
                                                for item in ast.walk(callee.node))


def goes_over_table(facts, node, file):
    """The loop next to the node goes over the rows of a table by a query of the same function that no parent narrows:
    Order.objects.filter(open=True), not filter(customer=customer), not rows another function has chosen."""
    source = facts.loops(node, file)[0][2]
    node, steps = chain_of(facts, facts.queryset_behind(source, file), file) if source is not None else (None, [])
    table = table_of(facts, node, file) if isinstance(node, ast.Attribute) else None
    return table is not None and is_manager(facts, node, file, table) and bool(can_be_many(facts, table)) and not narrows(facts, table, steps) \
        and not takes_one_row(steps, table)


def is_manager(facts, node, file, table):
    """Order.objects, not customer.orders"""
    return isinstance(node, ast.Attribute) and (node.attr == "objects" or node.attr in table.managers) and node.attr not in table.relations


def runs_in_every_pass(facts, node, file):
    """No condition, no handler and no earlier continue, break or return stands between the start of the pass and the node."""
    loops = facts.loops(node, file)
    if not loops:
        return False
    child = node
    for parent, inner in facts.around(node, file):
        child = inner
        if parent is loops[0][0]:
            break
        if isinstance(parent, (ast.If, ast.IfExp, ast.While)) and child is not parent.test or isinstance(parent, (ast.ExceptHandler, ast.Lambda, ast.match_case)):
            return False
        if isinstance(parent, ast.BoolOp) and child is not parent.values[0] or isinstance(parent, ast.Assert) and child is not parent.test \
                or isinstance(parent, ast.Compare) and child not in (parent.left, parent.comparators[0]) or isinstance(parent, ast.Try) and child in parent.orelse:
            return False
        if leaves_before(parent, child):
            return False
    loop = loops[0][0]
    if isinstance(loop, (ast.For, ast.AsyncFor)):
        ends = any(isinstance(item, (ast.Break, ast.Return)) for item in ast.walk(loop) if item not in loop.orelse)
        return child in loop.body and not ends and not leaves_before(loop, child)
    if isinstance(loop, ast.GeneratorExp):   # next(...), any(...) stop early, a generator nobody reads never runs
        taker = facts.parent(loop, file)
        if not isinstance(taker, ast.Call) or loop not in taker.args or last_name(taker.func) not in ("list", "tuple", "set", "sorted", "sum", "min", "max", "join", "dict", "Counter"):
            return False
    return isinstance(loop, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)) and not any(generator.ifs for generator in loop.generators)


def leaves_before(parent, child):
    """if not order.open: continue"""
    block = next((part for part in (getattr(parent, name, None) for name in ("body", "orelse", "finalbody")) if isinstance(part, list) and child in part), [])
    return any(isinstance(item, (ast.Continue, ast.Break, ast.Return, ast.Raise)) for earlier in block[:block.index(child) if block else 0] for item in ast.walk(earlier))
