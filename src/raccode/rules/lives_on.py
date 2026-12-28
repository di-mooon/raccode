"""lives_on.py - does a function run in a process that lives on: a request, a queue task, a thread, an endless loop?

runs_unattended(file_path, line_number)   True: such a way to the function was found. Followed by the names of the calls, up to six calls
                                          deep; a name that many functions share is followed inside its own file only.
A script a person starts and watches ends with the error, or the person stops it: what is left open or waits there harms nobody."""
import functools
import re

from raccode.core import grep_python_files, is_test_file
from raccode.facts import name_uses
from raccode.index import parsed_repository_file
from raccode.syntax import ast, attribute_chain, build_parent_map, called_name, node_source

CALLED_KINDS = (ast.FunctionDef, ast.AsyncFunctionDef)
MAX_DEPTH = 6
MAX_VISITED = 60      # functions read for one question
SHARED_NAME = 6       # a name with more definitions (get, run, send) says nothing about which one is called
# @router.post(...), @shared_task, @app.on_event(...): somebody else than a person at a terminal runs the function
REGISTERS_PATTERN = re.compile(
    r"^(?:.*\.)?(?:route|get|post|put|patch|delete|websocket|websocket_route|api_view|action|shared_task|task|actor|job|receiver|on_event|listener|event"
    r"|command_handler|message_handler|callback_query|cron|scheduled_job|periodic_task|app_context_processor|before_request|middleware|exception_handler"
    r"|errorhandler|tool|resource|subscribe|consumer|query|mutation|field|slash_command|hybrid_command|loop)$")
TERMINAL_COMMAND_PATTERN = re.compile(r"(?:^|\.)(?:command|group|callback|cli)$")
SERVED_BASE_PATTERN = re.compile(
    r"(?:View|ViewSet|Resource|Handler|Consumer|Middleware|Endpoint|Controller|Thread|Process|Worker|Service|Daemon|Server|Plugin|Entity|Coordinator|Cog|Bot|Operator)$")
HAND_RUN_PATH_PATTERN = re.compile(
    r"(?i)(?:^|/)(?:scripts?|tools?|benchmarks?|examples?|samples?|demos?|docs?|testing|misc|admin|notebooks?|tutorials?|bin|dev|devtools|ci|build|legacy"
    r"|deprecated|archive|experiments?|training|management/commands)/")
# Of these, the folders nothing but a person starts: scripts/ and ci/ may be a step of a pipeline, a tools/ or admin/ inside a package a part of it
WATCHED_PATH_PATTERN = re.compile(
    r"(?i)(?:^|/)(?:benchmarks?|(?:[^/]*[_-])?examples?|demos?|docs|notebooks?|tutorials?|deprecated|archive|experiments?|management/commands)/|^(?:tools|admin|misc)/")
STOP_FLAG_PATTERN = re.compile(r"running|stop|is_set|alive|active")
# Thread(target=f), loop.run_in_executor(None, f), scheduler.add_job(f), Depends(f), path("x/", f)
TAKES_A_FUNCTION = {"Thread", "Process", "Timer", "add_job", "Depends", "add_api_route",
                    "add_url_rule", "path", "re_path", "url", "add_handler", "schedule", "do", "connect"}


@functools.lru_cache(maxsize=None)
def named_uses(name):
    return name_uses(name)


@functools.lru_cache(maxsize=256)
def parents_in(file_path):
    tree = parsed_repository_file(file_path)
    return build_parent_map(tree) if tree is not None else {}


def is_hand_run(file_path):
    return bool(HAND_RUN_PATH_PATTERN.search(file_path)) or is_test_file(file_path)


# executor.submit(f), executor.map(f, urls): whoever waits for the pool says whether anybody watches, as with a plain call
WAITED_FOR = {"submit", "map", "imap", "imap_unordered", "starmap", "apply_async", "run_in_executor", "to_thread", "create_task", "gather", "ensure_future"}


# modules that run before the work of the process starts, whatever folder they are in; and those that start one program of maybe several (Django runs ready() of every app)
STARTS_FIRST_PATTERN = re.compile(r"(?:^|/)(?:[^/]*settings[^/]*|settings/.*|manage|apps|wsgi|asgi|celery|celeryconfig|gunicorn[^/]*)\.py$")
STARTS_PROGRAM_PATTERN = re.compile(r"(?:^|/)(?:main|__main__|__init__|app|application|server|run|config)\.py$")
STARTS_IN_FUNCTIONS = {"ready", "main", "create_app", "make_app", "configure", "setup", "run"}
FOR_TESTS_PATTERN = re.compile(r"(?i)(?:^|[/_])(?:tests?|testing|local|dev|development|ci)(?:_settings|_config)?\.py$")


@functools.lru_cache(maxsize=1)
def files_with_default_timeout():
    """{file: it runs when the module loads or the program starts} of socket.setdefaulttimeout(10): from then on every socket of the process
    that is given no timeout has this one. The last call of a file counts, None takes the limit away."""
    found = {}
    for path in grep_python_files(r"\bsetdefaulttimeout\b", "-l").splitlines():
        tree = parsed_repository_file(path) or ast.Module(body=[])
        names = {alias.asname or alias.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module == "socket"
                 for alias in node.names if alias.name == "setdefaulttimeout"}
        modules = {alias.asname or alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names if alias.name == "socket"}
        empty = {target.id for node in ast.walk(tree) if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and node.value.value is None
                 for target in node.targets if isinstance(target, ast.Name)}
        calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call) and node.args and (
            isinstance(node.func, ast.Name) and node.func.id in names
            or isinstance(node.func, ast.Attribute) and node.func.attr == "setdefaulttimeout" and isinstance(node.func.value, ast.Name) and node.func.value.id in modules)]
        if not calls:
            continue
        last = max(calls, key=lambda node: node.lineno)
        if isinstance(last.args[0], ast.Constant) and last.args[0].value is None or isinstance(last.args[0], ast.Name) and last.args[0].id in empty:
            continue
        function = around(last, parents_in(path))[0]
        found[path] = function is None or function.name in STARTS_IN_FUNCTIONS
    return found


def has_default_timeout(file_path):
    """The file sets the timeout of all sockets itself, or a module does that runs first: the settings, the one that starts the program, the package
    around the file. urlopen(), smtplib and the other clients of the standard library keep to it; requests does not, it asks for no limit."""
    return any(path == file_path or runs_first and not is_test_file(path) and not FOR_TESTS_PATTERN.search(path)
               and (STARTS_FIRST_PATTERN.search(path) or STARTS_PROGRAM_PATTERN.search(path) and file_path.startswith(path[:path.rfind("/") + 1]))
               for path, runs_first in files_with_default_timeout().items())


def is_endless(loop):
    """while True: ... sleep(5), or no way out of it; one that breaks off (the next page, the next chunk) ends with its data."""
    if not isinstance(loop.test, ast.Constant):
        return bool(STOP_FLAG_PATTERN.search(node_source(loop.test)))
    inner = [node for statement in loop.body for node in ast.walk(statement)]
    return any(isinstance(node, ast.Call) and called_name(node) in ("sleep", "wait") for node in inner) \
        or not any(isinstance(node, (ast.Break, ast.Return)) for node in inner)


def is_watched(file_path, line_number):
    """A person starts it and sees that it hangs; not a loop, a thread or a route that merely lies in such a folder."""
    return bool(WATCHED_PATH_PATTERN.search(file_path)) and not runs_unattended(file_path, line_number)


def around(node, parents):
    """(function, class of it, stands in an endless loop, stands under if __name__) of the code the node is in."""
    function, owner, in_loop, in_main = None, None, False, False
    above = parents.get(node)
    while above is not None:
        if isinstance(above, CALLED_KINDS) and function is None:
            function = above
        elif isinstance(above, ast.ClassDef):
            owner = above
            break
        elif isinstance(above, ast.While) and function is None:
            in_loop = in_loop or is_endless(above)
        elif isinstance(above, ast.If) and "__name__" in node_source(above.test):
            in_main = True
        above = parents.get(above)
    return function, owner, in_loop, in_main


def is_served(function, owner):
    """The framework or a thread runs it."""
    names = [".".join(attribute_chain(item.func if isinstance(item, ast.Call) else item)) for item in function.decorator_list]
    return any(REGISTERS_PATTERN.search(name) for name in names) or owner is not None and any(
        SERVED_BASE_PATTERN.search((attribute_chain(base) or [""])[-1]) for base in owner.bases)


def is_terminal_command(function):
    return any(TERMINAL_COMMAND_PATTERN.search(".".join(attribute_chain(item.func if isinstance(item, ast.Call) else item))) for item in function.decorator_list)


def nodes_named(file_path, line_number, name):
    """Calls of the name on the line, and places that hand the function over as a value."""
    tree = parsed_repository_file(file_path)
    if tree is None:
        return
    parents = parents_in(file_path)
    for node in ast.walk(tree):
        if getattr(node, "lineno", None) != line_number or not (
                isinstance(node, ast.Name) and node.id == name or isinstance(node, ast.Attribute) and node.attr == name):
            continue
        above = parents.get(node)
        if isinstance(above, ast.Call) and above.func is node:
            yield above, False
        elif isinstance(above, ast.keyword) or isinstance(above, ast.Call):
            taker = parents.get(above) if isinstance(above, ast.keyword) else above
            if isinstance(taker, ast.Call):
                yield taker, True


@functools.lru_cache(maxsize=None)
def runs_unattended(file_path, line_number):
    tree = parsed_repository_file(file_path)
    if tree is None or is_hand_run(file_path):
        return False
    inside = [node for node in ast.walk(tree) if isinstance(node, CALLED_KINDS) and node.lineno <= line_number <= node.end_lineno]
    if not inside:
        return False
    first = max(inside, key=lambda node: node.lineno)
    if any(isinstance(node, ast.While) and isinstance(node.test, ast.Constant) and is_endless(node) and node.lineno <= line_number <= node.end_lineno for node in ast.walk(first)):
        return True
    seen, waiting = {(file_path, first.lineno)}, [(file_path, first, 0)]
    while waiting and len(seen) <= MAX_VISITED:
        path, function, depth = waiting.pop(0)
        above, owner, _, _ = around(function, parents_in(path))
        if above is not None and owner is None:   # a function inside another: the outer one says who runs it
            owner = around(above, parents_in(path))[1]
        if is_served(function, owner) and not is_hand_run(path):
            return True
        if is_terminal_command(function) or depth >= MAX_DEPTH:
            continue
        name = owner.name if function.name == "__init__" and owner is not None else function.name
        uses = named_uses(name)
        is_shared = sum(1 for use in uses if re.match(r"\s*(?:async\s+)?def\s", use[2])) > SHARED_NAME
        for used_in, number, text in uses:
            if not used_in.endswith(".py") or is_hand_run(used_in) or is_shared and used_in != path or re.match(r"\s*(?:from|import|def|async\s+def|class|#)\b", text):
                continue
            for call, is_handed_over in nodes_named(used_in, number, name):
                caller, _, in_loop, in_main = around(call, parents_in(used_in))
                if in_main:
                    continue
                is_waited_for = called_name(call) in WAITED_FOR
                if in_loop or is_handed_over and not is_waited_for and (caller is None or called_name(call) in TAKES_A_FUNCTION):
                    return True
                if caller is not None and (used_in, caller.lineno) not in seen:
                    seen.add((used_in, caller.lineno))
                    waiting.append((used_in, caller, depth + 1))
    return False
