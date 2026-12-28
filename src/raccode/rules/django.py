"""Queries, saves and HTTP calls in loops, Django and Celery calls, aggregates in Python."""
import functools
import re

from raccode.core import BLOCKING, CHECK, is_needed, is_test_file, sub_rule_of
from raccode.syntax import (
    ast, attribute_chain, build_parent_map, called_name, class_base_names, decorator_name, holds_nodes,
    is_literal_text, keyword_value, own_nodes, parameter_names,
)
from raccode.shapes import QUERYSET_RETURNING_METHODS, bound_target_names, queryset_variables_of
from raccode.index import (
    MAX_MODEL_PARENT_DEPTH, MODEL_KEY_MARK, OWNER_FIELD_NAMES, PREFETCH_METHODS, PROPERTY_RELATION, QUERYSET_METHODS,
    RELATION_FIELD_KINDS, SELF_REFERENCE, UNKNOWN_PREFETCH_PATH, parsed_repository_file, prefetched_relation_names,
    prefetched_relation_paths, serializer_meta_model,
)
from raccode.facts import (
    CELERY_START_METHODS, HTTP_LIBRARIES, HTTP_METHODS, ONE_OFF_DATA_PATH_PATTERN, ONE_OFF_SCRIPT_PATH_PATTERN,
    READ_ONLY_RESPONSE_PATTERN, REQUEST_DATA_ATTRIBUTES, SAVE_METHODS, TEST_OR_FIXTURE_PATH_PATTERN,
    TYPING_ALIAS_PATTERN, VIEW_DECORATOR_NAMES, VIEW_REQUEST_PARAMETER, camel_case, chain_keywords, changed_functions,
    is_atomic_context, is_commit_aware_task_call, is_dev_settings_file, is_library_model_field, is_manual_script,
    is_passed_to_on_commit, is_terminal_tool, model_label, model_managers, model_names_in, module_file_near, name_uses,
    queried_model,
)
from raccode.endpoints import (
    ORM_WRITE_METHODS, REQUEST_ADDRESS_HELPER_PATTERN, SENSITIVE_FIELD_PATTERN, class_reaches_object,
    declared_field_is_protected, detail_only_methods, handles_anonymous_user, has_own_access_control, is_account_link,
    is_conditional_permission, is_drf_allow_any, is_plain_django_view, is_server_callback_view, owned_by_account,
    public_endpoint_evidence, serializer_guarded_node_ids, serializer_takes_input, uses_same_named_class,
)
from raccode.loads import (
    access_class_loads, access_class_paths, file_loaded_paths, goes_through_access_class, serializer_call_site_loads,
    serializer_called_with_many, serializer_reused_for_rows, serializer_serves_one_object_everywhere,
    serializer_subclasses, serializer_used_besides_subclasses, serializer_used_for_one_object,
    serializers_declaring_field, serves_one_row, view_loaded_names, view_loaded_paths, views_choosing_serializer,
)
from raccode.serializer_input import is_checked_by_class
from raccode.rules.served_settings import judge
from raccode.rules.debug_settings import is_base_settings_overridden_in_production, is_debug_set_elsewhere
from raccode.rules.lives_on import has_default_timeout, is_watched, runs_unattended
from raccode.rules.known_rows import form_of_open_query
from raccode.rules.list_length import LONG, length_of_list
from raccode.rules.long_lists import CROWD, LONG_TABLE, is_form_off, is_long_total, is_row_of_long_table, long_loop
from raccode.rules.query_proofs import asks_for_one, counts_rows, fix_of_read, goes_over_short_list, is_every_step_proven, is_loop_over_table, place_of_rows, proof_of, with_open_condition
from raccode.rules.loops import (
    FACT, LAZY_QUERYSET_METHODS, LIKELY, LOOKUP_FALLBACK_EXCEPTIONS, MODEL_DELETE_KEYWORDS, NOT_QUERYSET_RESULT_METHODS,
    PAYLOAD_LOOKUP_METHODS, PER_ROW_IO_CALLS, PLAIN_SAVE_KEYWORDS, PREFETCH_UNSERVED_WRITES, PROVEN,
    QUERYSET_API_METHODS, RELATION_NEW_QUERY_METHODS, REQUEST_PAYLOAD_PATTERN, ROW_CONSUMING_CALLS, ROW_GETTER_METHODS,
    ROW_ITERATION_METHODS, ROW_WRAPPER_CALLS, RowSource, STORED_LIST_FIELD_PATTERN, SUBMITTED_ITEM_NAMES,
    TEXT_SEARCH_LOOKUPS, UNPROVEN, VALIDATION_HOOK_PATTERN, assigned_values, batch_queryset_names, batch_variable_names,
    callee_reads_rows, calls_input, chain_calls, chain_members, chain_parts, comment_asks_one_by_one,
    comment_bounds_queries, comment_says_prefetched, computes_per_row, deletes_children_then_row,
    deletes_rows_older_than, ends_in_other_api_call, ends_loop_after, fallback_node_ids, gets_row_to_delete,
    group_fetch_names, imports_orm, is_atomic_row_update, is_batch_iterator_call, is_batch_lookup, is_batch_step,
    is_bounded_range, is_branch_on_loop_value, is_branch_save_of_self, is_claim_update, is_cli_arguments_loop,
    is_code_written_collection, is_constant_name, is_counted_attempt_loop, is_dict_lookup, is_evaluated_before,
    is_existence_check_per_item, is_fallback_parameter, is_get_or_create_step, is_group_batch_loop,
    is_grouped_rows_query, is_guarded_row_update, is_in_batch_flush_branch, is_indexed_lookup_field, is_key_change_test,
    is_lazy_step_queryset, is_lazy_union_operand, is_literal_collection, is_local_dict, is_lookup_branch_write,
    is_memo_else_test, is_memo_handler, is_memo_test, is_migrate_receiver, is_model_manager_chain,
    is_model_schema_expression, is_next_chunk_filter, is_paging_while, is_periodic_job, is_polling_while,
    is_request_payload_value, is_reread_for_next_call, is_reverse_manager_name, is_row_filter, is_row_relation_chain,
    is_row_result_call, is_saved_before_leaving_loop, is_scalar_comparison, is_sdk_listing_row, is_sequence_accumulator,
    is_settings_value, is_small_slice, is_step_batch_lookup, is_system_check, is_tree_path, is_worker_module,
    is_written_collection_name, isolates_each_row, locks_before_query, model_varies_per_step, names_bound_in,
    names_model_words, prefetched_by_call, reads_item_form, rebinds_to_locked_row, renumbers_children,
    row_handed_on_in_step, rows_iterated_elsewhere, rows_list_source, saved_row_handed_on,
    sets_private_attribute_before_save, spends_loop_budget, starred_source, step_bound_names, step_calls_network,
    step_names, subquery_node_ids, subquery_value_ids, takes_only_named_kwargs, trims_table, under_prefetch_check,
    unwrap_loop_iterable, updates_value_per_item, url_host_from, while_between,
)

PREFETCH_NEVER_ANSWERS = {"get", "latest", "earliest", "aget", "alatest", "aearliest"}
RELATION_WRITE_METHODS = {"create", "add", "remove", "set", "clear", "bulk_create", "get_or_create",
                          "update_or_create"}   # row.relation.create(...): a write per row, not an N+1 read
PREFETCH_CACHE_READ_METHODS = {"all", "count", "exists"}   # a prefetched relation answers them from its rows
PREFETCH_CACHE_METHODS = {"all"}   # outer_row.relation.all() reads the prefetch cache; filter() queries again
ROW_LIST_CALLS = {"list", "tuple", "sorted"}   # rows of a queryset in a list are its rows still
CSRF_SIGNATURE_CALLS = {"unsign", "unsign_object", "compare_digest", "constant_time_compare"}   # a signed link or HMAC

# a view whose every call reads or builds the answer (search, fetch, render): a forged cross-site POST changes nothing,
# and the browser does not show the answer to the other site. One call outside these words: the view may write.
READ_ONLY_CALL_VERBS = {"get", "find", "fetch", "search", "read", "load", "loads", "filter", "exclude", "values",
                        "values_list", "only", "order_by", "first", "last", "count", "exists", "render",
                        "render_to_string", "compile", "escape", "match", "fullmatch", "group", "groups", "split",
                        "strip", "lstrip", "rstrip", "lower", "upper", "replace", "startswith", "endswith", "isdigit",
                        "isinstance", "len", "int", "str", "float", "bool", "list", "dict", "tuple", "sorted", "min",
                        "max", "sum", "any", "all", "append", "extend", "join", "format", "items", "keys",
                        "enumerate", "range", "zip", "query", "lookup", "parse", "dumps", "reverse", "redirect"}
READ_ONLY_CALL_WORDS = {"search", "find", "fetch", "lookup", "query"}   # perform_search, mongo_find_one
WRITE_CALL_WORDS = {"save", "create", "update", "delete", "remove", "insert", "write", "set", "send", "post", "put",
                    "patch", "add", "store", "upload", "submit", "enqueue", "delay", "mark", "clear", "reset", "run",
                    "execute", "apply", "commit", "push", "kill", "stop", "start", "cancel", "register", "login",
                    "logout", "import", "sync", "or", "and", "then"}   # get_or_create, fetch_and_save
QUERY_FIELD_METHODS = {"filter", "exclude", "get", "order_by"}
URLOPEN_TIMEOUT_POSITION = 3   # urlopen(url, data, timeout)
PYTHON_AGGREGATES = {"sum": "Sum", "max": "Max", "min": "Min", "len": "Count", "any": "Exists", "all": "Exists"}
PUBLIC_VIEW_FOLDER_PATTERN = re.compile(r"(^|/)(authentication|auth)/")   # sign-in, sign-up, magic code, OAuth
PUBLIC_LINK_KEYS = {"anchor", "token", "public_token", "share_token"}   # a published board found by its link key

# a data migration or a command that fills a dev database with fake rows: speed per row does not matter
MANAGEMENT_COMMAND_PATH_PATTERN = re.compile(r"(?:^|/)management/commands/")   # run by hand or by cron, not per request
SCHEMA_RESOLVE_DEPTH = 3   # the loop variable <- a function call <- the value that function returns


URLLIB_SOURCE_PATTERN = re.compile(r"(?:^|\.)urllib[23]?(?:$|\.)|(?:^|\.)moves(?:$|\.)")   # urllib.request, urllib2, six.moves.urllib


def is_urlopen_of_an_object(call_node, file_path):
    """downloader.urlopen(url), or the urlopen of a module that is not urllib (from core import http; http.urlopen(url)): settings of its own."""
    syntax_tree = parsed_repository_file(file_path)
    if syntax_tree is None:
        return False
    root = call_node.func.id if isinstance(call_node.func, ast.Name) else (attribute_chain(call_node.func) or [""])[0]
    sources = {(node.module or ".") + "." + alias.name if isinstance(node, ast.ImportFrom) else alias.name for node in ast.walk(syntax_tree)
               if isinstance(node, (ast.Import, ast.ImportFrom)) for alias in node.names if (alias.asname or alias.name).split(".")[0] == root}
    if not sources:
        return not isinstance(call_node.func, ast.Name)
    return not any(URLLIB_SOURCE_PATTERN.search(source) for source in sources)


def stops_at_the_first_answer(loop, request):
    """for query in variants: response = requests.get(...); if response.ok: return ...: the items are tried in turn until one answers.
    A stop on a failure (!=, not, is None, >= 400) ends a loop over all of them."""
    for branch in ast.walk(loop):
        if isinstance(branch, ast.If) and branch.lineno > request.lineno and any(isinstance(item, (ast.Break, ast.Return)) for item in branch.body):
            says_no = any(isinstance(item, ast.Not) or isinstance(item, ast.Compare) and isinstance(item.ops[0], (ast.NotEq, ast.Is, ast.Gt, ast.GtE, ast.NotIn))
                          for item in ast.walk(branch.test))
            if not says_no:
                return True
    return False


class DjangoVisitor(ast.NodeVisitor):
    def __init__(self, file_path, changed_lines, repository_index, findings):
        self.file_path = file_path
        self.changed_lines = changed_lines
        self.findings = findings
        self.relation_kinds = repository_index.relation_kinds
        self.views_by_serializer = repository_index.views_by_serializer
        self.repository_index = repository_index
        self.loop_depth = 0
        self.atomic_depth = 0
        self.atomic_nodes = []   # the atomic with-blocks and functions around the node, innermost last
        self.on_commit_depth = 0
        self.function_stack = []
        self.prefetch_querysets = set()   # ids of the querysets of Prefetch(..., queryset=...)
        self.loops_over_querysets = []   # (names of the loop variables, queryset is prefetched, loop line)
        self.all_loops = []              # (names of the loop variables, loop line) of every loop and comprehension
        self.for_nodes = []              # the for loops around the node, innermost last
        self.loop_models = {}            # loop line -> model of the queryset it goes over ("" when not known)
        self.deferred_by_loop = {}       # loop line -> (loop node, model, "only" or "defer", literal field names)
        self.variable_models = {}        # variable -> model of the Model.objects... queryset assigned to it
        self.fallback_depth = 0          # inside except MultipleObjectsReturned / DoesNotExist / IntegrityError
        self.handler_loop_depths = []    # loop_depth at each except handler around the node (the error path of a step)
        self.memo_depth = 0              # inside if key != last_key or rows is None: ... rows = ...
        self.memo_handlers = set()       # ids of except KeyError handlers that fill the cache the try reads
        self.unbatchable_nodes = set()   # ids of the calls of a loop query that is not one per row (is_unbatchable_...)
        self.while_lines = set()         # lines of while loops: loops_over_querysets entries with these lines
        self.lazy_rebuild_nodes = set()  # ids of q.filter(...) in q = q.filter(...) and in X.filter().exists(): no query
        self.input_loop_depth = 0        # for loops over the input of one request (is_request_input_loop)
        self.attempt_while_lines = set()   # while redirect_count < max_redirects: ... redirect_count += 1
        self.step_while_lines = set()    # while loops that take one batch (rows[:n]) or poll with a sleep per step
        self.imports_orm = True          # the module imports django or a models module (visit_Module)
        self.input_names = set()         # loop variables of those loops
        self.queryset_variable_names = set()
        self.python_rows_names = set()   # lists built from the rows of a queryset: [entry.mood for entry in entries]
        self.loaded_source_rows_names = set()   # such lists over rows already grouped, passed in or loaded anyway
        self.prefetched_variable_names = set()
        self.prefetch_paths_by_name = {}       # variable -> paths its queryset loads ('marn', 'marn__quex')
        self.prefetch_paths_by_loop = {}       # loop line -> paths the rows of the loop have loaded
        self.inherited_names = set()           # variables that hold a relation an outer loop prefetched
        self.loaded_row_lists = set()          # rows = list(queryset): loaded once, len() and sum() read the list
        self.inherited_loops = set()           # lines of loops over a relation that an outer loop prefetched
        self.class_stack = []
        self.serialized_object_name = None
        self.fallback_query_nodes = set()
        self.locked_row_depth = 0
        self.reported_relations = set()   # (loop line, relation): one finding for each relation of a loop
        self.written_relations = set()    # ids of row.relation nodes written through (row.items.create): no N+1
        self.module_functions = {}        # name -> function definitions of the file (is_model_schema_loop reads them)
        self.module_classes = {}          # name -> class definitions of the file
        self.model_schema_names = {}      # (function or variable, depth, function around) -> does it hold models or fields
        self.values_of_function = {}      # name -> what the functions of the file with this name return
        self.loop_sources = []            # (target names, iterable or None, line) of the loops around, outermost first

    def visit_Module(self, node):
        self.imports_orm = imports_orm(node)
        self.module_constants = {target.id for statement in node.body if isinstance(statement, ast.Assign)
                                 and isinstance(statement.value, (ast.List, ast.Tuple, ast.Dict, ast.Set))
                                 for target in statement.targets if isinstance(target, ast.Name)}
        for item in ast.walk(node):
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.module_functions.setdefault(item.name, []).append(item)
            elif isinstance(item, ast.ClassDef):
                self.module_classes.setdefault(item.name, []).append(item)
        self.generic_visit(node)

    def is_class_constant_collection(self, iterable):
        """for default in Registry.entries.values(): a collection the class body sets as a plain value (None, a dict,
        a list), filled by code, not a model field or a manager."""
        if isinstance(iterable, ast.Call):
            iterable = iterable.func.value if isinstance(iterable.func, ast.Attribute) else iterable
        if not (isinstance(iterable, ast.Attribute) and isinstance(iterable.value, ast.Name)):
            return False
        return any(isinstance(statement, ast.Assign) and not isinstance(statement.value, ast.Call)
                   and any(isinstance(target, ast.Name) and target.id == iterable.attr for target in statement.targets)
                   for class_node in self.module_classes.get(iterable.value.id, []) for statement in class_node.body)

    def is_model_schema_loop(self, iterable, depth=SCHEMA_RESOLVE_DEPTH):
        """The loop goes over the models or fields of the project: written as _meta.get_fields(), or as a variable or a
        function of this file that returns them."""
        if is_model_schema_expression(iterable):
            return True
        if depth == 0 or not (isinstance(iterable, ast.Call) or isinstance(iterable, ast.Name) and self.function_stack):
            return False
        function_node = self.function_stack[-1] if self.function_stack else None
        called = called_name(iterable) if isinstance(iterable, ast.Call) else None
        question = called, getattr(iterable, "id", None), depth, id(function_node)
        if question not in self.model_schema_names:   # a hundred methods of one name that call each other: asked once
            self.model_schema_names[question] = any(
                self.is_model_schema_loop(value, depth - 1) for value in (
                    self.returned_values(called) if isinstance(iterable, ast.Call)
                    else self.assigned_values(iterable.id, function_node)))
        return self.model_schema_names[question]

    def returned_values(self, function_name):
        """What the functions of this file with this name return, also through a variable."""
        if function_name not in self.values_of_function:   # each function with a loop asks: its body is read once
            self.values_of_function[function_name] = [
                item.value for definition in self.module_functions.get(function_name, []) for item in own_nodes(definition)
                if isinstance(item, ast.Return) and item.value is not None
                or isinstance(item, ast.Assign) and self.is_returned_variable(definition, item)]
        return self.values_of_function[function_name]

    @staticmethod
    def assigned_values(name, function_node):
        for item in own_nodes(function_node):
            if isinstance(item, ast.Assign) and any(
                    isinstance(target, ast.Name) and target.id == name for target in item.targets):
                yield item.value

    @staticmethod
    def is_returned_variable(function_node, assignment):
        """model_fields = cls._meta.get_fields(); return [f for f in model_fields ...]: the assigned name feeds a return."""
        names = {target.id for target in assignment.targets if isinstance(target, ast.Name)}
        return any(isinstance(item, ast.Return) and item.value is not None and any(
            isinstance(inner, ast.Name) and inner.id in names for inner in ast.walk(item.value))
            for item in own_nodes(function_node))

    def is_fixed_size_loop(self, iterable):
        """Loops whose size is set by the code: a few items written in it, a constant, a registry of the class, the
        models and fields of the project."""
        if isinstance(iterable, ast.Call) and isinstance(iterable.func, ast.Attribute) and not iterable.args \
                and iterable.func.attr in ("items", "keys", "values") and is_constant_name(iterable.func.value):
            return True   # for relationship, cls in self.M2M_CHECKS.items(): a mapping written in the code
        if isinstance(iterable, (ast.Tuple, ast.List, ast.Set)) and iterable.elts and all(
                not isinstance(item, ast.Starred) or self.is_fixed_size_loop(starred_source(item.value))
                for item in iterable.elts):
            return True   # (*(model for model, _ in GENERATED), AlbumUser, Tag): constants and a few names
        return is_literal_collection(iterable) or is_constant_name(iterable) \
            or self.is_class_constant_collection(iterable) or self.is_model_schema_loop(iterable) \
            or is_small_slice(iterable, self.function_stack[-1] if self.function_stack else None) \
            or is_written_collection_name(iterable, self.function_stack[-1] if self.function_stack else None,
                                          parsed_repository_file(self.file_path)) \
            or self.is_stored_list_loop(iterable)

    def is_stored_list_loop(self, iterable):
        """for item in template.us_duedates where template = ProjectTemplate.objects.get(...) and us_duedates is a
        JSONField (ArrayField): the list stored in one row, not rows of a table."""
        if not (isinstance(iterable, ast.Attribute) and isinstance(iterable.value, ast.Name)):
            return False
        owner = iterable.value.id
        model_names = []
        if owner == "self" and self.class_stack:
            model_names.append(self.class_stack[-1].name)
        elif self.function_stack:
            for value in assigned_values(self.function_stack[-1], owner):
                chain = attribute_chain(value)
                if "objects" in chain[1:] and chain[-1] in ROW_GETTER_METHODS:
                    model_names.append(chain[chain.index("objects", 1) - 1])
        for model_name in model_names:
            model = self.repository_index.model_for(model_name, self.file_path)
            if model and STORED_LIST_FIELD_PATTERN.search(self.model_field_class(model, iterable.attr)):
                return True
        return False

    def model_field_class(self, model, field_name, depth=0):
        """Class name of a model field, also from an abstract parent ("" when unknown)."""
        index = self.repository_index
        field_class = index.model_field_classes.get(model, {}).get(field_name, "")
        if field_class or model not in index.models_by_name or depth > MAX_MODEL_PARENT_DEPTH:
            return field_class
        for base_name in index.models_by_name[model][0]:
            base = index.model_for(base_name, self.file_path)
            field_class = self.model_field_class(base, field_name, depth + 1) if base else ""
            if field_class:
                return field_class
        return ""

    def add(self, severity, node, code, message, fix_hint, sub_rule=""):
        if node.lineno in self.changed_lines:
            self.findings.add(severity, self.file_path, node.lineno, code, message, fix_hint, sub_rule=sub_rule)

    def calls_many_relation_manager(self, node):
        """order.items.all(), p.instance.peers.all(): a many relation name followed by a call or by another relation.
        tm_models.instances.instances_by_hostname.values(): the name after it is read, not called, and is no
        relation, so the object is not a related manager."""
        members = chain_members(node)
        if len(members) < 3 or not self.is_many_relation(members[1][0]):
            return False
        name, is_called = members[2]
        return is_called or name in QUERYSET_API_METHODS or name in self.relation_kinds

    def is_many_relation(self, name):
        return is_reverse_manager_name(name) or "many" in self.relation_kinds.get(name, ())

    def is_queryset_expression(self, node):
        if isinstance(node, ast.Subscript) and not isinstance(node.slice, ast.Slice):
            return False   # self.currently_set[method]: one value by a key (or one row), not a queryset
        chain = attribute_chain(node)
        if not chain:
            return False
        if not self.imports_orm and not self.repository_index.model_for(chain[0]):
            return False   # a module without Django and without a model of the repository: objects of another API
        if any(name in PREFETCH_METHODS and is_called for name, is_called in chain_members(node)[1:]):
            return True   # self.get_queryset().prefetch_related('quotas'); not select_related.update(): a Python set
        if is_model_manager_chain(chain) or any(is_reverse_manager_name(name) for name in chain[1:]):
            return True   # order.item_set, not rule_set.get or self._set (a Python set)
        if ends_in_other_api_call(node):
            return False   # client.projects.list(), chunk.data.getbuffer(): a method no queryset has
        if len(chain) >= 3 and self.calls_many_relation_manager(node):
            return True   # order.items.all(), p.instance.peers.all(); not models.instances.by_hostname.values()
        return chain[0] in self.queryset_variable_names

    def asks_for_one(self, node):
        """customer.orders.latest("created"), get_object_or_404(Order, pk=key): the project model knows the relation or the shortcut."""
        return self.loop_depth > 0 and asks_for_one(self.repository_index, node, self.file_path)

    def rebuilds_own_queryset(self, value, name):
        """qs = qs.select_related(...), qs = attach_total_voters_to_queryset(qs), qs = annotate_x(queryset=qs):
        the name gets the same queryset back with more on it (a helper of the project returns it)."""
        if name not in self.queryset_variable_names or not isinstance(value, ast.Call):
            return False
        if attribute_chain(value)[:1] == [name]:
            return True
        if not isinstance(value.func, ast.Name):
            return False   # rows.method(qs), not a helper that takes and returns the queryset
        arguments = list(value.args[:1]) + [keyword.value for keyword in value.keywords
                                            if keyword.arg in ("queryset", "qs")]
        return any(isinstance(argument, ast.Name) and argument.id == name for argument in arguments)

    def prefetch_state(self, node):
        """(the queryset loads relations, the paths it loads, the paths come from an outer loop): select_related or
        prefetch_related in the expression, a variable that holds such a queryset, or a relation of the row of an
        outer loop whose prefetch path goes on through it (prefetch_related('marn__quex'), then zilo.marn.all())."""
        chain = attribute_chain(node)
        if PREFETCH_METHODS.intersection(chain):
            return True, prefetched_relation_paths(node), False
        if not chain:
            return False, set(), False
        if chain[0] in self.prefetched_variable_names:
            return True, self.prefetch_paths_by_name.get(chain[0], set()), chain[0] in self.inherited_names
        is_loop_variable, is_prefetched, loop_line = self.loop_variable(chain[0])
        if not (is_loop_variable and is_prefetched and len(chain) >= 2) or any(
                method not in PREFETCH_CACHE_METHODS for method in chain[2:]):   # zilo.marn.filter(): a new query
            return False, set(), False
        prefix = chain[1] + "__"
        inner_paths = {path[len(prefix):] for path in self.prefetch_paths_by_loop.get(loop_line, set())
                       if path.startswith(prefix)}
        return bool(inner_paths), inner_paths, True

    def rows_used_besides_len(self, node):
        """rows = qs...; len(rows) and rows[i] or Response({"rows": rows}): the rows are loaded anyway, len() reads
        them without a second query (count() would add one)."""
        if not (isinstance(node, ast.Name) and self.function_stack):
            return False
        in_len = {id(call.args[0]) for call in ast.walk(self.function_stack[-1])
                  if isinstance(call, ast.Call) and called_name(call) == "len" and call.args}
        return any(isinstance(item, ast.Name) and item.id == node.id and isinstance(item.ctx, ast.Load)
                   and id(item) not in in_len for item in ast.walk(self.function_stack[-1]))

    def is_set_method_result(self, node):
        """perms = team.event_permission_set(...): a method named *_set returns a Python set; a related manager
        (order.item_set) is an attribute, not a call."""
        if isinstance(node, ast.Call):
            return called_name(node).endswith("_set")
        if not (isinstance(node, ast.Name) and self.function_stack):
            return False
        values = [item.value for item in ast.walk(self.function_stack[-1]) if isinstance(item, ast.Assign)
                  and any(isinstance(target, ast.Name) and target.id == node.id for target in item.targets)]
        return bool(values) and all(isinstance(value, ast.Call) and called_name(value).endswith("_set")
                                    for value in values)

    def is_loaded_list(self, node):
        return isinstance(node, ast.Name) and node.id in self.loaded_row_lists

    def expression_model(self, node):
        """Model of Model.objects...., or of a variable assigned one; empty when not known."""
        if isinstance(node, ast.Call) and queried_model(node, self.repository_index):
            return queried_model(node, self.repository_index)
        chain = attribute_chain(node)
        return self.reverse_relation_model(node) or (self.variable_models.get(chain[0], "") if chain else "")

    def rows_model(self, iterable):
        """Model of the rows a loop goes over: Model.objects..., a local queryset of one (readthroughs.all()) or
        parent.related_name.all() of one model; "" when not known (expression_model falls back to the model of the
        parent, not of its related rows)."""
        while isinstance(iterable, ast.Call) and isinstance(iterable.func, ast.Name) and iterable.args \
                and iterable.func.id in ROW_WRAPPER_CALLS:
            iterable = iterable.args[0]
        if isinstance(iterable, ast.Call) and queried_model(iterable, self.repository_index):
            return queried_model(iterable, self.repository_index)
        chain = attribute_chain(iterable)
        if chain and chain[0] in self.queryset_variable_names and (
                len(chain) == 1 or set(chain[1:]) <= QUERYSET_API_METHODS):
            return self.variable_models.get(chain[0], "")
        return self.reverse_relation_model(iterable)

    def reverse_relation_model(self, node):
        """Model of parent.related_name.all(): the one model that declares a foreign key with that related_name.
        self.findings.all() in a model that declares findings = ManyToManyField(...) itself: a field of its own, not
        the related_name of another model's key (unknown then)."""
        chain = attribute_chain(node)
        if len(chain) < 3:
            return ""
        models = self.repository_index.models_by_reverse_name.get(chain[1], ())
        if chain[0] == "self" and self.class_stack:
            own_model = self.repository_index.model_for(self.class_stack[-1].name, self.file_path)
            if own_model and chain[1] in (self.repository_index.model_field_index(own_model) or {}):
                return ""
        return next(iter(models)) if len(models) == 1 else ""

    def deferred_loading(self, node):
        """(model, "only" or "defer", names) of Model.objects...only("a", "b") or .defer("c"), written in the loop or
        in a local the function assigns once; None when a name is not a literal or goes through a relation (a__b),
        the chain has several only/defer calls or returns no model rows (values(), values_list())."""
        if isinstance(node, ast.Name):
            function_node = self.function_stack[-1] if self.function_stack else None
            if function_node is None or node.id not in queryset_variables_of(function_node, ""):
                return None
            values = [item.value for item in own_nodes(function_node)
                      if isinstance(item, (ast.Assign, ast.AnnAssign)) and node.id in bound_target_names(
                          item.targets[0] if isinstance(item, ast.Assign) else item.target)]
            if len(values) != 1:
                return None
            node = values[0]
        if not isinstance(node, ast.Call):
            return None
        model = queried_model(node, self.repository_index)
        calls, current = [], node
        while isinstance(current, (ast.Call, ast.Attribute)):
            if isinstance(current, ast.Call):
                calls.append(current)
                current = current.func
            else:
                current = current.value
        loading = [call for call in calls if called_name(call) in ("only", "defer")]
        if not model or len(loading) != 1 or any(called_name(call) in ("values", "values_list") for call in calls):
            return None
        call = loading[0]
        if call.keywords or not call.args or not all(is_literal_text(item) and item.value.isidentifier()
                                                     for item in call.args):
            return None
        return model, called_name(call), {item.value for item in call.args}

    def is_plain_field(self, loop_line, attribute_name):
        """pred.model_version where the model of the loop has model_version as a TextField: the name is a relation
        only in another model."""
        model = self.loop_models.get(loop_line, "")
        if not model:   # for o in self.options.all(): the models whose foreign key has related_name="options"
            chain = attribute_chain(self.loop_iterable(loop_line)) if self.loop_iterable(loop_line) is not None else []
            models = self.repository_index.models_by_reverse_name.get(chain[-2], ()) if len(chain) >= 3 \
                and chain[-1] == "all" else ()
            return bool(models) and all(self.is_plain_field_of(item, attribute_name) for item in models)
        return self.is_plain_field_of(model, attribute_name)

    def is_plain_field_of(self, model, attribute_name):
        """locale = CharField(db_index=True) too: an indexed field of a value class, not a relation."""
        index = self.repository_index
        fields = index.model_field_index(model) if model else None
        if not fields or attribute_name not in fields or attribute_name in index.model_relations(model):
            return False
        if fields[attribute_name] is not True:
            return True
        field_class = next((index.model_field_classes.get(item, {}).get(attribute_name) for item in (
            model, *index.model_ancestors(model)) if index.model_field_classes.get(item, {}).get(attribute_name)), "")
        return bool(field_class) and field_class not in RELATION_FIELD_KINDS \
            and not re.search(r"ForeignKey|OneToOne|ManyToMany|Related|Generic|ParentalKey", field_class)

    def remember_loop(self, line_number, prefetch_state):
        _, paths, is_inherited = prefetch_state
        self.prefetch_paths_by_loop[line_number] = paths
        if is_inherited:
            self.inherited_loops.add(line_number)

    def reads_prefetched_relation(self, chain, name):
        """row.attachments.count(), row.tasks.exists() over rows that prefetch_related("attachments", "tasks"):
        a prefetched relation answers count() and exists() from its loaded rows (QuerySet._result_cache)."""
        if name not in PREFETCH_CACHE_READ_METHODS or len(chain) != 3:
            return False
        return chain[1] in self.loop_prefetch_paths(chain[0])

    def loop_prefetch_paths(self, name):
        """First parts of the relations the queryset of the loop over name loads (empty when not known)."""
        _, _, loop_line = self.loop_variable(name)
        return {path.split("__")[0] for path in self.prefetch_paths_by_loop.get(loop_line, set())}

    def loop_variable(self, name):
        """(is a variable of a loop over a queryset, that queryset is prefetched, line of the loop)."""
        for loop_names, is_prefetched, loop_line in reversed(self.loops_over_querysets):
            if name in loop_names:
                return True, is_prefetched, loop_line
        return False, False, 0

    def row_source(self):
        return RowSource(self.function_stack[-1] if self.function_stack else None,
                         self.class_stack[-1] if self.class_stack else None, self.module_functions, self.repository_index)

    def loop_proof(self, lines=None, innermost=False):
        """PROVEN: a loop around the node (of one of these lines) goes over rows that grow with a table (RowSource),
        the proof a query per row needs. FACT: a fact bounds them (tests, fixtures, migrations, a lookup table, a
        time window): no finding. UNPROVEN: no proof either way, reported under <CODE>/source-not-proven."""
        if TEST_OR_FIXTURE_PATH_PATTERN.search(self.file_path):
            return FACT
        if not self.function_stack:
            return UNPROVEN
        source = self.row_source()
        if any((lines is None or line in lines) and source.is_unbounded(
                iterable, [(names, outer) for names, outer, _ in self.loop_sources[:position]])
               for position, (_, iterable, line) in enumerate(self.loop_sources)
               if not innermost or position == len(self.loop_sources) - 1):
            return PROVEN
        return FACT if source.fact else UNPROVEN

    def project_proof(self, code, node, proof):
        """The proof after the project model read the loop, its callers and the relation; a FACT of this file stays."""
        return proof if proof == FACT else proof_of(code, self.repository_index, node, self.file_path, proof)

    def has_unbounded_loop(self, lines=None, innermost=False):
        return self.loop_proof(lines, innermost) == PROVEN

    def is_loop_invariant_read(self, node, name, chain):
        """for instance in instances: Rack.objects.get(pk=kwargs["rack"]): the query reads the same row on every
        step of a loop over a collection the function got (a bulk action), nothing of the step goes into it; one
        query before the loop does."""
        if name not in ("get", "first", "last", "exists", "count") or not is_model_manager_chain(chain) \
                or not self.for_nodes or self.loop_depth != len(self.for_nodes) \
                or TEST_OR_FIXTURE_PATH_PATTERN.search(self.file_path):
            return False
        loop = self.for_nodes[-1]
        iterable = loop.iter.args[0] if isinstance(loop.iter, ast.Call) and called_name(loop.iter) == "enumerate" \
            and loop.iter.args else loop.iter
        if not isinstance(iterable, ast.Name) or not isinstance(loop.target, ast.Name) and not (
                isinstance(loop.target, ast.Tuple)):
            return False
        bound = names_bound_in(loop) | {name for names, _, _ in self.loop_sources for name in names}
        used = {item.id for item in ast.walk(node) if isinstance(item, ast.Name)}
        model = chain[0]
        writes_model = any(isinstance(item, ast.Call) and called_name(item) in ORM_WRITE_METHODS
                           and attribute_chain(item)[:1] == [model] for item in ast.walk(loop))
        return not (used & bound) and not writes_model and any(isinstance(item, ast.keyword) for item in ast.walk(node))

    def rows_proof(self, node, outer=True):
        """loop_proof for the rows of an expression (not a loop): len(rows), sum(... for r in rows). outer=False: the
        relation of a row of an outer loop is no proof (the cost there is one query per row, N_PLUS_ONE names it)."""
        if TEST_OR_FIXTURE_PATH_PATTERN.search(self.file_path):
            return FACT
        if not self.function_stack:
            return UNPROVEN
        source = self.row_source()
        if source.is_unbounded(node, [(names, loop) for names, loop, _ in self.loop_sources] if outer else []):
            return PROVEN
        return FACT if source.fact else UNPROVEN

    # --- context ---

    def visit_ClassDef(self, node):
        self.class_stack.append(node)
        self.generic_visit(node)
        self.class_stack.pop()

    def is_in_serializer(self):
        """A serializer class. A view whose mixins carry the word (FilterSerializerMixin, UpdateSerializerMixin next
        to ModelViewSet) is a view: its get_queryset runs once per request, not once per row (labels:
        5 noise of 5)."""
        names = class_base_names(self.class_stack[-1]) if self.class_stack else []
        return any("Serializer" in name for name in names) and not any(name.endswith(("View", "ViewSet"))
                                                                        for name in names)

    def is_admin_column(self, function_node):
        """A method of a ModelAdmin named in list_display: called once for every row of the changelist page
        (@admin.display alone also marks readonly_fields of one object)."""
        if not self.class_stack or not any(name.endswith("Admin") for name in class_base_names(self.class_stack[-1])):
            return False
        for statement in self.class_stack[-1].body:
            if isinstance(statement, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "list_display"
                                                         for target in statement.targets):
                return any(is_literal_text(item) and item.value == function_node.name
                           for item in getattr(statement.value, "elts", []))
        return False

    def admin_loaded_relations(self):
        """Relations the admin's get_queryset or list_select_related loads or annotates."""
        if not self.class_stack:
            return set()
        loaded = set()
        for statement in self.class_stack[-1].body:
            if isinstance(statement, (ast.FunctionDef, ast.Assign)) and (
                    getattr(statement, "name", "") == "get_queryset" or "list_select_related" in ast.dump(statement)):
                loaded |= {item.value.split("__")[0] for item in ast.walk(statement) if is_literal_text(item)}
                loaded |= {keyword.arg for item in ast.walk(statement) if isinstance(item, ast.Call)
                           and called_name(item) == "annotate" for keyword in item.keywords if keyword.arg}
        return loaded

    def is_in_serializer_meta(self):
        return (len(self.class_stack) >= 2 and self.class_stack[-1].name == "Meta"
                and any("Serializer" in name for name in class_base_names(self.class_stack[-2])))

    def visit_FunctionDef(self, node):
        saved_atomic_nodes = self.atomic_nodes
        saved_state = (self.queryset_variable_names, self.prefetched_variable_names, self.atomic_depth,
                       self.serialized_object_name, self.loops_over_querysets, self.loop_depth, self.all_loops,
                       self.prefetch_paths_by_name, self.inherited_names)
        self.queryset_variable_names, self.prefetched_variable_names = set(), set()
        self.loops_over_querysets, self.loop_depth, self.all_loops = [], 0, []
        saved_input = (self.input_loop_depth, self.input_names, self.for_nodes)
        self.input_loop_depth, self.input_names, self.for_nodes = 0, set(), []
        self.prefetch_paths_by_name, self.inherited_names = {}, set()
        arguments = node.args.args
        self.serialized_object_name = (arguments[1].arg if len(arguments) >= 2 and (
            self.is_in_serializer() and len(arguments) == 2 and (   # get_existing(self, asset, cache): a helper
                node.name.startswith("get_") or node.name == "to_representation" and not self.is_in_list_serializer())
            or self.is_admin_column(node)) else None)
        saved_fallback_nodes = self.fallback_query_nodes
        self.fallback_query_nodes = fallback_node_ids(node) if self.serialized_object_name else set()
        for decorator in node.decorator_list:
            decorator_chain = attribute_chain(decorator)
            if is_atomic_context(decorator):
                self.atomic_depth += 1
                self.atomic_nodes = self.atomic_nodes + [node]
            if "csrf_exempt" in decorator_chain and self.reads_cookie_session(node) and not self.csrf_exempt_is_moot(node):
                self.add(CHECK, decorator, "CSRF_EXEMPT", "view without CSRF protection (csrf_exempt).",
                         "keep CSRF unless this endpoint has its own authentication (machine-to-machine)",
                         sub_rule="exempt-view")
            if "permission_classes" in decorator_chain and is_drf_allow_any(decorator) \
                    and not self.is_public_by_design(node) and not handles_anonymous_user(node) \
                    and not public_endpoint_evidence(node, self.file_path, self.repository_index):
                self.add(CHECK, decorator, "ALLOW_ANY", "endpoint open to anyone (AllowAny).",
                         "confirm it must be public; otherwise use the project's permission class",
                         sub_rule="decorator-allow-any")
        runs_on_commit = bool(self.function_stack) and is_passed_to_on_commit(node.name, self.function_stack[-1])
        self.on_commit_depth += runs_on_commit   # def _dispatch(): task.delay(...); transaction.on_commit(_dispatch)
        self.function_stack.append(node)
        self.generic_visit(node)
        self.function_stack.pop()
        self.on_commit_depth -= runs_on_commit
        (self.queryset_variable_names, self.prefetched_variable_names, self.atomic_depth,
         self.serialized_object_name, self.loops_over_querysets, self.loop_depth, self.all_loops,
         self.prefetch_paths_by_name, self.inherited_names) = saved_state
        self.input_loop_depth, self.input_names, self.for_nodes = saved_input
        self.fallback_query_nodes = saved_fallback_nodes
        self.atomic_nodes = saved_atomic_nodes

    visit_AsyncFunctionDef = visit_FunctionDef

    def csrf_exempt_is_moot(self, function_node):
        """csrf_exempt changes or guards nothing here: a DRF view (@api_view, APIView, a viewset) checks CSRF itself
        for SessionAuthentication; a view that answers only GET/HEAD (CSRF guards unsafe methods only); a view signed
        in by a signed link or an HMAC (signer.unsign, compare_digest), not by the cookie; a public read-only view (no
        login, no request.user, reads only request.GET, writes nothing)."""
        chains = [attribute_chain(decorator) for decorator in function_node.decorator_list]
        decorator_names = {name for chain in chains for name in chain}
        if "api_view" in decorator_names or self.class_stack and any(
                name.endswith(("APIView", "ViewSet")) for name in class_base_names(self.class_stack[-1])):
            return True
        if decorator_names & {"require_safe", "require_GET"} or any(
                called_name(decorator) == "require_http_methods" and decorator.args
                and all(is_literal_text(item) and item.value.upper() in ("GET", "HEAD", "OPTIONS")
                        for item in getattr(decorator.args[0], "elts", [None]))
                for decorator in function_node.decorator_list if isinstance(decorator, ast.Call)):
            return True
        if self.only_reads(function_node):
            return True
        if is_server_callback_view(function_node):
            return True
        if any("login_required" in ast.dump(decorator) or "permission" in ast.dump(decorator)
               for decorator in function_node.decorator_list):
            return False
        own_nodes_list = list(ast.walk(function_node))
        if any(isinstance(item, ast.Attribute) and item.attr in ("user", "session", "COOKIES") for item in own_nodes_list):
            return False
        calls = [item for item in own_nodes_list if isinstance(item, ast.Call)]
        if any(called_name(item) in CSRF_SIGNATURE_CALLS or attribute_chain(item.func)[-2:] == ["signing", "loads"]
               for item in calls):
            return True
        reads_body = any(isinstance(item, ast.Attribute) and item.attr in ("POST", "body", "FILES", "data", "method")
                         and attribute_chain(item.value)[-1:] == [VIEW_REQUEST_PARAMETER] for item in own_nodes_list)
        reads_query = any(isinstance(item, ast.Attribute) and item.attr == "GET"
                          and attribute_chain(item.value)[-1:] == [VIEW_REQUEST_PARAMETER] for item in own_nodes_list)
        writes = any(called_name(item) in ORM_WRITE_METHODS | {"delete"} for item in calls)
        return reads_query and not reads_body and not writes

    @staticmethod
    def only_reads(function_node):
        """Every call in the body of the view reads or builds the answer: search_behavior(request) with
        request.POST['search'], mongo_find(...), render(...). No assignment to an attribute or an item of an outside
        object either (request.session['x'] = ...)."""
        calls = [item for statement in function_node.body for item in ast.walk(statement) if isinstance(item, ast.Call)]
        local_names = {item.id for statement in function_node.body for item in ast.walk(statement)
                       if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Store)}
        for statement in function_node.body:
            for item in ast.walk(statement):
                if isinstance(item, (ast.Attribute, ast.Subscript)) and isinstance(item.ctx, (ast.Store, ast.Del)) \
                        and attribute_chain(item.value)[:1] and attribute_chain(item.value)[0] not in local_names:
                    return False
        for call in calls:
            name = called_name(call) or ""
            words = set(name.strip("_").lower().split("_"))
            if words & WRITE_CALL_WORDS or name in ORM_WRITE_METHODS:
                return False
            if not (name in READ_ONLY_CALL_VERBS or name.strip("_").split("_")[0] in READ_ONLY_CALL_VERBS
                    or words & READ_ONLY_CALL_WORDS or READ_ONLY_RESPONSE_PATTERN.match(name)):
                return False
        return bool(calls)

    def reads_cookie_session(self, function_node):
        """The view (or a function of its module it calls) reads request.user or request.session, or a decorator
        asks for a signed-in user: the browser cookie signs it in, so a forged cross-site form acts as that user.
        A view with an API key in a header, a ping by UUID or a CSP report from the browser has no such session."""
        syntax_tree = parsed_repository_file(self.file_path)
        module_functions = {node.name: node for node in (syntax_tree.body if syntax_tree else [])
                            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
        pending, seen = [self.class_stack[-1] if self.class_stack else function_node], set()
        while pending:
            current = pending.pop()
            if id(current) in seen:
                continue
            seen.add(id(current))
            if any("login_required" in attribute_chain(decorator) or "login_required" in ast.dump(decorator)
                   for decorator in current.decorator_list):
                return True
            for item in ast.walk(current):
                if isinstance(item, ast.Attribute) and item.attr in ("user", "session", "COOKIES"):
                    return True
                if isinstance(item, ast.Call) and isinstance(item.func, ast.Name) and item.func.id in module_functions:
                    pending.append(module_functions[item.func.id])
                elif isinstance(item, ast.Call) and any(attribute_chain(argument)[-1:] == ["request"]
                                                        for argument in item.args) \
                        and not (isinstance(item.func, ast.Name) and REQUEST_ADDRESS_HELPER_PATTERN.match(item.func.id)):
                    imported = self.imported_project_function(syntax_tree, item.func.id) \
                        if isinstance(item.func, ast.Name) else None
                    if imported is None:
                        return True   # render(request, ...), a service of another package: it may read the session
                    pending.append(imported)   # get_client_ip(request) of pretix.helpers.http: read its body too
        return False

    def imported_project_function(self, syntax_tree, name):
        """The function node of from <project module> import name, or None when it is not a module of this repository."""
        for node in syntax_tree.body if syntax_tree else []:
            if not (isinstance(node, ast.ImportFrom) and node.module and not node.level):
                continue
            for alias in node.names:
                if (alias.asname or alias.name) != name:
                    continue
                target = module_file_near(node.module, self.file_path)
                module_tree = parsed_repository_file(target) if target else None
                for item in module_tree.body if module_tree else []:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == alias.name:
                        return item
        return None

    def is_public_by_design(self, node):
        """An endpoint that must be open: sign-in code (an authentication folder), a view with its own throttle_classes,
        or one that finds its object by a public link key (anchor=..., token=...)."""
        if PUBLIC_VIEW_FOLDER_PATTERN.search(self.file_path):
            return True
        for item in ast.walk(node):
            if isinstance(item, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "throttle_classes"
                                                    for target in item.targets):
                return True
            if isinstance(item, ast.Call) and decorator_name(item) == "throttle_classes":
                return True
            if isinstance(item, ast.keyword) and item.arg and item.arg.split("__")[0] in PUBLIC_LINK_KEYS:
                return True
        return False

    def visit_AugAssign(self, node):
        """queryset |= manager.filter(**query): the right side only builds the OR of lazy querysets, one query runs
        when the result is read after the loop."""
        if isinstance(node.op, (ast.BitOr, ast.BitAnd)) and isinstance(node.target, ast.Name) \
                and isinstance(node.value, ast.Call) and called_name(node.value) in LAZY_QUERYSET_METHODS:
            self.lazy_rebuild_nodes.add(id(node.value))
        self.generic_visit(node)

    def visit_Assign(self, node):
        for target in node.targets:
            if not isinstance(target, ast.Name):
                continue
            model = (queried_model(node.value, self.repository_index) or self.reverse_relation_model(node.value)) \
                if isinstance(node.value, ast.Call) else ""
            if model:
                self.variable_models[target.id] = model
            else:
                self.variable_models.pop(target.id, None)
            if isinstance(node.value, ast.Call) and called_name(node.value) in LAZY_QUERYSET_METHODS \
                    and (attribute_chain(node.value)[:1] == [target.id] or is_next_chunk_filter(node.value)):
                self.lazy_rebuild_nodes.add(id(node.value))   # q = q.filter(tags__contains=tag): no query yet
                if attribute_chain(node.value)[:1] == [target.id]:   # q = q.filter(...).distinct(): every call
                    self.lazy_rebuild_nodes.update(id(call) for call in chain_calls(node.value)
                                                   if called_name(call) in LAZY_QUERYSET_METHODS)
            if isinstance(node.value, ast.ListComp) and self.is_queryset_expression(node.value.generators[0].iter) \
                    and not self.is_loaded_list(node.value.generators[0].iter):   # available = list(qs) already loaded
                self.python_rows_names.add(target.id)
                source = node.value.generators[0].iter
                function = self.function_stack[-1] if self.function_stack else None
                (self.loaded_source_rows_names.add if self.is_loaded_row_source(source, function, node.value)
                 else self.loaded_source_rows_names.discard)(target.id)
            value = node.value
            is_row_list = isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and \
                value.func.id in ROW_LIST_CALLS and value.args and self.is_queryset_expression(value.args[0])
            (self.loaded_row_lists.add if is_row_list else self.loaded_row_lists.discard)(target.id)
            if is_row_list:
                value = value.args[0]   # rows = list(rows): still the rows of that queryset for the loops
            rebuilt = self.rebuilds_own_queryset(value, target.id)
            if (self.is_queryset_expression(value) or rebuilt) and not (
                    isinstance(value, ast.Call) and called_name(value) in NOT_QUERYSET_RESULT_METHODS):
                self.queryset_variable_names.add(target.id)
                is_prefetched, paths, is_inherited = self.prefetch_state(value)
                if rebuilt and target.id in self.prefetched_variable_names:
                    # qs = qs.prefetch_related("tasks"); qs = qs.select_related("owner"); qs = attach_x(qs):
                    # each step keeps the relations the earlier ones load
                    is_prefetched, paths = True, set(paths) | set(self.prefetch_paths_by_name.get(target.id, ()))
                    is_inherited = is_inherited or target.id in self.inherited_names
                if is_prefetched:
                    self.prefetched_variable_names.add(target.id)
                    self.prefetch_paths_by_name[target.id] = paths
                    (self.inherited_names.add if is_inherited else self.inherited_names.discard)(target.id)
                else:
                    self.prefetched_variable_names.discard(target.id)
            else:   # total = len(rows) - len(seen): the name no longer holds a queryset
                self.queryset_variable_names.discard(target.id)
                self.prefetched_variable_names.discard(target.id)
            if target.id == "DEBUG" and isinstance(node.value, ast.Constant) and node.value.value is True \
                    and not is_dev_settings_file(self.file_path) \
                    and not is_base_settings_overridden_in_production(self.file_path) \
                    and not is_debug_set_elsewhere(self.file_path, node.lineno):
                judged = judge(self.file_path, node.lineno)
                if judged == "served":
                    self.add(CHECK, node, "DEBUG_ON", "DEBUG = True, and the server of the project runs with these settings: a visitor sees tracebacks and "
                             "settings.", "read DEBUG from the environment, off by default", sub_rule="served-settings")
                elif judged == "only":
                    self.add(CHECK, node, "DEBUG_ON", "DEBUG = True, and these are the only settings of the project: manage.py and wsgi.py load them "
                             "everywhere.", "read DEBUG from the environment, off by default", sub_rule="only-settings")
                elif judged == "unknown":
                    self.add(CHECK, node, "DEBUG_ON", "DEBUG = True in code.", "read DEBUG from the environment", sub_rule="settings-literal")
            is_empty_list = isinstance(node.value, (ast.List, ast.Tuple)) and not node.value.elts
            if target.id == "permission_classes" and (is_drf_allow_any(node.value) or is_empty_list) \
                    and not is_conditional_permission(self.function_stack[-1] if self.function_stack else None) \
                    and not (self.class_stack and public_endpoint_evidence(self.class_stack[-1], self.file_path,
                                                                           self.repository_index)) \
                    and not (self.class_stack and (self.is_public_by_design(self.class_stack[-1])
                             or has_own_access_control(self.class_stack[-1])
                             or is_plain_django_view(self.class_stack[-1], parsed_repository_file(self.file_path)) or not
                             class_reaches_object(self.class_stack[-1], self.repository_index,
                                                  parsed_repository_file(self.file_path)))):
                self.add(CHECK, node, "ALLOW_ANY", "endpoint open to anyone (AllowAny or empty permission_classes).",
                         "confirm it must be public; otherwise use the project's permission class",
                         sub_rule=sub_rule_of("ALLOW_ANY", "empty" if is_empty_list else "AllowAny"))
            is_all_fields = target.id == "fields" and is_literal_text(node.value) and node.value.value == "__all__"
            if is_all_fields and self.is_in_serializer_meta() and set(class_base_names(self.class_stack[-2])) != {"Serializer"} \
                    and not self.function_stack and serializer_meta_model(self.class_stack[-2]) \
                    and serializer_takes_input(self.class_stack[-2].name, self.repository_index, self.file_path) \
                    and not self.guards_every_sensitive_field(self.class_stack[-2], self.class_stack[-1]):
                # a plain serializers.Serializer does not read Meta.fields: only a ModelSerializer lists the model;
                # a class built inside a function, a Meta without model (a base) and a serializer that only ever
                # shows rows (ReadOnlyModelViewSet, the retrieve branch, Serializer(instance)) accept nothing
                self.add(CHECK, node, "ALL_FIELDS", 'serializer with fields = "__all__" shows and accepts every model field.',
                         "list the fields explicitly", sub_rule="model-serializer-all")
        self.generic_visit(node)

    def visit_With(self, node):
        is_atomic = any(is_atomic_context(item.context_expr) for item in node.items)
        self.atomic_depth += 1 if is_atomic else 0
        saved_atomic_nodes = self.atomic_nodes
        self.atomic_nodes = self.atomic_nodes + [node] if is_atomic else self.atomic_nodes
        # for id in ids: with atomic(): select_for_update(nowait=True).get(pk=id) ... delete(): one row per
        # transaction on purpose, a row another worker holds is skipped
        locks_row = is_atomic and self.loop_depth > 0 and any(
            isinstance(inner, ast.Call) and called_name(inner) == "select_for_update"
            for statement in node.body for inner in ast.walk(statement))
        self.locked_row_depth += locks_row
        self.generic_visit(node)
        self.locked_row_depth -= locks_row
        self.atomic_depth -= 1 if is_atomic else 0
        self.atomic_nodes = saved_atomic_nodes

    visit_AsyncWith = visit_With

    def visit_For(self, node):
        loop_names, is_prefetched = set(), False
        if self.is_queryset_expression(node.iter):
            state = self.prefetch_state(node.iter)
            state = state if state[0] else self.view_prefetch_state(node.iter) or state
            is_prefetched = state[0]
            self.remember_loop(node.lineno, state)
            self.loop_models[node.lineno] = self.expression_model(node.iter)
            loop_names = {target.id for target in ast.walk(node.target) if isinstance(target, ast.Name)}
            deferred = self.deferred_loading(node.iter) if isinstance(node.target, ast.Name) else None
            if deferred:
                self.deferred_by_loop[node.lineno] = (node, *deferred)
        self.visit(node.iter)
        self.loop_depth += 1
        self.loops_over_querysets.append((loop_names, is_prefetched, node.lineno))
        target_names = {target.id for target in ast.walk(node.target) if isinstance(target, ast.Name)}
        self.all_loops.append((target_names, node.lineno))
        is_input_loop = self.is_request_input_loop(node.iter, node)
        self.for_nodes.append(node)
        self.loop_sources.append((target_names, node.iter, node.lineno))
        saved_input = (self.input_loop_depth, self.input_names)
        if is_input_loop:
            self.input_loop_depth, self.input_names = self.input_loop_depth + 1, self.input_names | target_names
        for statement in node.body:
            self.visit(statement)
        self.input_loop_depth, self.input_names = saved_input
        self.loop_sources.pop()
        self.for_nodes.pop()
        self.all_loops.pop()
        self.loops_over_querysets.pop()
        self.loop_depth -= 1
        for statement in node.orelse:   # for ... else: runs once, after the loop
            self.visit(statement)

    visit_AsyncFor = visit_For

    def visit_Subscript(self, node):
        if self.loop_depth and isinstance(node.slice, ast.Slice) and isinstance(node.value, ast.Call):
            # Order.objects.filter(customer=row)[limit:]: a top-N per row, one query cannot take N rows of every row
            self.unbatchable_nodes.update(id(item) for item in chain_parts(node.value) if isinstance(item, ast.Call))
        self.generic_visit(node)

    def visit_If(self, node):
        if self.loop_depth and is_memo_else_test(node):
            self.visit(node.test)
            for statement in node.body:
                self.visit(statement)
            self.memo_depth += 1
            for statement in node.orelse:
                self.visit(statement)
            self.memo_depth -= 1
            return
        if not (self.loop_depth and (is_key_change_test(node) or is_memo_test(node))):
            self.generic_visit(node)
            return
        self.visit(node.test)
        self.memo_depth += 1
        for statement in node.body:
            self.visit(statement)
        self.memo_depth -= 1
        for statement in node.orelse:
            self.visit(statement)

    def visit_While(self, node):
        self.visit(node.test)
        self.while_lines.add(node.lineno)
        if is_counted_attempt_loop(node):
            self.attempt_while_lines.add(node.lineno)
        if is_paging_while(node) or is_polling_while(node):
            self.step_while_lines.add(node.lineno)
        self.loop_depth += 1
        self.loops_over_querysets.append((set(), False, node.lineno))
        self.loop_sources.append((set(), None, node.lineno))
        for statement in node.body:
            self.visit(statement)
        self.loop_sources.pop()
        self.loops_over_querysets.pop()
        self.loop_depth -= 1
        for statement in node.orelse:
            self.visit(statement)

    def visit_comprehension_container(self, node):
        for generator in node.generators:
            self.visit(generator.iter)
        self.loop_depth += 1
        self.loops_over_querysets.append(self.comprehension_loop(node))
        pushed = len(self.loop_sources)
        for generator in node.generators:
            self.loop_sources.append(({target.id for target in ast.walk(generator.target) if isinstance(target, ast.Name)},
                                      generator.iter, node.lineno))
        self.all_loops.append(({target.id for generator in node.generators for target in ast.walk(generator.target)
                                if isinstance(target, ast.Name)}, node.lineno))
        for generator in node.generators:
            for condition in generator.ifs:
                self.visit(condition)
        for element_name in ("elt", "key", "value"):
            if getattr(node, element_name, None) is not None:
                self.visit(getattr(node, element_name))
        del self.loop_sources[pushed:]
        self.all_loops.pop()
        self.loops_over_querysets.pop()
        self.loop_depth -= 1

    def comprehension_loop(self, node):
        """[order.customer for order in Order.objects.all()] is a loop over a queryset too."""
        loop_names, is_prefetched = set(), False
        for generator in node.generators:
            if self.is_queryset_expression(generator.iter):
                state = self.prefetch_state(generator.iter)
                state = state if state[0] else self.view_prefetch_state(generator.iter) or state
                is_prefetched = state[0]
                self.remember_loop(node.lineno, state)
                self.loop_models[node.lineno] = self.expression_model(generator.iter)
                loop_names |= {target.id for target in ast.walk(generator.target) if isinstance(target, ast.Name)}
        return loop_names, is_prefetched, node.lineno

    visit_ListComp = visit_comprehension_container
    visit_SetComp = visit_comprehension_container
    visit_DictComp = visit_comprehension_container
    visit_GeneratorExp = visit_comprehension_container

    # --- related objects read inside a loop over a queryset ---

    def visit_Attribute(self, node):
        if isinstance(node.value, ast.Name) and isinstance(node.ctx, ast.Load) and id(node) not in self.written_relations:
            self.check_relation_in_loop(node, node.value.id, node.attr)
            self.check_property_in_loop(node, node.value.id, node.attr)
            self.check_deferred_field_in_loop(node, node.value.id, node.attr)
        self.generic_visit(node)

    def check_deferred_field_in_loop(self, node, variable_name, attribute_name):
        """row.c in a loop over Model.objects.only("a", "b") (or .defer("c")) where c is a plain field of the model
        the queryset does not load: Django reads it with one query per row. Indexed fields (a primary key, a foreign
        key, a field only Meta names) and names the model also defines as a method or property are left out."""
        is_loop_variable, _, loop_line = self.loop_variable(variable_name)
        deferred = self.deferred_by_loop.get(loop_line) if is_loop_variable else None
        if not deferred or node.lineno not in self.changed_lines \
                or (loop_line, attribute_name) in self.reported_relations:
            return
        loop_node, model, method, names = deferred
        index = self.repository_index
        fields = index.model_field_index(model) or {}
        models = [model, *index.model_ancestors(model)]
        if attribute_name not in fields or fields[attribute_name] is True \
                or attribute_name in index.model_relations(model) \
                or any(attribute_name in index.model_methods.get(item, ()) for item in models):
            return
        if (attribute_name in names) != (method == "defer"):
            return   # only("a", "c") loads c; defer("a") loads c
        if any(isinstance(item, ast.Attribute) and isinstance(item.ctx, ast.Store) and item.attr == attribute_name
               and isinstance(item.value, ast.Name) and item.value.id == variable_name for item in ast.walk(loop_node)):
            return   # row.c = ... in the loop: the value is set, not read from the database
        if any(isinstance(item, ast.Name) and isinstance(item.ctx, ast.Store) and item.id == variable_name
               for item in ast.walk(loop_node) if item is not getattr(loop_node, "target", None)):
            return   # row = row.get_real_instance() in the loop: row may be another, fully loaded object
        proof = self.loop_proof({loop_line})
        if proof == FACT:
            return   # a lookup table, a time window, a test: the rows are a few
        self.reported_relations.add((loop_line, attribute_name))
        self.add(BLOCKING, node, "N_PLUS_ONE",
                 "{}.{} inside the loop of line {}: the queryset leaves the field out with .{}(), one query per row."
                 .format(variable_name, attribute_name, loop_line, method),
                 "{} '{}' {} .{}() of the queryset".format(
                     "remove" if method == "defer" else "add", attribute_name,
                     "from" if method == "defer" else "to", method),
                 sub_rule=sub_rule_of("N_PLUS_ONE", "deferred" if proof == PROVEN else UNPROVEN))

    def check_property_in_loop(self, node, variable_name, attribute_name):
        """loop_variable.property inside any loop, where a model property of that name runs a query."""
        kinds = self.repository_index.query_properties.get(attribute_name)
        loop_lines = [line for names, line in reversed(self.all_loops) if variable_name in names]
        if not kinds or not loop_lines or node.lineno not in self.changed_lines:
            return
        named_model = "".join(part.capitalize() for part in variable_name.split("_"))
        named_model = self.repository_index.model_for(named_model)
        if any(attribute_name in (self.repository_index.model_field_index(key) or {}) for key in (
                [named_model] if named_model else self.repository_index.model_keys(camel_case(variable_name)))):
            return   # voucher_code.code: a field of VoucherCode; the property of that name is another model's
        loop_model = self.loop_models.get(loop_lines[0], "") or self.variable_models.get(variable_name, "")
        loop_fields = self.repository_index.model_field_index(loop_model) if loop_model else None
        if loop_fields is not None and attribute_name in loop_fields:
            return   # for v in ItemVariation.objects...: v.value is a field of the model the loop goes over
        if loop_fields is None and "plain" in self.relation_kinds.get(attribute_name, ()):
            return   # for v in variations: v.value, the model of v is not known and value is a plain field of a model
        owners = self.repository_index.property_models.get(attribute_name, {})
        known_model = self.annotated_model(variable_name) or (loop_model if loop_fields is not None else "")
        if known_model:
            models = [known_model, *self.repository_index.model_ancestors(known_model)]
            if any(owners.get(item) == "" for item in models) and not any(owners.get(item) for item in models):
                return   # config: PythonConfig; config.queue: PythonConfig.queue runs no query, PythonModule.queue does
        elif "" in owners.values():
            return   # the model of the row is not known and a property of that name of another model runs no query
        elif attribute_name in self.repository_index.plain_attributes:
            return   # the class of the row is not known and an object of the project sets that name in __init__
        loop_iterable = self.loop_iterable(loop_lines[0])
        if loop_iterable is not None and (self.is_plain_class_list(loop_iterable) or self.is_fixed_size_loop(loop_iterable)
                                          or self.is_annotated_by_source(loop_iterable, attribute_name)):
            return
        if loop_iterable is None or not self.iterates_rows(loop_iterable) or self.is_one_off_function():
            return   # for item in items, for p in payments: the loop is not shown to go over rows of a table
        if self.function_stack and rebinds_to_locked_row(self.function_stack[-1], loop_lines[0], variable_name):
            return   # gc = GiftCard.objects.select_for_update().get(pk=gc.pk): each row is claimed under a lock
        _, is_prefetched, _ = self.loop_variable(variable_name)
        if (kinds == {PROPERTY_RELATION} and is_prefetched) or (loop_lines[0], attribute_name) in self.reported_relations:
            return
        proof = self.project_proof("QUERY_IN_PROPERTY", node, self.loop_proof({loop_lines[0]}))
        if proof == FACT:
            return   # a lookup table, a time window, a test: the rows are a few
        self.reported_relations.add((loop_lines[0], attribute_name))
        severity = CHECK if attribute_name in self.relation_kinds or proof == LIKELY else BLOCKING   # also a field name of a model
        self.add(severity, node, "QUERY_IN_PROPERTY", with_open_condition(
                     "QUERY_IN_PROPERTY", proof,
                     "{}.{} inside the loop of line {}: the property runs a query, one query per row.".format(
                         variable_name, attribute_name, loop_lines[0])),
                 "compute the value for all rows in one query before the loop (annotate(Count(...)), a dict from "
                 "values_list) and read it from there",
                 sub_rule=sub_rule_of("QUERY_IN_PROPERTY", proof if proof != PROVEN
                                      else "relation" if kinds == {PROPERTY_RELATION} else "query"))

    def is_loaded_by_file(self, loop_line, attribute_name):
        """for note in document.notes.all(): note.user, where the same file prefetches notes__user for the rows it
        passes to this function (index_documents builds the queryset, _build_tantivy_doc reads it)."""
        syntax_tree = parsed_repository_file(self.file_path)
        if not syntax_tree:
            return False
        for iterable in self.loop_iterables(loop_line):   # every generator: for c in creds for src in c.sources.all()
            chain = attribute_chain(iterable)
            if len(chain) == 3 and chain[2] in PREFETCH_CACHE_METHODS and chain[0] != "self" \
                    and "{}__{}".format(chain[1], attribute_name) in file_loaded_paths(syntax_tree):
                return True
        return False

    def is_loaded_by_serializer_users(self, loop_line, attribute_name):
        """for relation in instance.issue_relation.all(): relation.related_issue in a serializer, where every file
        that uses the serializer loads issue_relation__related_issue (Prefetch("issue_relation",
        queryset=IssueRelation.objects.select_related("related_issue"))) on the rows it hands to it."""
        class_name = self.class_stack[-1].name if self.class_stack else ""
        chain = attribute_chain(self.loop_iterable(loop_line)) if self.loop_iterable(loop_line) is not None else []
        if not (class_name.endswith("Serializer") and len(chain) == 3 and chain[2] in PREFETCH_CACHE_METHODS
                and chain[0] != "self"):
            return False
        path = "{}__{}".format(chain[1], attribute_name)
        user_trees = []
        for file_path in {use[0] for use in name_uses(class_name)}:
            syntax_tree = parsed_repository_file(file_path) if file_path.endswith(".py") else None
            if file_path == self.file_path or is_test_file(file_path):
                continue
            if syntax_tree is None:
                return False
            if uses_same_named_class(syntax_tree, file_path, class_name, self.file_path) or not any(
                    isinstance(node, ast.Name) and node.id == class_name or isinstance(node, ast.Attribute)
                    and node.attr == class_name for node in ast.walk(syntax_tree)):
                continue   # another class of that name, or only an import (a package __init__ re-exports it)
            user_trees.append(syntax_tree)
        return bool(user_trees) and all(path in file_loaded_paths(syntax_tree) for syntax_tree in user_trees)

    def loop_iterables(self, loop_line):
        """The iterables of every generator of the loop or comprehension of that line."""
        if not self.function_stack:
            return []
        return [generator.iter for item in ast.walk(self.function_stack[-1]) if getattr(item, "lineno", 0) == loop_line
                for generator in ([item] if isinstance(item, (ast.For, ast.AsyncFor)) else getattr(item, "generators", []))]

    def is_children_of_one_object(self, loop_line):
        """for face in obj.faces.all() in a method of a serializer that only ever serializes one object (a detail
        page): the children of that one object, not one query per row of a list."""
        chain = attribute_chain(self.loop_iterable(loop_line))
        return bool(self.serialized_object_name) and len(chain) == 3 and chain[0] == self.serialized_object_name \
            and self.serializes_one_object()

    def loop_row_does_io(self, loop_line, variable_name):
        """The loop sends or reads a file for every row through the row itself (notification.template.send(...),
        img.image.open()): the network or storage call costs far more than the query for the relation."""
        loop_node = next((item for item in self.for_nodes if item.lineno == loop_line), None)
        return loop_node is not None and any(
            isinstance(item, ast.Call) and isinstance(item.func, ast.Attribute) and item.func.attr in PER_ROW_IO_CALLS
            and (attribute_chain(item.func) or [""])[0] == variable_name for item in ast.walk(loop_node))

    def loop_writes_each_row(self, loop_line):
        """repo, created = Repo.objects.get_or_create(...) or Member.objects.filter(...).update(...) as a statement of
        the loop body itself (not under an if): the loop runs an upsert query for every row by design, the read of
        the relation adds one cheap query next to it (an upsert per item of a sync)."""
        loop_node = next((item for item in self.for_nodes if item.lineno == loop_line), None)
        if loop_node is None:
            return False
        for statement in loop_node.body:
            value = statement.value if isinstance(statement, (ast.Expr, ast.Assign)) else None
            value = value.value if isinstance(value, ast.Await) else value
            if not (isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute)):
                continue
            chain = attribute_chain(value.func)
            # a copy loop (row.pk = None; row.save(); Model.objects.create(...)) still reads each relation once more
            if value.func.attr in ("get_or_create", "update_or_create") or value.func.attr == "update" \
                    and "objects" in chain[:-1]:
                return True
        return False

    def is_request_payload_rows(self, loop_line):
        """for invite in Invite.objects.filter(pk__in=ids, ...) where ids = request.data.get(...) in the function: the
        rows are the ids one request sent, the payload of that request bounds them."""
        iterable = self.loop_iterable(loop_line)
        function_node = self.function_stack[-1] if self.function_stack else None
        if iterable is None or function_node is None:
            return False
        sources = [iterable]
        if isinstance(iterable, ast.Name):
            sources = [item.value for item in ast.walk(function_node) if isinstance(item, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id == iterable.id for target in item.targets)]
        payload_names = {target.id for item in ast.walk(function_node) if isinstance(item, ast.Assign)
                         and REQUEST_PAYLOAD_PATTERN.search(ast.unparse(item.value))
                         for target in item.targets if isinstance(target, ast.Name)}
        return bool(sources) and all(any(
            isinstance(call, ast.Call) and any(keyword.arg in ("pk__in", "id__in") and (
                isinstance(keyword.value, ast.Name) and keyword.value.id in payload_names
                or REQUEST_PAYLOAD_PATTERN.search(ast.unparse(keyword.value))) for keyword in call.keywords)
            for call in ast.walk(source)) for source in sources)

    def is_new_query_of_relation(self, node):
        """input_inventory.hosts.only(...) / row.items.filter(...): a new query of the relation for every row, which a
        prefetch would not serve; the loop needs one query per row by design."""
        function_node = self.function_stack[-1] if self.function_stack else None
        return function_node is not None and any(
            isinstance(item, ast.Attribute) and item.value is node and item.attr in RELATION_NEW_QUERY_METHODS
            for item in ast.walk(function_node))

    def relation_not_read_here(self, node):
        """row.items.all() only built, not read: OR-ed into a queryset (qs |= row.items.all()), or the manager or its
        .all() handed to a function as a lazy queryset (start_job(project.tasks.all()), _batch_add(group.children,
        child)); or a write of the relation (row.addresses.all().delete(), row.tags.add(tag)) that a prefetch cannot
        serve: SAVE_IN_LOOP and QUERY_IN_LOOP name those."""
        function_node = self.function_stack[-1] if self.function_stack else None
        if function_node is None:
            return False
        lazy = {id(node)}
        for item in ast.walk(function_node):
            if isinstance(item, ast.Call) and isinstance(item.func, ast.Attribute) and item.func.value is node \
                    and item.func.attr == "all":
                lazy.add(id(item))
        for item in ast.walk(function_node):
            if isinstance(item, ast.Attribute) and id(item.value) in lazy and item.attr in PREFETCH_UNSERVED_WRITES:
                return True
            if isinstance(item, (ast.BinOp, ast.AugAssign)) and isinstance(item.op, (ast.BitOr, ast.BitAnd)) and any(
                    id(side) in lazy for side in (getattr(item, "left", None), getattr(item, "right", None),
                                                  getattr(item, "value", None))):
                return True
            if isinstance(item, ast.Call) and called_name(item) not in ROW_CONSUMING_CALLS \
                    and not called_name(item).endswith("Serializer") and keyword_value(item, "many") is None:
                positions = [index for index, argument in enumerate(item.args) if id(argument) in lazy]
                keywords = [keyword.arg for keyword in item.keywords if id(keyword.value) in lazy]
                if (positions or keywords) and not callee_reads_rows(item, positions, keywords, self.file_path):
                    return True
        return False

    def is_validation_of_one_object(self, loop_line):
        """for addon in item.addons.all() in clean_categories(event, item, ...) or validate_x(self, value): a
        validation hook checks the children of the one object being saved, once per form or request."""
        if not (self.function_stack and VALIDATION_HOOK_PATTERN.match(self.function_stack[-1].name)):
            return False
        chain = attribute_chain(self.loop_iterable(loop_line))
        parameters = set(parameter_names(self.function_stack[-1])) - {"self", "cls"}
        return len(chain) == 3 and chain[2] == "all" and (chain[0] in parameters or chain[:1] == ["self"])

    def annotated_model(self, variable_name):
        """config: PythonConfig in the function: the model the annotation names, or empty."""
        if not self.function_stack:
            return ""
        for item in ast.walk(self.function_stack[-1]):
            if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name) and item.target.id == variable_name:
                models = model_names_in(item.annotation, self.repository_index)
                if len(models) == 1:
                    return self.repository_index.model_for(next(iter(models)))
        return ""

    def loop_iterable(self, loop_line):
        """The iterable of the loop or comprehension of that line in the function, without enumerate()/list()."""
        if not self.function_stack:
            return None
        for item in ast.walk(self.function_stack[-1]):
            generators = [item] if isinstance(item, (ast.For, ast.AsyncFor)) else (
                item.generators if isinstance(item, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)) else [])
            if getattr(item, "lineno", 0) == loop_line and generators:
                iterable = generators[0].iter
                while isinstance(iterable, ast.Call) and called_name(iterable) in ("enumerate", "list", "sorted",
                                                                                   "reversed") and iterable.args:
                    iterable = iterable.args[0]
                return iterable
        return None

    def is_plain_class_list(self, iterable):
        """for repo in self.repos where the class says self.repos: List[YaraRepo] = []: rows of a plain class, not of
        a model."""
        chain = attribute_chain(iterable)
        if not chain or not self.class_stack or isinstance(iterable, ast.Call):
            return False
        for item in ast.walk(self.class_stack[-1]):
            target = getattr(item, "target", None) if isinstance(item, ast.AnnAssign) else None
            if (isinstance(target, ast.Attribute) and chain[:1] == ["self"] and chain[1:] == [target.attr]
                    or isinstance(target, ast.Name) and chain == [target.id]):
                class_names = {name.id for name in ast.walk(item.annotation) if isinstance(name, ast.Name)
                               and name.id[:1].isupper() and not TYPING_ALIAS_PATTERN.fullmatch(name.id)
                               and name.id not in ("Optional", "Iterable", "Sequence", "Iterator")}
                return bool(class_names) and not any("QuerySet" in name or "Manager" in name for name in class_names) \
                    and not model_names_in(item.annotation, self.repository_index)
        return False

    def is_annotated_by_source(self, iterable, attribute_name):
        """items, _ = prepare_item_list(...) where that function annotates has_variations=Count(...) on its queryset
        (or items = qs.annotate(has_variations=...)): the value is a column of the rows, the property does not run."""
        if not (isinstance(iterable, ast.Name) and self.function_stack):
            return False
        for item in ast.walk(self.function_stack[-1]):
            if not (isinstance(item, ast.Assign) and isinstance(item.value, ast.Call) and any(
                    isinstance(name, ast.Name) and name.id == iterable.id
                    for target in item.targets for name in ast.walk(target))):
                continue
            if attribute_name in self.repository_index.annotating_functions.get(called_name(item.value), ()):
                return True
            if any(isinstance(call, ast.Call) and called_name(call) == "annotate" and any(
                    keyword.arg == attribute_name for keyword in call.keywords) for call in ast.walk(item.value)):
                return True
        return False

    def is_read_on_loop_exit(self, node):
        """obj.target_credential in except Error: msg = f"... {obj.target_credential.name}"; raise ...: the branch
        ends the loop, so the relation is read once, not once per row."""
        if not self.function_stack:
            return False
        return any(isinstance(handler, ast.ExceptHandler) and handler.body
                   and isinstance(handler.body[-1], (ast.Raise, ast.Return))
                   and any(item is node for item in ast.walk(handler))
                   for handler in ast.walk(self.function_stack[-1]))

    def is_not_relation_of_loop_model(self, loop_line, attribute_name):
        """The loop goes over rows of a model the index knows whole (its parents are models of the project), and
        neither the model nor a parent declares a field, a relation or a reverse relation of that name: the name is
        another model's relation, reading it here runs no query of a relation."""
        index = self.repository_index
        model = self.loop_models.get(loop_line) or ""
        if not model or model not in index.models_by_name or attribute_name.endswith("_set") \
                or attribute_name in index.models_by_reverse_name \
                or is_library_model_field(attribute_name, model, index):
            return False
        chain = attribute_chain(self.loop_iterable(loop_line))
        short_name = model.rsplit(MODEL_KEY_MARK, 1)[-1]
        if len(chain) >= 2 and chain[0] != short_name:
            return False   # for a in op.addon_to.answers.all(): the model comes from a relation guess, not Model.objects
        if len(chain) < 2 and not (self.function_stack and re.search(r"\b{}\.objects\b".format(re.escape(short_name)),
                                                                    ast.unparse(self.function_stack[-1]))):
            return False   # for row in rows: the rows are not shown to be Model.objects of that model in the function
        models = [model, *index.model_ancestors(model)]
        return not any(attribute_name in index.model_relations(item) or attribute_name in (
            index.model_field_index(item) or {}) or attribute_name in index.model_methods.get(item, ())
            or item in index.property_models.get(attribute_name, {}) for item in models)

    def check_relation_in_loop(self, node, variable_name, attribute_name):
        """loop_variable.relation in a loop over a queryset that does not select_related/prefetch_related it."""
        if ONE_OFF_DATA_PATH_PATTERN.search(self.file_path):
            return   # data migrations and commands that load fixture rows run once
        is_loop_variable, is_prefetched, loop_line = self.loop_variable(variable_name)
        if is_prefetched and loop_line in self.inherited_loops:   # only the paths the outer prefetch goes on with
            loaded = {path.split("__")[0] for path in self.prefetch_paths_by_loop[loop_line]}
            is_prefetched = attribute_name in loaded or UNKNOWN_PREFETCH_PATH in loaded
        if not is_loop_variable or is_prefetched or node.lineno not in self.changed_lines:
            return
        if self.is_validation_of_one_object(loop_line) or self.is_loaded_by_file(loop_line, attribute_name) \
                or self.is_loaded_by_serializer_users(loop_line, attribute_name) \
                or self.loop_row_does_io(loop_line, variable_name) or self.is_new_query_of_relation(node) \
                or self.is_children_of_one_object(loop_line) or self.is_read_on_loop_exit(node) \
                or self.loop_writes_each_row(loop_line) and not attribute_name.endswith("_set") \
                and "many" not in self.relation_kinds.get(attribute_name, ()) \
                or self.is_request_payload_rows(loop_line) \
                or any(loop.lineno == loop_line and is_small_slice(
                    loop.iter, self.function_stack[-1] if self.function_stack else None) for loop in self.for_nodes):
            return   # for shelf in shelves.all()[:3]: at most a few rows, a few queries
        if attribute_name.endswith("_id") and attribute_name not in self.repository_index.model_relations(
                self.loop_models.get(loop_line) or ""):
            return   # row.tool_id: the column of the key (or a primary key named so), read without a query
        if self.is_not_relation_of_loop_model(loop_line, attribute_name):
            return   # for exercise in Translation.objects.all(): exercise.user, Translation has no field user
        kinds = {"many"} if attribute_name.endswith("_set") else self.relation_kinds.get(attribute_name, set())
        if kinds == {"many"} and self.relation_not_read_here(node):
            return   # a manager handed on, OR-ed or written; row.user (a foreign key) handed on is still loaded
        if not kinds - {"plain"} or (loop_line, attribute_name) in self.reported_relations \
                or "plain" in kinds and self.is_plain_field(loop_line, attribute_name):
            return
        proof = self.project_proof("N_PLUS_ONE", node, self.loop_proof({loop_line}))
        if proof == FACT:
            return   # a lookup table, a time window, a test: the rows are a few
        self.reported_relations.add((loop_line, attribute_name))
        is_many = "many" in kinds
        severity = CHECK if "plain" in kinds or proof == LIKELY else BLOCKING   # the name is a plain field in another model
        words, fix = fix_of_read(self.repository_index, node, self.file_path, is_many)
        form = proof if proof != PROVEN else "certain" if is_every_step_proven("N_PLUS_ONE", self.repository_index, node, self.file_path) \
            else "prefetch_related" if is_many else "select_related"
        long_list = long_loop(self.repository_index, "N_PLUS_ONE", node, self.file_path) if is_form_off("N_PLUS_ONE", form) else None
        if long_list:
            form, severity, proof = long_list, CHECK, PROVEN
        self.add(severity, node, "N_PLUS_ONE", with_open_condition(
                     "N_PLUS_ONE", proof,
                     "{}.{} inside the loop of line {}: {}.".format(variable_name, attribute_name, loop_line, words)), fix,
                 sub_rule=sub_rule_of("N_PLUS_ONE", form))

    # --- calls ---

    def q_lookups(self, call_node):
        """Lookups of Q(...) objects passed to the calls of the chain, also through a variable: q = Q(item__event=e)."""
        lookups, current = [], call_node
        function_node = self.function_stack[-1] if self.function_stack else None
        while isinstance(current, ast.Call):
            for argument in current.args:
                sources = [argument]
                if isinstance(argument, ast.Name) and function_node is not None:
                    sources = [item.value for item in own_nodes(function_node)
                               if isinstance(item, (ast.Assign, ast.AugAssign)) and argument.id in {
                                   target.id
                                   for target in (item.targets if isinstance(item, ast.Assign) else [item.target])
                                   if isinstance(target, ast.Name)}]
                lookups += [keyword.arg for source in sources for item in ast.walk(source)
                            if isinstance(item, ast.Call) and called_name(item) == "Q"
                            for keyword in item.keywords if keyword.arg]
            current = current.func.value if isinstance(current.func, ast.Attribute) else None
        return lookups

    def check_unindexed_filter(self, node, name, chain):
        """filter/exclude/get/order_by of Model.objects on a field without a database index."""
        if name not in QUERY_FIELD_METHODS or len(chain) < 3 or chain[1] != "objects" or node.lineno not in self.changed_lines:
            return
        model = self.repository_index.model_for(chain[0])
        field_index = self.repository_index.model_field_index(model)
        growth_reason = self.repository_index.growing_models.get(model)
        if not field_index or not growth_reason:
            return   # an unknown model or a small table (settings, choices): a full read of it is cheap
        if id(node) in self.prefetch_querysets:
            return   # Prefetch('logs', queryset=Log.objects.order_by(...)): Django adds order_id IN (...) of the rows
        if self.is_one_off_function() and not is_worker_module(self.file_path) \
                or self.function_stack and (is_periodic_job(self.function_stack[-1])
                                            or deletes_rows_older_than(self.function_stack[-1])):
            return   # a management command or a daily cleanup reads the table once per run; a command that loops is a worker
        chain_lookups = [keyword.arg for keyword in chain_keywords(node) if keyword.arg] + self.q_lookups(node)
        chain_fields = [lookup.split("__")[0] for lookup in chain_lookups]
        # a range on an indexed column (date__gte=yesterday) is served by the B-tree index as well
        if any(is_indexed_lookup_field(re.sub(r"__(in|exact|gte|gt|lte|lt|range)$", "", lookup), field_index)
               for lookup in chain_lookups):
            return   # the rows are already narrowed by an index of this table (issue_id=..., pk__in=...): the rest is cheap
        earlier_call = node.func.value if isinstance(node.func, ast.Attribute) else None
        earlier_lookups = [keyword.arg for keyword in chain_keywords(earlier_call) if keyword.arg] \
            if name in ("order_by", "exclude") and isinstance(earlier_call, ast.Call) else []
        if any("__" in lookup and field_index.get(lookup.split("__")[0]) is True
               and not lookup.endswith(TEXT_SEARCH_LOOKUPS) for lookup in earlier_lookups):
            # filter(order__event=event).exclude(value=0): exclude only drops some of the rows the filter found; a
            # filter(inventory__organization=org, name__in=...) itself still searches all hosts of an organization
            return
        if any(keyword.arg and "__" not in keyword.arg and field_index.get(keyword.arg) is None
               and attribute_chain(keyword.value)[-1:] == [keyword.arg] for keyword in chain_keywords(node)):
            return   # user=self.request.user on a field of a library base model: a foreign key, indexed by Django
        if any(called_name(call) not in QUERYSET_METHODS | QUERYSET_RETURNING_METHODS and (call.args or call.keywords)
               for call in chain_calls(node)[1:] if isinstance(call.func, ast.Attribute)
               and not isinstance(call.func.value, ast.Name)):
            return   # X.objects.owned_by(owner).order_by(...), for_instance(obj): a manager method narrows the rows first
        if self.function_stack and trims_table(self.function_stack[-1], chain[0]):
            return   # the function keeps the table small itself: count(), then delete the oldest over a maximum
        if name == "order_by":
            if chain_fields or any(keyword.arg is None for keyword in chain_keywords(node)):
                return   # sorting the rows a filter found (also filter(**params): lookups not seen); the filter is checked
            field_names = [argument.value.lstrip("-") for argument in node.args if is_literal_text(argument)]
        else:   # value__icontains=q: a B-tree index does not serve a search inside the text, there is nothing to add
            field_names = [keyword.arg.split("__")[0] for keyword in node.keywords
                           if keyword.arg and not keyword.arg.endswith(TEXT_SEARCH_LOOKUPS)]
        unindexed = sorted({field_name for field_name in field_names if field_index.get(field_name) is False})
        if unindexed and self.function_stack and runs_on_field_change(self.function_stack[-1], node):
            return   # save(): if self.image != previous.image: ... a query only when that field changes, a rare path
        proof = self.project_proof("UNINDEXED_FILTER", node, PROVEN) if unindexed else FACT
        if proof != FACT:
            self.add(CHECK, node, "UNINDEXED_FILTER",
                     "{}() on {}.{} without a database index: the table grows ({}), every call reads all of it.".format(
                         name, chain[0], ", ".join(unindexed), growth_reason),
                     "add db_index=True or Meta.indexes and the migration",
                     sub_rule=sub_rule_of("UNINDEXED_FILTER", proof if proof != PROVEN else "order_by" if name == "order_by" else "filter"))

    def visit_Try(self, node):
        self.memo_handlers.update(id(handler) for handler in node.handlers if is_memo_handler(node, handler))
        self.generic_visit(node)

    visit_TryStar = visit_Try

    def visit_ExceptHandler(self, node):
        names = {item.id if isinstance(item, ast.Name) else item.attr for item in ast.walk(node.type)
                 if isinstance(item, (ast.Name, ast.Attribute))} if node.type is not None else set()
        is_fallback = bool(LOOKUP_FALLBACK_EXCEPTIONS & names)
        is_memo = id(node) in self.memo_handlers   # except KeyError: cache[key] = X.objects.get(...)
        self.fallback_depth += is_fallback
        self.memo_depth += is_memo
        self.handler_loop_depths.append(self.loop_depth)
        self.generic_visit(node)
        self.handler_loop_depths.pop()
        self.fallback_depth -= is_fallback
        self.memo_depth -= is_memo

    def visit_Call(self, node):
        name = called_name(node)
        target = node.func.value if isinstance(node.func, ast.Attribute) else None
        for keyword in node.keywords:
            if keyword.arg == "queryset":   # PrimaryKeyRelatedField(queryset=Model.objects.all()): lazy, no query
                self.lazy_rebuild_nodes.add(id(keyword.value))
        if name in RELATION_WRITE_METHODS and isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name):
            self.written_relations.add(id(target))   # prefetch_related cannot save a write, it is not a query per read
        if name in PREFETCH_NEVER_ANSWERS and isinstance(target, ast.Attribute) and self.asks_for_one(node):
            self.written_relations.add(id(target))   # customer.orders.latest("created") asks the database also of prefetched rows
        if name == "on_commit":
            self.on_commit_depth += 1
            self.generic_visit(node)
            self.on_commit_depth -= 1
            return
        if name == "Prefetch":
            self.prefetch_querysets.update(id(item) for item in node.args[1:2] + [keyword_value(node, "queryset")]
                                           if item is not None)
        chain = attribute_chain(node)
        self.check_query_in_loop(node, "get" if name == "get_object_or_404" else name, chain)
        self.check_serializer_query(node, name, chain)
        self.check_unindexed_filter(node, name, chain)
        if name == "urlopen" and node.lineno in self.changed_lines and not is_watched(self.file_path, node.lineno) \
                and not is_urlopen_of_an_object(node, self.file_path) and keyword_value(node, "timeout") is None \
                and len(node.args) < URLOPEN_TIMEOUT_POSITION and not is_loopback_url(node.args[:1]) \
                and not is_manual_script(self.file_path, parsed_repository_file(self.file_path) or ast.Module(body=[])) \
                and not is_terminal_tool(self.file_path, parsed_repository_file(self.file_path) or ast.Module(body=[])) \
                and not has_default_timeout(self.file_path):
            self.add(BLOCKING, node, "HTTP_WITHOUT_TIMEOUT",
                     "urlopen() without timeout: a slow or dead server holds the worker (and the user's request) forever.",
                     "pass timeout= from a constant or settings, and catch URLError",
                     sub_rule=sub_rule_of("HTTP_WITHOUT_TIMEOUT", "urlopen-unattended" if runs_unattended(self.file_path, node.lineno) else "urlopen-call"))
        if name in PYTHON_AGGREGATES and node.args and node.lineno in self.changed_lines \
                and not is_scalar_comparison(node):
            iterated = node.args[0]
            function = self.function_stack[-1] if self.function_stack else None
            is_rows_list = isinstance(iterated, ast.Name) and iterated.id in self.python_rows_names \
                and not (name == "len" and self.rows_used_besides_len(iterated)) \
                and iterated.id not in self.loaded_source_rows_names   # len(label_list); return label_list
            is_rows_comprehension = isinstance(iterated, (ast.GeneratorExp, ast.ListComp)) and self.is_queryset_expression(
                iterated.generators[0].iter) and not self.is_loaded_list(iterated.generators[0].iter) \
                and not computes_per_row(iterated) and not self.is_set_method_result(iterated.generators[0].iter) \
                and not prefetched_by_call(self.function_stack[-1] if self.function_stack else None,
                                           iterated.generators[0].iter) \
                and not self.is_loaded_row_source(iterated.generators[0].iter, function, node)
            proof = self.rows_proof(iterated.generators[0].iter if is_rows_comprehension
                                    else rows_list_source(function, iterated.id), outer=False) \
                if is_rows_list or is_rows_comprehension else FACT
            if (is_rows_list or is_rows_comprehension) and self.imports_orm:
                proof = self.project_proof("AGGREGATE_IN_PYTHON", iterated.generators[0].iter if is_rows_comprehension else iterated, proof)
            if (is_rows_list or is_rows_comprehension) and self.imports_orm and proof != FACT \
                    and not comment_says_prefetched(self.file_path, function) \
                    and not self.is_one_off_function():   # numa.cells, objects.XList: not Django; a command runs once
                form, proof = form_of_total(name if proof == PROVEN else proof, proof, self.repository_index, node,
                                            iterated.generators[0].iter if is_rows_comprehension else iterated, self.file_path)
                self.add(CHECK, node, "AGGREGATE_IN_PYTHON",
                         with_open_condition("AGGREGATE_IN_PYTHON", proof,
                                             "{}() over the rows of a queryset: every row is loaded into Python to compute one value.".format(name)),
                         "compute it in the database: .aggregate({}(...)) or .count()".format(PYTHON_AGGREGATES[name]),
                         sub_rule=sub_rule_of("AGGREGATE_IN_PYTHON", form))
        if name == "len" and node.args and self.is_queryset_expression(node.args[0]) \
                and not is_row_result_call(node.args[0]) and not self.is_loaded_list(node.args[0]) \
                and not self.rows_used_besides_len(node.args[0]) \
                and not self.is_loop_prefetched_relation(attribute_chain(node.args[0])) \
                and not self.is_prefetched_row_relation(attribute_chain(node.args[0])) \
                and not (self.function_stack and under_prefetch_check(self.function_stack[-1], node)) \
                and not (isinstance(node.args[0], ast.Attribute) and node.args[0].attr.endswith("_set")) \
                and (proof := self.project_proof("LEN_OF_QUERYSET", node.args[0], self.rows_proof(node.args[0]))) != FACT:
            # len(self.frame_set): a related manager has no len(), so a bare x_set given to len() is a Python set
            self.add(CHECK, node, "LEN_OF_QUERYSET", with_open_condition("LEN_OF_QUERYSET", proof, "len() of a queryset loads all rows."),
                     "use .count() if the rows are not used afterwards",
                     sub_rule=sub_rule_of("LEN_OF_QUERYSET", proof if proof in (UNPROVEN, LIKELY)
                                          else "relation" if is_row_relation_chain(node.args[0]) else "query"))
        if name in ROW_COUNTS and not node.args and not node.keywords:
            self.check_count_as_test(node)
        if name in CELERY_START_METHODS and self.atomic_depth > 0 and self.on_commit_depth == 0 \
                and not is_commit_aware_task_call(node) and not self.requeues_own_task(chain) \
                and not (self.atomic_nodes and claims_locked_rows_first(self.atomic_nodes[-1], node)):
            self.add(BLOCKING, node, "TASK_BEFORE_COMMIT",
                     "Celery task started inside transaction.atomic: the worker may run before the commit and not see the data.",
                     "transaction.on_commit(lambda: task.delay(...)) or task.delay_on_commit(...)",
                     sub_rule="task-in-atomic")
        for keyword in node.keywords:
            keyword_chain = attribute_chain(keyword.value)
            # serializer.initial_data, not a local name initial_data = data.copy() of the validated data
            if keyword.arg is None and REQUEST_DATA_ATTRIBUTES.intersection(keyword_chain) and (
                    "request" in keyword_chain or "initial_data" in keyword_chain[1:]) \
                    and not (name not in ORM_WRITE_METHODS and "objects" not in attribute_chain(node)
                             and takes_only_named_kwargs(name)) \
                    and not (set(keyword_chain) & {"GET", "query_params"} and name not in ORM_WRITE_METHODS
                             and "objects" not in attribute_chain(node) and not name[:1].isupper()) \
                    and not (name[:1].isupper() and is_checked_by_class(node, self.file_path)):
                # **request.GET into a reader (shelf.to_activity(**request.GET): the page asked): no model is written
                self.add(BLOCKING, node, "MASS_ASSIGNMENT",
                         "**{} passes every field the client sent, unvalidated.".format(".".join(keyword_chain)),
                         "validate with a serializer and pass serializer.validated_data, or name the fields",
                         sub_rule="request-data-kwargs")
        self.generic_visit(node)

    def is_loaded_row_source(self, source, function, node):
        """Rows an aggregate in Python may go over without a query of its own: groups the database already counted,
        rows the callers pass (the query is the fallback), rows the function iterates elsewhere anyway."""
        return is_grouped_rows_query(source, function) or isinstance(source, ast.Name) and (
            is_fallback_parameter(function, source.id) or rows_iterated_elsewhere(function, source.id, node))

    def requeues_own_task(self, chain):
        """send_webhook.apply_async(args, countdown=...) inside the task send_webhook: a retry of itself with the
        ids it got, the rows it reads were committed before it ran."""
        return len(chain) >= 2 and any(function.name == chain[-2] for function in self.function_stack)

    def check_query_in_loop(self, node, name, chain):
        if self.loop_depth == 0 or is_test_file(self.file_path) or ONE_OFF_DATA_PATH_PATTERN.search(self.file_path):
            return   # tests, data migrations and generators of test data run once on a few rows
        if self.is_one_off_function():
            return
        is_http_call = bool(chain) and chain[0] in HTTP_LIBRARIES
        if not is_http_call and (
                self.is_step_loop() or self.function_stack and id(node) in subquery_node_ids(self.function_stack[-1])
                or name in QUERYSET_METHODS and self.is_own_mapping_property(chain)
                or name in SAVE_METHODS and not self.imports_orm):
            # one batch or one poll per step; Subquery(X.objects.filter(pk=OuterRef("pk"))) is part of the outer
            # query; self.meta_properties.get(key) reads a dict a cached_property built once; bdm.save(),
            # handler.delete(index=...) in a module without Django belong to another API
            return
        if name == "exists" and self.is_search_loop() and isinstance(node.func, ast.Attribute):
            self.lazy_rebuild_nodes.add(id(node.func.value))   # its X.objects.filter(...) is the same one query
        if self.locked_row_depth or is_batch_step(node) or self.is_batch_query(node) or self.is_input_items_loop() \
                or id(node) in self.lazy_rebuild_nodes or name in ("bulk_create", "bulk_update") \
                or name == "exists" and self.is_search_loop() \
                or self.loop_depth == len(self.for_nodes) == 1 and self.function_stack \
                and is_group_batch_loop(self.for_nodes[0], self.function_stack[-1]) \
                or self.memo_depth \
                or self.fallback_depth \
                or self.for_nodes and self.loop_depth == len(self.for_nodes) \
                and all(is_bounded_range(loop.iter) or self.is_fixed_size_loop(loop.iter) for loop in self.for_nodes) \
                or self.for_nodes and name in QUERYSET_METHODS and is_dict_lookup(node) \
                or self.for_nodes and name in SAVE_METHODS and is_saved_before_leaving_loop(
                    self.for_nodes[-1], node, len(self.for_nodes)) \
                or self.for_nodes and self.loop_depth == len(self.for_nodes) \
                and any(is_branch_on_loop_value(loop, node) for loop in self.for_nodes) \
                or name == "create" and self.for_nodes and row_handed_on_in_step(self.for_nodes[-1], node) \
                or self.for_nodes and name in QUERYSET_METHODS and model_varies_per_step(chain, self.for_nodes[-1], node) \
                or name in QUERYSET_METHODS and self.for_nodes and self.loop_depth == len(self.for_nodes) \
                and is_request_payload_value(self.for_nodes[-1].iter, self.function_stack[-1] if self.function_stack else None) \
                or self.for_nodes and self.loop_depth == len(self.for_nodes) and ends_loop_after(self.for_nodes[-1], node) \
                or self.for_nodes and self.loop_depth == len(self.for_nodes) \
                and is_in_batch_flush_branch(self.for_nodes[-1], node) \
                or name in QUERYSET_METHODS and not is_http_call and self.for_nodes \
                and self.loop_depth == len(self.for_nodes) and step_calls_network(self.for_nodes[-1]) \
                or self.for_nodes and self.loop_depth == len(self.for_nodes) and isinstance(self.for_nodes[-1].iter, ast.Call) \
                and is_batch_iterator_call(self.for_nodes[-1].iter):   # while ...: if X.filter(ref=ref).exists(): next ref
            return   # the loop goes over the fields or files of one submitted form: its size is the form, not a table
        if self.function_stack and is_system_check(self.function_stack[0]) \
                or self.for_nodes and any(spends_loop_budget(loop) for loop in self.for_nodes) \
                or self.for_nodes and (comment_bounds_queries(self.file_path, self.for_nodes[-1])
                                       or comment_asks_one_by_one(self.file_path, self.for_nodes[-1])):
            return   # a system check runs at start; a loop that stops when its budget is spent; what a comment states
        if self.for_nodes and self.loop_depth == len(self.for_nodes) and name in QUERYSET_METHODS and (
                locks_before_query(self.for_nodes[-1], node)):
            self.unbatchable_nodes.update(id(call) for call in chain_calls(node))   # and the filter() it ends
            return   # a read serialized by a lock the step takes
        if self.for_nodes and self.loop_depth == len(self.for_nodes) and (
                is_settings_value(self.for_nodes[-1].iter, self.function_stack[-1] if self.function_stack else None)
                or name in SAVE_METHODS and isolates_each_row(self.for_nodes[-1], node)
                or name in QUERYSET_METHODS and is_lazy_union_operand(node, self.for_nodes[-1])):
            return   # a configured list; a write a failing row may skip alone; a lazy union run after the loop
        if self.for_nodes and self.loop_depth == len(self.for_nodes) and (
                name in PAYLOAD_LOOKUP_METHODS and is_existence_check_per_item(node, self.for_nodes[-1])
                or name == "first" and is_get_or_create_step(node, self.for_nodes[-1])
                or name == "update" and updates_value_per_item(node, self.for_nodes[-1])):
            self.unbatchable_nodes.update(id(call) for call in chain_calls(node))   # and the filter() it ends
            return   # a lookup that names the missing item; a get-or-create of each item; a value of its own per row
        if name == "update" and self.for_nodes and not while_between(self.for_nodes[-1], node) \
                and updates_value_per_item(node, self.for_nodes[-1]):
            self.unbatchable_nodes.update(id(call) for call in chain_calls(node))   # and the filter() it ends
            return   # while True: page = fetch(); for issue in page: ....update(ref=issue["number"]): a value per row
        if self.for_nodes and name in QUERYSET_METHODS and self.is_step_form_not_batched(node, name, chain):
            self.unbatchable_nodes.update(id(call) for call in chain_calls(node))   # and the filter() it ends
            return
        if name in QUERYSET_METHODS and (self.is_queryset_expression(node) or self.asks_for_one(node)):
            is_loop_variable, is_prefetched, _ = self.loop_variable(chain[0]) if chain else (False, False, 0)
            if is_loop_variable and is_prefetched and (self.reads_prefetched_relation(chain, name) or name == "all" and not (
                    len(chain) == 3 and self.loop_prefetch_paths(chain[0]))):
                return   # served from the prefetch cache
            if id(node) in self.unbatchable_nodes or self.is_unbatchable_loop_query(node, name, chain):
                self.unbatchable_nodes.update(id(call) for call in chain_calls(node))   # and the filter() it ends
                return
            if any(isinstance(item, ast.Subscript) and isinstance(item.slice, ast.Slice) for item in chain_parts(node)):
                self.unbatchable_nodes.update(id(item) for item in chain_parts(node) if isinstance(item, ast.Call))
                return   # rows of each user[:limit]: a top-N per row, one query cannot take N rows of every row
            if len(chain) >= 3 and chain[1] in self.loop_prefetch_paths(chain[0]):
                return   # product.topics.values_list(...) over rows that prefetch topics: the author loads them already
            if name in ("count", "exists") and self.for_nodes and any(
                    isinstance(item, ast.Call) and called_name(item) == "delete" for item in ast.walk(self.for_nodes[-1])):
                return   # a step that deletes rows checks what is left: the answer changes from step to step
            if name in ("count", "exists") and len(chain) == 2 and is_evaluated_before(
                    self.function_stack[-1] if self.function_stack else None, chain[0], node):
                return   # if not rows: ... then rows.count(): the loaded rows answer it
            is_same_read = self.is_loop_invariant_read(node, name, chain)
            proof = self.project_proof("QUERY_IN_LOOP", node, PROVEN if is_same_read else self.loop_proof(innermost=True))
            proof = PROVEN if is_same_read and proof == UNPROVEN else proof   # one query before the loop, however long it is
            if proof == FACT:
                return   # a lookup table, a time window, a test: the rows are a few
            if proof == PROVEN and not is_same_read and goes_over_short_list(self.repository_index, node, self.file_path):
                proof = UNPROVEN
            is_sure = proof == PROVEN and is_every_step_proven("QUERY_IN_LOOP", self.repository_index, node, self.file_path)
            is_guess = proof == PROVEN and not is_sure and sub_rule_of("QUERY_IN_LOOP", name) in ("get-per-row", "create-per-item")
            over_table = is_guess and is_loop_over_table(self.repository_index, node, self.file_path)
            form = proof if proof != PROVEN else name + ("-hint" if over_table else "-open" if is_guess else "")
            if is_form_off("QUERY_IN_LOOP", form):
                long_list = long_loop(self.repository_index, "QUERY_IN_LOOP", node, self.file_path)
                form, is_guess = long_list or form, is_guess and not long_list
            self.add(CHECK if form in (LONG_TABLE, CROWD) else BLOCKING, node, "QUERY_IN_LOOP", "database query {} inside a loop.{}".format(
                         ".".join(chain), " Not proven: that it runs in every pass and that the {} is long.".format("table" if over_table else "loop") if is_guess else ""),
                     "load all rows before the loop (filter(id__in=...), in_bulk, select_related/prefetch_related, "
                     "annotate) or use bulk_create/bulk_update/update",
                     sub_rule=sub_rule_of("QUERY_IN_LOOP", form))
        elif name in SAVE_METHODS and isinstance(node.func, ast.Attribute) and not node.args \
                and not self.has_own_write(chain, name) \
                and not (name == "delete" and any(keyword.arg not in MODEL_DELETE_KEYWORDS for keyword in node.keywords)) \
                and not (self.for_nodes and is_sdk_listing_row(self.for_nodes[-1], chain)) \
                and not (self.for_nodes and is_branch_save_of_self(self.for_nodes[-1], node, chain)) \
                and not (name == "refresh_from_db" and self.for_nodes and is_reread_for_next_call(
                    self.for_nodes[-1], node, chain)) \
                and not (self.for_nodes and saved_row_handed_on(self.for_nodes[-1], node)) \
                and not (name == "save" and self.for_nodes
                         and renumbers_children(self.for_nodes[-1], chain, self.for_nodes[:-1])) \
                and not (self.for_nodes and comment_asks_one_by_one(self.file_path, self.for_nodes[-1])) \
                and not (name == "save" and self.for_nodes and sets_private_attribute_before_save(self.for_nodes[-1], chain)) \
                and not (self.handler_loop_depths and self.handler_loop_depths[-1] == self.loop_depth) \
                and not (chain[:1] and chain[0].lower().endswith(("serializer", "form"))) \
                and self.is_loop_row_write(node, name, chain):   # serializer.save(): hooks, validation
            proof = self.project_proof("SAVE_IN_LOOP", node, self.loop_proof(innermost=True))
            if proof == FACT:
                return
            self.add(CHECK, node, "SAVE_IN_LOOP",
                     with_open_condition("SAVE_IN_LOOP", proof, "{}() inside a loop: one query per row.".format(name)),
                     "use bulk_update/bulk_create or queryset.update() if no signals or save() logic are needed",
                     sub_rule=sub_rule_of("SAVE_IN_LOOP", name if proof == PROVEN else proof))
        elif chain and chain[0] in HTTP_LIBRARIES and name in HTTP_METHODS and not self.is_attempt_loop() \
                and not self.is_endpoint_loop(node) and not self.is_bounded_http_loop(node) \
                and self.project_proof("HTTP_IN_LOOP", node, PROVEN) != FACT:
            self.add(CHECK, node, "HTTP_IN_LOOP", "HTTP request inside a loop.",
                     "send one batch request, or move the calls to a Celery task", sub_rule="request-per-item")

    def is_step_form_not_batched(self, node, name, chain):
        """Forms of a query in a loop that is no query per row to batch: the create of an upsert after its lookup
        (the lookup is reported), a queryset only built for one query call reported on its own line, the error
        path of a step, a step that is its own transaction, an interactive setup that asks input(), children
        created under one parent, the get of a row the step deletes."""
        loop_node = self.for_nodes[-1]
        function = self.function_stack[-1] if self.function_stack else None
        if name in ORM_WRITE_METHODS and is_lookup_branch_write(node, loop_node):
            return True
        if self.loop_depth == len(self.for_nodes) and is_lazy_step_queryset(node, loop_node):
            return True
        if self.handler_loop_depths and self.handler_loop_depths[-1] == self.loop_depth:
            return True   # except TypeError: info = get_stock_info(line.attributes.all()): only the rows that fail
        loop_end = getattr(loop_node, "end_lineno", 0)
        if name in ORM_WRITE_METHODS and self.atomic_nodes and any(
                atomic.lineno > loop_node.lineno and getattr(atomic, "end_lineno", 0) <= loop_end
                for atomic in self.atomic_nodes):
            return True   # for row in rows: with transaction.atomic(): create(...); row.delete(): one unit per row
        if calls_input(function):
            return True
        if name in ("get", "aget", "first", "afirst", "last", "alast") and gets_row_to_delete(node, loop_node):
            return True   # obj = X.objects.get(uuid=entry_uuid); obj.delete(): a deletion log applied entry by entry
        if name == "create" and len(chain) == 3 and chain[1] != "objects" and chain[0] not in {"self", "cls"} \
                and not any(chain[0] in step_bound_names(loop) for loop in self.for_nodes):
            return True   # for attr in basket_line.attributes.all(): order_line.attributes.create(...): one parent
        return False

    def is_bounded_http_loop(self, node):
        """The requests of the loop cannot be one batch, or there are few: a script (benchmarks, tools), the one item
        an if == picks (if machine.name == host["name"]: requests.get(...)), a loop over a constant list of the
        module, or a URL whose host comes from the loop (f"{host}/api/ping", "http://%s" % node.ip): another server
        each step."""
        if ONE_OFF_SCRIPT_PATH_PATTERN.search(self.file_path) or not self.for_nodes:
            return bool(ONE_OFF_SCRIPT_PATH_PATTERN.search(self.file_path))
        loop = self.for_nodes[-1]
        if stops_at_the_first_answer(loop, node):
            return True
        loop_names = {target.id for target in ast.walk(loop.target) if isinstance(target, ast.Name)}
        for _ in range(3):   # inputs = load(credential.inputs); host = inputs["host"]: values of the item
            loop_names |= {target.id for item in ast.walk(loop) if isinstance(item, ast.Assign) and any(
                isinstance(name, ast.Name) and name.id in loop_names for name in ast.walk(item.value))
                for target in item.targets if isinstance(target, ast.Name)}
        def mentions(side, inside):
            return any(isinstance(item, ast.Name) and (item.id in loop_names) == inside for item in ast.walk(side))
        for branch in ast.walk(loop):   # if machine.name == host["name"]: an outer value against the item
            if isinstance(branch, ast.If) and isinstance(branch.test, ast.Compare) and len(branch.test.ops) == 1 \
                    and isinstance(branch.test.ops[0], ast.Eq) and any(
                        mentions(first, True) and mentions(second, False) for first, second in (
                            (branch.test.left, branch.test.comparators[0]), (branch.test.comparators[0], branch.test.left))) \
                    and any(item is node for statement in branch.body for item in ast.walk(statement)):
                return True
        if isinstance(loop.iter, ast.Name) and loop.iter.id in getattr(self, "module_constants", set()):
            return True
        url = node.args[0] if node.args else keyword_value(node, "url")
        if isinstance(url, ast.Name):   # url = f"{host}/api/v2/ping/"; requests.get(url)
            url = next((item.value for item in ast.walk(loop) if isinstance(item, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id == url.id for target in item.targets)), url)
        return url is not None and url_host_from(url, loop_names)

    def is_one_off_function(self):
        """A management command, a receiver of the migrate signals or a _monkeypatch of test data: runs by hand, on
        deploy or in tests, not per request."""
        if MANAGEMENT_COMMAND_PATH_PATTERN.search(self.file_path):
            return True
        return any("monkeypatch" in function.name.lower() or is_migrate_receiver(function)
                   for function in self.function_stack)

    def innermost_for(self):
        """The for loop the node is directly in (None when the innermost loop is a while or a comprehension)."""
        if self.for_nodes and self.loops_over_querysets and self.loops_over_querysets[-1][2] == self.for_nodes[-1].lineno:
            return self.for_nodes[-1]
        return None

    def iterates_rows(self, iterable, depth=1):
        """The loop goes over rows of a table: a queryset chain (qs.filter(...), self.get_queryset(), obj.items.all(),
        rows.iterator()) or a local name assigned one."""
        while isinstance(iterable, ast.Call) and isinstance(iterable.func, ast.Name) and iterable.args \
                and iterable.func.id in ROW_WRAPPER_CALLS | {"queryset_iterator"}:
            iterable = iterable.args[0]
        if self.is_queryset_expression(iterable):
            return True
        chain = attribute_chain(iterable)
        if isinstance(iterable, ast.Call) and chain and chain[-1] in ROW_ITERATION_METHODS:
            return True
        if isinstance(iterable, ast.Name) and depth and self.function_stack:
            return any(self.iterates_rows(value, depth - 1)
                       for value in assigned_values(self.function_stack[-1], iterable.id))
        return False

    def is_config_attribute(self, iterable):
        """for name in self.list_names, for module in cls.first_level_analyzers: a plain attribute of the object (a
        configured list), not a method or property of the class and never assigned a queryset in it."""
        if not (isinstance(iterable, ast.Attribute) and isinstance(iterable.value, ast.Name)
                and iterable.value.id in ("self", "cls") and self.class_stack):
            return False
        for item in ast.walk(self.class_stack[-1]):
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == iterable.attr:
                return False
            if isinstance(item, ast.Assign) and any(
                    (isinstance(target, ast.Attribute) and target.attr == iterable.attr
                     or isinstance(target, ast.Name) and target.id == iterable.attr and item in self.class_stack[-1].body)
                    for target in item.targets) \
                    and any(isinstance(inner, ast.Call) and ("objects" in attribute_chain(inner) or called_name(inner)
                                                             in ROW_ITERATION_METHODS) for inner in ast.walk(item.value)):
                return False
        return True

    def is_bounded_loop(self, loop_node):
        """The loop goes over a few items set by the code: a dict or list the function writes, a configured attribute,
        the parents of a tree node."""
        function_node = self.function_stack[-1] if self.function_stack else None
        iterable = unwrap_loop_iterable(loop_node.iter)
        return isinstance(iterable, ast.Name) and function_node is not None \
            and is_code_written_collection(function_node, iterable.id) \
            or self.is_config_attribute(iterable) or is_tree_path(function_node, loop_node.iter)

    def is_unbatchable_loop_query(self, node, name, chain):
        """A query in a loop that is not one query per row of a table, or has no set form."""
        function_node = self.function_stack[-1] if self.function_stack else None
        if chain and function_node is not None and is_local_dict(function_node, chain[0]):
            return True   # objects = {}; objects.get(kind, {}): a dict, not a manager
        if name == "get_or_create" or "select_for_update" in chain:
            return True   # get_or_create has no bulk form that returns the rows; select_for_update locks each row on purpose
        if name == "create" and self.creates_with_own_save(node, chain):
            return True   # the model's own save() runs per row; bulk_create would skip it
        if function_node is not None and id(node) in subquery_value_ids(function_node):
            return True   # filter(pk__in=page.values_list("pk")): a subquery of the outer query, no query of its own
        if is_atomic_row_update(node) or is_guarded_row_update(node):
            return True
        loop = self.innermost_for()
        if name == "update" and is_row_filter(node) and function_node is not None and (
                is_claim_update(node, function_node) or loop is not None and any(
                    isinstance(item, ast.Call) and called_name(item) == "update" and is_row_filter(item)
                    and is_claim_update(item, function_node) for item in ast.walk(loop))):
            return True   # a compare-and-set claim of one row, and the rollback of that claim
        if self.for_nodes and self.loop_depth == len(self.for_nodes) \
                and all(self.is_bounded_loop(item) for item in self.for_nodes):
            return True
        if loop is None:
            return False
        if is_step_batch_lookup(node, loop) or deletes_children_then_row(loop, node, chain):
            return True
        group_names = group_fetch_names(loop)
        if chain and chain[0] in group_names:
            return True   # documents.exists() on the rows this step fetched
        return any(isinstance(item, ast.Assign) and isinstance(item.targets[0], ast.Name)
                   and item.targets[0].id in group_names and isinstance(item.value, ast.Call)
                   and any(call is node for call in chain_calls(item.value))
                   for statement in loop.body for item in ast.walk(statement))

    def creates_with_own_save(self, node, chain):
        """X.objects.create(...) or parent.<related_name>.create(...) of a model (every model of that related_name)
        that defines save() itself."""
        overrides = self.repository_index.write_overrides
        model = queried_model(node, self.repository_index)
        if model:
            return "save" in overrides.get(model, ())
        models = self.repository_index.models_by_reverse_name.get(chain[1], ()) if len(chain) >= 3 else ()
        return bool(models) and all("save" in overrides.get(item, ()) for item in models)

    def is_loop_row_write(self, node, name, chain):
        """row.save() or row.delete() of the row of a loop over a queryset, with the plain save of the model: one
        query per row that queryset.update()/delete() or bulk_update replaces. A row the step builds or copies
        (pk = None), a save with the model's own keywords, a model that defines save()/delete() itself, an object
        that is not the row of the loop (a file, a blob, a parent) are not."""
        if len(chain) != 2:
            return False
        loop = next((item for item in reversed(self.for_nodes) if chain[0] in {
            target.id for target in ast.walk(item.target) if isinstance(target, ast.Name)}), None)
        if loop is None or not self.iterates_rows(loop.iter):
            return False
        if name == "save" and any(keyword.arg not in PLAIN_SAVE_KEYWORDS for keyword in node.keywords):
            return False
        if any(isinstance(item, ast.Assign) and any(
                isinstance(target, ast.Attribute) and target.attr in ("pk", "id") and isinstance(target.value, ast.Name)
                and target.value.id == chain[0] for target in item.targets)
               for statement in loop.body for item in ast.walk(statement)):
            return False   # row.pk = None; row.save(): a copy, created one by one with its own relations
        model = self.loop_models.get(loop.lineno, "") or self.expression_model(loop.iter)
        row_model = self.reverse_relation_model(loop.iter) or (
            queried_model(loop.iter, self.repository_index) if isinstance(loop.iter, ast.Call) else "")
        if name == "delete" and row_model in self.repository_index.delete_signal_models:
            return False   # for image in self.images.all(): image.delete(): its post_delete receiver runs per row
        if not model and self.assigned_reverse_models(loop, chain[0]) and all(
                name in self.repository_index.write_overrides.get(item, ())
                for item in self.assigned_reverse_models(loop, chain[0])):
            return False   # for allocation in other.allocations.all(): allocation.stock_item = self: of the models
            # with that related_name only those with a stock_item field fit, and they all save with their own save()
        return not (model and name in self.repository_index.write_overrides.get(model, ()))

    def assigned_reverse_models(self, loop, row_name):
        """Models of parent.related_name.all() that several models share, narrowed to those that have every field
        the loop body sets on the row."""
        chain = attribute_chain(loop.iter)
        models = self.repository_index.models_by_reverse_name.get(chain[1], ()) if len(chain) >= 3 else ()
        fields = {target.attr for statement in loop.body for item in ast.walk(statement) if isinstance(item, ast.Assign)
                  for target in item.targets if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name)
                  and target.value.id == row_name}
        if len(models) < 2 or not fields:
            return ()
        return tuple(sorted(model for model in models
                            if fields <= set(self.repository_index.model_field_index(model) or ())))

    def has_own_write(self, chain, name):
        """attachment.delete() where the model Attachment defines delete() itself (removes the file from storage):
        queryset.update/delete and bulk_update skip it, so one call per row is the only way."""
        if len(chain) != 2 or name not in ("save", "delete"):
            return False
        # draft.delete() of AnnotationDraft, export.delete() of SubmissionExportTaskBase: the words of the variable are
        # a run of the words of the model name
        wanted = [part.lower() for part in chain[0].split("_") if part]
        if bool(wanted) and any(
                name in methods and (names_model_words(model_label(model), wanted)
                                     or "".join(wanted) == model_label(model).lower())   # readthrough: ReadThrough
                for model, methods in self.repository_index.write_overrides.items()):
            return True
        # for readthrough in readthroughs.all(): readthrough.save(): the model of the rows the loop goes over
        loop = next((loop for loop in reversed(self.for_nodes) if chain[0] in {
            item.id for item in ast.walk(loop.target) if isinstance(item, ast.Name)}), None)
        model = self.rows_model(loop.iter) if loop is not None else ""
        overrides = self.repository_index.write_overrides
        return bool(model) and any(name in overrides.get(key, ()) or name in overrides.get(model_label(key), ())
                                   for key in {model} | self.repository_index.model_ancestors(model))

    def guards_every_sensitive_field(self, serializer_node, meta_node):
        """Meta.read_only_fields names every foreign key of the model (audit fields of a shared base aside) and every
        field whose name marks access or state (deleted_at, is_staff, role, token): the client can only set plain
        values of the row."""
        index = self.repository_index
        model = index.model_for(serializer_meta_model(serializer_node), self.file_path)
        fields = index.model_field_index(model) if model else None
        if fields is None:
            return False
        read_only = set()
        for statement in meta_node.body:
            if isinstance(statement, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "read_only_fields"
                                                         for target in statement.targets):
                if not isinstance(statement.value, (ast.List, ast.Tuple)):
                    return False
                read_only |= {item.value for item in statement.value.elts if is_literal_text(item)}
        # a field the serializer declares itself (ietf_report = Serializer(read_only=True), signatures =
        # Serializer(many=True)) is the author's explicit choice, not one that "__all__" exposes; a declared field
        # that still takes an owner or an access value from the client (user = PrimaryKeyRelatedField(queryset=...),
        # is_staff = BooleanField()) is the same hole
        owner_names = set(index.owner_fields(model))
        for statement in serializer_node.body:
            if not (isinstance(statement, ast.Assign) and isinstance(statement.value, ast.Call)):
                continue
            for target in statement.targets:
                if isinstance(target, ast.Name) and (
                        declared_field_is_protected(statement.value)
                        or target.id not in owner_names and not SENSITIVE_FIELD_PATTERN.search(target.id)):
                    read_only.add(target.id)
        audit = index.audit_fields(model)
        audit |= {"updated_by", "modified_by"} if audit else set()   # set by the same base model's save()
        owned = owned_by_account(index, model)
        # a model of nobody (no owner, no link to rows of users): relinking it to another row of nobody (an entry to
        # another selection list) or switching its active flag moves no data between users
        # only a link that decides who owns the row (user, owner, organization, workspace) moves it to another
        # account; a link inside the account (state, parent, labels) is the business of OBJECT_NOT_FILTERED
        users = index.user_model_names()
        relations = {field for field, target in index.model_relations(model).items()
                     if (target == SELF_REFERENCE and owned or target != SELF_REFERENCE and owned_by_account(index, target))
                     and is_account_link(field, target, users)}
        # user = CharField(): an owner name on a plain value (the unix user that ran a playbook) is no account link
        plain_owner_names = {name for name in fields if name.startswith(OWNER_FIELD_NAMES)
                             and not name.endswith("_id") and name not in index.model_relations(model)}
        needed = (relations - audit) | {
            name for name in fields if SENSITIVE_FIELD_PATTERN.search(name) and name not in plain_owner_names
            and (owned or name not in ("active", "is_active"))}
        many = {name for name in fields if "many" in index.relation_kinds.get(name, ()) and fields[name] is True
                and name not in index.model_relations(model) and is_account_link(name, "", users)}
        read_only |= index.non_editable_fields(model)   # created_by = ForeignKey(..., editable=False)
        read_only |= index.shared_base_soft_delete_fields(model)   # deleted_at of the SoftDeleteModel all models share
        return (needed | many) <= read_only

    def is_step_loop(self):
        """The innermost loop is a while loop that takes one batch per step (rows[:n], islice) or polls the state
        of a row with a sleep or a deadline."""
        return bool(self.loops_over_querysets) and self.loops_over_querysets[-1][2] in self.step_while_lines

    def is_own_mapping_property(self, chain):
        """self.<name>.get(...) where <name> is a property or cached_property of the class that returns a dict."""
        if not (len(chain) == 3 and chain[0] == "self" and self.class_stack):
            return False
        for statement in self.class_stack[-1].body:
            if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and statement.name == chain[1] \
                    and any((attribute_chain(decorator) or [""])[-1] in ("property", "cached_property")
                            for decorator in statement.decorator_list):
                returns = [item.value for item in ast.walk(statement) if isinstance(item, ast.Return)]
                return bool(returns) and all(isinstance(value, (ast.Dict, ast.DictComp)) for value in returns)
        return False

    def is_search_loop(self):
        """The innermost loop is a while loop: it tries values until one is free (a reference, a slug)."""
        return bool(self.loops_over_querysets) and self.loops_over_querysets[-1][2] in self.while_lines

    def is_request_input_loop(self, iterable, loop_node=None):
        """for k, v in form.cleaned_data.items(), for form in self.forms, for k, f in request.FILES.items(), or over a
        value such a loop gave: the items of one submitted request, not rows of a table."""
        if self.is_queryset_expression(iterable):
            return False
        words = {node.id for node in ast.walk(iterable) if isinstance(node, ast.Name)} | {
            node.attr for node in ast.walk(iterable) if isinstance(node, ast.Attribute)} | {
            node.value for node in ast.walk(iterable) if is_literal_text(node)}
        # for f in self.itemvar_forms, for fs in self.formsets: a property that builds the forms of this request
        named_forms = any(word.endswith(("_forms", "formsets")) for word in words if isinstance(word, str))
        return bool(SUBMITTED_ITEM_NAMES.intersection(words) or self.input_names.intersection(words) or named_forms
                    or loop_node is not None and reads_item_form(loop_node)
                    or bool(self.function_stack) and is_cli_arguments_loop(self.function_stack[-1], iterable))

    def is_input_items_loop(self):
        """Every loop around the node goes over the input of one request (form fields, formset forms, files)."""
        return self.input_loop_depth > 0 and self.input_loop_depth == self.loop_depth

    def is_endpoint_loop(self, node):
        """The loop is steps of one request or a walk over different resources, nothing to batch: a while loop
        (polling a job, pages, redirects), for _ in range(tries) without len(), or a URL the loop builds from its own
        values (f"{base}/{endpoint}", item["download_url"]) outside a loop over rows of a queryset. A loop over rows,
        one URL sent many times with different data, or any loop of a request handler is reported."""
        if not self.loops_over_querysets or any(names for names, _, _ in self.loops_over_querysets):
            return False
        function_node = self.function_stack[-1] if self.function_stack else None
        if function_node is not None and any(
                isinstance(item, ast.While) and isinstance(item.test, ast.Constant) and item.test.value is True
                and any(inner is node for inner in ast.walk(item)) for item in own_nodes(function_node)):
            return True   # while True: the service loop of a daemon, already off the request path
        url = node.args[0] if node.args else keyword_value(node, "url")
        if url is not None and self.for_nodes and self.for_nodes[-1].lineno == self.loops_over_querysets[-1][2] \
                and any(isinstance(item, ast.Name) and item.id in step_names(self.for_nodes[-1])
                        for item in ast.walk(url)):
            return True   # prop_url = urljoin(node.url, ...): another server each step, there is no batch form
        if function_node is not None and ("request" in parameter_names(function_node) or any(
                VIEW_DECORATOR_NAMES.intersection(attribute_chain(decorator)) for decorator in function_node.decorator_list)):
            return False   # a request handler waits for every call: move them to a task
        line = self.loops_over_querysets[-1][2]
        if line in self.while_lines:
            return True
        loop = next((item for item in reversed(self.for_nodes) if item.lineno == line), None)
        if loop is None:
            return False
        if isinstance(loop.iter, ast.Call) and isinstance(loop.iter.func, ast.Name) and loop.iter.func.id == "range" \
                and not any(isinstance(item, ast.Call) and called_name(item) == "len" for item in ast.walk(loop.iter)):
            return True
        url = node.args[0] if node.args else keyword_value(node, "url")
        if url is None:
            return False
        loop_names = {item.id for item in ast.walk(loop.target) if isinstance(item, ast.Name)}
        loop_names |= {item.id for statement in loop.body for inner in ast.walk(statement)
                       if isinstance(inner, (ast.Assign, ast.AugAssign, ast.AnnAssign))
                       for target in (inner.targets if isinstance(inner, ast.Assign) else [inner.target])
                       for item in ast.walk(target) if isinstance(item, ast.Name)}
        return any(isinstance(item, ast.Name) and item.id in loop_names for item in ast.walk(url))

    def is_attempt_loop(self):
        """for _ in range(max_redirects + 1): steps of one request (redirects, retries), not a loop over items."""
        if self.loops_over_querysets and self.loops_over_querysets[-1][2] in self.attempt_while_lines:
            return True
        return bool(self.all_loops) and bool(self.all_loops[-1][0]) and all(
            name.startswith("_") for name in self.all_loops[-1][0])

    def is_batch_query(self, node):
        """filter(user_id__in=chunk) where chunk is a batch of the loop (batched(ids, n), ids[start:end]): one query
        per batch is the batching itself."""
        if not self.function_stack:
            return False
        loop_names = frozenset(name for names, _ in self.all_loops for name in names)   # for tree in trees: a group
        batch_names = batch_variable_names(self.function_stack[-1]) | loop_names
        chain = attribute_chain(node)
        if chain and chain[0] in batch_queryset_names(self.function_stack[-1], batch_names):
            return True   # lower_nodes = X.objects.filter(pk__in=tree); lower_nodes.update(...)
        batch_names = batch_names | batch_queryset_names(self.function_stack[-1], batch_names)   # pk__in=links.values()
        return any(is_batch_lookup(inner, batch_names) for inner in ast.walk(node))

    def view_prefetch_state(self, iterable):
        """for photo in obj.photos.all() in a per-row method of a serializer whose every view prefetches
        photos (and photos__faces__person): the loop reads the cache, its rows carry the paths below photos."""
        chain = attribute_chain(iterable)
        field_value = self.field_value_name()
        if field_value and len(chain) == 3 and chain[0] == field_value and chain[2] in PREFETCH_CACHE_METHODS:
            views = [item for name in serializers_declaring_field(self.class_stack[-1].name)
                     for item in self.views_by_serializer.get(name, [])]
            loaded = [set(view.get("prefetched_paths", ())) | view_loaded_paths(view, view_file) for view_file, view in views]
            if not views or not all(chain[1] in paths for paths in loaded):
                return None
            prefix = chain[1] + "__"
            return True, set.intersection(*({path[len(prefix):] for path in paths if path.startswith(prefix)}
                                            for paths in loaded)), True
        if not (self.serialized_object_name and len(chain) == 3 and chain[0] == self.serialized_object_name
                and chain[2] in PREFETCH_CACHE_METHODS and self.class_stack):
            return None
        views = self.row_views()
        loaded = [self.view_paths(view_file, view) for view_file, view in views]
        if not views or not all(chain[1] in paths for paths in loaded):
            return None
        prefix = chain[1] + "__"
        inner_paths = set.intersection(*({path[len(prefix):] for path in paths if path.startswith(prefix)}
                                         for paths in loaded))
        return True, inner_paths, True

    def field_value_name(self):
        """value of to_representation(self, value) of a serializer field class (MetaDataField(Field)) used with
        source='*': the value is the row of the serializer that declares the field."""
        if not (self.class_stack and self.function_stack and self.function_stack[-1].name == "to_representation"
                and len(self.function_stack[-1].args.args) == 2
                and any(name.endswith("Field") for name in class_base_names(self.class_stack[-1]))):
            return ""
        return self.function_stack[-1].args.args[1].arg

    def row_views(self):
        """Views of the serializer of the method; a base serializer with no view of its own and no many=True call
        of its own (JobSerializer under JobListSerializer and JobDetailSerializer): the views of its subclasses."""
        if not self.class_stack:
            return []
        class_name = self.class_stack[-1].name
        views = self.views_by_serializer.get(class_name, [])
        if views or serializer_called_with_many(class_name):
            return views
        return [item for name in serializer_subclasses(class_name) for item in self.views_by_serializer.get(name, [])]

    def view_paths(self, view_file, view):
        """Paths a view loads: its own queryset, its helpers, and the access class of the serializer's model when
        the rows come through one (awx user.get_queryset(self.model) applies JobAccess.prefetch_related)."""
        paths = set(view.get("prefetched_paths", ())) | view_loaded_paths(view, view_file)
        if goes_through_access_class(view, view_file):
            paths |= access_class_paths(serializer_meta_model(self.class_stack[-1]) if self.class_stack else "")
        return paths

    def is_loop_prefetched_relation(self, chain):
        """row.<relation>.all() of the row of a loop whose queryset prefetches that relation: len() reads the cache."""
        if len(chain) != 3 or chain[2] != "all":
            return False
        is_loop_variable, is_prefetched, loop_line = self.loop_variable(chain[0])
        paths = self.prefetch_paths_by_loop.get(loop_line, set())
        return is_loop_variable and is_prefetched and chain[1] in {path.split("__")[0] for path in paths}

    def is_prefetched_row_relation(self, chain):
        """obj.<relation>.all() in a per-row method whose views (or admin queryset) prefetch the relation."""
        if not (self.serialized_object_name and len(chain) == 3 and chain[0] == self.serialized_object_name
                and chain[2] == "all"):
            return False
        if chain[1] in self.admin_loaded_relations():
            return True
        views = self.views_by_serializer.get(self.class_stack[-1].name, []) if self.class_stack else []
        return bool(views) and all(chain[1] in view["prefetched"] or "?" in view["prefetched"] for _, view in views)

    def serializes_one_object(self):
        """Every use of the serializer class in the repository is a one-line call without many=
        (NextTaskSerializer(next_task, context=context)): its methods run once per response, not once per row."""
        if not self.class_stack:
            return False
        class_name = self.class_stack[-1].name
        return self.serializer_serves_one_object(class_name, set())

    def serializer_serves_one_object(self, class_name, seen):
        """The serializer, or every subclass of a base that is only inherited (JobSerializer for RestJobSerializer
        and WsJobSerializer), serializes one object per response."""
        seen.add(class_name)
        views = self.views_by_serializer.get(class_name, [])
        if views and all(serves_one_row(view, view_file, self.repository_index) for view_file, view in views) \
                and not serializer_reused_for_rows(class_name):
            return True   # serializer_class of JobDetail(RetrieveDestroyAPIView) only: one job per response
        if serializer_used_for_one_object(class_name) or serializer_serves_one_object_everywhere(class_name):
            return True
        subclasses = serializer_subclasses(class_name)
        return bool(subclasses) and not serializer_used_besides_subclasses(class_name) and all(
            name not in seen and self.serializer_serves_one_object(name, seen) for name in subclasses)

    def is_in_list_serializer(self):
        """The method belongs to a ListSerializer: its to_representation runs once for the whole list."""
        return bool(self.class_stack) and "ListSerializer" in class_base_names(self.class_stack[-1])

    def is_custom_manager_chain(self, chain):
        """Message.visible.filter(...): a model of the project and its own manager (visible = VisibleManager(), on the
        model or a parent) — a query like Message.objects.filter(...)."""
        model = self.repository_index.model_for(chain[0]) if len(chain) >= 3 else None
        if not model:
            return False
        manager_class = model_managers(model, self.repository_index).get(chain[1], "")
        return "Manager" in manager_class or "QuerySet" in manager_class

    def is_plain_column_of_serialized(self, name):
        model_name = serializer_meta_model(self.class_stack[-1]) if self.class_stack else ""
        model = self.repository_index.model_for(model_name, self.file_path) if model_name else None
        return bool(model) and self.repository_index.is_plain_model_column(model, name)

    def is_loaded_everywhere(self, chain):
        """obj.<path>.all()/count()/exists() of a serializer whose every view loads the path (its own queryset, a
        helper, a base view, an access class of the model); without views, every call of the serializer with many=True
        is in a function that loads it (IssueListDetailSerializer(issues, many=True) after self.apply_annotations)."""
        if not self.class_stack:
            return False
        serializer_name = self.class_stack[-1].name
        path = "__".join(chain[1:-1])
        views = self.row_views()
        if views:
            model = serializer_meta_model(self.class_stack[-1])
            for view_file, view in views:
                names = view_loaded_names(view, self.repository_index)
                if goes_through_access_class(view, view_file):
                    names = names + sorted(access_class_loads(model))
                if "?" in names or (chain[1] in names if len(chain) == 3 else path in self.view_paths(view_file, view)):
                    continue
                return False
            return True
        chosen_by = views_choosing_serializer(serializer_name)
        if chosen_by:   # get_serializer_class() returns it: ProjectViewSet.get_queryset prefetches "tasks"
            return all(chain[1] in names or "?" in names for names in map(prefetched_relation_names, chosen_by))
        site_paths = serializer_call_site_loads(serializer_name)
        return site_paths is not None and path in site_paths

    def check_serializer_query(self, node, name, chain):
        if not is_needed("SERIALIZER_QUERY"):
            return   # it searches the project for the views of the serializer, a git process for each name
        if not self.serialized_object_name or name not in QUERYSET_METHODS or id(node) in self.fallback_query_nodes:
            return   # the query runs only when the context, prefetch or annotation has no value
        if name == "get" and node.args and is_literal_text(node.args[0]):
            return   # obj.summary.get('languages', []): dict of a JSONField, QuerySet.get takes lookups
        if self.serializes_one_object():
            return
        object_relation = bool(chain) and chain[0] == self.serialized_object_name and (
            len(chain) >= 3 or any(part.endswith("_set") for part in chain))
        if object_relation and len(chain) == 3 and chain[1] in self.admin_loaded_relations() and name == "all":
            return   # the admin queryset prefetches it
        if object_relation and name in ("all", "count", "exists") and len(chain) >= 3 and self.is_loaded_everywhere(chain):
            return   # every view (or call with many=True) prefetches it, also in a helper, a base or an access class
        if self.function_stack and self.class_stack \
                and self.function_stack[0].name in detail_only_methods(self.class_stack[-1]):
            return   # a helper called only in the branch of a detail test: one object per response
        if self.function_stack and id(node) in serializer_guarded_node_ids(self.function_stack[-1]):
            return   # a decorator argument (queryset=Tag.objects.all() is lazy), getattr(obj, "total") or ..., or a
            # method that tests the prefetch itself (has_model_field_prefetched, _prefetched_objects_cache)
        if name == "get" and object_relation and len(chain) == 3 and self.is_plain_column_of_serialized(chain[1]):
            return   # obj.limit_permissions.get(name): .get of the dict of a JSONField
        if self.function_stack and self.loop_depth == 0 and is_subquery_value(node, self.function_stack[-1]):
            return   # filter(teams__in=Team.objects.filter(...)): a subquery of the query that runs, not a query;
            # in a loop the query it belongs to runs once per step, and this line builds it
        if object_relation or "objects" in chain or self.is_custom_manager_chain(chain):
            form = "object" if object_relation else "objects" if "objects" in chain else "manager"
            proof = self.project_proof("SERIALIZER_QUERY", node, PROVEN)
            if proof == FACT:
                return   # one object per response, a relation the queryset loads, a table only administrators fill
            place = place_of_rows(self.repository_index, node, self.file_path) if form != "object" else None
            is_open = form != "object" and (proof != PROVEN or place is None)   # no prefetch can save Payment.objects.filter(order=obj): the list is the question
            if form != "object" and length_of_list(self.repository_index, node, self.file_path) != LONG:
                form, proof, is_open = "hint", PROVEN, True
            elif is_open:
                form = form_of_open_query(self.repository_index, node, self.file_path)
                proof, is_open = PROVEN, form == "hint"
            elif proof == LIKELY:
                proof = PROVEN
            form = form if proof == PROVEN else proof
            # a list that is only guessed stays a guess: a table that grows does not show that this serializer answers for many of its rows
            if not is_open and is_form_off("SERIALIZER_QUERY", form) and is_row_of_long_table(self.repository_index, node, self.file_path):
                form = LONG_TABLE
            self.add(CHECK, node, "SERIALIZER_QUERY",
                     "query {} in a method called for every row (serializer method, to_representation, admin "
                     "column): one query for every object of a list or a page.{}".format(
                         ".".join(chain), " Not proven: that a list of many rows is answered with this serializer and the method always asks."
                         if is_open else " The list: {}.".format(place) if place else ""),
                     "prefetch_related/annotate in the view's (or the admin's get_queryset) queryset and read the "
                     "prefetched value here", sub_rule=sub_rule_of("SERIALIZER_QUERY", form))

    def count_value_used(self, count_call, counted_in=None):
        """instances[instances.count() - 1] in the same function: the number of rows is needed anyway, so exists()
        would add a query, not save one. counted_in: the assignment of the asked count itself, it is no other use."""
        if not (self.function_stack and isinstance(count_call.func, ast.Attribute)):
            return False
        receiver = ast.dump(count_call.func.value)
        for item in ast.walk(self.function_stack[-1]):
            if item is counted_in:
                continue
            operands = [item.left, item.right] if isinstance(item, ast.BinOp) else (
                [item.value] if isinstance(item, (ast.Assign, ast.Return)) else (
                    list(item.args) + [keyword.value for keyword in item.keywords] if isinstance(item, ast.Call)
                    and called_name(item) != "bool" else []))   # log("deleting %s rows", rows.count()): the number is printed
            if any(isinstance(operand, ast.Call) and called_name(operand) in ROW_COUNTS
                   and isinstance(operand.func, ast.Attribute) and ast.dump(operand.func.value) == receiver
                   for operand in operands):
                return True
            if isinstance(item, ast.Compare) and self.counts_more_than_presence(item, receiver):
                return True   # count() == 0: none; count() > 1: several: the number tells three cases apart
            if isinstance(item, ast.Subscript) and ast.dump(item.value) == receiver:
                return True   # rows.count() > 0 and rows[0]: the row is read anyway, first() answers both
            rows = item.iter if isinstance(item, (ast.For, ast.comprehension)) else (
                item.args[0] if isinstance(item, ast.Call) and called_name(item) in ROW_LIST_CALLS and item.args else None)
            if isinstance(rows, ast.Subscript):   # for row in rows.all()[:100]
                rows = rows.value
            if isinstance(rows, ast.Call) and called_name(rows) == "all" and isinstance(rows.func, ast.Attribute):
                rows = rows.func.value
            if rows is not None and ast.dump(rows) == receiver:
                return True   # if row.items.count(): ... for item in row.items.all(): the rows are loaded anyway
        return False

    @staticmethod
    def counts_more_than_presence(compare, receiver):
        """receiver.count() compared with a number in a way that is not a presence test (count() > 1, == 2)."""
        sides = [compare.left] + list(compare.comparators)
        for index, operator in enumerate(compare.ops):
            for count_side, number_side, is_left in ((sides[index], sides[index + 1], True),
                                                     (sides[index + 1], sides[index], False)):
                if isinstance(count_side, ast.Call) and called_name(count_side) in ROW_COUNTS \
                        and isinstance(count_side.func, ast.Attribute) and ast.dump(count_side.func.value) == receiver \
                        and isinstance(number_side, ast.Constant) and isinstance(number_side.value, int) \
                        and (type(operator), number_side.value, is_left) not in PRESENCE_COMPARISONS:
                    return True
        return False

    def is_count_answered(self, node, assignment):
        """The function needs the number in another place ({"total": rows.count()}), or it reads a row of the same rows:
        row = rows.first() answers "is there one" too."""
        if self.count_value_used(node, counted_in=assignment):
            return True
        function, receiver = self.function_stack[-1], ast.dump(node.func.value)
        same = [item for item in ast.walk(function) if isinstance(item, ast.Call) and isinstance(item.func, ast.Attribute)
                and item is not node and ast.dump(item.func.value) == receiver]
        compared = {id(side) for item in ast.walk(function) if isinstance(item, ast.Compare) for side in [item.left, *item.comparators]}
        return any(item.func.attr in ("first", "last", "get", "earliest", "latest") or item.func.attr in ROW_COUNTS
                   and id(item) not in compared | truth_tested_ids(function) for item in same)

    def is_row_count(self, node):
        """orders.count(): the names of this file say queryset, or the project model does; prefetched rows need no query."""
        answer = counts_rows(self.repository_index, node, self.file_path)
        return self.is_queryset_expression(node) if answer is None else answer

    def report_count(self, place, count, message, form):
        """The finding for a count that is only asked for zero, unless it costs what exists() costs: a handful of rows, a command."""
        proof = self.project_proof("COUNT_FOR_EXISTS", count, PROVEN)
        if proof == FACT:
            return
        self.add(CHECK, place, "COUNT_FOR_EXISTS", message, "use .exists() when only presence matters", sub_rule=sub_rule_of("COUNT_FOR_EXISTS", form if proof == PROVEN else proof))

    def check_count_as_test(self, node):
        """COUNT_FOR_EXISTS without a comparison at the call: if rows.count(): ..., not rows.count(), bool(rows.count()),
        and number = rows.count() when the function only asks whether the number is zero."""
        if not self.function_stack or node.args or finds_one_row_at_most(node):
            return
        function = self.function_stack[-1]
        assignment = next((item for item in ast.walk(function) if isinstance(item, (ast.Assign, ast.AnnAssign)) and inner_value(item.value) is node), None)
        targets = [] if assignment is None else assignment.targets if isinstance(assignment, ast.Assign) else [assignment.target]
        if id(node) in truth_tested_ids(function):
            named = next((item for item in ast.walk(function) if isinstance(item, ast.NamedExpr) and inner_value(item) is node), None)
            if (named is None or is_only_asked_for_zero(function, named.target.id, is_asked=True)) \
                    and not self.is_count_answered(node, None) and self.is_row_count(node):
                self.report_count(node, node, ".count() is only asked whether it is zero.", "truth")
        elif len(targets) == 1 and isinstance(targets[0], ast.Name) and is_only_asked_for_zero(function, targets[0].id) \
                and not self.is_count_answered(node, assignment) and self.is_row_count(node):
            self.report_count(node, node, "the count in {} is only asked whether it is zero.".format(targets[0].id), "variable")

    def visit_Compare(self, node):
        left_value = node.left
        for operator, right_value in zip(node.ops, node.comparators):
            for count_side, number_side, is_left in ((left_value, right_value, True), (right_value, left_value, False)):
                call = inner_value(count_side)
                if (isinstance(call, ast.Call) and called_name(call) in ROW_COUNTS and not call.args and not call.keywords
                        and isinstance(number_side, ast.Constant) and number_side.value in (0, 1)
                        and (type(operator), number_side.value, is_left) in PRESENCE_COMPARISONS
                        and not (isinstance(count_side, ast.NamedExpr) and self.function_stack
                                 and not is_only_asked_for_zero(self.function_stack[-1], count_side.target.id, is_asked=True))
                        and not self.count_value_used(call) and not finds_one_row_at_most(call) and self.is_row_count(call)):
                    self.report_count(node, call, ".count() compared with {}.".format(number_side.value), "compared")
            left_value = right_value
        self.generic_visit(node)


ROW_COUNTS = ("count", "acount")


def inner_value(node):
    """rows.count() of (number := rows.count()) and of await rows.acount()."""
    while isinstance(node, (ast.NamedExpr, ast.Await)):
        node = node.value
    return node


# (operator, number, count on the left) that only ask "is there a row": count() > 0, count() >= 1, 0 == count();
# count() > 1 or count() == 1 ask how many
PRESENCE_COMPARISONS = {(ast.Gt, 0, True), (ast.GtE, 1, True), (ast.Eq, 0, True), (ast.NotEq, 0, True),
                        (ast.LtE, 0, True), (ast.Lt, 1, True), (ast.Lt, 0, False), (ast.LtE, 1, False),
                        (ast.Eq, 0, False), (ast.NotEq, 0, False), (ast.GtE, 0, False), (ast.Gt, 1, False)}


def finds_one_row_at_most(count_call):
    """filter(pk=pk).count(): at most one row, nothing to save."""
    return any(keyword.arg in ("pk", "id", "pk__exact", "id__exact") for call in chain_parts(count_call)
               if isinstance(call, ast.Call) and called_name(call) != "exclude" for keyword in call.keywords)


@holds_nodes
@functools.lru_cache(maxsize=64)
def truth_tested_ids(function_node):
    """Ids of the expressions of a function that are only asked whether they are true: the test of if, while, assert, of
    a conditional expression and of a comprehension, the operand of not, bool(x), and the parts of and/or in such a place."""
    pending = []
    for node in ast.walk(function_node):
        if isinstance(node, (ast.If, ast.While, ast.IfExp, ast.Assert)):
            pending.append(node.test)
        elif isinstance(node, ast.comprehension):
            pending.extend(node.ifs)
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            pending.append(node.operand)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "bool" and len(node.args) == 1:
            pending.append(node.args[0])
    found = set()
    while pending:
        node = pending.pop()
        if isinstance(node, ast.BoolOp):
            pending.extend(node.values)
        else:
            found.add(id(node))
            if isinstance(node, (ast.Await, ast.NamedExpr)):   # if await rows.acount(), if number := rows.count()
                pending.append(node.value)
    return frozenset(found)


def is_only_asked_for_zero(function_node, name, is_asked=False):
    """The name gets one value in the function and every read of it is a test: if number, number > 0, number == 0.
    is_asked: the place that gives the value asks too, (number := rows.count()) == 0."""
    nodes = list(ast.walk(function_node))
    uses = [node for node in nodes if isinstance(node, ast.Name) and node.id == name]
    reads = {id(node) for node in uses if isinstance(node.ctx, ast.Load)}
    if len(uses) != len(reads) + 1 or not (reads or is_asked) or any(
            isinstance(node, (ast.Global, ast.Nonlocal)) and name in node.names for node in nodes):
        return False
    compared = {id(side) for node in nodes if isinstance(node, ast.Compare) and len(node.ops) == 1
                for side, other, is_left in ((node.left, node.comparators[0], True), (node.comparators[0], node.left, False))
                if isinstance(other, ast.Constant) and (type(node.ops[0]), other.value, is_left) in PRESENCE_COMPARISONS}
    return reads <= compared | truth_tested_ids(function_node)


def is_subquery_value(call_node, function_node):
    """The queryset is the value of a lookup__in= keyword, directly or through a name used only so
    (qs = Team.objects.filter(...); ObjectRole.objects.filter(teams__in=qs)): Django runs it as a subquery."""
    target = ""
    for node in own_nodes(function_node):
        if isinstance(node, ast.keyword) and node.value is call_node:
            return bool(node.arg) and node.arg.endswith("__in")
        if isinstance(node, ast.Assign) and node.value is call_node and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name):
            target = node.targets[0].id
    if not target:
        return False
    in_values = {id(node.value) for node in own_nodes(function_node)
                 if isinstance(node, ast.keyword) and node.arg and node.arg.endswith("__in")}
    uses = [node for node in own_nodes(function_node) if isinstance(node, ast.Name) and node.id == target
            and isinstance(node.ctx, ast.Load)]
    return bool(uses) and all(id(use) in in_values for use in uses)


PYTHON_AGGREGATE_CALLS = {"sum", "max", "min", "Counter", "mean", "fmean", "median", "mode", "stdev", "pstdev"}
GROUPED_IN_DATABASE = {"annotate", "aggregate"}
ACCUMULATOR_SAFE_CALLS = {"max", "min", "abs", "int", "float", "Decimal", "round", "len", "bool"}


def rows_of_values(argument):
    """The rows the values come from: rows of sum(row.total for row in rows)."""
    while isinstance(argument, (ast.ListComp, ast.GeneratorExp, ast.SetComp, ast.DictComp)):
        argument = argument.generators[0].iter
    return argument


def form_of_total(form, proof, repository_index, node, rows, file):
    """(form, proof) of a total worked out in Python: a form that is off gets the name of the long tables when the rows are one."""
    if is_form_off("AGGREGATE_IN_PYTHON", form) and is_long_total(repository_index, node, rows, file):
        return LONG_TABLE, PROVEN
    return form, proof


def check_python_aggregates(file_path, syntax_tree, changed_lines, repository_index, findings):
    """AGGREGATE_IN_PYTHON: rows of a query are loaded to compute a sum, a count, a maximum or a mean in Python."""
    if ONE_OFF_SCRIPT_PATH_PATTERN.search(file_path) or MANAGEMENT_COMMAND_PATH_PATTERN.search(file_path):
        return   # a script or a management command run by hand (an upgrade check, a listing): speed per row does not matter
    if TEST_OR_FIXTURE_PATH_PATTERN.search(file_path):
        return   # tests and fixtures load a few rows
    module_functions = {}
    for item in ast.walk(syntax_tree):
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            module_functions.setdefault(item.name, []).append(item)
    for qualified_name, function_node in changed_functions(syntax_tree, changed_lines):
        rows, sources = set(), {}
        row_source = RowSource(function_node, None, module_functions, repository_index)

        def is_rows(node):
            if isinstance(node, ast.Call) and called_name(node) in ("list", "tuple", "set", "sorted") and node.args:
                return is_rows(node.args[0])
            if isinstance(node, (ast.ListComp, ast.GeneratorExp, ast.SetComp, ast.DictComp)):
                return is_rows(node.generators[0].iter)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("values",) \
                    and isinstance(node.func.value, ast.Name) and node.func.value.id in rows and not node.args:
                return True   # counts.values() of a dict built from rows
            chain = attribute_chain(node)
            if GROUPED_IN_DATABASE.intersection(chain):
                return False
            if chain and chain[0] in rows:
                return True
            return len(chain) >= 3 and chain[1] == "objects" and bool(repository_index.model_for(chain[0])) \
                and chain[-1] not in ("get", "first", "last", "count", "exists", "create", "update", "delete")

        for node in sorted((item for item in own_nodes(function_node) if isinstance(item, ast.Assign)),
                           key=lambda item: item.lineno):
            if len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) and is_rows(node.value):
                rows.add(node.targets[0].id)
                source = node.value
                while isinstance(source, ast.Call) and called_name(source) in ("list", "tuple", "set", "sorted") and source.args:
                    source = source.args[0]
                while isinstance(source, (ast.ListComp, ast.GeneratorExp, ast.SetComp, ast.DictComp)):
                    source = source.generators[0].iter
                source_name = (attribute_chain(source) or [""])[0]
                if source_name in rows and source_name != node.targets[0].id:
                    sources[node.targets[0].id] = source_name
        parent_by_node = {child: parent for parent in ast.walk(function_node) for child in ast.iter_child_nodes(parent)}

        def only_aggregated(argument):
            """The rows are used for aggregates (and if/len checks) only: loading them is not needed otherwise."""
            root = argument
            while isinstance(root, (ast.ListComp, ast.GeneratorExp, ast.SetComp, ast.DictComp)):
                root = root.generators[0].iter
            root_name = (attribute_chain(root) or [""])[0]
            if root_name not in rows:
                return True
            if root_name in sources and not only_aggregated(ast.Name(id=sources[root_name], ctx=ast.Load())):
                return False   # the rows it is made from are used for something else
            for use in ast.walk(function_node):
                if not (isinstance(use, ast.Name) and use.id == root_name and isinstance(use.ctx, ast.Load)):
                    continue
                parent, allowed = parent_by_node.get(use), False
                while parent is not None and parent is not function_node:
                    if isinstance(parent, ast.Call) and called_name(parent) in PYTHON_AGGREGATE_CALLS | {"len", "set", "bool"}:
                        allowed = True
                    if isinstance(parent, (ast.If, ast.IfExp, ast.While, ast.BoolOp, ast.UnaryOp)) or (
                            isinstance(parent, ast.Assign) and any(isinstance(target, ast.Name) and target.id in rows
                                                                   for target in parent.targets)):
                        allowed = True
                    if allowed or isinstance(parent, ast.stmt):
                        break
                    parent = parent_by_node.get(parent)
                if not allowed:
                    return False
            return True

        def proof_of_values(argument):
            """The proof of this file, then of the project model for the rows the values come from."""
            proof = row_source.proof(argument, [])
            return proof if proof == FACT else proof_of("AGGREGATE_IN_PYTHON", repository_index, rows_of_values(argument), file_path, proof)

        reported = False
        for node in own_nodes(function_node):
            if not (isinstance(node, ast.Call) and node.lineno in changed_lines and node.args):
                continue
            name = called_name(node)
            argument = node.args[0]
            if name == "len" and isinstance(argument, ast.Call) and called_name(argument) == "set" and argument.args:
                argument, name = argument.args[0], "len(set())"
            if name in PYTHON_AGGREGATE_CALLS | {"len(set())"} and is_rows(argument) and only_aggregated(argument) \
                    and not is_scalar_comparison(node) and (proof := proof_of_values(argument)) != FACT:
                form, proof = form_of_total(name if proof == PROVEN else proof, proof, repository_index, node, rows_of_values(argument), file_path)
                findings.add(CHECK, file_path, node.lineno, "AGGREGATE_IN_PYTHON",
                             with_open_condition(
                                 "AGGREGATE_IN_PYTHON", proof,
                                 "{}: {} over the rows of a query: every row is loaded into Python to compute one value."
                                 .format(qualified_name, name)),
                             "compute it in the database: aggregate(Sum/Max/Min/Avg/Count(..., distinct=True)) or "
                             "values(...).annotate(Count(...))",
                             sub_rule=sub_rule_of("AGGREGATE_IN_PYTHON", form))
                reported = True
                break
        if reported:
            continue
        for node in own_nodes(function_node):
            if not (isinstance(node, (ast.For, ast.AsyncFor)) and node.lineno in changed_lines and is_rows(node.iter)):
                continue
            accumulators = [item for item in ast.walk(node) if isinstance(item, ast.AugAssign)
                            and isinstance(item.target, ast.Name) and isinstance(item.op, (ast.Add, ast.Sub))
                            and not any(isinstance(part, (ast.JoinedStr, ast.List, ast.Tuple, ast.ListComp))
                                        for part in ast.walk(item.value))
                            and not is_literal_text(item.value)
                            and not is_sequence_accumulator(function_node, item.target.id)]
            other_calls = [item for item in ast.walk(node) if isinstance(item, ast.Call)
                           and called_name(item) not in ACCUMULATOR_SAFE_CALLS]
            if accumulators and not other_calls and (proof := proof_of_values(node.iter)) != FACT:
                form, proof = form_of_total("accumulator" if proof == PROVEN else proof, proof, repository_index, node, node.iter, file_path)
                findings.add(CHECK, file_path, accumulators[0].lineno, "AGGREGATE_IN_PYTHON",
                             with_open_condition(
                                 "AGGREGATE_IN_PYTHON", proof,
                                 "{}: the loop over the rows of a query sums or counts in Python ({}): every row is "
                                 "loaded to compute totals.".format(qualified_name, accumulators[0].target.id)),
                             "aggregate(Sum(...), Max(...), Count(...)) in one query",
                             sub_rule=sub_rule_of("AGGREGATE_IN_PYTHON", form))
                break


LOOPBACK_URL_PATTERN = re.compile(r"^[a-z]+://(?:localhost|127\.0\.0\.1|\[::1\])(?:[:/]|$)", re.IGNORECASE)


def is_loopback_url(arguments):
    """urlopen("http://127.0.0.1:8000/status"): a written URL of a service on this same machine (an agent next to the
    process), not a remote server that can hang on the network."""
    if not arguments:
        return False
    url = arguments[0]
    if isinstance(url, ast.JoinedStr) and url.values and is_literal_text(url.values[0]):
        url = url.values[0]
    return is_literal_text(url) and bool(LOOPBACK_URL_PATTERN.match(url.value))


def is_field_change_test(test):
    """self.image != previous.image (also inside and/or): one field of the object compared with its saved copy."""
    for item in ast.walk(test):
        if isinstance(item, ast.Compare) and len(item.ops) == 1 and isinstance(item.ops[0], (ast.NotEq, ast.IsNot)):
            left, right = item.left, item.comparators[0]
            if isinstance(left, ast.Attribute) and isinstance(right, ast.Attribute) and left.attr == right.attr \
                    and isinstance(left.value, ast.Name) and isinstance(right.value, ast.Name) \
                    and left.value.id != right.value.id and "self" in (left.value.id, right.value.id):
                return True
    return False


def runs_on_field_change(function_node, node):
    """The call is inside an if of save() that runs only when a field of the object changed against the saved row."""
    if function_node.name != "save":
        return False
    parents = build_parent_map(function_node)
    ancestor = parents.get(node)
    while ancestor is not None and ancestor is not function_node:
        if isinstance(ancestor, ast.If) and is_field_change_test(ancestor.test):
            return True
        ancestor = parents.get(ancestor)
    return False


ROW_WRITE_CALL_NAMES = {"save", "asave", "create", "acreate", "bulk_create", "bulk_update", "update", "aupdate",
                        "delete", "adelete", "get_or_create", "update_or_create", "add", "remove", "clear", "set"}


def claims_locked_rows_first(block, call_node):
    """for s in Export.objects.filter(due).select_for_update(skip_locked=True): export.delay(s.pk); s.save(...): the
    block locks rows that exist and queues a task for each before it writes anything. The task reads rows that were
    committed before; the lock only keeps two schedulers from queueing the same row."""
    before = [node for node in ast.walk(block) if isinstance(node, ast.Call)
              and getattr(node, "lineno", 0) < call_node.lineno and node is not call_node]
    locked_names = {target.id for node in ast.walk(block) if isinstance(node, ast.Assign)
                    and "select_for_update" in attribute_chain(node.value)
                    for target in node.targets if isinstance(target, ast.Name)}
    for node in ast.walk(block):   # s.save(update_fields=[...]) of a locked row is the claim itself
        if isinstance(node, (ast.For, ast.AsyncFor)) and ("select_for_update" in attribute_chain(node.iter) or (
                attribute_chain(node.iter)[:1] or [""])[0] in locked_names):
            locked_names.update(item.id for item in ast.walk(node.target) if isinstance(item, ast.Name))
    return any(called_name(node) == "select_for_update" for node in before) and not any(
        called_name(node) in ROW_WRITE_CALL_NAMES and (attribute_chain(node.func)[:1] or [""])[0] not in locked_names
        for node in before)
