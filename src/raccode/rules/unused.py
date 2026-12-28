"""Code nobody uses, wrappers without an effect."""
import builtins
import collections
import functools
import os
import posixpath
import re

from raccode.core import (
    CHECK, PLAIN_GREP, SCRIPT_FILE_PATTERN, Finding, finding_rule_id, grep_python_files, is_excluded, is_test_file, read_text, run_git, run_process, searched_scopes,
    sub_rule_of,
)
from raccode.syntax import (
    DEFINITION_TYPES, ast, attribute_chain, called_name, class_base_names, decorator_name, function_arguments,
    is_literal_text, is_literal_value, is_true_constant, keyword_value, node_line_range, parse_python,
)
from raccode.class_loaders import is_loaded_by_base
from raccode.outside_callers import is_called_by_platform, is_offered_to_others, is_published_module
from raccode.shapes import body_without_docstring
from raccode.rules.namesake import is_worth_telling, meant_by_nobody
from raccode.rules.unused_members import report_members
from raccode.script_loaders import is_read_by_place
from raccode.script_unused import crowds, export_doubt
from raccode.surely_unused import KEPT_ON_PURPOSE_PATTERN, OPPOSITE_WORDS, QUIET_DOUBTS, open_doubt
from raccode.index import parsed_repository_file
from raccode.facts import (
    FRAMEWORK_METHOD_NAMES, LINT_RULE_FIXTURE_PATTERN, TEST_COPY_PATH_PATTERN, imported_from, is_logging_call, is_registered_class,
    TASK_DECORATOR_NAMES, WHOLE_WORD_PATTERN, is_standalone_script, is_task_decorator, is_test_module, name_uses, tree_names,
)


WAITING_HINTS = {"UNUSED_NEW_CODE/unused-function-hint", "UNUSED_NEW_CODE/unused-method-hint"}
NEW_NAME_PATTERN = re.compile(r"new \w+ (\S+)")
WAITING_IN_LINE = 10


def wrapped_call_name(function_node):
    """Name of the function this one only calls with its own parameters in the same order, else empty."""
    body = body_without_docstring(function_node)
    if len(body) != 1 or not isinstance(body[0], (ast.Return, ast.Expr)):
        return ""
    call = body[0].value.value if isinstance(body[0].value, ast.Await) else body[0].value   # return await f(x)
    if not isinstance(call, ast.Call):
        return ""
    if isinstance(call.func, ast.Call) or isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Call):
        return ""   # super().method(...), calls on a computed object, load_func(settings.HOOK)(...)
    parameter_names = [argument.arg for argument in function_arguments(function_node.args)]
    passed_names = []
    for argument in call.args:
        argument = argument.value if isinstance(argument, ast.Starred) else argument
        if not isinstance(argument, ast.Name):
            return ""
        passed_names.append(argument.id)
    for keyword in call.keywords:
        if not isinstance(keyword.value, ast.Name) or keyword.arg not in (None, keyword.value.id):
            return ""
        passed_names.append(keyword.value.id)
    if passed_names != parameter_names:
        return ""
    return ".".join(attribute_chain(call.func))


# the keyword that gives a task the name it is sent by: Celery and Huey name=, Dramatiq actor_name=, Taskiq task_name=
TASK_NAME_KEYWORDS = ("name", "actor_name", "task_name")
FRAMEWORK_BASE_PATTERN = re.compile(r"View|ViewSet|Serializer|Admin|Form|Command|TestCase|Config|Middleware|Consumer"
                                    r"|Inline|Filter|Permission|Pagination|Router|Exception|Error|Enum|Choices|Schema|Base"
                                    r"|Resource|Widget|Field|Backend|Handler|Provider|Plugin|Mixin")
MODEL_HOOK_NAMES = {"save", "delete", "clean", "full_clean", "get_absolute_url", "natural_key", "clean_fields",
                    "validate_unique", "refresh_from_db", "get_queryset"}


@functools.lru_cache(maxsize=None)
def uses_database_schedule():
    """The project keeps its task schedule in the database (django-celery-beat, django-q, rq-scheduler)."""
    exit_code, _, _ = run_process(["git", "grep", "-q", "-I", "-e", "django_celery_beat", "-e", "django_q",
                                   "-e", "rq_scheduler", "--", "*.py", "*.txt", "*.toml", "*.cfg"])
    return exit_code == 0


def is_plain_or_model_class(class_node, imported_from_names):
    """A model or a class of the project's own (a service, a helper): its methods are called by name, not by a framework."""
    names = [imported_from_names.get(name, ("", name))[1] for name in class_base_names(class_node)]
    if any(name.endswith("Model") or name == "Model" for name in names):
        return True
    return not any(FRAMEWORK_BASE_PATTERN.search(name) for name in names) and not class_node.decorator_list


def is_abstract_model(class_node):
    """A model with class Meta: abstract = True: it exists to be inherited, the models of other projects call its
    methods."""
    return any(isinstance(item, ast.ClassDef) and item.name == "Meta" and any(
        isinstance(statement, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "abstract"
                                                  for target in statement.targets)
        and is_true_constant(statement.value) for statement in item.body) for item in class_node.body)


# deprecated (a shim kept for old callers) or kept for debugging (def rect_print(...):  # pragma: no cover)
DEPRECATION_PATTERN = re.compile(r"deprecat|\bfor debugging\b|\bdebug(?:ging)? (?:helper|only)\b|pragma: no cover",
                                 re.IGNORECASE)


def is_marked_deprecated(node, source_lines):
    """The docstring or the comment lines right above the definition say it is deprecated: a shim kept for old
    callers, not new code that waits for its first use."""
    if DEPRECATION_PATTERN.search(ast.get_docstring(node) or ""):
        return True
    first_line = node_line_range(node)[0]
    body_start = node.body[0].lineno if getattr(node, "body", None) else first_line
    if any(DEPRECATION_PATTERN.search(source_lines[index]) for index in range(first_line - 1, body_start)
           if 0 <= index < len(source_lines) and "#" in source_lines[index]):
        return True   # a comment on the def line or right below it
    line_index = first_line - 2
    while 0 <= line_index < len(source_lines) and source_lines[line_index].lstrip().startswith("#"):
        if DEPRECATION_PATTERN.search(source_lines[line_index]):
            return True
        line_index -= 1
    return False


# Django calls them on the classes named in settings.DATABASE_ROUTERS
DATABASE_ROUTER_METHODS = {"db_for_read", "db_for_write", "allow_relation", "allow_migrate"}
# methods a web framework looks up by name on a mounted object: CherryPy resolves a URL with _cp_dispatch
WEB_FRAMEWORK_LOOKUP_METHODS = {"_cp_dispatch"}


MEMBER_DECORATORS = {"staticmethod", "classmethod", "property", "cached_property"}


def is_own_method(method):
    return not method.decorator_list and not method.name.startswith("__") and method.name not in FRAMEWORK_METHOD_NAMES \
        and method.name not in MODEL_HOOK_NAMES and method.name not in DATABASE_ROUTER_METHODS \
        and method.name not in WEB_FRAMEWORK_LOOKUP_METHODS \
        and not method.name.startswith(("test", "get_", "clean_", "has_", "dehydrate_", "render_", "resolve_",
                                        "validate_", "on_", "handle_"))


def new_members(class_node, file_path, changed_lines, base_methods, source_lines):
    """The methods is_own_method leaves out because a framework may call them by such a name, and those whose decorator only changes how they are called."""
    if is_abstract_model(class_node) or is_proxied_rpc_class(class_node.name):
        return
    for method in class_node.body:
        if isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)) and method.lineno in changed_lines and method.name not in base_methods \
                and all(ast.unparse(decorator).rpartition(".")[2] in MEMBER_DECORATORS for decorator in method.decorator_list) \
                and not method.name.startswith(("__", "test")) and not is_looked_up_method(method, class_node) and not is_marked_deprecated(method, source_lines):
            yield file_path, method.lineno, method.name, "member"


def repository_class_names(repository_index):
    """Names of the classes defined in the repository (kept on the index after the first call)."""
    try:
        return repository_index.review_class_names
    except AttributeError:
        pass
    names = {symbol[1] for entry in repository_index.entries_by_file.values() for symbol in entry.get("symbols", [])
             if symbol[0] == "class"}
    repository_index.review_class_names = names
    return names


def repository_module_names(repository_index):
    """Folder names and .py stems of the repository: the names an import of the project's own module starts with."""
    try:
        return repository_index.review_module_names
    except AttributeError:
        pass
    names = set()
    for file_path in repository_index.entries_by_file:
        parts = file_path.split("/")
        names.update(parts[:-1])
        names.add(re.sub(r"\.py$", "", parts[-1]))
    repository_index.review_module_names = names
    return names


def is_renamed_task_decorator(decorator, imported_from_names):
    """@background after from celery import shared_task as background."""
    chain = attribute_chain(decorator.func if isinstance(decorator, ast.Call) else decorator)
    return len(chain) == 1 and imported_from_names.get(chain[0], ("", ""))[1] in TASK_DECORATOR_NAMES


COMMAND_RUNNERS = {"invoke", "fabric", "fabric2", "locust"}   # their @task makes a command, nobody calls it in the code


def is_command_of_runner(function_node, imported_from_names):
    return any(imported_from_names.get(name, (name, ""))[0].split(".")[0] in COMMAND_RUNNERS
               for decorator in function_node.decorator_list
               for name in attribute_chain(decorator.func if isinstance(decorator, ast.Call) else decorator)[:1])


SCHEDULE_WORDS = {"interval", "cron", "date"}   # @scheduler.task("interval", seconds=60) of APScheduler


def is_on_schedule(function_node):
    """@periodic_task(crontab(minute="*/10")) of Huey, @app.task(run_every=...), @scheduler.task("cron", ...): the decorator is the entry of the schedule."""
    return any(called_name(decorator) == "periodic_task" or any(keyword.arg in ("run_every", "schedule", "cron", "crontab") for keyword in decorator.keywords) or any(
        isinstance(argument, ast.Constant) and argument.value in SCHEDULE_WORDS or isinstance(argument, ast.Call) and called_name(argument) == "crontab"
        for argument in decorator.args) for decorator in function_node.decorator_list if isinstance(decorator, ast.Call))


def waits_to_be_written(function_node):
    """raise NotImplementedError and nothing else: the task and its call are still to come."""
    return bool(body_without_docstring(function_node)) and all(isinstance(node, ast.Raise) and node.exc is not None and "NotImplementedError" in ast.dump(node.exc)
                                                               for node in body_without_docstring(function_node))


WORDS_OF_A_TEXT = {"repr", "str", "len", "format"}   # logger.info(refresh()) does work


def only_prints(function_node):
    """debug_task of the Celery setup prints its request: sent by hand to see whether a worker runs."""
    return all(isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call) and is_logging_call(statement.value)
               and not any(isinstance(node, ast.Call) and called_name(node) not in WORDS_OF_A_TEXT for argument in [*statement.value.args, *statement.value.keywords] for node in ast.walk(argument))
               for statement in body_without_docstring(function_node))


def has_library_base(class_node, imported_names, imported_from_names, repository_index):
    """A class derived from an imported class of a library (Expression, SearchVectorCombinable), not a model: its
    methods override hooks the library calls (_combine, set_source_expressions), no reference by name is needed."""
    class_names = repository_class_names(repository_index)
    for base in class_node.bases:
        chain = attribute_chain(base)
        if len(chain) == 1 and chain[0] in imported_from_names:
            chain = [imported_from_names[chain[0]][1]]   # import Machinery as BaseMachinery: the class is Machinery
            imported_names = imported_names | set(chain)
        if len(chain) > 1 and chain[0] in imported_names and not chain[-1].endswith("Model") \
                and chain[0] not in repository_module_names(repository_index):
            return True   # httpx.Auth: a class of a library module, even when the project has a class Auth too
        if not chain or chain[-1].endswith("Model") or chain[-1] in class_names:
            continue
        if len(chain) > 1 or chain[0] in imported_names:   # models.Expression or from ... import Expression
            return True
    return False


# Django calls them by name on every class listed in settings.MIDDLEWARE (old-style and mixin middleware)
MIDDLEWARE_HOOK_NAMES = {"process_request", "process_response", "process_view", "process_exception",
                         "process_template_response"}
MAXIMUM_BASE_DEPTH = 6   # base classes followed inside one module


def has_imported_library_base(class_node, imported_from_names, repository_index):
    """A base imported with from <library> import Name, also when the project has a class of that name too:
    class RssFeed(Feed) after from django.contrib.syndication.views import Feed, next to bookwyrm's own class Feed.
    Its methods (item_pubdate) are hooks the library calls."""
    module_names = repository_module_names(repository_index)
    for base in class_node.bases:
        chain = attribute_chain(base)
        if len(chain) != 1 or chain[0] not in imported_from_names or chain[0].endswith("Model"):
            continue
        top = imported_from_names[chain[0]][0].split(".")[0]
        if top and top not in module_names:
            return True
    return False


def module_classes(syntax_tree):
    return {node.name: node for node in ast.walk(syntax_tree) if isinstance(node, ast.ClassDef)}


def same_module_ancestors(class_node, classes_by_name):
    """The class and its bases defined in the same module, followed up to MAXIMUM_BASE_DEPTH levels."""
    found, pending = [], [class_node]
    while pending and len(found) < MAXIMUM_BASE_DEPTH:
        node = pending.pop()
        if node in found:
            continue
        found.append(node)
        pending.extend(classes_by_name[name] for name in class_base_names(node) if name in classes_by_name
                       and classes_by_name[name] is not node)
    return found


def registers_subclasses(class_node, classes_by_name):
    """A base of the same module registers every subclass: class CustomAction(metaclass=CustomActionRegistryMeta),
    or a base with __init_subclass__. Subclassing is the use (awxkit WorkflowLaunch(Launchable, CustomAction))."""
    for node in same_module_ancestors(class_node, classes_by_name)[1:]:
        if any(keyword.arg == "metaclass" for keyword in node.keywords) or any(
                isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == "__init_subclass__"
                for item in node.body):
            return True
    return False


DISCOVERY_FILE_PATTERN = r"isclass\(|getmembers\(|__subclasses__\(|iter_modules\(|walk_packages\("
MEMBER_SCAN_PATTERN = r"__dict__\.items\(|getmembers\(|\bdir\(|vars\("
# r"^m(\d\d\d)_" in re.compile/re.match: an anchored pattern of names with a letter first
ANCHORED_NAME_REGEX_PATTERN = re.compile(r"""re\.(?:compile|match|fullmatch)\(\s*r?['"](\^[A-Za-z_][^'"]{1,60})['"]""")
ISSUBCLASS_BASE_PATTERN = re.compile(r"\bissubclass\(\s*[\w.\[\]]+\s*,\s*([\w.]+)\s*\)")
SUBCLASSES_CALL_PATTERN = re.compile(r"\b([A-Za-z_]\w*)\.__subclasses__\(")
SUFFIX_TEST_PATTERN = re.compile(r"""\.endswith\(\s*['"]([A-Z][A-Za-z0-9]{2,})['"]\s*\)""")
LOOKED_UP_VARIABLE_PATTERN = re.compile(r"\b(?:getattr|hasattr)\(\s*[\w.]+\s*,\s*(\w+)")
NAME_VARIABLE_TEMPLATE = r"""(?<!\w)(?:{})\s*=\s*f?['"](_*[A-Za-z][A-Za-z0-9]*_[A-Za-z0-9_]*?)(?:%[sd]|\{{|['"]\s*\+)"""


def discovered_class_signs():
    return discovered_class_signs_of(os.getcwd())


@functools.lru_cache(maxsize=None)
def discovered_class_signs_of(folder):
    """What the repository uses to find classes and methods without naming them: base classes whose subclasses it
    collects by introspection (inspect.isclass(m) and issubclass(m, DBFunction), Base.__subclasses__()), class name
    suffixes it tests (cls_name.endswith('Model')), method name prefixes it builds and looks up, also in another
    module than the method (method_name = "_on_%s" % type_name; hasattr(self, method_name))."""
    bases, suffixes, prefixes = set(), set(), set()
    discovery_files = grep_python_files(DISCOVERY_FILE_PATTERN, "-l").split("\n")
    for file_path in filter(None, discovery_files):
        if is_test_file(file_path):
            continue   # a test that walks every exception class (issubclass(obj, NovaException)) uses none of them
        text = read_text(file_path) or ""
        bases.update(name.split(".")[-1] for name in ISSUBCLASS_BASE_PATTERN.findall(text))
        bases.update(SUBCLASSES_CALL_PATTERN.findall(text))
    for line in grep_python_files(r"\.endswith\(\s*['\"][A-Z]", "-h").splitlines():
        suffixes.update(SUFFIX_TEST_PATTERN.findall(line))
    lookup_files = grep_python_files(r"\b(getattr|hasattr)\(", "-l").split("\n")
    for file_path in filter(None, lookup_files):
        text = read_text(file_path) or ""
        variables = set(LOOKED_UP_VARIABLE_PATTERN.findall(text))   # few: the names that are assigned are many
        if variables:
            prefixes.update(re.findall(NAME_VARIABLE_TEMPLATE.format("|".join(sorted(variables))), text))
        prefixes.update(DYNAMIC_PREFIX_PATTERN.findall(text))
    name_patterns = set()
    member_files = grep_python_files(MEMBER_SCAN_PATTERN, "-l").split("\n")
    for file_path in filter(None, member_files):
        for expression in ANCHORED_NAME_REGEX_PATTERN.findall(read_text(file_path) or ""):
            if "_" not in expression:
                continue   # ^http of a URL test: a name pattern has the _ of a prefix (m002_)
            try:
                name_patterns.add(re.compile(expression))
            except re.error:
                continue
    return (frozenset(bases - set(dir(builtins))), frozenset(suffixes),
            frozenset(prefix for prefix in prefixes if prefix), frozenset(name_patterns))


def is_matched_member_name(name):
    """A name a module scan picks by a pattern: run_migration walks migrations_module.__dict__ and runs every key
    re.compile(r"^m(\\d\\d\\d)_") matches (m002_add_fields_to_apipayments)."""
    return any(pattern.match(name) for pattern in discovered_class_signs()[3])


def is_discovered_class(class_node, classes_by_name):
    """A class the repository finds by a subclass registry, by introspection or by a name suffix (see
    discovered_class_signs)."""
    if registers_subclasses(class_node, classes_by_name):
        return True
    bases, suffixes = discovered_class_signs()[:2]
    if any(name in bases for node in same_module_ancestors(class_node, classes_by_name)
           for name in class_base_names(node)):
        return True
    return any(class_node.name.endswith(suffix) and class_node.name != suffix for suffix in suffixes)


COLUMN_HOOK_PATTERN = re.compile(r"^(?:render|order|value)_(\w+)$")


def is_column_hook(class_node, method):
    """order_num_orders of a django-tables2 Table with a column num_orders = Column(...): the table calls
    render_<column>, order_<column> and value_<column> by the name of a column attribute of the class."""
    match = COLUMN_HOOK_PATTERN.match(method.name)
    return bool(match) and any(
        isinstance(item, (ast.Assign, ast.AnnAssign)) and isinstance(item.value, ast.Call) and any(
            isinstance(target, ast.Name) and target.id == match.group(1)
            for target in (item.targets if isinstance(item, ast.Assign) else [item.target]))
        for item in class_node.body)


def is_looked_up_method(method, class_node=None):
    """A method found by its name: a Django middleware hook, a column hook of a table class, or a name prefix
    another module builds and looks up."""
    if method.name in MIDDLEWARE_HOOK_NAMES or class_node is not None and is_column_hook(class_node, method):
        return True
    return any(method.name.startswith(prefix) and method.name != prefix for prefix in discovered_class_signs()[2])


# drf-spectacular registers every subclass of OpenApiExtension: the extensions, the authentication schemes built on
# them (SessionScheme, TokenScheme of drf_spectacular.authentication, SimpleJWTScheme of drf_spectacular.contrib);
# ansible-lint loads every AnsibleLintRule of the folders in its rulesdir setting
SELF_REGISTERING_LIBRARY_BASES = (("drf_spectacular.", ("Extension", "Scheme")), ("ansiblelint", ("AnsibleLintRule",)))


def is_registered_extension(class_node, imported_from_names, classes_by_name=None):
    """A class registered by subclassing a library base that collects its subclasses: a drf-spectacular extension
    or authentication scheme (OpenApiSerializerExtension, SessionScheme), also through a base of the same module
    (class CloudStorageReadSerializerExtension(_CloudStorageSerializerExtension))."""
    nodes = same_module_ancestors(class_node, classes_by_name) if classes_by_name else [class_node]
    for node in nodes:
        for base in node.bases:
            chain = attribute_chain(base)
            module = imported_from_names.get(chain[0], ("", ""))[0] if chain else ""
            if any(module.startswith(prefix) and chain[-1].endswith(suffixes)
                   for prefix, suffixes in SELF_REGISTERING_LIBRARY_BASES):
                return True
    return False


def is_app_config_class(file_path, class_node):
    """class WagtailSearchAppConfig(ModelSearchAppConfig) in apps.py: Django imports the apps module of an installed
    app and takes its AppConfig subclass (default = True or the only one), no reference by name."""
    return os.path.basename(file_path) == "apps.py" and any(
        name.endswith("AppConfig") for name in class_base_names(class_node))


PACKAGE_SELF_NAMES = {"__file__", "__path__", "__name__"}


@functools.lru_cache(maxsize=None)
def package_plugin_bases(folder):
    """Base classes whose subclasses the package __init__.py collects from its own modules: plugins =
    enumerate_plugins(__file__, "cuckoo.machinery", globals(), Machinery): a call that gets the package itself
    (__file__, __path__, __name__) and a class."""
    syntax_tree = parse_python(read_text(os.path.join(folder, "__init__.py")) or "")
    bases = set()
    for node in ast.walk(syntax_tree) if syntax_tree is not None else []:
        if not isinstance(node, ast.Call):
            continue
        arguments = list(node.args) + [keyword.value for keyword in node.keywords]
        if not any(isinstance(name, ast.Name) and name.id in PACKAGE_SELF_NAMES
                   for argument in arguments for name in ast.walk(argument)):
            continue
        bases.update(attribute_chain(argument)[-1] for argument in arguments
                     if isinstance(argument, (ast.Name, ast.Attribute)) and attribute_chain(argument)
                     and attribute_chain(argument)[-1][:1].isupper())
    return frozenset(bases)


LOOKUP_SUFFIX_PATTERN = re.compile(r"""\b(?:getattr|hasattr)\(\s*[\w.]+\s*,\s*f['"][^'"]*\}([A-Z][A-Za-z0-9]{1,30})['"]""")


@functools.lru_cache(maxsize=None)
def looked_up_class_suffixes(folder):
    """Class name suffixes the repository builds and looks up: getattr(provider_module, f"{provider.title()}SSO")
    finds KeycloakSSO and OidcSSO of the modules it imports by the provider name."""
    output = run_git(["grep", "-h", "-I", "-E", r"(getattr|hasattr)\(.*f['\"][^'\"]*\}[A-Z]", "--", "*.py"]) or ""
    return frozenset(suffix for line in output.splitlines() for suffix in LOOKUP_SUFFIX_PATTERN.findall(line))


TEMPLATE_HOLE_PATTERN = r"(?:%s|\{[^{}'\"]*\})"
# a text that is nothing but a dotted path with a hole: f"{app}.api.serializers.{prefix}{model}Serializer"
DOTTED_TEMPLATE_PATTERN = re.compile(r"""['"]((?:[\w.]|HOLE)*HOLE(?:[\w.]|HOLE)*)['"]""".replace(
    "HOLE", TEMPLATE_HOLE_PATTERN))
IMPORT_BY_TEXT_PATTERN = re.compile(r"\b(?:import_module|__import__|import_string|load_module)\(")
MINIMUM_FIXED_SEGMENTS = 2   # "shop.views.%s" names a place of the project, "%s.%s" could be anything
MINIMUM_FIXED_LETTERS = 4   # of a class name: Label%sView


@functools.lru_cache(maxsize=None)
def dotted_path_templates(folder):
    """Dotted paths the repository builds at run time, as two tuples of patterns. Class names: the last part of
    "shop.views.Label%sView" or f"{app}.api.serializers.{prefix}{model}Serializer". Modules: the whole path
    f"shop.providers.{kind}_provider" in a file that imports by a text (import_module)."""
    output = run_git(["grep", "-I", "-E", r"['\"][A-Za-z0-9_.{}%]*(%s|\{[^}]*\})", "--", "*.py"]) or ""
    class_names, modules = set(), set()
    for line in output.splitlines():
        file_path, _, text = line.partition(":")
        if is_test_file(file_path):
            continue
        for template in DOTTED_TEMPLATE_PATTERN.findall(text):
            parts = re.sub(TEMPLATE_HOLE_PATTERN, "\0", template).split(".")   # a hole may hold dots: {node.name}
            if "" in parts or sum("\0" not in part for part in parts) < MINIMUM_FIXED_SEGMENTS:
                continue
            patterns = [re.escape(part).replace(re.escape("\0"), r"\w*") for part in parts]
            fixed = parts[-1].split("\0")
            if "\0" in parts[-1] and any(piece[:1].isupper() for piece in (fixed[0], fixed[-1])) \
                    and len(fixed[0] + fixed[-1]) >= MINIMUM_FIXED_LETTERS:
                class_names.add(patterns[-1])
            elif IMPORT_BY_TEXT_PATTERN.search(read_text(file_path) or ""):
                modules.add(r"(?:.*\.)?" + r"\.".join(patterns))
    return tuple(map(re.compile, sorted(class_names))), tuple(map(re.compile, sorted(modules)))


def is_named_by_template(file_path, class_node):
    """The class is reached through a text built at run time: its name, or, for a class with a base (a plugin), the
    module it stands in."""
    class_names, modules = dotted_path_templates(os.getcwd())
    module = re.sub(r"\.py$", "", file_path).replace("/", ".")
    return any(pattern.fullmatch(class_node.name) for pattern in class_names) \
        or bool(class_node.bases) and any(pattern.fullmatch(module) for pattern in modules)


def is_loaded_plugin_class(file_path, class_node, classes_by_name):
    """A class the program loads without its name in the code: a subclass of the plugin base the package
    __init__.py collects (class Avd(Machinery) in cuckoo/machinery/), or a class whose name or module the code builds
    from a text (KeycloakSSO for f"{provider.title()}SSO"). Its methods are still checked."""
    if is_named_by_template(file_path, class_node):
        return True
    bases = package_plugin_bases(os.path.dirname(file_path) or ".")
    if bases and any(name in bases for node in same_module_ancestors(class_node, classes_by_name)
                     for name in class_base_names(node)):
        return True
    return any(class_node.name.endswith(suffix) and class_node.name != suffix
               for suffix in looked_up_class_suffixes(os.getcwd()))


def base_method_names(base_syntax_tree, class_name):
    for node in ast.walk(base_syntax_tree) if base_syntax_tree is not None else []:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            return {item.name for item in node.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))}
    return set()


def check_new_python_definitions(file_path, syntax_tree, base_syntax_tree, changed_lines, repository_index, findings,
                                 unused_candidates):
    """New module-level functions and classes: plain wrappers, candidates for the unused check."""
    base_names = {node.name for node in base_syntax_tree.body if isinstance(node, DEFINITION_TYPES)} \
        if base_syntax_tree is not None else set()
    imported_from_names = imported_from(syntax_tree)
    source_lines = read_text(file_path).splitlines()
    imported_names = set(imported_from_names) | {(alias.asname or alias.name).split(".")[0] for item in syntax_tree.body
                                                 if isinstance(item, ast.Import) for alias in item.names}
    classes_by_name, members, before = module_classes(syntax_tree), [], len(unused_candidates)
    for node in syntax_tree.body:
        if isinstance(node, ast.ClassDef) and (is_ansible_plugin_class(file_path, node.name)
                                               or is_dispatching_class(node)):
            continue   # Ansible loads FilterModule by name; XML-RPC calls the methods of a class with _dispatch
        if isinstance(node, ast.ClassDef) and is_discovered_class(node, classes_by_name):
            continue   # registered by subclassing or collected by introspection
        library_hooks = isinstance(node, ast.ClassDef) and has_imported_library_base(node, imported_from_names,
                                                                                     repository_index)
        if isinstance(node, ast.ClassDef):
            PROTOCOL_METHOD_CLASSES.update({(file_path, method.name): node.name for method in node.body
                                            if isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef))
                                            and method.name in PROTOCOL_METHOD_NAMES})
        if isinstance(node, ast.ClassDef) and node.name in base_names and is_plain_or_model_class(node, imported_from_names) \
                and not library_hooks \
                and not has_library_base(node, imported_names, imported_from_names, repository_index) and not is_abstract_model(node):
            base_methods = base_method_names(base_syntax_tree, node.name)   # an existing class gets a new method
            unused_candidates.extend((file_path, method.lineno, method.name, "method") for method in node.body
                                     if isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef))
                                     and not is_proxied_rpc_class(node.name)
                                     and method.lineno in changed_lines and is_own_method(method)
                                     and method.name not in base_methods and not is_looked_up_method(method, node)
                                     and not is_marked_deprecated(method, source_lines))
        if isinstance(node, ast.ClassDef):
            members += new_members(node, file_path, changed_lines, base_method_names(base_syntax_tree, node.name), source_lines)
        if not isinstance(node, DEFINITION_TYPES) or node.name in base_names or node.lineno not in changed_lines:
            continue
        is_class = isinstance(node, ast.ClassDef)
        if is_class and (is_registered_class(node) or is_app_config_class(file_path, node)
                         or is_registered_extension(node, imported_from_names, classes_by_name)):
            continue
        if is_class and library_hooks and is_module_named_by_text(file_path):
            continue   # class APIConfig(ServiceAPIConfig) in the module a setting names: the library loads it
        is_task = bool(node.decorator_list) and all(
            is_task_decorator(decorator) or is_renamed_task_decorator(decorator, imported_from_names)
            for decorator in node.decorator_list)
        if is_task and (uses_database_schedule() or any(isinstance(decorator, ast.Call) and any(keyword_value(
                decorator, keyword) is not None for keyword in TASK_NAME_KEYWORDS) for decorator in node.decorator_list)):
            continue   # scheduled from the database (django-celery-beat) or sent by its explicit name: not visible in
            # code (polar: @actor(actor_name="benefit.cycle") and enqueue_job("benefit.cycle"): 60 of the 67 unused-task
            # findings of the corpus, labeled 2 noise of 2)
        if is_task and (is_command_of_runner(node, imported_from_names) or only_prints(node) or is_on_schedule(node) or waits_to_be_written(node)):
            continue
        if node.decorator_list and not is_task or node.name.startswith("__"):
            continue   # registered by a decorator (receiver, admin.register, route) or a special name
        if is_marked_deprecated(node, source_lines) or is_class and is_abstract_model(node):
            continue
        if not is_class and is_matched_member_name(node.name):
            continue   # m002_add_fields: the migration runner picks the module's functions by a name pattern
        if is_class and is_empty_family_member(node, classes_by_name):
            continue   # class CaseNotesCreate(CaseNotesBase): pass next to CaseNotesUpdate, CaseNotesRead
        if is_class and is_numbered_member(node, classes_by_name):
            continue
        if not is_class and is_script_toolbox_function(file_path, node, syntax_tree):
            continue   # tools/alarm.py get_alarm_refs: a documented helper of the folder the sample scripts import
        if not (is_class and is_loaded_plugin_class(file_path, node, classes_by_name)):
            unused_candidates.append((file_path, node.lineno, node.name, "task" if is_task else "class" if is_class
                                      else "function"))   # a task still needs .delay() or a schedule entry
        if is_class and is_plain_or_model_class(node, imported_from_names) and not library_hooks \
                and not has_library_base(node, imported_names, imported_from_names, repository_index) \
                and not is_proxied_rpc_class(node.name):   # its methods are the remote API clients call by name
            base_methods = base_method_names(base_syntax_tree, node.name)
            for method in node.body:
                if isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)) and method.lineno in changed_lines \
                        and is_own_method(method) and method.name not in base_methods \
                        and not is_looked_up_method(method, node) and not is_marked_deprecated(method, source_lines):
                    unused_candidates.append((file_path, method.lineno, method.name, "method"))
        callee_name = "" if is_class or is_task else wrapped_call_name(node)   # a task that calls a service is fine
        wrapper_form = bare_wrapper_form(node, callee_name, syntax_tree, repository_index) if callee_name else ""
        if wrapper_form == "project" and is_needless_name(file_path, node, callee_name) and not is_published_module(file_path):
            wrapper_form = "" if has_another_private_wrapper(node, syntax_tree) else "second-name"
        if wrapper_form and is_needed_wrapper(node, callee_name):
            wrapper_form = ""
        if wrapper_form and (is_facade_member(callee_name, syntax_tree) or is_named_by_dotted_text(file_path, node.name)):
            wrapper_form = ""   # queue.py over store.add/store.cancel_job_tasks; "pkg.tasks.async_process_topology"
        wrapper_class_form = one_method_wrapper_form(node) if is_class \
            and not is_ansible_plugin_class(file_path, node.name) else ""
        if wrapper_class_form and not is_used_without_call(node.name):   # subclassed, passed, named in text
            findings.add(CHECK, file_path, node.lineno, "WRAPPER_CLASS",
                         "class {} has one public method, and it only returns one call: an abstraction nobody "
                         "needs yet.".format(node.name),
                         "replace it with a function, or call the query where it is used, and delete the class",
                         sub_rule=sub_rule_of("WRAPPER_CLASS", wrapper_class_form))
        if wrapper_form:
            findings.add(CHECK, file_path, node.lineno, "WRAPPER_FUNCTION",
                         "{} only calls {} with the same arguments.".format(node.name, callee_name),
                         "call {} directly and delete the wrapper".format(callee_name),
                         sub_rule=sub_rule_of("WRAPPER_FUNCTION", wrapper_form))
    asked = {candidate[:3] for candidate in unused_candidates[before:]}
    unused_candidates.extend(member for member in members if member[:3] not in asked)


def is_dispatching_class(class_node):
    """A class whose methods a server calls by the name a client sends: XML-RPC _dispatch(self, method, params),
    getattr dispatch of __getattr__ or _listMethods."""
    return any(isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name in ("_dispatch", "_listMethods")
               for item in class_node.body)


def repository_function_facts(repository_index):
    """(module-level function names, folder and module names) of the Python files of the repository."""
    try:
        return repository_index.review_function_facts
    except AttributeError:
        pass
    function_names, module_names = set(), set()
    for file_path, entry in repository_index.entries_by_file.items():
        if file_path.endswith(".py"):
            function_names.update(symbol[1] for symbol in entry.get("symbols", [])
                                  if symbol[0] == "def" and "." not in symbol[1])
            module_names.update(posixpath.splitext(part)[0] for part in file_path.split("/"))
    repository_index.review_function_facts = function_names, module_names
    return repository_index.review_function_facts


def bare_wrapper_form(function_node, callee_name, syntax_tree, repository_index):
    """The form of a wrapper that adds nothing, else "": "project" over a function of the project
    (def _env_path(root): return environment_path(root)), "library" for a private helper over an imported
    library function (def _json_value(value): return jsonable_encoder(value)). Not bare: it wraps a builtin, a class
    (a factory) or, under a public name, a library function (a named primitive: uuid5, repr), binds an object or a
    default (HEARTBEAT_PATH.touch(), settings_registry.register_validate(...), def launcher(app=APP)), is the public
    facade of a private helper, is an entry point (main, a migration's upgrade), or is passed by name as a callback
    anywhere in the repository (a URL route, a validator a migration names)."""
    function_names, project_modules = repository_function_facts(repository_index)
    chain = callee_name.split(".")
    defined_here = {item.name for item in syntax_tree.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))}
    imported = {}   # local name -> (is a project module or comes from one, name in its module)
    for item in syntax_tree.body:
        if isinstance(item, ast.ImportFrom):
            from_project = item.level > 0 or (item.module or "").split(".")[0] in project_modules
            imported.update({alias.asname or alias.name: (from_project, alias.name) for alias in item.names})
        elif isinstance(item, ast.Import):
            imported.update({(alias.asname or alias.name).split(".")[0]: (
                alias.name.split(".")[0] in project_modules, alias.name.split(".")[0]) for alias in item.names})
    form = "project"
    if len(chain) == 1:
        from_project, original_name = imported.get(chain[0], (chain[0] in defined_here, chain[0]))
        is_private_alias = function_node.name.startswith("_") and chain[0] in imported \
            and not original_name[:1].isupper()   # def _json_value(value): return jsonable_encoder(value)
        if not from_project or original_name not in function_names:
            if not is_private_alias:
                return ""
            form = "library"
    else:
        from_project, original_name = imported.get(chain[0], (False, ""))
        if not from_project or original_name not in project_modules or chain[-1] not in function_names:
            return ""   # a method of an object (settings_registry.register_validate), a class or a library module:
            # the wrapper binds its receiver
    arguments = function_node.args
    if arguments.defaults or any(default is not None for default in arguments.kw_defaults):
        return ""
    if not function_node.name.startswith("_") and chain[-1].startswith("_"):
        return ""   # the public name of a private implementation
    if function_node.name in ENTRY_POINT_FUNCTION_NAMES:
        return ""   # main() -> run_module(): the entry point of a script, an Ansible module, console_scripts
    if KEPT_WRAPPER_PATTERN.search(ast.get_docstring(function_node) or ""):
        return ""   # "Retained for compatibility with existing migrations", "A passthrough method that ...": kept on
        # purpose, the docstring says why
    if any(isinstance(node, ast.Name) and node.id == function_node.name and isinstance(node.ctx, ast.Load)
           and not (isinstance(parent, ast.Call) and parent.func is node)
           for parent in ast.walk(syntax_tree) for node in ast.iter_child_nodes(parent)):
        return ""
    return "" if is_used_without_call(function_node.name) else form


def is_needed_wrapper(function_node, callee_name):
    """Without it the program breaks: it makes a coroutine of a plain call, a class is created through it, a test replaces it by its name, or the name of the
    called one is a variable where the wrapper is called (client_ip = _client_ip(request))."""
    name = function_node.name
    if name.startswith("__") or isinstance(function_node, ast.AsyncFunctionDef) and not any(isinstance(node, ast.Await) for node in ast.walk(function_node)):
        return True
    replaced = re.compile(r"""["'][\w.]*\b{0}["']|\.{0}\s*=[^=]""".format(re.escape(name)))
    called = re.compile(r"\b{}\s*\(".format(re.escape(name)))
    uses = name_uses(name)
    if any(is_test_file(path) and replaced.search(text) for path, _, text in uses):
        return True
    first = callee_name.split(".")[0]
    return first not in ("self", "cls") and any(is_variable_at(path, line, first) for path, line, text in uses if called.search(text) and path.endswith(".py"))


def is_variable_at(file_path, line, name):
    """A function around the line has a parameter or a variable of this name."""
    syntax_tree = parsed_repository_file(file_path)
    around = [node for node in ast.walk(syntax_tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.lineno < line <= node.end_lineno] if syntax_tree is not None else []
    return any(isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) and node.id == name or isinstance(node, ast.arg) and node.arg == name
               for function in around for node in ast.walk(function))


EMPTY_NAME_WORDS = {"get", "do", "run", "v", "the"}


def says_no_more(name, callee_name):
    """The name has no word that the called one has not (get_current_version and current_version, _customer_filter and operator_customer_filter)."""
    own, called = ({word.rstrip("s") for word in re.findall(r"[a-z]+", one.lower())} - EMPTY_NAME_WORDS for one in (name, callee_name.rpartition(".")[2]))
    return own <= called


def is_needless_name(file_path, function_node, callee_name):
    """Nothing asks for the name of a private wrapper: no docstring or comment tells why it is there, the project defines it once (no habit of several modules, no hook
    of a class), no test names it (a seam that is patched), and it says nothing new or stands in one place only: a word of its own in several places is a meaning
    the readers use. A public name may be the one others were told to use. Passing by name is for the caller to rule out."""
    name = function_node.name
    if not name.startswith("_") or name.startswith("__") or ast.get_docstring(function_node):
        return False
    if isinstance(function_node, ast.AsyncFunctionDef) and not any(isinstance(node, ast.Await) for node in ast.walk(function_node)):
        return False                        # it makes a coroutine of a plain answer: the caller awaits it
    if is_explained(read_text(file_path).split("\n"), function_node):
        return False
    uses = name_uses(name)
    definition, call = re.compile(r"\s*(?:async\s+)?def\s+{}\b".format(re.escape(name))), re.compile(r"\b{}\s*\(".format(re.escape(name)))
    if sum(bool(definition.match(text)) for _, _, text in uses) != 1 or any(is_test_file(path) or TEST_COPY_PATH_PATTERN.search(path) for path, _, _ in uses):
        return False
    return says_no_more(name, callee_name) or sum(len(call.findall(text)) for _, _, text in uses) <= 2      # the definition and one call


def has_another_private_wrapper(function_node, syntax_tree):
    """Another private function of the module only passes its parameters on: a habit of the file, not a name left over."""
    return any(one is not function_node and isinstance(one, (ast.FunctionDef, ast.AsyncFunctionDef)) and one.name.startswith("_") and wrapped_call_name(one) for one in syntax_tree.body)


def is_explained(lines, function_node):
    """A comment in the function, above it, or above the row of one-call functions it stands in."""
    if any(line.lstrip().startswith("#") for line in lines[function_node.lineno - 1:function_node.end_lineno]):
        return True
    above = function_node.lineno - 2
    while above >= 0:
        text = lines[above].strip()
        if text.startswith("#"):
            return True
        is_of_the_row = not text or text.startswith("return ") and above > 0 and lines[above - 1].lstrip().startswith(("def ", "async def ")) or text.startswith(("def ", "async def "))
        if not is_of_the_row:
            return False
        above -= 1
    return False


MINIMUM_FACADE_FUNCTIONS = 3   # one-call functions of a module over one receiver: the module is its facade


def is_facade_member(callee_name, syntax_tree):
    """The wrapper is one of several module functions that each call one function of the same module object
    (enqueue_task -> store.add, tasks_are_waiting -> store.tasks_are_waiting, remove_queued_tasks ->
    store.cancel_job_tasks): the module is the facade its callers use instead of the store."""
    receiver = callee_name.split(".")[0] if "." in callee_name else ""
    if not receiver:
        return False
    members = 0
    for item in syntax_tree.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            called = wrapped_call_name(item)
            members += bool(called) and called.split(".")[0] == receiver and "." in called
    return members >= MINIMUM_FACADE_FUNCTIONS


def is_named_by_dotted_text(file_path, name):
    """Another file names the function in a dotted text a loader imports: "keep.api.tasks.x.async_process_topology"
    in the function list of an arq or celery worker."""
    module = re.sub(r"(?:/__init__)?\.py$", "", file_path).replace("/", ".")
    pattern = r"""['"][A-Za-z0-9_.]*{}['"]""".format(re.escape(module.split(".", 1)[-1] + "." + name))
    output = run_git(["grep", "-l", "-I", "-E", pattern, "--", "*.py"]) or ""
    return any(line and line != file_path for line in output.split("\n"))


@functools.lru_cache(maxsize=None)
def is_lint_rule_fixture(file_path):
    """A test file of a semgrep rule (# ruleid: / # ok: lines): code written to be matched, not run."""
    return bool(LINT_RULE_FIXTURE_PATTERN.search(read_text(file_path) or ""))


@functools.lru_cache(maxsize=None)
def rpc_dispatcher_names():
    """Classes of the repository with an XML-RPC _dispatch(self, method, params) method."""
    output = run_git(["grep", "-l", "-I", "-E", r"def _dispatch\(self", "--", "*.py"]) or ""
    names = set()
    for path in output.splitlines():
        syntax_tree = parsed_repository_file(path)
        names.update(node.name for node in (syntax_tree.body if syntax_tree is not None else [])
                     if isinstance(node, ast.ClassDef) and is_dispatching_class(node))
    return frozenset(names)


@functools.lru_cache(maxsize=None)
def is_proxied_rpc_class(class_name):
    """The class is handed to an XML-RPC dispatcher: ProxiedXMLRPCInterface(api, CobblerXMLRPCInterface), whose
    _dispatch calls its methods by the names clients send."""
    return class_name in names_given_to_dispatchers(os.getcwd())


@functools.lru_cache(maxsize=2)
def names_given_to_dispatchers(_root):
    dispatchers, found = rpc_dispatcher_names(), set()
    if not dispatchers:
        return found
    names = [part for name in sorted(dispatchers) for part in ("-e", name)]
    for path in (run_git(["grep", "-l", "-I", "-w", "-F", *names, "--", "*.py"]) or "").splitlines():
        syntax_tree = parsed_repository_file(path)
        for node in ast.walk(syntax_tree) if syntax_tree is not None else []:
            if isinstance(node, ast.Call) and called_name(node) in dispatchers:
                found.update(name for argument in node.args for name in attribute_chain(argument)[-1:])
    return found


def is_numbered_member(class_node, classes_by_name):
    """class level06(Level) beside level07 and level08 of the same base: whoever lists the module takes them all, nobody writes their names.
    PriceV1, PriceV2 and PriceV3 of a BaseModel are three schemas: each has a reader or none."""
    stem = class_node.name.rstrip("0123456789")
    bases = {base for base in class_base_names(class_node) if base and base not in PLAIN_LIBRARY_BASES and not base.endswith("Model")}
    same = [other for other in classes_by_name.values() if other.name != stem and other.name.rstrip("0123456789") == stem and bases & set(class_base_names(other))]
    return stem != class_node.name and len(same) >= NUMBERED_MEMBERS


NUMBERED_MEMBERS = 3


def is_empty_family_member(class_node, classes_by_name):
    """A declarative member of a family of schemas: no body of its own (pass, a docstring) under a ...Base class of the
    same module (CaseNotesCreate(CaseNotesBase) next to CaseNotesRead), or only typed fields under the base its name
    ends with (AlertPagination(Pagination): items: list[AlertRead]). An empty subclass of another class (a new
    exception type) or a schema with fields of its own under a ...Base is still reported."""
    if len(class_node.bases) != 1 or class_node.decorator_list:
        return False
    statements = [item for item in class_node.body if not (isinstance(item, ast.Expr) and is_literal_text(item.value))]
    chain = attribute_chain(class_node.bases[0])
    base = chain[-1] if chain else ""
    if not base or base == class_node.name:
        return False
    if all(isinstance(item, ast.Pass) for item in statements):
        return len(chain) == 1 and base.endswith("Base") and base in classes_by_name
    return class_node.name.endswith(base) and all(
        isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name) or isinstance(item, ast.Pass)
        for item in statements)


MINIMUM_TOOLBOX_IMPORTERS = 2


IMPORTED_MODULE_PATTERN = re.compile(r"\s*(?:from|import)\s+([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*)(?!\w)")


@functools.lru_cache(maxsize=None)
def files_by_imported_name():
    """Name of a module or a package -> Python files of the repository with an import through it. One git grep of all
    import lines: a big project has a hundred folders to ask about."""
    files = {}
    exit_code, output, _ = run_process([*PLAIN_GREP, r"^\s*(from|import)\s+[A-Za-z_]", "--", "*.py"])
    for line in output.split("\n") if exit_code == 0 else []:
        path, _, code = line.partition("\0")
        found = IMPORTED_MODULE_PATTERN.match(code)
        for name in found.group(1).split(".") if found else ():
            files.setdefault(name, {})[path] = True
    return files


@functools.lru_cache(maxsize=None)
def files_importing_folder(folder):
    """Python files of the repository with an import of a module or package of this folder name."""
    if folder.isascii():
        return tuple(files_by_imported_name().get(folder, ()))
    exit_code, output, _ = run_process([*PLAIN_GREP, "-l", r"^\s*(from|import)\s+([A-Za-z_][A-Za-z0-9_]*\.)*{}\b".format(
        folder), "--", "*.py"])
    return tuple(output.split("\0")[:-1]) if exit_code == 0 else ()


def is_script_toolbox_function(file_path, node, syntax_tree):
    """A public function with a docstring in a module that is not a script itself, of a folder that only standalone
    scripts import (from tools import alarm, cli in samples/*.py): the folder is the helper library offered to the
    authors of such scripts, a helper none of them calls yet is part of it."""
    if node.name.startswith("_") or not ast.get_docstring(node) or is_standalone_script(syntax_tree):
        return False
    folder = os.path.basename(os.path.dirname(file_path))
    if not folder or not folder.isidentifier():
        return False
    importers = [line for line in files_importing_folder(folder) if os.path.dirname(line) != os.path.dirname(file_path)
                 and not is_test_file(line)]   # the tests of the helpers import them too
    return len(importers) >= MINIMUM_TOOLBOX_IMPORTERS and all(
        is_runnable_script(parsed_repository_file(importer)) for importer in importers)


def is_runnable_script(syntax_tree):
    """if __name__ == "__main__": main(), or work done by calls at the top of the module."""
    return is_standalone_script(syntax_tree) or syntax_tree is not None and any(
        isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) for node in syntax_tree.body)


modules_looked_for = {}   # folder -> what files_with_module_text was asked for there
MODULES_ONE_BY_ONE = 2   # so many are looked for with a search of their own, before all dotted texts are read at once


def files_with_module_text(tail):
    """Python files with a dotted text that ends with these two parts: "aap_eda.api.resource_api" for api.resource_api."""
    asked = modules_looked_for.setdefault(os.getcwd(), set())
    asked.add(tail)
    if len(asked) > MODULES_ONE_BY_ONE:
        tails, files = files_by_module_text(os.getcwd())
        if tail in tails:
            return files.get(tail, ())
    pattern = r"""['"]([A-Za-z0-9_]+\.)*{}['"]""".format(re.escape(tail))   # ERE: no (?:
    return (run_git(["grep", "-l", "-I", "-E", pattern, "--", "*.py"]) or "").split("\n")


@functools.lru_cache(maxsize=2)
def files_by_module_text(_root):
    """(the last two parts of the names of all modules git knows, {two parts: files with a dotted text that ends with them})."""
    names = (re.sub(r"(?:/__init__)?\.py$", "", path).split("/")[-2:] for path in
             (run_git(["ls-files", "--cached", "--others", "--exclude-standard", "--", "*.py"]) or "").split("\n"))
    tails, found = {".".join(parts) for parts in names if len(parts) == 2 and all(re.fullmatch("[A-Za-z0-9_]+", part) for part in parts)}, {}
    plain = ["-c", "grep.lineNumber=false", "-c", "grep.column=false", "-c", "color.ui=false", "-c", "color.grep=false"]   # path:text, whatever the user has set
    for line in (run_git([*plain, "grep", "-o", "-I", "-E", r"""['"]([A-Za-z0-9_]+\.)+[A-Za-z0-9_]+['"]""", "--", "*.py"]) or "").split("\n"):
        path, _, text = line.rpartition(":")
        tail = ".".join(text[1:-1].split(".")[-2:])
        if tail in tails and path not in found.setdefault(tail, []):
            found[tail].append(path)
    return tails, found


@functools.lru_cache(maxsize=None)
def is_module_named_by_text(file_path):
    """A setting names the module in a dotted text (RESOURCE_CONFIG_MODULE = "aap_eda.api.resource_api"): a library
    imports the module by that name and reads its classes by convention. A text passed to a loader call
    (get_class("customer.wishlists.views", "WishListView")) names the classes it loads, so it is no sign here."""
    parts = re.sub(r"(?:/__init__)?\.py$", "", file_path).split("/")
    if len(parts) < 2:
        return False
    tail = ".".join(parts[-2:])
    for path in files_with_module_text(tail):
        syntax_tree = parsed_repository_file(path) if path and path != file_path else None
        for node in syntax_tree.body if syntax_tree is not None else []:
            value = node.value if isinstance(node, (ast.Assign, ast.AnnAssign)) else None
            if is_literal_text(value) and (value.value == tail or value.value.endswith("." + tail)):
                return True
    return False


def is_used_without_call(name):
    """Code outside the tests names it without calling it: a callback (path('x', views.f)), a base class, an argument,
    a text a loader resolves (get_class('partner.strategy', 'Selector')). A mock in a test (patch.object(m, "f"))
    replaces it, it does not use it."""
    for file_path in sorted({use[0] for use in name_uses(name)}):
        if is_test_file(file_path) or TEST_COPY_PATH_PATTERN.search(file_path):
            continue
        syntax_tree = parsed_repository_file(file_path)
        if syntax_tree is None:
            continue
        names = tree_names(syntax_tree)
        called = {id(node.func) for node in names.calls_by_name.get(name, ())}
        if any(id(node) not in called for node in names.references_by_name.get(name, ())) \
                or name in names.text_arguments:
            return True
    return False


# a docstring that says the wrapper is kept on purpose: a shim for old callers or migrations, a named pass-through
KEPT_WRAPPER_PATTERN = re.compile(r"deprecat|compatib|pass-?through|new code should use|kept for|retained for",
                                  re.IGNORECASE)
# called by their name by the interpreter, a loader or a tool: a script's main, Alembic's upgrade and downgrade
ENTRY_POINT_FUNCTION_NAMES = {"main", "upgrade", "downgrade"}


# classes a loader finds by their name in a plugin file: Ansible filter/test/lookup/... plugins and doc fragments
ANSIBLE_PLUGIN_CLASS_NAMES = {"FilterModule", "TestModule", "LookupModule", "ModuleDocFragment", "CallbackModule",
                              "ActionModule", "InventoryModule", "CacheModule", "StrategyModule", "VarsModule",
                              "BecomeModule", "ShellModule", "Connection", "Cliconf", "TerminalModule", "HttpApi",
                              "NetconfModule"}
ANSIBLE_PLUGIN_PATH_PATTERN = re.compile(r"(?:^|/)(?:\w+_plugins|plugins/\w+|doc_fragments|library)/[^/]+\.py$")
# methods a library calls on an object it is given: a file-like buffer (csv.writer(Echo())), a callable factory
PROTOCOL_METHOD_NAMES = {"__call__", "write", "read", "readline", "readlines", "flush", "close", "seek", "tell",
                         "fileno", "seekable", "readable", "writable", "isatty", "truncate", "writelines"}
CONSTRUCTOR_RECEIVERS = {"cls", "type", "__class__"}


def is_ansible_plugin_class(file_path, class_name):
    """FilterModule of filter_plugins/x.py, ModuleDocFragment of doc_fragments/x.py: Ansible loads it by name."""
    return class_name in ANSIBLE_PLUGIN_CLASS_NAMES and bool(ANSIBLE_PLUGIN_PATH_PATTERN.search(file_path))


def stored_attributes(function_node):
    """Names of self.<name> = ... in the function."""
    return {target.attr for node in ast.walk(function_node) if isinstance(node, (ast.Assign, ast.AnnAssign))
            for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
            if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id == "self"}


def one_method_wrapper_form(class_node):
    """The form of a class with only one public method (besides __init__) whose body is a single return of one call,
    else "": "stored-object" when the call goes to what __init__ stored (return self.client.servers.get_all()),
    "direct-call" otherwise (return Order.objects.get(pk=pk)). A method with a body of its own (an event sink, a mock
    returning data) is behaviour, not a wrapper; so are a data holder (__init__ keeps more than the method reads), a
    protocol object a library calls (write of a csv buffer, __call__ of a factory), a class-level provider
    (@classmethod choices(), @staticmethod of an adapters namespace), an alternate constructor (return cls(...)) and
    a method that returns written-out data (return dict(license_type='open', valid_key=True))."""
    if [base for base in class_base_names(class_node) if base != "object"] or class_node.keywords \
            or class_node.decorator_list or class_node.name.endswith("Mixin"):
        return ""   # an override of a base class hook (Formatter.format), a framework class, or a mixin that
        # adds a method to the classes it is mixed into
    methods = [statement for statement in class_node.body if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef))]
    public_methods = [method for method in methods if not method.name.startswith("_") or method.name == "__call__"]
    other_statements = [statement for statement in class_node.body if statement not in methods
                        and not (isinstance(statement, ast.Expr) and is_literal_text(statement.value))]
    if len(public_methods) != 1 or len(methods) > 2 or other_statements:
        return ""
    method = public_methods[0]
    if method.name in PROTOCOL_METHOD_NAMES:
        return ""
    if any(decorator_name(decorator) in ("classmethod", "staticmethod") for decorator in method.decorator_list):
        return ""
    body = body_without_docstring(method)
    if not (len(body) == 1 and isinstance(body[0], ast.Return)):
        return ""
    returned = body[0].value
    while isinstance(returned, (ast.Subscript, ast.Attribute, ast.Await)):
        returned = returned.value   # get_or_create(...)[0], fetch(...).data, await fetch(...)
    if not isinstance(returned, ast.Call):
        return ""
    callee = attribute_chain(returned.func)
    if callee[-1:] and callee[-1] in CONSTRUCTOR_RECEIVERS or callee[:1] == ["cls"]:
        return ""
    if all(is_literal_value(argument) for argument in returned.args) and returned.keywords \
            and all(is_literal_value(keyword.value) for keyword in returned.keywords):
        return ""   # dict(license_type='open', ...): data written out, not a call to hide
    initializer = next((item for item in methods if item.name == "__init__"), None)
    stored = stored_attributes(initializer) if initializer is not None else set()
    read = {node.attr for node in ast.walk(method) if isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name) and node.value.id == "self"}
    if stored - read:
        return ""   # a data holder: the object carries what other code reads (_CapsInfo, Response)
    return "stored-object" if callee[:1] == ["self"] else "direct-call"


# names per git grep of the unused check: one -E pattern "(a|b|c)" per call; git grep with many -e patterns scans the
# files once per pattern (230 names of awx/api: 73 s, one pattern: 0.4 s), and a long command line breaks on Windows
UNUSED_NAMES_PER_GREP = 400


def unused_grep_failure(error_output):
    """The cause of a failed git grep first: «timed out after 180 seconds», not the command with all the names."""
    return re.sub(r"^Command '.*?' ", "", error_output.strip(), flags=re.DOTALL)[:200]


# names a framework calls by convention in a file of that name (stem without .ts/.tsx/.js): Next.js app router and
# instrumentation, SvelteKit +page/+layout/+server and hooks files
NEXT_SEGMENT_NAMES = {"generateMetadata", "generateStaticParams", "generateViewport", "metadata", "viewport", "dynamic",
                      "dynamicParams", "revalidate", "fetchCache", "runtime", "preferredRegion", "maxDuration"}
HTTP_METHOD_NAMES = {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}
SVELTE_PAGE_NAMES = {"load", "prerender", "ssr", "csr", "trailingSlash", "entries"}
FRAMEWORK_ENTRY_NAMES = {
    "instrumentation": {"register", "onRequestError"},
    "instrumentation-client": {"onRouterTransitionStart"},
    "middleware": {"middleware", "config"},
    "proxy": {"proxy", "config"},
    "page": NEXT_SEGMENT_NAMES,
    "layout": NEXT_SEGMENT_NAMES,
    "route": NEXT_SEGMENT_NAMES | HTTP_METHOD_NAMES,
    "+page": SVELTE_PAGE_NAMES,
    "+page.server": SVELTE_PAGE_NAMES | {"actions"},
    "+layout": SVELTE_PAGE_NAMES,
    "+layout.server": SVELTE_PAGE_NAMES,
    "+server": HTTP_METHOD_NAMES | {"fallback", "prerender"},
    "hooks.server": {"handle", "handleFetch", "handleError", "init", "reroute", "transport"},
    "hooks.client": {"handleError", "init", "reroute", "transport"},
}
# Remix / React Router route modules (app/routes/*): the router reads these exports by name
ROUTE_MODULE_NAMES = {"loader", "action", "clientLoader", "clientAction", "meta", "links", "headers", "handle",
                      "ErrorBoundary", "HydrateFallback", "shouldRevalidate", "Layout", "middleware"}
ROUTE_MODULE_PATTERN = re.compile(r"(?:^|/)app/routes/|/root\.[jt]sx$")
# Next.js pages router: a page anywhere below pages/
PAGE_MODULE_NAMES = {"getServerSideProps", "getStaticProps", "getStaticPaths", "getInitialProps", "config"}
PAGE_MODULE_PATTERN = re.compile(r"(?:^|/)pages/")
GATSBY_FILE_PATTERN = re.compile(r"(?:^|/)gatsby-(?:browser|ssr|node|config)\.[cm]?[jt]sx?$")   # Gatsby reads all their exports
# test functions and hooks a test runner finds by name: pytest/unittest (also semgrep rule test files)
RUNNER_NAME_PATTERN = re.compile(r"^(?:test|pytest_|setUp|tearDown|load_tests$)")
TEST_CLASS_NAME_PATTERN = re.compile(r"^Test|Tests?$|TestCase$")
# a name built from a string prefix ending in _ and looked up at run time: getattr(self, 'do_' + section), f"handle_{kind}"
DYNAMIC_PREFIX_PATTERN = re.compile(
    r"""(?:getattr|hasattr)\(\s*[\w.]+\s*,\s*f?['"](_*[A-Za-z][A-Za-z0-9_]*_)(?:['"]\s*[+%]|%[sd]|\{)""")
# a text that builds a name: "_handle_%s_%s" % (...), f"on_{event}" (a file with getattr looks such names up)
NAME_TEMPLATE_PATTERN = re.compile(r"""f?['"](_*[A-Za-z][A-Za-z0-9]*_[A-Za-z0-9_]*?)(?:%[sd]|\{)""")
# getattr(self, f"get{kind.title()}s"): the start and the end of the name
DYNAMIC_SHAPE_PATTERN = re.compile(r"""(?:getattr|hasattr)\(\s*[\w.]+\s*,\s*f['"]([A-Za-z_]\w*)\{[^{}]*\}(\w*)['"]""")
ACCESSOR_PATTERN = re.compile(r"^(?:get|is|has)([A-Z_]\w*)$")


def is_framework_entry(file_path, name):
    """An export the framework calls by its name in a file of that convention (instrumentation.ts register)."""
    if not SCRIPT_FILE_PATTERN.search(file_path):
        return False
    stem = re.sub(r"\.[cm]?[jt]sx?$", "", os.path.basename(file_path))
    return name in FRAMEWORK_ENTRY_NAMES.get(stem, ()) \
        or bool(ROUTE_MODULE_PATTERN.search(file_path) and name in ROUTE_MODULE_NAMES
                or PAGE_MODULE_PATTERN.search(file_path) and name in PAGE_MODULE_NAMES or GATSBY_FILE_PATTERN.search(file_path))


def is_text_of_template(file_path, name):
    """`export function Example() {...}` in a template string: a sample the page shows or a file a generator writes, no export."""
    from raccode.clones.script import missing_packages
    from raccode.script_modules import script_modules
    if "`" not in (read_text(file_path) or "") or missing_packages() or file_path not in script_modules().files:
        return False
    from raccode.slots.script_places import file_facts
    facts = file_facts(file_path)
    return name not in facts.exported and name not in facts.top


@functools.lru_cache(maxsize=None)
def dynamic_name_prefixes(file_path):
    """String prefixes of names the file looks up at run time with getattr/hasattr ('do_' + section), also through a
    variable: api = "_handle_%s_%s" % (...); getattr(self, api.replace(".", "_"))."""
    source_text = read_text(file_path) or ""
    prefixes = set(DYNAMIC_PREFIX_PATTERN.findall(source_text))
    if re.search(r"\b(?:getattr|hasattr)\(", source_text):
        prefixes.update(NAME_TEMPLATE_PATTERN.findall(source_text))
    return frozenset(prefix for prefix in prefixes if prefix)


def is_exempt_from_unused(file_path, name):
    """Definitions found by convention, not by a reference: framework entry points, test runner names, names built
    from a string prefix."""
    if is_framework_entry(file_path, name) or RUNNER_NAME_PATTERN.match(name):
        return True
    if is_test_module(file_path) and TEST_CLASS_NAME_PATTERN.search(name):
        return True   # class ConvertDraftToPdfTests(TestCase) in tests_helpers.py: the test runner collects it
    if any(name.startswith(start) and name.endswith(end) and len(name) > len(start + end)
           for start, end in DYNAMIC_SHAPE_PATTERN.findall(read_text(file_path) or "")):
        return True
    return any(name.startswith(prefix) and name != prefix for prefix in dynamic_name_prefixes(file_path))


# (file, method name) -> its class, for methods a library calls on an object (read, write, seekable of a file-like
# class): the method is used when its class is
PROTOCOL_METHOD_CLASSES = {}


def unused_companion_names(file_path, name):
    """Names whose use shows the new definition belongs to a used API, not dead code: the setter in the same file of
    a getter (setHour12 for getHour12), the class of a file-like protocol method (seekable of OvaReader)."""
    source_text = read_text(file_path) or ""
    companions = [PROTOCOL_METHOD_CLASSES[(file_path, name)]] if (file_path, name) in PROTOCOL_METHOD_CLASSES else []
    accessor = ACCESSOR_PATTERN.match(name)
    if accessor and re.search(r"\bset{}\b".format(re.escape(accessor.group(1))), source_text):
        companions.append("set" + accessor.group(1))
    return companions


# the demo project of a library at the top of its repository (django-oscar sandbox/, a testproject/): its models and
# helpers show how to use the library, nothing in the repository calls them
DEMO_PROJECT_PATTERN = re.compile(r"^(?:sandbox|devproject|dev_project|testproject|demo|demos|example|examples)/")
# the first lines of a module say it is a copy of another project's file: '"""From Pydantic V1: https://github...',
# "# Copied from ...", "Vendored from ...", "Taken from ...", "Adapted from ...", "Backported from ..."
COPIED_MODULE_PATTERNS = (
    re.compile(r"""^\s*(?:#\s*|"{3}|'{3})?\s*(?:copied|vendored|taken|adapted|ported|backported)\s+from\b""",
               re.IGNORECASE | re.MULTILINE),
    re.compile(r"""^\s*(?:"{3}|'{3})?\s*From\s+[\w .-]{1,40}:\s*https?://""", re.MULTILINE))


@functools.lru_cache(maxsize=None)
def is_copied_module(file_path):
    """A Python module that says in its first lines that it is a copy of another project's file (a vendored pydantic
    v1 datetime_parse.py): it keeps the API of the original, parts of it unused here."""
    if not file_path.endswith(".py"):
        return False
    head = "\n".join((read_text(file_path) or "").splitlines()[:8])
    return any(pattern.search(head) for pattern in COPIED_MODULE_PATTERNS)


VENDORED_PACKAGE_PATTERN = re.compile(r"^((?:.*/)?(?:_?vendor|vendored))/[^/]+/.*\.py$")
APP_MODULE_NAMES = ("apps.py", "models.py", "urls.py", "views.py")


def is_vendored_package(file_path):
    """A module of a library that was copied into the project (app/vendor/rio_tiler/errors.py): it keeps the API of the
    original. A vendor folder with models or views of its own is an app about vendors, its code is the project's."""
    match = VENDORED_PACKAGE_PATTERN.match(file_path)
    return bool(match) and not any(os.path.isfile(os.path.join(match.group(1), name)) for name in APP_MODULE_NAMES)


# test support code: helpers of a test folder (tests/, e2e/, fixtures/, __tests__) and test utility files
# (test-utils.js, testHelpers.ts, feature-flag-test-setup.ts, test_utils.py, conftest.py); not a folder name-tests/:
# ab-tests/ and speed-tests/ are product features
TEST_SUPPORT_PATH_PATTERN = re.compile(
    r"(^|/)(tests?|__tests__|__mocks__|e2e|cypress|playwright|fixtures?|test[-_]?utils|test[-_]?helpers)/"
    r"|(^|/)(test[-_]?utils|test[-_]?helpers?|testUtils|testHelpers|setupTests|conftest|[\w.-]+-test-setup)"
    r"\.(py|[cm]?[jt]sx?)$")


UNUSED_SET_MINIMUM = 3   # unused methods of one class whose names differ in one word: a finished API (add_uuid_field)
NAME_WORD_PATTERN = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")
PACKAGE_FILES = ("pyproject.toml", "setup.py", "setup.cfg")
# a folder that is started, not installed by other projects: an app of a monorepo has a pyproject.toml too
APP_FILES = ("manage.py", "Dockerfile", "main.py", "wsgi.py", "asgi.py")
PUBLISHED_PACKAGE_PATTERN = re.compile(r"^\s*classifiers\s*=", re.MULTILINE)   # the text of its page on PyPI
TEST_HELPER_PATH_PATTERN = re.compile(r"(^|/)(testing|unittests|test[-_]?support|mocks?|mocker)/|(^|/)test_?case\.py$")
MAXIMUM_CLASSES_FOLLOWED = 12
# class X(Base): or a line of a longer header that holds only names (    KeyMixin, resources.ModelResource,)
CLASS_HEADER_LINE_PATTERN = re.compile(r"\s*class\s+\w|\s+[\w.]+\s*(?:,|\)|$)")


@functools.lru_cache(maxsize=None)
def project_module_names():
    """What an absolute import of a module of the repository starts with: its folders down to the first package, or the
    .py stem outside of one. A module inside a package (shop/lib/import_export.py) hides no library of that name."""
    paths = (run_git(["ls-files", "*.py"]) or "").splitlines()
    packages = {posixpath.dirname(file_path) for file_path in paths if posixpath.basename(file_path) == "__init__.py"}
    names = set()
    for file_path in paths:
        parts = file_path.split("/")
        inside = next((depth for depth in range(1, len(parts)) if "/".join(parts[:depth]) in packages), None)
        names.update(parts[:inside] if inside else parts[:-1] + [parts[-1][:-len(".py")]])
    return names


@functools.lru_cache(maxsize=None)
def is_installed_package(folder):
    """The folder, or one above it below the root of the repository, is a package other projects install (awxkit/setup.py,
    sdk/pyproject.toml with classifiers for PyPI) and no app of a monorepo: its public methods are called elsewhere."""
    while folder:
        for name in PACKAGE_FILES:
            text = read_text(posixpath.join(folder, name)) if os.path.isfile(os.path.join(folder, name)) else ""
            if text:
                return bool(PUBLISHED_PACKAGE_PATTERN.search(text)) \
                    and not any(os.path.exists(os.path.join(folder, app_file)) for app_file in APP_FILES)
        folder = posixpath.dirname(folder)
    return False


def is_module_of_project(file_path, module):
    """An absolute import of the file finds the module in the repository: a folder above the file holds it (apps/ for
    apps/audits/models.py with "from tickets.models import Ticket"), or it is a top-level package of the repository."""
    top, folder = module.split(".")[0], posixpath.dirname(file_path)
    if os.path.isfile(os.path.join(folder, "__init__.py")):   # inside a package its neighbours need a relative import
        folder = posixpath.dirname(folder)
    while not any(os.path.exists(os.path.join(folder, name)) for name in (top, top + ".py")):
        if not folder:
            return top in project_module_names()
        folder = posixpath.dirname(folder)
    return True


# Here a "Model" is an object with methods the library calls, no table and no record: QSortFilterProxyModel calls filterAcceptsRow, keras.Model calls train_step
OBJECT_MODEL_LIBRARY_PATTERN = re.compile(r"(?:PyQt\d|PySide\d?|qtpy|qgis\.PyQt|wx|gi\.repository|keras|tensorflow)(?:\.|$)")


def library_bases(class_node, syntax_tree, file_path):
    """Bases that come from an installed library, without the ones that only hold data (Model, object, Enum)."""
    modules = {}   # name in the file -> module of an absolute import; a relative import is always of the project
    for item in ast.walk(syntax_tree):
        if isinstance(item, ast.Import):
            modules.update({(alias.asname or alias.name).split(".")[0]: alias.name for alias in item.names})
        elif isinstance(item, ast.ImportFrom) and not item.level:
            modules.update({alias.asname or alias.name: item.module for alias in item.names})
    found = []
    for base in class_node.bases:
        chain = attribute_chain(base)
        module = modules.get(chain[0], "") if chain else ""
        if not chain or chain[-1] in PLAIN_LIBRARY_BASES or chain[-1].endswith("Model") and not OBJECT_MODEL_LIBRARY_PATTERN.match(module):
            continue
        if module and not is_module_of_project(file_path, module):
            found.append(chain[-1])
    return found


PLAIN_LIBRARY_BASES = {"object", "ABC", "Generic", "Protocol", "Enum", "IntEnum", "StrEnum", "TextChoices", "IntegerChoices",
                       "NamedTuple", "TypedDict", "Exception", "MP_Node", "Mixin",
                       "AbstractUser", "AbstractBaseUser", "PermissionsMixin"}   # the last three are Django models


def is_mixed_with_library(file_path, class_node):
    """A class above it, or one built from it, has a base of a library: the library calls the method by its name
    (label_from_instance of a mixin next to ModelChoiceField, determine_version of a class over URLPathVersioning)."""
    pending, seen = [(file_path, class_node)], set()
    while pending and len(seen) < MAXIMUM_CLASSES_FOLLOWED:
        path, node = pending.pop()
        if (path, node.name) in seen:
            continue
        seen.add((path, node.name))
        if library_bases(node, parsed_repository_file(path), path):
            return True
        wanted = set(class_base_names(node))   # classes above: class X(Base), Base stands in another module
        for name in wanted | {class_node.name}:
            header = re.compile(r"\s*class\s+{}\b".format(re.escape(name))) if name in wanted else CLASS_HEADER_LINE_PATTERN   # a base may stand in a thousand headers
            for other_path, line_number, text in name_uses(name):
                other = class_at(other_path, line_number) if header.match(text) else None
                if other is not None and (other.name == name if name in wanted else name in class_base_names(other)):
                    pending.append((other_path, other))
    return False


def class_at(file_path, line_number):
    """The innermost class whose lines hold line_number, None outside of one."""
    syntax_tree = parsed_repository_file(file_path)
    if syntax_tree is not None and not hasattr(syntax_tree, "class_nodes"):
        syntax_tree.class_nodes = [node for node in ast.walk(syntax_tree) if isinstance(node, ast.ClassDef)]
    around = [node for node in syntax_tree.class_nodes if node.lineno <= line_number <= (node.end_lineno or node.lineno)] if syntax_tree is not None else []
    return max(around, key=lambda node: node.lineno, default=None)


def is_one_of_a_set(name, other_names):
    """The unused method belongs to a finished set of its class: two others differ from it in one word (add_uuid_field,
    add_choice_field, add_date_field), or its opposite stands next to it (encrypt_bin, decrypt_bin). Three unused
    methods without a common name are three forgotten methods."""
    words = [word.lower() for word in NAME_WORD_PATTERN.findall(name)]
    siblings = 0
    for other in other_names:
        other_words = [word.lower() for word in NAME_WORD_PATTERN.findall(other)]
        if len(words) < 2 or len(words) != len(other_words):
            continue
        different = [pair for pair in zip(words, other_words) if pair[0] != pair[1]]
        if len(different) == 1:
            siblings += 1
            if frozenset(different[0]) in OPPOSITE_WORDS:
                return True
    return siblings >= UNUSED_SET_MINIMUM - 1


# Methods Python calls by name on an object of any class, no base tells it: (names that are enough to know the protocol, how many of
# them the class has to define, the other names of the protocol)
PYTHON_PROTOCOLS = (
    ({"find_spec", "exec_module"}, 1, {"create_module", "find_module", "load_module", "invalidate_caches", "find_distributions", "is_package",
                                       "get_code", "get_source", "get_data", "get_filename", "get_resource_reader"}),   # sys.meta_path
    ({"connection_made", "connection_lost", "data_received", "eof_received", "datagram_received", "error_received"}, 2,
     {"pause_writing", "resume_writing"}),   # loop.create_server(Protocol)
    ({"write", "flush"}, 2, {"isatty", "fileno", "writable", "readable", "seekable", "writelines"}),   # sys.stdout = Tee()
)


def is_called_by_python(class_node, name):
    """find_spec of an object in sys.meta_path, flush of one that stands for sys.stdout: the interpreter and its library call them."""
    own = {item.name for item in class_node.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))}
    return any(name in signs | others and len(own & signs) >= least for signs, least, others in PYTHON_PROTOCOLS)


def methods_called_from_outside(unused):
    """(file, line) of the unused methods whose caller is not in the repository or that nobody forgot: one of a finished
    set of the class, a hook of a library or of Python itself, a public method of an installed package, a helper of a test folder."""
    classes = {(file_path, line): (class_at(file_path, line), name) for file_path, line, name, kind in unused
               if kind == "method" and file_path.endswith(".py")}
    names, mixed = collections.defaultdict(set), {}
    for (file_path, _), (node, name) in classes.items():
        names[file_path, node and node.lineno].add(name)

    def is_mixed(file_path, node):   # one answer for all methods of the class
        if (file_path, node.lineno) not in mixed:
            mixed[file_path, node.lineno] = is_mixed_with_library(file_path, node)
        return mixed[file_path, node.lineno]
    return {(file_path, line) for (file_path, line), (node, name) in classes.items() if node is not None and (
        is_called_by_python(node, name) or is_one_of_a_set(name, names[file_path, node.lineno] - {name}) or TEST_HELPER_PATH_PATTERN.search(file_path)
        or is_installed_package(posixpath.dirname(file_path)) or is_mixed(file_path, node))}


def mentions_in_itself(file_path, line_number, name):
    """How often a definition names itself in its own lines: the call example of its docstring, super(Name, self),
    a call of itself. None of them is a use."""
    syntax_tree = parsed_repository_file(file_path)
    own = next((node for node in ast.walk(syntax_tree) if isinstance(node, DEFINITION_TYPES) and node.name == name
                and node.lineno == line_number), None) if syntax_tree is not None else None
    if own is None:
        return 0
    lines = read_text(file_path).splitlines()[own.lineno - 1:own.end_lineno]
    return len(re.findall(r"\b{}\b".format(re.escape(name)), "\n".join(lines))) - 1


def defines(file_path, name):
    return re.search(r"^\s*(?:(?:async\s+)?def|class|(?:export\s+)?(?:default\s+)?(?:async\s+)?function)\s+{}\b".format(re.escape(name)),
                     read_text(file_path), re.MULTILINE) is not None


PROSE_FILE_PATTERN = re.compile(r"\.(md|markdown|rst|adoc)$", re.IGNORECASE)
PROMPT_PATH_PATTERN = re.compile(r"(^|/)(?:[\w.]*prompts?|templates?|skills?|agents?|commands|instructions?|personas?)(/|\.\w+$)|(^|/)\.[^/]+/", re.IGNORECASE)   # a program reads these texts
CODE_BLOCK_PATTERN = re.compile(r"^[ \t]*(```|~~~).*?^[ \t]*\1|^\.\. (?:code|code-block|sourcecode|testcode)::.*?(?=^\S)|^(?:[ \t]*>>>|    ).*?$", re.DOTALL | re.MULTILINE)
DEFINES_PATTERN = re.compile(r"[ \t+]*(?:(?:async\s+)?def|class|(?:export\s+)?(?:default\s+)?(?:async\s+)?function)\s+")
OFFERS_PATTERN = re.compile(r"\bimport\b|:::|\bauto\w+::|:(?:func|class|meth|py):")


def is_offered_by_text(file_path, name):
    """The guide shows others how to use it: an import, an example in a block of code, a directive of the documentation, "Use `name()` for ...". A sentence that
    names the function ("get_card_map reads the cards") calls nothing, and a plan that holds the definition itself is where the code was written from."""
    text, code = text_and_code(file_path)
    word = re.compile(r"\b{}\b".format(re.escape(name)))
    lines = [line for line in text.split("\n") if name in line and word.search(line)]
    if any(DEFINES_PATTERN.match(line) and word.match(line, DEFINES_PATTERN.match(line).end()) for line in lines):
        return False
    return word.search(code) is not None or any(
        (found := OFFERS_PATTERN.search(line)) is not None and word.search(line, found.end())
        or re.search(r"(?i:\b(?:use|call|run|invoke)\b)[^.]{{0,60}}`(?:[\w./]+\.)?{}\b".format(re.escape(name)), line) for line in lines)


@functools.lru_cache(maxsize=2)   # all names of one file are asked in a row, and a change log has a megabyte
def text_and_code(file_path):
    text = read_text(file_path) or ""
    return text, "\n".join(block.group() for block in CODE_BLOCK_PATTERN.finditer(text))


def refer_to_copies(findings):
    """A part of submit() stands again in active_job_for(), and another line tells that nobody uses active_job_for(): two answers to one question
    when they stand apart, so each names the other. A copy whose whole side is unused is gone by now (remove_copies_of_unused)."""
    unused = {(finding[1], finding[2]): finding for finding in findings.findings if finding[3] == "UNUSED_NEW_CODE"}
    said = {}
    for finding in findings.findings:
        sides = finding.copied[3] if finding.copied and len(finding.copied) > 4 else ()
        if len(set(sides)) < 2:             # a function that repeats itself
            continue
        for number, (file, line, name) in enumerate(sides):
            other = unused.get((file, line))
            if other is not None and id(finding) not in said:
                if "unused" not in finding[5]:      # the advice names it already
                    ask = "Answer first whether anybody uses" if other.sub_rule.endswith("-hint") else "Join nothing with a side nobody uses:"
                    said[id(finding)] = "{} {} {} ({}:{}).".format(finding[4], ask, name, file, line)
                there = "{}:{}".format(finding[1], finding[2]) if number else "{}:{}".format(*sides[1][:2])
                said.setdefault(id(other), "{} Its code stands at {} too.".format(other[4], there))
    findings.findings = [finding.replaced(message=said[id(finding)]) if id(finding) in said else finding for finding in findings.findings]


def join_unused_hints(findings, is_whole, command):
    """Functions and methods nobody calls while a caller outside is possible: on a branch one line, some wait for the next change and only the
    author knows which; in a review of the whole project one line for each top folder. command: how to list them one by one."""
    waiting = sorted((finding for finding in findings.findings if finding_rule_id(finding) in WAITING_HINTS), key=lambda finding: (finding[1], finding[2]))
    groups = collections.defaultdict(list)
    for finding in waiting:
        groups[finding[1].partition("/")[0] if is_whole and "/" in finding[1] else ""].append(finding)
    use = "used" if is_whole else "used yet"
    said, gone = {}, set()
    for folder, (first, *others) in groups.items():
        text = first[4].replace(" is not used anywhere in the repository (git grep)", " is not {} (git grep)".format(use))
        hint = first[5] if is_whole else "delete it if no later change needs it"
        if others:
            names = ["{} ({}:{})".format(NEW_NAME_PATTERN.match(finding[4]).group(1), finding[1], finding[2]) for finding in (first, *others)]
            text = "{} new functions and methods{} are not {} (git grep), a caller outside is possible: {}{}.".format(
                len(names), " of {}/".format(folder) if folder else "", use, ", ".join(names[:WAITING_IN_LINE]),
                " and {} more".format(len(names) - WAITING_IN_LINE) if len(names) > WAITING_IN_LINE else "")
            hint = "delete those {}; each with its reason: {}".format("nothing outside the code calls" if is_whole else "no later change needs", command)
        said[id(first)] = Finding((*first[:4], text, hint), first.sub_rule, first.strength)
        gone.update(map(id, others))
    findings.findings = [said.get(id(finding), finding) for finding in findings.findings if id(finding) not in gone]


def check_unused_new_code(unused_candidates, findings, notes, told=None):
    """New definitions whose name is in no other place of the repository (git grep, one pattern per batch of names).
    Test support code is not reported: an unused helper there is dead test code, not dead product code (labels:
    8 noise of 9; the corpus has 39 such findings). Its definitions still count, so a product function
    whose only twin is a new jest mock in __mocks__/ is still reported. told: a set that takes the files with a finding."""
    unused_candidates = [candidate for candidate in unused_candidates
                         if not is_exempt_from_unused(candidate[0], candidate[2])
                         and not is_lint_rule_fixture(candidate[0])   # .semgrep/authz.py: # ruleid: lines, never run
                         and not DEMO_PROJECT_PATTERN.match(candidate[0]) and not is_copied_module(candidate[0])
                         and not is_vendored_package(candidate[0])]
    members, unused_candidates = [[candidate for candidate in unused_candidates if (candidate[3] == "member") is is_member] for is_member in (True, False)]
    if not unused_candidates and not members:
        return
    companions = {(file_path, name): unused_companion_names(file_path, name)
                  for file_path, _, name, _ in unused_candidates}
    names = sorted({name for _, _, name, _ in unused_candidates + members}
                   | {other for others in companions.values() for other in others})
    uses_by_file = {}   # file -> its matched names: the same file from both greps counts once
    for start in range(0, len(names), UNUSED_NAMES_PER_GREP):
        batch = names[start:start + UNUSED_NAMES_PER_GREP]
        pattern = "({})".format("|".join(re.sub(r"([.\[\]()*+?{}|^$\\])", r"\\\1", name) for name in batch))
        for scope in searched_scopes():
            exit_code, output, error_output = run_process(
                ["git", "-c", "core.quotepath=off", "grep"] + scope + ["-I", "-w", "-o", "--no-color", "-E", "-e",
                                                                      pattern])
            if exit_code not in (0, 1):
                notes.append("unused new code was not checked: git grep failed ({} names): {}".format(
                    len(names), unused_grep_failure(error_output)))
                return
            batch_uses = collections.defaultdict(list)
            for line in output.splitlines():
                file_name, _, name = line.rpartition(":")
                batch_uses[file_name].append(name)
            for file_name, found in batch_uses.items():
                if is_excluded(file_name):   # a copy there is written and called for itself
                    found = [name for name in found if not defines(file_name, name)]
                elif PROSE_FILE_PATTERN.search(file_name) and not PROMPT_PATH_PATTERN.search(file_name):
                    found = [name for name in found if is_offered_by_text(file_name, name)]
                uses_by_file.setdefault((start, file_name), found)
    seen = {(file_name, name) for (_, file_name), found in uses_by_file.items() for name in found}
    for file_path in sorted({candidate[0] for candidate in unused_candidates + members if (candidate[0], candidate[2]) not in seen}):
        text = read_text(file_path) or ""   # a zero byte in the file: git grep passes over it as a binary one
        if "\0" in text:
            uses_by_file["", file_path] = [word for word in WHOLE_WORD_PATTERN.findall(text) if word in names]
    use_counts = collections.Counter(name for found in uses_by_file.values() for name in found)
    definition_counts = collections.Counter(name for _, _, name, _ in unused_candidates)
    file_counts = collections.Counter(name for found in uses_by_file.values() for name in set(found))
    for file_path, line_number, name, _ in unused_candidates:
        if use_counts[name] > 1 and definition_counts[name] == file_counts[name] == 1:   # named in its own file only
            use_counts[name] -= mentions_in_itself(file_path, line_number, name)
    report_members([member for member in members if not TEST_SUPPORT_PATH_PATTERN.search(member[0]) and (
        use_counts[member[2]] == 1 or file_counts[member[2]] == 1 and use_counts[member[2]] - mentions_in_itself(*member[:3]) == 1)], findings, told)
    unused = [(file_path, line_number, name, kind) for file_path, line_number, name, kind in unused_candidates
              if use_counts[name] <= definition_counts[name] and not any(
                  use_counts[other] > max(1, definition_counts[other]) for other in companions[(file_path, name)])
              and not TEST_SUPPORT_PATH_PATTERN.search(file_path)]   # tests/e2e/helpers.ts: dead test code
    in_texts = {name for file_name, name in seen if not file_name.endswith(".py")}   # a guide that shows how to call it, a template
    others = meant_by_nobody([candidate for candidate in unused_candidates if candidate[0].endswith(".py") and candidate[2] not in in_texts
                              and use_counts[candidate[2]] > definition_counts[candidate[2]] and not TEST_SUPPORT_PATH_PATTERN.search(candidate[0])])
    unused += [candidate for candidate in unused_candidates if candidate[:3] in others]
    called_from_outside = methods_called_from_outside(unused)
    unused = [found for found in unused if found[0].endswith(".py") or not KEPT_ON_PURPOSE_PATTERN.search(found[0]) and not is_text_of_template(found[0], found[2]) and not is_read_by_place(found[0])]
    script_doubts = {found[:3]: export_doubt(*found[:3]) for found in unused if not found[0].endswith(".py")}
    catalogues, members = crowds([found for found, doubt in script_doubts.items() if not doubt])   # not the parts of a copied component set
    if told is not None:
        told.update(found[0] for found in unused)
    for (file_path, line_number), words in catalogues.items():
        findings.add(CHECK, file_path, line_number, "UNUSED_NEW_CODE", "{} (git grep); this is the first.".format(words),
                     "decide about them together: delete those nobody needs, or keep them as a set on purpose", sub_rule="unused-script-catalogue")
    for file_path, line_number, name, kind in unused:
        if (file_path, line_number) in members or kind == "method" and (file_path, line_number) in called_from_outside:
            continue
        if file_path.endswith(".py") and (
                kind == "class" and is_loaded_by_base(file_path, line_number, name)
                or kind == "function" and is_called_by_platform(file_path, name)
                or kind == "method" and is_offered_to_others(file_path, line_number, name)):
            continue
        is_script = not file_path.endswith(".py")
        doubt = script_doubts[file_path, line_number, name] if is_script else open_doubt(file_path, line_number, name, kind) if kind != "task" else ""
        if not is_script and doubt in QUIET_DOUBTS:
            continue
        if (file_path, line_number, name) in others:
            form, places, advice = others[file_path, line_number, name]
            if is_worth_telling(form, file_path, name, doubt):
                findings.add(CHECK, file_path, line_number, "UNUSED_NEW_CODE",
                             "new {} {} is used nowhere, {}{}.".format(kind, name, places, "; not proven dead: " + doubt if doubt else ""),
                             "check that nothing outside the code calls it, then delete it" if doubt else advice, sub_rule=sub_rule_of("UNUSED_NEW_CODE", form + ("-hint" if doubt else "")))
            continue
        findings.add(CHECK, file_path, line_number, "UNUSED_NEW_CODE",
                     "new {} {} is not used anywhere in the repository (git grep){}.".format(
                         kind, name, "; not proven dead: " + doubt if doubt else ""),
                     "check that nothing outside the code calls it, then delete it" if doubt else
                     "delete it, or call it where the task needs it" if kind != "task" else
                     "delete it, or call it with .delay() or add it to the schedule where the task needs it",
                     sub_rule=sub_rule_of("UNUSED_NEW_CODE", ("script" if is_script else kind) + ("-hint" if doubt else "")))
