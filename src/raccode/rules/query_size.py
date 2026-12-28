"""query_size.py - can the rows a loop or a list goes over become many: the table and what narrows it.

can_be_many(facts, table) -> True: users, orders, messages: visitors make the rows and nothing speaks for a short list; False: a list somebody
keeps by hand (types, roles, settings); None: not known. narrows(facts, table, steps) -> True when a filter leaves the rows of one parent,
of the user who asks, or some chosen rows. facts: QueryFacts, table: ModelInfo, steps: nodes of the query."""
import ast
import re

from raccode.model.api import FunctionInfo
from raccode.model.loading import filter_classes
from raccode.model.growth import table_growth
from raccode.model.usage import serializer_uses
from raccode.rules.query_facts import is_test_path, last_name
from raccode.syntax import is_true_constant, keyword_value, own_nodes

# the last word of the name of a table that somebody fills by hand: OrderType, UserRole, SiteSettings
HAND_KEPT = {
    "admin",
    "type", "kind", "category", "categorie", "role", "group", "setting", "config", "configuration", "layout", "template", "invite", "invitation", "environment",
    "webhook", "rule", "flow", "policy", "policie", "provider", "integration", "status", "state", "permission", "plan", "region", "country", "countrie",
    "language", "currency", "currencie", "indicator", "definition", "option", "choice", "menu", "preference", "platform", "backend",
    "endpoint", "schedule", "sync", "field", "context", "site", "system", "applet", "sector", "department", "level", "tier", "scope", "source",
    "transition", "rate", "theme", "feature", "flag", "topic", "locale", "queue", "connector", "credential", "token"}
WORDS = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")
TEXTS = {"CharField", "TextField", "SlugField", "EmailField", "URLField"}
MADE_BY = re.compile(r"(_by|_user|editor|modifier|updater|creator|author_of_change)$")
TENANTS = {"organization", "organisation", "tenant", "company", "companie", "workspace", "space", "institution", "agency", "agencie", "municipality", "community", "instance"}
WIDE = {"BooleanField", "NullBooleanField", "DateField", "DateTimeField", "TimeField"}   # one value stands in many rows
COMPARES = {"gt", "gte", "lt", "lte", "range", "isnull"}
TENANT_CHILDREN = 8   # tables that point at an organisation: the rows of one of them are many
MAX_PARENTS = 3
KEYS = {"pk", "id", "uuid", "slug"}


ROWS_OF_MANAGER = ("all", "filter", "order_by", "exclude", "select_related", "prefetch_related")


def can_be_many(facts, table):
    kept = facts.__dict__.setdefault("many_rows", {})
    if table.name not in kept:
        kept[table.name] = read_table(facts, table, ())
    return kept[table.name]


def has_no_sign_of_growth(facts, table):
    """No code makes its rows, they have no date and tie no two other tables together: a list somebody fills by hand."""
    growth = table_growth(facts.model, table.name)
    ties = {relation.target for name, relation in table.relations.items() if relation.kind in ("fk", "o2o") and relation.target and not MADE_BY.search(name)}
    return can_be_many(facts, table) is None and (growth is None or growth.kind is None) and len(ties) < 2 and all(parent.abstract for parent in table.parents) \
        and not any(field.type in ("DateTimeField", "DateField") for field in table.fields.values())


def is_hand_kept(table):
    words = WORDS.findall(table.name.rpartition(".")[2])
    return bool(words) and words[-1].lower().removesuffix("s") in HAND_KEPT


def read_table(facts, table, way):
    if facts.is_account(table):
        return True
    if is_hand_kept(table):
        return False
    owners = [facts.model.django.model(relation.target) for relation in table.relations.values() if relation.kind == "o2o" and relation.target]
    if any(owner is not None and facts.is_account(owner) for owner in owners):
        return True   # a profile for each user
    parents = [facts.model.django.model(relation.target) for name, relation in table.relations.items()
               if relation.kind in ("fk", "o2o") and relation.target and not MADE_BY.search(name)] if len(way) < MAX_PARENTS else []
    is_named = any(field.unique and field.type in TEXTS and not field.has_default for field in table.fields.values())
    has_date = any(field.type in ("DateTimeField", "DateField") for field in table.fields.values())
    growth = table_growth(facts.model, table.name)
    if growth is None or growth.kind != "grows":
        if growth is not None and growth.kind == "reference":
            return False
        ties = {parent.name for parent in parents if parent is not None and not is_hand_kept(parent)}
        return True if growth is not None and has_date and not is_named and len(ties) > 1 else None   # a row for each pair of two other tables, with its date
    if any(parent is not None and parent.name not in way and read_table(facts, parent, way + (table.name,)) for parent in parents):
        return True   # a row for each order
    return None if is_named or not has_date else True


def narrows(facts, table, steps):
    for node in steps:
        if isinstance(node, ast.Call) and last_name(node.func) in ("filter", "get_queryset", "Q"):
            if any(isinstance(item, (ast.Name, ast.Starred)) for item in node.args) or any(leaves_few(facts, table, item) for item in node.keywords):
                return True
    return False


def chooses_few(facts, table, steps):
    """Surely the rows of one parent or chosen rows: filter(project=project), filter(authors__user=user), filter(id__in=ids)."""
    return any(leaves_few(facts, table, item, is_open=False) for node in steps if isinstance(node, ast.Call) and last_name(node.func) in ("filter", "Q")
               for item in node.keywords)


def leaves_few(facts, table, item, is_open=True):
    """customer=customer, author=request.user, email=email, id__in=ids; not status="open", created__gte=day, organisation=organisation.
    is_open: the answer when the lookup is not understood."""
    if item.arg is None:
        return is_open
    parts, owner = item.arg.split("__"), table
    for index, name in enumerate(parts):
        relation = owner.relations.get(name) or owner.relations.get(name.removesuffix("_id"))
        if relation is not None:
            owner = facts.model.django.model(relation.target) if relation.target else None
            if parts[index + 1:] == ["isnull"]:
                return False
            if owner is None:
                return is_open
            if parts[index + 1:] in ([], ["pk"], ["id"], ["slug"], ["exact"]):
                return not is_tenant(facts, owner)
            continue
        field = owner.fields.get(name)
        if name in KEYS or field is None:
            return is_open or name in KEYS   # chosen rows; an annotation
        if field.unique:
            return is_open
        if field.choices or field.type in WIDE or field.type not in TEXTS and (parts[-1] in COMPARES or isinstance(item.value, ast.Constant)):
            return False
        return is_open
    return is_open


def is_tenant(facts, table):
    """An organisation, a company: many tables of the project point at it, so the rows of one of them can be many."""
    words = WORDS.findall(table.name.rpartition(".")[2])
    if not words or words[-1].lower().removesuffix("s") not in TENANTS:
        return False
    counts = facts.__dict__.setdefault("tables_that_point_at", {})
    if not counts:
        counts[""] = 0
        for other in facts.model.django.models.values():
            for target in {relation.target for relation in other.relations.values() if relation.kind == "fk" and relation.target} if not other.abstract else ():
                counts[target] = counts.get(target, 0) + 1
    return counts.get(table.name, 0) >= TENANT_CHILDREN


def nodes_of_every_answer(function):
    """Without the branches that only narrow the rows when the request asks for it: if email: rows = rows.filter(email=email)."""
    asked = {id(node) for item in own_nodes(function) if isinstance(item, ast.If) and not has_else(item) and not any(isinstance(inner, ast.Return) for inner in ast.walk(item))
             for statement in item.body + item.orelse for node in ast.walk(statement)}
    return [node for node in own_nodes(function) if id(node) not in asked]


def has_else(node):
    """if ...: elif ...: else: one of the branches runs in every request."""
    while len(node.orelse) == 1 and isinstance(node.orelse[0], ast.If):
        node = node.orelse[0]
    return bool(node.orelse)


def is_narrowed_by_filter(facts, cls, table):
    """A filter of the project leaves the rows of one parent."""
    backends = [info.find("filter_queryset")[1] for info in [cls, *filter_classes(facts.model, cls)[0]]]
    return any(narrows(facts, table, nodes_of_every_answer(own.node)) for own in backends if isinstance(own, FunctionInfo))


def view_has_many(facts, cls, table):
    """The rows of get_queryset() of the view are a whole table or the part of an organisation."""
    many = can_be_many(facts, table)
    if not many or any(getattr(item, "short_name", "") == "NestedViewSetMixin" for item in cls.mro):
        return many or None   # /orders/7/lines/: the lines of one order
    if is_narrowed_by_filter(facts, cls, table):
        return None
    method, kept = cls.find("get_queryset")[1], cls.attributes.get("queryset")
    if not isinstance(method, FunctionInfo):
        return None if kept is not None and kept.value is not None and narrows(facts, table, ast.walk(kept.value)) else many
    nodes = nodes_of_every_answer(method.node)
    if narrows(facts, table, nodes):
        return None
    sizes = [facts.size(item.value, method.file) for item in nodes if isinstance(item, ast.Return) and item.value is not None]
    return None if "parent" in sizes or any(isinstance(size, int) for size in sizes) or has_rows_of_user(nodes) else True


def has_rows_of_user(nodes):
    """self.request.user.orders.all(), or user = self.request.user; user.profile.orders.all(): the rows one user has."""
    users = {"self.request.user"} | {target.id for item in nodes if isinstance(item, ast.Assign) and isinstance(item.value, ast.Attribute) and item.value.attr == "user"
                                     for target in item.targets if isinstance(target, ast.Name)}
    receivers = [ast.unparse(item.value) for item in nodes if isinstance(item, ast.Attribute) and item.attr in ROWS_OF_MANAGER]
    return any(text.startswith(user + ".") for text in receivers for user in users)


def place_of_list(facts, cls, function, depth=0):
    """(file, line) of a view or a call with many=True that gives a list of many rows to the serializer, whose method is the function; None when
    there is none that is sure, or the rows can be few. function None: any answer of the serializer will do (a nested one)."""
    for item in [cls, *facts.model.subclasses(cls)] if depth < MAX_PARENTS else ():
        if item.key != cls.key and function is not None and not keeps_method(facts, item, function):
            continue
        answer = serializer_uses(facts.model, item)
        for use in answer.uses if answer is not None else ():
            if use.how == "nested":
                found = place_of_list(facts, use.parent, None, depth + 1) if not is_true_constant(keyword_value(use.node, "write_only")) else None
                if found is not None:
                    return found
            elif use.many and use.sure is not False and not is_test_path(use.file) and holds_many(facts, use, item):
                return use.file, use.line
    return None


def keeps_method(facts, cls, function):
    """The subclass that answers the list runs the same method: it has the field and no method of its own."""
    own, info = cls.methods.get(function.name), facts.model.django.serializer(cls)
    if own is None or own.key != function.key or info is None:
        return False
    return function.name == "to_representation" or info.fields is not None and function.name.removeprefix("get_") in info.fields


def holds_many(facts, use, cls):
    info = facts.model.django.serializer(cls)
    table = facts.model.django.model(info.model) if info is not None and info.model else None
    if use.view is not None and use.view.cls is not None:
        table = table or (facts.model.django.model(use.view.model) if use.view.model else None)
        if table is None or view_has_many(facts, use.view.cls, table) is not True:
            return False
        size = facts.size(use.rows, use.file) if use.how != "view" and use.rows is not None else None
        return size != "parent" and not isinstance(size, int) and (use.how == "view" or use.rows is not None)
    return use.rows is not None and facts.size(use.rows, use.file) in ("grows", "rows")   # responses={200: OrderSerializer(many=True)} gives no rows
