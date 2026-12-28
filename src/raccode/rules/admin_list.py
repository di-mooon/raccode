"""admin_list.py - N_PLUS_ONE/admin-list: a column of a Django admin list asks the database once for every row.

The page shows up to list_per_page rows (100). A column is a field, a method of the admin class or of the model, a function, or the
text of the object (__str__). What the list has loaded already: get_queryset(), list_select_related, and the foreign keys Django itself
joins because they are in list_display. Silent when the queryset is not understood or no request, task or signal adds rows."""
import ast
import functools
import os
import re

from raccode.core import CHECK, is_test_file, read_text
from raccode.model.base import all_nodes
from raccode.model.growth import table_growth
from raccode.model.loading import admin_loading, joined_without_names
from raccode.package_versions import COMMENT, SIDE_FILES, VERSION_FILES, versions_of
from raccode.rules.known_rows import names_column
from raccode.rules.list_length import LONG, length_of_admin
from raccode.rules.query_proofs import facts_of_model
from raccode.rules.row_reads import CONTENT_TYPE, MANY, ONE, QUERY, RowRead, RowReads
from raccode.shared import project_model
from raccode.syntax import own_nodes

DEFAULT_COLUMNS = ("__str__",)
USER_BASES = {"django.contrib.auth.models.AbstractUser", "django.contrib.auth.base_user.AbstractBaseUser"}
NAMED_JOINS_SINCE = (6, 1)   # before: any foreign key in list_display makes a plain select_related(): every key that is never empty
DJANGO_SPEC = re.compile(r"""(?im)(?:^[ \t"'\[]*|["'])django(?:\[[^\]\n]*\])?["']?[ \t]*(?:=[ \t]*(?:\{[^}\n]*?version[ \t]*=[ \t]*)?["']|\()?"""
                         r"""((?:[ \t]*,?[ \t]*[=~><!^]*[ \t]*\d+(?:\.\d+)*(?:\.\*)?)+(?:[ \t]*\|)?)""")   # Django>=4.2,<6.0; django = "^5.2"
DJANGO_LOCKED = re.compile(r"""(?i)name = "django"\s+version = "(\d+)\.(\d+)|"django":\s*\{[^{}]*"version":\s*"==(\d+)\.(\d+)""")
SIDE_FOLDERS = re.compile(r"(?i)^(node_modules|venv|static|docs?|examples?|demos?|samples?|tests?|lambdas?|tools|scripts)$")   # with requirements of their own
MOST_NAMED = 4
LOADERS = ("select_related", "prefetch_related")   # also prefetch_related_objects
OTHER_PLACES = ("get_changelist", "get_changelist_instance", "get_search_results", "changelist_view", "get_paginator")   # that can load what the columns read


class Column:
    """text: its name; node, file: where it is written; function: of a column given as a function."""
    def __init__(self, text, node, file, function=None):
        self.text, self.node, self.file, self.function = text, node, file, function


class Cost:
    """A column that asks for every row. asked: its reads that nothing loads, without repeats; read: the first of them that no condition
    stands before; joined, fetched: the paths a join or a prefetch can bring."""
    def __init__(self, column, asked, table, django):
        self.column, self.asked = column, list({(read.lookup, read.kind): read for read in sorted(reversed(asked), key=lambda read: read.sure)}.values())[::-1]
        self.table = table.name
        self.read = next(read for read in self.asked if read.sure)
        self.joined = {read.lookup for read in self.asked if read.kind == ONE and is_single(read.path, table, django)}
        self.fetched = {read.lookup for read in self.asked if read.kind != QUERY} - self.joined


def is_single(path, table, django):
    for name in path:
        relation = table.relations.get(name) if table is not None else None
        if relation is None or relation.many or relation.kind == "generic":
            return False
        table = django.model(relation.target) if relation.target else None
    return True


def check_admin_list(file_path, changed_lines, findings):
    if is_test_file(file_path):
        return
    model = project_model()
    if not model.django.used:
        return
    if "admin" in read_text(file_path).lower():
        lists = AdminLists(model)
        for item in model.django.admin:
            if (item.cls.file if item.cls is not None else item.file) == file_path:
                report_list(lists, item, file_path, changed_lines, findings)
    report_lists_of_other_files(model, file_path, changed_lines, findings)


def report_list(lists, item, file_path, changed_lines, findings):
    report_queries_of_columns(lists, item, file_path, changed_lines, findings)
    costs = lists.costs_to_report(item)
    named = {cost.column.node.lineno for cost in costs if cost.column.node is not None and cost.column.file == file_path}
    read = {cost.read.line for cost in costs if cost.read.file == file_path}
    own = item.cls.line if item.cls is not None else item.line
    if costs and (named | read | {own}) & changed_lines and lists.grows(lists.django.model(item.model)):   # the growth takes the most time
        line = min(named & changed_lines or read & changed_lines, default=own)
        findings.add(CHECK, file_path, line, "N_PLUS_ONE", message_of(lists.model, item, costs), fix_of(costs, lists.joins_needed(item)), sub_rule="admin-list")


def report_queries_of_columns(lists, item, file_path, changed_lines, findings):
    """A column with a query of its own costs one for each of the 100 rows of the page, when the list is long."""
    costs = lists.queries_of_columns(item)
    for cost in costs:
        read = next(read for read in cost.asked if read.sure and read.kind == QUERY)
        named = cost.column.node.lineno if cost.column.node is not None and cost.column.file == file_path else item.cls.line
        lines = {read.line, named} if read.file == file_path else {named}
        if lines & changed_lines:
            findings.add(CHECK, file_path, read.line if read.line in lines & changed_lines else named, "SERIALIZER_QUERY",
                         "column {} of the admin list of {} runs a query for every row of the page ({}:{}).".format(
                             cost.column.text, lists.django.model(item.model).short_name, read.file, read.line),
                         "annotate() the value in get_queryset() of the admin class and read it in the column", sub_rule="admin-column")


def report_lists_of_other_files(model, file_path, changed_lines, findings):
    """The changed lines are in a model (__str__, a property) or in a mixin, and an admin list of another file reads them."""
    changed = [model.class_info(node, file_path) for node in all_nodes(model.tree(file_path) or ast.Module([], []))
               if isinstance(node, ast.ClassDef) and changed_lines.intersection(range(node.lineno, node.end_lineno + 1))]
    changed = [cls for cls in changed if cls is not None]
    if not changed:
        return
    lists, at_line = AdminLists(model), {}
    shown = {model.django.model(cls).name for cls in changed if model.django.model(cls) is not None}
    for item in model.django.admin:
        table = model.django.model(item.model) if item.model else None
        if table is None or (item.cls.file if item.cls is not None else item.file) == file_path or is_test_file(item.file):
            continue
        if not (item.cls is not None and any(cls in changed for cls in item.cls.mro) or shown.intersection(
                [table.name] + [parent.name for parent in table.parents] + [relation.target for relation in table.relations.values() if relation.forward])):
            continue
        costs = {}
        for cost in lists.costs_to_report(item):
            for file, line in ((cost.column.file, getattr(cost.column.node, "lineno", 0)), (cost.read.file, cost.read.line)):
                if file == file_path and line in changed_lines:
                    costs.setdefault(line, []).append(cost)
                    break
        if costs and lists.grows(table):
            for line, found in costs.items():
                at_line.setdefault(line, []).append((item, found))
    for line, found in sorted(at_line.items()):
        item, costs = found[0]
        more = "" if len(found) == 1 else " So do the lists of {}.".format(", ".join(model.django.model(other.model).short_name for other, _costs in found[1:MOST_NAMED + 1]))
        findings.add(CHECK, file_path, line, "N_PLUS_ONE", message_of(model, item, costs) + more, fix_of(costs, lists.joins_needed(item)) + " ({})".format(item.file),
                     sub_rule="admin-list")


def names_loader(model, method, steps=3):
    """The method, or a function of the project it calls, names a loader or sets an attribute of the rows."""
    node = getattr(method, "node", None)
    if node is None:
        return False
    for item in own_nodes(node):
        if isinstance(item, (ast.Name, ast.Attribute)) and (item.id if isinstance(item, ast.Name) else item.attr).startswith(LOADERS):
            return True
        if isinstance(item, ast.Attribute) and isinstance(item.ctx, ast.Store) and getattr(item.value, "id", None) != "self" \
                or isinstance(item, ast.Call) and getattr(item.func, "id", None) == "setattr":   # order.customer = found[order.customer_id]
            return True
        if steps and isinstance(item, ast.Call) and any(names_loader(model, function, steps - 1) for function in model.resolve_call(item, method.file) or ()):
            return True
    return False


def is_said_at_the_query(cost, cls):
    """Payment.objects.filter(order=order).count() written in the method of the admin class: SERIALIZER_QUERY/model-query reports that line."""
    node = getattr(cls.methods.get(cost.column.text), "node", None) if cls is not None and cost.column.function is None else None
    return node is not None and all(read.kind == QUERY and not read.path and read.direct for read in cost.asked)


def message_of(model, item, costs):
    return "The admin list of {} runs a query for every row in {} column{}: {}.".format(
        model.django.model(item.model).short_name, len(costs), "" if len(costs) == 1 else "s", reads_named(costs))


def reads_named(costs):
    """buyer reads customer (shop/admin.py:12); lines asks for the rows of lines"""
    named = []
    for cost in costs[:MOST_NAMED]:
        path = ".".join(cost.read.path)
        what = "reads " + path if cost.read.kind == ONE else "asks for the rows of " + path if path else "runs a query"
        named.append("{} {}{}".format(cost.column.text, what, " ({}:{})".format(cost.read.file, cost.read.line) if cost.read.line else ""))
    return "; ".join(named) + ("; also " + ", ".join(cost.column.text for cost in costs[MOST_NAMED:]) if len(costs) > MOST_NAMED else "")


def rows_grow(model, table):
    """A request, a task or a signal adds rows, or these are the users. A proxy shows the rows of its parent."""
    if table.proxy:
        return any(rows_grow(model, parent) for parent in table.parents if not parent.abstract)
    growth = table_growth(model, table.name)
    return growth is not None and growth.kind == "grows" or any(getattr(cls, "name", "") in USER_BASES for cls in table.cls.mro)


def deepest_paths(names):
    """customer__city loads customer too"""
    return sorted(name for name in names if not any(other.startswith(name + "__") for other in names))


def fix_of(costs, joins=None):
    """joins: what list_select_related has to name (it takes the place of the keys Django joins itself); None: the queryset gets select_related()."""
    joined, fetched = deepest_paths(set().union(*[cost.joined for cost in costs])), deepest_paths(set().union(*[cost.fetched for cost in costs]))
    parts = []
    if joined and joins is not None:
        parts.append("list_select_related = ({},)".format(", ".join('"{}"'.format(name) for name in deepest_paths(set(joins) | set(joined)))))
    elif joined:
        parts.append("select_related({}) in get_queryset()".format(", ".join('"{}"'.format(name) for name in joined)))
    if fetched:
        parts.append("prefetch_related({}) in get_queryset()".format(", ".join('"{}"'.format(name) for name in fetched)))
    if any(read.kind == QUERY for cost in costs for read in cost.asked):
        parts.append("annotate() the number or the value in get_queryset(), or read rows that are prefetched")
    return "; ".join(parts)


@functools.lru_cache(maxsize=4)
def joins_named_keys(root):
    """Django joins the nullable keys of list_display too (since 6.1): True or False by the version the project locks or allows, None when both fit."""
    locked, allowed = [], []
    for folder, folders, files in os.walk(root):
        folders[:] = [name for name in folders if not name.startswith(".") and not SIDE_FOLDERS.search(name)]
        if os.path.relpath(folder, root).count(os.sep) >= 2:
            folders[:] = []
        for name in files:
            path = os.path.relpath(os.path.join(folder, name), root).replace(os.sep, "/")
            if VERSION_FILES.search(path) and not SIDE_FILES.search(name):
                text = COMMENT.sub("", read_text(path))
                locked += [tuple(int(part) for part in groups if part) for groups in DJANGO_LOCKED.findall(text)]
                for spec in DJANGO_SPEC.findall(text):
                    lowest, below = versions_of(spec)
                    (locked if lowest == below else allowed).append(lowest if lowest == below else (lowest, below))
    if locked:
        since = {version >= NAMED_JOINS_SINCE for version in locked}
        return since.pop() if len(since) == 1 else None
    if allowed and all(lowest >= NAMED_JOINS_SINCE for lowest, _below in allowed):
        return True
    return False if allowed and all(below <= NAMED_JOINS_SINCE for _lowest, below in allowed) else None


class AdminLists:
    def __init__(self, model):
        self.model, self.django, self.reads = model, model.django, RowReads(model)

    # ---------- the list ----------
    def costs_to_report(self, item):
        return [cost for cost in self.costs_per_row(item) if not is_said_at_the_query(cost, item.cls)]

    def queries_of_columns(self, item):
        """The columns with a query of their own that neither SERIALIZER_QUERY names at its line nor admin-list, which wants a table that grows."""
        table = self.django.model(item.model) if item.model else None
        if item.cls is None or table is None or length_of_admin(facts_of_model(self.model), item) != LONG:
            return []
        asking = [cost for cost in self.costs_per_row(item) if any(read.sure and read.kind == QUERY for read in cost.asked)]
        asking = [cost for cost in asking if not (is_said_at_the_query(cost, item.cls) and cost.column.text in item.cls.own_methods and names_column(item.cls, cost.column.text))]
        if any(not is_said_at_the_query(cost, item.cls) for cost in asking) and self.grows(table):
            return [cost for cost in asking if is_said_at_the_query(cost, item.cls)]
        return asking

    def costs_per_row(self, item):
        table = self.django.model(item.model) if item.model else None
        if table is None:
            return []
        columns, whole = self.columns(item.cls) if item.cls is not None else ([], True)
        if not columns and whole:
            columns = [Column(text, None, item.file) for text in DEFAULT_COLUMNS]
        loaded, found = self.loaded(item.cls, table, columns, whole), []
        for column in columns:
            asked = [read for read in self.reads_of(column, item.cls, table) if read.kind == QUERY or loaded(read) is False]
            if any(read.sure for read in asked):
                found.append(Cost(column, asked, table, self.django))
        return found

    def joins_needed(self, item):
        """Every key a column reads, and the ones list_select_related names now; None when the queryset has a select_related() of its own:
        Django does not look at list_select_related then."""
        table = self.django.model(item.model)
        if admin_loading(self.model, item.cls, table).joined:
            return None
        if item.cls is None:
            return set()
        columns, _whole = self.columns(item.cls)
        attribute = item.cls.attributes.get("list_select_related")
        texts = self.django.texts(attribute.value, attribute.file) if attribute is not None else None
        return set(texts or ()) | {read.lookup for column in columns for read in self.reads_of(column, item.cls, table)
                                   if read.kind == ONE and is_single(read.path, table, self.django)}

    def grows(self, table):
        return rows_grow(self.model, table)

    # ---------- columns ----------
    def columns(self, cls):
        """([Column], all of them are known)"""
        attribute = self.attribute_of(cls, "list_display")
        found, whole = self.listed(attribute.value, attribute.file, cls) if attribute is not None else ([], not cls.unknown_base and "list_display" not in cls.attributes)
        method = cls.methods.get("get_list_display")
        if getattr(method, "node", None) is not None:
            answers = [self.returned(item.value, method, cls) for item in own_nodes(method.node) if isinstance(item, ast.Return) and item.value is not None]
            found, whole = [column for columns, _known in answers for column in columns], bool(answers) and all(known for _columns, known in answers)
        return list({column.text: column for column in reversed(found)}.values())[::-1], whole

    def returned(self, value, method, cls):
        """([Column], True) of a return of get_list_display(), also through a local list that only grows; ([], False) when columns may be left out."""
        nodes = own_nodes(method.node)
        name = value.id if isinstance(value, ast.Name) and any(isinstance(node, ast.Name) and node.id == value.id and isinstance(node.ctx, ast.Store) for node in nodes) else None
        if name is None:
            return self.listed(value, method.file, cls)
        parts, known_uses = [], {id(value)}
        for node in nodes:
            if isinstance(node, (ast.Assign, ast.AugAssign)) and getattr(node.targets[0] if isinstance(node, ast.Assign) else node.target, "id", None) == name:
                known_uses.add(id(node.targets[0] if isinstance(node, ast.Assign) else node.target))
                parts.append(self.listed(node.value, method.file, cls) if isinstance(node, ast.Assign) or isinstance(node.op, ast.Add) else ([], False))
            elif isinstance(node, ast.Return):
                known_uses.add(id(node.value))
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and getattr(node.func.value, "id", None) == name and node.args:
                if node.func.attr in ("append", "insert"):   # columns.append("buyer")
                    parts.append(self.one(node.args[-1], method.file, cls, 0))
                    known_uses.add(id(node.func.value))
                elif node.func.attr == "extend":
                    parts.append(self.listed(node.args[0], method.file, cls))
                    known_uses.add(id(node.func.value))
        if any(isinstance(node, ast.Name) and node.id == name and id(node) not in known_uses for node in nodes) or not all(known for _columns, known in parts):
            return [], False
        return [column for columns, _known in parts for column in columns], True

    def listed(self, node, file, cls, depth=0):
        if isinstance(node, (ast.List, ast.Tuple)):
            parts = [self.one(item, file, cls, depth) for item in node.elts]
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            parts = [self.listed(side, file, cls, depth + 1) for side in (node.left, node.right)]
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("list", "tuple") and len(node.args) == 1:
            parts = [self.listed(node.args[0], file, cls, depth + 1)]
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "self" \
                or isinstance(node, ast.Call) and ast.unparse(node.func) == "super().get_list_display" and self.has_one_getter(cls):
            attribute = self.attribute_of(cls, node.attr if isinstance(node, ast.Attribute) else "list_display")
            parts = [self.listed(attribute.value, attribute.file, cls, depth + 1) if attribute is not None and depth < 5 else ([], False)]
        elif isinstance(node, (ast.Name, ast.Attribute)) and depth < 5:
            definition = self.model.resolve(node, file)
            value = self.model.value_of(definition)
            parts = [self.listed(value, definition.file, cls, depth + 1) if value is not None else ([], False)]
        else:
            parts = [([], False)]
        return [column for columns, _whole in parts for column in columns], all(whole for _columns, whole in parts)

    @staticmethod
    def has_one_getter(cls):
        return sum("get_list_display" in getattr(item, "own_methods", ()) for item in cls.mro) == 1

    @staticmethod
    def attribute_of(cls, name):
        """The attribute in the body of the class; None when a method gives it another value: self.list_display = [...]"""
        is_changed = any(isinstance(node, ast.Attribute) and node.attr == name and isinstance(node.ctx, ast.Store) for item in cls.mro
                         for method in getattr(item, "own_methods", {}).values() if getattr(method, "node", None) is not None for node in own_nodes(method.node))
        return cls.attributes.get(name) if not is_changed else None

    def one(self, node, file, cls, depth):
        if isinstance(node, ast.Starred):
            return self.listed(node.value, file, cls, depth + 1)
        text = self.django.constant(node, file)
        if isinstance(text, str):
            return [Column(text, node, file)], True
        definition = self.model.resolve(node, file) if isinstance(node, (ast.Name, ast.Attribute)) else None
        function = self.model.function_info(definition) if definition is not None else None
        return ([Column(function.name, node, file, function)], True) if function is not None else ([], False)

    # ---------- what a column reads ----------
    def reads_of(self, column, cls, table):
        if column.function is not None:
            return self.of_function(column.function, table)
        parts = column.text.split("__") if not column.text.startswith("__") else [column.text]
        if parts[0] in table.relations or parts[0] in table.fields:
            return self.of_field(parts, table)
        method = cls.methods.get(column.text) if cls is not None else None
        if getattr(method, "node", None) is not None:
            return self.of_function(method, table)
        return self.reads.of_method(table, column.text)

    def of_field(self, parts, table):
        found, first = [], table
        for count, name in enumerate(parts, 1):
            relation = table.relations.get(name) if table is not None else None
            if relation is None or relation.many or relation.target == CONTENT_TYPE:
                return found
            found.append(RowRead(parts[:count], ONE, table.cls.file, 0))
            table = self.django.model(relation.target) if relation.target else None
        shown = [read.behind(parts, read.file, read.line, True) for read in self.reads.of_shown(table)] if table is not None else []
        return found + [read for read in shown if self.reads.turn_back(read, first) or read.kind == QUERY]

    def of_function(self, function, table):
        parameters = [parameter.name for parameter in function.parameters]
        place = 1 if function.cls is not None and not function.is_static else 0
        return self.reads.of(function, parameters[place], table) if len(parameters) > place else []

    # ---------- what the list has loaded ----------
    def loaded(self, cls, table, columns, whole):
        """read -> True, False or None: not known."""
        if cls is not None and ("paginator" in cls.attributes or any(self.loads_itself(cls.methods.get(name)) for name in OTHER_PLACES)):
            return lambda read: None
        answer = admin_loading(self.model, cls, table)
        joined, known = (set(), True) if answer.joined else self.joined_by_list(cls, table, columns, whole)

        def is_loaded(read):
            if read.lookup in joined:
                return True
            for count in range(1, len(read.path) + 1):   # order.customer.city: the first of them that is not loaded asks
                path = "__".join(read.path[:count])
                if path not in joined and answer.loads(path) is not True:
                    return None if read.kind == ONE and not known else answer.loads(path)
            return True
        return is_loaded

    def loads_itself(self, method):
        """prefetch_related_objects(page.result_list, "lines"), or a ChangeList of the project that loads or cannot be read."""
        node = getattr(method, "node", None)
        if node is None:
            return False
        if method.name == "get_changelist":
            pages = [self.model.class_info(self.model.resolve(item.value, method.file)) if isinstance(item.value, (ast.Name, ast.Attribute)) else None
                     for item in own_nodes(node) if isinstance(item, ast.Return)]
            return any(page is None or any(names_loader(self.model, item) for item in page.methods.values()) for page in pages)
        return names_loader(self.model, method)

    def joined_by_list(self, cls, table, columns, whole):
        """(paths list_select_related joins, nothing else can be joined)"""
        if cls is not None and ("get_list_select_related" in cls.methods or "list_select_related" in cls.methods):
            return set(), False
        attribute = cls.attributes.get("list_select_related") if cls is not None else None
        if attribute is not None:
            value = attribute.value.value if isinstance(attribute.value, ast.Constant) else None
            if value is True:
                return joined_without_names(self.django, table), True
            if value is not False:
                texts = self.django.texts(attribute.value, attribute.file)
                if texts:
                    return {"__".join(text.split("__")[:count]) for text in texts for count in range(1, text.count("__") + 2)}, True
                if texts is None:
                    return set(), False
        keys = {column.text for column in columns if column.function is None and column.text in table.relations
                and not table.relations[column.text].many and table.relations[column.text].forward}
        named = joins_named_keys(self.model.root)
        if named:
            return keys, whole
        found = joined_without_names(self.django, table) if keys or not whole else set()
        return (found | keys if named is None else found), True
