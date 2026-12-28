"""Steps of a loop and the rows it walks: is a query in it one query per row."""
import functools
import re

from raccode.core import read_text
from raccode.syntax import (
    CONSTANT_NAME_PATTERN, ast, attribute_chain, called_name, decorator_name, holds_nodes, is_literal_text,
    is_true_constant, keyword_value, own_nodes,
)
from raccode.shapes import QUERY_MANAGERS, bound_target_names
from raccode.index import MAX_MODEL_PARENT_DEPTH, MODEL_KEY_MARK, QUERYSET_METHODS, parsed_repository_file
from raccode.facts import (
    HTTP_LIBRARIES, HTTP_METHODS, SAVE_METHODS, is_atomic_context, name_uses, queried_model,
)
from raccode.endpoints import SUBQUERY_WRAPPERS, files_with_function

# One normalisation of a way of writing for every check (design subrules-design, part 2.3).

QUERYSET_API_METHODS = {
    "all", "filter", "exclude", "get", "first", "last", "count", "exists", "create", "get_or_create",
    "update_or_create", "update", "delete", "aggregate", "annotate", "alias", "values", "values_list", "in_bulk",
    "earliest", "latest", "order_by", "reverse", "distinct", "only", "defer", "select_for_update", "bulk_create",
    "bulk_update", "iterator", "select_related", "prefetch_related", "union", "intersection", "difference", "using",
    "none", "extra", "raw", "dates", "datetimes", "get_queryset", "add", "remove", "set", "clear", "contains",
    "explain",
}   # the methods of a Django QuerySet and a related manager; a* async forms are ORM_ASYNC_METHODS


def is_reverse_manager_name(name):
    """order.item_set: the default reverse manager name <model>_set; _set, self._set: a private Python set."""
    return name.endswith("_set") and not name.startswith("_") and len(name) > len("_set")


def is_model_manager_chain(chain):
    """Order.objects..., self.model.objects, type(self).objects, sender.objects: a manager of a model class. Not a
    module named objects (nova: objects.InstanceList.get_by_uuid) and not self.objects (Django forbids a manager
    on an instance: that is a list or a dict of another class)."""
    return any(name == "objects" and index > 0 and chain[index - 1] != "self" for index, name in enumerate(chain))


def ends_in_other_api_call(node):
    """client.projects.list(), task.get_jobs(), data.getbuffer(): the value is the result of a method no queryset or
    related manager has, so it is not a queryset whatever the names before it are."""
    if not isinstance(node, ast.Call):
        return False
    name = called_name(node)
    return bool(name) and isinstance(node.func, ast.Attribute) and name not in QUERYSET_API_METHODS \
        and not (name.startswith("a") and name[1:] in QUERYSET_API_METHODS)


PERIODIC_JOB_NAME_PATTERN = re.compile(
    r"(?:^|_)(?:daily|weekly|monthly|nightly|cleanup|clean|purge|prune|expire|invalidate)(?:_|$)"
    r"|(?:^|_)(?:delete|remove)_(?:old|expired|stale)(?:_|$)")   # delete_old_notifications, remove_old_import_tasks
# clean_cached_tickets, weekly_subscription_stats_email: a scheduled job, run once per period


def is_periodic_job(function):
    """A function named as a scheduled cleanup or report, or a receiver of a periodic signal
    (@receiver(periodic_task)): one run per period reads the table once."""
    if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return False
    if PERIODIC_JOB_NAME_PATTERN.search(function.name.lower()):
        return True
    # @periodic_task(...), @scheduled_task(ScheduledTask.DAILY): a period of a day or longer set in the decorator
    return any(isinstance(item, ast.Name) and "periodic" in item.id.lower()
               or isinstance(item, ast.Attribute) and ("periodic" in item.attr.lower()
                                                       or item.attr.upper() in ("DAILY", "WEEKLY", "MONTHLY"))
               for decorator in function.decorator_list for item in ast.walk(decorator))


def deletes_rows_older_than(function):
    """A retention job: it deletes rows (delete(), chunked_delete(qs)) selected by an age cutoff
    (created_at__lt=timezone.now() - timedelta(...)): it runs once per period over the expired rows."""
    calls = [node for node in ast.walk(function) if isinstance(node, ast.Call)]
    deletes = any(called_name(node) in ("delete", "adelete") or called_name(node).endswith("_delete") for node in calls)
    def is_cutoff(value):
        return isinstance(value, ast.BinOp) and isinstance(value.op, ast.Sub) and any(
            isinstance(item, ast.Call) and called_name(item) == "now" for item in ast.walk(value.left))
    cutoffs = {target.id for node in ast.walk(function) if isinstance(node, ast.Assign) and is_cutoff(node.value)
               for target in node.targets if isinstance(target, ast.Name)}   # threshold = timezone.now() - timedelta(...)
    return deletes and any(
        keyword.arg and re.search(r"__(lt|lte|gt|gte)$", keyword.arg) and (
            is_cutoff(keyword.value) or isinstance(keyword.value, ast.Name) and keyword.value.id in cutoffs)
        for node in calls for keyword in node.keywords)


def is_worker_module(file_path):
    """A management command that loops (while not self.shutdown: ...): a worker, its queries run again and again."""
    syntax_tree = parsed_repository_file(file_path)
    return syntax_tree is None or any(isinstance(item, ast.While) for item in ast.walk(syntax_tree))


ONE_BY_ONE_COMMENT_PATTERN = re.compile(
    r"#.*(?:\bindividually\b|\bone by one\b|\bone at a time\b|\beach (?:one|row|object)\b.*\b(?:signal|delete|clear|remove)"
    r"|\bso (?:that )?(?:the )?(?:signals?|files?)\b|\b(?:pre|post)_(?:save|delete)\b"
    r"|\b(?:clean ?up|remove|delete)\b.*\b(?:storage|stored files?|blobs?)\b)", re.IGNORECASE)
COMMENT_LINES_BEFORE_LOOP = 4


def comment_asks_one_by_one(file_path, loop_node):
    """# Remove them individually, to ensure that the files are removed too: a comment at the loop (or just above
    it) says the rows are written one by one on purpose (model save/delete logic, signals)."""
    lines = read_text(file_path).splitlines()
    first = max(loop_node.lineno - 1 - COMMENT_LINES_BEFORE_LOOP, 0)
    last = getattr(loop_node, "end_lineno", loop_node.lineno) or loop_node.lineno
    return any(ONE_BY_ONE_COMMENT_PATTERN.search(line) for line in lines[first:last])


SMALL_LOOP_CAP = 25   # shelves.all()[:3], qs[:num_suggestions] with num_suggestions=6: a few rows by the code


def constant_int(node, function):
    """The int of a slice bound: a literal, a parameter with an int default or a local assigned one int once."""
    if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Sub):
        return constant_int(node.left, function)   # [:limit - len(found)]: at most limit
    if not (isinstance(node, ast.Name) and isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef))):
        return None
    arguments = function.args
    positional = arguments.posonlyargs + arguments.args
    defaults = dict(zip([item.arg for item in positional[len(positional) - len(arguments.defaults):]],
                        arguments.defaults))
    defaults.update({item.arg: value for item, value in zip(arguments.kwonlyargs, arguments.kw_defaults)
                     if value is not None})
    if node.id in defaults:
        return constant_int(defaults[node.id], None)
    values = [item.value for item in ast.walk(function) if isinstance(item, ast.Assign)
              and any(isinstance(target, ast.Name) and target.id == node.id for target in item.targets)]
    return constant_int(values[0], None) if len(values) == 1 else None


def is_small_slice(iterable, function):
    """for shelf in shelves.all()[:3]: a slice of a few rows the code caps (not a page of a list view)."""
    if not (isinstance(iterable, ast.Subscript) and isinstance(iterable.slice, ast.Slice)
            and iterable.slice.upper is not None and iterable.slice.lower is None):
        return False
    cap = constant_int(iterable.slice.upper, function)
    return cap is not None and 0 < cap <= SMALL_LOOP_CAP


def is_sequence_accumulator(function, name):
    """fin_categories: list[int] = []; fin_categories += categories: the loop joins lists (or texts), it does not sum."""
    for item in ast.walk(function):
        value = item.value if isinstance(item, (ast.Assign, ast.AnnAssign)) else None
        targets = item.targets if isinstance(item, ast.Assign) else (
            [item.target] if isinstance(item, ast.AnnAssign) else [])
        if value is None or not any(isinstance(target, ast.Name) and target.id == name for target in targets):
            continue
        if isinstance(value, (ast.List, ast.ListComp, ast.Tuple, ast.JoinedStr)) or is_literal_text(value) \
                or isinstance(value, ast.Call) and called_name(value) in ("list", "tuple", "str"):
            return True
    return False


REQUEST_PAYLOAD_NAMES = {"validated_data", "initial_data"}   # what one request sent, through a serializer
PAYLOAD_LOOKUP_METHODS = {"get"}   # one lookup per sent id, to answer "id N does not exist"; a create per item is batched


def is_request_payload_value(node, function, depth=0):
    """ids = list(validated_data.get("credentials", [])); for i in ids: the items of one validated request body (a
    payload has a size set by one client call, not by a table). A local name is followed to its assignments in the
    function (up to 2 steps)."""
    for item in ast.walk(node):
        chain = attribute_chain(item) if isinstance(item, (ast.Attribute, ast.Call)) else []
        if REQUEST_PAYLOAD_NAMES.intersection(chain) or isinstance(item, ast.Name) and item.id in REQUEST_PAYLOAD_NAMES:
            return True
    if depth >= 2 or not isinstance(node, ast.Name) or function is None:
        return False
    # rules_data = validated_data.pop("filter_rules") / else: rules_data = None; zones: list[Zone] = validated_data.pop(...)
    values = [item.value for item in ast.walk(function) if isinstance(item, (ast.Assign, ast.AnnAssign))
              and item.value is not None and not (isinstance(item.value, ast.Constant) and item.value.value is None)
              and any(isinstance(target, ast.Name) and target.id == node.id
                      for target in (item.targets if isinstance(item, ast.Assign) else [item.target]))]
    return bool(values) and all(is_request_payload_value(value, function, depth + 1) for value in values)


MODEL_GETTER_PATTERN = re.compile(r"(?:^|_)(?:model_class|get_model|model_for\w*|get_model_class)$")
MODEL_NAME_PATTERN = re.compile(r"(?:^|_)(?:model|model_class|klass|cls)$")


LOOP_ENDING_STATEMENTS = (ast.Return, ast.Break, ast.Raise)


def ends_loop_after(loop_node, node):
    """for face in faces: if not overlaps(face): continue; Face.objects.filter(...).update(...); ...; return True:
    the step that reaches the query also ends the loop, so it runs once. True when a block around the node, inside
    the loop and not inside an inner loop, ends with return/break/raise and has no continue after the node."""
    parents = {child: parent for parent in ast.walk(loop_node) for child in ast.iter_child_nodes(parent)}
    current = node
    while current is not loop_node and current in parents:
        parent = parents[current]
        if isinstance(parent, (ast.For, ast.AsyncFor, ast.While)) and parent is not loop_node \
                and current in parent.body:
            return False   # inside an inner loop: runs once per inner step
        for field in ("body", "orelse", "finalbody"):
            block = getattr(parent, field, None)
            if isinstance(block, list) and current in block:
                rest = block[block.index(current):]
                if isinstance(rest[-1], LOOP_ENDING_STATEMENTS) and not any(
                        isinstance(item, ast.Continue) for statement in rest for item in ast.walk(statement)):
                    return True
        current = parent
    return False


# --- loop sizes and row sources the code fixes (R3 ORM noise) ---

# x.append(item), x.add(item), x.update(other): the collection grows at run time, its size is not the literal
MUTATING_COLLECTION_METHODS = {"append", "extend", "insert", "add", "update", "setdefault", "appendleft", "push"}
DATABASE_AGGREGATES = {"Count", "Sum", "Avg", "Max", "Min", "StdDev", "Variance", "ArrayAgg", "StringAgg", "BoolOr",
                       "BoolAnd", "JSONBAgg"}
PREFETCH_COMMENT_PATTERN = re.compile(r"#.*\bprefetch|\bprefetch(?:ed|_related)?\b.*\bcache", re.I)


def name_bindings(scope, name, top_level_only=False):
    """Values a scope binds to a name: x = v, x: T = v, (x := v); None for a binding with no literal value
    (x += v, for x in ..., with ... as x, a tuple target, a parameter, an import)."""
    values = []
    items = scope.body if top_level_only else list(ast.walk(scope))
    for item in items:
        if isinstance(item, ast.Assign):
            for target in item.targets:
                if isinstance(target, ast.Name) and target.id == name:
                    values.append(item.value)
                elif any(isinstance(part, ast.Name) and part.id == name for part in ast.walk(target)):
                    values.append(None)
        elif isinstance(item, (ast.AnnAssign, ast.NamedExpr)) and isinstance(item.target, ast.Name) \
                and item.target.id == name:
            values.append(item.value)
        elif isinstance(item, ast.AugAssign) and isinstance(item.target, ast.Name) and item.target.id == name:
            values.append(None)
        elif isinstance(item, (ast.For, ast.AsyncFor, ast.comprehension)) and any(
                isinstance(part, ast.Name) and part.id == name for part in ast.walk(item.target)):
            values.append(None)
        elif isinstance(item, ast.withitem) and item.optional_vars is not None and any(
                isinstance(part, ast.Name) and part.id == name for part in ast.walk(item.optional_vars)):
            values.append(None)
        elif isinstance(item, (ast.Import, ast.ImportFrom)) and any(
                (alias.asname or alias.name.split(".")[0]) == name for alias in item.names):
            values.append(None)
        elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)) and name in {
                argument.arg for argument in item.args.args + item.args.kwonlyargs + item.args.posonlyargs
                + [item.args.vararg, item.args.kwarg] if argument is not None}:
            values.append(None)
    return values


def is_mutated_collection(scope, name):
    """x.append(...), x[key] = ..., del x[key]: the code adds items to the collection at run time."""
    for item in ast.walk(scope):
        if isinstance(item, ast.Call) and isinstance(item.func, ast.Attribute) \
                and isinstance(item.func.value, ast.Name) and item.func.value.id == name \
                and item.func.attr in MUTATING_COLLECTION_METHODS:
            return True
        targets = item.targets if isinstance(item, (ast.Assign, ast.Delete)) else (
            [item.target] if isinstance(item, (ast.AugAssign, ast.AnnAssign)) else [])
        if any(isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name) and target.value.id == name
               for target in targets):
            return True
    return False


def is_written_collection(value):
    """[...], (...), {...}, {k: v}: a collection written in the code with a fixed few items."""
    if isinstance(value, ast.Dict):
        return None not in value.keys   # {**other}: the size is the other mapping
    return isinstance(value, (ast.Tuple, ast.List, ast.Set)) and not any(
        isinstance(item, ast.Starred) for item in value.elts)


def is_written_collection_name(node, function, module):
    """report_templates = [{...}, {...}]; for template in report_templates: the local (or module) name only ever holds
    a collection written in the code and nothing adds to it, so the loop has those few steps.
    for key, spec in SPECS.items() of such a name too."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and not node.args \
            and node.func.attr in MAPPING_VIEW_METHODS:
        node = node.func.value
    if not isinstance(node, ast.Name):
        return False
    for scope, top_level_only in ((function, False), (module, True)):
        if scope is None:
            continue
        values = name_bindings(scope, node.id, top_level_only)
        if values:
            return all(value is not None and is_written_collection(value) for value in values) \
                and not is_mutated_collection(module if module is not None else scope, node.id)
    return False


def is_batch_flush_test(test):
    """if len(bucket) >= BULK_SIZE:, if BATCH <= len(rows):, if i % 500 == 0:, if not count % CHUNK:: the branch
    runs once per batch the loop gathered, its query is the batching itself."""
    if isinstance(test, ast.BoolOp):
        return any(is_batch_flush_test(value) for value in test.values)
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        return isinstance(test.operand, ast.BinOp) and isinstance(test.operand.op, ast.Mod)
    if not (isinstance(test, ast.Compare) and len(test.ops) == 1):
        return False
    left, operator, right = test.left, test.ops[0], test.comparators[0]
    if isinstance(left, ast.BinOp) and isinstance(left.op, ast.Mod) and isinstance(operator, ast.Eq):
        return True
    def is_len(node):
        return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "len"
    def is_size(node):
        return is_constant_name(node) or isinstance(node, ast.Constant) and isinstance(node.value, int) \
            and not isinstance(node.value, bool) and node.value > 1
    if is_len(left) and is_size(right) and isinstance(operator, (ast.GtE, ast.Gt, ast.Eq)):
        return True
    return is_len(right) and is_size(left) and isinstance(operator, (ast.LtE, ast.Lt, ast.Eq))


def is_in_batch_flush_branch(loop_node, node):
    """The query sits in the body of an if of the step that flushes a gathered batch (is_batch_flush_test), not inside
    an inner loop of that step."""
    parents = step_parents(loop_node)
    current = node
    while current is not loop_node and current in parents:
        parent = parents[current]
        if isinstance(parent, (ast.For, ast.AsyncFor, ast.While)) and parent is not loop_node \
                and current in parent.body:
            return False
        if isinstance(parent, ast.If) and current in parent.body and is_batch_flush_test(parent.test):
            return True
        current = parent
    return False


def is_grouped_rows_query(expression, function):
    """X.objects.values("month").annotate(c=Count("id")): one row per group the database already counted, a few rows
    whatever the table size (a name assigned such a query in the function too)."""
    if isinstance(expression, ast.Name) and function is not None:
        values = name_bindings(function, expression.id)
        return bool(values) and all(value is not None and is_grouped_rows_query(value, None) for value in values)
    calls = chain_calls(expression)   # outermost first
    names = [called_name(call) for call in calls]
    for index, call in enumerate(calls):
        if names[index] == "annotate" and any(
                isinstance(value, ast.Call) and called_name(value) in DATABASE_AGGREGATES
                for value in [keyword.value for keyword in call.keywords] + list(call.args)) \
                and any(name in ("values", "values_list") for name in names[index + 1:]):
            return True
    return False


def is_fallback_parameter(function, name):
    """def total(order, refunds=None): if refunds is None: refunds = order.refunds.all(): the callers pass the rows they
    already loaded, the query is only the fallback; also refunds = refunds or ..., refunds if refunds is not None
    else ...."""
    if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return False
    arguments = function.args
    if name not in {argument.arg for argument in arguments.args + arguments.kwonlyargs + arguments.posonlyargs}:
        return False
    for item in ast.walk(function):
        if isinstance(item, ast.If) and isinstance(item.test, ast.Compare) and isinstance(item.test.left, ast.Name) \
                and item.test.left.id == name and isinstance(item.test.ops[0], ast.Is) \
                and isinstance(item.test.comparators[0], ast.Constant) and item.test.comparators[0].value is None:
            return True
        if isinstance(item, ast.Assign) and any(isinstance(target, ast.Name) and target.id == name
                                                for target in item.targets):
            value = item.value
            if isinstance(value, ast.BoolOp) and isinstance(value.op, ast.Or) and isinstance(value.values[0], ast.Name) \
                    and value.values[0].id == name:
                return True
            if isinstance(value, ast.IfExp) and any(isinstance(part, ast.Name) and part.id == name
                                                    for part in ast.walk(value.test)):
                return True
    return False


def rows_iterated_elsewhere(function, name, node):
    """terminations = X.objects.filter(q); all([t.network for t in terminations]); for t in terminations: ...: the
    queryset name is iterated for its rows elsewhere in the function too, so its rows are loaded (and cached by the
    queryset) anyway; the aggregate in Python adds no query of its own."""
    if function is None:
        return False
    inside = {id(item) for item in ast.walk(node)}
    for item in ast.walk(function):
        if id(item) in inside:
            continue
        iterable = item.iter if isinstance(item, (ast.For, ast.AsyncFor, ast.comprehension)) else (
            item.args[0] if isinstance(item, ast.Call) and isinstance(item.func, ast.Name)
            and item.func.id in ("list", "tuple", "sorted", "set") and item.args else None)
        if isinstance(iterable, ast.Call) and isinstance(iterable.func, ast.Name) \
                and iterable.func.id in ROW_WRAPPER_CALLS and iterable.args:
            iterable = iterable.args[0]
        if isinstance(iterable, ast.Name) and iterable.id == name:
            return True
    return False


def comment_says_prefetched(file_path, function):
    """# ``.all()`` hits the prefetch cache in list views: the author notes in the function that the rows come from
    a prefetch_related cache, the loop over them runs no query."""
    if function is None:
        return False
    lines = read_text(file_path).splitlines()
    last = getattr(function, "end_lineno", function.lineno) or function.lineno
    docstring = ast.get_docstring(function) or ""
    return bool(re.search(r"\bprefetch", docstring, re.I)) or any(
        PREFETCH_COMMENT_PATTERN.search(line) for line in lines[function.lineno - 1:last] if "#" in line)


def sets_private_attribute_before_save(loop_node, chain):
    """for obj in objects: obj._changelog_message = msg; obj.save(): the step hands the row a private attribute its
    save() or a signal reads (a change log, a snapshot); bulk_update would skip that logic."""
    if not chain or len(chain) < 2:
        return False
    receiver = chain[0]
    for item in ast.walk(loop_node):
        targets = item.targets if isinstance(item, ast.Assign) else []
        if any(isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id == receiver
               and target.attr.startswith("_") and not target.attr.startswith("__") for target in targets):
            return True
        if isinstance(item, ast.Call) and isinstance(item.func, ast.Name) and item.func.id == "setattr" \
                and len(item.args) >= 2 and isinstance(item.args[0], ast.Name) and item.args[0].id == receiver \
                and is_literal_text(item.args[1]) and item.args[1].value.startswith("_") \
                and not item.args[1].value.startswith("__"):
            return True
    return False


def step_calls_network(loop_node):
    """for image in get_paginated(url): ...; requests.get(image["image"], timeout=...): each step makes an HTTP request
    (requests, httpx, urlopen) of its own, so a lookup query per step is small next to the network round trip."""
    for item in ast.walk(loop_node):
        if not isinstance(item, ast.Call) or item is loop_node:
            continue
        chain = attribute_chain(item.func)
        if chain[:1] and chain[0] in HTTP_LIBRARIES and chain[-1] in HTTP_METHODS or called_name(item) == "urlopen":
            return True
    return False


def is_batch_iterator_call(call):
    """batched(ids, 500), _batched(keys, size), more_itertools.chunked(...): the loop goes over batches."""
    return called_name(call).lstrip("_") in BATCH_ITERATORS


def model_varies_per_step(chain, loop_node, node=None):
    """for object_type in types: model = object_type.model_class(); model.objects.filter(...): each step queries
    another table, there is no one query for all of them."""
    if node is not None and model_of_step_item(node, loop_node):
        return True
    if "objects" not in chain[1:]:
        # queryset = model.objects.select_related(...); queryset.in_bulk(ids): the queryset of that step's model
        values = [item.value for statement in loop_node.body for item in ast.walk(statement)
                  if isinstance(item, ast.Assign) and chain[:1] and any(
                      isinstance(target, ast.Name) and target.id == chain[0] for target in item.targets)]
        return bool(values) and all("objects" in attribute_chain(value)[1:]
                                    and model_varies_per_step(attribute_chain(value), loop_node) for value in values)
    receiver = chain[:chain.index("objects", 1)]
    if receiver[0] == "self" or not receiver[0][:1].islower() or receiver[0] not in step_names(loop_node):
        return False
    if any(MODEL_GETTER_PATTERN.search(name) for name in receiver[1:]):
        return True   # object_type.model_class().objects, apps.get_model(label).objects
    if len(receiver) > 1:
        return False   # row.__class__.objects: the same table every step
    loop_targets = {item.id for item in ast.walk(loop_node.target) if isinstance(item, ast.Name)}
    if receiver[0] in loop_targets and MODEL_NAME_PATTERN.search(receiver[0]):
        return True   # for model in models: model.objects...
    # model = ot.model_class(), if model := ot.model_class():, model: type = apps.get_model(label)
    return any(value is not None and any(isinstance(call, ast.Call) and MODEL_GETTER_PATTERN.search(called_name(call) or "")
                                         for call in ast.walk(value))
               for statement in loop_node.body for value in name_bindings(statement, receiver[0]))


def model_of_step_item(node, loop_node):
    """for item in panel["items"].values(): item["model"].objects.count(), entry.model_class.objects.filter(...): the
    model is a value of the step's item (a registry entry), each step queries another table."""
    current = node.func if isinstance(node, ast.Call) else node
    while isinstance(current, (ast.Attribute, ast.Call, ast.Subscript)):
        if isinstance(current, ast.Attribute) and current.attr == "objects":
            break
        current = current.func if isinstance(current, ast.Call) else current.value
    else:
        return False
    receiver = current.value
    if isinstance(receiver, ast.Subscript) and is_literal_text(receiver.slice):
        key = receiver.slice.value
    elif isinstance(receiver, ast.Attribute) and isinstance(receiver.value, ast.Name):
        key = receiver.attr   # row.__class__ is the same table every step; _meta.model is not on a Name
    else:
        return False
    base = receiver.value
    return isinstance(base, ast.Name) and base.id in step_names(loop_node) and isinstance(key, str) \
        and key != "__class__" and bool(MODEL_NAME_PATTERN.search(key))


DJANGO_CHECK_PARAMETERS = ("app_configs",)


def is_system_check(function):
    """def check_x(app_configs, **kwargs) registered with @register(Tags.database): a Django system check, it runs at
    start and on manage.py check, not per request."""
    if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return False
    names = [argument.arg for argument in function.args.posonlyargs + function.args.args]
    return bool(names) and (names[0] in DJANGO_CHECK_PARAMETERS or names[:2] == ["self", "app_configs"])


BUDGET_COMPARE_OPS = (ast.LtE, ast.Lt, ast.Eq)
STORED_LIST_FIELD_PATTERN = re.compile(r"(?:JSON|Array|List)Field$")
ROW_GETTER_METHODS = {"get", "first", "last", "latest", "earliest"}


def spends_loop_budget(loop_node):
    """remaining -= 1; if remaining <= 0: break / limit -= deleted; if limit <= 0: return: the loop stops when a
    budget it counts down is spent, so the queries are as many as the budget, not as the rows."""
    spent = {item.target.id for item in ast.walk(loop_node) if isinstance(item, ast.AugAssign)
             and isinstance(item.op, ast.Sub) and isinstance(item.target, ast.Name)}
    if not spent:
        return False
    for item in ast.walk(loop_node):
        if not isinstance(item, ast.If) or not any(isinstance(statement, (ast.Return, ast.Break))
                                                    for statement in item.body):
            continue
        test = item.test
        if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not) and isinstance(test.operand, ast.Name) \
                and test.operand.id in spent:
            return True
        if isinstance(test, ast.Compare) and isinstance(test.left, ast.Name) and test.left.id in spent \
                and len(test.ops) == 1 and isinstance(test.ops[0], BUDGET_COMPARE_OPS) \
                and isinstance(test.comparators[0], ast.Constant) and test.comparators[0].value in (0, 1):
            return True
    return False


BOUND_QUERIES_COMMENT_PATTERN = re.compile(
    r"#.*\b(?:bound|limit|cap)s?\b.*\b(?:number of |count of )?(?:quer(?:y|ies)|lookups|round ?trips)\b", re.IGNORECASE)


def comment_bounds_queries(file_path, loop_node):
    """# Bound the number of queries when no subnet matches: a comment at the loop (or just above it) says the
    author capped the queries of this loop."""
    lines = read_text(file_path).splitlines()
    first = max(loop_node.lineno - 1 - COMMENT_LINES_BEFORE_LOOP, 0)
    last = getattr(loop_node, "end_lineno", loop_node.lineno) or loop_node.lineno
    return any(BOUND_QUERIES_COMMENT_PATTERN.search(line) for line in lines[first:last])


LOCK_CALL_PATTERN = re.compile(r"(?:^|_)(?:x?lock|advisory\w*)$|^lock_|^acquire$", re.IGNORECASE)


def locks_before_query(loop_node, node):
    """_capped_queue_lock(queue); if X.objects.filter(queue=queue).count() >= cap: the step takes a lock of its item
    and reads under it: the reads are serialized on purpose, one per locked item."""
    for item in ast.walk(loop_node):
        if isinstance(item, ast.Call) and item.lineno < node.lineno and item is not node \
                and LOCK_CALL_PATTERN.search(called_name(item) or ""):
            return True
        if isinstance(item, (ast.With, ast.AsyncWith)) and any(inner is node for inner in ast.walk(item)) and any(
                isinstance(part.context_expr, ast.Call) and LOCK_CALL_PATTERN.search(called_name(part.context_expr) or "")
                for part in item.items):
            return True
    return False


def while_between(loop_node, node):
    """A while loop inside the for loop holds the node: the node runs more than once per step."""
    return any(isinstance(item, ast.While) and any(inner is node for inner in ast.walk(item))
               for item in ast.walk(loop_node) if item is not loop_node)


def rebinds_to_locked_row(function, loop_line, name):
    """for gc in cards: gc = GiftCard.objects.select_for_update().get(pk=gc.pk): the step locks its own row and reads
    it under the lock; one query per row is the point."""
    return any(isinstance(loop, (ast.For, ast.AsyncFor)) and loop.lineno == loop_line and any(
        isinstance(item, ast.Assign) and any(isinstance(target, ast.Name) and target.id == name for target in item.targets)
        and "select_for_update" in attribute_chain(item.value)
        for statement in loop.body for item in ast.walk(statement)) for loop in ast.walk(function))


def is_row_result_call(node):
    """X.objects.bulk_create(rows), qs.get(...), qs.count(): the call returns a list, a row or a number, not a queryset."""
    return isinstance(node, ast.Call) and called_name(node) in NOT_QUERYSET_RESULT_METHODS


def chain_members(node):
    """(name, is called) along a chain, first name first: a.b.c(x).d -> [(a, F), (b, F), (c, T), (d, F)]."""
    members, called = [], False
    while True:
        if isinstance(node, ast.Call):
            node, called = node.func, True
            continue
        if isinstance(node, ast.Attribute):
            members.append((node.attr, called))
            node = node.value
        elif isinstance(node, ast.Name):
            members.append((node.id, called))
            break
        elif isinstance(node, ast.Subscript):
            node = node.value
        else:
            break
        called = False
    members.reverse()
    return members


def is_row_relation_chain(node):
    """row.relation.all(), self.items.filter(...): a related manager of one object, not Model.objects (a prefetch of
    the relation can serve it)."""
    chain = attribute_chain(node)
    return len(chain) >= 3 and "objects" not in chain and chain[0][:1].islower() and not chain[0].isupper()


ROW_VALUE_CALLS = {"len", "int", "float", "abs", "bool", "str", "round", "Decimal"}   # read a value of the row
ROW_QUERY_CALLS = {"count", "exists", "all", "filter", "exclude", "first", "last", "get", "aggregate", "values",
                   "values_list"}   # row.items.count() > 0: a query the database could answer for all rows at once


def computes_per_row(comprehension):
    """any(grants_access(storage, user) for storage in storages): a function of the project runs for each row, the
    database has no value to aggregate (len(row.items), int(row.total) still read a value of the row)."""
    element = comprehension.elt
    targets = {item.id for generator in comprehension.generators for item in ast.walk(generator.target)
               if isinstance(item, ast.Name)}
    if isinstance(element, ast.Subscript) and isinstance(element.slice, ast.Name) and element.slice.id in targets \
            and not (isinstance(element.value, ast.Name) and element.value.id in targets):
        return True   # max(TLP[name] for name in values_list("tlp")): a Python mapping of each value, not a column
    while isinstance(element, ast.IfExp):   # line.variant.is_preorder_active() if line.variant else False
        if isinstance(element.body, ast.Call) and called_name(element.body) not in ROW_VALUE_CALLS:
            return True
        element = element.orelse
    # table.category_of(team) is not None, email.address.lower() in wanted: the condition compares what a Python
    # call returns for each row, a value no column holds
    while isinstance(element, (ast.Compare, ast.BoolOp, ast.UnaryOp)):
        operands = [element.left, *element.comparators] if isinstance(element, ast.Compare) else (
            element.values if isinstance(element, ast.BoolOp) else [element.operand])
        if any(isinstance(item, ast.Call) and called_name(item) not in ROW_VALUE_CALLS | ROW_QUERY_CALLS and any(
                isinstance(name, ast.Name) and name.id in targets for name in ast.walk(item)) for item in operands):
            return True
        if len(operands) != 1:
            return False
        element = operands[0]
    return isinstance(element, ast.Call) and called_name(element) not in ROW_VALUE_CALLS


def prefetched_by_call(function_node, iterable):
    """prefetch_related_objects([item], "bundles") earlier in the function, then any(... for a in item.bundles.all()):
    the relation is read from the cache that call filled."""
    chain = attribute_chain(iterable)
    if function_node is None or len(chain) < 2:
        return False
    relation = chain[-2] if chain[-1] in ("all", "count") else chain[-1]
    return any(isinstance(node, ast.Call) and called_name(node) == "prefetch_related_objects" and any(
        is_literal_text(argument) and argument.value.split("__")[0] == relation for argument in node.args[1:])
        for node in ast.walk(function_node))


def is_scalar_comparison(call_node):
    """min(a.start_date, b.end_date): min() or max() of several values compares them, it does not read rows."""
    return called_name(call_node) in ("min", "max") and isinstance(call_node.func, ast.Name) and len(call_node.args) > 1


def is_indexed_lookup_field(field_name, field_index):
    """A lookup field with an index: pk, id, an indexed field, or project_id of an indexed foreign key project."""
    if "__" in field_name:
        return False   # ticket__status: a condition on another table, not an index of this one
    if field_name in ("pk", "id"):
        return True
    return field_index.get(field_name) is True or (field_name.endswith("_id") and field_index.get(field_name[:-3]) is True)


# methods of a manager that return a list, a row, a number or a dict, not a queryset: len(created) is no query
NOT_QUERYSET_RESULT_METHODS = {"bulk_create", "bulk_update", "get", "first", "last", "count", "exists", "create",
                               "get_or_create", "update_or_create", "aggregate", "in_bulk", "update", "delete",
                               "earliest", "latest"}


def under_prefetch_check(function_node, node):
    """len(obj.labels.all()) in the body of if has_model_field_prefetched(obj, 'labels'): the rows are in memory."""
    for statement in own_nodes(function_node):
        if isinstance(statement, ast.If) and not isinstance(statement.test, ast.UnaryOp) and any(
                isinstance(item, ast.Call) and "prefetch" in called_name(item).lower()
                for item in ast.walk(statement.test)) \
                and any(item is node for child in statement.body for item in ast.walk(child)):
            return True
    return False


TEXT_SEARCH_LOOKUPS = ("__icontains", "__contains", "__istartswith", "__iendswith", "__endswith", "__iexact",
                       "__regex", "__iregex", "__search", "__trigram_similar", "__ilike", "__like", "__unaccent",
                       "__trigram_word_similar", "__has_key", "__has_keys", "__has_any_keys")
# ilike/like (custom lookups, saleor), JSON keys: a B-tree index of the column does not serve them


def trims_table(function_node, model_name):
    """The function counts the rows of the model and deletes some of them (keep the newest BARCODE_RESULTS_MAX_NUM):
    the table stays as small as that maximum, an index would not pay off."""
    chains = [attribute_chain(node) for node in own_nodes(function_node) if isinstance(node, ast.Call)]
    model_chains = [chain for chain in chains if chain[:2] == [model_name, "objects"]]
    return any(chain[-1] == "count" for chain in model_chains) and any(chain[-1] == "delete" for chain in model_chains)


CLI_VARIADIC_DECORATORS = {"argument"}
MODEL_SCHEMA_CALLS = {"get_models", "get_model", "get_app_configs", "getmembers"}

LOOKUP_FALLBACK_EXCEPTIONS = {"MultipleObjectsReturned", "DoesNotExist", "ObjectDoesNotExist", "IntegrityError",
                              "ProtectedError"}   # except ProtectedError: obj.active = False; obj.save(): the rows delete() refused
LAZY_QUERYSET_METHODS = {"filter", "exclude", "order_by", "annotate", "select_related", "prefetch_related",
                         "distinct", "only", "defer", "union", "using"}   # build a queryset, run no query
SUBMITTED_ITEM_NAMES = {"cleaned_data", "FILES", "forms", "formset", "files"}   # what one request submits


def reads_item_form(loop_node):
    """for p in self.positions: ... p.form.cleaned_data: every item carries a form bound to this request, so the
    loop goes over what one request submitted."""
    targets = {target.id for target in ast.walk(loop_node.target) if isinstance(target, ast.Name)}
    return any(isinstance(inner, ast.Attribute) and inner.attr == "cleaned_data"
               and isinstance(inner.value, ast.Attribute) and inner.value.attr == "form"
               and isinstance(inner.value.value, ast.Name) and inner.value.value.id in targets
               for statement in loop_node.body for inner in ast.walk(statement))


BATCH_ITERATORS = {"batched", "chunked", "chunks", "grouper", "batch_iterator"}


@holds_nodes
@functools.lru_cache(maxsize=256)
def batch_variable_names(function_node):
    """Names that hold a batch inside the loops of a function: for batch in batched(ids, 500), chunk = ids[i:i + n]."""
    names = set()
    for loop in ast.walk(function_node):
        if not isinstance(loop, (ast.For, ast.AsyncFor, ast.While)):
            continue
        if isinstance(loop, (ast.For, ast.AsyncFor)) and isinstance(loop.iter, ast.Call) \
                and is_batch_iterator_call(loop.iter):
            names |= {target.id for target in ast.walk(loop.target) if isinstance(target, ast.Name)}
        for node in ast.walk(loop):
            if isinstance(node, (ast.Assign, ast.NamedExpr)) and is_batch_slice(node.value):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                names |= {target.id for target in targets if isinstance(target, ast.Name)}
        if isinstance(loop, ast.While):
            names |= while_step_collection_names(loop)
    return frozenset(names)


def while_step_collection_names(loop):
    """while targets: links = X.filter(linked_to__in=targets); targets = {s.pk for s in stubs}: a walk by levels
    (or a queue of groups) builds the collection of each step in the step itself; one query per step goes over
    the whole level. Names bound in the while body (not in a for loop inside it) to a comprehension, a set/list
    literal or set()/list()/tuple() of something."""
    names = set()
    pending = list(loop.body)
    while pending:
        statement = pending.pop()
        if isinstance(statement, (ast.For, ast.AsyncFor, ast.While, ast.FunctionDef, ast.AsyncFunctionDef,
                                  ast.ClassDef)):
            continue
        if isinstance(statement, ast.Assign) and is_step_collection_value(statement.value):
            names |= {target.id for target in statement.targets if isinstance(target, ast.Name)}
        for field in ("body", "orelse", "finalbody", "handlers"):
            pending.extend(getattr(statement, field, None) or ())
    return names


def is_step_collection_value(value):
    if isinstance(value, (ast.SetComp, ast.ListComp, ast.DictComp, ast.Set)) or isinstance(value, ast.List) and value.elts:
        return True
    return isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id in ("set", "list", "tuple") \
        and bool(value.args)


def is_batch_slice(value):
    """ids[i:i + n], list(qs.values_list("pk", flat=True)[:500]), await sync_to_async(list)(qs[:n]),
    list(islice(ids, n)): one batch of a sequence."""
    if isinstance(value, ast.Await):
        value = value.value
    if isinstance(value, ast.Call) and value.args and (
            called_name(value) in ("list", "tuple") or isinstance(value.func, ast.Call)
            and called_name(value.func) == "sync_to_async"):
        value = value.args[0]
    if isinstance(value, ast.Call) and called_name(value) == "islice":
        return True
    return isinstance(value, ast.Subscript) and isinstance(value.slice, ast.Slice)


@functools.lru_cache(maxsize=None)
def takes_only_named_kwargs(method_name):
    """Every definition of the method in the repository takes **kwargs and only looks values up by name
    (kwargs.get('password')) or stores the dict whole (json.dumps(kwargs)): the extra keys of the client change
    no field. A name with no definition in the repository is not known to be safe."""
    definitions = []
    for file_path in files_with_function(method_name):
        syntax_tree = parsed_repository_file(file_path)
        definitions += [node for node in ast.walk(syntax_tree) if isinstance(node, ast.FunctionDef)
                        and node.name == method_name] if syntax_tree else []
    return bool(definitions) and all(reads_kwargs_by_name_only(definition) for definition in definitions)


def reads_kwargs_by_name_only(function_node):
    """The function has **kwargs and each use of it is kwargs.get(...) or an argument of json.dumps/json.dump, or handed on to super() of the same method."""
    if function_node.args.kwarg is None:
        return False
    kwargs_name = function_node.args.kwarg.arg
    allowed_uses = set()
    for node in ast.walk(function_node):
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) \
                    and node.func.value.id == kwargs_name and node.func.attr == "get":
                allowed_uses.add(id(node.func.value))
            if called_name(node) in SERIALIZING_CALLS:
                allowed_uses |= {id(argument) for argument in node.args}
            if attribute_chain(node)[:1] == ["super"] and called_name(node) == function_node.name:
                allowed_uses |= {id(keyword.value) for keyword in node.keywords if keyword.arg is None}   # super().f(**kwargs)
    return all(id(node) in allowed_uses for node in ast.walk(function_node)
               if isinstance(node, ast.Name) and node.id == kwargs_name)


SERIALIZING_CALLS = {"dumps", "dump"}


def is_counted_attempt_loop(while_node):
    """while response.is_redirect and redirect_count < max_redirects: ... redirect_count += 1: steps of one request
    (redirects, retries) up to a limit, not a loop over items."""
    counters = {item.left.id for item in ast.walk(while_node.test) if isinstance(item, ast.Compare)
                and isinstance(item.left, ast.Name) and isinstance(item.ops[0], (ast.Lt, ast.LtE))}
    return any(isinstance(statement, ast.AugAssign) and isinstance(statement.op, ast.Add)
               and isinstance(statement.target, ast.Name) and statement.target.id in counters
               for body_statement in while_node.body for statement in ast.walk(body_statement))


def starred_source(node):
    """*(model for model, _ in GENERATED_ALBUMS) and *GENERATED_ALBUMS: the collection the items come from."""
    if isinstance(node, (ast.GeneratorExp, ast.ListComp, ast.SetComp)) and len(node.generators) == 1:
        return node.generators[0].iter
    return node


ORM_MODULE_WORDS = ("django", "rest_framework")
OTHER_ORM_MODULES = ("sqlalchemy", "mongoengine", "peewee", "pymongo")


def imports_orm(module_node):
    """The module imports Django (or DRF) or a models module (from .models import X, from app import models):
    save()/delete() there may be Django ORM writes. Without such an import they belong to another API; a models
    module next to an import of another ORM (sqlalchemy) is that ORM's."""
    found_models = other_orm = False
    for item in ast.walk(module_node):
        if isinstance(item, ast.Import):
            names = [alias.name for alias in item.names]
        elif isinstance(item, ast.ImportFrom):
            names = [item.module or ""] + [alias.name for alias in item.names]
        else:
            continue
        for name in names:
            parts = name.split(".")
            if parts[0] in ORM_MODULE_WORDS:
                return True
            other_orm = other_orm or parts[0] in OTHER_ORM_MODULES
            found_models = found_models or "models" in parts
    return found_models and not other_orm


@holds_nodes
@functools.lru_cache(maxsize=256)
def subquery_node_ids(function_node):
    """Ids of the nodes inside Subquery(...)/Exists(...): a part of the outer query (OuterRef), not a query of
    its own."""
    ids = set()
    for item in ast.walk(function_node):
        if isinstance(item, ast.Call) and called_name(item) in SUBQUERY_WRAPPERS:
            for argument in [*item.args, *(keyword.value for keyword in item.keywords)]:
                ids.update(id(inner) for inner in ast.walk(argument))
    return frozenset(ids)


def is_paging_while(while_node):
    """while True: pks = list(qs.values_list("pk", flat=True)[:500]) ... or while batch := list(islice(ids, n)):
    each step takes one batch of rows, so a query per step is the batching itself."""
    for statement in [while_node.test, *while_node.body]:
        for item in ast.walk(statement):
            if isinstance(item, ast.Subscript) and isinstance(item.slice, ast.Slice) and item.slice.upper is not None:
                return True
            if isinstance(item, ast.Call) and called_name(item) == "islice":
                return True
    return False


def is_polling_while(while_node):
    """while time.monotonic() < deadline: job.refresh_from_db(); time.sleep(1): one query per poll, on purpose."""
    if any(isinstance(item, ast.Call) and called_name(item) in POLL_CLOCK_CALLS for item in ast.walk(while_node.test)):
        return True   # while time.monotonic() < deadline: the loop waits for a state, it does not go over rows
    return any(isinstance(item, ast.Call) and called_name(item) == "sleep"
               for statement in while_node.body for item in ast.walk(statement))


POLL_CLOCK_CALLS = {"monotonic", "time", "perf_counter"}
REQUEST_PAYLOAD_PATTERN = re.compile(r"\brequest\.(?:data|POST|GET|query_params)\b")
PER_ROW_IO_CALLS = {"send", "send_mail", "send_messages", "open", "urlopen", "upload", "download"}
RELATION_NEW_QUERY_METHODS = {"filter", "exclude", "only", "defer", "order_by", "values", "values_list", "annotate"}


def function_definitions_named(name, file_path):
    """FunctionDefs of that name in the file, else in the one other Python file of the repository that defines it."""
    tree = parsed_repository_file(file_path)
    found = [node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
             and node.name == name] if tree is not None else []
    if found:
        return found
    paths = {path for path, _, text in name_uses(name) if path.endswith(".py")
             and re.match(r"\s*(async\s+)?def\s+{}\(".format(re.escape(name)), text)}
    if len(paths) != 1:
        return []
    tree = parsed_repository_file(next(iter(paths)))
    return [node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == name] if tree is not None else []


QUERYSET_READING_ATTRIBUTES = {"count", "exists", "first", "last", "get", "values_list", "values", "aggregate",
                               "iterator", "all", "filter", "exclude"}


def callee_reads_rows(call_node, positions, keywords, file_path):
    """The project function the queryset is handed to iterates it (for config in configs, list(configs), configs[0],
    configs.count()): its rows are read there, once per step of the caller's loop. Unknown functions read nothing
    the check can see."""
    for definition in function_definitions_named(called_name(call_node), file_path):
        parameters = [argument.arg for argument in definition.args.args]
        if parameters[:1] in (["self"], ["cls"]) and isinstance(call_node.func, ast.Attribute):
            parameters = parameters[1:]
        names = {parameters[index] for index in positions if index < len(parameters)} | set(keywords)
        for node in ast.walk(definition):
            if isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)) and isinstance(node.iter, ast.Name) \
                    and node.iter.id in names:
                return True
            if isinstance(node, ast.Call) and called_name(node) in ROW_CONSUMING_CALLS and any(
                    isinstance(argument, ast.Name) and argument.id in names for argument in node.args):
                return True
            if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name) and node.value.id in names:
                return True
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in names \
                    and node.attr in QUERYSET_READING_ATTRIBUTES:
                return True
    return False


PREFETCH_UNSERVED_WRITES = {"delete", "update", "create", "add", "remove", "clear", "set", "bulk_create", "get_or_create",
                          "update_or_create"}
# calls that read every row of a queryset handed to them: list(row.items.all()) still runs the query here
ROW_CONSUMING_CALLS = {"list", "len", "sorted", "set", "tuple", "sum", "any", "all", "max", "min", "enumerate", "zip",
                       "dict", "frozenset", "next", "iter", "map", "filter", "reversed", "print", "str", "repr", "bool"}
VALIDATION_HOOK_PATTERN = re.compile(r"(clean|validate)(_\w+)?$")   # Django clean(), DRF validate_<field>()


def is_constant_name(node):
    """MAX_ATTEMPTS, self.RESULT_MERGE_ATTEMPTS, Model.SOFT_UNIQUE_TOGETHER: an UPPER_CASE name or attribute is a
    constant of the code, not a table."""
    name = node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else ""
    return name.isupper()


def is_bounded_range(iterable):
    """range(10), range(self.MAX_ATTEMPTS): a fixed number of steps (ten emergency codes, retries), not rows of a
    table; range(0, len(ids), BATCH): one step per batch, and a query per batch is the batching itself."""
    if not (isinstance(iterable, ast.Call) and isinstance(iterable.func, ast.Name) and iterable.func.id == "range"):
        return False
    if len(iterable.args) == 1:
        return isinstance(iterable.args[0], ast.Constant) and isinstance(iterable.args[0].value, int) \
            or is_constant_name(iterable.args[0])
    return len(iterable.args) == 3


def is_literal_collection(iterable):
    """for cls in (UnifiedJobTemplate, UnifiedJob): a tuple, list or set written in the code has a fixed few items."""
    return isinstance(iterable, (ast.Tuple, ast.List, ast.Set)) and not any(
        isinstance(item, ast.Starred) for item in iterable.elts)


# es.delete(index=..., id=...) is another API; media_file.delete(force=True) is the model's own delete(), which a
# queryset delete skips
MODEL_DELETE_KEYWORDS = {"using", "keep_parents"}


def is_branch_save_of_self(loop_node, save_node, chain):
    """self.instance.save() (or self.save()) in an if or except branch of the loop: the one object of the instance,
    saved when a row hits that branch (an error, a merge of the parent), not one query per row."""
    if chain[:1] != ["self"] or len(chain) > 3:
        return False
    for item in ast.walk(loop_node):
        branches = [item.body, item.orelse] if isinstance(item, ast.If) else (
            [item.body] if isinstance(item, ast.ExceptHandler) else [])
        if any(save_node is part for branch in branches for statement in branch for part in ast.walk(statement)):
            return True
    return False


def is_sdk_listing_row(loop_node, chain):
    """for blob in bucket.list_blobs(prefix=...): blob.delete(): rows of a cloud SDK listing; a Django manager or
    queryset has no list_* method."""
    names = {item.id for item in ast.walk(loop_node.target) if isinstance(item, ast.Name)}
    return len(chain) == 2 and chain[0] in names and isinstance(loop_node.iter, ast.Call) \
        and called_name(loop_node.iter).startswith("list_")


def is_reread_for_next_call(loop_node, refresh_node, chain):
    """for child in children: child.refresh_from_db(); child.move_to(...): an earlier step changed the row, the next
    call needs it fresh; that call is the per-row work, the refresh itself has no bulk form."""
    if len(chain) != 2:
        return False
    for item in ast.walk(loop_node):
        if isinstance(item, ast.Call) and item.lineno > refresh_node.lineno \
                and called_name(item) != "refresh_from_db" and (
                    attribute_chain(item)[:1] == chain[:1] and len(attribute_chain(item)) == 2
                    or any(isinstance(argument, ast.Name) and argument.id == chain[0] for argument in item.args)):
            return True
    return False


def is_saved_before_leaving_loop(loop_node, save_node, loop_count):
    """for credential in credentials: ...; credential.save(); return: the statement after the call leaves the loop, so
    it runs once, not once per row. break leaves only the innermost loop: it counts when this is the only for loop."""
    leaving = (ast.Return,) + ((ast.Break,) if loop_count == 1 else ())
    for node in ast.walk(loop_node):
        for field_name in ("body", "orelse", "finalbody"):
            statements = getattr(node, field_name, None)
            if not isinstance(statements, list):
                continue
            for statement, following in zip(statements, statements[1:]):
                if isinstance(following, leaving) and (
                        isinstance(statement, ast.Expr) and statement.value is save_node
                        or isinstance(statement, ast.With) and any(item is save_node for item in ast.walk(statement))):
                    return True   # with transaction.atomic(): qs.delete(); then return: a retry loop writes once
    return False


def isolates_each_row(loop_node, write_node):
    """The write is the body of a try inside the loop whose handlers go on with the next row (log, pass, continue;
    never raise), or of a with transaction.atomic() inside the loop: one row that fails is skipped or rolled back
    alone. queryset.update()/bulk_update would fail or roll back every row together."""
    for node in ast.walk(loop_node):
        if node is loop_node:
            continue
        if isinstance(node, ast.Try) and node.handlers and any(
                item is write_node for statement in node.body for item in ast.walk(statement)) \
                and not any(isinstance(item, ast.Raise) for handler in node.handlers for item in ast.walk(handler)):
            return True
        if isinstance(node, (ast.With, ast.AsyncWith)) and any(is_atomic_context(item.context_expr) for item in node.items) \
                and any(item is write_node for statement in node.body for item in ast.walk(statement)):
            return True
    return False


def is_lazy_union_operand(node, loop_node):
    """events |= action.audit_events.all(), a | b.filter(...) in the loop: the queryset joins a union that runs once
    after the loop; building it runs no query."""
    return any(isinstance(item, ast.AugAssign) and isinstance(item.op, ast.BitOr) and item.value is node
               or isinstance(item, ast.BinOp) and isinstance(item.op, ast.BitOr) and node in (item.left, item.right)
               for item in ast.walk(loop_node))


def is_existence_check_per_item(node, loop_node):
    """try: X.objects.get(id=item_id) except X.DoesNotExist: raise ValidationError(f"... {item_id} does not exist"):
    one lookup per item to say which one is missing, the answer a bulk read cannot give."""
    for item in ast.walk(loop_node):
        if isinstance(item, ast.Try) and any(node in ast.walk(statement) for statement in item.body):
            for handler in item.handlers:
                kinds = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
                names = [attribute_chain(kind)[-1:] for kind in kinds] if handler.type else []
                if any(name and name[0].endswith("DoesNotExist") for name in names) \
                        and any(isinstance(statement, ast.Raise) for statement in ast.walk(handler)):
                    return True
    return False


def is_get_or_create_step(node, loop_node):
    """row = X.objects.filter(id=uuid).first(); if row is None: row = X.objects.create(id=uuid, ...): a get-or-create of
    each item, its create needs the values of that item."""
    target = None
    for item in ast.walk(loop_node):
        if isinstance(item, ast.Assign) and item.value is node and len(item.targets) == 1 \
                and isinstance(item.targets[0], ast.Name):
            target = item.targets[0].id
    if target is None:
        return False
    for item in ast.walk(loop_node):
        if isinstance(item, ast.If) and (
                isinstance(item.test, ast.Compare) and isinstance(item.test.left, ast.Name)
                and item.test.left.id == target and isinstance(item.test.ops[0], ast.Is)
                or isinstance(item.test, ast.UnaryOp) and isinstance(item.test.op, ast.Not)
                and isinstance(item.test.operand, ast.Name) and item.test.operand.id == target) \
                and any(isinstance(call, ast.Call) and called_name(call) == "create" for call in ast.walk(item)):
            return True
    return False


def updates_value_per_item(node, loop_node):
    """for key, value in settings_dict.items(): X.objects.filter(key=key).update(value=encode(key, value)): each row
    gets a value of its own, one update() cannot write them."""
    loop_names = step_bound_names(loop_node)   # canonical = objs.first() of the step's own objs counts too
    return bool(loop_names) and bool(node.keywords) and any(
        loop_names & {item.id for item in ast.walk(keyword.value) if isinstance(item, ast.Name)}
        for keyword in node.keywords)


LOOKUP_RESULT_METHODS = {"first", "last", "get", "exists", "afirst", "alast", "aget", "aexists"}


def step_parents(loop_node):
    return {child: parent for parent in ast.walk(loop_node) for child in ast.iter_child_nodes(parent)}


def lookup_result_names(loop_node):
    """existing = X.objects.filter(...).first(), if item := qs.exists(): names a step binds to the answer of a
    lookup query."""
    names = set()
    for item in ast.walk(loop_node):
        value = item.value if isinstance(item, (ast.Assign, ast.NamedExpr)) else None
        targets = item.targets if isinstance(item, ast.Assign) else [item.target] if isinstance(item, ast.NamedExpr) \
            else []
        if isinstance(value, ast.Call) and called_name(value) in LOOKUP_RESULT_METHODS \
                and isinstance(value.func, ast.Attribute):
            names |= {target.id for target in targets if isinstance(target, ast.Name)}
    return names


def is_lookup_branch_write(node, loop_node):
    """existing = X.objects.filter(...).first(); if not existing: X.objects.create(...) (or else:, or after
    if existing: ...; continue): the write runs for the items the lookup did not find, one row per item, the upsert
    of an import; the lookup is the query to batch. A test that is itself the query (if not qs.exists(): create)
    is not this form."""
    names = lookup_result_names(loop_node)
    if not names:
        return False
    def tests_name(test):
        return any(isinstance(item, ast.Name) and item.id in names for item in ast.walk(test))
    parents = step_parents(loop_node)
    current = node
    while current is not loop_node and current in parents:
        parent = parents[current]
        if isinstance(parent, (ast.For, ast.AsyncFor, ast.While)) and parent is not loop_node:
            return False   # an inner loop: one write per inner step
        if isinstance(parent, ast.If) and tests_name(parent.test):
            return True
        for field in ("body", "orelse"):
            block = getattr(parent, field, None)
            if isinstance(block, list) and current in block:
                for earlier in block[:block.index(current)]:
                    if isinstance(earlier, ast.If) and tests_name(earlier.test) and earlier.body \
                            and isinstance(earlier.body[-1], (ast.Continue, ast.Return)):
                        return True   # if existing: yield existing; continue
        current = parent
    return False


def is_lazy_step_queryset(node, loop_node):
    """candidates = objs.exclude(id=canonical.id); candidates.update(...): the queryset is only built here, its one
    use is a query call reported on its own line."""
    parents = step_parents(loop_node)
    statement = parents.get(node)
    if called_name(node) not in LAZY_QUERYSET_METHODS | {"all"} or not isinstance(statement, ast.Assign) \
            or statement.value is not node or len(statement.targets) != 1 \
            or not isinstance(statement.targets[0], ast.Name):
        return False
    name = statement.targets[0].id
    uses = [item for item in ast.walk(loop_node) if isinstance(item, ast.Name) and item.id == name
            and isinstance(item.ctx, ast.Load)]
    if len(uses) != 1:
        return False
    attribute = parents.get(uses[0])
    call = parents.get(attribute)
    return isinstance(attribute, ast.Attribute) and isinstance(call, ast.Call) and call.func is attribute \
        and attribute.attr in QUERYSET_METHODS


def step_bound_names(loop_node):
    """The loop target names and every name the step assigns from them (canonical = objs.first(), objs from the
    loop value): values that differ per step."""
    names = {item.id for item in ast.walk(loop_node.target) if isinstance(item, ast.Name)} \
        if isinstance(loop_node, (ast.For, ast.AsyncFor)) else set()
    assignments = [item for item in ast.walk(loop_node) if isinstance(item, ast.Assign)]
    changed = bool(names)
    while changed:
        changed = False
        for item in assignments:
            if names & {name.id for name in ast.walk(item.value) if isinstance(name, ast.Name)}:
                for target in item.targets:
                    for name in ast.walk(target):
                        if isinstance(name, ast.Name) and name.id not in names:
                            names.add(name.id)
                            changed = True
    return names


def gets_row_to_delete(node, loop_node):
    """obj = Translation.objects.get(uuid=uuid); obj.delete(): the step looks up one row to delete it through its
    model (signals, files, replace_by), the deletion of each entry of a log; filter(...).delete() is no such form."""
    parents = step_parents(loop_node)
    statement = parents.get(node)
    if not (isinstance(statement, ast.Assign) and statement.value is node and len(statement.targets) == 1
            and isinstance(statement.targets[0], ast.Name)):
        return False
    name = statement.targets[0].id
    return any(isinstance(item, ast.Call) and attribute_chain(item.func) in ([name, "delete"], [name, "adelete"])
               for item in ast.walk(loop_node))


TERMINAL_PROMPT_CALLS = {("input",), ("getpass",), ("getpass", "getpass"), ("click", "prompt"), ("click", "confirm"),
                         ("typer", "prompt"), ("typer", "confirm")}


def calls_input(function):
    """The function asks the person at the terminal (input(), getpass(), click/typer prompt or confirm): an
    interactive setup run by hand."""
    return function is not None and any(isinstance(item, ast.Call) and tuple(attribute_chain(item.func))
                                        in TERMINAL_PROMPT_CALLS for item in ast.walk(function))


def renumbers_children(loop_node, chain, outer_loops=()):
    """for idx, image in enumerate(self.product.images.all()): image.display_order = idx; image.save(): the
    children of one object get their positions, a value of its own per row (a few rows of one parent)."""
    if not isinstance(loop_node, (ast.For, ast.AsyncFor)) or not isinstance(loop_node.iter, ast.Call) \
            or called_name(loop_node.iter) != "enumerate" or not loop_node.iter.args \
            or not isinstance(loop_node.target, ast.Tuple) or len(loop_node.target.elts) != 2:
        return False
    index, row = loop_node.target.elts
    source = attribute_chain(loop_node.iter.args[0])
    outer_names = {item.id for loop in outer_loops if isinstance(loop, (ast.For, ast.AsyncFor))
                   for item in ast.walk(loop.target) if isinstance(item, ast.Name)}
    if not (isinstance(index, ast.Name) and isinstance(row, ast.Name) and chain[:1] == [row.id]
            and len(source) >= 3 and source[-1] in ("all", "order_by", "filter") and source[0] not in outer_names
            and "objects" not in source):
        return False   # one object's relation (self.product.images.all(), instance.vouchers.order_by(...))
    return any(isinstance(item, ast.Assign) and any(isinstance(name, ast.Name) and name.id == index.id
                                                    for name in ast.walk(item.value))
               and any(isinstance(target, ast.Attribute) and attribute_chain(target)[:1] == [row.id]
                       for target in item.targets) for item in ast.walk(loop_node))


def is_settings_value(node, function, depth=0):
    """role_config_list = settings.SSO_CONFIG.roles.get(key, []); for role in role_config_list: a configured list,
    followed through a local name (up to 2 steps)."""
    if is_settings_loop(node) or isinstance(node, ast.Call) and called_name(node) == "getattr" and node.args \
            and isinstance(node.args[0], ast.Name) and node.args[0].id == "settings":
        return True
    if isinstance(node, (ast.Call, ast.Subscript)):   # getattr(settings, "MAP", {}).get(key, []), settings.X[key]
        inner = node.value if isinstance(node, ast.Subscript) else (
            node.func.value if isinstance(node.func, ast.Attribute) else None)
        if inner is not None and inner is not node and is_settings_value(inner, function, depth):
            return True
    if depth >= 2 or not isinstance(node, ast.Name) or function is None:
        return False
    values = [item.value for item in ast.walk(function) if isinstance(item, ast.Assign)
              and any(isinstance(target, ast.Name) and target.id == node.id for target in item.targets)]
    return bool(values) and all(is_settings_value(value, function, depth + 1) for value in values)


def is_settings_loop(iterable):
    """for config in settings.SSO_CONFIG["roles"]: a list the deployment configures, not a table."""
    while isinstance(iterable, (ast.Subscript, ast.Call)):
        iterable = iterable.value if isinstance(iterable, ast.Subscript) else (
            iterable.func.value if isinstance(iterable.func, ast.Attribute) else iterable.func)
    chain = attribute_chain(iterable)
    return len(chain) >= 2 and chain[0] == "settings"


def is_dict_lookup(node):
    """parents.get(pk, set()), inputs.get('required', []): a dict read with a default or a text key. QuerySet.get takes
    lookups as keywords (or Q objects), never a key and a default."""
    return called_name(node) == "get" and not node.keywords and "objects" not in attribute_chain(node) and (
        len(node.args) == 2 or bool(node.args) and is_literal_text(node.args[0]))


def url_host_from(url, names):
    """The host part of a URL comes from one of the names: f"{host}/api", f"http://{node.ip}:8000/x",
    "http://%s/x" % ip, host + "/api", "{}/api".format(worker.url)."""
    def mentions(node):
        return node is not None and any(isinstance(item, ast.Name) and item.id in names for item in ast.walk(node))
    if isinstance(url, ast.JoinedStr) and url.values:
        first = url.values[0]
        if isinstance(first, ast.FormattedValue):
            return mentions(first.value)
        if isinstance(first, ast.Constant) and re.match(r"^\w+://$", str(first.value)) and len(url.values) > 1:
            return isinstance(url.values[1], ast.FormattedValue) and mentions(url.values[1].value)
        return False
    if isinstance(url, ast.BinOp) and isinstance(url.op, ast.Add):
        left = url
        while isinstance(left, ast.BinOp) and isinstance(left.op, ast.Add):
            left = left.left
        if isinstance(left, ast.Constant) and re.match(r"^\w+://$", str(left.value)):
            return mentions(url.left.right if isinstance(url.left, ast.BinOp) else url.right)
        return mentions(left)
    if isinstance(url, ast.BinOp) and isinstance(url.op, ast.Mod) and isinstance(url.left, ast.Constant):
        values = url.right.elts if isinstance(url.right, ast.Tuple) else [url.right]
        return re.match(r"^(\w+://)?%s", str(url.left.value)) is not None and bool(values) and mentions(values[0])
    if isinstance(url, ast.Call) and called_name(url) == "format" and isinstance(url.func, ast.Attribute) and \
            isinstance(url.func.value, ast.Constant):
        return re.match(r"^(\w+://)?\{", str(url.func.value.value)) is not None and bool(url.args) and mentions(url.args[0])
    if isinstance(url, ast.Call) and called_name(url) in ("urljoin", "join") and url.args:
        return mentions(url.args[0])
    return False


def is_branch_on_loop_value(loop_node, node):
    """for name in names: if name == 'credentials': <query>: the branch runs for one value of the loop, once for a list
    of distinct names (not for rows: those are compared by attribute)."""
    loop_names = {target.id for target in ast.walk(loop_node.target) if isinstance(target, ast.Name)}
    for branch in ast.walk(loop_node):
        if isinstance(branch, ast.If) and isinstance(branch.test, ast.Compare) and len(branch.test.ops) == 1 \
                and isinstance(branch.test.ops[0], ast.Eq) and isinstance(branch.test.left, ast.Name) \
                and branch.test.left.id in loop_names and isinstance(branch.test.comparators[0], ast.Constant) \
                and any(item is node for statement in branch.body for item in ast.walk(statement)):
            return True
    return False


def is_cli_arguments_loop(function_node, iterable):
    """for slug in slugs, where slugs is click.argument("slugs", nargs=-1) of the command: the words typed after the
    command, not rows of a table."""
    if not (isinstance(iterable, ast.Name) and isinstance(function_node, (ast.FunctionDef, ast.AsyncFunctionDef))):
        return False
    for decorator in function_node.decorator_list:
        if isinstance(decorator, ast.Call) and called_name(decorator) in CLI_VARIADIC_DECORATORS and decorator.args \
                and keyword_value(decorator, "nargs") is not None and is_literal_text(decorator.args[0]) and decorator.args[0].value == iterable.id:
            return True
    return False


def is_model_schema_expression(expression):
    """cls._meta.get_fields(), apps.get_models(), inspect.getmembers(models, ...): the models and fields of the
    project, a list as long as the code, not as the table."""
    nodes = list(ast.walk(expression))
    if any(isinstance(node, ast.Attribute) and node.attr in QUERY_MANAGERS for node in nodes):
        return False   # self._meta.model.objects.all(): the rows of the table, read through the model of the schema
    return any(isinstance(node, ast.Attribute) and node.attr == "_meta"
               or isinstance(node, ast.Call) and called_name(node) in MODEL_SCHEMA_CALLS for node in nodes)


SIGNAL_SEND_METHODS = {"send", "send_robust"}
CAMEL_WORD_PATTERN = re.compile(r"[A-Z][a-z0-9]*|[a-z0-9]+")


def names_model_words(model, wanted):
    """["export"] in SubmissionExportTaskBase, ["annotation", "draft"] in AnnotationDraft."""
    words = [word.lower() for word in CAMEL_WORD_PATTERN.findall(model)]
    return any(words[start:start + len(wanted)] == wanted for start in range(len(words)))


def saved_row_handed_on(loop_node, save_node):
    """for op in positions: op.save(update_fields=[...]); assign_ticket_secret(event, position=op, save=True): the
    saved row goes on to a call in the same step, which needs it written before it runs. A row made in the loop
    (copy = make(item); copy.save(); page_published.send(instance=copy)) counts only for a signal send."""
    chain = attribute_chain(save_node.func)
    targets = {target.id for target in ast.walk(loop_node.target) if isinstance(target, ast.Name)}
    made = {item.id for item in ast.walk(loop_node) if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Store)}
    if len(chain) != 2 or chain[0] not in targets | made:
        return False
    signals_only = chain[0] not in targets
    return any(isinstance(call, ast.Call) and call.lineno > save_node.lineno
               and (not signals_only or called_name(call) in SIGNAL_SEND_METHODS)
               and any(isinstance(argument, ast.Name) and argument.id == chain[0]
                       for argument in call.args + [keyword.value for keyword in call.keywords])
               for statement in loop_node.body for call in ast.walk(statement))


def row_handed_on_in_step(loop_node, create_node):
    """refund = OrderRefund.objects.create(...); provider.execute_refund(refund) in the same step: each row is needed
    saved before the step goes on (a payment, a mail), so bulk_create after the loop cannot replace it."""
    for statement in ast.walk(loop_node):
        if isinstance(statement, ast.Assign) and statement.value is create_node and len(statement.targets) == 1 \
                and isinstance(statement.targets[0], ast.Name):
            name = statement.targets[0].id
            return any(isinstance(call, ast.Call) and call.lineno > statement.lineno and (any(
                isinstance(argument, ast.Name) and argument.id == name for argument in call.args)
                or attribute_chain(call.func)[:1] == [name] and len(attribute_chain(call.func)) == 2
                and called_name(call) not in QUERYSET_METHODS | SAVE_METHODS)   # book_job.start_job(): its own task
                for call in ast.walk(loop_node))
    return False


def is_key_change_test(if_node):
    """if _org != entry.organizer or webhooks is None: ... _org = ...; webhooks = ...: the body runs when the key of
    the rows changes and remembers what it loads, so its queries run once per group, not once per row."""
    compared = set()
    for compare in ast.walk(if_node.test):
        if isinstance(compare, ast.Compare) and all(isinstance(operator, (ast.NotEq, ast.Is)) for operator in compare.ops):
            compared |= {item.id for item in [compare.left] + compare.comparators if isinstance(item, ast.Name)}
    assigned = {target.id for statement in if_node.body for node in ast.walk(statement) if isinstance(node, ast.Assign)
                for target in node.targets if isinstance(target, ast.Name)}
    return bool(compared & assigned)


GROUP_WRITE_METHODS = {"update", "delete", "bulk_create", "bulk_update"}


def iterates_group_keys(loop_node, function_node):
    """The loop goes over keys of groups: Project.objects.values('id', ...) or values_list('id', flat=True), directly
    or through a variable of the function assigned one."""
    def is_keys(expression):
        chain = attribute_chain(expression)
        return "values" in chain or "values_list" in chain
    if is_keys(loop_node.iter):
        return True
    return isinstance(loop_node.iter, ast.Name) and any(
        isinstance(node, ast.Assign) and is_keys(node.value) and any(
            isinstance(target, ast.Name) and target.id == loop_node.iter.id for target in node.targets)
        for node in ast.walk(function_node))


@holds_nodes
@functools.lru_cache(maxsize=None)
def is_group_batch_loop(loop_node, function_node):
    """for project_id in project_ids: Prediction.objects.filter(task__project_id=project_id).update(...), or the
    group's queryset handed to a function (update_tasks_counters(project_tasks)): each step processes a whole group
    in a set query; the other queries of the step (a status row, a count) are a few per group, not one per row."""
    loop_names = {target.id for target in ast.walk(loop_node.target) if isinstance(target, ast.Name)}
    if not iterates_group_keys(loop_node, function_node):
        return False   # for op in positions: filter(position=op).delete() is one query per row

    def by_group(expression):   # filter(project_id=project_dict['id']), filter(task__project_id=project_id)
        return any(isinstance(call, ast.Call) and called_name(call) in ("filter", "exclude") and any(
            isinstance(item, ast.Name) and item.id in loop_names
            for keyword in call.keywords for item in ast.walk(keyword.value)) for call in ast.walk(expression))
    group_querysets = {target.id for node in ast.walk(loop_node) if isinstance(node, ast.Assign) and by_group(node.value)
                       for target in node.targets if isinstance(target, ast.Name)}
    for node in ast.walk(loop_node):
        if not isinstance(node, ast.Call):
            continue
        receiver = node.func.value if isinstance(node.func, ast.Attribute) else None
        if called_name(node) in GROUP_WRITE_METHODS and receiver is not None and (
                by_group(receiver) or attribute_chain(receiver)[:1] and attribute_chain(receiver)[0] in group_querysets):
            return True
        if isinstance(node.func, ast.Name) and any(isinstance(argument, ast.Name) and argument.id in group_querysets
                                                   for argument in node.args):
            return True
    return False


CHUNK_KEY_PATTERN = re.compile(r"^(?:pk|id)__(?:gt|gte|lt|lte)$")


def is_next_chunk_filter(call_node):
    """chunk = base.filter(pk__gt=last.pk): the next page of a keyset pagination, lazy until the loop reads it."""
    return called_name(call_node) == "filter" and any(
        keyword.arg and CHUNK_KEY_PATTERN.match(keyword.arg) for keyword in call_node.keywords)


def is_batch_lookup(node, batch_names):
    """A call with x__in=<a batch name>, or in_bulk(<a batch name>): one query for the whole batch.
    for content_type_id, object_ids in ids_by_type.items(): model.objects.in_bulk(object_ids)"""
    if isinstance(node, ast.Call) and called_name(node) == "in_bulk" and node.args \
            and isinstance(node.args[0], ast.Name) and node.args[0].id in batch_names:
        return True
    return isinstance(node, ast.Call) and any(
        keyword.arg and keyword.arg.endswith(BATCH_LOOKUP_SUFFIXES) and batch_lookup_name(keyword.value) in batch_names
        for keyword in node.keywords)


BATCH_LOOKUP_SUFFIXES = ("__in", "__overlap")   # x__in=ids, ArrayField _nodes__overlap=list(nodes)


def batch_lookup_name(value):
    """ids, list(ids), set(ids), tuple(ids): the name of the collection a lookup goes over."""
    if isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id in ("list", "set", "tuple") \
            and len(value.args) == 1:
        value = value.args[0]
    if isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute) \
            and called_name(value) in ("values", "values_list"):
        value = value.func.value   # pk__in=links.values("linked_from"): a subquery over that queryset
    return value.id if isinstance(value, ast.Name) else None


@holds_nodes
@functools.lru_cache(maxsize=None)
def batch_queryset_names(function_node, batch_names):
    """Variables assigned a queryset of one batch: nodes = X.objects.filter(pk__in=tree)."""
    return frozenset(target.id for node in ast.walk(function_node) if isinstance(node, ast.Assign)
                     and any(is_batch_lookup(inner, batch_names) for inner in ast.walk(node.value))
                     for target in node.targets if isinstance(target, ast.Name))


def is_batch_step(node):
    """queryset.filter(pk__in=queryset[:1000]).delete() in a while loop: one query deletes a batch of rows."""
    receiver = node.func.value if isinstance(node.func, ast.Attribute) else None
    return isinstance(receiver, ast.Call) and any(
        isinstance(keyword.value, ast.Subscript) and isinstance(keyword.value.slice, ast.Slice)
        for keyword in receiver.keywords)


# --- loops over database rows (QUERY_IN_LOOP, SAVE_IN_LOOP, QUERY_IN_PROPERTY) ---

# a call chain that ends in one of these reads rows of a table: for row in qs.filter(...), self.get_queryset()
ROW_ITERATION_METHODS = {"all", "filter", "exclude", "order_by", "select_related", "prefetch_related", "only", "defer",
                         "distinct", "iterator", "get_queryset", "annotate", "values", "values_list",
                         "select_for_update"}
# save(update_fields=[...]) is the plain save; save(clear_cache=False), save(adjust_content=False) take a keyword of the
# model's own save(): the per-row logic is wanted, bulk_update would skip it
PLAIN_SAVE_KEYWORDS = {"update_fields", "using", "force_insert", "force_update"}
ROW_WRAPPER_CALLS = {"enumerate", "sorted", "reversed"}
MAPPING_VIEW_METHODS = {"items", "keys", "values"}
TREE_PATH_METHODS = {"get_ancestors"}   # django-mptt / treebeard: the parents of one node, as many as the tree is deep
MIGRATE_SIGNAL_PATTERN = re.compile(r"migrat", re.I)   # post_migrate, pre_migrate, migrate_finished: run on deploy


# --- proof of an unbounded source of rows (QUERY_IN_LOOP, SAVE_IN_LOOP, N_PLUS_ONE, QUERY_IN_PROPERTY, ...) ---
# A query per row is shown only when the rows are proven to grow with the table: Model.objects.all(), a filter by a
# status, a flag or a date, or the relation of rows that come from such a query. Rows of one parent, one user, one
# request payload, a slice or a page, a constant list or a parameter whose source is not seen give no proof.

# lookups that compare (a date range, a status set): rows they keep still grow with the table
NON_BOUNDING_LOOKUPS = {"gt", "gte", "lt", "lte", "range", "contains", "icontains", "startswith", "istartswith",
                        "endswith", "iendswith", "isnull", "regex", "iregex", "year", "month", "day", "week_day",
                        "week", "quarter", "date", "time", "hour", "minute", "second", "search", "overlap",
                        "has_key", "has_any_keys", "has_keys", "contained_by", "trigram_similar", "unaccent", "ne"}
# methods of a queryset that keep its rows as they are
ROW_KEEPING_METHODS = {"all", "order_by", "select_related", "prefetch_related", "only", "defer", "distinct",
                       "iterator", "annotate", "alias", "values", "values_list", "select_for_update", "using",
                       "reverse", "extra", "exclude", "chunked_iterator", "with_tree_fields", "non_polymorphic"}
ROW_SOURCE_WRAPPERS = {"enumerate", "sorted", "reversed", "list", "tuple", "set", "frozenset", "iter"}
TIME_CALL_NAMES = {"now", "today", "utcnow", "timedelta", "date", "datetime", "localtime", "localdate"}
UNBOUNDED_SOURCE_DEPTH = 4


def is_fixed_value(node):
    """'open', 3, True, None, Status.OPEN, MAX_ROWS, ('a', 'b'): a value the code fixes, not one parent or user."""
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return all(is_fixed_value(item) for item in node.elts)
    if isinstance(node, ast.Name):
        return bool(CONSTANT_NAME_PATTERN.match(node.id)) or node.id in ("True", "False", "None")
    if isinstance(node, ast.Attribute):
        chain = attribute_chain(node)
        return bool(CONSTANT_NAME_PATTERN.match(node.attr)) or bool(chain) and chain[0][:1].isupper() \
            and chain[0] != "self" and not isinstance(node.value, ast.Call)
    if isinstance(node, ast.UnaryOp):
        return is_fixed_value(node.operand)
    return False


def is_time_value(node):
    """timezone.now() - timedelta(days=7), date.today(): a moment; rows newer or older than it still grow."""
    return any(isinstance(item, ast.Call) and called_name(item) in TIME_CALL_NAMES for item in ast.walk(node))


def lookup_bounds_rows(lookup, value, model, repository_index):
    """parent=order, user=request.user, order__customer=customer, pk=pk, id__in=ids: the lookup keeps the rows of
    one parent, one user or a given set. status='open', created__gte=since, is_active=True, name=name: it does not."""
    if lookup is None:
        return True   # **filters: not known, no proof
    parts = lookup.split("__")
    operator = parts[-1] if len(parts) > 1 and parts[-1] in NON_BOUNDING_LOOKUPS | {"in", "exact", "iexact"} else "exact"
    fields = parts[:-1] if operator != "exact" or parts[-1] == "exact" else parts
    if operator in NON_BOUNDING_LOOKUPS or not fields or is_fixed_value(value) or is_time_value(value):
        return False
    if operator == "in":
        return True   # a list of keys the code gives: the payload of a request, the ids of a page
    first = fields[0]
    if first in ("pk", "id") or first.endswith("_id"):
        return True
    if model:
        index = repository_index.model_field_index(model) or {}
        if first in repository_index.model_relations(model) or index.get(first) is True:
            return True   # a foreign key or a unique / indexed field: one parent or one row
        if first in index:
            return False   # a plain column (title=title): any number of rows have that value
    return bool(repository_index.relation_kinds.get(first, set()) - {"plain"})


def filter_call_bounds_rows(call, model, repository_index, function_node=None):
    """filter(...) keeps the rows of one parent, one user or a given set: a keyword or a Q(...) keyword does."""
    if any(lookup_bounds_rows(keyword.arg, keyword.value, model, repository_index) for keyword in call.keywords):
        return True
    if is_time_window(call):
        return True
    arguments = []
    for argument in call.args:
        if isinstance(argument, ast.Name) and function_node is not None and assigned_values(function_node, argument.id):
            arguments += assigned_values(function_node, argument.id)   # query = Q(state="open"); filter(query)
        elif isinstance(argument, (ast.Name, ast.Attribute, ast.Subscript)) and not is_fixed_value(argument):
            return True   # filter(query): a Q the caller built, not seen here
        else:
            arguments.append(argument)
    for argument in arguments:
        for item in ast.walk(argument):
            if isinstance(item, ast.Call) and called_name(item) == "Q" and any(
                    lookup_bounds_rows(keyword.arg, keyword.value, model, repository_index) for keyword in item.keywords):
                return True
    return False


def split_row_chain(node):
    """(root, calls on it, last call first) of rows.filter(...).order_by(...); root None for a slice or an attribute
    of a returned object (rows[:20], get_page().rows)."""
    current, calls = node, []
    while True:
        if isinstance(current, ast.Subscript):
            return None, calls   # rows[:20], page[offset:offset + size]: a slice; rows[0]: one row
        if isinstance(current, ast.Call) and isinstance(current.func, ast.Attribute) and not (
                isinstance(current.func.value, ast.Name) and current.func.value.id in ("self", "cls")):
            calls.append(current)
            current = current.func.value
        elif isinstance(current, ast.Attribute) and isinstance(current.value, (ast.Call, ast.Subscript)):
            return None, calls   # get_x().rows: an attribute of a returned object
        else:
            return current, calls


def calls_keep_rows(calls, model, repository_index, function_node=None):
    """The calls on a queryset keep its rows growing: no filter by one parent, one user or a given set, no single
    row, no method of the manager that takes a value to scope by."""
    for call in calls:
        name = called_name(call)
        if name == "filter" and filter_call_bounds_rows(call, model, repository_index, function_node):
            return False
        if name in ("get", "first", "last", "none", "count", "exists", "earliest", "latest", "aggregate", "in_bulk",
                    "union", "intersection", "difference", "get_or_create", "create", "raw", "items", "keys",
                    "get_children", "get_ancestors", "get_descendants"):
            return False
        if name not in ROW_KEEPING_METHODS and name != "filter" and (
                call.keywords or any(not is_fixed_value(argument) for argument in call.args)):
            return False   # for_user(user), visible_to(request.user): a method of the manager that scopes
    return True


def is_time_window(call):
    """filter(start__gt=since, start__lt=since + interval): a window with both ends set by the code, the rows of
    one run of a periodic job; start__gte=since alone keeps every newer row, start__range=(a year ago, now) too."""
    lower, upper = set(), set()
    for keyword in call.keywords:
        parts = (keyword.arg or "").split("__")
        if len(parts) < 2 or is_fixed_value(keyword.value):
            continue
        (lower if parts[-1] in ("gt", "gte") else upper if parts[-1] in ("lt", "lte") else set()).add(
            "__".join(parts[:-1]))
    return bool(lower & upper)


def names_bound_in(loop_node):
    """Names a loop sets: its target and every name stored in its body."""
    return {item.id for item in ast.walk(loop_node) if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Store)}


def is_evaluated_before(function_node, name, node):
    """if not rows: ..., len(rows), list(rows), for row in rows before rows.count(): the queryset has loaded its
    rows (its result cache), count() and exists() read them without a query."""
    if function_node is None:
        return False
    assigned = [item.lineno for item in own_nodes(function_node) if isinstance(item, ast.Name) and item.id == name
                and isinstance(item.ctx, ast.Store) and item.lineno < node.lineno]
    since = max(assigned) if assigned else 0
    for item in own_nodes(function_node):
        if not (since <= getattr(item, "lineno", 0) < node.lineno):
            continue
        used = None
        if isinstance(item, (ast.If, ast.While, ast.IfExp, ast.Assert)):
            used = item.test.operand if isinstance(item.test, ast.UnaryOp) else item.test
        elif isinstance(item, ast.BoolOp):
            used = next((value for value in item.values if isinstance(value, ast.Name)), None)
        elif isinstance(item, ast.Call) and called_name(item) in ("len", "list", "bool", "tuple") and item.args:
            used = item.args[0]
        elif isinstance(item, (ast.For, ast.comprehension)):
            used = item.iter
        if isinstance(used, ast.Name) and used.id == name:
            return True
    return False


def chain_parts(node):
    """The nodes down a call chain: calls, attributes and subscripts, to its root."""
    parts, current = [], node
    while isinstance(current, (ast.Call, ast.Attribute, ast.Subscript)):
        parts.append(current)
        current = current.func if isinstance(current, ast.Call) else current.value
    return parts


PROVEN, FACT, UNPROVEN = "proven", "fact", "unproven"   # what is known of the rows a loop goes over
OF_PARENT = "parent"   # the rows of one object: the lines of an order
LIKELY = "likely"   # everything is proven but one condition, the message names it
UPSERT = "upsert"   # each step looks a row up and creates it when it is missing
LOOKUP_TABLE_CACHE = {}


def is_lookup_table(model, repository_index, depth=0):
    """A table of named values the admins define (a status name, a type name): its primary key is a text slug and it
    links to no other table but such ones, or its primary key is a one-to-one link to such a table. Its rows are a
    handful, a loop over them is no growing source."""
    if not model or depth > MAX_MODEL_PARENT_DEPTH:
        return False
    if model in LOOKUP_TABLE_CACHE:
        return LOOKUP_TABLE_CACHE[model]
    LOOKUP_TABLE_CACHE[model] = False
    try:
        LOOKUP_TABLE_CACHE[model] = reads_as_lookup_table(model, repository_index, depth)
    except BaseException:   # stopped in the middle: it has no answer yet
        LOOKUP_TABLE_CACHE.pop(model, None)
        raise
    return LOOKUP_TABLE_CACHE[model]


def reads_as_lookup_table(model, repository_index, depth):
    found = False
    for key in [model, *repository_index.model_ancestors(model)]:
        name = key.split(MODEL_KEY_MARK)[-1]
        files = [key.split(MODEL_KEY_MARK)[0]] if MODEL_KEY_MARK in key else repository_index.model_files.get(name, [])
        for file_path in files[:1]:
            tree = parsed_repository_file(file_path)
            for class_node in (item for item in ast.walk(tree) if isinstance(item, ast.ClassDef)
                               and item.name == name) if tree is not None else ():
                for statement in class_node.body:
                    if not (isinstance(statement, ast.Assign) and isinstance(statement.value, ast.Call)
                            and is_true_constant(keyword_value(statement.value, "primary_key"))):
                        continue
                    field_class = called_name(statement.value)
                    if field_class in ("CharField", "SlugField"):
                        found = all(is_lookup_table(repository_index.model_for(target, file_path) or "",
                                                    repository_index, depth + 1)
                                    for field, target in repository_index.model_relations(model).items())
                    elif field_class == "OneToOneField" and statement.value.args:
                        target = (attribute_chain(statement.value.args[0]) or [""])[-1]
                        found = is_lookup_table(repository_index.model_for(target, file_path) or "", repository_index,
                                                depth + 1)
    return found


class RowSource:
    """Proof that rows of a loop grow with a table: resolves the iterable of a loop to Model.objects..., a local
    name assigned one, a function of the file or class that returns one, or the relation of a row of an outer loop
    over such rows."""

    def __init__(self, function_node, class_node, module_functions, repository_index):
        self.function_node = function_node
        self.class_node = class_node
        self.module_functions = module_functions
        self.repository_index = repository_index
        self.fact = False   # a fact bounds the rows (a lookup table, a time window): no finding, not even unproven

    def proof(self, iterable, outer_loops):
        """PROVEN, FACT or UNPROVEN for the rows of one iterable."""
        self.fact = False
        if self.is_unbounded(iterable, outer_loops):
            return PROVEN
        return FACT if self.fact else UNPROVEN

    def is_unbounded(self, iterable, outer_loops, depth=0, function_node=None):
        """outer_loops: [(target names, iterable)] of the loops around this one, outermost first."""
        function_node = function_node if function_node is not None else self.function_node
        if iterable is None or depth > UNBOUNDED_SOURCE_DEPTH:
            return False
        node = iterable
        while isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ROW_SOURCE_WRAPPERS \
                or isinstance(node, (ast.ListComp, ast.GeneratorExp, ast.SetComp)):
            if isinstance(node, ast.Call) and not node.args:
                return False
            node = node.args[0] if isinstance(node, ast.Call) else node.generators[0].iter
        current, calls = split_row_chain(node)
        chain = attribute_chain(current) if current is not None else []
        if not chain:
            return False
        root_ok, model = self.root_is_unbounded(current, chain, outer_loops, depth, function_node)
        if root_ok and any(called_name(call) == "filter" and is_time_window(call) for call in calls):
            self.fact = True
        return root_ok and calls_keep_rows(calls, model, self.repository_index, function_node)

    def root_is_unbounded(self, node, chain, outer_loops, depth, function_node):
        """(the root of a chain gives growing rows, its model or "")."""
        index = self.repository_index
        if isinstance(node, ast.Attribute):
            if chain[0] in ("self", "cls") and len(chain) == 2:
                return False, ""   # self.rows: an attribute filled elsewhere
            if len(chain) >= 2 and chain[-1] == "objects" or len(chain) == 2 and index.model_for(chain[0]) \
                    and chain[1] in index.managers_by_model.get(index.model_for(chain[0]), {}):
                model = index.model_for(chain[-2]) if len(chain) >= 2 else ""
                if is_lookup_table(model or "", index):
                    self.fact = True
                    return False, ""   # for kind in StatusName.objects.filter(used=True): a handful of named values
                return True, model or ""
            if len(chain) == 2 and chain[0][:1].isupper():
                return False, ""   # Choices.items, Settings.LIST: a class attribute
            if len(chain) == 2:
                for names, outer_iterable in reversed(outer_loops):
                    if chain[0] in names:   # row.items of a row of an outer loop
                        position = [entry[1] for entry in outer_loops].index(outer_iterable)
                        is_relation = is_reverse_manager_name(chain[1]) \
                            or "many" in index.relation_kinds.get(chain[1], ())
                        return is_relation and self.is_unbounded(
                            outer_iterable, outer_loops[:position], depth + 1, function_node), ""
            return False, ""   # order.items: the children of one object
        if isinstance(node, ast.Call):
            return self.call_returns_unbounded(node, depth, function_node), ""
        if isinstance(node, ast.Name):
            if any(node.id in names for names, _ in outer_loops):
                return False, ""
            values, rebuilds = [], []
            for item in own_nodes(function_node):
                if isinstance(item, (ast.Assign, ast.AnnAssign)) and item.value is not None and node.id in {
                        name for target in (item.targets if isinstance(item, ast.Assign) else [item.target])
                        for name in bound_target_names(target)}:
                    targets = item.targets if isinstance(item, ast.Assign) else [item.target]
                    if not all(isinstance(target, ast.Name) for target in targets):
                        return False, ""   # a, b = ...: not followed
                    if isinstance(item.value, ast.Call) and isinstance(item.value.func, ast.Name) and any(
                            isinstance(argument, ast.Name) and argument.id == node.id for argument in item.value.args):
                        continue   # rows = annotate_totals(rows): a helper of the project hands the queryset back
                    (rebuilds if attribute_chain(item.value)[:1] == [node.id] else values).append(item.value)
                elif isinstance(item, (ast.AugAssign, ast.For, ast.AsyncFor, ast.With, ast.comprehension)) and \
                        node.id in {name.id for name in ast.walk(getattr(item, "target", None) or ast.Pass())
                                    if isinstance(name, ast.Name)}:
                    return False, ""
            if not values:
                return False, ""   # a parameter or a global: the caller's rows, not seen here
            if not all(self.is_unbounded(value, outer_loops, depth + 1, function_node) for value in values):
                return False, ""
            models = {queried_model(value, index) for value in values if isinstance(value, ast.Call)}
            model = next(iter(models)) if len(models) == 1 else ""
            for rebuild in rebuilds:   # rows = rows.filter(owner=user), rows = rows[:10]
                root, calls = split_row_chain(rebuild)
                if root is None or not calls_keep_rows(calls, model, index, function_node):
                    return False, ""
            return True, model
        return False, ""

    def call_returns_unbounded(self, call, depth, function_node):
        """get_rows(), self.open_orders(): a function of the file or a method of the class whose every return is
        growing rows."""
        functions = []
        if isinstance(call.func, ast.Name):
            functions = self.module_functions.get(call.func.id, [])
        elif isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name) \
                and call.func.value.id in ("self", "cls") and self.class_node is not None:
            functions = [item for item in self.class_node.body
                         if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == call.func.attr]
        if len(functions) != 1 or call.args or call.keywords:
            return False   # get_rows(user): the argument may scope the rows
        returns = [item.value for item in own_nodes(functions[0]) if isinstance(item, ast.Return)]
        return bool(returns) and all(
            item is not None and self.is_unbounded(item, [], depth + 1, functions[0]) for item in returns)


def rows_list_source(function_node, name):
    """moods = [entry.mood for entry in entries]: the iterable the list is built from (entries); None when the name
    has another value too."""
    values = assigned_values(function_node, name) if function_node is not None else []
    if len(values) != 1 or not isinstance(values[0], ast.ListComp):
        return None
    return values[0].generators[0].iter


def assigned_values(function_node, name):
    """Values the function assigns to a local name (x = ..., x: T = ...)."""
    values = []
    for item in own_nodes(function_node):
        if isinstance(item, ast.Assign) and any(isinstance(target, ast.Name) and target.id == name
                                                for target in item.targets):
            values.append(item.value)
        elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name) and item.target.id == name \
                and item.value is not None:
            values.append(item.value)
    return values


def is_local_dict(function_node, name):
    """objects = {}; objects[kind] = {...}; objects.get(kind, {}): a dict of the function named like a manager."""
    values = assigned_values(function_node, name)
    return bool(values) and all(isinstance(value, (ast.Dict, ast.DictComp)) or isinstance(value, ast.Call)
                                and called_name(value) in ("dict", "defaultdict", "OrderedDict") for value in values)


def is_code_item(node):
    """'pk', StockItem, build.models.Build, MAX_SIZE: a literal, a class or a constant the code names."""
    if isinstance(node, ast.Constant):
        return True
    name = node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else ""
    return name[:1].isupper()


def is_code_written_collection(function_node, name):
    """fk_relations = {'parent': StockItem, 'part': Part}; id_fields = ['pk']; {DomainDataModel: ...}: a few items
    the code writes itself. [other_items] (a value wrapped in a list) is not."""
    values = assigned_values(function_node, name)
    return bool(values) and all(
        isinstance(value, ast.Dict) and value.keys and all(key is not None and is_code_item(key) for key in value.keys)
        or isinstance(value, (ast.List, ast.Tuple, ast.Set)) and value.elts
        and all(is_code_item(item) for item in value.elts) for value in values)


def unwrap_loop_iterable(iterable):
    """enumerate(sorted(rows)) -> rows; mapping.items() -> mapping."""
    while isinstance(iterable, ast.Call):
        if isinstance(iterable.func, ast.Name) and iterable.func.id in ROW_WRAPPER_CALLS and iterable.args:
            iterable = iterable.args[0]
        elif isinstance(iterable.func, ast.Attribute) and iterable.func.attr in MAPPING_VIEW_METHODS \
                and not iterable.args:
            iterable = iterable.func.value
        else:
            break
    return iterable


def is_tree_path(function_node, iterable):
    """for ancestor in part.get_ancestors(): the parents of one node of a tree, bounded by its depth."""
    iterable = unwrap_loop_iterable(iterable)
    if isinstance(iterable, ast.Name) and function_node is not None:
        return any(isinstance(value, ast.Call) and TREE_PATH_METHODS.intersection(attribute_chain(value))
                   for value in assigned_values(function_node, iterable.id))
    return isinstance(iterable, ast.Call) and bool(TREE_PATH_METHODS.intersection(attribute_chain(iterable)))


def is_migrate_receiver(function_node):
    """@receiver(post_migrate) / @receiver(migrate_finished): runs once after the migrations of a deploy."""
    for decorator in function_node.decorator_list:
        if isinstance(decorator, ast.Call) and decorator_name(decorator) == "receiver" and any(
                MIGRATE_SIGNAL_PATTERN.search(name) for argument in decorator.args
                for name in attribute_chain(argument)):
            return True
    return False


def bound_comprehension_names(node):
    return {target.id for item in ast.walk(node)
            if isinstance(item, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp))
            for generator in item.generators for target in ast.walk(generator.target) if isinstance(target, ast.Name)}


def step_names(loop_node):
    """Names the step of a loop sets: its targets and what its body assigns."""
    names = {target.id for target in ast.walk(loop_node.target) if isinstance(target, ast.Name)}
    for statement in loop_node.body:
        for item in ast.walk(statement):
            if isinstance(item, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.NamedExpr)):
                targets = item.targets if isinstance(item, ast.Assign) else [item.target]
                names |= {name.id for target in targets for name in ast.walk(target) if isinstance(name, ast.Name)}
    return names


def is_step_batch_lookup(call_node, loop_node):
    """filter(pk__in=[o.pk for o in instances]) for each group of groupby(), filter(pk__in=pods.keys()) for each
    container group, filter(pk__in=page.values_list("pk")) for each page: one query for the rows of the step."""
    names = step_names(loop_node)
    for call in ast.walk(call_node):
        if not isinstance(call, ast.Call):
            continue
        for keyword in call.keywords:
            if not (keyword.arg and keyword.arg.endswith("__in")) or isinstance(keyword.value, ast.Name):
                continue
            used = {item.id for item in ast.walk(keyword.value) if isinstance(item, ast.Name)} \
                - bound_comprehension_names(keyword.value)
            if used & names:
                return True
    return False


def chain_calls(node):
    """The calls of a chain: X.objects.filter(...).order_by(...) -> [order_by(...), filter(...)]."""
    calls = []
    while isinstance(node, (ast.Call, ast.Attribute, ast.Subscript)):
        if isinstance(node, ast.Call):
            calls.append(node)
            node = node.func
        else:
            node = node.value
    return calls


def uses_loop_row(call_node, loop_node):
    """filter(build_line=line) or filter(document_id=document.pk): the query is keyed by the row of the loop, one
    query per row that a prefetch or one filter(x__in=...) replaces."""
    targets = {target.id for target in ast.walk(loop_node.target) if isinstance(target, ast.Name)}
    for call in chain_calls(call_node):
        for value in [keyword.value for keyword in call.keywords] + list(call.args):
            if isinstance(value, ast.Name) and value.id in targets:
                return True
            if isinstance(value, (ast.Attribute, ast.Subscript)) and isinstance(value.value, ast.Name) \
                    and value.value.id in targets and (isinstance(value, ast.Subscript) or value.attr in ("pk", "id")
                                                       or value.attr.endswith("_id")):
                return True   # filter(pk=row.pk), get(id=data["id"])
    return False


def group_fetch_names(loop_node):
    """documents = Document.objects.filter(created__lte=threshold) in a step that then walks documents, refines them
    or hands them on: one query fetches the rows of the step (a trigger, a line to allocate), it is not a query per
    row. A query keyed by the row itself (filter(bom_item=bom_item)) is not one."""
    names = set()
    for statement in loop_node.body:
        for item in ast.walk(statement):
            if isinstance(item, ast.Assign) and len(item.targets) == 1 and isinstance(item.targets[0], ast.Name) \
                    and isinstance(item.value, ast.Call) and "objects" in attribute_chain(item.value) \
                    and called_name(item.value) in ROW_ITERATION_METHODS and not uses_loop_row(item.value, loop_node):
                names.add(item.targets[0].id)
    used = set()
    for statement in loop_node.body:
        for item in ast.walk(statement):
            if isinstance(item, (ast.For, ast.AsyncFor, ast.comprehension)):
                used.update(attribute_chain(item.iter)[:1])
            elif isinstance(item, ast.Call) and not isinstance(item.func, ast.Attribute):
                used.update(argument.id for argument in item.args if isinstance(argument, ast.Name))
    return names & used


@holds_nodes
@functools.lru_cache(maxsize=256)
def subquery_value_ids(function_node):
    """Ids of the nodes inside the value of an x__in= keyword: a queryset there is a subquery."""
    return frozenset(id(item) for call in own_nodes(function_node) if isinstance(call, ast.Call)
                     for keyword in call.keywords if keyword.arg and keyword.arg.endswith("__in")
                     for item in ast.walk(keyword.value))


def is_claim_update(update_node, function_node):
    """claimed = X.objects.filter(pk=pk, status=old).update(status=new); if claimed: ...: a compare-and-set that
    takes one row for this worker; the result of each row decides the next step."""
    for item in own_nodes(function_node):
        if isinstance(item, ast.Assign) and item.value is update_node:
            return True
        if isinstance(item, (ast.If, ast.While)) and any(inner is update_node for inner in ast.walk(item.test)):
            return True
    return False


def is_row_filter(call_node):
    receiver = call_node.func.value if isinstance(call_node.func, ast.Attribute) else None
    return isinstance(receiver, ast.Call) and called_name(receiver) == "filter" and any(
        keyword.arg in ("pk", "id") for keyword in receiver.keywords)


def is_atomic_row_update(call_node):
    """X.objects.filter(pk=v.pk).update(redeemed=F('redeemed') + 1): an atomic change of one row by its own amount;
    bulk_update would write stale values."""
    return called_name(call_node) == "update" and is_row_filter(call_node) and any(
        isinstance(item, ast.Call) and called_name(item) == "F" for keyword in call_node.keywords
        for item in ast.walk(keyword.value))


def is_memo_test(if_node):
    """if key not in cache: ... cache[key] = ...: the body runs once per distinct key and remembers the result."""
    test = if_node.test
    if not (isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.NotIn)
            and isinstance(test.comparators[0], (ast.Name, ast.Attribute))):
        return False
    cache = attribute_chain(test.comparators[0])
    return any(isinstance(item, ast.Subscript) and isinstance(item.ctx, ast.Store)
               and attribute_chain(item.value) == cache
               for statement in if_node.body for item in ast.walk(statement))


def deletes_children_then_row(loop_node, call_node, chain):
    """row.addons.all().delete(); row.delete(): the dependent rows go first on purpose (the cascade order), then the
    row itself; one deletion of each row with its children."""
    if called_name(call_node) != "delete" or len(chain) < 3:
        return False
    return any(isinstance(item, ast.Call) and called_name(item) == "delete" and isinstance(item.func, ast.Attribute)
               and isinstance(item.func.value, ast.Name) and item.func.value.id == chain[0]
               and item.lineno > call_node.lineno for statement in loop_node.body for item in ast.walk(statement))


def is_memo_else_test(if_node):
    """if key in cache: value = cache.get(key) else: ... cache[key] = value: the else branch runs once per distinct
    key and remembers the result."""
    test = if_node.test
    if not (isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.In)
            and isinstance(test.comparators[0], (ast.Name, ast.Attribute)) and if_node.orelse):
        return False
    cache = attribute_chain(test.comparators[0])
    return any(isinstance(item, ast.Subscript) and isinstance(item.ctx, ast.Store)
               and attribute_chain(item.value) == cache
               for statement in if_node.orelse for item in ast.walk(statement))


def is_guarded_row_update(call_node):
    """X.objects.filter(pk=row.pk, status="waiting").update(status="running"): the row moves on only if it still has
    the state the loop saw; a compare-and-set of each row, whether its result is read or not."""
    if not (called_name(call_node) == "update" and is_row_filter(call_node)):
        return False
    guards = {keyword.arg.split("__")[0]: ast.dump(keyword.value) for keyword in call_node.func.value.keywords
              if keyword.arg and keyword.arg not in ("pk", "id")}
    return any(keyword.arg in guards and ast.dump(keyword.value) != guards[keyword.arg]
               for keyword in call_node.keywords)


def is_memo_handler(try_node, handler):
    """try: value = cache[key] except KeyError: ... cache[key] = value: the handler runs once per distinct key."""
    names = {item.id for item in ast.walk(handler.type) if isinstance(item, ast.Name)} if handler.type else set()
    if "KeyError" not in names:
        return False
    read = {tuple(attribute_chain(item.value)) for statement in try_node.body for item in ast.walk(statement)
            if isinstance(item, ast.Subscript) and isinstance(item.ctx, ast.Load)}
    return any(isinstance(item, ast.Subscript) and isinstance(item.ctx, ast.Store)
               and tuple(attribute_chain(item.value)) in read
               for statement in handler.body for item in ast.walk(statement))


FALLBACK_EXCEPTIONS = {"KeyError", "AttributeError", "LookupError"}


def fallback_node_ids(function_node):
    """Nodes that run only when a precomputed value is missing: the handler of except KeyError/AttributeError
    (self.context['cache'], obj.prefetched_rows), or statements after `if getattr(obj, 'count', None) is not None:
    return ...` and `if 'key' in self.context: return ...`."""
    regions = []
    precomputed_names = {node.targets[0].id for node in ast.walk(function_node)
                         if isinstance(node, ast.Assign) and len(node.targets) == 1
                         and isinstance(node.targets[0], ast.Name) and reads_precomputed_value(node.value)}
    for node in ast.walk(function_node):
        if isinstance(node, ast.Try):
            for handler in node.handlers:
                handler_names = set(attribute_chain(handler.type)) if handler.type is not None else set()
                if isinstance(handler.type, ast.Tuple):
                    handler_names = {part for element in handler.type.elts for part in attribute_chain(element)}
                if handler_names and handler_names <= FALLBACK_EXCEPTIONS:
                    regions.extend(handler.body)
        for field_name in ("body", "orelse", "finalbody"):
            block = getattr(node, field_name, None)
            if not isinstance(block, list):
                continue
            for index, statement in enumerate(block):
                if isinstance(statement, ast.If) and statement.body and isinstance(statement.body[-1], ast.Return) \
                        and (reads_precomputed_value(statement.test)
                             or precomputed_presence_test(statement.test, precomputed_names) is True):
                    regions.extend(block[index + 1:])   # annotated = getattr(...); if annotated is not None: return
                    break
    for node in ast.walk(function_node):   # children_map = self.context.get("children_map"); if children_map is not None
        if isinstance(node, ast.If):
            presence = precomputed_presence_test(node.test, precomputed_names)
            if presence is not None:
                regions.extend(node.orelse if presence else node.body)
    return {id(inner) for region in regions for inner in ast.walk(region)}


def precomputed_presence_test(test, precomputed_names):
    """True for a test that a precomputed value is there (`if cache is not None`, `if cache`), False for one that
    it is missing (`if cache is None`, `if not cache`), None for any other test."""
    def is_precomputed(expression):
        return isinstance(expression, ast.Name) and expression.id in precomputed_names
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not) and is_precomputed(test.operand):
        return False
    if is_precomputed(test):
        return True
    # annotated is not None, or annotated is not _UNANNOTATED: the sentinel of getattr(obj, "x", _UNANNOTATED)
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and is_precomputed(test.left) and (
            isinstance(test.comparators[0], ast.Constant) and test.comparators[0].value is None
            or isinstance(test.comparators[0], ast.Name) and test.comparators[0].id.isupper()):
        if isinstance(test.ops[0], ast.IsNot):
            return True
        if isinstance(test.ops[0], ast.Is):
            return False
    return None


def reads_precomputed_value(test):
    """getattr(obj, 'name', None) or a look into self.context in an if test."""
    for node in ast.walk(test):
        if isinstance(node, ast.Call) and called_name(node) in ("getattr", "hasattr"):
            return True
        if isinstance(node, ast.Attribute) and node.attr == "context":
            return True
    return False
