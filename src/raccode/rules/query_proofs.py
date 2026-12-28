"""query_proofs.py - what the facts of the project model make of a finding of the query rules.

proof_of(code, repository_index, node, file, proof) -> FACT (no finding), PROVEN, OF_PARENT, LIKELY, UPSERT or UNPROVEN: the sub-rule."""
import ast

from raccode.index import serves_one_object
from raccode.loads import view_class_node
from raccode.rules.loops import FACT, LIKELY, OF_PARENT, PROVEN, UNPROVEN, UPSERT
from raccode.rules.query_certain import NO_ROWS, goes_over_whole_table, is_certain_step, is_short_loop, open_step_of_call, open_step_of_view
from raccode.rules.query_facts import RARE, QueryFacts, is_test_path
from raccode.rules.query_fixes import fix_of_relation
from raccode.rules.query_size import place_of_list
from raccode.rules.query_views import (
    EVERY, gives_rows, names_loaded_for_itself, names_set_by_prefetch, paths_loaded_by_helpers, relations_of_methods, rows_are_serialized, serializer_of_list,
)
from raccode.shared import project_model

TABLE_ROWS = ("grows", "rows")
NARROWING = {"", "exact", "iexact", "in", "gt", "gte", "lt", "lte", "range", "startswith", "date", "contained_by"}   # what a B-tree index serves
FEW_VALUES = {"BooleanField", "NullBooleanField", "choices", "JSONField", "BinaryField", "ArrayField"}
OPEN_CONDITION = {   # what a LIKELY finding does not prove
    "N_PLUS_ONE": "the project loads this relation in another place; it is loaded here when every caller does it",
    "SAVE_IN_LOOP": "the model of the rows, or a base class of it, is not known; a save() or delete() of its own, or a signal, needs the call per row",
    "QUERY_IN_PROPERTY": "how many rows the loop has is not known",
    "AGGREGATE_IN_PYTHON": "the project loads these rows in another place; loaded rows need no query",
    "LEN_OF_QUERYSET": "the project loads these rows in another place; loaded rows need no query",
}


def facts_of_project(repository_index):
    """The QueryFacts of the repository the review runs in, made at the first question and kept with the index."""
    if getattr(repository_index, "query_facts", None) is None:
        repository_index.query_facts = facts_of_model(project_model())
    return repository_index.query_facts


def facts_of_model(model):
    """One QueryFacts for a project model: the checks that have no index ask the same one."""
    kept = model.__dict__.setdefault("_facts", {})
    if "query facts" not in kept:
        kept["query facts"] = QueryFacts(model)
    return kept["query facts"]


def proof_of(code, repository_index, node, file, proof):
    """PROVEN: the step runs a query of its own for each of many rows. OF_PARENT: for each of the rows of one object.
    LIKELY: one condition is open, the reader has to look (OPEN_CONDITION names it).
    FACT: it does not. UNPROVEN: not known.
    proof: the answer of the checks of the one file, it stays when the project model does not answer."""
    facts = facts_of_project(repository_index)
    if facts.model.tree(file) is None:
        return proof
    if facts.is_migration(file) or is_test_path(file) or facts.runs_once(node, file):
        return FACT
    return {"QUERY_IN_LOOP": proof_of_query, "N_PLUS_ONE": proof_of_relation, "QUERY_IN_PROPERTY": proof_of_property,
            "SAVE_IN_LOOP": proof_of_write, "SERIALIZER_QUERY": proof_of_serialized,
            "AGGREGATE_IN_PYTHON": proof_of_rows, "LEN_OF_QUERYSET": proof_of_rows, "UNINDEXED_FILTER": proof_of_filter,
            "HTTP_IN_LOOP": proof_of_request, "COUNT_FOR_EXISTS": proof_of_count}[code](facts, node, file, proof)


def place_of_rows(repository_index, node, file):
    """"orders/views.py:12", the place that answers with a list through the serializer the node stands in; "" for a column of the admin, None when it is not known."""
    facts = facts_of_project(repository_index)
    node = facts.own_node(node, file) if facts.model.tree(file) is not None else None
    function = facts.model.enclosing_function(node, file) if node is not None else None
    while function is not None and function.cls is None and function.outer is not None:
        function = function.outer
    if function is None or function.cls is None:
        return None
    if facts.model.is_subclass(function.cls, "django.contrib.admin.ModelAdmin"):
        return ""
    if not asks_for_every_row(node, function, facts, file):
        return None
    found = place_of_list(facts, function.cls, function)
    return "{}:{}".format(*found) if found is not None else None


def asks_for_every_row(node, function, facts, file):
    """Not if self._rates is None: self._rates = list(Rate.objects.all()), which asks once for the list, and not if self.context.get("full"): ..."""
    child = node
    while child is not None and child is not function.node:
        parent = facts.parent(child, file)
        if isinstance(parent, (ast.If, ast.IfExp)) and child is not parent.test and depends_on_answer(parent.test):
            return False
        if isinstance(parent, (ast.Assign, ast.AnnAssign)) and any(ast.unparse(target).startswith("self.") for target in getattr(parent, "targets", [getattr(parent, "target", None)])):
            return False
        for name in ("body", "orelse", "finalbody"):
            block = getattr(parent, name, None)
            for earlier in block[:block.index(child)] if isinstance(block, list) and child in block else ():
                if isinstance(earlier, ast.If) and isinstance(earlier.body[-1], (ast.Return, ast.Raise)) and depends_on_answer(earlier.test):
                    return False
        child = parent
    return True


def depends_on_answer(test):
    """The state of the serializer or of the request decides, one answer for all rows; that there is a request or a view is no question."""
    text = ast.unparse(test)
    if "query_params" in text or ".GET" in text:
        return True
    return ("self." in text or "context" in text) and "request" not in text and "view" not in text


def is_every_step_proven(code, repository_index, node, file):
    """QUERY_IN_LOOP, N_PLUS_ONE: what a PROVEN finding still leaves to the reader is proven too (is_certain_step)."""
    facts = facts_of_project(repository_index)
    return facts.model.tree(file) is not None and is_certain_step(facts, code, node, file)


def goes_over_short_list(repository_index, node, file):
    facts = facts_of_project(repository_index)
    return facts.model.tree(file) is not None and is_short_loop(facts, node, file)


def is_loop_over_table(repository_index, node, file):
    facts = facts_of_project(repository_index)
    return facts.model.tree(file) is not None and goes_over_whole_table(facts, node, file)


def asks_for_one(repository_index, node, file):
    facts = facts_of_project(repository_index)
    return facts.model.tree(file) is not None and facts.asks_for_one(node, file)


def counts_rows(repository_index, node, file):
    """orders.count() asks the database for the number of rows: True by the project model; False: loaded rows answer without a query;
    None: not known."""
    facts = facts_of_project(repository_index)
    node = facts.own_node(node, file) if facts.model.tree(file) is not None else None
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute) or node.args or node.keywords:
        return None
    return False if facts.loaded(node, file) else facts.is_rows(node.func.value, file) or None


def fix_of_read(repository_index, node, file, is_many):
    """(what the loop does, the change that removes the query or "") for a relation read in a loop."""
    facts = facts_of_project(repository_index)
    if facts.model.tree(file) is None:
        loader = "prefetch_related" if is_many else "select_related"
        return "the queryset does not {} it, one query per row".format(loader), "add .{}('{}') to the queryset of the loop".format(loader, node.attr)
    return fix_of_relation(facts, node, file, is_many)


def with_open_condition(code, proof, message):
    """The message of a LIKELY finding says what to look at before a change."""
    return "{} Not proven: {}.".format(message, OPEN_CONDITION[code]) if proof == LIKELY else message


def proof_by_length(passes, is_step_proven):
    if not is_step_proven or passes not in TABLE_ROWS + ("parent",):
        return UNPROVEN
    return PROVEN if passes in TABLE_ROWS else OF_PARENT


def proof_of_query(facts, node, file, proof):
    step = facts.step(node, file)
    if step is None:
        return proof
    if step.runs is False or step.database is False or step.loaded or step.passes == "small" or step.transaction \
            or step.needed or step.own_logic:
        return FACT
    if step.upsert:
        return UPSERT if step.passes in TABLE_ROWS else UNPROVEN
    if step.passes == "rows":
        return proof   # a query for each sales channel: the model does not know whether the table grows
    is_loaded_maybe = step.of_row and step.loaded is not False
    return proof_by_length(step.passes, step.runs and step.database and not step.heavy and not is_loaded_maybe)


def proof_of_relation(facts, node, file, proof):
    read = facts.row_read(node, file)
    if read is None:
        return proof
    if read.relation is False or read.parent or read.loaded or read.passes == "small":
        return FACT
    is_command = bool(read.contexts) and set(read.contexts) <= RARE   # run by hand, once
    is_plain_read = read.relation and not read.heavy and not read.by_hand and not is_command
    if is_plain_read and read.loaded is None and read.passes in TABLE_ROWS + ("parent",):
        return LIKELY
    return proof_by_length(read.passes, is_plain_read and read.loaded is False)


def proof_of_property(facts, node, file, proof):
    read = facts.row_read(node, file)
    if read is None:
        return proof
    if read.relation or read.plain or read.passes == "small":   # label.parent: a foreign key, a property of that name is on another model
        return FACT
    if not read.heavy and read.passes is None:
        return LIKELY
    return proof_by_length(read.passes, read.table is not None and not read.heavy)


def proof_of_write(facts, node, file, proof):
    write = facts.row_write(node, file)
    if write is None:
        return proof
    if write.passes == "small" or write.own_logic or write.transaction or write.one_by_one:
        return FACT
    is_only_write = not (write.heavy or write.foreign or write.has_receiver or write.other_queries)
    if write.row and write.own_logic is None and is_only_write and write.passes in TABLE_ROWS + ("parent",):
        return LIKELY
    return proof_by_length(write.passes, write.row and write.own_logic is False and is_only_write)


def proof_of_serialized(facts, node, file, proof):
    query = facts.serialized(node, file)
    if query is None:
        return LIKELY
    if query.runs is False or query.loaded or query.many is False or query.growth == "reference":
        return FACT
    if not query.many or not query.runs:
        return UNPROVEN
    return PROVEN if query.kind == "admin" or query.complete else LIKELY   # LIKELY: a use of the serializer is not known, a subclass may answer the list


def proof_of_rows(facts, node, file, proof):
    rows = facts.rows_of(node, file)
    if rows is None:
        return proof
    if rows.database is False or rows.loaded or rows.used or rows.passes == "small":
        return FACT
    if rows.passes == "rows" and rows.used is False:
        return proof   # the model does not know whether the table grows
    is_loaded_maybe = rows.of_row and rows.loaded is None
    if rows.database and rows.used is False and is_loaded_maybe:
        return LIKELY
    return proof_by_length(rows.passes, rows.database and rows.used is False and not is_loaded_maybe)


def proof_of_count(facts, node, file, proof):
    """One count() costs what one exists() costs when a handful of rows can match: what is left runs per row, or counts a table that grows."""
    count = facts.counted(node, file)
    if count.size == "small" or count.in_assert or count.read or count.once or not count.exists:
        return FACT
    if count.per_row:
        return PROVEN
    return PROVEN if count.size == "grows" else OF_PARENT if count.size == "parent" else UNPROVEN


def proof_of_request(facts, node, file, proof):
    """files[:10]: a few requests, whatever the data."""
    node = facts.own_node(node, file)
    return FACT if node is not None and facts.passes(node, file) == "small" else proof


def proof_of_filter(facts, node, file, proof):
    query = facts.filtered(node, file)
    if query is None:
        return proof
    kept = [column for column in query.columns.values() if not column[3]]
    is_narrowed = any(kind is not None and NARROWING.issuperset(lookup.split("__")) for _type, kind, lookup, _is_exclude in kept)
    searched = [column for column in kept if column[1] is None and column[0] not in FEW_VALUES and NARROWING.issuperset(column[2].split("__"))]
    if query.growth == "reference" or is_narrowed or kept and not searched:
        return FACT   # a table for the administrators; an index already finds the rows; an index would not divide them
    is_background = bool(query.contexts) and set(query.contexts) <= RARE | {"task"}
    return PROVEN if query.growth == "grows" and not is_background else UNPROVEN


def proof_of_list(view_name, view_file, line, repository_index):
    """PROVEN: the whole of a table that grows goes into one answer."""
    facts = facts_of_project(repository_index)
    answer = facts.listed(view_name, view_file, line) if facts.model.tree(view_file) is not None else None
    if answer is None:
        return UNPROVEN
    if answer.pages or answer.growth == "reference" or set(answer.sizes) == {"small"}:
        return FACT
    grows = "grows" in answer.sizes or answer.growth == "grows" and "parent" not in answer.sizes
    return PROVEN if answer.pages is False and grows else UNPROVEN


def without_loaded_paths(paths, call, file, repository_index):
    """OrderSerializer(rows, many=True): the relations of the rows, without those the project model shows to be loaded, to be no relation,
    or to belong to a table only the administrators fill."""
    facts = facts_of_project(repository_index)
    reads = facts.read_of_rows(call, file, paths) if facts.model.tree(file) is not None else {}
    if any(read.growth == "reference" for read in reads.values()):
        return []
    return [path for path in paths if path not in reads or not (reads[path].relation is False or reads[path].loaded or reads[path].some_way)]


def without_loaded_relations(relations, view_name, view_file, line, serializer, repository_index):
    """The relations a view reads for each row, without those the project model shows to be loaded, to be no relation at all,
    or to belong to a table only the administrators fill."""
    facts = facts_of_project(repository_index)
    if facts.model.tree(view_file) is None:
        return relations
    filled = names_loaded_for_itself(facts, view_name, view_file, line, serializer)
    if filled is EVERY:
        return []
    named, helped = names_set_by_prefetch(facts, view_name, view_file, line) | filled, paths_loaded_by_helpers(facts, view_name, view_file, line)
    relations = [item for item in relations if named.isdisjoint(item["name"].split("__"))
                 and not any(path == item["name"] or path.startswith(item["name"] + "__") for path in helped)]
    found = facts.model.resolve(serializer, view_file) if serializer else None
    reads = facts.read_of_view(view_name, view_file, line, [item["name"] for item in relations], found.name if found is not None else None)
    if any(read.growth == "reference" for read in reads.values()):
        return []
    return [item for item in relations if item["name"] not in reads or not (
        reads[item["name"]].relation is False or reads[item["name"]].loaded or reads[item["name"]].some_way)]


def as_a_list(view, view_file, repository_index):
    """The view as a request for the list sees it: the serializer its get_serializer_class() gives for the list, gives_rows (None: not
    known), single_object: every request gets one object."""
    if view.get("no_rows") or view.get("not_orm"):
        return view
    facts = facts_of_project(repository_index)
    if facts.model.tree(view_file) is None:
        return view
    place = view["name"], view_file, view["first_line"]
    chosen, is_one = serializer_of_list(facts, *place), view.get("single_object")
    if chosen:
        class_node = view_class_node(view, view_file)
        is_one = is_one and (class_node is None or serves_one_object(class_node, is_list_serializer=True))
    rows = gives_rows(facts, *place)
    is_one = is_one and not rows_are_serialized(facts, *place)
    return dict(view, serializer=chosen or view["serializer"], single_object=is_one or rows is False, gives_rows=rows)


def with_relations_of_methods(relations, serializer, serializer_file, line, repository_index):
    """The relations of a serializer and those its methods read from each row: customer = order.customer."""
    facts = facts_of_project(repository_index)
    if facts.model.tree(serializer_file) is None:
        return relations
    known = {item["name"] for item in relations}
    return relations + [item for item in relations_of_methods(facts, serializer, serializer_file, line) if item["name"] not in known]


def is_plain_rows(rows, file, repository_index):
    """The rows given to a serializer come from a manager of Django through steps that load no relation; every step is seen here."""
    facts = facts_of_project(repository_index)
    return facts.model.tree(file) is not None and facts.is_plain_query(facts.own_node(rows, file), file)


def open_step_of_relation(view_name, view_file, line, serializer, name, repository_index, serializer_file=None):
    """What is not proven of «this view reads that relation with one query per row»; "": all of it is proven."""
    facts = facts_of_project(repository_index)
    if facts.model.tree(view_file) is None:
        return NO_ROWS
    return open_step_of_view(facts, view_name, view_file, line, serializer, name, serializer_file)


def open_step_of_rows(call, file, path, repository_index):
    """The same for OrderSerializer(orders, many=True)."""
    facts = facts_of_project(repository_index)
    return open_step_of_call(facts, call, file, path) if facts.model.tree(file) is not None else NO_ROWS
