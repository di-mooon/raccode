"""Tasks, webhooks and consumers: repeated delivery, order of events, the payload contract."""
import functools
import re

from raccode.core import CHECK, is_test_file
from raccode.syntax import (
    ast, attribute_chain, build_parent_map, called_name, class_base_names, is_constant_value, is_literal_text,
    iterate_functions, keyword_value, literal_value, node_source, own_nodes, parameter_names, subscript_key,
)
from raccode.shapes import body_without_docstring
from raccode.index import parsed_repository_file
from raccode.facts import (
    ENTRY_POINT_METHODS, HTTP_LIBRARIES, MAIL_CALL_NAMES, MAXIMUM_LISTED_CALLERS, ROUTE_DECORATOR_METHODS,
    STATE_FIELD_PATTERN, VIEW_DECORATOR_NAMES, VIEW_REQUEST_PARAMETER, changed_functions, direct_outside_call,
    imported_from, is_task_decorator, is_view_class, module_file, name_uses, name_words,
)

WEBHOOK_NAME_PATTERN = re.compile(r"(?i)(webhook|callback|_hook$|^hook|ipn|notification_handler|notify_url)")
STREAM_ACK_NAMES = {"xack", "xautoclaim", "xclaim", "basic_ack", "ack", "commit_offsets"}
RETRY_TASK_KEYWORDS = {"autoretry_for", "acks_late", "max_retries", "retry_backoff"}


# send_webhook(), deliver_callback(): the code calls the other side, it is not called by it
OUTGOING_NAME_PATTERN = re.compile(r"(?:send|deliver|dispatch|trigger|fire|emit)_")


def is_serializer_class(class_node):
    """A serializer describes a record (WebhookWriteSerializer.create makes the webhook row); it receives no deliveries."""
    return any(attribute_chain(base)[-1:] and attribute_chain(base)[-1].endswith("Serializer") for base in class_node.bases)


RECEIVER_DECORATOR_NAMES = VIEW_DECORATOR_NAMES | {"csrf_exempt", "receiver", "require_POST", "require_http_methods"}


def receives_requests(function_node, class_node):
    """The framework calls it with a delivery: a view (first parameter request, a method of a view class, a view or
    route decorator) or a signal receiver. A worker flush, a model method or a log helper named webhook/callback is
    not called by the provider."""
    parameters = [name for name in parameter_names(function_node) if name not in ("self", "cls")]
    if parameters[:1] == [VIEW_REQUEST_PARAMETER]:
        return True
    if class_node is not None and is_view_class(class_node) and function_node.name in ENTRY_POINT_METHODS:
        return True
    return any(RECEIVER_DECORATOR_NAMES.intersection(attribute_chain(decorator.func if isinstance(decorator, ast.Call)
                                                                     else decorator))
               or isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute)
               and decorator.func.attr in ROUTE_DECORATOR_METHODS for decorator in function_node.decorator_list)


def redelivered_kind(function_node, class_node, stream_handlers):
    """Why the other side may deliver this call again: a webhook, a task that retries, a stream consumer; '' if none."""
    decorators = function_node.decorator_list
    for decorator in decorators:
        if is_task_decorator(decorator) and isinstance(decorator, ast.Call) and (
                {keyword.arg for keyword in decorator.keywords} & RETRY_TASK_KEYWORDS):
            return "a task that Celery runs again (autoretry, acks_late)"
    if any(is_task_decorator(decorator) for decorator in decorators) and any(
            isinstance(node, ast.Call) and called_name(node) == "retry" for node in own_nodes(function_node)):
        return "a task that calls self.retry"
    if function_node.name in stream_handlers:
        return "a stream consumer (a message not acked in time is delivered again)"
    names = [] if OUTGOING_NAME_PATTERN.match(function_node.name) else [function_node.name]
    if class_node is not None and not is_serializer_class(class_node):
        names.append(class_node.name)
    if any(WEBHOOK_NAME_PATTERN.search(name) for name in names) and receives_requests(function_node, class_node) or any(
            attribute_chain(decorator)[-1:] == ["csrf_exempt"] for decorator in decorators):
        return "a webhook (the provider repeats a delivery that was slow or failed)"
    return ""


def stream_handler_names(syntax_tree):
    """Functions of the file a consumer loop calls before it acks the message (xack, basic_ack ...), and the loop."""
    names = set()
    for _, function_node, _ in iterate_functions(syntax_tree):
        calls = [node for node in own_nodes(function_node) if isinstance(node, ast.Call)]
        if any(called_name(call) in STREAM_ACK_NAMES for call in calls):
            names.add(function_node.name)
            names |= {called_name(call) for call in calls if isinstance(call.func, ast.Name)}
    return names


def has_duplicate_guard(function_node):
    """get_or_create, exists(), an IntegrityError handler, a state compared, or the row count of update() checked."""
    counted = set()
    for node in own_nodes(function_node):
        if isinstance(node, ast.Call) and called_name(node) in ("get_or_create", "update_or_create", "exists", "add"):
            return True
        if isinstance(node, ast.ExceptHandler) and node.type is not None and "IntegrityError" in ast.dump(node.type):
            return True
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and called_name(node.value) == "update":
            counted |= {target.id for target in node.targets if isinstance(target, ast.Name)}
        if isinstance(node, ast.Compare):
            for side in [node.left] + list(node.comparators):
                if isinstance(side, ast.Attribute) and STATE_FIELD_PATTERN.match(side.attr):
                    return True
    return any(isinstance(node, ast.Name) and node.id in counted and isinstance(node.ctx, ast.Load)
               for node in own_nodes(function_node))


def repeated_effect(function_node):
    """(line, text) of the first effect a second run repeats: a new row, an F() increment, an e-mail."""
    for node in sorted((node for node in own_nodes(function_node) if isinstance(node, ast.Call)), key=lambda item: item.lineno):
        name = called_name(node)
        chain = attribute_chain(node.func)
        if name in ("create", "bulk_create") and "objects" in chain:
            return node.lineno, ".".join(chain) + "() adds a row"
        if name == "update" and any(isinstance(keyword.value, ast.BinOp) and "'F'" in ast.dump(keyword.value)
                                    for keyword in node.keywords):
            return node.lineno, ".".join(chain) + "() adds to a number again"
        if direct_outside_call(node) == "an e-mail" or name in MAIL_CALL_NAMES:   # entry.send_mail(): a model's own
            return node.lineno, ".".join(chain) + "() sends the e-mail again"      # mail method sends it as well
    return None


def is_single_final_effect(function_node, effect_line):
    """send_email_task: message = build(...); message.send(): the one effect is the last statement, outside a loop. A
    retry comes from that call failing, so the e-mail was not sent: nothing is done twice."""
    body = body_without_docstring(function_node)
    if not body:
        return False
    last = body[-1]
    first_line, last_line = last.lineno, getattr(last, "end_lineno", last.lineno)
    return first_line <= effect_line <= last_line and isinstance(last, (ast.Expr, ast.Return, ast.Assign))


def check_idempotent_handlers(file_path, syntax_tree, changed_lines, findings):
    """NON_IDEMPOTENT_HANDLER: a webhook, a retried task or a stream consumer that adds a row, adds to a number or
    sends mail with no guard against the same delivery coming twice; an idempotency key written to the cache only
    after the work."""
    stream_handlers = stream_handler_names(syntax_tree)
    classes = {id(child): node for node in ast.walk(syntax_tree) if isinstance(node, ast.ClassDef)
               for child in node.body}
    for _, function_node in changed_functions(syntax_tree, changed_lines):
        kind = redelivered_kind(function_node, classes.get(id(function_node)), stream_handlers)
        effect = repeated_effect(function_node) if kind else None
        if effect and not has_duplicate_guard(function_node) and not is_single_final_effect(function_node, effect[0]):
            findings.add(CHECK, file_path, effect[0], "NON_IDEMPOTENT_HANDLER",
                         "{} is {}, and {}: a second delivery of the same event does it twice (a second row, "
                         "counter step or e-mail).".format(function_node.name, kind, effect[1]),
                         "record the event id under a unique constraint first (get_or_create, IntegrityError) or "
                         "move the state with filter(status=OLD).update(status=NEW) and stop when it returns 0",
                         sub_rule="repeated-effect")
        idempotency_names = {target.id for node in own_nodes(function_node) if isinstance(node, ast.Assign)
                             and re.search(r"(?i)idempot", ast.dump(node.value) + "".join(
                                 target.id for target in node.targets if isinstance(target, ast.Name)))
                             for target in node.targets if isinstance(target, ast.Name)}
        idempotency_names |= {name for node in own_nodes(function_node) if isinstance(node, ast.Assign)
                              for name in [target.id for target in node.targets if isinstance(target, ast.Name)]
                              if any(isinstance(item, ast.Name) and item.id in idempotency_names
                                     for item in ast.walk(node.value))}   # cache_key = f'idem:{key}'
        read_keys = {}
        for node in sorted((node for node in own_nodes(function_node) if isinstance(node, ast.Call)), key=lambda item: item.lineno):
            chain = attribute_chain(node.func)
            if chain[:1] != ["cache"] or not node.args or not isinstance(node.args[0], ast.Name):
                continue
            key_name = node.args[0].id
            if key_name not in idempotency_names:
                continue
            if called_name(node) == "add":
                idempotency_names.discard(key_name)   # claimed before the work
            elif called_name(node) == "get":
                read_keys.setdefault(key_name, node.lineno)
            elif called_name(node) == "set" and key_name in read_keys and node.lineno in changed_lines and any(
                    isinstance(item, ast.Call) and read_keys[key_name] < item.lineno < node.lineno
                    and item is not node and called_name(item) not in ("get", "Response", "is_valid")
                    for item in own_nodes(function_node)):
                findings.add(CHECK, file_path, node.lineno, "NON_IDEMPOTENT_HANDLER",
                             "the key {} is read at line {} and written only here, after the work: a retry with the "
                             "same key that arrives while the first request runs finds nothing and does the work "
                             "again.".format(key_name, read_keys[key_name]),
                             "claim the key before the work with cache.add(key, 'in progress', timeout) and stop "
                             "when it returns False; store the answer after the work", sub_rule="key-saved-after-work")


QUEUE_CALL_NAMES = {"delay", "apply_async", "s", "si", "signature"}


def positional_parameters(function_node):
    names = [argument.arg for argument in function_node.args.posonlyargs + function_node.args.args]
    return names[1:] if names[:1] in (["self"], ["cls"]) else names


def argument_name(node):
    """Last name of an argument: email -> email, order.pk -> pk, request.user.email -> email."""
    chain = attribute_chain(node) if isinstance(node, (ast.Name, ast.Attribute)) else []
    return chain[-1] if chain else ""


def positional_arguments(call_node, function_name):
    """Positional arguments that reach the function: f(a, b), f.delay(a, b), f.apply_async((a, b)) / args=[...]."""
    chain = attribute_chain(call_node.func)
    if chain[-1:] == [function_name]:
        return call_node.args
    if len(chain) >= 2 and chain[-2] == function_name and chain[-1] in QUEUE_CALL_NAMES:
        if chain[-1] == "apply_async":
            packed = keyword_value(call_node, "args") or (call_node.args[0] if call_node.args else None)
            return list(packed.elts) if isinstance(packed, (ast.Tuple, ast.List)) else []
        return call_node.args
    return []


def report_reordered_parameters(file_path, function_node, old_names, new_names, findings, owner_class=""):
    """Callers whose positional argument has the name of another parameter of the new order. A method like __init__
    is called by that name only as super().__init__(...) of a subclass: the same call in an unrelated class goes to
    its own parent."""
    wrong = []
    is_dunder = function_node.name.startswith("__") and function_node.name.endswith("__")
    for caller_file in sorted({use[0] for use in name_uses(function_node.name)}):
        caller_tree = parsed_repository_file(caller_file)
        if caller_tree is None or is_test_file(caller_file):
            continue
        subclass_calls = {id(item) for class_node in ast.walk(caller_tree) if isinstance(class_node, ast.ClassDef)
                          and owner_class in class_base_names(class_node) for item in ast.walk(class_node)}
        for node in ast.walk(caller_tree):
            if not isinstance(node, ast.Call) or is_dunder and id(node) not in subclass_calls:
                continue
            for position, argument in enumerate(positional_arguments(node, function_node.name)):
                name = argument_name(argument)
                if position < len(new_names) and name in new_names and new_names.index(name) != position:
                    wrong.append("{}:{} passes {} as argument {} ({} now)".format(
                        caller_file, node.lineno, name, position + 1, new_names[position]))
                    break
    if wrong:
        findings.add(CHECK, file_path, function_node.lineno, "TASK_CONTRACT",
                     "{} changed the order of its parameters ({} -> {}), and callers still pass them by position in the "
                     "old order: {}. The values land in the wrong parameters (a queued task gets them only when it "
                     "runs).".format(function_node.name, ", ".join(old_names), ", ".join(new_names),
                                     "; ".join(wrong[:MAXIMUM_LISTED_CALLERS])),
                     "make the parameters keyword-only (*, ...) and pass them by name in every caller",
                     sub_rule="parameters-reordered")


def dict_keys(node):
    """Top-level text keys of a dict literal; None when it is not a dict literal or a key is not text."""
    if not isinstance(node, ast.Dict) or any(key is None or not is_literal_text(key) for key in node.keys):
        return None
    return {literal_value(key) for key in node.keys}


def read_keys(function_node, parameter):
    """Keys the function reads from its parameter: payload['x'], payload.get('x')."""
    keys = {}
    for node in own_nodes(function_node):
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name) and node.value.id == parameter:
            key = subscript_key(node)
            if is_literal_text(key):
                keys.setdefault(literal_value(key), node.lineno)
        elif (isinstance(node, ast.Call) and called_name(node) == "get" and node.args and is_literal_text(node.args[0])
              and attribute_chain(node.func)[:1] == [parameter] and len(attribute_chain(node.func)) == 2):
            keys.setdefault(literal_value(node.args[0]), node.lineno)
    return keys


def task_definition(task_name, file_path, syntax_tree, imports):
    """(file, function node) of a task named in this file: defined here or imported from a module of the project."""
    for _, function_node, is_module_level in iterate_functions(syntax_tree):
        if is_module_level and function_node.name == task_name:
            return file_path, function_node
    if task_name in imports:
        module, imported = imports[task_name]
        target = module_file(module)
        target_tree = parsed_repository_file(target) if target else None
        for _, function_node, is_module_level in iterate_functions(target_tree) if target_tree is not None else []:
            if is_module_level and function_node.name == imported:
                return target, function_node
    return None, None


def check_task_payloads(file_path, syntax_tree, changed_lines, findings):
    """TASK_CONTRACT: a dict sent to a queued task (directly, through a variable or a function of this file that
    builds it) has no key the task reads from that parameter."""
    imports = imported_from(syntax_tree)
    builders = {}   # function of this file -> (line, keys) of the dict it returns
    for _, function_node, is_module_level in iterate_functions(syntax_tree):
        returned = [node for node in own_nodes(function_node) if isinstance(node, ast.Return) and node.value is not None]
        if is_module_level and len(returned) == 1 and dict_keys(returned[0].value) is not None:
            builders[function_node.name] = (returned[0].value.lineno, dict_keys(returned[0].value), function_node)
    for _, function_node, _ in iterate_functions(syntax_tree):
        assigned = {}
        for node in sorted((node for node in ast.walk(function_node) if isinstance(node, (ast.Assign, ast.Call))),
                           key=lambda item: item.lineno):
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                assigned[node.targets[0].id] = node.value
                continue
            chain = attribute_chain(node.func) if isinstance(node, ast.Call) else []
            if len(chain) != 2 or chain[1] not in ("delay", "apply_async") or not node.args:
                continue
            sent = node.args[0] if chain[1] == "delay" else (node.args[0].elts[0] if isinstance(
                node.args[0], (ast.Tuple, ast.List)) and node.args[0].elts else None)
            sent = assigned.get(sent.id, sent) if isinstance(sent, ast.Name) else sent
            if isinstance(sent, ast.Call) and called_name(sent) in builders and isinstance(sent.func, ast.Name):
                line_number, keys, _ = builders[called_name(sent)]
            elif sent is not None and dict_keys(sent) is not None:
                line_number, keys = sent.lineno, dict_keys(sent)
            else:
                continue
            task_file, task_node = task_definition(chain[0], file_path, syntax_tree, imports)
            parameters = positional_parameters(task_node) if task_node is not None else []
            if not parameters or line_number not in changed_lines and node.lineno not in changed_lines:
                continue
            missing = {key: line for key, line in read_keys(task_node, parameters[0]).items() if key not in keys}
            if missing:
                findings.add(CHECK, file_path, line_number, "TASK_CONTRACT",
                             "the dict sent to {} has keys {}, but the task reads {} from {} ({}:{}): every run fails "
                             "with KeyError or works on None.".format(
                                 chain[0], ", ".join(sorted(keys)) or "none", ", ".join(sorted(missing)), parameters[0],
                                 task_file, min(missing.values())),
                             "change the task and the sender together, or send a shared dataclass/serializer both use",
                             sub_rule="payload-keys-missing")


DISPLAY_CALL_PATTERN = re.compile(r"^get_\w+_display$")
SIGNATURE_CALL_NAMES = {"delay", "apply_async", "s", "si", "signature"}
# words of a call that shows a text to people (mail, a message, a template, a log line) and of a task name
PEOPLE_CALL_WORDS = {"mail", "email", "sms", "notify", "notification", "message", "telegram", "slack", "render",
                     "template", "letter", "alert", "info", "warning", "debug", "error", "exception", "log", "print"}
SYSTEM_TASK_WORDS = {"crm", "api", "sync", "export", "webhook", "erp", "bitrix", "integration", "partner", "external"}
PEOPLE_TASK_WORDS = PEOPLE_CALL_WORDS | {"send", "push"}


def is_display_call(node):
    return isinstance(node, ast.Call) and bool(DISPLAY_CALL_PATTERN.match(called_name(node) or ""))


def sent_arguments(call_node):
    """(position or keyword name, value) of the arguments a delay/apply_async/s/si/signature call gives the task."""
    method = attribute_chain(call_node.func)[-1]
    if method != "apply_async":
        return list(enumerate(call_node.args)) + [(keyword.arg, keyword.value) for keyword in call_node.keywords
                                                   if keyword.arg]
    packed = keyword_value(call_node, "args") or (call_node.args[0] if call_node.args else None)
    named = keyword_value(call_node, "kwargs") or (call_node.args[1] if len(call_node.args) > 1 else None)
    sent = list(enumerate(packed.elts)) if isinstance(packed, (ast.Tuple, ast.List)) else []
    if isinstance(named, ast.Dict):
        sent += [(literal_value(key), value) for key, value in zip(named.keys, named.values) if is_literal_text(key)]
    return sent


ORM_SINK_METHODS = {"filter", "exclude", "get", "update", "create", "get_or_create", "update_or_create"}
CODE_COMPARE_OPERATORS = (ast.Eq, ast.NotEq, ast.In, ast.NotIn)


CODE_TEXT_PATTERN = re.compile(r"^([a-z0-9_\-]+|[A-Z0-9_]+)$")   # 'sent', 'in_progress', 'NEW'; not 'Shipped', 'Sent today'
CODE_KEY_PATTERN = re.compile(r"(?i)^(status|state|stage|step|code|type|kind|[a-z0-9_]+_(status|state|stage|code|type|kind))$")
CHOICES_CLASS_PATTERN = re.compile(r"(?i)(status|state|stage|choice|type|kind)")


def is_code_key(name):
    """status, order_state, status__in, kind: a field, lookup or payload key that holds a code; title, text: not."""
    return isinstance(name, str) and bool(CODE_KEY_PATTERN.match(name.split("__")[0]))


def literal_dict_names(task_node):
    """Variables of the task assigned a dict literal keyed by codes: stages = {'new': 'lead'}; not a dict keyed by
    labels (icons = {'Shipped': '[box]'}), which is right for a label."""
    return {node.targets[0].id for node in ast.walk(task_node) if isinstance(node, ast.Assign) and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name) and isinstance(node.value, ast.Dict) and node.value.keys
            and all(key is not None and is_code_constant(key) for key in node.value.keys)}


def is_code_constant(node):
    """'sent', ('sent', 'new'), Order.Statuses.SENT, SENT: a value the label would be compared with as a code. A human
    text ('Shipped', 'Shipped order') is not: comparing a label with a label is right."""
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return bool(node.elts) and all(is_code_constant(item) for item in node.elts)
    if isinstance(node, ast.Name):
        return node.id.isupper()
    if is_literal_text(node):
        return bool(CODE_TEXT_PATTERN.match(literal_value(node)))
    return isinstance(node, ast.Attribute)


def is_api_call(call):
    """requests.post(...), httpx.patch(...), client.update_deal(...), crm.send(...): a call that sends data out."""
    chain = attribute_chain(call.func)
    words = set().union(*(name_words(part) for part in chain)) if chain else set()
    return bool(chain) and (chain[0] in HTTP_LIBRARIES or bool(words & (SYSTEM_TASK_WORDS | {"client", "session"})))


def payload_names(task_node, parents):
    """Dict variables of the task used only as keyword arguments of calls that send data out (json=payload)."""
    names = {}
    for node in ast.walk(task_node):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            parent = parents.get(node)
            sent = (isinstance(parent, ast.keyword) and isinstance(parents.get(parent), ast.Call)
                    and is_api_call(parents[parent]))
            names[node.id] = names.get(node.id, True) and sent
    return {name for name, only_sent in names.items() if only_sent}


def code_sink(use, parents, task_node, payloads):
    """True when this use treats the value as a code: compared with a code constant, matched by case, looked up
    in a constant or dict-literal mapping (STAGES[x], stages.get(x)), getattr(Order.Statuses, x), and, for a
    state-like field or key only (status, stage, code, kind...), an ORM filter/update/create keyword,
    obj.status = value then obj.save(), or a payload of a call that sends data out (directly, or in a dict
    variable that only goes there). A text field or key (title, text, message) is not a sink."""
    parent = parents.get(use)
    if isinstance(parent, ast.Compare) and all(isinstance(op, CODE_COMPARE_OPERATORS) for op in parent.ops):
        others = [side for side in [parent.left] + list(parent.comparators) if side is not use]
        return bool(others) and all(is_code_constant(side) for side in others)
    if isinstance(parent, ast.Match) and use is parent.subject:
        return True
    if (isinstance(parent, ast.Subscript) and use is parent.slice or isinstance(parent, ast.Call) and use in parent.args
            and called_name(parent) == "get" and len(attribute_chain(parent.func)) == 2):
        mapping = parent.value if isinstance(parent, ast.Subscript) else parent.func.value
        return isinstance(mapping, ast.Name) and (mapping.id.isupper() or mapping.id in literal_dict_names(task_node))
    if (isinstance(parent, ast.Call) and called_name(parent) == "getattr" and len(parent.args) >= 2
            and use is parent.args[1]):   # getattr(Order.Statuses, value)
        owner = attribute_chain(parent.args[0])
        return bool(owner) and bool(CHOICES_CLASS_PATTERN.search(owner[-1]))
    if isinstance(parent, ast.keyword) and isinstance(parents.get(parent), ast.Call):
        call = parents[parent]
        return is_code_key(parent.arg) and (called_name(call) in ORM_SINK_METHODS or is_api_call(call))
    if isinstance(parent, ast.Assign) and use is parent.value and len(parent.targets) == 1:
        target = parent.targets[0]
        if isinstance(target, ast.Attribute) and is_code_key(target.attr):
            owner = attribute_chain(target.value)
            return any(isinstance(node, ast.Call) and called_name(node) in ("save", "asave")
                       and attribute_chain(node.func)[:-1] == owner for node in ast.walk(task_node))
        return False
    if isinstance(parent, ast.Dict) and use in parent.values:
        key = parent.keys[parent.values.index(use)]
        if not (key is not None and is_literal_text(key) and is_code_key(literal_value(key))):
            return False   # {'text': value}, {**other}: a text or an unknown key
        holder = parents.get(parent)
        if isinstance(holder, ast.keyword) and isinstance(parents.get(holder), ast.Call):
            return is_api_call(parents[holder])
        return (isinstance(holder, ast.Assign) and len(holder.targets) == 1 and isinstance(holder.targets[0], ast.Name)
                and holder.targets[0].id in payloads)
    return False


LOG_METHOD_NAMES = {"debug", "info", "warning", "warn", "error", "exception", "critical"}


def in_log_call(use, parents):
    """An argument of logger.info(...) / logging.warning(...): a line for developers, neither for people nor a code."""
    parent = parents.get(use)
    chain = attribute_chain(parent.func) if isinstance(parent, ast.Call) and use in parent.args else []
    return len(chain) == 2 and chain[1] in LOG_METHOD_NAMES and "log" in chain[0].lower()


def is_alias(use, parents):
    """x = parameter: the plain value under another name."""
    parent = parents.get(use)
    return (isinstance(parent, ast.Assign) and use is parent.value and len(parent.targets) == 1
            and isinstance(parent.targets[0], ast.Name))


def only_tested_for_truth(use, parents):
    """True for `if label:` / `if not label:` / `while label and ...`: the value is not compared, only tested."""
    node = use
    while node in parents and (isinstance(parents[node], ast.BoolOp)
                               or isinstance(parents[node], ast.UnaryOp) and isinstance(parents[node].op, ast.Not)):
        node = parents[node]
    parent = parents.get(node)
    return isinstance(parent, (ast.If, ast.While, ast.IfExp, ast.Assert)) and node is parent.test


def used_as_code(task_node, parameter):
    """True only when the task surely uses the parameter as a code: at least one use is a code sink (code_sink) and
    every other use is a pure alias (x = parameter), a bare truth test or a log line. Any other use (a helper or method call,
    a text, a template, a log, a return) means the check cannot be sure, so it stays silent."""
    parents = build_parent_map(task_node)
    payloads = payload_names(task_node, parents)
    names = {parameter}
    while True:
        grown = names | {parents[node].targets[0].id for node in ast.walk(task_node)
                         if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in names
                         and is_alias(node, parents)}
        if grown == names:
            break
        names = grown
    sinks = 0
    for use in ast.walk(task_node):
        if not (isinstance(use, ast.Name) and isinstance(use.ctx, ast.Load) and use.id in names):
            continue
        if code_sink(use, parents, task_node, payloads):
            sinks += 1
        elif not (is_alias(use, parents) or only_tested_for_truth(use, parents) or in_log_call(use, parents)):
            return False
    return sinks > 0


def label_goes_to_people(task_name, task_node, key):
    """Silent unless the task body surely uses the argument as a code; by the words of the task name only when the
    body is not found."""
    parameters = positional_parameters(task_node) if task_node is not None else []
    parameter = parameters[key] if isinstance(key, int) and key < len(parameters) else key if isinstance(key, str) else None
    if task_node is not None:
        return not (parameter and used_as_code(task_node, parameter))
    words = name_words(task_name)
    return not words & SYSTEM_TASK_WORDS and bool(words & PEOPLE_TASK_WORDS)


def check_display_labels_sent(file_path, syntax_tree, changed_lines, findings):
    """TASK_CONTRACT: the label of a choices field (get_<field>_display(), a text for people) passed as it is to a
    queued task (delay, apply_async, a signature s/si inside chain or group) that compares, stores or sends it on to
    a system instead of showing it to people."""
    imports = imported_from(syntax_tree)
    task_nodes = {}   # task name -> its definition or None, looked up once per file
    for qualified_name, function_node in changed_functions(syntax_tree, changed_lines):
        labels = {node.targets[0].id: node.lineno for node in ast.walk(function_node)
                  if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                  and is_display_call(node.value)}
        for node in ast.walk(function_node):
            chain = attribute_chain(node.func) if isinstance(node, ast.Call) else []
            if len(chain) < 2 or chain[-1] not in SIGNATURE_CALL_NAMES:
                continue
            for key, value in sent_arguments(node):
                values = [value] + (list(value.values) if isinstance(value, ast.Dict) else [])
                lines = [item.lineno for item in values if is_display_call(item)] + [
                    labels[item.id] for item in values if isinstance(item, ast.Name) and item.id in labels]
                if not lines or not (node.lineno in changed_lines or changed_lines.intersection(lines)):
                    continue
                if len(chain) == 2 and chain[0] not in task_nodes:
                    task_nodes[chain[0]] = task_definition(chain[0], file_path, syntax_tree, imports)[1]
                task_node = task_nodes.get(chain[0]) if len(chain) == 2 else None
                if label_goes_to_people(chain[-2], task_node, None if isinstance(value, ast.Dict) else key):
                    continue
                findings.add(CHECK, file_path, lines[0], "TASK_CONTRACT",
                             "{} sends the label of a choices field (get_..._display(), a text for people such as "
                             "'Shipped') to {}, which does not show it to people: code there compares or stores "
                             "codes ('shipped'), so the value never matches.".format(qualified_name, ".".join(chain)),
                             "send the code (the field itself) and turn it into a label only where people read it",
                             sub_rule="display-label-sent")
                break


REDIS_READ_METHODS = {
    "xreadgroup", "xread", "xrange", "xrevrange", "xautoclaim", "xclaim", "hgetall", "hget", "hmget", "hvals", "hkeys",
    "lrange", "smembers", "srandmember", "spop", "blpop", "brpop", "lpop", "rpop", "blmove", "lmove", "zrange",
    "zrevrange", "zrangebyscore", "zrevrangebyscore", "mget", "scan_iter", "sscan_iter", "hscan_iter", "zscan_iter",
}
TEXT_KEEPING_METHODS = {"get", "decode", "items", "values", "keys", "strip", "pop", "lower", "upper"}


def is_redis_text(node, texts):
    """A value read from Redis: a text or bytes, never a number (the stream keeps what xadd got as a text)."""
    if isinstance(node, ast.Name):
        return node.id in texts
    if isinstance(node, ast.Subscript):
        return is_redis_text(node.value, texts)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        if node.func.attr in REDIS_READ_METHODS:
            return True
        return node.func.attr in TEXT_KEEPING_METHODS and is_redis_text(node.func.value, texts)
    return False


def target_names(target):
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, (ast.Tuple, ast.List)):
        return [name for item in target.elts for name in target_names(item)]
    return []


def is_in_bulk_by_pk(node):
    """Model.objects....in_bulk(ids): a dict keyed by the primary key (a number for an AutoField); in_bulk(ids,
    field_name="slug") is keyed by that field and left out."""
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "in_bulk"):
        return False
    chain = attribute_chain(node.func)
    return len(node.args) <= 1 and not node.keywords and "objects" in chain and chain[0][:1].isupper()


def check_redis_keys_in_bulk(file_path, syntax_tree, changed_lines, findings):
    """TASK_CONTRACT: a dict from Model.objects.in_bulk() (keys are numbers) read by a value taken from Redis (a text
    such as '42' or b'42'): the lookup never matches, every message looks like a missing row."""
    for qualified_name, function_node in changed_functions(syntax_tree, changed_lines):
        texts, bulk_dicts = set(), set()
        for _ in range(3):   # loops and assignments in any order: a few passes reach the names read from Redis
            for node in ast.walk(function_node):
                if isinstance(node, ast.Assign) and is_redis_text(node.value, texts):
                    for target in node.targets:
                        texts.update(target_names(target))
                elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)) and is_redis_text(node.iter, texts):
                    texts.update(target_names(node.target))
                elif isinstance(node, ast.Assign) and is_in_bulk_by_pk(node.value):
                    for target in node.targets:
                        bulk_dicts.update(target_names(target))
        if not texts or not bulk_dicts:
            continue
        for node in ast.walk(function_node):
            key = None
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get" \
                    and isinstance(node.func.value, ast.Name) and node.func.value.id in bulk_dicts and node.args:
                key = node.args[0]
            elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load) \
                    and isinstance(node.value, ast.Name) and node.value.id in bulk_dicts:
                key = node.slice
            elif isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], (ast.In, ast.NotIn)) \
                    and isinstance(node.comparators[0], ast.Name) and node.comparators[0].id in bulk_dicts:
                key = node.left
            if key is None or node.lineno not in changed_lines or not is_redis_text(key, texts):
                continue
            findings.add(CHECK, file_path, node.lineno, "TASK_CONTRACT",
                         "{} looks up a dict from in_bulk() (keys are primary keys, numbers) by a value read from "
                         "Redis, which is a text ('42' or b'42'): the lookup never matches.".format(qualified_name),
                         "convert the key first (int(...)), or key the dict by str(pk)", sub_rule="text-key-lookup")
            break


def queue_task_contracts(file_path, syntax_tree, base_syntax_tree, changed_lines, deferred_checks):
    """TASK_CONTRACT candidates: a function of the base branch whose positional parameters changed order."""
    if base_syntax_tree is None:
        return
    base_functions = {name: node for name, node, _ in iterate_functions(base_syntax_tree)}
    for qualified_name, function_node in changed_functions(syntax_tree, changed_lines):
        base_function = base_functions.get(qualified_name)
        if base_function is None or function_node.lineno not in changed_lines and not changed_lines.intersection(
                range(function_node.lineno, function_node.body[0].lineno)):
            continue
        old_names, new_names = positional_parameters(base_function), positional_parameters(function_node)
        shared = [name for name in new_names if name in old_names]
        if len(shared) >= 2 and [name for name in old_names if name in shared] != shared:
            deferred_checks.append(functools.partial(
                report_reordered_parameters, file_path, function_node, old_names, new_names,
                owner_class=qualified_name.split(".")[-2] if "." in qualified_name else ""))


def event_handler_kind(function_node, class_node, stream_handlers):
    """A function that other services call when they like: a task, a webhook, a stream consumer, a signal receiver."""
    kind = redelivered_kind(function_node, class_node, stream_handlers)
    if kind:
        return kind
    names = {attribute_chain(decorator)[-1] if attribute_chain(decorator) else "" for decorator in function_node.decorator_list}
    names |= {called_name(decorator) for decorator in function_node.decorator_list if isinstance(decorator, ast.Call)}
    if any(is_task_decorator(decorator) for decorator in function_node.decorator_list):
        return "a task (workers run tasks in parallel and in any order)"
    if "receiver" in names:
        return "a signal receiver (it runs in every request and task that saves the sender)"
    return ""


def event_state_writes(function_node):
    """(line, text) where a state field gets a value from the incoming data: obj.status = new_status,
    update_or_create(defaults={'status': status}), .update(status=status)."""
    writes = []
    for node in own_nodes(function_node):
        if isinstance(node, ast.Assign) and not is_constant_value(node.value):
            for target in node.targets:
                if isinstance(target, ast.Attribute) and target.attr in ("status", "state", "stage"):
                    writes.append((node.lineno, "{} = {}".format(".".join(attribute_chain(target)), node_source(node.value))))
        elif isinstance(node, ast.Call) and called_name(node) in ("update_or_create", "update"):
            pairs = [(keyword.arg, keyword.value) for keyword in node.keywords if keyword.arg]
            defaults = keyword_value(node, "defaults")
            if isinstance(defaults, ast.Dict):
                pairs += [(literal_value(key), value) for key, value in zip(defaults.keys, defaults.values)
                          if key is not None and is_literal_text(key)]
            for name, value in pairs:
                if name in ("status", "state", "stage") and not is_constant_value(value):
                    writes.append((node.lineno, "{}({}={})".format(called_name(node), name, node_source(value))))
    return writes


def checks_current_state(function_node):
    """The function compares the stored state (of an object it writes or loaded from the database) or filters by it."""
    stored = {target.value.id for node in own_nodes(function_node) if isinstance(node, ast.Assign) for target in node.targets
              if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name)}
    stored |= {"self"} | {target.id for node in own_nodes(function_node) if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)
                          and ("objects" in attribute_chain(node.value.func) or called_name(node.value) == "get_object_or_404")
                          for target in node.targets if isinstance(target, ast.Name)}
    for node in own_nodes(function_node):
        if isinstance(node, ast.Compare) and any(isinstance(side, ast.Attribute) and side.attr in ("status", "state", "stage")
                                                 and isinstance(side.value, ast.Name) and side.value.id in stored
                                                 or isinstance(side, ast.Call) and called_name(side) == "index"
                                                 for side in [node.left] + list(node.comparators)):
            return True
        if isinstance(node, ast.Call) and called_name(node) in ("filter", "exclude") and any(
                keyword.arg and keyword.arg.split("__")[0] in ("status", "state", "stage") for keyword in node.keywords):
            return True
    return False


def check_event_handlers(file_path, syntax_tree, changed_lines, findings):
    """EVENT_ORDER: a task, webhook or consumer writes the state it got from the event without comparing it with the
    stored one; COUNTER_RACE: a task, webhook or signal receiver adds to a number in Python and saves it."""
    stream_handlers = stream_handler_names(syntax_tree)
    classes = {id(child): node for node in ast.walk(syntax_tree) if isinstance(node, ast.ClassDef) for child in node.body}
    for _, function_node in changed_functions(syntax_tree, changed_lines):
        kind = event_handler_kind(function_node, classes.get(id(function_node)), stream_handlers)
        if not kind:
            continue
        writes = [item for item in event_state_writes(function_node) if item[0] in changed_lines]
        if writes and not checks_current_state(function_node):
            findings.add(CHECK, file_path, writes[0][0], "EVENT_ORDER",
                         "{} is {} and writes the state from the event as it comes ({}), without comparing it with the "
                         "stored one: a late or repeated event moves it backwards (DELIVERED -> SHIPPED, "
                         "CANCELED -> NEW).".format(function_node.name, kind, writes[0][1]),
                         "lock the row (select_for_update) and allow only forward moves (an order of states, the "
                         "event time against the stored one), or update with filter(status__in=allowed_before)",
                         sub_rule="state-from-event")
        locked = any(isinstance(node, ast.Call) and called_name(node) == "select_for_update" for node in own_nodes(function_node))
        for node in own_nodes(function_node):
            if (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Attribute)
                    and isinstance(node.value, ast.BinOp) and isinstance(node.value.op, (ast.Add, ast.Sub))
                    and node_source(node.value.left) == node_source(node.targets[0])):
                node = ast.AugAssign(target=node.targets[0], op=node.value.op, value=node.value.right, lineno=node.lineno)
            if (isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Attribute) and isinstance(node.op, (ast.Add, ast.Sub))
                    and isinstance(node.target.value, (ast.Name, ast.Attribute)) and node.lineno in changed_lines and not locked
                    and not (isinstance(node.target.value, ast.Name) and node.target.value.id == "self")):
                owner = ".".join(attribute_chain(node.target.value))
                saved = any(isinstance(item, ast.Call) and called_name(item) in ("save", "asave") and ".".join(
                    attribute_chain(item.func)[:-1]) == owner and item.lineno > node.lineno for item in own_nodes(function_node))
                if saved:
                    findings.add(CHECK, file_path, node.lineno, "COUNTER_RACE",
                                 "{} is {}: two runs at the same time read the same {}, add to it in Python and save, "
                                 "so one addition is lost.".format(function_node.name, kind, ".".join(attribute_chain(node.target))),
                                 "update in the database: <its model>.objects.filter(pk={}.pk).update({}=F('{}') + ...)".format(
                                     owner, node.target.attr, node.target.attr))
                    break
