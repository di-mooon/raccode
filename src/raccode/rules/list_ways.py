"""list_ways.py - does a list with these rows and this field really go out? The facts between an address and a query per row.

lists_with_field(): the places that answer with a list of many rows of the serializer, the field in it;
is_connected(): an address of the project, followed from the root urls file, leads to the view;
is_field_kept(): the serializers around it do not cut the field out: OrderSerializer(orders, many=True, fields=["id", "total"]);
loads_on_the_way(): the names of relations that functions on the way to the rows load, also outside the view;
is_own_list(): a helper of the view keeps the rows of the visitor: visible_for(self.request.user)."""
import ast
import re

from raccode.model import base
from raccode.model.api import FunctionInfo
from raccode.model.reach import answers
from raccode.model.usage import serializer_uses
from raccode.rules.many_rows import is_asker, returned_values, values_behind
from raccode.rules.query_facts import is_test_path, last_name
from raccode.rules.query_size import MAX_PARENTS, holds_many, keeps_method
from raccode.syntax import is_true_constant, own_nodes

CUTS, MAX_CALLED = ("fields", "only", "include"), 3
COMPUTED_INCLUDE = re.compile(r"\binclude\(\s*\(?\s*(?:f[\"']|import_module\(|[^()\n]*(?:[\"']\s*[%+]|\+\s*[\"']|\.format\()|\w+\([\"'])")   # include(app + ".urls")
INCLUDED_NAME = re.compile(r"\binclude\(\s*\w+\s*[,)]")   # module = app + ".urls"; include(module)
COMPUTED_MODULE = re.compile(r"[\"'](?:%s|\{\w*\})?\.urls[\"']")
LEAVES_OUT = ("exclude", "omit", "exclude_fields")
LOADING_CALLS = ("select_related", "prefetch_related", "Prefetch", "prefetch_related_objects")


def is_connected(facts, cls, action="list"):
    """A path() or a router names the view, or a class below it, and lets the action through."""
    if not cls.decorators and not has_address(facts, {cls.name} | {item.name for item in facts.model.subclasses(cls)}):
        return False
    view = facts.model.django.view(cls)
    return view is None or answers(facts.model, view, action)


def has_address(facts, names):
    """No: no file with addresses speaks of a view with one of the dotted names, or only a urls file that nothing includes."""
    found = [url for url in facts.model.django.urls if url.view in names]
    if found:
        return any(url.full_route is not None or is_included(facts, url.file) for url in found)
    return is_named_with_addresses(facts, {name.rpartition(".")[2] for name in names})


def is_included(facts, file):
    """The file is a root of the addresses, another file speaks of its module: include("shop.urls"), from shop import urls, or modules are included by a
    name that is computed: include(app + ".urls")."""
    texts = {other: facts.model.source(other) for other in facts.model.files if not is_test_path(other)}
    roots = {base.constant_value(item.node) for item in facts.model.django.setting("ROOT_URLCONF")}
    if "urlpatterns" not in texts.get(file, "") or not roots or None in roots:
        return True   # a router in views.py; an application without a site; a root that is computed
    parts = file.removesuffix(".py").removesuffix("/__init__").replace("/", ".").split(".")
    word = re.compile(r"\b{}\b|\bfrom {} import .*\b{}\b".format(re.escape(".".join(parts[-2:])), re.escape(".".join(parts[:-1])) or "\\.", re.escape(parts[-1])))
    return any(isinstance(root, str) and ".".join(parts).endswith(root) for root in roots) or any(
        COMPUTED_INCLUDE.search(text) or INCLUDED_NAME.search(text) and COMPUTED_MODULE.search(text) or other != file and word.search(text) for other, text in texts.items())


def is_named_with_addresses(facts, names):
    """from .views import *; path("orders/", OrderList.as_view()), a router of the project's own, a table of views: ROUTES = [("orders", OrderSet)]."""
    named = re.compile(r"(?<!class )(?<!def )(?<!super\()\b(?:{})\b".format("|".join(sorted(names))))
    for file in facts.model.files:
        text = facts.model.source(file) if not is_test_path(file) else ""
        if named.search(text) and ("urlpatterns" in text or ".register(" in text or is_in_table(facts.model.tree(file), names)):
            return True
    return False


def is_in_table(tree, names):
    """A list, a tuple or a dict holds the view, or the file makes a function of it: OrderList.as_view()."""
    for item in ast.walk(tree) if tree is not None else ():
        held = item.elts if isinstance(item, (ast.List, ast.Tuple)) else item.values if isinstance(item, ast.Dict) else ()
        if isinstance(item, ast.Attribute) and item.attr == "as_view":
            held = [item.value]
        if any(isinstance(value, (ast.Name, ast.Attribute)) and last_name(value) in names for value in held):
            return True
    return False


def lists_with_field(facts, cls, function, names=None, depth=0):
    """Each view or call that gives a list of many rows to the serializer and keeps the field the method fills. names: the field of a serializer that
    stands in this one, function is None then. A list inside a row, the lines of an order, is as short as one parent makes it."""
    if names is None:
        names = names_of_method(cls, function.name) if function is not None else set()
    for item in [cls, *facts.model.subclasses(cls)] if depth < MAX_PARENTS else ():
        if item.key != cls.key and function is not None and not keeps_method(facts, item, function):
            continue
        answer = serializer_uses(facts.model, item)
        for use in answer.uses if answer is not None else ():
            if not is_field_kept(facts, use, names):
                continue
            if use.how == "nested":
                if not use.many and not is_true_constant(base.keyword_value(use.node, "write_only")):
                    yield from lists_with_field(facts, use.parent, None, {use.field} if use.field else set(), depth + 1)
            elif use.many and use.sure is not False and not is_test_path(use.file) and holds_many(facts, use, item):
                yield use


def names_of_method(cls, method):
    """The fields of the serializer that the method fills: get_total() of total = SerializerMethodField(), or of method_name="get_total"."""
    if method == "to_representation":
        return set()   # fills no field of its own
    names = {name for name, item in cls.attributes.items() if isinstance(item.value, ast.Call)
             and any(isinstance(part, ast.Constant) and part.value == method for part in [*item.value.args, *(word.value for word in item.value.keywords)])}
    return names or ({method.removeprefix("get_")} if method.startswith("get_") else set())


def is_field_kept(facts, use, names):
    """The call that makes the serializer names the fields it wants. A list that is computed keeps nothing for sure."""
    if not isinstance(use.node, ast.Call) or not names:
        return True
    for word in CUTS + LEAVES_OUT:
        value = base.keyword_value(use.node, word)
        if isinstance(value, ast.Constant) and value.value is None:
            continue   # fields=None: all of them
        listed = facts.model.django.texts(value, use.file) if value is not None else None
        if value is not None and (listed is None or (names <= set(listed) if word in LEAVES_OUT else not names & set(listed))):
            return False
    return True


def loads_on_the_way(facts, node, file, depth=0, seen=None):
    """{"recipients", "lines__product"}: what the calls in the node, and the functions of the project they call, load."""
    seen, found = seen if seen is not None else set(), set()
    if node is None or id(node) in seen:
        return found
    seen.add(id(node))
    for call in ast.walk(node):
        if not isinstance(call, ast.Call):
            continue
        if last_name(call.func) in LOADING_CALLS:
            found |= {item.value for part in call.args for item in ast.walk(part) if isinstance(item, ast.Constant) and isinstance(item.value, str)}
        elif depth < MAX_CALLED:
            for function in facts.model.resolve_call(call, file) or ():
                found |= loads_on_the_way(facts, getattr(function, "node", None), function.file, depth + 1, seen)
    return found


def loads_of_view(facts, cls):
    """The same for the ways a view takes its rows."""
    kept = cls.attributes.get("queryset")
    found = loads_on_the_way(facts, kept.value, kept.file) if kept is not None and kept.value is not None else set()
    for name in ("get_queryset", "list", "get", "filter_queryset"):
        method = cls.find(name)[1]
        if isinstance(method, FunctionInfo):
            found |= loads_on_the_way(facts, method.node, method.file)
    return found


def is_own_list(facts, function, rows=None):
    """The rows that the function returns, or these rows in it, are of the visitor, through other functions too: visible_for(request.user) with
    Plan.objects.filter(Q(owner=user) | Q(is_system=True)) in it. A subquery on another table says nothing: annotate(liked=Exists(...))."""
    pending, seen = [(function, rows, set(), 0)] if isinstance(function, FunctionInfo) else [], set()
    while pending:
        function, rows, askers, depth = pending.pop()
        if rows is None and (function.key, frozenset(askers)) in seen:
            continue
        seen.add((function.key, frozenset(askers)))
        askers = askers | {target.id for item in own_nodes(function.node) if isinstance(item, ast.Assign) and is_asker(item.value, askers) for target in item.targets if isinstance(target, ast.Name)}
        calls = list(calls_of_rows(values_behind([rows], function.node) if rows is not None else returned_values(function.node), function.node))
        for call in calls:   # grows by the conditions of a filter: filter(Q(owner=user) | Q(shared=True)), filter(owned_by(user))
            if last_name(call.func) in ("filter", "Q"):
                if any(is_asker(item.value, askers) for item in call.keywords):
                    return True
                calls += calls_of_rows(values_behind(call.args, function.node), function.node) if last_name(call.func) == "filter" else []
            elif depth < MAX_CALLED:
                pending += [(called, None, askers_given(called, call, askers), depth + 1) for called in facts.model.resolve_call(call, function.file) or () if isinstance(called, FunctionInfo)]
    return False


def calls_of_rows(values, function):
    """The calls the rows go through, not those inside their arguments: Order.objects.filter(...).order_by("id"), list(rows), mine | shared."""
    pending, seen = list(values), set()
    while pending:
        value = pending.pop()
        if id(value) in seen:
            continue
        seen.add(id(value))
        if isinstance(value, ast.Call):
            yield value
            pending += values_behind(value.args[:1], function) if isinstance(value.func, ast.Name) else [value.func.value] if isinstance(value.func, ast.Attribute) else []
        elif isinstance(value, (ast.Attribute, ast.Subscript)):
            pending.append(value.value)
        elif isinstance(value, ast.BinOp):
            pending += values_behind([value.left, value.right], function)
        elif isinstance(value, ast.IfExp):
            pending += values_behind([value.body, value.orelse], function)


def askers_given(function, call, askers):
    """The parameters of the function that get the visitor."""
    names = [item.name for item in function.parameters if item.name not in ("self", "cls")]
    return {name for name, value in zip(names, call.args) if is_asker(value, askers)} | {item.arg for item in call.keywords if item.arg and is_asker(item.value, askers)}
