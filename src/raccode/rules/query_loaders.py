"""query_loaders.py - what the whole project loads: a relation nobody names in select_related() or prefetch_related() is loaded by nobody.

nobody_loads(facts, table, parts, cls, nodes) -> True: no code of the project that the view cls may run loads the relation parts[-1] of the rows of the
table, though the way of the rows is not known step by step. facts: QueryFacts, table: ModelInfo of the rows, parts: ["lines", "product"],
nodes: what the view and its serializer run, as far as it is known."""
import ast
import builtins

from raccode.model.base import BASE_MANAGER, QUERYSET
from raccode.model.loading import filter_classes
from raccode.model.reach import names_leading_to
from raccode.rules.query_facts import is_test_path, last_name

RELATION_LOADERS = {"select_related", "prefetch_related", "prefetch_related_objects", "aprefetch_related_objects", "Prefetch"}
LOAD_BY_THEMSELVES = ("auto_prefetch", "django_auto_prefetching", "seal", "zen_queries", "django_virtual_models", "query_optimizer", "graphene_django_optimizer")
HOOKS = {"get_queryset", "queryset", "list", "get", "filter_queryset", "paginate_queryset", "get_context_data", "__init__", "retrieve", "save", "create", "update", "all"}   # everybody has them: asked by the class
FEW_NAMES = 20   # more names behind a name than that are not followed
WRAPPED = 3   # helpers of helpers that pass the names on


class LoaderCall:
    """A call that loads relations. texts: the names it says itself, is_dynamic: others come from a variable."""
    def __init__(self, node, file, given):
        self.node, self.file, self.given = node, file, given
        self.name, self.texts = last_name(node.func), paths_in(given)
        self.is_dynamic = any(not isinstance(item, ast.Constant) and not (isinstance(item, ast.Call) and last_name(item.func) == "Prefetch") for item in given)
        self.joins_all = self.name == "select_related" and not node.args and not node.keywords
        self.place = self.names = None


def nobody_loads(facts, table, parts, cls, nodes):
    calls = facts.__dict__.get("loader_calls")
    if calls is None:
        calls = facts.loader_calls = read_loader_calls(facts)
    if calls is False or table is None:
        return False
    owner = table
    for name in parts[:-1]:
        relation = owner.relations.get(name)
        owner = facts.model.django.model(relation.target) if relation is not None and relation.target else None
        if owner is None:
            return False
    relation = owner.relations.get(parts[-1])
    if relation is None:
        return False
    names, said = {parts[-1], parts[-1].removesuffix("_set")}, {name for node in nodes for name in [last_name(node)] if name}
    if any(("_related" in name or "prefetch" in name.lower()) and name not in RELATION_LOADERS for name in said):
        return False   # rows.cached_prefetch_related(): a loader that is not one of Django
    return not any(loads_it(facts, call, names, parts, (table, owner), relation, (cls, said)) for call in calls)


def loads_it(facts, call, names, parts, tables, relation, view):
    """The call may load the relation of the rows of the view."""
    says = any(names & set(path.split("__")) for path in call.texts)
    if not says and not call.is_dynamic and (not call.joins_all or relation.many):
        return False
    if call.place is None:
        function = facts.model.enclosing_function(call.node, call.file)
        call.place = function, function.cls if function is not None else class_around(facts, call.node, call.file)
    if not may_run(facts, *call.place, *view):
        return False
    if call.is_dynamic:
        if says:
            return True
        if call.names is None:
            call.names = names_given(facts, call)
        return call.names is False or any(names & set(path.split("__")) for path in call.names)
    target = row_table(facts, call)
    if target is None:
        return True
    if call.joins_all:
        return is_same(facts, target, tables[0])
    for path in call.texts:
        steps = path.split("__")
        if is_same(facts, target, tables[1]) and steps[0] in names or is_same(facts, target, tables[0]) and steps[:len(parts)] == list(parts):
            return True
        if names & set(steps[1:]):
            return True   # customer__orders__product of other rows: Django may keep them in the same objects
    return False


def row_table(facts, call):
    if not call.name.startswith(("select", "prefetch_related")) or not isinstance(call.node.func, ast.Attribute):
        return None
    rows = facts.model.type_of(call.node.func.value, call.file)
    row = rows.params[0] if rows is not None and rows.params else None
    return facts.model.django.model(row) if row is not None and row.kind == "instance" else None


def has_fetch_mode(facts):
    """Order.objects.fetch_mode(FETCH_PEERS): Django 6.1 reads a relation of all rows at the first question."""
    return any(not is_test_path(file) for file in facts.model.files_with("fetch_mode"))


def may_run(facts, function, holder, cls, said):
    """The view may run the loader: it stands in a class of the view, in a manager, or in a function whose name the view says, itself or through others."""
    if holder is not None:
        steps, known = filter_classes(facts.model, cls)
        if not known or any(getattr(item, "key", None) == holder.key for step in steps for item in step.mro):
            return True   # a filter or the pages of the view, from the settings too
        if any(getattr(item, "key", None) == holder.key for item in cls.mro) or facts.model.is_subclass(holder, BASE_MANAGER) or facts.model.is_subclass(holder, QUERYSET) or holder.unknown_base:
            return True
        if function is None:
            return holder.short_name in said
    if function is None:
        return True
    name = function.name.rpartition(".")[2]
    if name in HOOKS:
        return holder is None or holder.short_name in said
    leading = names_leading_to(facts.model, frozenset({name}))
    return leading is None or bool(({item.rpartition(".")[2] for item in leading} - HOOKS) & said)


def is_same(facts, target, table):
    return target is not None and (target.name == table.name or facts.model.is_subclass(target.cls, table.name) or facts.model.is_subclass(table.cls, target.name))


def read_loader_calls(facts):
    """[LoaderCall] of the code outside the tests; False when a package loads relations by itself."""
    model, found = facts.model, []
    if any(not is_test_path(file) for word in LOAD_BY_THEMSELVES for file in model.files_with(word)):
        return False
    for file in sorted({file for word in RELATION_LOADERS for file in model.files_with(word) if not is_test_path(file)}):
        for node in ast.walk(model.tree(file) or ast.Module(body=[], type_ignores=[])):
            if isinstance(node, ast.Call) and last_name(node.func) in RELATION_LOADERS:
                given = node.args + [item.value for item in node.keywords if item.arg != "queryset"]
                if last_name(node.func) == "Prefetch":
                    given = node.args[:1] + [item.value for item in node.keywords if item.arg in ("lookup", "to_attr")]
                found.append(LoaderCall(node, file, given))
    return found


def class_around(facts, node, file):
    """The class whose body has the node: queryset = Order.objects.select_related("customer")"""
    parent = facts.parent(node, file)
    while parent is not None and not isinstance(parent, ast.ClassDef):
        parent = facts.parent(parent, file)
    return facts.class_at(parent.name, file, parent.lineno) if parent is not None else None


def paths_in(nodes):
    return {item.value for node in nodes for item in ast.walk(node) if isinstance(item, ast.Constant) and isinstance(item.value, str) and item.value.replace("__", "").isidentifier()}


def names_given(facts, call):
    """{names} a call may load whose arguments are variables; False when they come from the fields of a model or from a place nobody can see."""
    function = call.place[0]
    text = ast.unparse(function.node if function is not None else call.node)
    if "_meta" in text or "get_fields" in text:
        return False
    found = names_behind(facts, call.given, function)
    passed = names_passed(facts, function) if function is not None and found is not False else set()
    return False if found is False or passed is False else found | passed | call.texts | (paths_in([function.node]) if function is not None else set())


def names_passed(facts, function):
    """load(rows, ["customer"]) for def load(rows, names): return rows.select_related(*names)"""
    found, seen, pending = set(), set(), {function.name.rpartition(".")[2]} if function.parameters else set()
    for _ in range(WRAPPED):
        more = set()
        for name in sorted(pending - seen - HOOKS):
            seen.add(name)
            for site in facts.model.calls_named(name, tests=False):
                given = site.node.args + [item.value for item in site.node.keywords]
                caller = facts.model.enclosing_function(site.node, site.file)
                found |= paths_in(given)
                if caller is not None and any(isinstance(item, (ast.Name, ast.Starred, ast.Attribute)) for item in given):
                    found |= paths_in([caller.node])
                    more.add(caller.name.rpartition(".")[2])
        pending = more
    return found if not pending - seen - HOOKS else False


def names_behind(facts, given, function):
    """The names in *self.prefetch_fields, *RELATED, *fields; False when one of them is set nowhere."""
    seen, found = set(), set()
    pending = {name for node in given for name in names_read(node)}
    parameters = {item.name for item in function.parameters} if function is not None else set()
    for _ in range(WRAPPED):
        more = set()
        for name in sorted(pending - seen - parameters):
            seen.add(name)
            values = values_of(facts, name)
            if not values:
                return False
            found |= paths_in(values)
            more |= {name for value in values for name in names_read(value)}
        pending = more
        if len(more) > FEW_NAMES:
            return False
    return found if not pending - seen - parameters else False


def names_read(node):
    """The names of an expression, and those getattr(view, "eager_names", ()) reads by a text."""
    texts = {item.args[1].value for item in ast.walk(node) if isinstance(item, ast.Call) and last_name(item.func) == "getattr" and len(item.args) > 1 and isinstance(item.args[1], ast.Constant)}
    return texts | {last_name(item) for item in ast.walk(node) if isinstance(item, (ast.Name, ast.Attribute))} - {"self", "Prefetch", *dir(builtins)}


def values_of(facts, name):
    """What the project assigns to the name or gives under it, wherever that is."""
    kept = facts.__dict__.setdefault("values_by_name", {})
    if name not in kept:
        found = kept[name] = []
        for file in facts.model.files_with(name):
            for node in ast.walk(facts.model.tree(file) or ast.Module(body=[], type_ignores=[])) if not is_test_path(file) else ():
                if isinstance(node, ast.keyword) and node.arg == name:
                    found.append(node.value)
                elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)) and node.value is not None \
                        and name in [last_name(target) for target in (node.targets if isinstance(node, ast.Assign) else [node.target])]:
                    found.append(node.value)
                elif isinstance(node, (ast.For, ast.comprehension)) and last_name(node.target) == name:
                    found.append(node.iter)
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("append", "extend", "add", "update") and last_name(node.func.value) == name:
                    found += node.args
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
                    found.append(node)
    return kept[name]
