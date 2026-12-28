"""Calls to other services inside an open transaction, and loops that try a failing call again without a pause."""
import re

from raccode.core import CHECK, MIGRATION_FILE_PATTERN, is_silent_rule, is_test_file, sub_rule_of
from raccode.facts import is_atomic_context
from raccode.flow import api as flow_module
from raccode.model import base
from raccode.model.branches import apart
from raccode.model.network import is_harmless_twice, waits
from raccode.model.reach import contexts
from raccode.shared import project_model
from raccode.syntax import ast

ROW_WRITES = {"save", "asave", "create", "acreate", "update", "aupdate", "bulk_create", "bulk_update", "get_or_create", "update_or_create", "delete", "adelete"}
TAKES_NEXT = re.compile(r"sleep|wait|backoff|pause|delay|retry|input|prompt|ask|recv|receive|read|accept|poll|pop|dequeue|get_nowait|next|consume|select|watch|throttle|limit|attempt|count|tries", re.I)
LASTING_ERRORS = {"Exception", "BaseException", "OSError", "IOError", "ConnectionError", "TimeoutError", "RequestException", "HTTPError", "Timeout", "OperationalError", "ClientError"}
OPEN_FIXES = {
    "effect-before-rollback": "send it after the commit: transaction.on_commit(lambda: ...), or save first and call outside of the transaction, with an idempotency key",
    "lock-held-while-waiting": "ask the service before the transaction, then lock the row, check it again and write"}
PAUSE_FIX = "limit the attempts and wait between them: for attempt in range(5): try ... except ...: time.sleep(2 ** attempt); after the last one let the error through"


def check_open_calls(file_path, changed_lines, findings):
    """EXTERNAL_IN_TRANSACTION: see OPEN_FIXES for its kinds."""
    if is_silent_rule("EXTERNAL_IN_TRANSACTION/effect-before-rollback", "EXTERNAL_IN_TRANSACTION/lock-held-while-waiting") or is_test_file(file_path) or MIGRATION_FILE_PATTERN.search(file_path) or "/management/" in "/" + file_path:
        return
    model = project_model()
    if not model.django.used or model.tree(file_path) is None or "atomic" not in model.source(file_path):
        return
    for line, sub_rule, message in OpenCalls(model, file_path).find():
        if line in changed_lines:
            findings.add(CHECK, file_path, line, "EXTERNAL_IN_TRANSACTION", message, OPEN_FIXES[sub_rule], sub_rule=sub_rule_of("EXTERNAL_IN_TRANSACTION", sub_rule))


class OpenCalls:
    def __init__(self, model, file):
        self.model, self.file = model, file
        self.parent = {id(child): parent for child, parent in base.parent_pairs(model.tree(file))}

    def find(self):
        for function in [node for node in ast.walk(self.model.tree(self.file)) if isinstance(node, base.FUNCTION_NODES)]:
            bodies = [function.body] if any(is_atomic_context(item) for item in function.decorator_list) else [
                node.body for node in base.own_nodes(function) if isinstance(node, (ast.With, ast.AsyncWith)) and any(is_atomic_context(item.context_expr) for item in node.items)]
            info = self.model.function_info(function, self.file) if bodies else None
            for body in bodies if info is not None else ():
                found = self._in_transaction(info, body)
                if found is not None:
                    yield found

    def _in_transaction(self, info, body):
        nodes = sorted((node for statement in body for node in self._now(statement) if isinstance(node, ast.Call)), key=lambda item: item.lineno)
        writes = [node for node in nodes if isinstance(node.func, ast.Attribute) and node.func.attr in ROW_WRITES and self._is_of_rows(node)]
        locks = [node for node in nodes if isinstance(node.func, ast.Attribute) and node.func.attr == "select_for_update" and not any(base.keyword_value(node, option) for option in ("skip_locked", "nowait"))
                 and not self._is_own_row(node)]
        if any(isinstance(node.func, ast.Attribute) and node.func.attr == "select_for_update" and base.keyword_value(node, "skip_locked") for node in nodes):
            return None   # a queue in the table: a failed row is taken and sent once more, that is its way of working
        for call in nodes:
            sent = waits(self.model, call, self.file)
            if not sent:
                continue
            later = next((node for node in writes if node.lineno > call.lineno and not apart(self.parent, call, node)), None)
            if sent[1] != "read" and later is not None and not is_harmless_twice(sent[0]):
                return call.lineno, "effect-before-rollback", "{} is sent while the transaction is open, and {}() at line {} still writes: when that fails, the rows are rolled back and " \
                    "the other side keeps what it got".format(sent[0], base.dotted_text(later.func) or later.func.attr, later.lineno)
            lock = next((node for node in locks if node.lineno < call.lineno and not apart(self.parent, node, call)), None)
            # a change over there may need the lock: nobody sends it twice
            if lock is not None and sent[1] != "change" and "request" in contexts(self.model, info, self.file):
                return call.lineno, "lock-held-while-waiting", "{} waits for an answer while the rows locked at line {} stay locked: every other request for them waits as long, " \
                    "a slow service stops them all".format(sent[0], lock.lineno)
        return None

    def _is_own_row(self, lock):
        """select_for_update().get(pk=request.user.pk): only the requests of the same person wait."""
        chain = self.parent.get(id(self.parent.get(id(lock))))
        return isinstance(chain, ast.Call) and any(re.search(r"^(?:self\.request\.|request\.|info\.context\.)?user(?:\.(?:pk|id))?$", ast.unparse(keyword.value)) for keyword in chain.keywords if keyword.arg in ("pk", "id", "user", "user_id", "owner"))

    def _is_of_rows(self, call):
        found = self.model.type_of(call.func.value, self.file)
        return found is not None and self.model.django.model(found) is not None

    @staticmethod
    def _now(statement):
        """Nodes that run now: not in a lambda, a nested function or on_commit()."""
        pending = [statement]
        while pending:
            node = pending.pop()
            if isinstance(node, (ast.Lambda, *base.FUNCTION_NODES, ast.ClassDef)) or isinstance(node, ast.Call) and "on_commit" in ast.unparse(node.func):
                continue
            yield node
            pending.extend(ast.iter_child_nodes(node))


def check_retry_without_pause(file_path, changed_lines, findings):
    """UNBOUNDED_RETRY/retry-without-pause: while True: try: send() except Exception: log()"""
    if is_silent_rule("UNBOUNDED_RETRY/retry-without-pause") or is_test_file(file_path):
        return
    tree = project_model().tree(file_path)
    for loop in ast.walk(tree) if tree is not None else ():
        if not isinstance(loop, ast.While) or not any(line in changed_lines for line in range(loop.lineno, loop.end_lineno + 1)):
            continue
        found = endless_attempt(loop)
        if found is not None:
            findings.add(CHECK, file_path, found[0], "UNBOUNDED_RETRY", "{} is tried again at once after every {}, without a limit and without a pause: while the error lasts, the loop takes the "
                         "whole processor, fills the log and never ends".format(found[1], found[2]), PAUSE_FIX, sub_rule=sub_rule_of("UNBOUNDED_RETRY", "retry-without-pause"))


def endless_attempt(loop):
    """(line, text of the call, name of the error) of a loop whose only way out is the success of the same call."""
    tries = [item for item in loop.body if isinstance(item, ast.Try)]
    if len(tries) != 1 or not _runs_until_success(loop, tries[0]):
        return None
    names = [flow_module.last_name(node.func) or "" for node in ast.walk(loop) if isinstance(node, ast.Call)]
    if any(isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get" and not node.args for node in ast.walk(loop)):   # queue.get() waits for the next one
        return None
    if any(TAKES_NEXT.search(name) for name in names) or any(isinstance(node, (ast.AugAssign, ast.Yield, ast.YieldFrom)) for node in ast.walk(loop)):
        return None
    for handler in tries[0].handlers:
        errors = _errors_of(handler)
        if any(_has_waited(node) for statement in tries[0].body for node in ast.walk(statement) if isinstance(node, ast.Call)):
            errors -= {"Timeout", "TimeoutError"}   # the call itself has waited
        if errors & LASTING_ERRORS and not any(isinstance(node, (ast.Raise, ast.Return, ast.Break)) or isinstance(node, ast.Call) and flow_module.last_name(node.func) in ("exit", "_exit", "quit", "abort")
                                               for node in ast.walk(handler)):
            if any(isinstance(node, (ast.Assign, ast.AnnAssign)) for node in ast.walk(handler)):   # the next attempt is another one
                return None
            call = next((node for statement in tries[0].body for node in ast.walk(statement) if isinstance(node, ast.Call)), None)
            if call is not None:
                return loop.lineno, "{}()".format(base.dotted_text(call.func) or flow_module.last_name(call.func)), sorted(errors & LASTING_ERRORS)[0]
    return None


def _has_waited(call):
    """The call pauses before its TimeoutError: a limit in seconds that is neither 0 nor None."""
    name, limit = flow_module.last_name(call.func), base.keyword_value(call, "timeout")
    if limit is None and name in ("result", "exception", "get") and isinstance(call.func, ast.Attribute) and len(call.args) == 1:   # future.result(5), a job of a pool: job.get(5)
        limit = call.args[0]
        if name == "get" and not _is_number(limit) or isinstance(limit, ast.Constant) and not _is_number(limit):
            return False
    elif limit is None and name in ("wait_for", "timeout", "fail_after") and call.args:   # asyncio.wait_for(work(), 5), async with asyncio.timeout(5)
        limit = call.args[-1]
    return limit is not None and not (isinstance(limit, ast.Constant) and not limit.value)


def _is_number(node):
    return isinstance(node, ast.Constant) and type(node.value) in (int, float)


def _errors_of(handler):
    if handler.type is None:
        return {"Exception"}
    return {flow_module.last_name(item) for item in (handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type])}


def _runs_until_success(loop, attempt):
    """while True with break or return in the attempt, or while not done with done = True in it."""
    inside = [node for statement in attempt.body + attempt.orelse for node in ast.walk(statement)]
    if isinstance(loop.test, ast.Constant) and loop.test.value:
        return any(isinstance(node, (ast.Break, ast.Return)) for node in inside) or any(isinstance(item, (ast.Break, ast.Return)) for item in loop.body)
    names = {node.id for node in ast.walk(loop.test) if isinstance(node, ast.Name)}
    set_inside = {target.id for node in inside if isinstance(node, ast.Assign) for target in node.targets if isinstance(target, ast.Name)}
    return isinstance(loop.test, ast.UnaryOp) and isinstance(loop.test.op, ast.Not) and isinstance(loop.test.operand, ast.Name) and names <= set_inside
