"""long_lists.py - is a finding of the query rules about a list that gets long while people use the program.

A query per row costs little over a handful of rows. The functions here answer for one place, from the facts of the project model:
long_loop(): the loop next to the query goes over a table that visitors fill (LONG_TABLE) or over what many people added to one object
(CROWD: the votes of a poll), the pass does nothing slower than the query, and a request, a task or the admin runs it;
is_row_of_long_table(): a serializer method or an admin column that runs for each row of such a table (a state in the filter of a list leaves
many rows too: all published reports; only in the loop of a task it means what waits now);
is_long_total(): a sum over such a table, worked out in Python.
long_answer(): a list view that answers with such a table, or with all rows of the visitor in it, in one piece. False or None: the code does not prove it."""
import ast
import re

from raccode.core import default_off_entry, hidden_forms, sub_rule_of
from raccode.model.api import FunctionInfo
from raccode.model.growth import VISITORS, table_growth
from raccode.rules.list_ways import has_address, is_connected, is_own_list, lists_with_field, loads_of_view
from raccode.rules.many_rows import HANDFUL, MANY_ROWS, STAFF_WORDS, WAITING, ManyRows, is_for_the_work, is_of_staff, names_a_person, values_behind
from raccode.rules.query_facts import RARE, last_name
from raccode.rules.query_proofs import facts_of_project
from raccode.rules.query_size import HAND_KEPT, MADE_BY, WORDS, can_be_many, has_rows_of_user, nodes_of_every_answer, view_has_many
from raccode.syntax import own_nodes

LONG_TABLE, CROWD, OWN_ROWS = "long-table", "crowd", "own-rows"
EVENT_STATES = {"status", "state"}
STEPS_THAT_READ = {"get", "first", "last", "earliest", "latest", "all", "filter", "exclude", "order_by", "distinct", "values", "values_list", "annotate",
         "iterator", "in_bulk", "exists", "count", "aggregate"}


def long_rows(facts):
    """The ManyRows of the project, made at the first question and kept with the facts."""
    if "long_rows" not in facts.__dict__:
        facts.long_rows = ManyRows(facts)
    return facts.long_rows


def is_in_daily_use(facts, node, file):
    """A request, a task, a signal or the admin comes here; a command, a migration or a test is run by hand, once."""
    return bool(set(facts.runners(node, file)) - RARE - {"unknown"})


def is_long_total(repository_index, node, rows, file):
    """node: sum(order.total for order in rows), or a loop that adds up. The rows are a table that visitors fill, and the values are read, not worked out by a
    function of the project, which the database cannot call: sum(close(order) for order in rows)."""
    facts = facts_of_project(repository_index)
    if facts.model.tree(file) is None:
        return False
    node, rows = facts.own_node(node, file), facts.own_node(rows, file)
    if node is None or rows is None or not is_in_daily_use(facts, node, file):
        return False
    found = long_rows(facts).rows(rows, file)
    return found.kind == MANY_ROWS and is_filled_by_use(facts, found.table) and not hands_rows_on(facts, node, file)


def hands_rows_on(facts, node, file):
    """A function of the project gets the row, or a value of it: sum(close(order) for order in rows), max(rows, key=service.rank), values = [close(order)
    for order in rows]; sum(values)."""
    function = facts.model.enclosing_function(node, file)
    parts = [node, *(values_behind(node.args[:1], function.node) if isinstance(node, ast.Call) and function is not None else ())]
    names = {name.id for part in parts for item in ast.walk(part) if isinstance(item, (ast.comprehension, ast.For, ast.AsyncFor)) for name in ast.walk(item.target) if isinstance(name, ast.Name)}
    names |= {argument.arg for part in parts for item in ast.walk(part) if isinstance(item, ast.Lambda) for argument in item.args.args}
    for call in (item for part in parts for item in ast.walk(part) if isinstance(item, ast.Call)):
        given = [*call.args, *(word.value for word in call.keywords)]
        if any(isinstance(value, (ast.Name, ast.Attribute)) and is_project_function(facts, value, file) for value in given):
            return True
        if any(isinstance(name, ast.Name) and name.id in names for value in given for name in ast.walk(value)) and any(
                isinstance(called, FunctionInfo) for called in facts.model.resolve_call(call, file) or ()):
            return True
    return False


def is_project_function(facts, name, file):
    """close, service.rank: the name of a function, not a call of it."""
    return any(isinstance(called, FunctionInfo) for called in facts.model.resolve_call(ast.copy_location(ast.Call(func=name, args=[], keywords=[]), name), file) or ())


def is_form_off(code, form):
    """A form the reader sees by default, or because the project turned it on, keeps its name; the others are looked at again."""
    rule_id = "{}/{}".format(code, sub_rule_of(code, form))
    return default_off_entry(rule_id) is not None and (not hidden_forms or rule_id in hidden_forms)


def long_loop(repository_index, code, node, file):
    """LONG_TABLE, CROWD or None for a query (QUERY_IN_LOOP) or a relation (N_PLUS_ONE) read in a loop."""
    facts = facts_of_project(repository_index)
    node = facts.own_node(node, file) if facts.model.tree(file) is not None else None
    if node is None or not is_in_daily_use(facts, node, file) or facts.is_heavy(node, file):
        return None
    loops = [source for _loop, _target, source in facts.loops(node, file)]
    rows = [long_rows(facts).rows(source, file) for source in loops]
    if not rows:
        return None
    nearest = rows[0]   # for tool in tools: for booking in tool.bookings: the inner loop is as short as one tool makes it
    kind = LONG_TABLE if nearest.kind == MANY_ROWS and nearest.why != WAITING and is_of_people(facts, nearest.table) and is_filled_by_use(facts, nearest.table) else CROWD if nearest.why == "a crowd" and can_be_many(facts, nearest.table) else None
    if kind is None or not (is_read_per_row(facts, node, file) if code == "QUERY_IN_LOOP" else is_relation_per_row(facts, node, file, rows)):
        return None
    return kind


def is_read_per_row(facts, node, file):
    step = facts.step(node, file)
    if step is None or not step.runs or not step.database or step.loaded or step.upsert or step.transaction or step.needed or step.own_logic:
        return False
    return last_name(node.func) in STEPS_THAT_READ and not (step.of_row and step.loaded is not False)


def is_relation_per_row(facts, node, file, rows):
    read = facts.row_read(node, file)
    if read is None or not read.relation or read.parent or read.loaded or read.by_hand:
        return False
    table = facts.row_table(node.value, file) if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) else None
    relation = table.relations.get(node.attr) if table is not None else None
    if relation is not None and relation.kind not in ("fk", "o2o") and not isinstance(facts.parent(node, file), ast.Attribute):
        return False   # a manager that is handed on: filter(reader=ban.readers) is one query with a part inside
    if is_read_by_loop_before(facts, node, file) or relation is not None and relation.null and is_locked(facts, node, file):
        return False
    return read.loaded is False or not is_loaded_somewhere(facts, rows)


def is_read_by_loop_before(facts, node, file):
    """voters = {vote.user for vote in votes}, then for vote in votes: vote.user: the rows of the variable keep what the first loop loaded."""
    around, function = facts.loops(node, file), facts.model.enclosing_function(node, file)
    names = {source.id for _loop, _target, source in around if isinstance(source, ast.Name)}
    if function is None or not names:
        return False
    for item in own_nodes(function.node):
        if isinstance(item, ast.Attribute) and item.attr == node.attr and isinstance(item.value, ast.Name) and item.lineno < node.lineno:
            loops = facts.loops(item, file)
            if loops and isinstance(loops[0][2], ast.Name) and loops[0][2].id in names and loops[0][0] not in [loop for loop, _target, _source in around]:
                return True
    return False


def is_locked(facts, node, file):
    """select_for_update() of rows with an empty foreign key: PostgreSQL refuses to lock the outer join of select_related()."""
    function = facts.model.enclosing_function(node, file)
    return function is not None and any(isinstance(item, ast.Attribute) and item.attr == "select_for_update" for item in own_nodes(function.node))


def is_loaded_somewhere(facts, rows):
    """Prefetch("conversations", queryset=...) in another place: the rows of the loop can come from it with all their relations."""
    names = {name for item in rows if item.parent is not None and item.table is not None for name, relation in item.parent.relations.items() if relation.target == item.table.name}
    return any(isinstance(item, ast.Constant) and item.value in names for site in facts.model.calls_named("Prefetch", tests=False) for item in site.node.args[:1])


def is_row_of_long_table(repository_index, node, file):
    """The serializer or the admin list of the node is of a table that visitors fill, and each row of the list asks."""
    facts = facts_of_project(repository_index)
    node = facts.own_node(node, file) if facts.model.tree(file) is not None else None
    query = facts.serialized(node, file) if node is not None else None
    if query is None or not query.many or not query.runs or query.loaded:
        return False
    model, cls = facts.model, facts.model.enclosing_class(node, file)
    if cls is None:
        return False
    family = {cls.key, *(item.key for item in model.subclasses(cls))}
    names = [item.model for item in model.django.admin if item.cls is not None and item.cls.key in family and item.model]
    serializer = model.django.serializer(cls)
    names += [serializer.model] if serializer is not None and serializer.model else []
    tables = [model.django.model(name) for name in names]
    if serializer is not None and not any(goes_out(facts, use, relation_of(node)) for use in lists_with_field(facts, cls, model.enclosing_function(node, file))):
        return False   # no list of many rows is seen: one object, or the rows of the visitor who asks
    return any(table is not None and can_be_many(facts, table) and is_of_people(facts, table) and is_filled_by_use(facts, table) for table in tables) and not is_loaded_near(facts, node, cls)


def goes_out(facts, use, relation):
    """An address leads to the list, for rows of all, and no function on the way to them loads the relation."""
    view = use.view.cls if use.view is not None else None
    if use.function is not None and is_own_list(facts, use.function, use.rows) or view is not None and is_own_list(facts, view.find("get_queryset")[1]):
        return False
    if view is None:
        return is_in_daily_use(facts, use.node, use.file) and (use.function is None or is_function_connected(facts, use.function))
    return is_connected(facts, view, use.action or "list") and relation not in {name.split("__")[0] for name in loads_of_view(facts, view)}


def is_function_connected(facts, function):
    """An address leads to the function view, or a decorator of the project may give it one: @route("orders/")."""
    return (function.dotted not in facts.model.django.views or any(not (name or "").startswith(("django.", "rest_framework.")) for name in function.decorators)
            or has_address(facts, {function.dotted}))


def relation_of(node):
    """"lines" of order.lines.count()"""
    return next((item.attr for item in ast.walk(node.func) if isinstance(item, ast.Attribute) and isinstance(item.value, ast.Name)), "")


def is_loaded_near(facts, node, cls):
    """prefetch_related("lines") in a file that names the serializer: it can reach the list through a function of the project."""
    relation = relation_of(node)
    return any(isinstance(item, ast.Constant) and isinstance(item.value, str) and item.value.split("__")[0] == relation
               for site in facts.model.calls_named("prefetch_related", tests=False) if cls.name.rpartition(".")[2] in facts.model.source(site.file) for item in ast.walk(site.node))


def is_filled_by_use(facts, table):
    """The accounts, or a table to which a request, a task or a signal is seen to add rows; not one the staff fills, in the admin or behind a check
    of the role."""
    growth = table_growth(facts.model, table.name)
    return facts.is_account(table) or growth is not None and growth.kind == "grows" and any(
        place.sure and not place.bounded and place.contexts & VISITORS and not place.limited and not is_for_staff(place.function) for place in growth.places)


def is_for_staff(function):
    """@manager_required, @user_passes_test(is_moderator): the name of the decorator or of the test it gets, not the rest of its arguments."""
    names = []
    for item in getattr(getattr(function, "node", None), "decorator_list", ()):
        names.append(last_name(item.func if isinstance(item, ast.Call) else item) or "")
        names += [last_name(value) or "" for value in item.args if isinstance(value, (ast.Name, ast.Attribute))] if names[-1] == "user_passes_test" else []
    return any(not STAFF_WORDS.isdisjoint(name.lower().split("_")) for name in names)


def is_of_people(facts, table, depth=0):
    """Each row is a person or belongs to one, itself or through its parent: people add them. A table without a person is a list the staff keeps."""
    if is_of_staff(table.name) and not facts.is_account(table):
        return False
    if long_rows(facts).is_person(table):
        return True
    for name, relation in table.relations.items():
        if relation.kind not in ("fk", "o2o") or MADE_BY.search(name) or is_for_the_work(name):
            continue
        parent = facts.model.django.model(relation.target) if relation.target else None
        if names_a_person(relation.target or name) or parent is not None and depth < 2 and parent.name != table.name and is_of_people(facts, parent, depth + 1):
            return True
    return False


def long_answer(repository_index, view_name, file, line):
    """LONG_TABLE: the list view answers with the rows of a table that visitors fill, all of them, whoever asks. OWN_ROWS: those the visitor who asks has
    added, one more with each use. None: neither is proven."""
    facts = facts_of_project(repository_index)
    cls = facts.class_at(view_name, file, line) if facts.model.tree(file) is not None else None
    view = facts.model.django.view(cls) if cls is not None else None
    if view is None or facts.cuts_pages(cls) is not False or sets_pages(facts) or slices_rows(facts, cls) or not is_connected(facts, cls):
        return None
    kept = cls.attributes.get("queryset")
    if kept is not None and isinstance(kept.value, (ast.Name, ast.Attribute)) and facts.model.class_info(facts.model.resolve(kept.value, kept.file)) is not None:
        return None   # queryset = Order: the class instead of its rows, every request ends in an error
    table = facts.model.django.model(view.model) if view.model else table_of_serializer(facts, cls) or table_of_answer(facts, cls)
    if table is None or not is_of_people(facts, table) or not is_filled_by_use(facts, table):
        return None
    methods = [item for item in (cls.find(name)[1] for name in ("get_queryset", "list")) if isinstance(item, FunctionInfo)]
    if is_own_list(facts, cls.find("get_queryset")[1]) or any(has_rows_of_user(nodes_of_every_answer(item.node)) for item in methods):
        return OWN_ROWS if can_be_many(facts, table) and is_record_of_events(table) and not any(asks_for_address(item) for item in methods) else None
    return LONG_TABLE if view_has_many(facts, cls, table) is True and not any(asks_for_one_parent(facts, item) for item in methods) else None


def is_record_of_events(table):
    """Each use leaves one more row: an order names a customer and a product, a request has a state, and no rule of the table allows one row per
    pair. A folder, a saved address with its country or one opinion per film stays a short list of the visitor."""
    links = {name: item.target for name, item in table.relations.items() if item.kind == "fk"}
    if any(len(names) > 1 and links.keys() >= set(names) for names in [*table.unique_sets, *map(names_in_constraint, table.constraints)]):
        return False
    ties = {target for name, target in links.items() if target != table.name and not MADE_BY.search(name) and not is_lookup(target or name)}
    return len(ties) > 1 or any(name in {"is_read", "read_at"} or not EVENT_STATES.isdisjoint(name.split("_")) for name in table.fields)


def names_in_constraint(node):
    """UniqueConstraint("author", "room", name="one_each"): the fields given one by one."""
    given = node.args if isinstance(node, ast.Call) and last_name(node.func) == "UniqueConstraint" else ()
    return [item.value for item in given if isinstance(item, ast.Constant)] if all(isinstance(item, ast.Constant) for item in given) else []


def is_lookup(name):
    """Country, OrderStatus: a table the staff keeps by hand."""
    words = WORDS.findall(name.rpartition(".")[2])
    return bool(words) and words[-1].lower().removesuffix("s") in HAND_KEPT


def asks_for_address(method):
    """self.kwargs["poll_pk"]: the address names the one object whose rows the visitor wants. Rows cut by a number the code works out are no
    whole list either."""
    return any(isinstance(item, ast.Subscript) and (isinstance(item.slice, ast.Slice) or last_name(item.value) == "kwargs") for item in own_nodes(method.node))


def asks_for_one_parent(facts, method):
    """filter(user=self.request.user.profile), filter(person=self.kwargs["person_pk"]), user.favorites: what one person or one object has."""
    asked = {"request.user", "self.kwargs"}
    asked |= {target.id for item in own_nodes(method.node) if isinstance(item, ast.Assign) and any(word in ast.unparse(item.value) for word in asked)
              for target in item.targets if isinstance(target, ast.Name)}
    for item in own_nodes(method.node):
        if isinstance(item, ast.Call) and last_name(item.func) == "filter" and any(
                ast.unparse(keyword.value).startswith("self.") or re.search(r"\b{}\b".format(re.escape(word)), ast.unparse(keyword.value))
                for keyword in item.keywords for word in asked):
            return True
        if isinstance(item, ast.Return) and item.value is not None and any(ast.unparse(item.value).startswith(word + ".") for word in asked | {"self.request.user"}):
            return True
        if isinstance(item, ast.Return) and item.value is not None and long_rows(facts).rows(item.value, method.file).kind == HANDFUL:
            return True
    return False


def table_of_serializer(facts, cls):
    kept = cls.attributes.get("serializer_class")
    found = facts.model.resolve(kept.value, kept.file) if kept is not None and isinstance(kept.value, (ast.Name, ast.Attribute)) else None
    serializer = facts.model.class_info(found) if found is not None else None
    info = facts.model.django.serializer(serializer) if serializer is not None else None
    return facts.model.django.model(info.model) if info is not None and info.model else None


def table_of_answer(facts, cls):
    method = cls.find("get_queryset")[1]
    for item in own_nodes(method.node) if isinstance(method, FunctionInfo) else ():
        if isinstance(item, ast.Return) and item.value is not None:
            table = long_rows(facts).table(item.value, method.file)
            if table is not None:
                return table
    return None


def sets_pages(facts):
    """A settings file, that of a demo site too, names the page class of all lists."""
    if "pages_by_setting" not in facts.__dict__:
        facts.pages_by_setting = any("settings" in file and '"DEFAULT_PAGINATION_CLASS"' in facts.model.source(file).replace("'", '"') for file in facts.model.files)
    return facts.pages_by_setting


def slices_rows(facts, cls):
    """list() hands the rows to a function that returns queryset[start:end]."""
    method = cls.find("list")[1]
    for call in own_nodes(method.node) if isinstance(method, FunctionInfo) else ():
        for function in (facts.model.resolve_call(call, method.file) or ()) if isinstance(call, ast.Call) else ():
            if any(isinstance(item, ast.Slice) and item.upper is not None for item in ast.walk(function.node)):
                return True
    return False
