"""Errors, timeouts, retries, flags, resources, order of decorators."""
import builtins
import functools
import re

from raccode.core import BLOCKING, CHECK, is_test_file, noqa_lacks_reason, read_text, run_process, source_lines_of, sub_rule_of
from raccode.syntax import (
    ast, attribute_chain, build_parent_map, called_name, decorator_name, is_literal_text, keyword_value,
    node_line_range, node_source, own_nodes, parameter_names, subscript_index,
)
from raccode.index import parsed_repository_file
from raccode.facts import (
    BROAD_EXCEPTIONS, CONVERSION_CALL_NAMES, HTTP_METHODS, MUTATING_METHODS, call_sites, changed_functions,
    describe_callers, enclosing_function_and_class, imported_from, inside_loop, is_broad_handler,
    is_entry_point_handler, is_logging_call, is_manual_script, is_none_constant, is_terminal_tool, is_test_module,
)
from raccode.endpoints import repository_class_nodes
from raccode.rules.lives_on import has_default_timeout, is_watched, runs_unattended

NETWORK_CLIENT_TIMEOUT_POSITIONS = {   # clients with no timeout by default: (module, class) -> position of timeout
    ("smtplib", "SMTP"): 3, ("smtplib", "SMTP_SSL"): 3, ("ftplib", "FTP"): 4, ("ftplib", "FTP_TLS"): 6,
    ("http.client", "HTTPConnection"): 2, ("http.client", "HTTPSConnection"): 2, ("poplib", "POP3"): 2,
    ("poplib", "POP3_SSL"): 2, ("imaplib", "IMAP4"): 2, ("imaplib", "IMAP4_SSL"): 3, ("telnetlib", "Telnet"): 2,
    ("socket", "create_connection"): 1,
}
SESSION_FACTORIES = {("requests", "Session"), ("requests", "session"), ("requests.sessions", "Session")}


def resolved_callee(call_node, imports):
    """(module, name) of a called function or class: smtplib.SMTP(...) or SMTP(...) after from smtplib import SMTP."""
    chain = attribute_chain(call_node.func)
    if len(chain) >= 2:
        return ".".join(chain[:-1]), chain[-1]
    if len(chain) == 1 and chain[0] in imports:
        return imports[chain[0]]
    return None


def has_timeout(call_node, timeout_position=None):
    timeout = keyword_value(call_node, "timeout")
    if timeout is not None:
        return not (isinstance(timeout, ast.Constant) and timeout.value is None)
    has_spread = any(keyword.arg is None for keyword in call_node.keywords) or any(
        isinstance(argument, ast.Starred) for argument in call_node.args)
    return has_spread or timeout_position is not None and len(call_node.args) > timeout_position


def calls_for_old_versions(syntax_tree):
    """try: IMAP4(host, timeout=10) except TypeError: IMAP4(host): the second call runs only where the client does not know the option."""
    found = set()
    for attempt in ast.walk(syntax_tree):
        if not isinstance(attempt, ast.Try):
            continue
        with_timeout = {called_name(node) for statement in attempt.body for node in ast.walk(statement)
                        if isinstance(node, ast.Call) and keyword_value(node, "timeout") is not None}
        for handler in attempt.handlers if with_timeout else ():
            if handler.type is not None and "TypeError" in node_source(handler.type):
                found.update(id(node) for statement in handler.body for node in ast.walk(statement)
                             if isinstance(node, ast.Call) and called_name(node) in with_timeout)
    return found


def session_bindings(nodes, imports, session_functions):
    """Names and self attributes that hold a requests.Session made here or by a function of this file."""
    def is_session(value):
        return isinstance(value, ast.Call) and (resolved_callee(value, imports) in SESSION_FACTORIES
                                                or called_name(value) in session_functions and not attribute_chain(value.func)[:-1])
    names, attributes = set(), set()
    for node in nodes:
        pairs = []
        if isinstance(node, ast.Assign):
            pairs = [(target, node.value) for target in node.targets]
        elif isinstance(node, ast.withitem) and node.optional_vars is not None:
            pairs = [(node.optional_vars, node.context_expr)]
        for target, value in pairs:
            if not is_session(value):
                continue
            if isinstance(target, ast.Name):
                names.add(target.id)
            elif isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id == "self":
                attributes.add(target.attr)
    return names, attributes


def connects_at_once(call):
    """smtplib.SMTP(host), FTP_TLS(host=...): the client connects when it is made. FTP_TLS() or SMTP() without a host
    only makes the object; the code connects later (ftp.connect(host, port, timeout=5.0)), where a timeout is passed."""
    return bool(call.args) or any(keyword.arg in ("host", None) for keyword in call.keywords)


def names_a_timeout(class_nodes):
    return any("timeout" in node_source(class_node) for class_node in class_nodes)


def mounts_adapter_with_timeout(syntax_tree):
    """session.mount("https://", LimitedAdapter()): the class of the project behind the adapter, in whatever file, or
    its own name speaks of a timeout."""
    mounted = [node.args[1] for node in ast.walk(syntax_tree) if isinstance(node, ast.Call)
               and called_name(node) == "mount" and len(node.args) == 2]
    names = {value.id for value in mounted if isinstance(value, ast.Name)}   # adapter = LimitedAdapter(); mount(..., adapter)
    if names:
        mounted += [node.value for node in ast.walk(syntax_tree) if isinstance(node, ast.Assign)
                    and any(isinstance(target, ast.Name) and target.id in names for target in node.targets)]
    adapters = {called_name(value) for value in mounted if isinstance(value, ast.Call)}
    return any("timeout" in name.lower() or names_a_timeout(repository_class_nodes(name))
               for name in sorted(adapters - {"HTTPAdapter", ""}))


def sessions_with_own_request(syntax_tree):
    """Receivers whose request() or send() the file replaces: session.request = partial(session.request, timeout=10).
    What the new one does with a timeout is not known, so their calls are not reported."""
    return {node_source(target.value) for node in ast.walk(syntax_tree) if isinstance(node, ast.Assign)
            for target in node.targets if isinstance(target, ast.Attribute) and target.attr in ("request", "send")}


def check_silenced_requests(file_path, syntax_tree, changed_lines, findings):
    """HTTP_WITHOUT_TIMEOUT: requests.get(url)  # noqa: S113 without a reason. ruff S113 tells the plain call; where its
    noqa silences it, nobody else does."""
    source_lines = source_lines_of(read_text(file_path))
    silenced = {number for number in changed_lines if number <= len(source_lines)
                and noqa_lacks_reason(source_lines[number - 1], "S113")}
    if not silenced:
        return
    imports = imported_from(syntax_tree)
    for node in ast.walk(syntax_tree):
        if isinstance(node, ast.Call) and node.lineno in silenced and not has_timeout(node):
            module, name = resolved_callee(node, imports) or ("", "")
            if module == "requests" and name in HTTP_METHODS:
                findings.add(BLOCKING, file_path, node.lineno, "HTTP_WITHOUT_TIMEOUT",
                             "requests.{}() without timeout: it has no timeout by default, so a slow or dead server "
                             "holds the worker (and the user's request) forever.".format(name),
                             "pass timeout= from a constant or settings", sub_rule="silenced-call")


# the client of such a file asks the server the same process starts
LOCAL_SERVER_CLASSES = {"HTTPServer", "ThreadingHTTPServer", "TCPServer", "ThreadingTCPServer"}


def asks_this_machine(call):
    """smtplib.SMTP("127.0.0.1", 1025): written out, so it is never a server on the network"""
    host = call.args[0] if call.args else keyword_value(call, "host") or keyword_value(call, "address")
    if isinstance(host, ast.Tuple) and host.elts:
        host = host.elts[0]
    return is_literal_text(host) and bool(re.match(r"(?:127\.\d+\.\d+\.\d+|localhost|::1)(?::\d+)?$", host.value))


def takes_ready_socket(call, nodes):
    """connection = HTTPConnection(host); connection.sock = tls: it never connects itself, the limit is the one of that socket."""
    names = {target.id for node in nodes if isinstance(node, ast.Assign) and node.value is call for target in node.targets if isinstance(target, ast.Name)}
    return any(isinstance(node, ast.Assign) and any(isinstance(target, ast.Attribute) and target.attr == "sock" and isinstance(target.value, ast.Name)
                                                    and target.value.id in names for target in node.targets) for node in nodes)


def check_network_timeouts(file_path, syntax_tree, changed_lines, findings):
    """HTTP_WITHOUT_TIMEOUT: a call on a requests.Session, or a network client of the standard library, without
    timeout: a slow or dead server holds the worker and the user's request forever."""
    if is_manual_script(file_path, syntax_tree) or is_terminal_tool(file_path, syntax_tree):
        return
    check_silenced_requests(file_path, syntax_tree, changed_lines, findings)
    if any(isinstance(node, ast.ClassDef) and any(node_source(base).endswith("HTTPAdapter") for base in node.bases)
           and "timeout" in node_source(node) for node in ast.walk(syntax_tree)):
        return   # an adapter of this file sets a timeout for every request
    if mounts_adapter_with_timeout(syntax_tree):
        return
    own_request = sessions_with_own_request(syntax_tree)
    imports = imported_from(syntax_tree)
    functions = [node for node in ast.walk(syntax_tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
    session_functions = set()
    for function_node in functions:
        own = list(own_nodes(function_node))
        names, _ = session_bindings(own, imports, set())
        returns = [node.value for node in own if isinstance(node, ast.Return) and node.value is not None]
        if any(isinstance(value, ast.Name) and value.id in names or isinstance(value, ast.Call)
               and resolved_callee(value, imports) in SESSION_FACTORIES for value in returns):
            session_functions.add(function_node.name)
    module_names, _ = session_bindings(list(syntax_tree.body), imports, session_functions)
    attributes_by_function = {}
    for class_node in ast.walk(syntax_tree):
        if isinstance(class_node, ast.ClassDef):
            _, class_attributes = session_bindings(list(ast.walk(class_node)), imports, session_functions)
            for statement in class_node.body:
                attributes_by_function[id(statement)] = class_attributes
    scopes = [(list(own_nodes(function_node)), function_node) for function_node in functions]
    scopes.append(([node for statement in syntax_tree.body if not isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                    for node in ast.walk(statement)], None))
    for_old_versions = calls_for_old_versions(syntax_tree)
    reported, starts_own_server = set(), any(isinstance(node, ast.Call) and called_name(node) in LOCAL_SERVER_CLASSES for node in ast.walk(syntax_tree))
    for nodes, function_node in scopes:
        names, _ = session_bindings(nodes, imports, session_functions)
        rebound = {target.id for node in nodes if isinstance(node, ast.Assign) for target in node.targets
                   if isinstance(target, ast.Name)} | {node.optional_vars.id for node in nodes if isinstance(
                       node, ast.withitem) and isinstance(node.optional_vars, ast.Name)}
        names |= module_names - rebound   # session = Session(engine) inside the function is another object
        session_attributes = attributes_by_function.get(id(function_node), set())
        for node in nodes:
            if not (isinstance(node, ast.Call) and node.lineno in changed_lines and node.lineno not in reported):
                continue
            callee = resolved_callee(node, imports)
            if callee in NETWORK_CLIENT_TIMEOUT_POSITIONS and not has_timeout(node, NETWORK_CLIENT_TIMEOUT_POSITIONS[callee]) \
                    and connects_at_once(node) and id(node) not in for_old_versions and not (starts_own_server or takes_ready_socket(node, nodes) or asks_this_machine(node)) \
                    and not is_watched(file_path, node.lineno) and not has_default_timeout(file_path):
                reported.add(node.lineno)
                findings.add(BLOCKING, file_path, node.lineno, "HTTP_WITHOUT_TIMEOUT",
                             "{}.{}() without timeout: it has no timeout by default, so a slow or dead server holds "
                             "the worker (and the user's request) forever.".format(*callee),
                             "pass timeout= from a constant or settings",
                             sub_rule=sub_rule_of("HTTP_WITHOUT_TIMEOUT", "stdlib-unattended" if runs_unattended(file_path, node.lineno) else "stdlib-client"))
                continue
            if not (isinstance(node.func, ast.Attribute) and node.func.attr in HTTP_METHODS) or has_timeout(node):
                continue
            receiver = node.func.value
            is_session = isinstance(receiver, ast.Name) and receiver.id in names \
                or isinstance(receiver, ast.Attribute) and isinstance(receiver.value, ast.Name) \
                and receiver.value.id == "self" and receiver.attr in session_attributes \
                or isinstance(receiver, ast.Call) and (resolved_callee(receiver, imports) in SESSION_FACTORIES
                                                       or called_name(receiver) in session_functions)
            if is_session and node_source(receiver) not in own_request:
                reported.add(node.lineno)
                findings.add(BLOCKING, file_path, node.lineno, "HTTP_WITHOUT_TIMEOUT",
                             "{}() on a requests.Session without timeout: a Session has no timeout by default (a "
                             "Retry adapter only retries), so a slow or dead server holds the worker and the user's "
                             "request forever.".format(node_source(node.func)[:80]),
                             "pass timeout= from a constant or settings to every call of the session",
                             sub_rule="session-call")


DETAILED_ERROR_PATTERN = re.compile(
    r"ValidationError|IntegrityError|DatabaseError|OperationalError|RequestException|HTTPError|APIError|ApiError"
    r"|\bException\b|BaseException")   # errors whose message says what failed; int() ValueError or a miss says nothing
ERROR_RESULT_KEYS = {"error", "errors"}


BASE_ONLY_EXCEPTIONS = {"KeyboardInterrupt", "SystemExit", "GeneratorExit", "CancelledError", "BaseException"}
BUILTIN_EXCEPTION_NAMES = {name for name, value in vars(builtins).items()
                           if isinstance(value, type) and issubclass(value, BaseException)}


def handler_exception_names(handler):
    names = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type] if handler.type is not None else []
    return [attribute_chain(name)[-1] if attribute_chain(name) else "" for name in names]


def catches_only_base_exceptions(broad, later):
    """except Exception, then except (KeyboardInterrupt, CancelledError) or a bare except: those are not Exception, the later one runs."""
    if broad.type is None or "BaseException" in node_source(broad.type):
        return False
    if later.type is None or attribute_chain(later.type)[-1:] == ["object"]:
        return True
    if isinstance(later.type, ast.Name) and later.type.id.isupper():   # STOPS = (KeyboardInterrupt, SystemExit)
        return True
    names = handler_exception_names(later)
    return any(name in BASE_ONLY_EXCEPTIONS for name in names)


def catches_only_builtin_exceptions(later):
    """except ValueError after except Exception: wemake WPS448 reports it; a project exception (SignatureError) it
    cannot place in the hierarchy, so that order is checked here."""
    names = handler_exception_names(later)
    return bool(names) and all(name in BUILTIN_EXCEPTION_NAMES for name in names)


# sys.exit(1), os._exit(2), exit(), quit(), ctx.exit(1), os.abort(), flask abort(500), ctx.fail("..."), pytest.fail()
EXITING_CALL_NAMES = {"exit", "_exit", "quit", "abort", "fail", "Exit"}


def is_exiting_call(call):
    """A call that ends the program or the request with an error instead of going on: sys.exit(1), os._exit(1),
    exit(), quit(), os.abort(), abort(404) (Flask), ctx.exit(1) / ctx.fail(...) (click), pytest.fail(...)."""
    chain = attribute_chain(call.func)
    return bool(chain) and chain[-1] in EXITING_CALL_NAMES


def handler_lets_through(handler):
    """The handler neither raises nor returns an error: after it the function goes on as if nothing failed."""
    for node in ast.walk(ast.Module(body=handler.body, type_ignores=[])):
        if isinstance(node, ast.Raise):
            return False
        if isinstance(node, (ast.With, ast.AsyncWith)) and any(
                "reraise" in called_name(item.context_expr).lower() for item in node.items
                if isinstance(item.context_expr, ast.Call)):
            return False   # with excutils.save_and_reraise_exception(): the error is raised again after the block
        if isinstance(node, ast.Return):
            return False   # returns an error response or a value (None, False) the caller has to check
        if isinstance(node, ast.Call) and is_exiting_call(node):
            return False   # print(error); sys.exit(1): the program stops with an error code
        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Attribute) for target in node.targets):
            return False   # records the failure: registry.status = FAILED
        if isinstance(node, ast.Call) and is_logging_call(node) and FALLBACK_LOG_PATTERN.search(node_source(node)):
            return False   # logger.warning("... failed, falling back to OIDC"): the next lines are the chosen fallback
        call = node.value.value if isinstance(node, ast.Expr) and isinstance(node.value, ast.Await) else \
            node.value if isinstance(node, ast.Expr) else None
        if isinstance(call, ast.Call) and not is_logging_call(call) and REPORTING_CALL_PATTERN.search(
                called_name(call) or ""):
            return False   # respond(text=build_error_message(guid)): the user is told that it failed
    return True


FALLBACK_LOG_PATTERN = re.compile(r"(?i)fall(ing)? ?back|using (the )?default|skipp(ing|ed)|ignor(ing|ed)|"
                                  r"will (retry|try)|trying (the )?next|continu(e|ing) (with|without)")
REPORTING_CALL_PATTERN = re.compile(r"(?i)^(respond|reply|send_error|send_message|post_message|notify\w*|"
                                    r"message_user|add_message|flash|abort|ack|nack|set_exception|report\w*)$")


def is_best_effort_block(with_node, parents):
    """with suppress(Exception): dest = ...; copy(src, dest): the names the block sets are not read after it and it
    returns nothing, so no default value goes on; only the side effect is skipped (best effort)."""
    names, others = set(), False
    for statement in with_node.body:
        for node in ast.walk(statement):
            if isinstance(node, ast.Return):
                return False
            if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
                for target in (node.targets if isinstance(node, ast.Assign) else [node.target]):
                    if isinstance(target, ast.Name):
                        names.add(target.id)
                    else:
                        others = True   # obj.attr = ..., x[k] = ...: state that lives on
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in MUTATING_METHODS:
                others = True   # found.setdefault(key, []).append(row): a result filled in the block
    function_node = enclosing_function_and_class(with_node, parents)[0]
    if others or function_node is None:
        return False
    end_line = getattr(with_node, "end_lineno", with_node.lineno)
    return not any(isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in names
                   and node.lineno > end_line for node in own_nodes(function_node))


DATABASE_RECEIVERS = {"db", "session", "objects", "cursor", "connection", "conn"}


def is_optional_fill(with_node, parents):
    """with suppress(Exception): only fills values the code has a fallback for, and reads no database: names that
    hold a default set before (org = None; with suppress: org = request.ctx["org"]), keys of a local or parameter
    dict with literal keys (file_info["msi"] = parse_msi(path): an optional part of a preview), or a return the
    function follows with another attempt (with suppress: return cls(obj) ... return super().default(obj)). A
    database read (task = db.view_task(id)) or state that lives on (request.user = ...) stays reported."""
    function_node = enclosing_function_and_class(with_node, parents)[0]
    if function_node is None or calls_database(with_node.body):
        return False
    stores, returns = [], []
    for statement in with_node.body:
        for node in ast.walk(statement):
            if isinstance(node, ast.Return):
                returns.append(node)
            elif isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
                for target in (node.targets if isinstance(node, ast.Assign) else [node.target]):
                    stores.extend(target.elts if isinstance(target, (ast.Tuple, ast.List)) else [target])
    end_line = getattr(with_node, "end_lineno", with_node.lineno)
    if returns and not stores:
        return any(isinstance(node, (ast.Return, ast.Raise)) and node.lineno > end_line
                   for node in own_nodes(function_node))
    local_names = defaults_before(function_node, with_node.lineno) | set(parameter_names(function_node))
    read_after = {node.id for node in own_nodes(function_node) if isinstance(node, ast.Name)
                  and isinstance(node.ctx, ast.Load) and node.lineno > end_line}
    for target in stores:
        if isinstance(target, ast.Name):
            if target.id in read_after and target.id not in local_names:
                return False   # read after the block without a default: it fails with NameError or keeps junk
        elif isinstance(target, ast.Subscript):
            if not (isinstance(target.value, ast.Name) and target.value.id in local_names
                    and is_literal_text(subscript_index(target))):
                return False
        else:
            return False   # request.user = ..., self.x = ...: state that lives on
    return bool(stores) and not returns


def calls_database(statements):
    """db.view_task(id), Model.objects.get(...), session.scalar(...): a failed read there is an outage, not "no row"."""
    return any(isinstance(node, ast.Call) and DATABASE_RECEIVERS.intersection(attribute_chain(node.func)[:-1])
               for statement in statements for node in ast.walk(statement))


def defaults_before(function_node, line_number):
    """Names the function sets before the line (x = None, found = {}) or declares global (a module default)."""
    names = {item.id for node in own_nodes(function_node) if isinstance(node, (ast.Assign, ast.AnnAssign))
             and node.lineno < line_number and node.value is not None
             for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
             for item in ast.walk(target) if isinstance(item, ast.Name)}
    return names | {name for node in own_nodes(function_node) if isinstance(node, ast.Global) for name in node.names}


def first_read_is_test(function_node, name, end_line, parents):
    """The first read of the name after the block is a test (if x, x is None, x and ..., return x): the code takes
    the default as "not found" on purpose."""
    reads = sorted((node for node in own_nodes(function_node) if isinstance(node, ast.Name) and node.id == name
                    and isinstance(node.ctx, ast.Load) and node.lineno > end_line),
                   key=lambda node: (node.lineno, node.col_offset))
    if not reads:
        return True
    return any(is_test_read(read, parents) for read in reads if read.lineno == reads[0].lineno)   # join(x) if x else ""


def is_test_read(read, parents):
    child, current = read, parents.get(read)
    while current is not None and not isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
        if isinstance(current, (ast.If, ast.While, ast.IfExp)) and child is current.test \
                or isinstance(current, (ast.BoolOp, ast.Return)):
            return True
        if isinstance(current, ast.stmt):
            return False
        child, current = current, parents.get(current)
    return False


def keeps_explicit_default(statements, start_line, end_line, parents, anchor):
    """with suppress(Exception): worker_ip = lookup(task) after worker_ip = None, then if worker_ip: ...: the block
    only fills names that hold a default and the code tests them, so a failure takes the fallback branch it was
    written for. A failed database read is not a fallback ("no row" for an outage) and stays reported."""
    function_node = enclosing_function_and_class(anchor, parents)[0]
    if function_node is None or calls_database([node.value for statement in statements for node in ast.walk(statement)
                                                if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign))
                                                and node.value is not None]):
        return False   # task = db.view_task(id): the row read becomes None; if db.status(id) == x: flag = True keeps the flag
    names = set()
    for statement in statements:
        for node in ast.walk(statement):
            if isinstance(node, ast.Return):
                return False
            if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
                for target in (node.targets if isinstance(node, ast.Assign) else [node.target]):
                    if not isinstance(target, ast.Name):
                        return False   # request.user = ..., cache[key] = ...: state that lives on
                    names.add(target.id)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in MUTATING_METHODS:
                return False
    read_after = {node.id for node in own_nodes(function_node) if isinstance(node, ast.Name)
                  and isinstance(node.ctx, ast.Load) and node.lineno > end_line
                  and not in_other_branch(node, anchor, parents)} & names   # rep = json.load(f): a temporary
    return bool(read_after) and read_after <= defaults_before(function_node, start_line) and all(
        first_read_is_test(function_node, name, end_line, parents) for name in read_after)


def returns_fallback_after(with_node, parents):
    """with suppress(Exception): ... return value, and after the block the function's own answer for "it failed": a
    return of a constant (or of a default set before, or of the input unchanged: return m.group()), another attempt
    (more code after the block: the next parser, the next source of the value), or the end of a yes/no function
    (return True in the block, None at the end). The block may be the last one of an if: the statement after that if
    follows it. A plain return {} after a block that returns data stays reported: an error looks like no data."""
    function_node = enclosing_function_and_class(with_node, parents)[0]
    if function_node is None:
        return False
    returns_inside = any(isinstance(node, ast.Return) for statement in with_node.body for node in ast.walk(statement))
    child, following = with_node, None
    while True:
        parent = parents.get(child)
        if parent is None or isinstance(parent, (ast.For, ast.AsyncFor, ast.While)):
            return False   # in a loop the next round is the fallback: other checks look at loops
        if isinstance(child, ast.ExceptHandler):
            child = parent
            continue
        block = next((getattr(parent, field) for field in ("body", "orelse", "finalbody")
                      if isinstance(getattr(parent, field, None), list) and child in getattr(parent, field)), None)
        if block is None:
            return False
        if block.index(child) < len(block) - 1:
            following = block[block.index(child) + 1]
            break
        if parent is function_node:
            break
        child = parent
    if following is None:   # the end of the function: a yes/no answer falls to None (false) after an error
        own_returns = [node for node in own_nodes(function_node) if isinstance(node, ast.Return)]
        return returns_inside and bool(own_returns) and all(
            isinstance(node.value, ast.Constant) and isinstance(node.value.value, bool) for node in own_returns)
    if not isinstance(following, ast.Return):
        return returns_inside and not calls_database(with_node.body)   # another attempt follows the block
    value = following.value
    if value is None or isinstance(value, ast.Constant) or isinstance(value, ast.Tuple) and all(
            isinstance(item, ast.Constant) for item in value.elts):
        return returns_inside
    if returns_inside and returns_input_unchanged(value, function_node):
        return True
    return isinstance(value, ast.Name) and value.id in defaults_before(function_node, with_node.lineno) \
        and not calls_database(with_node.body)


def returns_input_unchanged(value, function_node):
    """return text / return m.group() / return value.strip(): the answer is made of the parameters alone, the input
    goes back as it came (a decoder that could not decode)."""
    parameters = set(parameter_names(function_node))
    names = {node.id for node in ast.walk(value) if isinstance(node, ast.Name)}
    return bool(names) and names <= parameters and not any(
        isinstance(node, ast.Call) and not isinstance(node.func, ast.Attribute) for node in ast.walk(value))


def inside_error_path(try_node, parents):
    """The try is inside an except or finally block: a best-effort report of a failure that already took its
    course (emit the error event, save the error); a second error there must not hide the first."""
    current = parents.get(try_node)
    while current is not None and not isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
        if isinstance(current, ast.ExceptHandler):
            return True
        parent = parents.get(current)
        if isinstance(parent, ast.Try) and current in parent.finalbody:
            return True
        current = parent
    return False


def handler_sets_fallback(handler, try_node, parents):
    """except Exception: log; queries = [user_message] / error_message = "stream failed", read after the try: the
    handler sets the fallback value or the error flag the code goes on with."""
    function_node = enclosing_function_and_class(try_node, parents)[0]
    if function_node is None:
        return False
    end_line = getattr(try_node, "end_lineno", try_node.lineno)
    stored = {target.id for statement in handler.body for node in ast.walk(statement)
              if isinstance(node, (ast.Assign, ast.AnnAssign))
              for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
              if isinstance(target, ast.Name)}
    return any(isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.lineno > end_line
               and node.id in stored for node in own_nodes(function_node))


CHOICE_COMMENT_PATTERN = re.compile(
    r"(?i)best[ -]?effort|ignor|optional|may not|might not|\bmay fail|can fail|already|fallback|deliberate|"
    r"on purpose|intentional|not critical|harmless|must still|safe to|no-?op|missing|unavailable|not available")
POSTPONED_COMMENT_PATTERN = re.compile(r"(?i)\b(todo|fixme|xxx|hack|later|temporar\w*)\b")


def comment_in_block(node, source_lines):
    """A comment on the line above the with or inside its block that says why going on after the error is right
    (best effort, optional, may not exist, already done, fallback, deliberately). A TODO, FIXME, HACK or "later" is
    no such choice: the suppress stays reported."""
    end_line = getattr(node, "end_lineno", node.lineno)
    comments = [source_lines[line - 1].lstrip() for line in range(node.lineno - 1, end_line + 1)
                if 1 <= line <= len(source_lines) and source_lines[line - 1].lstrip().startswith("#")]
    return any(CHOICE_COMMENT_PATTERN.search(comment) for comment in comments) and not any(
        POSTPONED_COMMENT_PATTERN.search(comment) for comment in comments)


def hands_error_on(handler, try_node, parents):
    """except Exception as e: error = f"... {e}" read after the try / mark_failed(item, str(e)): the error goes on in
    a value or a call that records it, the caller learns of the failure."""
    function_node = enclosing_function_and_class(try_node, parents)[0]
    if not handler.name or function_node is None:
        return False
    end_line = getattr(try_node, "end_lineno", try_node.lineno)
    read_after = {node.id for node in own_nodes(function_node) if isinstance(node, ast.Name)
                  and isinstance(node.ctx, ast.Load) and node.lineno > end_line}
    for statement in handler.body:
        for node in ast.walk(statement):
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None and any(
                    isinstance(item, ast.Name) and item.id == handler.name for item in ast.walk(node.value)) and any(
                    isinstance(item, ast.Name) and item.id in read_after
                    for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
                    for item in ast.walk(target)):
                return True
            if isinstance(node, ast.Call) and not is_logging_call(node) and any(
                    isinstance(item, ast.Name) and item.id == handler.name
                    for argument in list(node.args) + [keyword.value for keyword in node.keywords]
                    for item in ast.walk(argument)) and called_name(node) not in ("str", "repr", "format"):
                return True
    return False


def is_fallback_attempt(try_node, parents):
    """try: return fast_path() except Exception: log; then the slow path: the try is one attempt that returns on
    success, the code after it does the work another way. A try inside an except handler that raises: a best-effort
    step on the way to that raise."""
    if try_node.body and isinstance(try_node.body[-1], ast.Return):
        child, current = try_node, parents.get(try_node)
        while current is not None and not isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for field in ("body", "orelse", "finalbody"):
                block = getattr(current, field, None)
                if isinstance(block, list) and child in block and block.index(child) < len(block) - 1:
                    return True   # the statements after the try (or after its if) are the other way
            child, current = current, parents.get(current)
    current = parents.get(try_node)
    while current is not None and not isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
        if isinstance(current, ast.ExceptHandler) and any(isinstance(node, ast.Raise) for statement in current.body
                                                         for node in ast.walk(statement)):
            return True
        current = parents.get(current)
    return False


def logs_caught_error(handler):
    """except Exception as exc: logger.warning(exc) / logger.exception(...) / exc_info=True: the cause is in the log,
    raise ... from None only keeps it out of the answer."""
    for statement in handler.body:
        for node in ast.walk(statement):
            if isinstance(node, ast.Call) and is_logging_call(node) and (
                    called_name(node) == "exception" or keyword_value(node, "exc_info") is not None
                    or handler.name and any(isinstance(item, ast.Name) and item.id == handler.name
                                            for argument in node.args for item in ast.walk(argument))):
                return True
    return False


ANSWER_EXCEPTIONS = {"Http404", "PermissionDenied", "NotFound", "NotAuthenticated", "AuthenticationFailed",
                     "Exit", "Abort", "SystemExit"}
GUARD_CALL_PREFIXES = ("check", "verify", "validate", "ensure", "require", "assert", "authorize")


def is_intended_error_answer(raise_node, handler, try_node):
    """raise HTTPException(409, "slug taken") from None / raise typer.Exit(1) from None: the new error is the answer
    to the client or the exit code of a CLI, the cause is kept out of it on purpose. The caught error printed in the
    handler (typer.echo(f"failed: {error}")): its message is not lost. try: check_access(...) except: raise
    ValueError("access denied") from None: the guard's only outcome is the denial the new error names."""
    if isinstance(raise_node.exc, (ast.Call, ast.Name, ast.Attribute)):
        target = raise_node.exc.func if isinstance(raise_node.exc, ast.Call) else raise_node.exc
        name = (attribute_chain(target) or [""])[-1]
        if name.endswith("HTTPException") or name in ANSWER_EXCEPTIONS:
            return True
    if handler.name and any(isinstance(item, ast.Name) and item.id == handler.name and isinstance(item.ctx, ast.Load)
                            for statement in handler.body for item in ast.walk(statement)):
        return True
    return bool(try_node.body) and all(
        isinstance(statement, ast.Expr) and isinstance(
            statement.value.value if isinstance(statement.value, ast.Await) else statement.value, ast.Call)
        and called_name(statement.value.value if isinstance(statement.value, ast.Await) else statement.value)
        .lower().startswith(GUARD_CALL_PREFIXES) for statement in try_node.body)


def is_documented_handler(try_node, handler, source_lines):
    """A comment in the handler or just above the try: the author chose to go on after the error."""
    first_line = max(try_node.lineno - 2, 1)
    end_line = getattr(handler, "end_lineno", handler.lineno)
    lines = list(range(first_line, try_node.lineno)) + list(range(handler.lineno, end_line + 1))
    if end_line < len(source_lines) and source_lines[end_line].lstrip().startswith("#") and \
            len(source_lines[end_line]) - len(source_lines[end_line].lstrip()) > \
            len(source_lines[handler.lineno - 1]) - len(source_lines[handler.lineno - 1].lstrip()):
        lines.append(end_line + 1)   # a comment closing the handler body, at its indent: "# Continue if the check fails"
    return any(line <= len(source_lines) and "#" in source_lines[line - 1] for line in lines)   # also # noqa: BLE001


# a malformed input: the kind is the news. Not IntegrityError: "already exists" for every IntegrityError hides a
# NOT NULL or a foreign key failure behind the wrong message
MAPPED_ERROR_NAMES = {"ValidationError"}


def maps_known_failure(raise_node, handler, try_node):
    """The cause is not lost: raise original_error from None re-raises an error object the code already holds; the
    try only converts a value with a builtin (bool(x), int(x): the conversion is the only failure); or the handler
    maps a malformed input (ValidationError only) to an error with its own message (IngestErrorCode.MALFORMED)."""
    if isinstance(raise_node.exc, ast.Name):
        return True
    body_calls = [node for statement in try_node.body for node in ast.walk(statement) if isinstance(node, ast.Call)]
    if body_calls and all(isinstance(call.func, ast.Name) and call.func.id in CONVERSION_CALL_NAMES for call in body_calls):
        return True
    caught = {name for name in re.findall(r"\w+", node_source(handler.type))} if handler.type is not None else set()
    caught_errors = {name for name in caught if name.endswith(("Error", "Exception"))}
    return bool(caught_errors) and caught_errors <= MAPPED_ERROR_NAMES and isinstance(raise_node.exc, ast.Call) \
        and bool(raise_node.exc.args or raise_node.exc.keywords)


def names_input_of_narrow_failure(raise_node, handler):
    """except IntegrityError: raise ToolError(f"Variable {name!r} already exists in {environment!r}") from None: one
    named kind of failure, and the new message names it with the input (f-string, .format(), %): the cause adds
    nothing. A broad except (Exception) can be any failure, so a message with the input still hides which one."""
    if handler.type is None or not isinstance(raise_node.exc, ast.Call):
        return False
    caught = [(attribute_chain(item) or [""])[-1] for item in (
        handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type])]
    if not caught or any(not name or name in BROAD_EXCEPTIONS for name in caught):
        return False

    def plain_input(expression):   # {name!r}, {self.environment}, {row["id"]}: a value, not type(x).__name__
        return not any(isinstance(item, ast.Call) for item in ast.walk(expression))

    for argument in raise_node.exc.args + [keyword.value for keyword in raise_node.exc.keywords]:
        for node in ast.walk(argument):
            if isinstance(node, ast.JoinedStr) and any(
                    isinstance(part, ast.FormattedValue) and plain_input(part.value) for part in node.values):
                return True
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format" \
                    and isinstance(node.func.value, ast.Constant) and isinstance(node.func.value.value, str) \
                    and any(plain_input(value) for value in node.args + [item.value for item in node.keywords]):
                return True
            if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) and isinstance(node.left, ast.Constant) \
                    and isinstance(node.left.value, str) and plain_input(node.right):
                return True
    return False


def explains_dropped_cause(handler, raise_node, source_lines):
    """A comment in the handler says why the cause is dropped ("database errors carry credentials, do not log them",
    "a special return value"): the author chose it. A TODO or FIXME is no such reason."""
    last_line = getattr(raise_node, "end_lineno", raise_node.lineno)
    comments = [source_lines[line - 1].split("#", 1)[1] for line in range(handler.lineno, last_line + 1)
                if line <= len(source_lines) and "#" in source_lines[line - 1]
                and not re.search(r"""["'][^"']*#""", source_lines[line - 1])]
    return any(len(comment.split()) >= 3 and not POSTPONED_COMMENT_PATTERN.search(comment)
               and not re.search(r"(?i)noqa|type:|pragma|pylint", comment) for comment in comments)


# "Decode payloads without surfacing raw payload data in errors", "do not leak secrets in the message", "never
# expose the token": the docstring says the error text is kept out on purpose
HIDDEN_ERROR_DOCSTRING_PATTERN = re.compile(
    r"(?i)\b(without|never|not|no|avoid\w*|prevent\w*|don't|do not)\b[^.]{0,40}\b(surfac|leak|expos|reveal|disclos|"
    r"echo|includ)\w*[^.]{0,60}\b(error|exception|message|traceback)s?\b")


def docstring_explains_hidden_error(function_node):
    """The docstring of the function says the caught error is kept out of the new one (it may carry the payload, a
    secret, a token): the author dropped the cause on purpose."""
    docstring = ast.get_docstring(function_node) if function_node is not None else None
    return bool(docstring) and bool(HIDDEN_ERROR_DOCSTRING_PATTERN.search(" ".join(docstring.split())))


def check_error_handling(file_path, syntax_tree, changed_lines, findings):
    """SWALLOWED_ERROR: suppress(Exception) or a broad except that only logs and goes on (outside a loop over items);
    EXCEPT_ORDER: a broad except before a narrower one of the project (wemake WPS448 knows only the built-in
    exceptions); ERROR_LOST_CAUSE: raise ... from None that drops the error it caught."""
    parents = build_parent_map(syntax_tree)
    source_lines = source_lines_of(read_text(file_path))
    for node in ast.walk(syntax_tree):
        if isinstance(node, (ast.With, ast.AsyncWith)) and node.lineno in changed_lines:
            for item in node.items:
                call = item.context_expr
                documented = node.lineno <= len(source_lines) and "#" in source_lines[node.lineno - 1] or not any(
                    isinstance(item, (ast.Assign, ast.AugAssign, ast.AnnAssign, ast.Return))
                    for statement in node.body for item in ast.walk(statement))   # only calls: cleanup (close, cancel)
                if isinstance(call, ast.Call) and called_name(call) == "suppress" and not documented \
                        and not inside_loop(node, parents) and not is_best_effort_block(node, parents) \
                        and not comment_in_block(node, source_lines) and not returns_fallback_after(node, parents) \
                        and not is_optional_fill(node, parents) \
                        and any(isinstance(item, ast.Call) for statement in node.body for item in ast.walk(statement)) \
                        and not keeps_explicit_default(node.body, node.lineno, getattr(node, "end_lineno", node.lineno),
                                                       parents, node) and any(
                        attribute_chain(argument)[-1:] and attribute_chain(argument)[-1] in BROAD_EXCEPTIONS
                        for argument in call.args):
                    findings.add(CHECK, file_path, node.lineno, "SWALLOWED_ERROR",
                                 "suppress(Exception) hides every error of the block (a database error, a typo): the "
                                 "code goes on with a default value as if it worked.",
                                 "catch only the error you expect (Model.DoesNotExist, KeyError) and let the rest fail",
                                 sub_rule="suppress-broad")
        if not isinstance(node, ast.Try):
            continue
        for index, handler in enumerate(node.handlers):
            if handler.lineno not in changed_lines and not changed_lines.intersection(
                    range(handler.lineno, getattr(handler, "end_lineno", handler.lineno) + 1)):
                continue
            later = node.handlers[index + 1] if index < len(node.handlers) - 1 else None
            if is_broad_handler(handler) and later is not None and not catches_only_base_exceptions(handler, later) \
                    and not catches_only_builtin_exceptions(later):
                findings.add(BLOCKING, file_path, later.lineno, "EXCEPT_ORDER",
                             "except at line {} catches Exception before this one: this handler never runs.".format(
                                 handler.lineno),
                             "put the narrower except first")
            elif is_broad_handler(handler) and handler_lets_through(handler) and not inside_loop(node, parents) \
                    and not is_documented_handler(node, handler, source_lines) \
                    and not hands_error_on(handler, node, parents) and not is_fallback_attempt(node, parents) \
                    and not inside_error_path(node, parents) and not handler_sets_fallback(handler, node, parents) \
                    and not keeps_explicit_default(node.body, node.lineno, getattr(node, "end_lineno", node.lineno),
                                                   parents, node) \
                    and any(isinstance(item, ast.Call) and is_logging_call(item) for item in ast.walk(
                        ast.Module(body=handler.body, type_ignores=[]))) and (
                        uses_try_results_after(node, parents) or is_entry_point_handler(node, parents)):
                findings.add(CHECK, file_path, handler.lineno, "SWALLOWED_ERROR",
                             "a broad except only logs and the function goes on: the caller gets success (201, a "
                             "saved row, a default value) although the work failed.",
                             "re-raise (raise ... from exc) or return an error the caller handles; catch only the "
                             "errors you expect", sub_rule="log-and-continue")
            for raise_node in ast.walk(ast.Module(body=handler.body, type_ignores=[])):
                if isinstance(raise_node, ast.Raise) and isinstance(raise_node.cause, ast.Constant) \
                        and raise_node.cause.value is None and raise_node.exc is not None \
                        and not (handler.name and handler.name in node_source(raise_node.exc)) \
                        and not logs_caught_error(handler) and not is_intended_error_answer(raise_node, handler, node) \
                        and not explains_dropped_cause(handler, raise_node, source_lines) \
                        and not docstring_explains_hidden_error(enclosing_function_and_class(node, parents)[0]) \
                        and not maps_known_failure(raise_node, handler, node) \
                        and not names_input_of_narrow_failure(raise_node, handler) \
                        and DETAILED_ERROR_PATTERN.search(node_source(handler.type) if handler.type else "Exception"):
                    findings.add(CHECK, file_path, raise_node.lineno, "ERROR_LOST_CAUSE",
                                 "raise ... from None drops the error it caught and its message (which field, which "
                                 "row): the new error says only that something failed.",
                                 "raise ... from exc, or put the caught error's message into the new one",
                                 sub_rule="from-none")


def uses_try_results_after(try_node, parents):
    """Names the try body assigns are read after the try: after a swallowed error they are stale or missing."""
    assigned = {target.id for statement in try_node.body for node in ast.walk(statement)
                if isinstance(node, (ast.Assign, ast.AnnAssign))
                for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
                if isinstance(target, ast.Name)}
    function_node, _ = enclosing_function_and_class(try_node, parents)
    if not assigned or function_node is None:
        return False
    assigned -= {item.id for node in own_nodes(function_node) if isinstance(node, (ast.Assign, ast.AnnAssign))
                 and node.lineno < try_node.lineno and node.value is not None
                 for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
                 for item in ast.walk(target) if isinstance(item, ast.Name)}   # a default set before: a chosen fallback
    assigned -= set(parameter_names(function_node))   # text = beautify(text): on an error the input stays as it was
    assigned -= defaults_before(function_node, try_node.lineno)   # global FLAGS: the module keeps its default
    assigned -= literal_defaults_in_try(try_node)   # try: pages = [] ... pages = load(): the first line is the default
    end_line = getattr(try_node, "end_lineno", try_node.lineno)
    handler_names = {node.id for handler in try_node.handlers for statement in handler.body
                     for node in ast.walk(statement) if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)}
    flags = flags_set_in_try(try_node, function_node)
    stores_after = [node for node in own_nodes(function_node) if isinstance(node, ast.Name)
                    and isinstance(node.ctx, ast.Store) and node.lineno > end_line]
    return any(isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.lineno > end_line
               and node.id in assigned - handler_names and not in_other_branch(node, try_node, parents)
               and not set_again_before(node, stores_after, flags, parents)
               for node in own_nodes(function_node))


LITERAL_DEFAULT_CALLS = {"list", "dict", "set", "tuple", "str", "frozenset", "defaultdict", "OrderedDict"}


def is_literal_default(value):
    """None, 0, "", [], {}, (), set(), defaultdict(list): a value whose assignment cannot fail."""
    if isinstance(value, ast.Constant):
        return True
    if isinstance(value, (ast.List, ast.Tuple, ast.Set)) and not value.elts or isinstance(value, ast.Dict) and not value.keys:
        return True
    return isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id in LITERAL_DEFAULT_CALLS \
        and not value.keywords and all(isinstance(argument, ast.Name) and argument.id in LITERAL_DEFAULT_CALLS
                                       for argument in value.args)


def literal_defaults_in_try(try_node):
    """try: pages = [] / found = None / count = 0, then the work: the leading assignments of a literal cannot fail, so
    after an error the names hold that default (a written fallback), not junk."""
    names = set()
    for statement in try_node.body:
        if not (isinstance(statement, (ast.Assign, ast.AnnAssign)) and statement.value is not None
                and is_literal_default(statement.value)):
            break
        for target in (statement.targets if isinstance(statement, ast.Assign) else [statement.target]):
            names.update(item.id for item in ast.walk(target) if isinstance(item, ast.Name))
    return names


def flags_set_in_try(try_node, function_node):
    """cached = False ... try: ...; cached = True except: log; if not cached: recompute: the names the try sets to a
    constant over a default set before. The code after tests the flag and takes the other way after an error."""
    defaults = defaults_before(function_node, try_node.lineno)
    return {target.id for statement in try_node.body for node in ast.walk(statement)
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)
            for target in node.targets if isinstance(target, ast.Name) and target.id in defaults}


def set_again_before(read_node, stores_after, flags, parents):
    """The name read after the try is set again before the read: on the way that always runs before it (value = ... at
    the level of the read, for value in ...: the loop around it), or in an if on a flag of the try (if not cached:
    file_info = f.get_all()), the fallback for the failed try. A store in another if may not run and does not count."""
    read_ancestors = set()
    current = parents.get(read_node)
    while current is not None:
        read_ancestors.add(id(current))
        current = parents.get(current)
    for store in stores_after:
        if store.id != read_node.id or store.lineno >= read_node.lineno:
            continue
        current, dominates = parents.get(store), True
        while current is not None and not isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            if isinstance(current, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.ExceptHandler)) \
                    and id(current) not in read_ancestors and not (isinstance(current, ast.If) and any(
                        isinstance(item, ast.Name) and item.id in flags for item in ast.walk(current.test))):
                dominates = False
                break
            current = parents.get(current)
        if dominates:
            return True
    return False


def in_other_branch(node, anchor, parents):
    """The node and the anchor sit in branches of which only one runs: the body and the else of one if (if incident:
    ... elif case: ...), two cases of one match, two except handlers of one try. The code of one branch never reads
    the names the other one set."""
    anchor_path, current = [], anchor
    while current is not None:
        anchor_path.append(current)
        current = parents.get(current)
    anchor_index = {id(item): index for index, item in enumerate(anchor_path)}
    child, current = node, parents.get(node)
    while current is not None and id(current) not in anchor_index:
        child, current = current, parents.get(current)
    if current is None or anchor_index[id(current)] == 0:
        return False
    anchor_child = anchor_path[anchor_index[id(current)] - 1]
    return exclusive_branch(current, child) is not None and exclusive_branch(current, anchor_child) is not None \
        and exclusive_branch(current, child) != exclusive_branch(current, anchor_child)


def exclusive_branch(statement, child):
    """Which of the branches of the if, match or try (only one of them runs) holds the child; None outside them."""
    if isinstance(statement, ast.If):
        if any(child is item for item in statement.body):
            return "body"
        if any(child is item for item in statement.orelse):
            return "orelse"
    if type(statement).__name__ == "Match":
        for index, case in enumerate(statement.cases):
            if child is case:
                return "case{}".format(index)
    if isinstance(statement, ast.Try):
        for index, handler in enumerate(statement.handlers):
            if child is handler:
                return "handler{}".format(index)
    return None


def is_unbounded_loop(loop):
    """while True, while not done, for ... in count(): nothing in the loop header ends it after N times."""
    if isinstance(loop, ast.While):
        test = loop.test
        return isinstance(test, ast.Constant) and bool(test.value) or isinstance(test, ast.Name) or (
            isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not) and isinstance(test.operand, ast.Name))
    return isinstance(loop, (ast.For, ast.AsyncFor)) and isinstance(loop.iter, ast.Call) and called_name(loop.iter) == "count"


def loop_exits(statements):
    """break, return and raise that end this loop: the break of a nested loop and the code of a nested function or
    class are left out (a return or raise in a nested loop still ends this one)."""
    found, pending = [], [(statement, False) for statement in statements]
    while pending:
        node, in_nested_loop = pending.pop()
        if isinstance(node, (ast.Return, ast.Raise)) or isinstance(node, ast.Break) and not in_nested_loop:
            found.append(node)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        nested = in_nested_loop or isinstance(node, (ast.While, ast.For, ast.AsyncFor))
        pending.extend((child, nested) for child in ast.iter_child_nodes(node))
    return found


def is_retry_loop(loop):
    """The loop repeats one attempt until it works: a try whose success leaves the loop and whose handler goes on.
    A try without except is no attempt (try/finally); an exit of the loop outside the try (a deadline, a stall or
    attempt check, a condition that breaks) bounds it."""
    tries = [statement for statement in loop.body if isinstance(statement, ast.Try) and statement.handlers]
    if loop_exits([statement for statement in loop.body if not isinstance(statement, ast.Try)]):
        return False
    flag = loop.test.operand.id if isinstance(loop, ast.While) and isinstance(loop.test, ast.UnaryOp) else (
        loop.test.id if isinstance(loop, ast.While) and isinstance(loop.test, ast.Name) else "")
    for statement in tries:
        body_nodes = [node for item in statement.body + statement.orelse for node in ast.walk(item)]
        leaves = bool(loop_exits(statement.body + statement.orelse)) or any(
            isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == flag for target in node.targets)
            for node in body_nodes)
        handler_ends = bool(loop_exits([item for handler in statement.handlers for item in handler.body])) or any(
            isinstance(node, ast.Compare) for handler in statement.handlers for item in handler.body
            for node in ast.walk(item))
        if leaves and not handler_ends:
            return True
    return False


RETRY_CHOICE_COMMENT_PATTERN = re.compile(r"(?i)#.*\b(forever|for ever|keep trying|until (it )?(succeed|success|works|"
                                          r"is up|available|ready|connected)|intentional|on purpose|by design|endless)")
INTERACTIVE_INPUT_CALLS = {"input", "raw_input", "getpass", "prompt", "ask"}
RETRY_COMMENT_LINES_ABOVE = 10   # "# Send a newline ... Keep trying until successful" a few setup lines above the loop


def bounded_loop_reason(loop, function_node, source_lines, file_path):
    """Why a retry loop ends after all: next(sleeps) of a finite iterator (StopIteration), a fresh name each attempt
    (a counter of the loop or a name built in the body before the try: a file name collision passes), input() of an
    operator who answers, a management command that waits for a service at start, a comment that waits on purpose."""
    nodes = [node for statement in loop.body for node in ast.walk(statement)]
    if any(isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "next" for node in nodes):
        return "iterator"
    if any(isinstance(node, ast.Call) and called_name(node) in INTERACTIVE_INPUT_CALLS for node in nodes):
        return "interactive"
    if "/management/commands/" in "/" + file_path:
        return "command"
    first_line = max(loop.lineno - RETRY_COMMENT_LINES_ABOVE, function_node.lineno, 1)   # the comment of the step
    last_line = getattr(loop, "end_lineno", loop.lineno)
    if any(RETRY_CHOICE_COMMENT_PATTERN.search(source_lines[line - 1]) for line in range(first_line, last_line + 1)
           if line <= len(source_lines)):
        return "documented"
    fresh = {item.id for item in ast.walk(loop.target) if isinstance(item, ast.Name)} if isinstance(
        loop, (ast.For, ast.AsyncFor)) else set()

    def varies(value):   # uniquename(), uuid4(), random..., the loop counter: another value each attempt
        return any(isinstance(item, ast.Call) and FRESH_VALUE_PATTERN.search(called_name(item) or "")
                   or isinstance(item, ast.Name) and item.id in fresh for item in ast.walk(value))

    for statement in loop.body:
        if isinstance(statement, ast.Try):
            used = {node.id for item in statement.body for node in ast.walk(item) if isinstance(node, ast.Name)}
            collision = all(handler.type is not None and re.search(r"Exists|IntegrityError|Duplicate|Conflict",
                                                                    node_source(handler.type))
                            for handler in statement.handlers)
            renamed = {target.id for handler in statement.handlers for item in handler.body for node in ast.walk(item)
                       if isinstance(node, ast.Assign) and varies(node.value)
                       for target in node.targets if isinstance(target, ast.Name)}
            if (fresh | renamed) & used and collision:
                return "fresh-name"   # current_path = base + "_" + uniquename() + ext in the except
            break
        if isinstance(statement, ast.Assign) and varies(statement.value):
            fresh.update(item.id for target in statement.targets for item in ast.walk(target) if isinstance(item, ast.Name))
    if shrinks_attempt_input(nodes):
        return "shrinking"
    flag = {item.id for item in ast.walk(loop.test) if isinstance(item, ast.Name)} if isinstance(loop, ast.While) else set()
    tries = [statement for statement in loop.body if isinstance(statement, ast.Try) and statement.handlers and (
        loop_exits(statement.body + statement.orelse) or flag & {node.id for item in statement.body for node in ast.walk(item)
                                                                   if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)})]
    # only the attempts (a try whose success leaves the loop), not the time.sleep() between them
    if tries and all(handler.type is not None and set(re.findall(r"\w+", node_source(handler.type))) <= INTERRUPTION_ERRORS
                     for statement in tries for handler in statement.handlers):
        return "interrupted"   # except InterruptedError: continue: a signal broke the wait, not a failure
    if tries and advancing_names(loop) & {node.id for statement in tries for item in statement.body
                                          for node in ast.walk(item) if isinstance(node, ast.Name)}:
        return "advancing"
    return ""


# a signal or Ctrl+C broke a blocking call (os.waitpid, loop.run_forever): the loop waits again, nothing failed
INTERRUPTION_ERRORS = {"InterruptedError", "KeyboardInterrupt", "builtins"}


def advancing_names(loop):
    """Names the loop moves on each round (position += 1, attempt += 1) and the names made from them (email =
    f"{name}_{attempt}", timeout = None once attempt reaches a limit): the try reads another candidate each time,
    a walk over choices or a schedule of the attempts, not the same call repeated."""
    nodes = [node for statement in loop.body for node in ast.walk(statement)]
    names = {node.target.id for node in nodes if isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name)}
    parents = {id(child): parent for parent in nodes for child in ast.iter_child_nodes(parent)}
    for _ in range(3):   # a name made from a name made from the counter
        for node in nodes:
            if not isinstance(node, ast.Assign):
                continue
            reads = {item.id for item in ast.walk(node.value) if isinstance(item, ast.Name)}
            parent = parents.get(id(node))
            while parent is not None:
                if isinstance(parent, ast.If):
                    reads |= {item.id for item in ast.walk(parent.test) if isinstance(item, ast.Name)}
                parent = parents.get(id(parent))
            if reads & names:
                names |= {item.id for target in node.targets for item in ast.walk(target) if isinstance(item, ast.Name)}
    return names


FRESH_VALUE_PATTERN = re.compile(r"(?i)uniq|random|rand\w*|uuid\w*|token_\w+|mkstemp|mktemp|choice|urandom|"
                                 r"time_ns|perf_counter|monotonic|next|count")
SHRINKING_METHODS = {"pop", "popitem", "popleft", "remove", "discard"}


def shrinks_attempt_input(nodes):
    """Each pass makes the input of the attempt smaller, so the input runs out and the loop ends: value =
    value[:-1] (any slice of the name itself) after a UnicodeDecodeError, del report[key] (or del report[a][b]),
    candidates.pop() / .popitem() / .popleft() / .remove(x) / .discard(x) before the next attempt that reads the
    same name."""
    names = set()
    for node in nodes:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Subscript) \
                and isinstance(node.value.slice, ast.Slice) and isinstance(node.value.value, ast.Name):
            names.update(target.id for target in node.targets
                         if isinstance(target, ast.Name) and target.id == node.value.value.id)
        if isinstance(node, ast.Delete):
            for target in node.targets:
                root = target
                while isinstance(root, ast.Subscript):
                    root = root.value
                if isinstance(root, ast.Name) and root is not target:
                    names.add(root.id)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in SHRINKING_METHODS \
                and isinstance(node.func.value, ast.Name):
            names.add(node.func.value.id)
    shrinking_calls = {id(node) for node in nodes if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                       and node.func.attr in SHRINKING_METHODS}
    return any(isinstance(node, ast.Call) and id(node) not in shrinking_calls and any(
        isinstance(item, ast.Name) and item.id in names for item in ast.walk(node)) for node in nodes)


def changed_recursion_arguments(call, function_node, handler):
    """The recursive call does not repeat the same attempt: an argument is not a parameter as it came (a part of it,
    a call, a loop variable, a constant such as first_try=False), or the handler changes a parameter before the call
    (request_kwargs.pop("pageToken"), objver = cut(objver))."""
    parameters = set(parameter_names(function_node)) - {"self", "cls"}
    changed = set()
    for statement in handler.body:
        for node in ast.walk(statement):
            if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)) and getattr(node, "lineno", 0) < call.lineno:
                for target in (node.targets if isinstance(node, ast.Assign) else [node.target]):
                    changed.update(item.id for item in ast.walk(target) if isinstance(item, ast.Name))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.lineno <= call.lineno and \
                    node.func.attr in MUTATING_METHODS | {"pop", "popitem", "remove", "clear", "update"} and \
                    isinstance(node.func.value, ast.Name):
                changed.add(node.func.value.id)
            if isinstance(node, ast.Delete):
                changed.update(item.id for target in node.targets for item in ast.walk(target) if isinstance(item, ast.Name))
    for argument in list(call.args) + [keyword.value for keyword in call.keywords]:
        value = argument.value if isinstance(argument, ast.Starred) else argument
        if not (isinstance(value, ast.Name) and value.id in parameters) or value.id in changed:
            return True
    return False


def retries_only_named_errors(function_node, task_decorator):
    """max_retries=None of a task that retries only errors of the project's own classes, raised for a state that
    passes (a lock held, a conflict): autoretry_for lists only such classes, and every retry call (self.retry, a
    helper named *retry*) of the task and of the project decorators around it is in an except of such classes.
    A builtin class (OSError, Exception) also covers errors that never pass; a task with no retry call is kept."""
    autoretry = keyword_value(task_decorator, "autoretry_for")
    sites = 0
    if autoretry is not None:
        if not isinstance(autoretry, (ast.Tuple, ast.List)) or not all(
                is_project_class((attribute_chain(item) or [""])[-1]) for item in autoretry.elts):
            return False
        sites += 1
    bodies = [function_node] + [definition for decorator in function_node.decorator_list
                                if isinstance(decorator, ast.Name) for definition in project_function_definitions(decorator.id)]
    for body in bodies:
        parents = build_parent_map(body)
        for node in ast.walk(body):
            if not (isinstance(node, ast.Call) and "retry" in called_name(node).lower()):
                continue
            handler = parents.get(node)
            while handler is not None and not isinstance(handler, ast.ExceptHandler):
                handler = parents.get(handler)
            if handler is None or handler.type is None:
                return False
            caught = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
            if not all(is_project_class((attribute_chain(item) or [""])[-1]) for item in caught):
                return False
            sites += 1
    return sites > 0


@functools.lru_cache(maxsize=None)
def is_project_class(class_name):
    """The class is defined in a non-test file of the project (not a builtin or a library class)."""
    return bool(class_name) and not hasattr(builtins, class_name) and bool(repository_class_nodes(class_name))


@functools.lru_cache(maxsize=None)
def project_function_definitions(function_name):
    """Module-level definitions of a function in the project's non-test files."""
    exit_code, output, _ = run_process(["git", "grep", "-l", "-I", "-E",
                                        r"^def\s+{}\b".format(re.escape(function_name)), "--", "*.py"])
    definitions = []
    for file_path in output.splitlines() if exit_code == 0 else []:
        syntax_tree = None if is_test_module(file_path) else parsed_repository_file(file_path)
        definitions += [node for node in (syntax_tree.body if syntax_tree else [])
                        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name]
    return tuple(definitions)


def undone_on_every_error(yield_statement, after, parents):
    """try: yield; spinner.clear(); show(done) except Exception: spinner.clear(); raise: the error path does the same undo itself."""
    around = parents.get(yield_statement)
    if not isinstance(around, ast.Try):
        return False
    undo = {ast.unparse(item) for item in after}
    return any((handler.type is None or isinstance(handler.type, ast.Name) and handler.type.id in ("Exception", "BaseException"))
               and any(ast.unparse(item) in undo for item in handler.body) for handler in around.handlers)


def is_guarded_by_an_omitted_parameter(call, function_node, handler):
    """if default is not None: return self.get_style(default): the call leaves out the parameter the handler asks for, the second
    attempt has None there and does not come back here."""
    arguments = function_node.args
    named = arguments.posonlyargs + arguments.args
    defaults = dict(zip([item.arg for item in named][len(named) - len(arguments.defaults):], arguments.defaults))
    defaults.update({item.arg: value for item, value in zip(arguments.kwonlyargs, arguments.kw_defaults) if value is not None})
    passed = {item.arg for item in named[:len(call.args) + (isinstance(call.func, ast.Attribute))]} | {keyword.arg for keyword in call.keywords}
    if None in passed or any(isinstance(argument, ast.Starred) for argument in call.args):
        return False
    omitted = {name for name, value in defaults.items() if is_none_constant(value) and name not in passed}
    for branch in ast.walk(handler):
        if isinstance(branch, ast.If) and any(item is call for statement in branch.body for item in ast.walk(statement)):
            test = branch.test
            if isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.IsNot) and is_none_constant(test.comparators[0]):
                test = test.left
            if isinstance(test, ast.Name) and test.id in omitted:
                return True
    return False


def asks_a_person(function_node):
    """choice = input("> ") outside of the handlers: every attempt waits for somebody at the console, who can stop."""
    in_handlers = {id(item) for node in own_nodes(function_node) if isinstance(node, ast.ExceptHandler) for item in ast.walk(node)}
    return any(isinstance(node, ast.Call) and id(node) not in in_handlers and isinstance(node.func, (ast.Name, ast.Attribute))
               and called_name(node) in ("input", "getpass", "raw_input") for node in own_nodes(function_node))


TAKING_METHODS = {"pop", "popleft", "popitem", "get_nowait"}
PAUSING_NAMES = {"sleep", "wait", "wait_for"}


SAYING_NAMES = {"print", "debug", "info", "warning", "warn", "error", "exception", "critical", "log", "print_exc", "format_exc", "str", "repr", "format", "write", "echo"}
# errors of the data in memory or of a race for one row: the next attempt meets other data
PASSING_ERRORS = {"RuntimeError", "IntegrityError", "DoesNotExist", "KeyError", "IndexError", "StopIteration", "BlockingIOError", "InterruptedError"}


def only_says_and_repeats(call, function_node, handler):
    """The handler writes a message at most and calls again. One that repairs something first (removes a stale lock, creates the file, waits for the
    socket) or asks which error it was mostly ends after one more attempt."""
    in_call = {id(item) for item in ast.walk(call)}
    parameters = parameter_names(function_node)

    def asks_a_parameter(branch):
        return all(not isinstance(item, (ast.Call, ast.Attribute)) and (not isinstance(item, ast.Name) or item.id in parameters) for item in ast.walk(branch.test))

    nodes = [node for statement in handler.body for node in ast.walk(statement)]
    return not any(isinstance(node, (ast.For, ast.AsyncFor, ast.While, ast.Try)) or isinstance(node, ast.If) and not asks_a_parameter(node) or isinstance(node, ast.Call) and id(node) not in in_call
                   and called_name(node) not in SAYING_NAMES for node in nodes)


def next_attempt_differs(call, function_node, handler):
    """The second attempt is not the first one again: the function counts, takes an item off a list or sets a flag, the handler does anything but
    write a message; a parameter some branch of the function asks for is left out; the error is a cancellation, or one of the data in memory."""
    caught = {called.attr if isinstance(called, ast.Attribute) else called.id for called in ast.walk(handler.type) if isinstance(called, (ast.Attribute, ast.Name))} \
        if handler.type is not None else set()
    if caught & {"CancelledError", "KeyboardInterrupt"} or caught and caught <= PASSING_ERRORS \
            or not only_says_and_repeats(call, function_node, handler):
        return True
    in_handler = [node for statement in handler.body for node in ast.walk(statement)]
    shared = {name for node in own_nodes(function_node) if isinstance(node, (ast.Global, ast.Nonlocal)) for name in node.names}

    def is_kept(target):
        """an attribute, an item or a global: it is still there in the next attempt"""
        return isinstance(target, (ast.Attribute, ast.Subscript)) or isinstance(target, ast.Name) and target.id in shared

    for node in in_handler:
        if isinstance(node, (ast.Assign, ast.Delete)) and any(is_kept(target) for target in node.targets) or isinstance(node, (ast.AugAssign, ast.AnnAssign)) and is_kept(node.target):
            return True
        if isinstance(node, ast.Call) and called_name(node) in PAUSING_NAMES:
            return True
        if isinstance(node, (ast.With, ast.AsyncWith)) and any(item is call for item in ast.walk(node)):
            return True
        if isinstance(node, ast.If) and any(isinstance(item, ast.Call) and isinstance(item.func, ast.Attribute) and isinstance(item.func.value, ast.Name)
                                            and item.func.value.id in ("self", "cls") for item in ast.walk(node.test)):
            return True
    asked = set()
    for node in own_nodes(function_node):
        if isinstance(node, ast.AugAssign) and is_kept(node.target) and node.lineno < call.lineno:
            return True
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in TAKING_METHODS and node.lineno < call.lineno:
            return True
        if isinstance(node, (ast.If, ast.IfExp)):
            asked |= {name.id for name in ast.walk(node.test) if isinstance(name, ast.Name)}
    if any(isinstance(argument, ast.Starred) for argument in call.args) or None in {keyword.arg for keyword in call.keywords}:
        return False
    named = [item.arg for item in function_node.args.posonlyargs + function_node.args.args]
    named = named[1:] if named[:1] in (["self"], ["cls"]) else named
    passed = set(named[:len(call.args)]) | {keyword.arg for keyword in call.keywords}
    omitted = {*named, *(item.arg for item in function_node.args.kwonlyargs)} - passed
    return bool(omitted & asked)


def check_unbounded_retries(file_path, syntax_tree, changed_lines, findings):
    """UNBOUNDED_RETRY: a retry loop without a limit, a function that calls itself again from its except, a queue
    task that retries for ever."""
    source_lines = source_lines_of(read_text(file_path))
    parents = build_parent_map(syntax_tree)
    for function_node in [node for node in ast.walk(syntax_tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]:
        for decorator in function_node.decorator_list:
            if isinstance(decorator, ast.Call) and decorator.lineno in changed_lines and (
                    "max_retries" in [keyword.arg for keyword in decorator.keywords]
                    and is_none_constant(keyword_value(decorator, "max_retries"))
                    or isinstance(keyword_value(decorator, "retry_kwargs"), ast.Dict) and any(
                        is_literal_text(key) and key.value == "max_retries" and is_none_constant(value)
                        for key, value in zip(keyword_value(decorator, "retry_kwargs").keys,
                                              keyword_value(decorator, "retry_kwargs").values))) \
                    and not retries_only_named_errors(function_node, decorator):
                findings.add(BLOCKING, file_path, decorator.lineno, "UNBOUNDED_RETRY",
                             "{} retries for ever (max_retries=None): a permanent error repeats it without end, and a "
                             "task that is not idempotent repeats its side effects (a new row, a second e-mail).".format(
                                 function_node.name),
                             "set max_retries and retry_backoff; retry only errors that can pass (network), not Exception",
                             sub_rule="max-retries-none")
        for node in own_nodes(function_node):
            if isinstance(node, (ast.While, ast.For, ast.AsyncFor)) and node.lineno in changed_lines \
                    and is_unbounded_loop(node) and is_retry_loop(node) \
                    and not bounded_loop_reason(node, function_node, source_lines, file_path):
                findings.add(CHECK, file_path, node.lineno, "UNBOUNDED_RETRY",
                             "the loop repeats the attempt until it works, with no limit of attempts: a service that is "
                             "down or an error that never passes keeps it running for ever (a worker, the CPU).",
                             "limit the attempts (for attempt in range(MAX)), back off between them, re-raise the last error",
                             sub_rule="retry-loop")
            if isinstance(node, ast.ExceptHandler):
                is_method = isinstance(parents.get(function_node), ast.ClassDef)
                for call in [item for statement in node.body for item in ast.walk(statement) if isinstance(item, ast.Call)]:
                    # a method calls itself as self.name(); a bare name() in a method is a module function (DRF's
                    # get_attribute in RelatedField.get_attribute), not a recursion; not super().name()
                    is_self_call = isinstance(call.func, ast.Name) and not is_method or isinstance(
                        call.func, ast.Attribute) and isinstance(call.func.value, ast.Name) and \
                        call.func.value.id in ("self", "cls")
                    if called_name(call) == function_node.name and is_self_call and call.lineno in changed_lines and \
                            not changed_recursion_arguments(call, function_node, node) and not asks_a_person(function_node) \
                            and not is_guarded_by_an_omitted_parameter(call, function_node, node) and not next_attempt_differs(call, function_node, node):
                        findings.add(CHECK, file_path, call.lineno, "UNBOUNDED_RETRY",
                                     "{} calls itself again from its except with nothing that counts the attempts: an "
                                     "error that does not pass repeats without a pause until RecursionError.".format(
                                         function_node.name),
                                     "retry in a bounded loop with a pause, or pass attempts - 1 and stop at 0",
                                     sub_rule="recursive-retry")


REGISTERING_DECORATORS = {"shared_task", "task", "actor", "job", "receiver", "route", "get", "post", "put", "patch",
                          "delete", "websocket", "periodic_task"}
# they keep the function they get at decoration time (a task registry, a signal, a FastAPI/Flask route); api_view and
# action are not here: a wrapper above them still runs (functools.wraps copies the action attributes)
WRAPPING_DECORATORS = {"atomic", "cache", "lru_cache", "cache_page", "cached", "login_required", "permission_required",
                       "retry", "timed", "lock", "csrf_exempt"}
DESCRIPTOR_DECORATORS = {"classmethod", "staticmethod"}
USER_VARYING_DECORATORS = {"vary_on_headers", "vary_on_cookie", "never_cache"}


def check_decorator_order(file_path, syntax_tree, changed_lines, findings):
    """DECORATOR_ORDER: a wrapper above a decorator that registers the function (the registered function runs without
    the wrapper, or the name is no longer a task), a cache above classmethod/staticmethod, cache_page on a view that
    reads request.user without vary_on_headers/vary_on_cookie."""
    for node in ast.walk(syntax_tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) or not node.decorator_list:
            continue
        names = [decorator_name(decorator) for decorator in node.decorator_list]   # outermost first
        lines = [decorator.lineno for decorator in node.decorator_list]
        if not changed_lines.intersection(lines + [node.lineno]):
            continue
        for index, name in enumerate(names):
            inner = names[index + 1:]
            registering = [item for item in inner if item in REGISTERING_DECORATORS and item not in ("get", "post", "put",
                           "patch", "delete") or item in ("get", "post", "put", "patch", "delete") and isinstance(
                               node.decorator_list[names.index(item)], ast.Call)
                           and attribute_chain(node.decorator_list[names.index(item)].func)[:1] != ["self"]]
            if name in WRAPPING_DECORATORS and registering:
                findings.add(BLOCKING, file_path, lines[index], "DECORATOR_ORDER",
                             "@{} stands above @{}: the framework registers the inner function, so it runs without "
                             "{} (and the module name is a wrapper, not the task or the receiver).".format(
                                 name, registering[0], name),
                             "put @{} outermost (first) and the wrapper under it".format(registering[0]))
                break
            if name in {"cache", "lru_cache", "cached_property", "property"} and set(inner) & DESCRIPTOR_DECORATORS:
                findings.add(BLOCKING, file_path, lines[index], "DECORATOR_ORDER",
                             "@{} wraps a {} object, not a function: the call fails or the cache never works.".format(
                                 name, (set(inner) & DESCRIPTOR_DECORATORS).pop()),
                             "put @classmethod/@staticmethod outermost, the cache under it")
                break
        if "cache_page" in names and not set(names) & USER_VARYING_DECORATORS and any(
                attribute_chain(item)[-2:] == ["request", "user"] or attribute_chain(item)[-3:-1] == ["request", "user"]
                for item in ast.walk(node) if isinstance(item, ast.Attribute)):
            findings.add(BLOCKING, file_path, lines[names.index("cache_page")], "DECORATOR_ORDER",
                         "cache_page caches the answer of a view that depends on request.user, and the cache key does "
                         "not vary by user: the next user gets the first user's data.",
                         "add vary_on_headers('Authorization') / vary_on_cookie, or cache per user inside the view")


RESOURCE_FACTORIES = {"open", "connect", "cursor", "socket", "create_connection", "NamedTemporaryFile",
                      "TemporaryFile", "ZipFile", "TarFile", "urlopen", "Popen", "SMTP", "SMTP_SSL", "FTP"}
LAZY_WRAPPERS = {"reader", "DictReader", "iter", "map", "filter", "zip", "enumerate", "islice", "iterparse",
                 "iter_lines", "iter_content", "chain"}


# Objects of the standard library that close themselves as soon as nothing refers to them
CLOSES_ITSELF = {("io", "open"), ("codecs", "open"), ("sqlite3", "connect"), ("socket", "socket"), ("socket", "create_connection"),
                 ("tempfile", "NamedTemporaryFile"), ("tempfile", "TemporaryFile"), ("tempfile", "SpooledTemporaryFile")}
OPEN_MODE_PATTERN = re.compile(r"^[rwxab+tU]{1,4}$")


def closes_itself(call_node, imports):
    """open(path), Path.open("w"), sqlite3.connect(path), socket.socket() in a local name: when an error leaves the function, the last
    reference goes with it and the interpreter closes the file (and writes its buffer out). A handle of another library, of a storage
    or of a process stays."""
    if isinstance(call_node.func, ast.Name) and call_node.func.id == "open" and "open" not in imports:
        return True
    if resolved_callee(call_node, imports) in CLOSES_ITSELF:
        return True
    if called_name(call_node) != "open" or isinstance(call_node.func, ast.Name) or set(attribute_chain(call_node.func)[:1]) & set(imports):
        return False                        # pymupdf.open(): a function of a module
    mode = call_node.args[0] if call_node.args else keyword_value(call_node, "mode")   # Path.open(mode): no path is given
    return len(call_node.args) < 2 and (mode is None or is_literal_text(mode) and bool(OPEN_MODE_PATTERN.match(mode.value)))


def inside_finally(node, parents):
    current, child = parents.get(node), node
    while current is not None and not isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
        if isinstance(current, ast.Try) and child in current.finalbody:
            return True
        child, current = current, parents.get(current)
    return False


COMMIT_CALL_NAMES = {"commit", "acommit"}
CLEANUP_CALL_NAMES = {"close", "aclose", "release", "unlock", "shutdown", "disconnect", "cleanup", "remove", "unlink",
                      "rmtree", "dispose"}


def fills_own_result(assign_node, after, built_names):
    """old_data["css"] = text(old_obj.css) and then log_action(old_data=old_data): the target is a dict or list the
    function built itself (from a call or a literal), and the code after yield reads it again: it is filling a value
    for its own report, not restoring a state someone else sees."""
    targets = assign_node.targets if isinstance(assign_node, ast.Assign) else [assign_node.target]
    roots = set()
    for target in targets:
        while isinstance(target, (ast.Subscript, ast.Attribute)):
            target = target.value
        if not isinstance(target, ast.Name) or target.id not in built_names:
            return False
        roots.add(target.id)
    later = [node for statement in after for node in ast.walk(statement)
             if getattr(node, "lineno", 0) > getattr(assign_node, "end_lineno", assign_node.lineno)]
    return all(any(isinstance(node, ast.Name) and node.id == root and isinstance(node.ctx, ast.Load)
                   for node in later) for root in roots)


def is_success_path_tail(yield_node, after, parents):
    """The code after yield is the commit of the work, or work on an object an enclosing with provides (async with
    get_db() as session: yield session; await session.commit()): on an error it is skipped on purpose, that is the
    rollback, and the enclosing with closes the resource."""
    tail_nodes = [node for statement in after for node in ast.walk(statement)]
    if any(isinstance(node, ast.Call) and called_name(node) in CLEANUP_CALL_NAMES for node in tail_nodes):
        return False   # session.commit(); session.close(): an error skips the close, the resource leaks
    if any(isinstance(node, ast.Call) and called_name(node) in COMMIT_CALL_NAMES for node in tail_nodes):
        return True
    provided = set()
    parent = parents.get(yield_node)
    while parent is not None:
        if isinstance(parent, (ast.With, ast.AsyncWith)):
            provided.update(name.id for item in parent.items if item.optional_vars is not None
                            for name in ast.walk(item.optional_vars) if isinstance(name, ast.Name))   # as (session, chat)
        parent = parents.get(parent)
    return bool(provided) and any(isinstance(node, ast.Name) and node.id in provided for node in tail_nodes)


# set_value, setattr, setLevel: a write back; settings_snapshot(), settings_for(): a read of the settings
UNDO_CALL_PATTERN = re.compile(r"(?i)^(a?close|release|unlock|shutdown|disconnect|cleanup|clean_up|remove|unlink|rmtree|"
                               r"dispose|delete|discard|chdir|restore|reset|revert|undo|stop|terminate|kill|cancel|"
                               r"rollback|unpatch|unregister|unset|pop|clear|set(?!tings)_?\w*|leave|teardown|tear_down|"
                               r"remove_\w+|del\w*|restore_\w+|reset_\w+)$")


def undoes_after_yield(after, function_node, yield_line):
    """The code after yield undoes something (closes, releases, removes, restores a value saved before the yield):
    skipped on an error, that thing stays. Code that only reports success (exit_json(), a check that raises a
    warning, writing an audit entry for the work that succeeded) is skipped on an error on purpose."""
    before_names = {target.id for node in own_nodes(function_node) if isinstance(node, ast.Assign)
                    and node.lineno < yield_line for target in node.targets if isinstance(target, ast.Name)}
    built_names = {target.id for node in own_nodes(function_node) if isinstance(node, ast.Assign)
                   and isinstance(node.value, (ast.Call, ast.Dict, ast.List, ast.Set, ast.DictComp, ast.ListComp))
                   for target in node.targets if isinstance(target, ast.Name)}
    for statement in after:
        for node in ast.walk(statement):
            if isinstance(node, ast.Call) and UNDO_CALL_PATTERN.match(called_name(node) or ""):
                return True
            if isinstance(node, (ast.Assign, ast.AugAssign)) and any(
                    not isinstance(target, ast.Name) for target in (node.targets if isinstance(node, ast.Assign)
                                                                    else [node.target])) and any(
                    isinstance(item, ast.Name) and item.id in before_names for item in ast.walk(node.value)) \
                    and not fills_own_result(node, after, built_names):
                return True   # settings.X = old_value, os.environ[key] = previous: a restore
            if isinstance(node, ast.Delete):
                return True
    return False


def closes_on_every_error(open_node, closes, parents):
    """fd = open(p, "w"); fd.close(): nothing that can fail runs between the open and the close (path = fd.name).
    Every close is in an except
    handler: the error path is the one the code closes on, on success the resource lives on (a server socket). A close
    in except BaseException (or a bare except) runs on every error."""
    body = getattr(parents.get(open_node), "body", [])
    for following in body[body.index(open_node) + 1:] if open_node in body else []:
        if isinstance(following, ast.Expr) and following.value in closes:
            return True
        if not (isinstance(following, ast.Assign) and not any(isinstance(item, ast.Call)
                                                                for item in ast.walk(following.value))):
            break   # path = tmp.name between them cannot fail; a call can
    handlers = []
    for close in closes:
        current = parents.get(close)
        while current is not None and not isinstance(current, (ast.ExceptHandler, ast.FunctionDef, ast.AsyncFunctionDef)):
            current = parents.get(current)
        handlers.append(current if isinstance(current, ast.ExceptHandler) else None)
    if all(handlers):
        return True
    return any(handler is not None and (handler.type is None or "BaseException" in handler_exception_names(handler))
               for handler in handlers)


# calls of a resource that report an error by their result or set an option: response.read() can raise, these do not
NETWORK_FACTORIES = {"urlopen", "connect", "create_connection", "socket", "SMTP", "SMTP_SSL", "FTP"}
# a local file read or written once and closed: the call is the only step; a response of the network read in chunks
# (response.read(amount)) fails or hangs on its own, so its own calls are not safe
NON_FAILING_OWN_CALLS = {"settimeout", "setblocking", "setsockopt", "connect_ex", "fileno", "getsockname", "flush",
                         "seek", "tell", "row_factory", "set_trace_callback", "get", "keys", "items", "values"}


def only_own_calls_until_close(open_node, closes, parents):
    """sock = socket(...); sock.settimeout(2); result = sock.connect_ex(addr); sock.close(): only the resource's own
    calls run before the close (connect_ex reports an error by its result), no other code that can fail.
    conn.cursor() is not counted here: a cursor belongs to its connection, which closes it."""
    name = open_node.targets[0].id
    body = getattr(parents.get(open_node), "body", [])
    if open_node not in body:
        return False
    for following in body[body.index(open_node) + 1:]:
        if isinstance(following, ast.Expr) and following.value in closes:
            return True
        call = following.value if isinstance(following, (ast.Expr, ast.Assign)) else None
        if not (isinstance(call, ast.Call) and attribute_chain(call.func)[:1] == [name]
                and (called_name(call) in NON_FAILING_OWN_CALLS or called_name(open_node.value) not in NETWORK_FACTORIES)
                and not any(
                isinstance(item, ast.Call) for argument in call.args + [keyword.value for keyword in call.keywords]
                for item in ast.walk(argument))):
            return False
    return False


MEMORY_BUFFER_CLASSES = {"BytesIO", "StringIO", "SpooledTemporaryFile"}   # io.BytesIO(), io.StringIO(): no handle
# the keyword of the file object: tarfile.open(fileobj=), gzip.GzipFile(fileobj=), zipfile.ZipFile(file=),
# bz2.BZ2File(filename=), lzma.LZMAFile(filename=), io.TextIOWrapper(buffer=), csv.reader(csvfile)
FILE_OBJECT_KEYWORDS = ("fileobj", "file", "filename", "buffer", "f", "fp")


def wraps_memory_buffer(call_node, nodes):
    """A wrapper with no handle of its own: over a buffer in memory (buf = io.BytesIO() or io.StringIO(), by name or
    inline) or over a file object an enclosing with owns (with open(p, "wb") as out: ZipFile(out)): ZipFile(buf),
    tarfile.open(fileobj=buf), gzip.GzipFile(fileobj=buf), TextIOWrapper(buf), or sqlite3.connect(":memory:"): no
    file or socket of the system stays open on an error."""
    buffers = {target.id for node in nodes if isinstance(node, (ast.Assign, ast.AnnAssign))
               and isinstance(node.value, ast.Call) and called_name(node.value) in MEMORY_BUFFER_CLASSES
               for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
               if isinstance(target, ast.Name)}
    # with storage.open(name, "wb") as output: ZipFile(output, "w"): the with closes the only handle on an error
    buffers |= {item.optional_vars.id for node in nodes if isinstance(node, (ast.With, ast.AsyncWith))
                for item in node.items if isinstance(item.optional_vars, ast.Name)
                and any(call_node is inner for statement in node.body for inner in ast.walk(statement))}
    if call_node.args and isinstance(call_node.args[0], ast.Constant) and call_node.args[0].value == ":memory:":
        return True   # sqlite3.connect(":memory:"): no file or socket either
    targets = [keyword_value(call_node, keyword) for keyword in FILE_OBJECT_KEYWORDS] + call_node.args[:1]
    return any(isinstance(target, ast.Call) and called_name(target) in MEMORY_BUFFER_CLASSES
               or isinstance(target, ast.Name) and target.id in buffers for target in targets if target is not None)


def returns_under_no_error(return_node, function_node, parents):
    """return True of __exit__ inside if not exc_value: / if exc_type is None: the block raised nothing, there is no
    exception to swallow."""
    exception_names = {argument.arg for argument in function_node.args.args[1:]}
    parent = parents.get(return_node)
    while parent is not None and parent is not function_node:
        if isinstance(parent, ast.If) and any(return_node is item for statement in parent.body
                                              for item in ast.walk(statement)):
            test = parent.test
            if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not) and isinstance(test.operand, ast.Name) \
                    and test.operand.id in exception_names:
                return True
            if isinstance(test, ast.Compare) and isinstance(test.left, ast.Name) and test.left.id in exception_names \
                    and isinstance(test.ops[0], ast.Is) and isinstance(test.comparators[0], ast.Constant) \
                    and test.comparators[0].value is None:
                return True
        parent = parents.get(parent)
    return False


SUPPRESSION_REASON_WORDS = re.compile(r"(?i)\b(suppress\w*|swallow\w*|ignor\w*|hid(e|es|ing)|silenc\w*|on purpose|"
                                      r"deliberate\w*|intentional\w*|carry on|degraded|best[- ]effort)\b")


ERROR_HOOK_CALLS = {"unraisablehook", "excepthook", "call_exception_handler"}


def names_the_hidden_error(return_node, function_node, parents):
    """return True of __exit__ under a test of the error: if exc_type is TimeoutError, if issubclass(exc_type, self.errors), if
    self.suppress: one kind is hidden, or the one who opens the block asked for it. Exception and BaseException name no kind."""
    given = {argument.arg for argument in function_node.args.args[1:]}
    child, parent = return_node, parents.get(return_node)
    while parent is not None and child is not function_node:
        if isinstance(parent, ast.If) and child in parent.body:
            for item in ast.walk(parent.test):
                asked = []
                if isinstance(item, ast.Call) and called_name(item) in ("isinstance", "issubclass") and len(item.args) == 2:
                    asked = [item.args[0], item.args[1]]
                elif isinstance(item, ast.Compare) and isinstance(item.ops[0], (ast.Is, ast.Eq, ast.In)):
                    asked = [item.left, item.comparators[0]]
                if asked and any(isinstance(one, ast.Name) and one.id in given for one in ast.walk(asked[0])) and not any(
                        (attribute_chain(one) or [""])[-1] in ("Exception", "BaseException") for one in ast.walk(asked[1])
                        if isinstance(one, (ast.Name, ast.Attribute))) and not is_none_constant(asked[1]):
                    return True
                if isinstance(item, ast.Attribute) and SUPPRESSION_REASON_WORDS.search(item.attr.replace("_", " ")):
                    return True
        child, parent = parent, parents.get(parent)
    return False


def is_chosen_suppression(return_node, function_node, parents, source_lines):
    """return True of __exit__ that the author chose:
    - inside an except of a named narrow error (except InstanceActionNotFound: True only for that one failure);
    - with a reason in a comment of 3 words or more just above it or on its line, or in the docstring of __exit__
      ("suppress exception - it was logged and the init system notified"; "errors are swallowed on purpose"). A
      TODO is no reason;
    - under a test that names the error or asks a switch of the object (names_the_hidden_error);
    - after the error went to the hook of the interpreter for errors nobody can catch (sys.unraisablehook)."""
    if names_the_hidden_error(return_node, function_node, parents) or any(
            isinstance(item, ast.Call) and called_name(item) in ERROR_HOOK_CALLS for item in ast.walk(function_node)):
        return True
    parent = parents.get(return_node)
    while parent is not None and parent is not function_node:
        if isinstance(parent, ast.ExceptHandler) and not is_broad_handler(parent):
            return True
        parent = parents.get(parent)
    comment_lines = []
    if return_node.lineno <= len(source_lines) and "#" in source_lines[return_node.lineno - 1]:
        comment_lines.append(source_lines[return_node.lineno - 1].split("#", 1)[1])
    line_number = return_node.lineno - 1
    while 1 <= line_number <= len(source_lines) and source_lines[line_number - 1].strip().startswith("#"):
        comment_lines.append(source_lines[line_number - 1].strip().lstrip("#"))
        line_number -= 1
    comment = " ".join(comment_lines)
    if len(comment.split()) >= 3 and not POSTPONED_COMMENT_PATTERN.search(comment):
        return True
    docstring = ast.get_docstring(function_node) or ""
    return bool(SUPPRESSION_REASON_WORDS.search(docstring)) and not POSTPONED_COMMENT_PATTERN.search(docstring)


def closes_in_reraising_handler(open_node, closes, parents):
    """out = open(...); try: <work> except Exception: out.close(); raise; out.close(): the handler that closes and
    raises again covers every error of the work, and the close after the try covers success, like a finally."""
    body = getattr(parents.get(open_node), "body", [])
    if open_node not in body:
        return False
    following = body[body.index(open_node) + 1:]
    try_types = tuple(getattr(ast, name) for name in ("Try", "TryStar") if hasattr(ast, name))
    if not following or not isinstance(following[0], try_types):
        return False
    try_node = following[0]
    covers_all = any(handler.type is None or set(handler_exception_names(handler)) & {"Exception", "BaseException"}
                     for handler in try_node.handlers)
    reraising = [handler for handler in try_node.handlers if any(
        isinstance(item, ast.Raise) for item in ast.walk(handler)) and any(
        close is item for item in ast.walk(handler) for close in closes)]
    after = following[1:]
    closes_after = any(isinstance(statement, ast.Expr) and statement.value in closes for statement in after) \
        or any(close is item for statement in try_node.orelse for item in ast.walk(statement) for close in closes)
    return covers_all and len(reraising) == len(try_node.handlers) and closes_after


DELIBERATE_NO_FINALLY_PATTERN = re.compile(
    r"(?i)\b(deliberately|intentionally|on purpose|by design)\b[^.]*\b(no|not|without)\b[^.]*\bfinally\b"
    r"|\bonly (if|when|on|after) (the block |it |the body )?(exits? cleanly|succeeds|success)"
    r"|\b(on|after) success only\b")


def explains_cleanup_on_success_only(function_node, source_lines):
    """The docstring or a comment of the @contextmanager says the code after yield runs only on success on purpose:
    "There is deliberately no try/finally: an exception must leave the marker", "cleared only if the block exits
    cleanly"."""
    first_line, last_line = node_line_range(function_node)
    comments = " ".join(source_lines[line - 1].split("#", 1)[1] for line in range(first_line, last_line + 1)
                        if line <= len(source_lines) and "#" in source_lines[line - 1])
    return bool(DELIBERATE_NO_FINALLY_PATTERN.search((ast.get_docstring(function_node) or "") + " " + comments))


def check_context_managers(file_path, syntax_tree, changed_lines, findings):
    """CONTEXT_MANAGER: a resource opened without with and closed outside finally (leaks on an error), a @contextmanager
    whose cleanup after yield is not in finally, __exit__ that returns True (swallows every error), a lazy reader of
    a resource returned from inside its with block (closed before it is read)."""
    parents, imports = build_parent_map(syntax_tree), imported_from(syntax_tree)
    for function_node in [node for node in ast.walk(syntax_tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]:
        first_line, last_line = node_line_range(function_node)
        if not changed_lines.intersection(range(first_line, last_line + 1)):
            continue
        nodes = list(own_nodes(function_node))
        for node in nodes:
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) \
                    and isinstance(node.value, ast.Call) and called_name(node.value) in RESOURCE_FACTORIES \
                    and node.lineno in changed_lines and not isinstance(parents.get(node), ast.withitem):
                name = node.targets[0].id
                # journal.stdout.close() closes a pipe of the process, not journal; with fd: later manages fd
                closes = [item for item in nodes if isinstance(item, ast.Call) and called_name(item) == "close"
                          and attribute_chain(item.func) == [name, "close"]]
                if any(isinstance(item, (ast.With, ast.AsyncWith)) and any(
                        isinstance(withitem.context_expr, ast.Name) and withitem.context_expr.id == name
                        for withitem in item.items) for item in nodes):
                    continue
                returned = any(isinstance(item, ast.Return) and isinstance(item.value, ast.Name) and item.value.id == name
                               for item in nodes)
                # FileResponse(request, file_handle): the response owns the file and closes it after streaming
                # StreamingHttpResponse(FileWrapper(buf)): the same, the file is inside the wrapper the response reads
                returned = returned or any(
                    isinstance(item, ast.Call) and called_name(item).endswith("Response") and any(
                        isinstance(part, ast.Name) and part.id == name
                        for argument in item.args + [keyword.value for keyword in item.keywords]
                        for part in ast.walk(argument))
                    for item in nodes)
                if closes and not any(inside_finally(item, parents) for item in closes) and not returned \
                        and called_name(node.value) != "cursor" and not closes_itself(node.value, imports) and not only_own_calls_until_close(node, closes, parents) \
                        and not closes_on_every_error(node, closes, parents) and not wraps_memory_buffer(node.value, nodes) \
                        and not closes_in_reraising_handler(node, closes, parents) \
                        and not is_manual_script(file_path, syntax_tree):   # a sample run from a terminal: an error
                    # ends the process, and the leaked handle with it
                    findings.add(CHECK, file_path, node.lineno, "CONTEXT_MANAGER",
                                 "{} = {}(...) is closed at line {} outside finally: an error between them skips the "
                                 "close and the {} leaks (and a file loses its buffered tail).".format(
                                     name, called_name(node.value), closes[0].lineno, called_name(node.value)),
                                 "use with {}(...) as {}: or close it in finally".format(called_name(node.value), name),
                                 sub_rule="close-outside-finally")
        is_contextmanager = any(decorator_name(decorator) in ("contextmanager", "asynccontextmanager")
                                for decorator in function_node.decorator_list)
        if is_contextmanager and "lifespan" not in function_node.name \
                and not explains_cleanup_on_success_only(function_node, source_lines_of(read_text(file_path))):
            # errors of requests never reach a lifespan; "deliberately no try/finally: an exception must leave the
            # marker behind": the skipped cleanup on an error is the design
            for node in nodes:
                if isinstance(node, ast.Expr) and isinstance(node.value, ast.Yield) and not inside_finally(
                        node, parents) and not any(isinstance(item, ast.Try) and item.finalbody and any(
                            child is node for child in ast.walk(item)) for item in nodes):
                    statements = parents.get(node)
                    body = getattr(statements, "body", [])
                    after = body[body.index(node) + 1:] if node in body else []
                    if any(not isinstance(item, (ast.Return, ast.Pass, ast.Raise)) for item in after) \
                            and not is_success_path_tail(node, after, parents) \
                            and not undone_on_every_error(node, after, parents) \
                            and undoes_after_yield(after, function_node, node.lineno):   # cleanup, not just return
                        findings.add(CHECK, file_path, node.lineno, "CONTEXT_MANAGER",
                                     "{}: the code after yield is not in finally, so an error in the with block skips "
                                     "it (the reserved place, the lock, the file stays).".format(function_node.name),
                                     "wrap the yield in try: yield finally: <cleanup>", sub_rule="cleanup-after-yield")
        if function_node.name in ("__exit__", "__aexit__"):
            for node in nodes:
                if isinstance(node, ast.Return) and isinstance(node.value, ast.Constant) and node.value.value is True \
                        and not returns_under_no_error(node, function_node, parents) \
                        and not is_chosen_suppression(node, function_node, parents,
                                                      source_lines_of(read_text(file_path))):
                    findings.add(BLOCKING, file_path, node.lineno, "CONTEXT_MANAGER",
                                 "{} returns True: every exception inside the with block is swallowed, and the code "
                                 "after it goes on as if the work had succeeded.".format(function_node.name),
                                 "return None (or False), or True only for the one exception type you mean to hide",
                                 sub_rule="exit-returns-true")
        for node in nodes:
            if not isinstance(node, (ast.With, ast.AsyncWith)) or node.lineno not in changed_lines and not changed_lines.intersection(
                    range(node.lineno, getattr(node, "end_lineno", node.lineno) + 1)):
                continue
            # async with session.post(...) as response: return response: its status and headers stay readable
            names = {item.optional_vars.id for item in node.items if isinstance(item.optional_vars, ast.Name)
                     and not (isinstance(item.context_expr, ast.Call) and called_name(item.context_expr) in HTTP_METHODS
                              and isinstance(item.context_expr.func, ast.Attribute))}
            for statement in node.body:
                if not isinstance(statement, ast.Return) or statement.value is None:
                    continue
                value = statement.value
                lazy = isinstance(value, ast.Name) and value.id in names or isinstance(value, ast.GeneratorExp) and any(
                    isinstance(item, ast.Name) and item.id in names for item in ast.walk(value)) or isinstance(
                    value, ast.Call) and called_name(value) in LAZY_WRAPPERS and any(
                    isinstance(item, ast.Name) and item.id in names for item in value.args)
                if lazy:
                    findings.add(BLOCKING, file_path, statement.lineno, "CONTEXT_MANAGER",
                                 "returns a lazy reader of a resource the with block closes on return: the caller "
                                 "reads a closed file or connection.",
                                 "read it inside the with (list(...)), or move the with to the caller",
                                 sub_rule="lazy-reader-returned")


def returns_error_result(function_node):
    """A function that reports a failure by returning {'error': ...} instead of raising."""
    return any(isinstance(node, ast.Return) and isinstance(node.value, ast.Dict) and any(
        is_literal_text(key) and key.value in ERROR_RESULT_KEYS for key in node.value.keys)
               for node in own_nodes(function_node))


def calls_this_function(call_node, is_method, same_file, caller_tree, name):
    """The call can only mean the function: a method through self/cls in its own file (x.run() elsewhere is any run());
    a module function by its plain name in its file or in a file that imports it, or module.name()."""
    if is_method:
        return same_file and isinstance(call_node.func, ast.Attribute) and isinstance(call_node.func.value, ast.Name) \
            and call_node.func.value.id in ("self", "cls")
    if isinstance(call_node.func, ast.Name):
        return same_file or any(isinstance(node, ast.ImportFrom) and any(alias.name == name for alias in node.names)
                                for node in ast.walk(caller_tree))
    imported = {(alias.asname or alias.name).split(".")[0] for node in ast.walk(caller_tree)
                if isinstance(node, (ast.Import, ast.ImportFrom)) for alias in node.names}
    return isinstance(call_node.func, ast.Attribute) and isinstance(call_node.func.value, ast.Name) \
        and call_node.func.value.id in imported


# raise_on_failure=False, raise_errors=False, strict=False, fail_silently=True, ignore_errors=True, quiet=True
ERROR_MODE_PARAMETER_PATTERN = re.compile(r"(?i)raise|strict|fail|silent|ignore|suppress|quiet|check")


def error_mode_parameters(function_node):
    """Parameters with a True/False default that choose how the function fails (raise_on_failure: bool = True)."""
    arguments = function_node.args
    positional = arguments.posonlyargs + arguments.args
    pairs = list(zip(positional[len(positional) - len(arguments.defaults):], arguments.defaults)) + [
        (argument, default) for argument, default in zip(arguments.kwonlyargs, arguments.kw_defaults) if default is not None]
    return {argument.arg for argument, default in pairs if isinstance(default, ast.Constant)
            and isinstance(default.value, bool) and ERROR_MODE_PARAMETER_PATTERN.search(argument.arg)}


def chooses_error_mode(call_node, mode_parameters):
    """The caller passes the failure mode itself (raise_on_failure=False): it chose to get the error result back
    and to go on, the function raises for the other callers."""
    return any(keyword.arg in mode_parameters for keyword in call_node.keywords)


def report_ignored_error_result(file_path, function_node, findings):
    """ERROR_LOST_CAUSE: callers that drop the {'error': ...} result."""
    ignored = []
    is_method = parameter_names(function_node)[:1] in (["self"], ["cls"])
    mode_parameters = error_mode_parameters(function_node)
    for caller_file, line_number, _ in call_sites(function_node.name):
        syntax_tree = parsed_repository_file(caller_file) if not is_test_file(caller_file) else None
        if syntax_tree is None:
            continue
        if any(isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) and node.lineno == line_number
               and called_name(node.value) == function_node.name
               and calls_this_function(node.value, is_method, caller_file == file_path, syntax_tree, function_node.name)
               and not chooses_error_mode(node.value, mode_parameters)
               for node in ast.walk(syntax_tree)):
            ignored.append((caller_file, line_number, ""))
    if ignored:
        findings.add(BLOCKING, file_path, function_node.lineno, "ERROR_LOST_CAUSE",
                     "{} returns {{'error': ...}} instead of raising, and callers drop the result ({}): the failure is "
                     "lost and they answer success.".format(function_node.name, describe_callers(ignored)),
                     "raise an exception the callers handle, or check the result at each caller",
                     sub_rule="error-dict-ignored")


def queue_error_results(file_path, syntax_tree, changed_lines, deferred_checks):
    for _, function_node in changed_functions(syntax_tree, changed_lines):
        if returns_error_result(function_node):
            deferred_checks.append(functools.partial(report_ignored_error_result, file_path, function_node))
