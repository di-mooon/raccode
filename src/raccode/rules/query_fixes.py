"""query_fixes.py - which change removes the query of a relation read in a loop.

prefetch_related answers row.lines.all(). Most calls after it ask the database again for every row: then the fix follows the call.
fix_of_relation() gives (what the loop does, what to change); no change when none is proven."""
import ast

from raccode.syntax import called_name, keyword_value

SAME_ROWS = {"filter", "exclude", "order_by", "select_related", "prefetch_related", "only", "defer", "annotate", "distinct", "reverse"}
ONE_ANSWER = {"exists", "first", "last", "latest", "earliest", "get", "aggregate", "values", "values_list", "in_bulk", "iterator", "contains",
              "aexists", "afirst", "alast", "alatest", "aearliest", "aget", "aaggregate", "aiterator", "slice"}
FROM_LOADED = {"count", "acount", "exists", "aexists", "contains", "first", "afirst", "last", "alast", "in_bulk"}   # some managers read the loaded rows
COUNTABLE_STEPS = {"all", "filter", "exclude", "order_by", "select_related", "prefetch_related", "only", "defer", "iterator", "aiterator", "using"}
CHANGES_ROWS = {"add", "remove", "set", "clear", "create", "aadd", "aremove", "aset", "aclear", "acreate"}


class RelationRead:
    """row.lines.filter(paid=True).count(): the calls after the relation, in their order."""
    def __init__(self, facts, node, file):
        self.facts, self.file, self.node = facts, file, facts.own_node(node, file)
        self.name = self.node.attr
        self.calls = self.calls_after(self.node)

    def calls_after(self, node):
        found = []
        while True:
            parent = self.facts.parent(node, self.file)
            if isinstance(parent, ast.Subscript) and parent.value is node and isinstance(parent.slice, ast.Slice):
                return found + [("slice", parent)]
            call = self.facts.parent(parent, self.file) if isinstance(parent, ast.Attribute) and parent.value is node else None
            if not isinstance(call, ast.Call) or call.func is not parent:
                break
            if parent.attr != "all":
                found.append((parent.attr, call))
            node = call
        if isinstance(parent, ast.Assign) and len(parent.targets) == 1 and isinstance(parent.targets[0], ast.Name):
            found += self.calls_of_name(parent.targets[0].id, parent)
        elif isinstance(parent, ast.Call) and node in parent.args:
            found += self.calls_of_callee(parent, parent.args.index(node))
        return found

    def calls_of_name(self, name, statement):
        """lines = order.lines.all(); lines.filter(...): the first call on the name that is not all(), before the name gets another value.
        Only what stands below counts, so lines = lines.filter(...) comes to an end."""
        loop = next((item[0] for item in self.facts.loops(statement, self.file)), None)
        inside = [item for item in ast.walk(loop) if getattr(item, "lineno", 0) > statement.end_lineno] if loop is not None else []
        last = min((item.end_lineno for item in inside if isinstance(item, (ast.Assign, ast.AnnAssign, ast.For, ast.AsyncFor, ast.With)) and any(
            isinstance(part, ast.Name) and part.id == name and isinstance(part.ctx, ast.Store) for part in ast.walk(item))), default=None)
        for item in inside:
            if isinstance(item, ast.Name) and item.id == name and isinstance(item.ctx, ast.Load) and (last is None or item.lineno <= last):
                after = self.calls_after(item)
                if after:
                    return after
        return []

    def calls_of_callee(self, call, index):
        """recount(order.lines.all()) of a function of the project that asks for rows.filter(...): it runs its own queries."""
        for function in self.facts.model.resolve_call(call, self.file):
            names = [item.arg for item in function.node.args.args]
            names = names[1:] if names[:1] in (["self"], ["cls"]) else names
            if index >= len(names) or any(isinstance(item, ast.Attribute) and isinstance(item.value, ast.Name) and item.value.id == names[index]
                                          and item.attr != "all" for item in ast.walk(function.node)):
                return [("", call)]
        return []

    def uses_step(self):
        """An argument of the calls changes from row to row: filter(day=order.day)."""
        bound = {item.id for _loop, target, _source in self.facts.loops(self.node, self.file) if target is not None
                 for item in ast.walk(target) if isinstance(item, ast.Name)}
        loop = self.facts.loops(self.node, self.file)[0][0]
        bound |= {item.id for item in ast.walk(loop) if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Store)}
        return any(isinstance(item, ast.Name) and item.id in bound for _name, call in self.calls if isinstance(call, ast.Call)
                   for part in call.args + [keyword.value for keyword in call.keywords] for item in ast.walk(part))

    def is_changed_in_loop(self):
        """order.tags.remove(tag) in the same loop empties the cache of the prefetch."""
        loop = self.facts.loops(self.node, self.file)[0][0]
        return any(isinstance(item, ast.Attribute) and item.attr in CHANGES_ROWS and isinstance(item.value, ast.Attribute)
                   and item.value.attr == self.name for item in ast.walk(loop))


def fix_of_relation(facts, node, file, is_many):
    """(words after "inside the loop of line 5: ", the fix or "")."""
    read = RelationRead(facts, node, file)
    table = facts.row_table(read.node.value, file)
    relation = table.relations.get(read.name) if table is not None else None
    source = facts.loops(read.node, file)[0][2] if facts.loops(read.node, file) else None
    if table is not None and relation is None and read.name in table.cls.methods:
        return "a property of {}, what it asks the database runs once per row and no queryset loads it".format(table.short_name), ""
    if not (is_many if relation is None else relation.many):
        return fix_of_single(facts, read, table, source, file)
    behind = facts.queryset_behind(source, file) if source is not None else None
    chunks = " and a chunk_size to its .iterator()" if has_bare_iterator(source) or isinstance(source, ast.Name) \
        and has_bare_iterator(facts.assigned_value(source, file)) else ""
    if not read.calls and not read.is_changed_in_loop():
        words = "the queryset does not prefetch_related it, one query per row"
        if is_joined(behind):
            return words, "add .prefetch_related('{}') to each queryset before they are joined".format(read.name)
        return words, "add .prefetch_related('{}') to the queryset of the loop{}".format(read.name, chunks)
    names = [name for name, _call in read.calls]
    if read.is_changed_in_loop() or not set(names) <= SAME_ROWS | ONE_ANSWER | {"count", "acount"}:
        return "one query per row, prefetch_related alone does not save it", ""
    words = "one query per row for a slice of the relation" if names[0] == "slice" else "one query per row for .{}()".format(names[0]) \
        if names[0] in FROM_LOADED else "one query per row, prefetch_related does not answer .{}()".format(names[0])
    before = "load the rows of '{}' for all steps with one query before the loop and keep them in a dict by the key of the row".format(read.name)
    if read.uses_step() or set(names) & ONE_ANSWER:
        return words, before
    if names[-1] in ("count", "acount"):
        if not has_plain_manager(facts, facts.model.django.model(relation.target) if relation is not None and relation.target else None):
            return words, ""   # Count('lines') counts also the rows that get_queryset() of the manager leaves out
        if not set(names[:-1]) <= {"filter", "order_by", "distinct", "select_related"} or names.count("filter") > 1 \
                or any(name == "distinct" and call.args for name, call in read.calls) or not has_plain_manager(facts, table):
            return words, before   # two filter() on a relation of the rows ask for two joins; the manager of the loop may count already
        asked = query_name(relation, read.name)
        if not asked or not keeps_all_rows(facts, source, file, asked, table):
            return words, before
        condition = ", filter=Q({0}__<field>=<value>) for every condition".format(asked) if "filter" in names else ""
        return words, "add .annotate(<new name>=Count('{}'{}, distinct=True)) to the queryset of the loop and read the new name".format(asked, condition)
    key = ", with the foreign key to the row in its .only()" if "only" in names and (relation is None or relation.kind != "m2m") else ""
    return words, "add .prefetch_related(Prefetch('{0}', queryset=<the same .{1}() on the model of '{0}'{2}>, to_attr='<new name>')) to the " \
        "queryset of the loop{3} and read the new name".format(read.name, "().".join(names), key, chunks)


def fix_of_single(facts, read, table, source, file):
    if table is not None and read.name in table.fields and facts.is_column(table, read.name) is False:
        return "the queryset does not prefetch_related it, one query per row", \
            "add .prefetch_related('{}') to the queryset of the loop (a generic foreign key, select_related cannot load it)".format(read.name)
    words, fix = "the queryset does not select_related it, one query per row", "add .select_related('{}') to the queryset of the loop".format(read.name)
    if source is not None and is_joined(facts.queryset_behind(source, file)):
        return words, "add .select_related('{}') to each queryset before they are joined".format(read.name)
    for method, call in loader_calls(facts, source, file):
        given = {item.value for item in call.args if isinstance(item, ast.Constant)}
        if method == "only" and not any(str(name).split("__")[0] == read.name for name in given):
            return words, "add '{0}' to its .only() and .select_related('{0}') to the queryset of the loop".format(read.name)
        if method == "defer" and read.name in given:
            return words, "take '{0}' out of its .defer() and add .select_related('{0}') to the queryset of the loop".format(read.name)
    return words, fix


def loader_calls(facts, source, file):
    """The only() and defer() calls of the queryset of the loop."""
    current, found = facts.queryset_behind(source, file) if source is not None else None, []
    while isinstance(current, ast.Call) and isinstance(current.func, ast.Attribute):
        if current.func.attr in ("only", "defer"):
            found.append((current.func.attr, current))
        current = facts.queryset_behind(current.func.value, file)
    return found


def is_joined(source):
    """first.union(second): Django refuses select_related() and prefetch_related() after it."""
    return source is not None and any(isinstance(item, ast.Attribute) and item.attr in ("union", "intersection", "difference") for item in ast.walk(source))


def has_bare_iterator(source):
    """rows.iterator(): Django wants a chunk_size once the queryset prefetches."""
    return isinstance(source, ast.Call) and isinstance(source.func, ast.Attribute) and source.func.attr in ("iterator", "aiterator") \
        and not source.args and keyword_value(source, "chunk_size") is None


def has_plain_manager(facts, table):
    """objects gives all rows of the table as they are: no get_queryset() of the project chooses among them or adds numbers."""
    manager = table.default_manager if table is not None else None
    info = facts.model.class_info(manager.name) if manager is not None and manager.name else None
    return table is None or manager is not None and getattr(info.methods.get("get_queryset") if info is not None else None, "node", None) is None


def query_name(relation, name):
    """The name inside Count() and filter(): order.line_set is 'line' there, a field keeps its name. "" for a relation nobody knows."""
    if relation is None:
        return ""
    return name if relation.forward else relation.related_query_name or name.removesuffix("_set")


def joins_rows(table, path):
    """filter(labels__word__in=[...]) gives a row twice; Count() puts the two into one."""
    first, _, rest = path.partition("__")
    relation = table.relations.get(first)
    return bool(rest) and (relation.many if relation is not None else first != "pk" and first not in table.fields)


def keeps_all_rows(facts, source, file, name, table):
    """Count(name) on the queryset of the loop counts every row of the relation: the queryset starts at a manager, no filter() of it
    joins the relation already, and no annotate() stands there, whose own numbers a second join would multiply."""
    current = facts.queryset_behind(source, file) if source is not None else None
    while isinstance(current, ast.Call) and isinstance(current.func, ast.Attribute):
        if current.func.attr not in COUNTABLE_STEPS:
            return False
        if current.func.attr == "order_by" and not all(isinstance(item, ast.Constant) and str(item.value).lstrip("-").split("__")[0] != name for item in current.args):
            return False
        conditions = [keyword for item in [current] + current.args for keyword in getattr(item, "keywords", [])]
        if current.func.attr in ("filter", "exclude") and not all(is_plain_condition(item) for item in current.args) \
                or any(keyword.arg is None or keyword.arg.split("__")[0] == name or joins_rows(table, keyword.arg) for keyword in conditions):
            return False
        current = facts.queryset_behind(current.func.value, file)
    return isinstance(current, ast.Attribute) and current.attr == "objects"


def is_plain_condition(item):
    """Q(paid=True), without an operator between two of them."""
    return isinstance(item, ast.Call) and called_name(item) == "Q" and not item.args
