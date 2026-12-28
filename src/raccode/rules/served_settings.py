"""served_settings.py - DEBUG_ON: which settings a server of the project really runs with.

judge(file_path, line_number)   "served": the module a server loads keeps this DEBUG = True; "not served": something in the repository says it does
                                not (another module, a later value, a development or example module); "only": nothing here starts a server, and
                                manage.py and wsgi.py have no other settings to load; "unknown": the rest."""
import functools
import os
import posixpath
import re

from raccode.core import read_git, read_text, untracked_files
from raccode.index import parsed_repository_file
from raccode.rules.debug_settings import NAMED_SETTINGS_PATTERN, is_default_class
from raccode.syntax import ast, node_source

STARTS_SERVER_PATTERN = re.compile(
    r"\b(?:gunicorn|uwsgi|daphne|uvicorn|hypercorn|waitress(?:-serve)?|granian|mod_wsgi\S*|runserver|WSGIScriptAlias|flask run)\b|\bwsgi-file\b"
    r"|\bpython3?\s+\S*(?:app|main|run|server|wsgi)\.py|-m flask\b")
OPTION_SETTINGS_PATTERN = re.compile(r"""--settings[= ]["']?([\w.]+)""")
SERVER_ENTRY_PATTERN = re.compile(r"\b(\w[\w.]*\.[aw]sgi)\b")
DEFAULT_IN_SHELL_PATTERN = re.compile(r"\$\{\w+:-([\w.]+)")   # DJANGO_SETTINGS_MODULE=${SETTINGS:-shop.settings.production}
DEPLOYMENT_FILE_PATTERN = re.compile(
    r"(?i)(?:^|/)(?:[^/]*(?:Dockerfile|Containerfile)[^/]*|[^/]*compose[^/]*\.ya?ml|procfile|[^/]*\.(?:sh|service|ini|conf|ya?ml|toml|cfg|j2|env|tf|nix)"
    r"|entrypoint[^/]*|\.env[^/]*|app\.json|start|run)$")
NOT_A_START_PATTERN = re.compile(r"(?i)^\.github/|^\.circleci/|\.(?:toml|cfg|nix)$|(?:^|/)(?:pytest|tox)\.ini$")   # a check of the code, a list of packages
PRODUCTION_FILE_PATTERN = re.compile(r"(?i)(?:^|[/._-])prod(?:uction)?(?:$|[/._-])")
CAMEL_CASE_PATTERN = re.compile(r"(?<=[a-z])(?=[A-Z])")   # devSettings.py
ONE_STEP_LINE_PATTERN = re.compile(r"^\s*RUN\b|collectstatic|pytest|manage\.py test")   # settings of a step of the build, not of the server
DEVELOPMENT_NAME = r"dev|devel|development|local|localdev|tests?|testing|ci|debug|e2e"
DEVELOPMENT_FILE_PATTERN = re.compile(r"(?i)(?:^|[/._-])(?:%s|example|sample|demo)(?:$|[/._-])" % DEVELOPMENT_NAME)
DEVELOPMENT_MODULE_PATTERN = re.compile(r"(?i)(?:^|[/._-])(?:%s|build)(?:$|[._-])" % DEVELOPMENT_NAME)
NOT_FOR_VISITORS_PATTERN = re.compile(r"(?i)stag|test|dev|local|ci\b")
EXAMPLE_PATH_PATTERN = re.compile(r"(?i)(?:^|/)(?:[^/]*[_-])?(?:examples?|samples?|demos|tests?|playground|tutorials?|sandbox)(?:[_-][^/]*)?/|(?:^|/)(?:sample|demo|example)_?proj(?:ect)?/")
SETTINGS_WORD_PATTERN = re.compile(r"(?i)settings|config|conf\b")
SETTINGS_NAMES = {"INSTALLED_APPS", "ROOT_URLCONF", "MIDDLEWARE", "MIDDLEWARE_CLASSES", "DATABASES", "WSGI_APPLICATION", "ALLOWED_HOSTS", "SECRET_KEY", "TEMPLATES"}
OTHER_DEBUG_PATTERN = re.compile(r"(?m)^\s*DEBUG\s*(?::\s*bool\s*)?=\s*(?!True)")
ANY_DEBUG_PATTERN = re.compile(r"(?m)^[ \t]*DEBUG\s*[:=]")
NOT_PROGRAM_PATTERN = re.compile(r"(?i)(?:^|[/_.-])(?:tests?|testing|examples?|demos?|samples?|docs?|fixtures?)(?:$|[/_.-])")
READS_ENVIRONMENT_PATTERN = re.compile(r"environ|getenv|env\(|config\(")
VARIABLE_PATTERN = re.compile(r"[A-Z][A-Z0-9_]{2,}")
TAKES_PRODUCTION_PATTERN = re.compile(r"(\w*(?:ENV|CONFIG|SETTINGS|MODE|STAGE)\w*)[\"']?\s*[:= ].{0,40}prod")
SERVER_SIDE_MODULE_PATTERN = re.compile(r"local|prod|secret|private|custom|override|site")
PROJECT_FILES = {"manage.py", "package.json", "pyproject.toml", "setup.py"}
MAX_DEPLOYMENT_FILE_SIZE = 200_000


@functools.lru_cache(maxsize=None)
def repository_files():
    return tuple(sorted({path for path in read_git(["ls-files"]).splitlines() + untracked_files().splitlines() if path and os.path.isfile(path)}))


@functools.lru_cache(maxsize=None)
def deployment_texts():
    return {path: read_text(path) for path in repository_files()
            if DEPLOYMENT_FILE_PATTERN.search(path) and os.path.getsize(path) < MAX_DEPLOYMENT_FILE_SIZE}


@functools.lru_cache(maxsize=None)
def module_files(name):
    """Files a dotted name can mean, the shortest path first: the folder the server starts in is not known."""
    ends = "/" + name.replace(".", "/") + ".py", "/" + name.replace(".", "/") + "/__init__.py"
    return sorted((path for path in repository_files() if ("/" + path).endswith(ends)), key=len)


def settings_named(text):
    """Settings modules a deployment file names for the server, a step of the build left out."""
    lines = "\n".join(line for line in DEFAULT_IN_SHELL_PATTERN.sub(r"\1", text.replace("\\\n", " ")).split("\n") if not ONE_STEP_LINE_PATTERN.search(line))
    return set(NAMED_SETTINGS_PATTERN.findall(lines)) | set(OPTION_SETTINGS_PATTERN.findall(lines))


def is_development_module(file_path):
    return bool(DEVELOPMENT_MODULE_PATTERN.search(CAMEL_CASE_PATTERN.sub("_", os.path.basename(file_path))))


def imported_file(statement, file_path):
    if not statement.level:
        return (module_files(statement.module or "") or [None])[0]
    folder = os.path.dirname(file_path)
    for _ in range(statement.level - 1):
        folder = os.path.dirname(folder)
    stem = posixpath.join(folder, *(statement.module or "").split("."))
    return next((path for path in (stem.rstrip("/") + ".py", posixpath.join(stem, "__init__.py")) if os.path.isfile(path)), None)


def last_debug(file_path, seen=()):
    """(file, line) of the DEBUG the module ends with, star imports followed; (None, 0): a module that is only on the server; None: no DEBUG."""
    tree = parsed_repository_file(file_path)
    if tree is None or file_path in seen:
        return None
    found = None

    def read(body):
        nonlocal found
        for statement in body:
            if isinstance(statement, ast.ImportFrom) and any(alias.name in ("*", "DEBUG") for alias in statement.names):
                source = imported_file(statement, file_path)
                value = last_debug(source, (*seen, file_path)) if source else None
                if value is not None:
                    found = value
                elif source is None and statement.module and SERVER_SIDE_MODULE_PATTERN.search(statement.module):
                    found = None, 0
            elif isinstance(statement, (ast.Assign, ast.AnnAssign)):
                targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
                if any(isinstance(target, ast.Name) and target.id == "DEBUG" for target in targets):
                    found = file_path, statement.lineno
            elif isinstance(statement, ast.If) and "__name__" not in node_source(statement.test):
                read(statement.body)
                read(statement.orelse)
            elif isinstance(statement, ast.Try):
                read(statement.body)
                for handler in statement.handlers if found is None or found[0] is not None else ():
                    read(handler.body)
            elif isinstance(statement, ast.With):
                read(statement.body)
    read(tree.body)
    return found


def variables_asked(test, tree):
    """Environment variables a condition reads, through a name of the module too."""
    asked, texts = set(), [test] if READS_ENVIRONMENT_PATTERN.search(node_source(test)) else []
    names = {node.id for node in ast.walk(test) if isinstance(node, ast.Name)}
    for statement in tree.body:
        if isinstance(statement, ast.Assign) and READS_ENVIRONMENT_PATTERN.search(node_source(statement.value)):
            taken = {target.id for target in statement.targets if isinstance(target, ast.Name)} & names
            asked |= taken
            texts += [statement.value] if taken else []
    return asked | {node.value for text in texts for node in ast.walk(text)
                    if isinstance(node, ast.Constant) and isinstance(node.value, str) and VARIABLE_PATTERN.fullmatch(node.value)}


def holds_without_variable(test, in_body):
    """if not os.environ.get("PRODUCTION"): the branch is taken where nobody sets the variable."""
    is_denied = isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not) or isinstance(test, ast.Compare) and isinstance(
        test.ops[0], (ast.NotEq, ast.NotIn, ast.Is))
    return is_denied == in_body


def is_ruled_out_by_condition(tree, line_number, texts):
    for node in ast.walk(tree):
        if isinstance(node, ast.If) and node.lineno < line_number <= node.end_lineno:
            asked = variables_asked(node.test, tree)
            in_body = any(statement.lineno <= line_number <= statement.end_lineno for statement in node.body)
            if not asked or not holds_without_variable(node.test, in_body) or any(name in text for name in asked for text in texts.values()):
                return True
    return False


def judge_class(owner, tree, near):
    """class DevelopmentConfig(Config): DEBUG = True: served when it is the default and the deployment does not ask for production."""
    is_for_development = re.search(r"(?i)dev|local|test|debug", owner.name) or any(
        isinstance(item, ast.Assign) and isinstance(item.value, ast.Constant) and re.fullmatch(r"(?i)dev\w*|local|test\w*", str(item.value.value))
        for item in owner.body)
    if is_for_development and not is_default_class(owner.name, tree):
        return "not served"
    classes = [node for node in tree.body if isinstance(node, ast.ClassDef)]
    if any(re.search(r"(?i)prod", node.name) for node in classes):
        for path, text in near.items():
            if not DEVELOPMENT_FILE_PATTERN.search(path) and any(
                    re.search(r"\b{}\b".format(re.escape(name)), read_text(code)) for name in set(TAKES_PRODUCTION_PATTERN.findall(text))
                    for code in repository_files() if code.endswith(".py")):
                return "not served"
    if any(re.search(r"(?i)prod|live|deploy", node.name) and any(node_source(base) == owner.name for base in node.bases)
           and "DEBUG" in node_source(node) for node in classes):
        return "not served"
    return "served"


def is_near(path, file_path, projects):
    """Not in the folder of another program of the repository."""
    folder = os.path.dirname(path) + "/"
    return not any(folder.startswith(project + "/") and not file_path.startswith(project + "/") for project in projects)


def settings_of_server(file_path, named, servers, texts):
    """Names from wsgi.py and asgi.py, where the deployment names none or only a staging one; then from manage.py."""
    project = os.path.dirname(os.path.dirname(file_path))
    folders = {os.path.dirname(file_path), project}
    parents = {project, os.path.dirname(project), file_path.split("/")[0]}
    named = set(named)
    if all(NOT_FOR_VISITORS_PATTERN.search(name) for name in named):
        for entry in ("wsgi.py", "asgi.py"):
            if entry == "asgi.py" and named and not any(re.search(r"daphne|uvicorn|hypercorn|asgi", texts[path]) for path in servers):
                continue
            for path in repository_files():
                folder = os.path.dirname(path)
                if os.path.basename(path) == entry and (folder in folders or os.path.dirname(folder) in parents):
                    named |= set(NAMED_SETTINGS_PATTERN.findall(read_text(path)))
    if not named:
        for path in repository_files():
            if os.path.basename(path) == "manage.py":
                named |= set(NAMED_SETTINGS_PATTERN.findall(read_text(path)))
    return named


def sibling_without_debug(file_path):
    """settings/heroku.py next to settings/base.py sets DEBUG to something else."""
    folder = os.path.dirname(file_path)
    return any(os.path.dirname(path) == folder and path.endswith(".py") and path != file_path and not DEVELOPMENT_FILE_PATTERN.search(os.path.basename(path))
               and OTHER_DEBUG_PATTERN.search(read_text(path)) and "import" in read_text(path) for path in repository_files())


def is_only_settings(file_path):
    """manage.py and wsgi.py (asgi.py) name this module, and no other file of the program sets DEBUG: wherever it is started, it runs with this value."""
    def naming(*entries):
        return [path for path in repository_files() if os.path.basename(path) in entries
                and any(file_path in module_files(name) for name in NAMED_SETTINGS_PATTERN.findall(read_text(path)))]
    managers = [path for path in repository_files() if os.path.basename(path) == "manage.py"]
    if len(managers) != 1 or managers != naming("manage.py") or not naming("wsgi.py", "asgi.py") or NOT_PROGRAM_PATTERN.search(file_path):
        return False   # several programs side by side are exercises or examples as a rule
    program = os.path.dirname(managers[0])
    if program and any(os.path.basename(path) == "setup.py" and is_in_folder(program, os.path.dirname(path)) for path in repository_files()):
        return False   # a library, and the project its tests run in
    return not any(path != file_path and path.endswith(".py") and is_in_folder(path, program) and not NOT_PROGRAM_PATTERN.search(path)
                   and ANY_DEBUG_PATTERN.search(read_text(path)) for path in repository_files())


def is_in_folder(path, folder):
    return not folder or path.startswith(folder + "/")


@functools.lru_cache(maxsize=None)
def judge(file_path, line_number):
    tree = parsed_repository_file(file_path)
    if tree is None:
        return "unknown"
    if EXAMPLE_PATH_PATTERN.search(file_path) or any(
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.lineno < line_number <= node.end_lineno for node in ast.walk(tree)):
        return "not served"
    owner = next((node for node in tree.body if isinstance(node, ast.ClassDef) and node.lineno < line_number <= node.end_lineno), None)
    names = {target.id for node in ast.walk(tree) if isinstance(node, ast.Assign) for target in node.targets if isinstance(target, ast.Name)}
    if owner is None and not names & SETTINGS_NAMES and not SETTINGS_WORD_PATTERN.search(file_path):
        return "not served"
    projects = {os.path.dirname(path) for path in repository_files() if os.path.basename(path) in PROJECT_FILES} - {""}
    texts = {path: text for path, text in deployment_texts().items() if is_near(path, file_path, projects)}
    started_in = [path for path, text in texts.items() if not NOT_A_START_PATTERN.search(path) and STARTS_SERVER_PATTERN.search(text)]
    servers = [path for path in started_in if not DEVELOPMENT_FILE_PATTERN.search(path)]
    if is_ruled_out_by_condition(tree, line_number, deployment_texts()):
        return "not served"
    if not servers:
        if is_development_module(file_path):
            return "not served"
        return "only" if owner is None and is_only_settings(file_path) else "unknown"
    if owner is not None:
        return judge_class(owner, tree, texts)
    # compose.prod.yml next to compose.yml: what the first one names is what visitors get
    for_visitors = {name for path, text in texts.items() if PRODUCTION_FILE_PATTERN.search(path) and not NOT_A_START_PATTERN.search(path)
                    for name in settings_named(text) if module_files(name)}
    by_server = for_visitors or {name for path in servers for name in settings_named(texts[path]) if module_files(name)}
    if not by_server:   # gunicorn config.asgi: the default of that file is what the server gets
        by_server = {name for path in servers for entry in SERVER_ENTRY_PATTERN.findall(texts[path]) for code in module_files(entry)[:1]
                     for name in NAMED_SETTINGS_PATTERN.findall(read_text(code)) if module_files(name)}
    if is_development_module(file_path):
        return "served" if by_server and all(file_path in module_files(name) for name in by_server) else "not served"
    named = for_visitors or by_server | {name for path, text in texts.items() if not DEVELOPMENT_FILE_PATTERN.search(path) and not NOT_A_START_PATTERN.search(path)
                         for name in settings_named(text) if module_files(name)}
    named = settings_of_server(file_path, named, servers, texts)
    if not named:
        return "unknown"
    if os.path.basename(file_path) != "settings.py" and sibling_without_debug(file_path):
        named = {name for name in named if not DEVELOPMENT_MODULE_PATTERN.search(name)}
    for name in named:
        same = module_files(name)
        if same and last_debug(file_path if file_path in same else same[0]) == (file_path, line_number):
            return "served"
    return "not served"
