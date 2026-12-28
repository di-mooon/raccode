"""list_length.py - how long is the list whose rows run the query of a serializer method or of an admin column.

LONG: the rows are a table that requests, tasks or signals fill, all of it or a part that grows with it. SHORT: a table the staff or a migration fills, the few
rows of one parent or of one visitor, a slice or a page of at most ten rows, one object. None: the code proves neither."""
import ast
import re

from raccode.model.api import FunctionInfo
from raccode.model.growth import table_growth
from raccode.model.rows import _page_size
from raccode.model.usage import serializer_uses
from raccode.rules.list_ways import is_field_kept, names_of_method
from raccode.rules.long_lists import is_filled_by_use, is_lookup, is_record_of_events, long_rows
from raccode.rules.many_rows import HANDFUL, MANY_ROWS
from raccode.rules.query_facts import is_test_path, last_name
from raccode.rules.query_proofs import facts_of_project
from raccode.rules.query_size import MADE_BY, TENANTS, WORDS, can_be_many, chooses_few, is_hand_kept, is_narrowed_by_filter, keeps_method, leaves_few, view_has_many
from raccode.rules.way_of_rows import cut_of, ways_to
from raccode.syntax import constant_value, own_nodes

LONG, SHORT = "long", "short"
KEEPS_MANY = {"all", "order_by", "exclude", "select_related", "prefetch_related", "annotate", "distinct", "only", "defer", "using", "reverse", "alias"}
ROWS_OF_SHORT_LIST = 10   # orders[:10], page_size = 6
MAX_NESTING = 4
OF_LIBRARY = {"many", "read_only", "write_only", "source", "context", "required", "allow_null", "data", "instance", "partial", "default", "label", "help_text", "validators"}
FIELDS_DROPPED = re.compile(r"\bfields\b[\s\S]*(?:\.pop\(|\bdel\b|\bif\b)|(?:\.pop\(|\bdel\b)[\s\S]*\bfields\b")
REFUSAL = re.compile(r"PermissionDenied|Forbidden|FORBIDDEN|\b403\b")


def length_of_list(repository_index, node, file):
    facts = facts_of_project(repository_index)
    node = facts.own_node(node, file) if facts.model.tree(file) is not None else None
    function = facts.model.enclosing_function(node, file) if node is not None else None
    while function is not None and function.cls is None and function.outer is not None:
        function = function.outer
    if function is None or function.cls is None:
        return None
    family = {function.cls.key, *(item.key for item in facts.model.subclasses(function.cls))}
    lists = [item for item in facts.model.django.admin if item.cls is not None and item.cls.key in family and item.model]
    if lists:
        return longest_of([length_of_admin(facts, item) for item in lists])
    return length_of_serialized(facts, function.cls, function) if fills_field(function) else None


def fills_field(function):
    """Not get_sent_at() next to sent_at = DateTimeField(source="delivery.sent_at"): nobody calls the method."""
    field = function.cls.attributes.get(function.name.removeprefix("get_")) if function.name.startswith("get_") else None
    kind = last_name(field.value.func) if field is not None and isinstance(field.value, ast.Call) else None
    return kind is None or not kind.endswith("Field") or "Method" in kind


def longest_of(answers):
    """One long list is enough; short only when each of them is."""
    return LONG if LONG in answers else SHORT if answers and set(answers) == {SHORT} else None


def length_of_admin(facts, item):
    attribute = item.cls.attributes.get("list_per_page")
    size = getattr(attribute.value, "value", None) if attribute is not None else None
    if isinstance(size, int) and size <= ROWS_OF_SHORT_LIST:
        return SHORT
    return length_of_table(facts, facts.model.django.model(item.model))


def length_of_table(facts, table):
    if table is None:
        return None
    if is_filled_by_use(facts, table):
        return LONG if can_be_many(facts, table) else None
    growth = table_growth(facts.model, table.name)
    return SHORT if is_hand_kept(table) or growth is not None and growth.kind == "reference" else None


def length_of_serialized(facts, cls, function, depth=0, names=None):
    """names: the fields the method fills, or the field of the parent that holds the serializer."""
    answers, names = [], names if names is not None else names_of_method(cls, function.name)
    for item in [cls, *facts.model.subclasses(cls)] if depth < MAX_NESTING else ():
        if item.key != cls.key and not (keeps_method(facts, item, function) if function is not None else keeps_names(facts, item, names)):
            continue
        found = serializer_uses(facts.model, item)
        for use in found.uses if found is not None else ():
            if is_test_path(use.file) or use.serializer != item.name or not is_field_kept(facts, use, names):
                continue   # a use of a class below comes with that class, which may leave the field out
            if chooses_fields(use, item):
                answers.append(None)
            elif use.how == "nested":
                answers.append(length_of_serialized(facts, use.parent, None, depth + 1, {use.field} if use.field else set()))
            else:
                answers.append(length_of_use(facts, use, item))
        if found is None or not found.complete:
            answers.append(None)
    return longest_of(answers)


def keeps_names(facts, cls, names):
    """class ListSerializer(OrderSerializer) with customer = ShortCustomerSerializer(): the field of the base is gone there."""
    info = facts.model.django.serializer(cls)
    return not names & set(cls.own_attributes) and info is not None and (info.fields is None or not names or bool(names & set(info.fields)))


def chooses_fields(use, cls):
    """UserSerializer(profile="compact") with a get_fields() or an __init__() of the project that drops fields: which are left is not read here."""
    given = use.node.keywords if isinstance(use.node, ast.Call) else ()
    if all(item.arg in OF_LIBRARY for item in given):
        return False
    methods = [part.methods.get(name) for part in cls.mro if getattr(part, "methods", None) for name in ("get_fields", "__init__")]
    return any(FIELDS_DROPPED.search(ast.unparse(method.node)) for method in methods if getattr(method, "node", None) is not None)


def length_of_use(facts, use, cls):
    is_list = use.many or use.how == "view" and use.action == "list" and use.many is None   # list() of the project answers with many rows too
    if use.many is False:
        return SHORT
    if not is_list or use.sure is False:
        return None
    info, view = facts.model.django.serializer(cls), use.view.cls if use.view is not None else None
    table = facts.model.django.model(info.model) if info is not None and info.model else None
    table = table or (facts.model.django.model(use.view.model) if view is not None and use.view.model else None) or long_rows(facts).table(use.rows, use.file)
    page = _page_size(facts.model, view) or usual_page(facts, view) if view is not None and use.how == "view" else None
    size = facts.size(use.rows, use.file) if use.rows is not None else None
    if page is not None and page <= ROWS_OF_SHORT_LIST or isinstance(size, int) and size <= ROWS_OF_SHORT_LIST:
        return SHORT
    length = length_of_table(facts, table)
    if length != LONG:
        return length
    if use.how == "view" and page is not None and names_pages(view):
        return LONG
    return length_of_view(facts, view, table) if use.how == "view" else length_of_rows(facts, use.rows, use.function, use.file, table)


def usual_page(facts, cls):
    """PAGE_SIZE of the settings for a view that names no pages of its own; the largest when several settings files set it."""
    if cls is None or "pagination_class" in cls.attributes:
        return None
    sizes = {constant_value(value) for setting in facts.model.django.setting("REST_FRAMEWORK") if isinstance(setting.node, ast.Dict)
             for key, value in zip(setting.node.keys, setting.node.values) if constant_value(key) == "PAGE_SIZE"}
    return max(sizes) if sizes and all(isinstance(size, int) for size in sizes) else None


def names_pages(cls):
    """pagination_class = PagesOfHundred in the view itself: whoever wrote it expects more rows than fit in one answer."""
    kept = cls.attributes.get("pagination_class")
    return kept is not None and kept.value is not None and not (isinstance(kept.value, ast.Constant) and kept.value.value is None)


def length_of_view(facts, cls, table):
    """Each return of get_queryset() is a list of its own: the staff gets the whole table, a visitor his rows."""
    if any(getattr(item, "short_name", "") == "NestedViewSetMixin" for item in cls.mro) or is_narrowed_by_filter(facts, cls, table):
        return None
    method = cls.find("get_queryset")[1]
    if not isinstance(method, FunctionInfo):
        return LONG if view_has_many(facts, cls, table) else None
    answers = [item.value for item in own_nodes(method.node) if isinstance(item, ast.Return) and item.value is not None and not is_empty_list(item.value)]
    return longest_of([length_of_rows(facts, value, method, method.file, table) for value in answers]) or (LONG if view_has_many(facts, cls, table) else None)


def is_empty_list(value):
    return isinstance(value, ast.Call) and last_name(value.func) == "none"


def length_of_rows(facts, rows, function, file, table):
    if rows is None:
        return None
    cut = cut_of(rows, function.node) if function is not None else None
    if cut is not None and cut <= ROWS_OF_SHORT_LIST:
        return SHORT
    ways = ways_to(rows, function.node) if function is not None else []
    answers = [length_of_way(facts, root, steps, function, file, table) for root, steps in ways if not any(last_name(step.func) == "none" for step in steps)]
    if answers:
        return longest_of(answers)
    return length_of_found(facts, rows, file, table)


def length_of_way(facts, root, steps, function, file, table):
    """The steps narrow the rows to the visitor, to one parent, or not at all."""
    askers = askers_of(function)
    if any(is_of_asker(step, askers) for step in steps) or any(ast.unparse(root).startswith(asker + ".") for asker in askers) and not is_whole(facts, root, function, file):
        return LONG if is_log_of_events(table) else SHORT
    if chooses_few(facts, table, steps):
        found = long_rows(facts).parents_asked(table, steps)
        parent = facts.model.django.model(found[0].target) if found and found[0].target else None
        is_crowd = found and long_rows(facts).of_parent(table, parent, steps, found[0]).why == "a crowd"
        return SHORT if not is_crowd else None if is_refused_to_some(facts, table) else LONG   # the comments of a post
    if is_whole(facts, root, function, file):
        return LONG if all(is_plain(facts, step, table) for step in steps) else None
    return length_of_found(facts, root, file, table) if all(is_plain(facts, step, table) for step in steps) else None


def length_of_found(facts, rows, file, table):
    found = long_rows(facts).rows(rows, file)
    if found.why == "a crowd":
        return None if is_refused_to_some(facts, table) else LONG
    if found.kind == HANDFUL:
        return SHORT
    return LONG if found.kind == MANY_ROWS or facts.size(rows, file) in ("grows", "rows") else None


def is_whole(facts, root, function, file, depth=0):
    """Order.objects, self.queryset and super().get_queryset() of a view with queryset = Order.objects.all()."""
    if isinstance(root, ast.Attribute) and root.attr in ("objects", "_default_manager"):
        return True
    is_kept = isinstance(root, ast.Attribute) and ast.unparse(root) == "self.queryset" or isinstance(root, ast.Call) and last_name(root.func) == "get_queryset"
    if not is_kept or depth or function is None or function.cls is None:
        return False
    if isinstance(root, ast.Call) and any(isinstance(cls.find("get_queryset")[1], FunctionInfo) and cls.key != function.cls.key for cls in function.cls.mro[1:] if hasattr(cls, "find")):
        return False   # the class above narrows the rows itself
    kept = function.cls.attributes.get("queryset")
    if kept is None or kept.value is None:
        return False
    start, steps = kept.value, []
    while isinstance(start, ast.Call) and isinstance(start.func, ast.Attribute):
        steps, start = [*steps, start], start.func.value
    return is_whole(facts, start, function, file, depth + 1) and not any(last_name(step.func) in ("filter", "none") for step in steps)


def is_plain(facts, step, table):
    """The step leaves many rows: order_by(), exclude(), filter(status="open"); not filter(query) with rows picked elsewhere, nor a step of the project."""
    name = last_name(step.func)
    if name != "filter":
        return name in KEEPS_MANY
    if any(item.arg is None for item in step.keywords) or any(not is_union(item) for item in step.args):
        return False
    return not any(leaves_few(facts, table, item) for item in step.keywords)


def is_union(node):
    """Q(is_public=True) | Q(owner=user): one of the parts is many."""
    return isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr)


def askers_of(function):
    users = {"self.request.user", "request.user"}
    for item in own_nodes(function.node) if function is not None else ():
        if isinstance(item, ast.Assign) and ast.unparse(item.value) in users:
            users |= {target.id for target in item.targets if isinstance(target, ast.Name)}
    return users


def is_of_asker(step, askers):
    """filter(owner=user), filter(students__email=user.email), filter(Q(owner=user) | Q(seller__user=user)): each part of a union names him."""
    if last_name(step.func) != "filter":
        return False
    return any(names_asker(item.value, askers) for item in step.keywords) or any(all_parts_name(item, askers) for item in step.args)


def all_parts_name(node, askers):
    if isinstance(node, ast.BinOp):
        parts = [all_parts_name(part, askers) for part in (node.left, node.right)]
        return all(parts) if isinstance(node.op, ast.BitOr) else any(parts)
    return isinstance(node, ast.Call) and last_name(node.func) == "Q" and (any(names_asker(item.value, askers) for item in node.keywords) or any(all_parts_name(item, askers) for item in node.args))


def names_asker(value, askers):
    text = ast.unparse(value)
    return text in askers or text.startswith(tuple(asker + "." for asker in askers)) and not is_of_group(value)


def is_of_group(value):
    """user.profile.organisation: the rows of a whole organisation are many."""
    words = WORDS.findall(last_name(value) or "")
    return bool(words) and words[-1].lower().removesuffix("s") in TENANTS


def is_log_of_events(table):
    """The orders of a visitor: each names a second object besides him. A state alone does not make his shops many."""
    ties = {item.target or name for name, item in table.relations.items() if item.kind == "fk" and item.target != table.name and not MADE_BY.search(name) and not is_lookup(item.target or name)}
    return is_record_of_events(table) and len(ties) > 1


def is_refused_to_some(facts, table):
    """if not can_manage(role): return Response(status=403): not everybody adds a row, so one parent has few."""
    growth = table_growth(facts.model, table.name)
    functions = [place.function for place in growth.places if place.sure and place.function is not None] if growth is not None else []
    return any(REFUSAL.search(ast.unparse(statement)) for function in functions for item in own_nodes(function.node) if isinstance(item, ast.If)
               for statement in item.body if isinstance(statement, (ast.Return, ast.Raise)))
