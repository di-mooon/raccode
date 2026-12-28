"""Work that a retry does a second time, and errors of a pool that nobody sees."""
import re

from raccode.core import CHECK, is_silent_rule, is_test_file, sub_rule_of
from raccode.flow import api as flow_module
from raccode.model import base
from raccode.model.branches import apart
from raccode.model.network import is_harmless_twice, waits
from raccode.shared import project_model
from raccode.syntax import ast

POOLS = {"ThreadPoolExecutor", "ProcessPoolExecutor"}
CANNOT_FAIL = {"print", "len", "str", "int", "float", "list", "dict", "set", "range", "isinstance", "getattr", "info", "debug", "warning", "error", "exception", "time", "perf_counter", "monotonic", "now",
               "append", "add", "sleep", "acquire", "wait", "get", "items", "keys", "values", "join", "format", "strip", "split", "lower", "upper", "set_result", "put_nowait", "is_set"}
ENDS_WORK = re.compile(r"(?:^|[_ ])(?:stop|close|kill|shutdown|cleanup|clean|disconnect|teardown|release|destroy|terminate|drain|finalize|dispose|abort|aclose|aexit|relay|bridge|pipe)", re.I)   # nothing is lost with an error at the end
BROAD = {"Exception", "BaseException"}
OUTSIDE_ERRORS = BROAD | {"OSError", "ConnectionError", "TimeoutError", "RequestException", "HTTPError", "Timeout", "SMTPException", "StripeError", "APIError", "IOError"}
OF_VALUES = {"DoesNotExist", "ObjectDoesNotExist", "ValueError", "TypeError", "KeyError", "IndexError", "AttributeError", "ImportError", "ModuleNotFoundError", "JSONDecodeError", "UnicodeDecodeError"}
NEW_ROWS = {"create", "acreate", "bulk_create", "abulk_create"}
CALLS_THAT_WRITE = NEW_ROWS | {"save", "asave", "update", "aupdate", "get_or_create", "update_or_create", "bulk_update", "add", "set", "delete"}
# a second time changes nothing
DONE_WORDS = re.compile(r"(?:^|_)(?:sent|done|processed|status|state|exists|completed|finished|already|notified|delivered)(?:_|$)|_at$", re.I)
HTTP_ERRORS = {"RequestException", "HTTPError", "Timeout", "ConnectionError"}
RETRY_FIX = "do the work that may fail first, or remember what is done (a sent_at field, get_or_create() with a unique key) and ask for it before; one task for each receiver"
POOL_FIX = "keep the futures and read each one: for future in as_completed(futures): future.result(); map() raises when its results are read: list(pool.map(...))"

GATHER_FIX = "keep the answer and look at it: results = await asyncio.gather(..., return_exceptions=True), then log or raise each item that is an Exception; or catch and log inside the coroutine"


def check_repeated_by_retry(file_path, changed_lines, findings):
    """NON_IDEMPOTENT_HANDLER/repeated-by-retry"""
    if is_silent_rule("NON_IDEMPOTENT_HANDLER/repeated-by-retry") or is_test_file(file_path):
        return
    model = project_model()
    if model.tree(file_path) is None or "retry" not in model.source(file_path):
        return
    for line, message in Retries(model, file_path).find():
        if line in changed_lines:
            findings.add(CHECK, file_path, line, "NON_IDEMPOTENT_HANDLER", message, RETRY_FIX, sub_rule=sub_rule_of("NON_IDEMPOTENT_HANDLER", "repeated-by-retry"))


def check_pool_errors(file_path, changed_lines, findings):
    """THREAD_LIFECYCLE/pool-error-unseen"""
    if is_silent_rule("THREAD_LIFECYCLE/pool-error-unseen") or is_test_file(file_path):
        return
    model = project_model()
    if model.tree(file_path) is None or not any(name in model.source(file_path) for name in POOLS | {"Pool("}):
        return
    for line, message in unseen_errors(model, file_path):
        if line in changed_lines:
            findings.add(CHECK, file_path, line, "THREAD_LIFECYCLE", message, POOL_FIX, sub_rule=sub_rule_of("THREAD_LIFECYCLE", "pool-error-unseen"))


def check_gathered_errors(file_path, changed_lines, findings):
    """SWALLOWED_ERROR/gathered-errors-dropped"""
    if is_silent_rule("SWALLOWED_ERROR/gathered-errors-dropped") or is_test_file(file_path):
        return
    model = project_model()
    if model.tree(file_path) is None or "return_exceptions" not in model.source(file_path):
        return
    for line, message in dropped_errors(model, file_path):
        if line in changed_lines:
            findings.add(CHECK, file_path, line, "SWALLOWED_ERROR", message, GATHER_FIX, sub_rule=sub_rule_of("SWALLOWED_ERROR", "gathered-errors-dropped"))


class Retries:
    def __init__(self, model, file):
        self.model, self.file = model, file
        self.parent = {id(child): parent for child, parent in base.parent_pairs(model.tree(file))}

    def find(self):
        for function in [node for node in ast.walk(self.model.tree(self.file)) if isinstance(node, base.FUNCTION_NODES)]:
            for scope, http_only, words in self._scopes(function):
                found = self._twice(function, scope, http_only, words)
                if found is not None:
                    yield found
                    break

    def _scopes(self, function):
        """(nodes whose error starts the task again, only errors of HTTP do so, what starts it)."""
        own = list(base.own_nodes(function))
        given = [decorator for decorator in function.decorator_list if isinstance(decorator, ast.Call)]
        if any(base.constant_value(base.keyword_value(decorator, "max_retries"), "") == 0 for decorator in given):
            return
        for errors in [base.keyword_value(decorator, "autoretry_for") for decorator in given]:
            names = self._names_of(errors) if errors is not None else set()
            if names & OUTSIDE_ERRORS:
                caught = {id(item) for node in own if isinstance(node, ast.Try) and self._keeps(node) for statement in node.body for item in ast.walk(statement)}
                yield [node for node in own if id(node) not in caught], not names - HTTP_ERRORS, "autoretry_for"
        for node in own:
            for handler in node.handlers if isinstance(node, ast.Try) else ():
                names = self._names_of(handler.type) if handler.type is not None else BROAD
                if names & OUTSIDE_ERRORS and any(self._is_retry(item) for item in ast.walk(handler)):
                    inside = {id(item) for statement in node.body for item in ast.walk(statement)}
                    yield [item for item in own if id(item) in inside], not names - HTTP_ERRORS, "self.retry()"

    @staticmethod
    def _is_retry(node):
        return isinstance(node, ast.Call) and flow_module.last_name(node.func) == "retry" and base.dotted_text(node.func) not in (None, "retry") \
            and base.constant_value(base.keyword_value(node, "max_retries"), "") != 0

    @staticmethod
    def _names_of(errors):
        return {flow_module.last_name(item) for item in getattr(errors, "elts", [errors])}

    def _keeps(self, attempt):
        """A try that lets no error out."""
        return any((handler.type is None or self._names_of(handler.type) & BROAD) and not any(isinstance(item, ast.Raise) or self._is_retry(item) for item in ast.walk(handler)) for handler in attempt.handlers)

    def _twice(self, function, scope, http_only, words):
        """An effect that is not taken back, then a call that may fail and starts all of it again."""
        calls = sorted((node for node in base.own_nodes(function) if isinstance(node, ast.Call)), key=lambda item: (item.lineno, item.col_offset))
        inside = {id(node) for node in scope}
        kinds = {id(call): waits(self.model, call, self.file) for call in calls}
        failing = {id(call) for call in calls if id(call) in inside and kinds[id(call)] and not (http_only and kinds[id(call)][1] == "mail")}
        writes = [call for call in calls if isinstance(call.func, ast.Attribute) and call.func.attr in CALLS_THAT_WRITE and self._is_of_rows(call)]
        for call in calls:
            effect = self._effect(call, kinds[id(call)])
            if effect is None:
                continue
            loop = self._loop_of(call, function)
            if loop is not None and self._counts_attempts(loop):
                continue
            if loop is not None and id(call) in failing and not self._remembers(loop, call, writes):
                return call.lineno, "{} runs for one item after another, and an error of a later one starts the whole task again ({}): the earlier ones get it a second time".format(effect, words)
            later = next((item for item in calls if id(item) in failing and item.lineno > call.end_lineno and not apart(self.parent, call, item) and self._loop_of(item, function) is loop), None)
            if later is not None and not any(call.lineno < write.lineno < later.lineno for write in writes) and not self._is_asked_before(function, call) \
                    and (kinds[id(call)] or not self._is_taken_back(function, call, later)):
                return call.lineno, "{} is done, then {} at line {} may fail, and the error starts the whole task again ({}): it is done a second time".format(effect, kinds[id(later)][0], later.lineno, words)
        return None

    def _is_of_rows(self, call):
        found = self.model.type_of(call.func.value, self.file)
        return call.func.attr in ("save", "asave") if found is None else self.model.django.used and self.model.django.model(found) is not None

    def _is_taken_back(self, function, call, later):
        """Both stand in one transaction: the error rolls the row back."""
        if any("atomic" in ast.unparse(decorator) for decorator in function.decorator_list):
            return True
        above = self.parent.get(id(call))
        while above is not None and above is not function:
            if isinstance(above, ast.With) and any("atomic" in ast.unparse(item.context_expr) for item in above.items) and any(node is later for node in ast.walk(above)):
                return True
            above = self.parent.get(id(above))
        return False

    @staticmethod
    def _counts_attempts(loop):
        """for attempt in range(3): the same request again until it goes through."""
        return isinstance(loop.iter, ast.Call) and flow_module.last_name(loop.iter.func) == "range" and any(isinstance(node, (ast.Break, ast.Return)) for node in ast.walk(loop))

    def _effect(self, call, sent):
        if sent and sent[1] != "read" and not is_harmless_twice(sent[0]):
            return sent[0]
        if isinstance(call.func, ast.Attribute) and call.func.attr in NEW_ROWS and not sent:
            found = self.model.type_of(call.func.value, self.file)
            row = self.model.django.model(found) if found is not None and self.model.django.used else None
            if row is not None and not any(getattr(field, "unique", False) and not getattr(field, "primary_key", False) for field in row.fields.values()) and not row.unique_together:
                return "{}()".format(base.dotted_text(call.func))
        return None

    def _loop_of(self, node, function):
        above = self.parent.get(id(node))
        while above is not None and above is not function:
            if isinstance(above, (ast.For, ast.AsyncFor)):
                return above
            above = self.parent.get(id(above))
        return None

    def _remembers(self, loop, call, writes):
        """The loop writes down that the item is done, asks for it, or keeps the error of one item to itself."""
        inside = {id(item) for item in ast.walk(loop)}
        above = self.parent.get(id(call))
        while above is not loop and above is not None:
            if isinstance(above, ast.Try) and self._keeps(above):
                return True
            above = self.parent.get(id(above))
        return any(id(write) in inside for write in writes) or any(isinstance(node, ast.If) and self._asks_if_done(node.test) for node in ast.walk(loop))

    @staticmethod
    def _asks_if_done(test):
        """The names of the question say it, not its texts."""
        return any(DONE_WORDS.search(getattr(node, "attr", getattr(node, "id", None)) or "") for node in ast.walk(test) if isinstance(node, (ast.Name, ast.Attribute)))

    def _is_asked_before(self, function, call):
        """if order.receipt_sent: return"""
        return any(isinstance(node, ast.If) and node.lineno < call.lineno and any(isinstance(item, ast.Return) for item in node.body) and self._asks_if_done(node.test) for node in base.own_nodes(function))


def unseen_errors(model, file):
    """pool.submit(load, item) or pool.apply_async(load, ...) as a statement, in a function that waits for the pool: nobody can ask the future, an error of load() is kept in it, and the function goes on as if all the work was done. A pool that
    lives longer is another thing: there nobody waits for the work, and to read the future would stop the caller."""
    for function in [node for node in ast.walk(model.tree(file)) if isinstance(node, base.FUNCTION_NODES)]:
        held = _awaited_pools(list(base.own_nodes(function)))
        for statement in base.own_nodes(function):
            call = statement.value if isinstance(statement, ast.Expr) else None
            if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute) or call.func.attr not in ("submit", "map", "apply_async") or not call.args:
                continue
            pool, way = flow_module.last_name(call.func.value), call.func.attr
            if pool not in held or way == "apply_async" and base.keyword_value(call, "error_callback") is not None or way == "map" and _is_process_pool(function, pool):
                continue
            target = _function_of(model, call.args[0], file)
            if target is not None and _lets_out(model, target) and not _tells_of_errors(model, target):
                yield call.lineno, "nobody reads the {} of {}.{}({}): an error in {}() is kept inside and never seen, {}() goes on as if all the work was done".format(
                    "results" if way == "map" else "future", base.dotted_text(call.func.value) or pool, way, ast.unparse(call.args[0])[:40], target.name, function.name)


def _awaited_pools(own):
    """Names of the pools whose work this function waits for: with ThreadPoolExecutor() as pool, with pool, pool.shutdown()."""
    made = {target.id for node in own if isinstance(node, (ast.Assign, ast.AnnAssign)) and _is_pool(node.value)
            for target in (node.targets if isinstance(node, ast.Assign) else [node.target]) if isinstance(target, ast.Name)}
    held = set()
    for node in own:
        for item in node.items if isinstance(node, ast.With) else ():
            if _is_pool(item.context_expr) and isinstance(item.optional_vars, ast.Name):
                held.add(item.optional_vars.id)
            elif getattr(item.context_expr, "id", None) in made:
                held |= {item.context_expr.id} | ({item.optional_vars.id} if isinstance(item.optional_vars, ast.Name) else set())
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and getattr(node.func.value, "id", None) in made and (
                node.func.attr == "shutdown" and not any(isinstance(item, ast.Constant) and item.value is False for item in node.args[:1] + [word.value for word in node.keywords if word.arg == "wait"])
                or node.func.attr == "join"):
            held.add(node.func.value.id)
    return held


def _is_pool(node):
    return isinstance(node, ast.Call) and flow_module.last_name(node.func) in POOLS | {"Pool"}


def _is_process_pool(function, name):
    """map() of multiprocessing.Pool waits for the results and raises the error itself."""
    own = list(base.own_nodes(function))
    given = [(item.context_expr, item.optional_vars) for node in own if isinstance(node, ast.With) for item in node.items]
    given += [(node.value, target) for node in own if isinstance(node, (ast.Assign, ast.AnnAssign)) for target in (node.targets if isinstance(node, ast.Assign) else [node.target])]
    return any(isinstance(value, ast.Call) and flow_module.last_name(value.func) == "Pool" and getattr(target, "id", None) == name for value, target in given)


def dropped_errors(model, file):
    """await asyncio.gather(*(load(url) for url in urls), return_exceptions=True) as a statement: the errors come back as a list that nobody takes."""
    for function in [node for node in ast.walk(model.tree(file)) if isinstance(node, base.FUNCTION_NODES)]:
        own = list(base.own_nodes(function))
        for statement in own:
            call = statement.value.value if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Await) else None
            if not isinstance(call, ast.Call) or flow_module.last_name(call.func) != "gather" or base.constant_value(base.keyword_value(call, "return_exceptions")) is not True:
                continue
            names = {item.id for argument in call.args for item in ast.walk(argument) if isinstance(item, ast.Name)}
            if any(isinstance(node, ast.Call) and flow_module.last_name(node.func) in ("cancel", "add_done_callback") for node in own) \
                    or any(isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in names and node.lineno > call.end_lineno and _is_task_list(own, node.id) for node in own):
                continue   # stopped on purpose, or the tasks are asked one by one later
            if any(isinstance(node, ast.Await) and isinstance(node.value, ast.Name) and node.value.id in names for node in own):
                continue   # one of them is waited for alone, its error comes there
            for made in _started(call, own):
                target = _function_of(model, made.func, file) if not ENDS_WORK.search(function.name + " " + (flow_module.last_name(made.func) or "")) else None
                if target is not None and isinstance(target.node, ast.AsyncFunctionDef) and _lets_out(model, target) and not _tells_of_errors(model, target, waited_only=True):
                    yield call.lineno, "gather(return_exceptions=True) gives the errors back as a list and nobody takes it: an error in {}() is neither raised nor logged, {}() goes on as if all the work was done".format(
                        target.name, function.name)
                    break


def _is_task_list(own, name):
    """tasks = [...]: a list of coroutines or tasks, not the data they are made of."""
    return any(isinstance(node, ast.Assign) and any(getattr(target, "id", None) == name for target in node.targets) and isinstance(node.value, (ast.List, ast.ListComp, ast.Dict, ast.DictComp, ast.Set, ast.SetComp))
               and not (isinstance(node.value, ast.ListComp) and not isinstance(node.value.elt, ast.Call)) for node in own)


def _started(gather, own):
    """The calls of coroutines given to gather(): as they stand, in a comprehension, or put into a list in this function."""
    for argument in gather.args:
        value = argument.value if isinstance(argument, ast.Starred) else argument
        values = [value]
        if isinstance(value, ast.Name):
            values = [node.value for node in own if isinstance(node, ast.Assign) and any(getattr(target, "id", None) == value.id for target in node.targets)]
            values += [item for node in own if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "append" and getattr(node.func.value, "id", None) == value.id for item in node.args]
        for one in values:
            for item in [one.elt] if isinstance(one, (ast.ListComp, ast.GeneratorExp)) else one.elts if isinstance(one, (ast.List, ast.Tuple)) else [one]:
                while isinstance(item, ast.Call) and flow_module.last_name(item.func) in ("create_task", "ensure_future", "wait_for", "shield") and item.args:
                    item = item.args[0]
                if isinstance(item, ast.Call):
                    yield item


def _tells_of_errors(model, target, step=0, waited_only=False):
    """The function, or one that it calls, has a try of its own: somebody has thought of the errors there, what is left outside of it seldom fails.
    waited_only: only the calls behind await are followed, a coroutine calls many small helpers."""
    own = list(base.own_nodes(target.node))
    waited = {id(item) for node in own if isinstance(node, ast.Await) for item in ast.walk(node)} if waited_only else None
    for node in own:
        if isinstance(node, ast.Try) and any(not waited_only and not _only_of_values(handler) or handler.type is None or BROAD & {flow_module.last_name(one) for one in getattr(handler.type, "elts", [handler.type])} for handler in node.handlers) \
                and not all(isinstance(handler.body[-1], ast.Raise) for handler in node.handlers):
            return True
        if step < 3 and isinstance(node, ast.Call) and (waited is None or id(node) in waited):
            inner = _function_of(model, node.func, target.file)
            if inner is not None and _tells_of_errors(model, inner, step + 1, waited_only):
                return True
    return False


def _only_of_values(handler):
    """except ValueError: a value that cannot be read, nothing about the work itself."""
    return handler.type is not None and {flow_module.last_name(one) for one in getattr(handler.type, "elts", [handler.type])} <= OF_VALUES


def _lets_out(model, target, step=0):
    """A call of the function that can fail stands outside every try that keeps all errors, and goes further than to a function that keeps its own."""
    function = target.node
    if any(base.dotted_text(decorator) not in ("staticmethod", "classmethod") for decorator in function.decorator_list):
        return False   # a decorator may keep the errors
    kept = {id(item) for node in ast.walk(function) if isinstance(node, ast.Try) and any(
        (handler.type is None or BROAD & {flow_module.last_name(one) for one in getattr(handler.type, "elts", [handler.type])}) and not any(isinstance(item, ast.Raise) for item in ast.walk(handler))
        for handler in node.handlers) for statement in node.body + node.handlers for item in ast.walk(statement)}
    kept |= {id(item) for node in ast.walk(function) if isinstance(node, (ast.With, ast.AsyncWith)) and any("suppress" in ast.unparse(item.context_expr) for item in node.items) for item in ast.walk(node)}
    waited = {id(node.value) for node in base.own_nodes(function) if isinstance(node, ast.Await)}
    for node in base.own_nodes(function):
        if not isinstance(node, ast.Call) or id(node) in kept or flow_module.last_name(node.func) in CANNOT_FAIL and not waits(model, node, target.file) or isinstance(function, ast.AsyncFunctionDef) and id(node) not in waited:
            continue
        inner = _function_of(model, node.func, target.file) if step < 2 else None
        if inner is None or _lets_out(model, inner, step + 1):
            return True
    return False


def _function_of(model, node, file):
    found = model.resolve(node, file) if base.dotted_text(node) else None
    if getattr(found, "node", None) is None or not isinstance(found.node, base.FUNCTION_NODES):
        kind = model.type_of(node, file) if base.dotted_text(node) else None
        found = getattr(kind, "definition", None) if kind is not None and kind.kind == "function" else None
    return found if isinstance(getattr(found, "node", None), base.FUNCTION_NODES) else None
