"""Threads, shared state and async code."""
import collections
import re

from raccode.core import BLOCKING, CHECK
from raccode.syntax import (
    ast, attribute_chain, build_parent_map, called_name, class_base_names, enclosing_node, is_true_constant,
    keyword_value, node_line_range, node_source, own_nodes, parameter_names, subscript_index,
)
from raccode.shapes import body_without_docstring
from raccode.index import parsed_repository_file
from raccode.facts import (
    MUTATING_METHODS, VIEW_DECORATOR_NAMES, direct_outside_call, enclosing_function_and_class, imported_from,
    inside_loop, is_broad_handler, is_entry_point_handler, is_logging_call, is_none_constant,
    module_file,
)

DEVELOPER_TASK_MODULES = {"invoke", "fabric", "fabric2"}


def is_developer_task(function_node, syntax_tree):
    """@task of invoke or fabric (from invoke import task, @invoke.task): a command a developer runs from a terminal
    (invoke debug, fab deploy), not a worker. Celery @task / @shared_task / @app.task are not imported from these."""
    if function_node is None:
        return False
    imports = imported_from(syntax_tree)
    task_names = {name for name, (module, imported) in imports.items()
                  if module.split(".")[0] in DEVELOPER_TASK_MODULES and imported == "task"}
    # def task(function=None, **kwargs): ... invoke_task(**kwargs)(function): a wrapper of the file around invoke's task
    task_names.update(node.name for node in syntax_tree.body if isinstance(node, ast.FunctionDef) and any(
        isinstance(item, ast.Call) and attribute_chain(item.func)[:1] and attribute_chain(item.func)[0] in task_names
        for item in ast.walk(node)))
    for decorator in function_node.decorator_list:
        chain = attribute_chain(decorator.func if isinstance(decorator, ast.Call) else decorator)
        if len(chain) == 1 and chain[0] in task_names:
            return True
        if len(chain) == 2 and chain[0] in DEVELOPER_TASK_MODULES and chain[1] == "task":
            return True
    return False


def sends_to_loop_group(call_node, parents):
    """async_to_sync(channel_layer.group_send)(group, ...) for group in groups: one send per channel group of the
    loop; the channel layer has no send to several groups."""
    wrapped = call_node.func.args[0] if call_node.func.args else None
    if wrapped is None or (attribute_chain(wrapped) or [""])[-1] != "group_send" or not call_node.args:
        return False
    current = parents.get(call_node)
    while current is not None and not isinstance(current, (ast.For, ast.AsyncFor, ast.FunctionDef, ast.AsyncFunctionDef)):
        current = parents.get(current)
    if not isinstance(current, (ast.For, ast.AsyncFor)):
        return False
    targets = {item.id for item in ast.walk(current.target) if isinstance(item, ast.Name)}
    return isinstance(call_node.args[0], ast.Name) and call_node.args[0].id in targets


SYNC_ORM_TERMINALS = {"get", "first", "last", "count", "exists", "create", "update", "delete", "get_or_create",
                      "update_or_create", "bulk_create", "bulk_update", "aggregate", "in_bulk", "earliest", "latest"}
CPU_HEAVY_CALLS = {"pbkdf2_hmac", "scrypt", "hashpw", "make_password", "check_password"}   # gensalt() only draws random bytes
THREAD_HANDOFF_CALLS = {"sync_to_async", "to_thread", "run_in_executor", "database_sync_to_async"}


INSTANCE_SAVE_CALLS = {"save", "asave", "bulk_create", "abulk_create", "bulk_update", "abulk_update"}
STORE_CALLS = {"set", "aset", "set_many", "aset_many", "setex", "hset", "update_or_create", "aupdate_or_create",
               "create", "acreate", "update", "aupdate"}   # through a cache, redis or Model.objects only
STORE_RECEIVERS = {"cache", "caches", "redis", "objects", "client", "r"}


def saves_after(function_node, line_number):
    """The function saves something after this line (a model save, a bulk write, cache.set, Model.objects.create):
    results gathered above end up stored. dict.update() and set.add() are not a save."""
    for node in own_nodes(function_node):
        if not (isinstance(node, ast.Call) and node.lineno > line_number):
            continue
        name = called_name(node)
        receiver = attribute_chain(node.func)[:-1] if isinstance(node.func, ast.Attribute) else []
        if name in INSTANCE_SAVE_CALLS or name in STORE_CALLS and STORE_RECEIVERS.intersection(receiver):
            return True
    return False


def handles_each_failure(gather_call, syntax_tree):
    """Every coroutine given to gather is a call of a function of this file whose body is one try/except: each
    failure is handled inside, one failed call cannot drop the others."""
    functions = {node.name: node for node in ast.walk(syntax_tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    called = [called_name(node) for argument in gather_call.args for node in ast.walk(argument)
              if isinstance(node, ast.Call) and called_name(node) in functions]
    return bool(called) and all(any(isinstance(statement, ast.Try) and statement.handlers
                                    for statement in body_without_docstring(functions[name])) for name in called)


def module_level_statements(module_node):
    """Statements of the module body, including those under if/try/with at module level (not inside def or class)."""
    pending = list(module_node.body)
    while pending:
        statement = pending.pop(0)
        yield statement
        if isinstance(statement, (ast.If, ast.Try, ast.With)) or type(statement).__name__ == "TryStar":
            for field in ("body", "orelse", "finalbody"):
                pending.extend(getattr(statement, field, []))
            for handler in getattr(statement, "handlers", []):
                pending.extend(handler.body)


def class_method_named(class_node, name, classes_by_name, seen=None):
    """The method name of a class of this file, looked up in its bases of this file too; None when not found."""
    seen = seen if seen is not None else set()
    if class_node is None or id(class_node) in seen:
        return None
    seen.add(id(class_node))
    for statement in class_node.body:
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and statement.name == name:
            return statement
    for base in class_node.bases:
        base_name = (attribute_chain(base) or [""])[-1]
        found = class_method_named(classes_by_name.get(base_name), name, classes_by_name, seen)
        if found is not None:
            return found
    return None


def is_own_async_callee(call_node, parents, syntax_tree):
    """The call names an async def of this file by its binding, not by its bare name: f() is the module function f
    (or a function nested in the caller) unless an import or assignment rebinds f; self.f()/cls.f() is the method f
    of the enclosing class or its bases in this file. self.thread.start(), writer.close(), a sync f imported from
    another module or a sync method of the class with the name of an async one are not."""
    if isinstance(call_node.func, ast.Name):
        name = call_node.func.id
        scope = parents.get(call_node)
        while scope is not None:
            if isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Module)):
                for statement in (module_level_statements(scope) if isinstance(scope, ast.Module) else own_nodes(scope)):
                    if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and statement.name == name:
                        return isinstance(statement, ast.AsyncFunctionDef)
                    if isinstance(statement, (ast.Import, ast.ImportFrom)) and any(
                            (alias.asname or alias.name.split(".")[0]) == name for alias in statement.names):
                        return False
                    if isinstance(statement, ast.Assign) and any(
                            isinstance(target, ast.Name) and target.id == name for target in statement.targets):
                        return False
            scope = parents.get(scope)
        return False
    chain = attribute_chain(call_node.func)
    if len(chain) != 2 or chain[0] not in ("self", "cls"):
        return False
    class_node = enclosing_node(call_node, parents, ast.ClassDef)
    classes_by_name = getattr(syntax_tree, "_review_classes_by_name", None)
    if classes_by_name is None:
        classes_by_name = {node.name: node for node in ast.walk(syntax_tree) if isinstance(node, ast.ClassDef)}
        syntax_tree._review_classes_by_name = classes_by_name
    return isinstance(class_method_named(class_node, chain[1], classes_by_name), ast.AsyncFunctionDef)


def is_light_namesake(call_node, imports):
    """check_password(user, text) of the project that compares two texts: the name means a function whose body calls no heavy hash."""
    chain = attribute_chain(call_node.func)
    if len(chain) != 1 or chain[0] not in imports:
        return False
    module, name = imports[chain[0]]
    file_path = module_file(module)
    tree = parsed_repository_file(file_path) if file_path else None
    own = [node for node in (tree.body if tree is not None else []) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name]
    return bool(own) and not any(isinstance(item, ast.Call) and called_name(item) in HASHES | CPU_HEAVY_CALLS | {name} for item in ast.walk(own[-1]))


HASHES = {"checkpw", "verify", "hash", "encode", "verify_password", "hash_password"}


def check_async_code(file_path, syntax_tree, changed_lines, findings):
    """BLOCKING_IN_ASYNC: a sync ORM call or a CPU-heavy hash inside async def, not handed to a thread;
    ASYNC_MISUSE: an async function of this file called without await, async_to_sync in a loop; gather without
    return_exceptions whose results the function then saves (CHECK: one failure throws the other results away; a
    gather that is all-or-nothing on purpose, with nothing saved after it, is left to the reviewer)."""
    parents, imports = build_parent_map(syntax_tree), imported_from(syntax_tree)
    for function_node in [node for node in ast.walk(syntax_tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]:
        is_async = isinstance(function_node, ast.AsyncFunctionDef)
        handed = {id(item) for call in own_nodes(function_node) if isinstance(call, ast.Call)
                  and called_name(call) in THREAD_HANDOFF_CALLS for item in ast.walk(call)}
        orm_objects = {target.id for item in own_nodes(function_node) if isinstance(item, ast.Assign)
                       and "objects" in attribute_chain(item.value.value if isinstance(item.value, ast.Await) else item.value)
                       for target in item.targets if isinstance(target, ast.Name)}   # rows this function loaded
        for node in own_nodes(function_node):
            if not isinstance(node, ast.Call) or node.lineno not in changed_lines or id(node) in handed:
                continue
            name = called_name(node)
            chain = attribute_chain(node.func)
            awaited = isinstance(parents.get(node), ast.Await)
            if is_async and not awaited and (
                    "objects" in chain[1:] and name in SYNC_ORM_TERMINALS or name in ("save", "delete", "refresh_from_db")
                    and len(chain) == 2 and chain[0] in orm_objects):
                findings.add(BLOCKING, file_path, node.lineno, "BLOCKING_IN_ASYNC",
                             "sync ORM call {} inside async def: Django raises SynchronousOnlyOperation, or (allowed) "
                             "the query blocks the event loop for every connection.".format(".".join(chain)),
                             "use the async API (aget, acreate, asave, acount) or sync_to_async", sub_rule="sync-orm-call")
            elif is_async and name in CPU_HEAVY_CALLS and not awaited and not is_light_namesake(node, imports):
                findings.add(BLOCKING, file_path, node.lineno, "BLOCKING_IN_ASYNC",
                             "{} inside async def runs on the event loop thread: while it hashes, no other request or "
                             "connection is served.".format(name),
                             "run it in a thread: await asyncio.to_thread({}, ...)".format(name), sub_rule="cpu-heavy-hash")
            elif is_async and isinstance(parents.get(node), ast.Expr) and is_own_async_callee(node, parents, syntax_tree):
                findings.add(BLOCKING, file_path, node.lineno, "ASYNC_MISUSE",
                             "{}() is async and called without await: it only creates a coroutine that never runs.".format(
                                 name), "await it, or schedule it with asyncio.create_task and keep the task",
                             sub_rule="coroutine-not-awaited")
            elif name == "gather" and not is_true_constant(keyword_value(node, "return_exceptions")) \
                    and saves_after(function_node, node.lineno) and not handles_each_failure(node, syntax_tree):
                findings.add(CHECK, file_path, node.lineno, "ASYNC_MISUSE",
                             "gather() without return_exceptions, and the results are saved below: one failed call "
                             "raises out of the function, the results of the others are thrown away and not saved.",
                             "if the other results must be kept: gather(..., return_exceptions=True) and skip (log) "
                             "the exceptions before saving", sub_rule="gather-drops-results")
            elif isinstance(node.func, ast.Call) and called_name(node.func) == "async_to_sync" and inside_loop(node, parents) \
                    and not sends_to_loop_group(node, parents):
                findings.add(CHECK, file_path, node.lineno, "ASYNC_MISUSE",
                             "async_to_sync(...) is called for every item of the loop: each call starts an event loop "
                             "and a connection.",
                             "collect the work and run it once (one async function with asyncio.gather), or batch it",
                             sub_rule="async-to-sync-loop")


THREAD_START_CALLS = {"Thread", "submit", "map", "apply_async", "run_in_executor", "start_new_thread"}


def module_mutables(syntax_tree):
    """Module names bound to a mutable value (dict, list, set, a counter number) and class attributes of this file."""
    names = set()
    for statement in syntax_tree.body:
        if isinstance(statement, ast.Assign):
            value = statement.value
            if isinstance(value, (ast.Dict, ast.List, ast.Set, ast.Constant)) or isinstance(value, ast.Call) and called_name(
                    value) in ("dict", "list", "set", "defaultdict", "Counter", "deque", "OrderedDict"):
                names |= {target.id for target in statement.targets if isinstance(target, ast.Name) and not target.id.isupper()}
    return names


def shared_writes(function_node, mutables, class_names):
    """(line, name) of writes to shared state in the function: module mutables, global names, Class.attr / cls.attr."""
    declared_global = {name for node in own_nodes(function_node) if isinstance(node, ast.Global) for name in node.names}
    writes = []
    for node in own_nodes(function_node):
        if isinstance(node, (ast.Assign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                root = target.value if isinstance(target, ast.Subscript) else target
                if isinstance(target, ast.Subscript) and isinstance(root, ast.Name) and root.id in mutables:
                    writes.append((node.lineno, root.id))
                elif isinstance(target, ast.Name) and target.id in declared_global:
                    writes.append((node.lineno, target.id))
                elif isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and (
                        target.value.id in class_names or target.value.id == "cls"):
                    writes.append((node.lineno, target.value.id + "." + target.attr))
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in MUTATING_METHODS \
                and isinstance(node.func.value, ast.Name) and node.func.value.id in mutables:
            writes.append((node.lineno, node.func.value.id))
    return writes


def under_lock(node, parents):
    current = parents.get(node)
    while current is not None and not isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
        if isinstance(current, (ast.With, ast.AsyncWith)) and any(re.search(r"(?i)lock|mutex|semaphore|condition|(^|[._'])cond\b", node_source(
                item.context_expr)) for item in current.items):
            return True
        current = parents.get(current)
    return False


THREAD_EXECUTOR_CLASSES = {"ThreadPoolExecutor", "ThreadPool"}   # workers share the memory of the process
FUTURE_EXECUTOR_CLASSES = {"ThreadPoolExecutor", "ProcessPoolExecutor"}   # concurrent.futures: map() is lazy
EXECUTOR_NAME_PATTERN = re.compile(r"(?i)pool|executor")
QUEUE_NAME_PATTERN = re.compile(r"(?i)queue$|^q$|_q$")
EAGER_POOL_MODULES = {"multiprocessing", "gevent", "eventlet", "billiard"}   # their Pool.map() returns a list
REPEATING_NODES = (ast.For, ast.AsyncFor, ast.While, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


def reference_key(node):
    """'pool' or 'self._pool' for a name or an attribute of names, without the load/store context (Python 3.8 has
    no ast.unparse, and the dump keeps the context); '' for anything else."""
    names = []
    while isinstance(node, ast.Attribute):
        names.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return ""
    names.append(node.id)
    return ".".join(reversed(names))


def constructor_bindings(nodes, aliases=None):
    """{reference key: names of the called constructors} for pool = X(...), self._pool: X = X(...), with X() as pool;
    aliases: {local name: imported name} (from concurrent.futures import ThreadPoolExecutor as TPE)."""
    bindings = collections.defaultdict(set)
    for node in nodes:
        pairs = []
        if isinstance(node, ast.Assign):
            pairs = [(target, node.value) for target in node.targets]
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            pairs = [(node.target, node.value)]
        elif isinstance(node, ast.withitem) and node.optional_vars is not None:
            pairs = [(node.optional_vars, node.context_expr)]
        for target, value in pairs:
            if reference_key(target) and not is_none_constant(value):   # self._pool = None after shutdown
                name = constructor_name(value)
                base, slash, workers = name.partition("/")
                bindings[reference_key(target)].add((aliases or {}).get(base, base) + slash + workers)
    return bindings


def constructor_name(value):
    """ThreadPoolExecutor for ThreadPoolExecutor(8), 'ThreadPoolExecutor/1' for a pool of one worker (its tasks run one
    after another), '' for anything but a call."""
    if not isinstance(value, ast.Call):
        return ""
    workers = keyword_value(value, "max_workers") or keyword_value(value, "processes") or (
        value.args[0] if value.args else None)
    single = isinstance(workers, ast.Constant) and workers.value == 1
    return called_name(value) + ("/1" if single else "")


class ExecutorScopes:
    """What a receiver (pool, self._pool) of a call is bound to: the innermost function that binds the name, else the
    module; self.x in the class of the call. A name bound to anything else in that scope is not an executor."""

    def __init__(self, syntax_tree, parents):
        self.syntax_tree, self.parents, self.bindings = syntax_tree, parents, {}
        self.aliases = {local: name for local, (_, name) in imported_from(syntax_tree).items() if local != name}
        modules = {node.module for node in ast.walk(syntax_tree) if isinstance(node, ast.ImportFrom) and node.module}
        modules |= {alias.name for node in ast.walk(syntax_tree) if isinstance(node, ast.Import) for alias in node.names}
        # pool.map() on a pool the file does not bind is guessed to be lazy only in a file of concurrent.futures
        self.futures_only = any(module.split(".")[0] == "concurrent" for module in modules) and not any(
            module.split(".")[0] in EAGER_POOL_MODULES for module in modules)

    def scope_bindings(self, scope_node):
        if id(scope_node) not in self.bindings:
            if isinstance(scope_node, ast.Module):
                nodes = [node for statement in scope_node.body if not isinstance(
                    statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) for node in ast.walk(statement)]
            else:
                nodes = list(ast.walk(scope_node))
            self.bindings[id(scope_node)] = constructor_bindings(nodes, self.aliases)
        return self.bindings[id(scope_node)]

    def receiver_classes(self, call_node):
        key = reference_key(call_node.func.value) if isinstance(call_node.func, ast.Attribute) else ""
        if not key:
            return key, set()
        is_attribute = key.startswith("self.")
        scopes = []
        current = self.parents.get(call_node)
        while current is not None:
            if is_attribute and isinstance(current, ast.ClassDef):
                scopes.append(current)
                break
            if not is_attribute and isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
                scopes.append(current)
            current = self.parents.get(current)
        if not is_attribute:
            scopes.append(self.syntax_tree)
        for scope_node in scopes:
            bound = self.scope_bindings(scope_node).get(key)
            if bound:
                return key, bound
            if not isinstance(scope_node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            arguments = scope_node.args
            if key in {argument.arg for argument in arguments.args + arguments.kwonlyargs + getattr(
                    arguments, "posonlyargs", [])}:
                return key, set()   # a parameter: what the caller passes is not known here
        return key, set()

    def is_executor(self, call_node, executor_classes, one_worker=True):
        """The receiver is bound only to executors of these classes; one_worker=False: not to a pool of one worker."""
        bound = self.receiver_classes(call_node)[1]
        if not one_worker and any(name.endswith("/1") for name in bound):
            return False
        return bool(bound) and {name.split("/")[0] for name in bound} <= executor_classes

    def is_future_submit(self, call_node, method="submit"):
        """receiver.submit(...) (or .map) of concurrent.futures: the receiver is bound to its executor, or is not bound
        in this file (a parameter) and is named like one (pool, executor); for map() only in a file that imports
        concurrent.futures and no eager pool (multiprocessing.Pool.map raises at once)."""
        if called_name(call_node) != method or not isinstance(call_node.func, ast.Attribute):
            return False
        key, bound = self.receiver_classes(call_node)
        if bound:
            return {name.split("/")[0] for name in bound} <= FUTURE_EXECUTOR_CLASSES
        if method == "map" and not (self.futures_only and call_node.args):
            return False
        return bool(EXECUTOR_NAME_PATTERN.search(key.split(".")[-1]))

    def is_queue_join(self, call_node):
        """q.join() of a queue (bound to a *Queue class, or not bound here and named like one): it waits for the
        tasks of the queue, not for a thread."""
        key, bound = self.receiver_classes(call_node)
        if bound:
            return all(name.split("/")[0].endswith("Queue") for name in bound)
        return bool(QUEUE_NAME_PATTERN.search(key.split(".")[-1]))


def repeating_parent(node, parents):
    """The loop or comprehension of this function the node is inside, None outside of them."""
    current = parents.get(node)
    while current is not None and not isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
        if isinstance(current, REPEATING_NODES):
            return current
        current = parents.get(current)
    return None


JOINED_TEXT_PARTS = (ast.List, ast.Tuple, ast.Set, ast.ListComp, ast.SetComp, ast.GeneratorExp)   # str.join, not a thread


def is_thread_join(node):
    """thread.join() or thread.join(timeout), not ", ".join(names), sep.join([...]), sep.join(x for x in ...) or
    os.path.join(a, b)."""
    return isinstance(node, ast.Call) and called_name(node) == "join" and isinstance(node.func, ast.Attribute) and bool(
        reference_key(node.func.value)) and not reference_key(node.func.value).endswith("path") and len(node.args) <= 1 \
        and not any(isinstance(argument, JOINED_TEXT_PARTS) for argument in node.args)


def is_waited_submit(call_node, loop, parents):
    """submit(...).result(), or future = submit(...) and future.result() in the same loop: one task at a time."""
    parent = parents.get(call_node)
    if isinstance(parent, ast.Attribute) and parent.attr == "result":
        return True
    if not (isinstance(parent, ast.Assign) and len(parent.targets) == 1 and isinstance(parent.targets[0], ast.Name)):
        return False
    body = loop.body if isinstance(loop, (ast.For, ast.AsyncFor, ast.While)) else []
    return any(isinstance(item, ast.Call) and called_name(item) == "result" and isinstance(item.func, ast.Attribute)
               and reference_key(item.func.value) == parent.targets[0].id for statement in body for item in ast.walk(statement))


def thread_names_in(loop):
    """Names the loop assigns a value with a Thread(...) call in it (t = Thread(...), worker_q, n = Thread(...), 1):
    their join() waits for a thread whatever the name says."""
    names = set()
    for statement in loop.body:
        for node in ast.walk(statement):
            if isinstance(node, ast.Assign) and any(isinstance(item, ast.Call) and called_name(item) == "Thread"
                                                    for item in ast.walk(node.value)):
                names.update(item.id for target in node.targets for item in ast.walk(target) if isinstance(item, ast.Name))
    return names


def is_listed_thread_join(node, loop):
    """threads[0].join() or threads[-1].join(timeout) of a list the loop fills with Thread(...) (threads = [Thread(...)])."""
    return isinstance(node, ast.Call) and called_name(node) == "join" and isinstance(node.func, ast.Attribute) \
        and isinstance(node.func.value, ast.Subscript) and len(node.args) <= 1 \
        and reference_key(node.func.value.value) in thread_names_in(loop)


def started_function(candidate, methods, call_node, parents):
    """The function a thread start runs: self.method, a function defined in the method of the call (it sees self), or
    the one of them a lambda calls (lambda x: self.one(x)); None for anything else. A lambda or nested function with
    its own parameter self does not see the object of the method."""
    if isinstance(candidate, ast.Lambda) and isinstance(candidate.body, ast.Call):
        if "self" in parameter_names(candidate):
            return None
        candidate = candidate.body.func
    if isinstance(candidate, ast.Attribute) and isinstance(candidate.value, ast.Name) and candidate.value.id == "self":
        return methods.get(candidate.attr)
    if isinstance(candidate, ast.Name):
        function_node = enclosing_function_and_class(call_node, parents)[0]
        nested = [item for item in own_nodes(function_node) if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                  and item.name == candidate.id] if function_node is not None else []
        return nested[0] if len(nested) == 1 and "self" not in parameter_names(nested[0]) else None
    return None


def concurrent_methods(class_node, scopes, parents):
    """{function node: (how it is started, line of the start)} for methods of the class (and functions nested in them)
    that run in several threads at once on the same object: given to map() of a thread executor or to its submit() in
    a loop, or Thread(target=...) created in a loop that does not join each thread before the next one."""
    methods = {item.name: item for item in class_node.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))}
    started = {}
    for node in ast.walk(class_node):
        if not isinstance(node, ast.Call):
            continue
        name = called_name(node)
        loop = repeating_parent(node, parents)
        waited = is_waited_submit(node, loop, parents)
        if name in ("submit", "map") and isinstance(node.func, ast.Attribute) and scopes.is_executor(
                node, THREAD_EXECUTOR_CLASSES, one_worker=False) and (name == "map" or loop is not None and not waited):
            candidates, how = node.args[:1], "{}.{}".format(reference_key(node.func.value), name)
        elif name == "Thread" and loop is not None and not (isinstance(loop, (ast.For, ast.AsyncFor, ast.While)) and any(
                is_thread_join(item) and (reference_key(item.func.value) in thread_names_in(loop)
                                          or not scopes.is_queue_join(item)) or is_listed_thread_join(item, loop)
                for statement in loop.body for item in ast.walk(statement))):
            candidates, how = [keyword_value(node, "target")], "threads started in a loop"
        else:
            continue
        for candidate in candidates:
            function_node = started_function(candidate, methods, node, parents)
            if function_node is not None:
                started.setdefault(function_node, (how, node.lineno))
    return started


def self_read_modify_write(function_node, parents):
    """(line, attribute) of the first self.x += ... or self.x = <expression with self.x> outside a lock; a lazy
    self.x = self.x or make() is a harmless race and is skipped. A change after lock.acquire() and before the next
    lock.release() of the same lock (... finally: lock.release()) is under that lock; a change before acquire() or
    after release() is not."""
    calls = sorted((node.lineno, called_name(node), reference_key(node.func.value)) for node in own_nodes(function_node)
                   if isinstance(node, ast.Call) and called_name(node) in ("acquire", "release")
                   and isinstance(node.func, ast.Attribute))

    def acquired_at(line):
        held = set()
        for call_line, name, lock in calls:
            if call_line >= line:
                break
            (held.add if name == "acquire" else held.discard)(lock)
        return bool(held)

    for node in sorted(own_nodes(function_node), key=lambda item: getattr(item, "lineno", 0)):
        target = node.target if isinstance(node, ast.AugAssign) else node.targets[0] if isinstance(
            node, ast.Assign) and len(node.targets) == 1 else None
        root = target.value if isinstance(target, ast.Subscript) else target
        key = reference_key(root)
        if not key.startswith("self.") or key.count(".") != 1:
            continue
        rereads = isinstance(node, ast.AugAssign) or not isinstance(node.value, (ast.BoolOp, ast.IfExp)) and any(
            isinstance(item, ast.Attribute) and reference_key(item) == key for item in ast.walk(node.value))
        if rereads and not under_lock(node, parents) and not acquired_at(node.lineno):
            return node.lineno, key
    return None


def check_self_state_races(file_path, syntax_tree, changed_lines, parents, findings):
    """SHARED_STATE_WITHOUT_LOCK: a method run by several threads at once on one object changes self.x from its old
    value (+=, self.x = self.x + ...) without a lock; reported when the branch changed the method or the start."""
    scopes = ExecutorScopes(syntax_tree, parents)
    for class_node in [node for node in ast.walk(syntax_tree) if isinstance(node, ast.ClassDef)]:
        for function_node, (how, start_line) in concurrent_methods(class_node, scopes, parents).items():
            first_line, last_line = node_line_range(function_node)
            change = self_read_modify_write(function_node, parents)
            if change and (start_line in changed_lines or changed_lines.intersection(range(first_line, last_line + 1))):
                findings.add(CHECK, file_path, change[0], "SHARED_STATE_WITHOUT_LOCK",
                             "{} runs in several threads at once on the same object ({}) and changes {} from its old "
                             "value without a lock: two threads read the same value, and one change is lost.".format(
                                 function_node.name, how, change[1]),
                             "guard the change with a threading.Lock of the object (with self._lock:), or return the "
                             "result from the method and add the results up in the calling thread",
                             sub_rule="self-state-in-threads")


def awaits_between_check_and_write(function_node, name, write_line):
    """A coroutine gives other tasks the turn only at await, async for and async with: with none between the check
    of the name and its change the two steps run without a break (one event loop, no thread)."""
    check_lines = [node.lineno for node in own_nodes(function_node) if isinstance(node, (ast.If, ast.IfExp, ast.While))
                   and any(node_source(item) == name for item in ast.walk(node.test)
                           if isinstance(item, (ast.Name, ast.Attribute)))]
    suspension_lines = [node.lineno for node in own_nodes(function_node)
                        if isinstance(node, (ast.Await, ast.AsyncFor, ast.AsyncWith))]
    return any(check_line <= suspension_line <= write_line for check_line in check_lines
               for suspension_line in suspension_lines)


def acquired_lock_lines(function_node):
    """Lines of the function between lock.acquire() and the next release() of the same lock (try: ... finally:
    lock.release()): a change there is under that lock."""
    calls = sorted((node.lineno, called_name(node), reference_key(node.func.value)) for node in own_nodes(function_node)
                   if isinstance(node, ast.Call) and called_name(node) in ("acquire", "release")
                   and isinstance(node.func, ast.Attribute))
    lines, started = set(), {}
    for line, name, lock in calls:
        if name == "acquire":
            started.setdefault(lock, line)
        elif lock in started:
            lines.update(range(started.pop(lock) + 1, line))
    for start in started.values():
        lines.update(range(start + 1, node_line_range(function_node)[1] + 1))
    return lines


def is_own_thread_state(function_node, name, syntax_tree, parents):
    """A method of a Thread subclass is the only function of the module that uses the name: the state belongs to that
    worker thread (failed_count of a status thread), no other thread reads or changes it."""
    owner = parents.get(function_node)
    if not (isinstance(owner, ast.ClassDef) and any(base.endswith("Thread") for base in class_base_names(owner))):
        return False
    root = name.split(".")[0]
    inner = {id(node) for node in ast.walk(function_node)}
    return not any(isinstance(node, ast.Name) and node.id == root for other in ast.walk(syntax_tree)
                   if isinstance(other, (ast.FunctionDef, ast.AsyncFunctionDef)) and id(other) not in inner
                   for node in own_nodes(other))


def write_reads_old_value(node, name):
    """The write builds on the value it replaces: x += 1, x = x + [y], X[key] = ..., X.append(...), a = X.pop(k).
    A plain X = <new value> that does not read X does not."""
    if node is None or isinstance(node, ast.AugAssign):
        return True
    if not isinstance(node, ast.Assign):
        return True   # X.append(...), X.pop(...): a change of the shared object
    if any(isinstance(target, ast.Subscript) for target in node.targets):
        return True
    return any(isinstance(item, (ast.Name, ast.Attribute)) and node_source(item) == name for item in ast.walk(node.value))


CLASS_CREATION_HOOKS = {"__init_subclass__", "__set_name__", "__class_getitem__"}   # run once, at class creation
THREAD_USE_PATTERN = re.compile(r"Thread|Pool|Executor|asyncio|gevent|eventlet|celery|gunicorn|uvicorn")


def is_single_threaded_script(syntax_tree, file_path=""):
    """A script run as python file.py (if __name__ == "__main__":, or a file under the top tools/ or scripts/) that starts no
    thread, pool or event loop."""
    has_main = any(isinstance(node, ast.If) and "__main__" in node_source(node.test) for node in syntax_tree.body) \
        or bool(re.match(r"(tools|scripts|bin)/", file_path))
    return has_main and not any(isinstance(node, (ast.Name, ast.Attribute, ast.alias)) and THREAD_USE_PATTERN.search(
        node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else node.name)
        for node in ast.walk(syntax_tree))


def is_constant_reset(node):
    """state[key] = False / None / 0: a reset; the last write wins, no old value is read, nothing is lost."""
    return isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and node.value.value in (
        False, None, 0, "") and all(isinstance(target, ast.Subscript) for target in node.targets)


def writes_own_key(node, name, function_node):
    """pools[vmss_name] = {...} or absent.remove(machine.label), the key or item from a parameter of the function:
    each call (each thread) works on its own entry, two calls do not race for one value."""
    parameters = set(parameter_names(function_node)) - {"self", "cls"}

    def from_parameter(value):
        return value is not None and any(isinstance(item, ast.Name) and item.id in parameters for item in ast.walk(value))
    if isinstance(node, ast.Assign) and all(isinstance(target, ast.Subscript) for target in node.targets):
        return all(from_parameter(subscript_index(target)) for target in node.targets) and not any(
            isinstance(item, (ast.Name, ast.Attribute)) and node_source(item) == name for item in ast.walk(node.value))
    call = node.value if isinstance(node, ast.Expr) else None
    return isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr in (
        "remove", "discard", "append", "add", "pop") and bool(call.args) and from_parameter(call.args[0])


def counts_capped_warnings(node, name, parents):
    """if _warning_count < _MAX_WARNING_COUNT: warnings.warn(...); _warning_count += 1 (also count = count + 1,
    MAX > count, <=, logger.warning/print instead of warnings.warn): the counter only caps how often a message is
    shown; a lost increment shows it once more, nothing else depends on it."""
    increments = isinstance(node, ast.AugAssign) and isinstance(node.op, ast.Add) and node_source(node.target) == name \
        or isinstance(node, ast.Assign) and len(node.targets) == 1 and node_source(node.targets[0]) == name \
        and isinstance(node.value, ast.BinOp) and isinstance(node.value.op, ast.Add) \
        and node_source(node.value.left) == name
    branch = parents.get(node)
    if not increments or not isinstance(branch, ast.If) or not any(node is statement for statement in branch.body):
        return False
    test = branch.test
    capped = isinstance(test, ast.Compare) and len(test.ops) == 1 and (
        node_source(test.left) == name and isinstance(test.ops[0], (ast.Lt, ast.LtE))
        or node_source(test.comparators[0]) == name and isinstance(test.ops[0], (ast.Gt, ast.GtE)))
    return capped and len(branch.body) > 1 and all(
        statement is node or isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call)
        and (is_logging_call(statement.value) or called_name(statement.value) in ("warn", "print"))
        for statement in branch.body)


def is_freshness_test(test, returned, function_node):
    """The test of an early return compares the age of the returned cache, and the function sets that age anew
    without reading the cache: the cache is returned while fresh and rebuilt when stale. The age is a part of the
    cache (cache["timestamp"] > limit, cache.expires_at >= now) or a name of its own (_loaded_at + TTL > now) that
    the function assigns (_loaded_at = time.time()). A counter (if state["n"] >= limit: return state;
    state["n"] += 1) builds on the old value and is not one."""
    name = node_source(returned)
    if not isinstance(returned, (ast.Name, ast.Attribute)):
        return False
    compared = set()
    for item in ast.walk(test):
        if isinstance(item, ast.Compare):
            for part in [item.left] + item.comparators:
                for piece in ast.walk(part):
                    if isinstance(piece, (ast.Subscript, ast.Attribute)) and node_source(piece.value) == name \
                            or isinstance(piece, ast.Name) and piece.id != name:
                        compared.add(node_source(piece))
    return any(isinstance(node, ast.Assign) and any(node_source(target) in compared for target in node.targets)
               and not any(isinstance(item, (ast.Name, ast.Attribute, ast.Subscript)) and node_source(item) in
                           {name} | {node_source(target) for target in node.targets} for item in ast.walk(node.value))
               for node in own_nodes(function_node))


def check_shared_state(file_path, syntax_tree, changed_lines, findings):
    """SHARED_STATE_WITHOUT_LOCK: shared module or class state changed without a lock by a function this file runs in
    threads, or checked and then changed (check-then-act) by any function; self.x changed from its old value by a
    method that runs in several threads at once on the same object."""
    mutables = module_mutables(syntax_tree)
    class_names = {node.name for node in syntax_tree.body if isinstance(node, ast.ClassDef)}
    thread_targets = set()
    for node in ast.walk(syntax_tree):
        if isinstance(node, ast.Call) and called_name(node) in THREAD_START_CALLS:
            candidates = [keyword_value(node, "target")] + list(node.args[:2])
            thread_targets |= {called.id if isinstance(called, ast.Name) else called.attr for called in candidates
                               if isinstance(called, (ast.Name, ast.Attribute))}
    parents = build_parent_map(syntax_tree)
    check_self_state_races(file_path, syntax_tree, changed_lines, parents, findings)
    single_threaded_script = is_single_threaded_script(syntax_tree, file_path)
    for function_node in [node for node in ast.walk(syntax_tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]:
        first_line, last_line = node_line_range(function_node)
        if not changed_lines.intersection(range(first_line, last_line + 1)) or single_threaded_script \
                or function_node.name in CLASS_CREATION_HOOKS:
            continue
        nodes_by_line = {}
        for node in own_nodes(function_node):
            nodes_by_line.setdefault(getattr(node, "lineno", 0), node)
        writes = [(line, name) for line, name in shared_writes(function_node, mutables, class_names)
                  if not under_lock(nodes_by_line.get(line, function_node), parents)
                  and not is_constant_reset(nodes_by_line.get(line))]
        if not writes:
            continue
        tested = {node_source(item) for node in own_nodes(function_node) if isinstance(node, (ast.If, ast.IfExp, ast.While))
                  for item in ast.walk(node.test) if isinstance(item, (ast.Name, ast.Attribute))}
        lazy_inits = {node_source(item.left) for node in own_nodes(function_node) if isinstance(node, ast.If)
                      for item in ast.walk(node.test) if isinstance(item, ast.Compare) and isinstance(item.ops[0], ast.Is)
                      and isinstance(item.comparators[0], ast.Constant) and item.comparators[0].value is None}
        lazy_inits |= {node_source(node.test) for node in own_nodes(function_node) if isinstance(node, ast.If)
                       and isinstance(node.test, (ast.Name, ast.Attribute)) and len(node.body) == 1
                       and isinstance(node.body[0], ast.Return) and node.body[0].value is not None
                       and node_source(node.body[0].value) == node_source(node.test)}   # if _X: return _X; ...; _X = v
        # if MIGRATIONS_CHECK_DONE: return ... MIGRATIONS_CHECK_DONE = True, or if CONFIG_DATA is not None and ...:
        # return CONFIG_DATA ... CONFIG_DATA = data: a once-only step, a race runs the same step twice
        early_returns = [node for node in own_nodes(function_node) if isinstance(node, ast.If)
                         and len(node.body) == 1 and isinstance(node.body[0], ast.Return)]
        lazy_inits |= {node_source(node.test) for node in early_returns if isinstance(node.test, (ast.Name, ast.Attribute))}
        lazy_inits |= {node_source(item.left) for node in early_returns for item in ast.walk(node.test)
                       if isinstance(item, ast.Compare) and isinstance(item.ops[0], ast.IsNot)
                       and isinstance(item.comparators[0], ast.Constant) and item.comparators[0].value is None}
        # if updates and updates["timestamp"] > next_check: return updates; ...; updates.update(latest): a cache
        # refreshed when stale; a race refreshes it twice with the same data, nothing is lost
        refreshed_caches = {node_source(node.body[0].value) for node in early_returns
                            if node.body[0].value is not None
                            and is_freshness_test(node.test, node.body[0].value, function_node)}
        lazy_lines = {line for line, name in writes if name in refreshed_caches}
        lazy_lines |= {line for line, name in writes if name in lazy_inits and isinstance(
            nodes_by_line.get(line), ast.Assign) and not isinstance(nodes_by_line[line].targets[0], ast.Subscript)}
        memo_names = {node_source(item.comparators[0]) for node in own_nodes(function_node) if isinstance(node, ast.If)
                      for item in ast.walk(node.test) if isinstance(item, ast.Compare)
                      and isinstance(item.ops[0], (ast.In, ast.NotIn))}
        lazy_lines |= {line for line, name in writes if name in memo_names and isinstance(nodes_by_line.get(line), ast.Assign)
                       and isinstance(nodes_by_line[line].targets[0], ast.Subscript)}   # if key not in cache: cache[key] = ...
        writes = [(line, name) for line, name in writes if line not in lazy_lines   # x = X() once: a harmless race
                  and not writes_own_key(nodes_by_line.get(line), name, function_node)]   # pools[own_name] = {...}
        if not writes:
            continue
        held = acquired_lock_lines(function_node)
        writes = [(line, name) for line, name in writes if line not in held]   # lock.acquire() ... finally: release()
        if not writes:
            continue
        # if not FLAG: FLAG = True, if not MANAGER: MANAGER = Manager(): a new value that does not read the old one;
        # the last write wins and nothing is lost, the race only does the step twice (a warning, an index)
        check_then_act = [(line, name) for line, name in writes if name in tested
                          and write_reads_old_value(nodes_by_line.get(line), name)
                          and not is_own_thread_state(function_node, name, syntax_tree, parents)
                          and not counts_capped_warnings(nodes_by_line.get(line), name, parents)]
        if isinstance(function_node, ast.AsyncFunctionDef):
            check_then_act = [(line, name) for line, name in check_then_act
                              if awaits_between_check_and_write(function_node, name, line)]
        if function_node.name in thread_targets or check_then_act:
            line, name = (check_then_act or writes)[0]
            findings.add(CHECK, file_path, line, "SHARED_STATE_WITHOUT_LOCK",
                         "{} changes shared {} without a lock{}: two threads (an executor, threaded workers of the "
                         "server) read the same old value, and one change is lost or done twice.".format(
                             function_node.name, name, " after checking it" if check_then_act else " and runs in threads"),
                         "guard the check and the change with one threading.Lock, or return results and merge them "
                         "in one thread, or keep the state in the database/cache with an atomic operation",
                         sub_rule="shared-module-state")


CONNECTION_RESET_CALLS = {"close_old_connections", "close", "close_if_unusable_or_obsolete"}
FUTURE_COLLECTION_ADDS = {"append", "add", "extend", "update", "insert"}


def submitted_function_names(submit_calls):
    """Names of the functions given to these submit() calls."""
    names = []
    for call in submit_calls:
        submitted = call.args[0] if call.args else None
        names.append(submitted.attr if isinstance(submitted, ast.Attribute) else getattr(submitted, "id", ""))
    return names


def kept_future_names(function_node, scopes, parents):
    """{name: (statement, submit calls)} of local names that keep futures of an executor's submit(): f = pool.submit(...),
    a list or dict comprehension of submit(), futures.append(pool.submit(...)), futures[key] = pool.submit(...).
    The name _ is a future dropped on purpose; a name of an outer function or global is read elsewhere."""
    own = list(own_nodes(function_node))
    outer = {name for node in own if isinstance(node, (ast.Global, ast.Nonlocal)) for name in node.names}
    local = {target.id for node in own if isinstance(node, (ast.Assign, ast.AnnAssign))
             for target in (node.targets if isinstance(node, ast.Assign) else [node.target]) if isinstance(target, ast.Name)}
    kept = {}
    for node in own:
        name, value = "", None
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
            if isinstance(target, ast.Name) and isinstance(value, (ast.Call, ast.ListComp, ast.SetComp, ast.DictComp)):
                name = target.id
            elif isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name):
                name, value = target.value.id, node   # futures[key] = pool.submit(...), futures[pool.submit(...)] = key
        elif isinstance(node, ast.Call) and called_name(node) in FUTURE_COLLECTION_ADDS and isinstance(
                node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
            name, value = node.func.value.id, node
        if not name or name == "_" or name in outer or name not in local:
            continue
        if isinstance(value, (ast.ListComp, ast.SetComp, ast.DictComp)):
            candidates = [item for item in ast.walk(value) if isinstance(item, ast.Call)]
        elif value is node:   # futures.append(<submit>), futures.extend(<submit> for ...), futures[...] = <submit>
            parts = node.args if isinstance(node, ast.Call) else [node.value, node.targets[0]]
            candidates = [item for part in parts for item in ([part] if isinstance(part, ast.Call) else [
                found for found in ast.walk(part) if isinstance(found, ast.Call)
                and not isinstance(part, (ast.Name, ast.Attribute))]) if isinstance(item, ast.Call)]
        else:
            candidates = [value]   # name = <submit>
        submits = [item for item in candidates if isinstance(item, ast.Call) and scopes.is_future_submit(item) and not (
            isinstance(parents.get(item), ast.Attribute) and parents[item].attr == "result")]   # values, not futures
        if submits:
            kept.setdefault(name, (node, submits))
    return kept


def is_future_read(name_node, parents):
    """A use of the name that can reach the futures: anything but adding to the collection, storing into it, clear(),
    len(), or a for loop over as_completed(name) whose body never uses the future it gets."""
    parent = parents.get(name_node)
    loop = parents.get(parent)
    if isinstance(parent, ast.Call) and called_name(parent) == "as_completed" and name_node in parent.args \
            and isinstance(loop, (ast.For, ast.AsyncFor)) and loop.iter is parent:
        targets = {item.id for item in ast.walk(loop.target) if isinstance(item, ast.Name)}
        return any(isinstance(item, ast.Name) and item.id in targets and isinstance(item.ctx, ast.Load)
                   for statement in loop.body + loop.orelse for item in ast.walk(statement))
    if isinstance(parent, ast.Attribute) and (parent.attr in FUTURE_COLLECTION_ADDS or parent.attr == "clear"):
        return False
    if isinstance(parent, ast.Subscript) and isinstance(parent.ctx, ast.Store):
        return False
    return not (isinstance(parent, ast.Call) and called_name(parent) == "len" and name_node in parent.args)


def handles_own_errors(function_names, functions):
    """Every submitted function is of this file and catches its errors itself (a try with except in its body)."""
    return bool(function_names) and all(name in functions and catches_own_errors(functions[name])
                                        for name in function_names)


def catches_own_errors(function_node):
    """A try at the top of the body, or a broad except (Exception, bare) anywhere in it (inside a with slot: ...)."""
    return any(isinstance(item, ast.Try) and item.handlers for item in function_node.body) or any(
        isinstance(node, ast.ExceptHandler) and is_broad_handler(node) for node in ast.walk(function_node))


def check_unread_futures(file_path, syntax_tree, changed_lines, parents, functions, findings):
    """THREAD_LIFECYCLE: futures kept in a name that nothing reads, a statement that throws away the result of
    concurrent.futures map() or keeps it in a name nothing reads: an exception of a task stays inside its future."""
    scopes = ExecutorScopes(syntax_tree, parents)
    for function_node in [node for node in ast.walk(syntax_tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]:
        for name, (bound, submits) in kept_future_names(function_node, scopes, parents).items():
            uses = [node for node in ast.walk(function_node) if isinstance(node, ast.Name) and node.id == name
                    and isinstance(node.ctx, ast.Load)]   # nested functions too: a callback may read the futures
            first_line, last_line = node_line_range(bound)
            if changed_lines.intersection(range(first_line, last_line + 1)) and not any(
                    is_future_read(node, parents) for node in uses) \
                    and not handles_own_errors(submitted_function_names(submits), functions):
                findings.add(CHECK, file_path, bound.lineno, "THREAD_LIFECYCLE",
                             "the futures of submit() are kept in {} but nothing reads them: an exception in a task "
                             "stays inside its future and is never seen, and the caller reports success.".format(name),
                             "read every future: for future in as_completed({0}): future.result(), or wait({0}) and "
                             "result() of each".format(name), sub_rule="future-dropped")
        own = list(own_nodes(function_node))
        outer = {name for node in own if isinstance(node, (ast.Global, ast.Nonlocal)) for name in node.names}
        loaded = {node.id for node in ast.walk(function_node) if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)}
        for node in own:
            # results = pool.map(...) and results never read: as lost as a map() statement
            dropped = isinstance(node, ast.Expr) or isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(
                node.targets[0], ast.Name) and node.targets[0].id not in loaded | outer | {"_"}
            if dropped and isinstance(node.value, ast.Call) and node.lineno in changed_lines and node.value.args \
                    and scopes.is_future_submit(node.value, "map") \
                    and not handles_own_errors(submitted_function_names([node.value]), functions):
                method = "{}.map".format(reference_key(node.value.func.value))
                findings.add(CHECK, file_path, node.lineno, "THREAD_LIFECYCLE",
                             "the result of {}() is thrown away: concurrent.futures map() raises a task's exception "
                             "only when its result is read, so a failure is never seen.".format(method),
                             "consume it: for result in {0}(...): ..., or list({0}(...))".format(method),
                             sub_rule="map-not-consumed")


def is_executor_submit(call_node, scopes, imports_futures):
    """x.submit(task) of an executor: bound to one here or named like one, or any receiver but self in a file of
    concurrent.futures. notary.submit(file), main_thread.submit(task) of the project's own classes return no future."""
    if not isinstance(call_node.func, ast.Attribute) or reference_key(call_node.func.value) in ("self", "cls"):
        return False
    key, bound = scopes.receiver_classes(call_node)
    classes = {name.split("/")[0] for name in bound}
    if classes and classes <= FUTURE_EXECUTOR_CLASSES | THREAD_EXECUTOR_CLASSES:
        return True
    if any(name[:1].isupper() for name in classes):
        return False   # bound to an object of another class (Notary(...))
    return imports_futures or bool(EXECUTOR_NAME_PATTERN.search(key.split(".")[-1]))   # getattr(...), a parameter


def thread_target_ends(target, functions, syntax_tree):
    """Thread(target=socket.gethostbyname): a function of an imported module returns by itself. A target of this file
    that reports its end in finally (finally: done.set()): the starter waits for that signal."""
    imported = {(alias.asname or alias.name).split(".")[0] for node in ast.walk(syntax_tree)
                if isinstance(node, ast.Import) for alias in node.names}   # modules, not objects of them
    if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id in imported:
        return True
    function_node = functions.get(target.id) if isinstance(target, ast.Name) else None
    if function_node is not None and is_short_finite_body(function_node, functions):
        return True   # run_model_maintenance: one delete and a call, no loop, no wait, no outside call
    return function_node is not None and any(
        isinstance(node, ast.Try) and any(isinstance(item, ast.Call) for statement in node.finalbody
                                          for item in ast.walk(statement))
        for statement in function_node.body for node in [statement])


BLOCKING_CALL_NAMES = {"open", "sleep", "wait", "join", "accept", "recv", "read", "readline", "get", "select", "poll",
                       "serve_forever", "run_forever", "start", "communicate", "urlopen", "input"}


def is_short_finite_body(function_node, functions=None, depth=2):
    """The body has no loop, calls nothing that waits (open of a FIFO, sleep, join, queue.get, a socket, an HTTP or
    mail call, starting another thread or timer) and calls no function of its own name: it ends by itself. A
    function of this file it calls (upload_reports() that posts) is read too, depth levels."""
    for node in ast.walk(function_node):
        if isinstance(node, (ast.While, ast.For, ast.AsyncFor)):
            return False
        if isinstance(node, ast.Call) and (called_name(node) in BLOCKING_CALL_NAMES or direct_outside_call(node)
                                           or called_name(node) in ("Thread", "Timer", function_node.name)):
            return False
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and functions and \
                node.func.id in functions and functions[node.func.id] is not function_node and (
                    depth <= 1 or not is_short_finite_body(functions[node.func.id], functions, depth - 1)):
            return False
    return True


def check_thread_lifecycle(file_path, syntax_tree, changed_lines, findings):
    """THREAD_LIFECYCLE: a thread started from a request handler or at import/ready(), a non-daemon thread nobody joins,
    executor futures never read (dropped, or kept in a name nothing reads), executor.map() not consumed, a long-lived
    thread that queries the database without close_old_connections."""
    parents = build_parent_map(syntax_tree)
    functions = {node.name: node for node in ast.walk(syntax_tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    check_unread_futures(file_path, syntax_tree, changed_lines, parents, functions, findings)
    scopes = ExecutorScopes(syntax_tree, parents)
    imports_futures = any(isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "concurrent"
                          or isinstance(node, ast.Import) and any(alias.name.split(".")[0] == "concurrent"
                                                                  for alias in node.names)
                          for node in ast.walk(syntax_tree))
    for node in ast.walk(syntax_tree):
        if not isinstance(node, ast.Call) or node.lineno not in changed_lines:
            continue
        name = called_name(node)
        if name == "start" and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Call) \
                and called_name(node.func.value) == "Thread":
            thread_call = node.func.value
            function_node, class_node = enclosing_function_and_class(node, parents)
            if function_node is None or function_node.name == "ready" or class_node is not None and any(
                    base.endswith("AppConfig") for base in class_base_names(class_node)):
                findings.add(CHECK, file_path, node.lineno, "THREAD_LIFECYCLE",
                             "a thread is started at import or in AppConfig.ready(): it runs in every process and every "
                             "manage.py command (migrate, tests, shell), once per worker.",
                             "run the periodic work as a scheduled task (Celery beat) or a separate process",
                             sub_rule="thread-at-import")
            elif is_entry_point_handler(node, parents) or function_node is not None and any(
                    VIEW_DECORATOR_NAMES.intersection(attribute_chain(decorator)) for decorator in function_node.decorator_list):
                findings.add(CHECK, file_path, node.lineno, "THREAD_LIFECYCLE",
                             "a thread is started from a request handler and never tracked: a worker restart kills it "
                             "with the work half done, and many requests start many threads.",
                             "queue the work as a task (Celery .delay on commit) and answer 202",
                             sub_rule="thread-in-request")
            elif not is_true_constant(keyword_value(thread_call, "daemon")) \
                    and not thread_target_ends(keyword_value(thread_call, "target"), functions, syntax_tree):
                findings.add(CHECK, file_path, node.lineno, "THREAD_LIFECYCLE",
                             "a non-daemon thread is started without a reference, so nobody joins or stops it: if its "
                             "target loops, the process never exits.",
                             "keep the thread, stop it with an Event and join it in finally",
                             sub_rule="thread-not-joined")
        submitted = node.args[0] if name == "submit" and node.args else None
        submitted_name = submitted.attr if isinstance(submitted, ast.Attribute) else getattr(submitted, "id", "")
        handles_own = submitted_name in functions and catches_own_errors(functions[submitted_name])
        if name == "submit" and isinstance(parents.get(node), ast.Expr) and not handles_own \
                and is_executor_submit(node, scopes, imports_futures) \
                and not is_developer_task(enclosing_function_and_class(node, parents)[0], syntax_tree):
            findings.add(CHECK, file_path, node.lineno, "THREAD_LIFECYCLE",
                         "the future of submit() is dropped: an exception in the task is kept inside the future and "
                         "never seen, and the caller reports success.",
                         "keep the futures and read result() (as_completed), or use pool.map and consume it",
                         sub_rule="future-dropped")
    targets = set()
    for node in ast.walk(syntax_tree):
        if isinstance(node, ast.Call) and called_name(node) == "Thread":
            target = keyword_value(node, "target")
            if isinstance(target, ast.Name):
                targets.add(target.id)
    long_lived = [functions[name] for name in targets if name in functions]
    long_lived += [item for node in ast.walk(syntax_tree) if isinstance(node, ast.ClassDef)
                   and any(base.endswith("Thread") for base in class_base_names(node))
                   for item in node.body if isinstance(item, ast.FunctionDef) and item.name == "run"]
    for function_node in long_lived:
        first_line, last_line = node_line_range(function_node)
        if not changed_lines.intersection(range(first_line, last_line + 1)):
            continue
        loops = [node for node in own_nodes(function_node) if isinstance(node, ast.While)]
        queries = any(isinstance(node, ast.Attribute) and node.attr == "objects" for loop in loops for node in ast.walk(loop))
        resets = any(isinstance(node, ast.Call) and called_name(node) in CONNECTION_RESET_CALLS for node in own_nodes(function_node))
        if loops and queries and not resets:
            findings.add(CHECK, file_path, loops[0].lineno, "THREAD_LIFECYCLE",
                         "{} runs in its own thread for a long time and queries the database, but never calls "
                         "close_old_connections: after a database restart or an idle timeout every query fails.".format(
                             function_node.name),
                         "call django.db.close_old_connections() at the start of each iteration and close it at the end",
                         sub_rule="stale-db-connection")
