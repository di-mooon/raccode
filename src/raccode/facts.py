"""Facts of the project several rules ask for: users of a name, callers, kinds of files."""
import functools
import itertools
import json
import os
import posixpath
import re

from raccode.core import (
    COMMENT_LINE_STARTS, IMPORT_LINE_STARTS, SCRIPT_FILE_PATTERN, find_django_folder, is_skipped_path, is_test_file,
    read_text, run_git, run_process,
)
from raccode.syntax import (
    ast, attribute_chain, called_name, class_base_names, import_nodes, is_literal_text, iterate_functions, keyword_value,
    node_line_range, node_source, own_nodes,
)
from raccode.index import (
    LIST_VIEW_BASES, MAX_MODEL_PARENT_DEPTH, MODEL_KEY_MARK, OWNER_FIELD_NAMES, parsed_repository_file,
)

# a demo kept on purpose as a standalone copy: never the existing code a script should reuse
# examples, samples and demos are standalone on purpose: vsan-samples/, examples/llm/, docs/
EXAMPLE_COPY_PATH_PATTERN = re.compile(r"(?:^|/)(?:[\w.]+[-_])?(?:examples?|samples?|demos?|docs)/")
TEACHING_PATH_PATTERN = re.compile(r"(?:^|/)(?:testing|exemples|exercices|tutorials?|demos?|mocks?)/")   # samples and helpers for tests
MAXIMUM_CONSTANTS_IN_MESSAGE = 3
SAVE_METHODS = {"save", "delete", "refresh_from_db", "full_clean"}
HTTP_LIBRARIES = {"requests", "httpx"}
# payment SDKs whose resource classes call the provider's API: stripe.Refund.create, braintree.Transaction.sale,
# paypalrestsdk.Payment.create, chargebee.Subscription.create, recurly.Account.get
PAYMENT_SDK_MODULES = {"stripe", "braintree", "paypalrestsdk", "chargebee", "recurly"}
HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options", "request"}
CELERY_START_METHODS = {"delay", "apply_async"}

# do_complete (python-social-auth), complete_social_login (allauth): the OAuth state parameter guards the callback
OAUTH_COMPLETE_CALLS = {"do_complete", "complete_social_login", "authorize_access_token", "fetch_token"}
# def webhook(request), def paypal_ipn(request), def stripe_callback(request): another server posts there, no browser
SERVER_CALLBACK_NAME_PATTERN = re.compile(r"(?i)(?:^|_)(?:webhooks?|ipn|hooks?|callback|notify)(?:_|$)")

READ_ONLY_RESPONSE_PATTERN = re.compile(r"^(?:Http\w*|Json\w*|\w*Response|\w*Error|\w*Exception|BadRequest"
                                        r"|PermissionDenied|Http404)$")
REQUEST_DATA_ATTRIBUTES = {"data", "POST", "GET", "query_params", "initial_data"}

# Names that say nothing about the value; numbered copies (tmp2) count too
# Classes found by the framework without a reference by name
REGISTERED_CLASS_BASES = {"AppConfig", "BaseCommand", "Migration"}
BROWSER_TEST_FOLDER_PATTERN = re.compile(r"(^|/)(tests?|e2e|cypress|playwright)/")

READ_ONLY_DATABASE_PATTERN = re.compile(r"(?i)replica|read_?only|reader|reporting|analytics")


def is_atomic_context(node):
    """transaction.atomic in any form (atomic, atomic(), atomic(using=...), the decorator, django.db.transaction
    .atomic) that writes: atomic(using=REPLICA_DB) on a read replica only keeps one snapshot and writes nothing."""
    if "atomic" not in attribute_chain(node):
        return False
    if isinstance(node, ast.Call):
        database = keyword_value(node, "using")
        database = database if database is not None else (node.args[0] if node.args else None)
        if database is not None and not isinstance(database, ast.Lambda) and \
                READ_ONLY_DATABASE_PATTERN.search(node_source(database)):
            return False
    return True


def is_registered_class(class_node):
    """A class the framework finds by itself (AppConfig, management Command): no reference by name is needed."""
    return bool(REGISTERED_CLASS_BASES.intersection(class_base_names(class_node)))


def model_label(model_key):
    """Class name of a model key (file::Profile -> Profile) for messages."""
    return model_key.rsplit(MODEL_KEY_MARK, 1)[-1]


# Constants frozen on purpose (a migration keeps the values of its day) or written per environment (settings/ci.py
# repeats settings/base.py): the same value there is no copy to reuse.
# also long_running_migrations/ and db_migration/
FROZEN_CONSTANT_PATH_PATTERN = re.compile(r"(?:^|/|_)(?:migrations|alembic|db_migrations?)/")

# Smoke and rehearsal scripts check a built release from outside: they write its values on purpose, like a test.
REHEARSAL_SCRIPT_PATTERN = re.compile(r"(?:^|/)[^/]*(?:smoke|rehearsal)[^/]*(?:/|\.py$)", re.IGNORECASE)


def is_rehearsal_script(file_path):
    return bool(REHEARSAL_SCRIPT_PATTERN.search(file_path))


# An Alembic revision (down_revision = '...'): a migration keeps the values of its day, wherever its folder is
REVISION_FILE_PATTERN = re.compile(r"^down_revision\s*(?::[^=]+)?=", re.M)


@functools.lru_cache(maxsize=None)
def is_frozen_constant_file(file_path):
    """A migration: by its folder (migrations/, alembic/, db_migration/) or by its content (an Alembic revision)."""
    return bool(FROZEN_CONSTANT_PATH_PATTERN.search(file_path)) or (
        file_path.endswith(".py") and bool(REVISION_FILE_PATTERN.search(read_text(file_path))))


def imported_module_files(syntax_tree, file_path):
    """Path stems (a/b/models) of the modules a file imports, relative imports resolved from its folder."""
    stems, folder = set(), os.path.dirname(file_path)
    for node in import_nodes(syntax_tree):
        if isinstance(node, ast.Import):
            stems.update(alias.name.replace(".", "/") for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module.replace(".", "/") if node.module else ""
            if node.level:
                parent = folder
                for _ in range(node.level - 1):
                    parent = os.path.dirname(parent)
                base = "/".join(part for part in (parent, base) if part)
            stems.add(base)
            stems.update("/".join(part for part in (base, alias.name) if part) for alias in node.names)
    return frozenset(stem for stem in stems if stem)

# folders of files that only tests and stories of a frontend read
TEST_HELP_PATTERN = re.compile(r"(?:^|/)(?:[\w-]*fixtures?|[\w-]*(?:story|stories)[-_][\w-]+|tests?|test-(?:utils?|helpers?|data|support|cases?|setup)|(?:e2e|unit|integration|ui|visual|browser)-tests?|tests?-(?:py|js|ts|e2e)|(?:[\w-]+-)?e2e|cypress|playwright|mocks?|__\w+__|\.?storybook|stories)/|[._-](?:figma|story|stories|spec|specs|test|tests|vitest|cy)\.|(?:^|/)mocks?(?:[._-]\w+)?\.[cm]?[jt]sx?$")

# tests, fixtures and seed data repeat their setup on purpose: each test reads on its own. Python files in seed/ are the
# program that writes the data, or a package that only has this name
TEST_COPY_PATH_PATTERN = re.compile(r"(?:^|/)(?:tests?|__tests__|__testfixtures__|e2e|fixtures?)/|(?:^|/)seeds?/(?!.*\.py$)"
                                    r"|(?:^|/)test_[^/]*\.py$"
                                    r"|_tests?\.py$|(?:^|/)conftest\.py$|[._-](?:tests?|spec|cy|clienttest|servertest)\.[cm]?[jt]sx?$"
                                    r"|(?:^|/)[^/]*(?:seed|fixture)[^/]*\.[cm]?[jt]sx?$", re.IGNORECASE)

ROUTE_DECORATOR_METHODS = {"get", "post", "put", "patch", "delete", "head", "options", "route", "api_route",
                           "websocket"}


def is_standalone_script(syntax_tree):
    """A module that ends in if __name__ == "__main__": a script run on its own."""
    return syntax_tree is not None and any(
        isinstance(node, ast.If) and isinstance(node.test, ast.Compare) and isinstance(node.test.left, ast.Name)
        and node.test.left.id == "__name__" for node in syntax_tree.body)


TASK_DECORATOR_NAMES = {"shared_task", "task", "actor", "job", "periodic_task", "db_task"}


def is_task_decorator(decorator):
    """@shared_task, @app.task(...), @dramatiq.actor, @job: a queue task, called by .delay() or a schedule."""
    return called_name(decorator) in TASK_DECORATOR_NAMES if isinstance(decorator, ast.Call) else (
        attribute_chain(decorator)[-1:] and attribute_chain(decorator)[-1] in TASK_DECORATOR_NAMES)


DECORATOR_LINES = 15   # of one or more decorators above a class


def is_script_export_kept(source_lines, line_number, declaration):
    """An export kept for callers outside the code or loaded by a framework: a JSDoc block right above it says
    @deprecated (a shim for old callers), a TypeORM migration class (implements MigrationInterface) the data
    source loads by a file pattern, or a class its decorator registers."""
    if re.search(r"\bimplements\s+MigrationInterface\b", declaration):
        return True
    index = line_number - 2
    while index >= 0 and source_lines[index].strip().startswith(("*", "/**", "*/", "//", "/*")):
        if "@deprecated" in source_lines[index]:
            return True
        index -= 1
    return "class" in declaration and is_registered_by_decorator(source_lines, line_number)


def is_registered_by_decorator(source_lines, line_number):
    """@tag('side-nav') above the class makes it known by that name. @ApiSchema(...) only describes it, @Injectable() lets others ask for it."""
    for line in reversed(source_lines[max(0, line_number - 1 - DECORATOR_LINES):line_number - 1]):
        if re.match(r"@(?!Api[A-Z]|Injectable\b)[\w.]+\(", line):
            return True
        if not line.strip() or line.startswith(("import ", "export ")) or line.rstrip().endswith(";"):
            return False
    return False


PACKAGE_ENTRY_KEYS = ("main", "module", "exports", "types")
BARREL_EXPORT_PATTERN = re.compile(r"""^\s*export\s*\*\s*(?:as\s+\w+\s*)?from\s*['"](\.[^'"]*)['"]""")


@functools.lru_cache(maxsize=None)
def published_package_folder(folder):
    """The folder of the nearest package.json above folder when it is an npm package others import (entry points
    main/module/exports/types, no "private": true); None for an app (kpi: package.json without entry points)."""
    while True:
        manifest = os.path.join(folder, "package.json")
        if os.path.isfile(manifest):
            try:
                with open(manifest, encoding="utf-8-sig") as manifest_file:
                    package = json.load(manifest_file)
            except (OSError, ValueError):
                return None
            if not isinstance(package, dict) or package.get("private") is True \
                    or not any(key in package for key in PACKAGE_ENTRY_KEYS):
                return None
            return folder
        if folder in ("", "."):
            return None
        folder = os.path.dirname(folder)


@functools.lru_cache(maxsize=None)
def barrel_exported_modules(package_folder):
    """Modules (path without the suffix) that some file of the package re-exports whole: export * from './bounds'."""
    output = run_git(["grep", "--untracked", "-n", "-I", "-E", r"export\s*\*", "--", package_folder or "."]) or ""
    modules = set()
    for line in output.splitlines():
        parts = line.split(":", 2)
        if len(parts) < 3 or not SCRIPT_FILE_PATTERN.search(parts[0]):
            continue
        barrel_match = BARREL_EXPORT_PATTERN.match(parts[2])
        if barrel_match:
            target = os.path.normpath(os.path.join(os.path.dirname(parts[0]), barrel_match.group(1)))
            modules.add(re.sub(r"\.[cm]?[jt]sx?$", "", target).replace(os.sep, "/"))
    return modules


def is_published_package_export(file_path):
    """An export of a module the barrel of a published npm package re-exports: public API, its callers are outside
    the repository (@excalidraw/element: export * from './bounds')."""
    package_folder = published_package_folder(os.path.dirname(file_path))
    if package_folder is None:
        return False
    module = re.sub(r"\.[cm]?[jt]sx?$", "", file_path)
    modules = barrel_exported_modules(package_folder)
    return module in modules or (module.endswith("/index") and module[:-len("/index")] in modules)


def nearest_definitions(definitions, file_path):
    """Of several serializers of one name (api/v2 and api/v3 both define BuildSerializer), the ones whose file
    shares the longest folder path with the view's file: the view imports its own package's class."""
    if len(definitions) < 2:
        return definitions
    own = [item for item in definitions if item[0] == file_path]
    if own:
        return own
    syntax_tree = parsed_repository_file(file_path)
    imported_files = imported_module_files(syntax_tree, file_path) if syntax_tree else frozenset()

    def is_imported(definition_file):   # from pretix.api.serializers.organizer import DeviceSerializer
        stem = os.path.splitext(definition_file)[0]
        stem = stem[:-len("/__init__")] if stem.endswith("/__init__") else stem
        return any(stem == imported or stem.endswith("/" + imported) for imported in imported_files)
    imported = [item for item in definitions if is_imported(item[0])]
    if imported:
        definitions = imported
        if len(definitions) < 2:
            return definitions

    def shared(item):
        return len(os.path.commonprefix([posixpath.dirname(item[0]).split("/"), posixpath.dirname(file_path).split("/")]))
    best = max(shared(item) for item in definitions)
    return [item for item in definitions if shared(item) == best]


def model_managers(model, repository_index, depth=0):
    """{attribute: manager class} of a model and of the parent models it inherits managers from (nearest wins)."""
    if depth > MAX_MODEL_PARENT_DEPTH:
        return {}
    managers = {}
    for base in repository_index.models_by_name.get(model, ((), {}, {}))[0]:
        managers.update(model_managers(base, repository_index, depth + 1))
    managers.update(repository_index.managers_by_model.get(model, {}))
    return managers


DEV_SETTINGS_PATTERN = re.compile(   # settings/dev.py, settings_local.py, test_settings.py: DEBUG = True is meant there
    r"(?:^|/)(?:settings[/_])?(?:test|tests|testing|local|dev|develop|development|ci|e2e|docker_dev|dev_docker)"
    r"(?:[_.-][^/]*)?\.py$|(?:^|/)(?:test|tests|testing|local|dev|development|ci|e2e)_settings\.py$"
    # configuration_testing.py, settings/docker_compose.py, devproject/settings.py, sandbox/settings.py: a project
    # made to run the code on the developer's machine
    r"|(?:^|/)(?:settings|configuration|config)[_-](?:testing|test|dev|local|ci)\.py$|(?:^|/)settings/docker_compose\.py$"
    r"|(?:^|/)(?:devproject|sandbox|dev_project|testproject|testutils)/(?:[^/]+/)*settings[^/]*\.py$")
PRODUCTION_SETTINGS_PATTERN = re.compile(r"(?i)prod|staging|stage|live|release")


def is_dev_settings_file(file_path):
    """A development or test settings module by its name; never prod, production, staging, base or settings.py."""
    name = file_path.rsplit("/", 1)[-1]
    return bool(DEV_SETTINGS_PATTERN.search(file_path)) and not PRODUCTION_SETTINGS_PATTERN.search(name)


ONE_OFF_DATA_PATH_PATTERN = re.compile(
    r"(?:^|/)migrations/|(?:^|/)[^/]*(?:dummy|fake|seed|populate|random_data)[^/]*\.py$|(?:^|/)testing/"
    r"|(?:^|/)management/commands/[^/]*(?:sample|demo|fixture|initial)[^/]*\.py$"
    r"|(?:^|/)\.semgrep/",   # examples of semgrep rules: code written to be matched, never run
    re.I)


def is_passed_to_on_commit(function_name, outer_function):
    """transaction.on_commit(function_name) or on_commit(partial(function_name, ...)) in the outer function."""
    return any(isinstance(call, ast.Call) and called_name(call) == "on_commit" and any(
        isinstance(item, ast.Name) and item.id == function_name for argument in call.args for item in ast.walk(argument))
        for call in ast.walk(outer_function))


OBJECT_KEY_LOOKUPS = {"pk", "id"}
OBJECT_SHORTCUT_NAME = "get_object_or_404"
MANAGER_CALL_CHAIN_LENGTH = 3   # Model.objects.get
VIEW_CLASS_SUFFIXES = ("ViewSet", "APIView", "View")
VIEW_REQUEST_PARAMETER = "request"
REQUEST_INPUT_NAMES = {"request", "kwargs", "data", "query_params", "GET", "POST"}
VALUE_CONVERSION_CALLS = {"int", "str", "UUID"}
LOGGER_OBJECT_NAMES = {"logger", "logging", "log", "getlogger"}
LOG_METHODS = {"debug", "info", "warning", "warn", "error", "exception", "critical", "log"}


def changed_functions(syntax_tree, changed_lines):
    """(qualified name, function node) of functions with a line the branch changed."""
    for qualified_name, function_node, _ in iterate_functions(syntax_tree):
        first_line, last_line = node_line_range(function_node)
        if changed_lines.intersection(range(first_line, last_line + 1)):
            yield qualified_name, function_node


def is_view_class(class_node):
    return any(name.endswith(VIEW_CLASS_SUFFIXES) or name in LIST_VIEW_BASES for name in class_base_names(class_node))


def chain_keywords(call_node):
    """Keywords of every call along Model.objects.select_related(...).filter(...).get(...)."""
    keywords, node = [], call_node
    while isinstance(node, ast.Call):
        keywords += node.keywords
        node = node.func.value if isinstance(node.func, ast.Attribute) else None
    return keywords


def queried_model(call_node, repository_index):
    """Model of Model.objects....(...) or get_object_or_404(Model, ...); empty for other calls."""
    if called_name(call_node) in ("get_object_or_404", "get_list_or_404") and call_node.args:
        name = (attribute_chain(call_node.args[0]) or [""])[0]
        return repository_index.model_for(name) or ""
    chain = attribute_chain(call_node)
    if len(chain) >= 3 and chain[1] == "objects":
        return repository_index.model_for(chain[0]) or ""
    return ""


def principal_owner_fields(repository_index, model_name):
    """Owner fields of the model that point to a principal model of the project: a model with a generic link
    (owner_type -> ContentType, owner_id) to a user OR a group and no foreign key to the user model. Such an owner
    is a responsible party shared by a group, not the one user the row belongs to."""
    relations, user_models = repository_index.model_relations(model_name), repository_index.user_model_names()
    principals = set()
    for field, target in relations.items():
        if target in user_models or target not in repository_index.models_by_name:
            continue
        target_relations = set(repository_index.model_relations(target).values())
        if "ContentType" in target_relations and not target_relations & user_models:
            principals.add(field)
    return principals


def event_recorder_fields(repository_index, model_name):
    """stocktake_user next to stocktake_date: <event>_user / <event>_by with an <event>_date / _at / _time field of
    the same model records who did one step, not whose row it is (owner names such as created_by are kept)."""
    fields = repository_index.model_field_index(model_name) or {}
    recorders = set()
    for field in fields:
        prefix = field[:-len("_user")] if field.endswith("_user") else field[:-len("_by")] if field.endswith("_by") else ""
        if prefix and not field.startswith(OWNER_FIELD_NAMES) and any(
                prefix + suffix in fields for suffix in ("_date", "_at", "_time", "_datetime")):
            recorders.add(field)
    return recorders


def user_owner_fields(repository_index, model_name, with_audit=True):
    """owner_fields without the owners that are a shared principal (principal_owner_fields) or that record who did
    one step (event_recorder_fields)."""
    owners = repository_index.owner_fields(model_name, with_audit=with_audit)
    skipped = principal_owner_fields(repository_index, model_name) | event_recorder_fields(repository_index, model_name)
    return [field for field in owners if field not in skipped]


def is_logging_call(call_node):
    chain = attribute_chain(call_node.func)
    if chain == ["print"]:
        return True
    return len(chain) >= 2 and chain[-1] in LOG_METHODS and chain[-2].lower().lstrip("_") in LOGGER_OBJECT_NAMES


COMMAND_LINE_MODULES = {"argparse", "optparse", "click", "typer", "fire"}


def is_command_line_program(syntax_tree):
    """The module imports a command-line parser (argparse, click, typer): print() writes to the terminal of the person
    who ran it."""
    for node in ast.walk(syntax_tree):
        if isinstance(node, ast.Import) and any(alias.name.split(".")[0] in COMMAND_LINE_MODULES for alias in node.names):
            return True
        if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] in COMMAND_LINE_MODULES:
            return True
    return False


def is_library_model_field(field_name, model, repository_index):
    """The model and its parents the index knows do not declare the field, and one of them derives from a model of
    a library (Organization(AbstractOrganization) of django-ansible-base): the field is the library's, and whether
    the client can write it (editable=False there) is not in this repository."""
    if model is None or model not in repository_index.models_by_name:
        return False
    if field_name in (repository_index.model_field_index(model) or {}) \
            or field_name in repository_index.model_relations(model):
        return False
    pending, seen = [model], set()
    while pending and len(seen) <= MAX_MODEL_PARENT_DEPTH:
        name = pending.pop()
        if name in seen:
            continue
        seen.add(name)
        for base_name in repository_index.models_by_name[name][0]:
            short_name = base_name.rsplit(".", 1)[-1]
            if base_name in repository_index.models_by_name:
                pending.append(base_name)
            elif short_name not in ("Model", "object") and not short_name.endswith("Mixin"):
                return True
    return False


@functools.lru_cache(maxsize=None)
def commit_aware_tasks():
    """Names of the task functions whose task class waits for the commit by itself: @app.task(base=TransactionAwareTask)
    where that class's apply_async/delay calls transaction.on_commit (pretix)."""
    exit_code, output, _ = run_process(["git", "grep", "-l", "-I", "on_commit", "--", "*.py"])
    bases = set()
    for file_path in output.splitlines() if exit_code == 0 else []:
        syntax_tree = parsed_repository_file(file_path)
        for node in ast.walk(syntax_tree) if syntax_tree else []:
            if isinstance(node, ast.ClassDef) and any(
                    isinstance(method, ast.FunctionDef) and method.name in CELERY_START_METHODS and any(
                        isinstance(call, ast.Call) and called_name(call) == "on_commit" for call in ast.walk(method))
                    for method in node.body):
                bases.add(node.name)
    names = set()
    # a task class of a library named for the commit (TransactionAwareTask, OnCommitTask): its file is not here
    exit_code, output, _ = run_process(["git", "grep", "-h", "-I", "-o", "-E",
                                        r"base\s*=\s*[A-Za-z_.]*(TransactionAware|OnCommit|AfterCommit)\w*", "--", "*.py"])
    bases.update(re.findall(r"(\w*(?:TransactionAware|OnCommit|AfterCommit)\w*)$", output, re.MULTILINE)
                 if exit_code == 0 else [])
    for base in sorted(bases):
        exit_code, output, _ = run_process(["git", "grep", "-h", "-I", "-A", "6", "-E", r"base\s*=\s*\w*\.?{}\b".format(
            re.escape(base)), "--", "*.py"])
        names.update(re.findall(r"^\s*(?:async\s+)?def\s+(\w+)", output if exit_code == 0 else "", re.MULTILINE))
    return frozenset(names)


def is_commit_aware_task_call(node):
    """mail_send_task.apply_async(...) of a task that runs on commit by itself."""
    chain = attribute_chain(node.func) if isinstance(node, ast.Call) else []
    return len(chain) >= 2 and chain[-1] in CELERY_START_METHODS and chain[-2] in commit_aware_tasks()


TEST_OR_FIXTURE_PATH_PATTERN = re.compile(
    r"(?:^|/)(?:unit|functional|integration|e2e)?tests?(?:/|_[^/]*\.py$|\.py$)|(?:^|/)test_[^/]*\.py$|_tests?\.py$"
    r"|test_?case[^/]*\.py$|(?:^|/)conftest\.py$|(?:^|/)factories?(?:/|\.py$)|(?:^|/)fixtures?/|(?:^|/)migrations/"
    r"|_migration_helpers?\.py$|(?:^|/)migrations?\.py$", re.I)
SCRIPT_FOLDER_PATTERN = re.compile(r"(?:^|/)(?:scripts?|tools|bin|hack|ci|contrib)/")   # each file in it is run alone
ONE_OFF_SCRIPT_PATH_PATTERN = re.compile(r"(?:^|/)scripts/.*\.py$")
MAXIMUM_LISTED_CALLERS = 5
# Methods the framework calls: their callers are not in the repository, a git grep finds unrelated calls
FRAMEWORK_METHOD_NAMES = {
    "get", "post", "put", "patch", "delete", "save", "create", "update", "list", "retrieve", "destroy",
    "perform_create", "perform_update", "perform_destroy", "get_queryset", "get_object", "get_serializer",
    "get_serializer_class", "get_serializer_context", "get_permissions", "to_representation", "to_internal_value",
    "validate", "clean", "handle", "dispatch", "form_valid", "get_context_data", "has_permission",
    "has_object_permission", "run", "setUp", "tearDown", "ready",
    "to_python", "to_url",   # a URL converter of register_converter
    "model_post_init",       # pydantic calls it after __init__
    "get_db_prep_value", "get_db_prep_save", "get_prep_value", "from_db_value",   # a model field: the ORM calls them
}
TYPING_ALIAS_PATTERN = re.compile(r"\b(List|Dict|Tuple|Set|FrozenSet|Type)\b")


def model_names_in(node, repository_index):
    """Model classes named in an annotation: PromoCode, "PromoCode", Optional[PromoCode]."""
    names = set()
    for item in ast.walk(node):
        if isinstance(item, ast.Name):
            names.add(item.id)
        elif isinstance(item, ast.Attribute):
            names.add(item.attr)
        elif is_literal_text(item):
            names.add(item.value.split(".")[-1])
    return {name for name in names if repository_index.model_for(name)
            and is_django_model(repository_index, repository_index.model_for(name))}


DJANGO_IMPORT_PATTERN = re.compile(r"^\s*(?:from|import)\s+django\b", re.MULTILINE)


def is_django_model(repository_index, model_key):
    """The model (or a parent model the index knows) is defined in a file that imports Django: a pydantic BaseModel
    or an SQLAlchemy class (the session writes what changed at commit) has no save() to forget."""
    for key in [model_key] + sorted(repository_index.model_ancestors(model_key)):
        name = key.split(MODEL_KEY_MARK)[-1]
        files = [key.split(MODEL_KEY_MARK)[0]] if MODEL_KEY_MARK in key else repository_index.model_files.get(name, ())
        if any(DJANGO_IMPORT_PATTERN.search(read_text(file_path) or "") for file_path in files):
            return True
    return False


def camel_case(snake_name):
    return "".join(part.capitalize() for part in snake_name.split("_"))


WHOLE_WORD_PATTERN = re.compile(r"[A-Za-z0-9_]+")   # a word as git grep -w sees it


def name_grep(name, *options):
    """(exit code, output, error output) of git grep of the whole word name."""
    return run_process(["git", "-c", "core.quotepath=off", "-c", "grep.column=false", "grep", "--untracked", "-I", "-n",
                        "-w", "-z", "--no-color", *options, "-e", name])


NAMES_PER_GREP = 200   # more names make one pattern slower than two greps, and a Windows command line is short
names_expected = {}    # names a check is going to ask name_uses for (expect_name_uses)
names_asked = set()
uses_found = {}        # name -> its uses, found by the grep of another expected name


def expect_name_uses(names):
    """name_uses is asked for these names next (not for all of them for sure): the first question greps for all of
    them at once. One grep for 200 names costs as much as six for one name."""
    names_expected.clear()
    names_expected.update(dict.fromkeys(name for name in names if name not in uses_found and name not in names_asked
                                        and WHOLE_WORD_PATTERN.fullmatch(name)))


def grep_expected_names(asked_name):
    """Fills uses_found for the asked name and the next expected ones."""
    names = list(itertools.islice(itertools.chain([asked_name], (name for name in names_expected if name != asked_name)),
                                  NAMES_PER_GREP))
    for name in names:
        del names_expected[name]
    exit_code, output, _ = name_grep(names[0]) if len(names) == 1 else name_grep("|".join(names), "-E")
    if exit_code not in (0, 1):
        return
    uses_by_name = {name: [] for name in names}
    for use in uses_of_grep(output):
        for name in uses_by_name.keys() & set(WHOLE_WORD_PATTERN.findall(use[2])):
            uses_by_name[name].append(use)
    uses_found.update((name, tuple(uses)) for name, uses in uses_by_name.items())


@functools.lru_cache(maxsize=None)
def name_uses(name):
    """(file, line number, line text) of whole-word uses of a name in the repository (git grep), definitions too."""
    names_asked.add(name)
    if name in names_expected:
        grep_expected_names(name)
    if name in uses_found:
        return uses_found.pop(name)
    exit_code, output, _ = name_grep(name)
    return tuple(uses_of_grep(output)) if exit_code in (0, 1) else ()


def uses_of_grep(output):
    uses = []
    for line in output.split("\n"):
        parts = line.split("\0", 2)   # -z: file and line number end with NUL, so a ':' in a file name is kept
        if len(parts) == len(("file", "line", "text")) and parts[1].isdigit() and not is_skipped_path(parts[0]):
            uses.append((parts[0], int(parts[1]), parts[2]))
    return uses


def is_definition_or_import(text, class_name):
    stripped = text.strip()
    return bool(re.match(r"(class|def)\s+{}\b".format(re.escape(class_name)), stripped)) \
        or stripped.startswith(COMMENT_LINE_STARTS + IMPORT_LINE_STARTS) or stripped.startswith(class_name + ",")


def call_sites(name):
    """(file, line, text) of lines that call name(...): definitions and imports left out."""
    call_pattern = re.compile(r"\b{}\(".format(re.escape(name)))
    definition_pattern = re.compile(r"^\s*(async\s+)?(def|class)\s+{}\b".format(re.escape(name)))
    return [use for use in name_uses(name) if call_pattern.search(use[2]) and not definition_pattern.match(use[2])
            and not use[2].lstrip().startswith(COMMENT_LINE_STARTS + IMPORT_LINE_STARTS)]


def describe_callers(callers):
    shown = ["{}:{}".format(file_path, line_number) for file_path, line_number, _ in callers[:MAXIMUM_LISTED_CALLERS]]
    more = len(callers) - len(shown)
    return ", ".join(shown) + (" and {} more".format(more) if more > 0 else "")


QUERY_OBJECT_METHODS = {"get", "first", "last", "earliest", "latest", "create", "get_or_create", "update_or_create"}


def queried_object_variables(function_node, repository_index):
    """Variables the function fills with one model object from a query: x = Model.objects.get(...),
    x = Model.objects.get_or_create(...)[0], x, _ = Model.objects.get_or_create(...)."""
    names = set()
    for node in own_nodes(function_node):
        if not (isinstance(node, ast.Assign) and len(node.targets) == 1):
            continue
        value, target = node.value, node.targets[0]
        if isinstance(value, ast.Subscript):
            value = value.value
        if isinstance(target, ast.Tuple) and target.elts:
            target = target.elts[0]
        chain = attribute_chain(value)
        if (isinstance(value, ast.Call) and isinstance(target, ast.Name) and "objects" in chain
                and repository_index.model_for(chain[0]) and chain[-1] in QUERY_OBJECT_METHODS):
            names.add(target.id)
    return names


SINGLE_OBJECT_SOURCES = {"get_object", "get_object_or_404"}

CONVERSION_CALL_NAMES = {"int", "float", "str", "bool", "Decimal", "round", "abs"}


class TreeNames:
    """Calls, Name/Attribute nodes and texts passed to calls of one tree by name, in the order of ast.walk."""

    def __init__(self, syntax_tree):
        self.calls_by_name, self.references_by_name, self.text_arguments = {}, {}, set()
        for node in ast.walk(syntax_tree):
            if isinstance(node, ast.Call):
                self.calls_by_name.setdefault(called_name(node), []).append(node)
                self.text_arguments.update(argument.value for argument in node.args if is_literal_text(argument))
            elif isinstance(node, (ast.Name, ast.Attribute)):
                self.references_by_name.setdefault(node.id if isinstance(node, ast.Name) else node.attr,
                                                   []).append(node)


def tree_names(syntax_tree):
    """TreeNames of a whole parsed file, kept on its tree (it holds only nodes of the tree: no cycle back to it)."""
    try:
        return syntax_tree.review_tree_names
    except AttributeError:
        names = syntax_tree.review_tree_names = TreeNames(syntax_tree)
        return names


VIEW_DECORATOR_NAMES = {"action", "api_view"}

TEST_MODULE_NAME_PATTERN = re.compile(r"(^|/)tests?(_[^/]*)?\.py$")   # test.py, tests_views.py, tests_helpers.py


def is_test_module(file_path):
    """A test file (is_test_file), also one named test.py or tests_<part>.py next to the code it tests."""
    return is_test_file(file_path) or bool(TEST_MODULE_NAME_PATTERN.search(file_path))


def docstring_line_numbers(syntax_tree):
    """Lines of docstrings and other bare string statements: text about the code, not code."""
    line_numbers = set()
    for node in ast.walk(syntax_tree):
        if isinstance(node, ast.Expr) and is_literal_text(node.value):
            line_numbers.update(range(node.lineno, node.end_lineno + 1))
    return line_numbers


def module_file_near(module_name, file_path):
    """module_file, or the module under a folder above the file (src/backend/InvenTree/InvenTree/helpers_db.py for
    InvenTree.helpers_db imported by src/backend/InvenTree/InvenTree/test_x.py): manage.py deeper than one folder."""
    found = module_file(module_name)
    folder = os.path.dirname(file_path)
    while not found and folder:
        candidate = os.path.join(folder, module_name.replace(".", "/") + ".py")
        found = candidate if os.path.isfile(candidate) else ""
        parent = os.path.dirname(folder)
        folder = parent if parent != folder else ""   # "/" and "C:\\" are their own parent: stop at the root
    return found


def imported_from(syntax_tree):
    """Local name -> (module, name) for names imported with from ... import (found once per tree; a copy each call)."""
    names = getattr(syntax_tree, "_review_imported_from", None)
    if names is None:
        names = {}
        for node in ast.walk(syntax_tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                for alias in node.names:
                    names[alias.asname or alias.name] = (node.module, alias.name)
        syntax_tree._review_imported_from = names
    return dict(names)


CI_FOLDER_PATTERN = re.compile(r"(?:^|/)(?:\.azure-pipelines|\.github|\.gitlab|\.circleci|\.ci|ci|jenkins)/")


def is_manual_script(file_path, syntax_tree):
    """A script under scripts/ (or samples/) that a developer runs from a terminal (a parser of arguments, a __main__
    guard, or work done by top-level calls): a slow server holds only that terminal, no worker and no request of a
    user. A semgrep rule test file (# ruleid: lines) is never run at all."""
    if LINT_RULE_FIXTURE_PATTERN.search(read_text(file_path)):
        return True
    if CI_FOLDER_PATTERN.search(file_path):
        return False   # .azure-pipelines/scripts/publish-codecov.py: a CI step runs it unattended, a hang holds the job
    return bool(ONE_OFF_SCRIPT_PATH_PATTERN.search(file_path) or SAMPLE_SCRIPT_PATH_PATTERN.search(file_path)
                or DEVELOPER_TOOL_PATH_PATTERN.search(file_path)) and (
        is_command_line_program(syntax_tree) or any(
            isinstance(node, ast.If) and "__main__" in node_source(node.test)
            or isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) for node in syntax_tree.body))


LINT_RULE_FIXTURE_PATTERN = re.compile(r"(?m)^\s*#\s*(?:ruleid|todoruleid|ok|todook):\s*[\w.-]+\s*$")
DEVELOPER_TOOL_PATH_PATTERN = re.compile(r"(?:^|/)(?:tools|devtools|hack|misc|contrib)/[^/]+\.py$")
SAMPLE_SCRIPT_PATH_PATTERN = re.compile(r"(?:^|/)samples?/.*\.py$")


SERVER_LOOP_CALLS = {"serve_forever", "run_forever", "serve", "run_until_complete"}


def is_terminal_tool(file_path, syntax_tree):
    """A command-line program anywhere in the tree (osa_toolkit/releasing.py: argparse, a main() parsing the
    arguments, a console script): a person runs it and watches it, a slow server holds only that terminal. Not a step
    of CI (unattended), not a program that serves or polls forever (serve_forever(), while True)."""
    if CI_FOLDER_PATTERN.search(file_path) or not is_command_line_program(syntax_tree):
        return False
    nodes = list(ast.walk(syntax_tree))
    if any(isinstance(node, ast.While) and isinstance(node.test, ast.Constant) and node.test.value
           or isinstance(node, ast.Call) and called_name(node) in SERVER_LOOP_CALLS for node in nodes):
        return False
    return any(isinstance(node, ast.If) and "__main__" in node_source(node.test)
               or isinstance(node, ast.Call) and called_name(node) in ("parse_args", "parse_known_args", "Fire")
               or isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(
                   (attribute_chain(item.func if isinstance(item, ast.Call) else item) or [""])[-1] in ("command", "group")
                   for item in node.decorator_list) for node in nodes)


BROAD_EXCEPTIONS = {"Exception", "BaseException"}


def is_broad_handler(handler):
    if handler.type is None:
        return True
    names = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    return any(attribute_chain(name)[-1:] and attribute_chain(name)[-1] in BROAD_EXCEPTIONS for name in names)


def inside_loop(node, parents):
    current = parents.get(node)
    while current is not None and not isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
        if isinstance(current, (ast.For, ast.AsyncFor, ast.While)):
            return True
        current = parents.get(current)
    return False


ENTRY_POINT_METHODS = {"get", "post", "put", "patch", "delete", "create", "update", "partial_update", "destroy",
                       "perform_create", "perform_update", "perform_destroy"}


def enclosing_function_and_class(node, parents):
    function_node = class_node = None
    current = parents.get(node)
    while current is not None:
        if function_node is None and isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function_node = current
        elif function_node is not None and isinstance(current, ast.ClassDef):
            class_node = current
            break
        current = parents.get(current)
    return function_node, class_node


def is_entry_point_handler(try_node, parents):
    """The try is in an API handler: the client gets a success answer after the handler swallowed the error."""
    function_node, class_node = enclosing_function_and_class(try_node, parents)
    if function_node is None:
        return False
    if class_node is not None and is_view_class(class_node):
        return function_node.name in ENTRY_POINT_METHODS or any(
            VIEW_DECORATOR_NAMES.intersection(attribute_chain(decorator)) for decorator in function_node.decorator_list)
    return any(VIEW_DECORATOR_NAMES.intersection(attribute_chain(decorator)) for decorator in function_node.decorator_list)


MAIL_CALL_NAMES = {"send_mail", "send_mass_mail", "mail_admins", "send_messages"}


REQUEST_OBJECT_NAMES = {"request", "_request"}   # request.session.get(...) reads the session of the visitor, not a server


MAIL_RECEIVER_PATTERN = re.compile(r"(?i)mail|smtp|connection|backend|^(self|cls|django)$")


def direct_outside_call(call_node, orm_rows=()):
    """What outside system the call reaches by itself: HTTP, mail, a task queue; '' for anything else. orm_rows:
    names bound to ORM rows in the scope (row.delete() is not HTTP). A mail name called on a project object
    (order.send_mail(...) of a model) is that object's method, not Django's mail: only a bare call, self/cls and
    a mail module or connection count."""
    chain = attribute_chain(call_node.func)
    name = called_name(call_node)
    if chain[:1] and chain[0] in HTTP_LIBRARIES and name in HTTP_METHODS or name == "urlopen":
        return "an HTTP call"
    if len(chain) >= 3 and chain[0] in PAYMENT_SDK_MODULES and chain[1][:1].isupper():
        return "an HTTP call"   # stripe.Refund.create(...), braintree.Transaction.sale(...): the SDK calls its API
    if len(chain) >= 2 and name in HTTP_METHODS and "objects" not in chain and not REQUEST_OBJECT_NAMES & set(chain[:-2]) \
            and chain[0] not in orm_rows and re.search(
            r"(?i)^(session|http|http_client|api_client|httpx_client)$|_(session|client|http)$", chain[-2]):
        return "an HTTP call"
    if name in MAIL_CALL_NAMES and (len(chain) == 1 or any(MAIL_RECEIVER_PATTERN.search(part) for part in chain[:-1])) \
            or name == "send" and chain[:1] and re.search(r"(?i)mail|message|email", chain[0]):
        return "an e-mail"
    if name in ("delay", "apply_async", "send_task"):
        return "a queued task"
    return ""


def module_file(module_name):
    """app.gateway -> app/gateway.py (or app/gateway/__init__.py) of this repository."""
    for candidate in (module_name.replace(".", "/") + ".py", module_name.replace(".", "/") + "/__init__.py"):
        for prefix in ("", find_django_folder() + "/" if find_django_folder() else ""):
            if os.path.isfile(prefix + candidate):
                return prefix + candidate
    return ""


STATE_FIELD_PATTERN = re.compile(r"(?i)^(status|state|stage|step|is_[a-z0-9_]+|[a-z0-9_]+_(status|state)|paid|sent|"
                                 r"processed|completed|done|processing)$")


def name_words(name):
    """send_order_update -> {send, order, update}; EmailMessage -> {email, message}."""
    return {word.lower() for word in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+", name or "")}


MUTATING_METHODS = {"append", "add", "update", "pop", "clear", "extend", "remove", "discard", "setdefault", "insert",
                    "popitem"}


def is_none_constant(node):
    return isinstance(node, ast.Constant) and node.value is None


def refuses_by_number(model, table, column):
    """Somewhere the project compares the number and refuses by it: if product.stock < quantity: raise."""
    kept = model.__dict__.setdefault("_facts", {}).setdefault("asked numbers", {})
    mark = (table, column)
    if mark not in kept:
        kept[mark] = any(_refuses_by(model.tree(file), column) for file in model.files_with(column) if not is_test_file(file) and model.tree(file) is not None)
    return kept[mark]


def _refuses_by(tree, column):
    return any(isinstance(node, ast.If) and (any(isinstance(item, (ast.Raise, ast.Return)) for item in node.body) or any(isinstance(item, ast.Raise) for item in node.orelse)) and any(
        isinstance(item, ast.Compare) and isinstance(item.ops[0], (ast.Lt, ast.LtE, ast.Gt, ast.GtE)) and any(
            isinstance(part, ast.Attribute) and part.attr == column for part in ast.walk(item)) for item in ast.walk(node.test)) for node in ast.walk(tree))
