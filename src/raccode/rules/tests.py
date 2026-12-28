"""Tests: skipped and empty ones, endpoints without a test of a denied access or of the query count."""
import builtins
import collections
import functools
import os
import re
from pathlib import Path

from raccode.core import (
    DOUBTED, KEPT_TO_USERS, BLOCKING, CHECK, COMMENT_LINE_STARTS, IMPORT_LINE_STARTS, SETTING_BLOCK, SETTING_OFF, grep_python_files,
    is_allowed_at, is_excluded, is_python_code_file, is_test_file, list_repository_code_files, read_base_version, read_check_mode, read_text, run_git, run_process,
    source_lines_of, sub_rule_of, allow_command,
)
from raccode.syntax import (
    NESTED_SCOPE_NODES, ast, attribute_chain, build_parent_map, called_name, class_base_names, is_literal_text, is_true_constant,
    keyword_value, node_line_range, node_source, own_nodes, parameter_names, parse_python, walk_same_scope,
)
from raccode.rules.skips import lines_skipped_for_good
from raccode.shared import project_model
from raccode.test_people import ROW_NOT_FOUND, asks_for_row_of_another
from raccode.js import script_name_origin
from raccode.shapes import QUERY_MANAGERS
from raccode.index import (
    LIST_VIEW_BASES, OWNER_FIELD_NAMES, meta_field_names, parsed_repository_file, serializer_meta_model,
    serves_request_user,
)
from raccode.facts import (
    MANAGER_CALL_CHAIN_LENGTH, MAXIMUM_LISTED_CALLERS, OBJECT_SHORTCUT_NAME, ROUTE_DECORATOR_METHODS,
    VIEW_DECORATOR_NAMES, VIEW_REQUEST_PARAMETER, chain_keywords, docstring_line_numbers, expect_name_uses,
    is_view_class, module_file_near, name_uses, nearest_definitions, queried_model,
)
from raccode.clones.test_copies import Project, find_test_copies
from raccode.endpoint_tests import (
    hands_out_private_row, names_endpoint, route_marks, routed_view, test_doubts, tests_naming,
)
from raccode.endpoints import (
    NOT_OBJECT_PARAMETERS, STANDARD_HANDLER_VERBS, class_reaches_object, injected_parameter_names,
    is_server_callback_view, mentions_current_user, permission_names, reaches_object,
)

TEST_LANGUAGE_BY_SUFFIX = {".py": "python"}   # any other test file is JavaScript/TypeScript
TEST_SKIPPED_MESSAGE = "the test is skipped or expected to fail: it checks nothing."
TEST_SKIP_FIX_HINT = ("make the test pass or delete it with the behaviour it checked; a real reason "
                      "(platform, optional dependency): {}")
TEST_SKIP_PATTERNS_BY_LANGUAGE = {
    "python": [
        (re.compile(r"\bmark\.(skip|skipif|xfail)\b|\bpytest\.(skip|xfail)\(|\braise\s+(unittest\.)?SkipTest\b|\.skipTest\("
                    r"|@([\w.]+\.)?(skip|skipIf|skipUnless|expectedFailure|skipIfDBFeature|skipUnlessDBFeature)\b"),
         TEST_SKIPPED_MESSAGE, TEST_SKIP_FIX_HINT),
    ],
    "javascript": [
        (re.compile(r"\b(it|test|describe)(\.concurrent)?\.(skip|skipIf|runIf|fixme)\b|(?<![.\w$])x(it|test|describe)\("),
         TEST_SKIPPED_MESSAGE, TEST_SKIP_FIX_HINT),
        (re.compile(r"\b(it|test|describe)(\.concurrent)?\.only\b|(?<![.\w$])f(it|describe)\((?!\s*\))"),
         ".only (fit, fdescribe) runs these tests alone: the other tests of the file are skipped.",
         "remove .only; write it and describe instead of fit and fdescribe"),
    ],
}
# it.skipIf(process.platform === 'win32')(...), test.runIf(process.env.CI)(...): the condition is the environment
SCRIPT_ENVIRONMENT_SKIP_PATTERN = re.compile(
    r"\b(?:it|test|describe)(?:\.concurrent)?\.(?:skipIf|runIf)\s*\(\s*!?\s*\(?\s*"
    r"(?:process\.(?:platform|env|arch|versions?)\b|os\.(?:platform|type|arch)\(\)|is(?:Windows|Win32|Mac|MacOS|Linux|CI)\b)")
# Playwright conditional skip, the condition first, maybe on the next line: test.skip(\n process.env.X !== 'true',
# 'reason'), test.fixme(browserName === 'webkit', ...), test.describe.skip(({ isMobile }) => isMobile)
SCRIPT_CONDITIONAL_SKIP_PATTERN = re.compile(
    r"\b(?:it|test|describe)(?:\.describe)?\.(?:skip|fixme)\s*\(\s*!?\s*\(?\s*(?:\(\s*\{[^}]*\}\s*\)\s*=>\s*)?!?\s*"
    r"(?:process\.(?:platform|env|arch|versions?)\b|os\.(?:platform|type|arch)\(\)|is(?:Windows|Win32|Mac|MacOS|Linux|CI)\b"
    r"|browserName\b|isMobile\b|channel\b|testInfo\.project\b|test\.info\(\)\.project\b)")
# it.runIf(entry.toggle)(...), it.skipIf(!hasGpu)(...): any condition that is not the literal true or false
SCRIPT_ANY_CONDITION_SKIP_PATTERN = re.compile(r"\b(?:it|test|describe)(?:\.concurrent)?\.(?:skipIf|runIf)\s*\(\s*(?!true\b|false\b|\))")
# const maybe = tableAvailable ? describe : describe.skip; const itIf = flag ? it.skip : it
SCRIPT_TERNARY_SKIP_PATTERN = re.compile(
    r"\?\s*(?:it|test|describe)(?:\.concurrent)?\s*:\s*(?:it|test|describe)(?:\.concurrent)?\.skip\b"
    r"|\?\s*(?:it|test|describe)(?:\.concurrent)?\.skip\s*:\s*(?:it|test|describe)\b")
# Playwright test.skip(condition, 'reason') with any condition: the first argument is not a title, not empty, not true
SCRIPT_ANY_CONDITION_FIRST_ARGUMENT_PATTERN = re.compile(
    r"\b(?:it|test|describe)(?:\.describe)?\.(?:skip|fixme)\s*\(\s*(?![\s'\"`)]|true\b|async\b|function\b|\(\s*\)\s*=>)")
# const connection = process.env.TEST_DATABASE_URL; then test.skipIf(!connection)(...), describe.runIf(connection)(...)
SCRIPT_ENVIRONMENT_NAME_PATTERN = re.compile(r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*process\.env\b")
SCRIPT_SKIP_CONDITION_NAME_PATTERN = re.compile(
    r"\b(?:it|test|describe)(?:\.concurrent)?\.(?:skipIf|runIf)\s*\(\s*!?\s*([A-Za-z_$][\w$]*)\s*\)")

URL_ROUTE_PATTERN = re.compile(r"^\s*(re_path|path|url)\(|\.register\(")
URLS_FILE_PATTERN = re.compile(r"(^|/)urls(/[^/]+)?\.py$")
# {'error': 'User does not have permission to view this model'} before assignRole(...): the role decides
DENIAL_TEST_PATTERN = re.compile(r"\b40[34]\b|HTTP_40[34]|PermissionDenied|forbidden|not_found|NotFound"
                                 r"|not have permission|permission denied", re.IGNORECASE)

OTHER_USER_PATTERN = re.compile(r"(?i)other|another|foreign(?!_?key)|stranger|intruder|second_?user|user_?2|alien|someone_else"
                                r"|not_owner|non_owner|чуж|permission|perms=|forbidden|denied|not_allowed|cannot|no_access")
REFUSED_WRITE_PATTERN = re.compile(r"\b400\b|HTTP_400")
# The name of the test says it: denies_a_non_author, without_permission, excludes_foreign_issue. Such a test may compare rows and no status.
NAMED_REFUSAL_PATTERN = re.compile(r"(?i)den(?:y|ie[sd]|ial)|forbid|unauthori[sz]ed|foreign(?!_?key)|victim|stranger|intruder|leaks?_(?:to|across|other)|isolat|visibility|invisible"
                                   r"|without_(?:\w+_)?(?:permission|access|right|role)|non_?(?:owner|author|member|admin|staff|participant)"
                                   r"|only_(?:sees?|gets?|lists?)_own|sees?_only_(?:own|their)|requires?_(?:\w+_)?(?:permission|access|right|role)"
                                   r"|cross_(?:tenant|user|org\w*|project|workspace|team|space)|not_(?:owner|author|member)"
                                   r"|(?:other|another|different)_(?:user|member|team|tenant|org\w*|account|owner|customer|person|project|workspace|space)")
NOTHING_WRITTEN_PATTERN = re.compile(r"not\s+[\w.()\[\]'\"=, ]*\.exists\(\)|\.count\(\)\s*==\s*0|assertFalse\([^)]*exists")
GENERIC_ROUTE_WORDS = {"api", "view", "views", "page", "list", "detail", "get", "set", "new", "int", "str", "pk", "id",
                       "slug", "uuid", "path", "v1", "v2", "the", "for", "and", "all"}
ROUTE_WORD_MINIMUM = 4


def route_words(text):
    """Stems of the words of a url or a name: MoodEntry -> mood, entr (matches /entries/)."""
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", text).lower()
    return [word[:-1] if len(word) > ROUTE_WORD_MINIMUM else word for word in re.split(r"[^a-z0-9]+", text)
            if len(word) >= ROUTE_WORD_MINIMUM and word not in GENERIC_ROUTE_WORDS]


@functools.lru_cache(maxsize=None)
def urls_files():
    return [path for path in list_repository_code_files() if URLS_FILE_PATTERN.search(path)]


def view_function_route(function_name, view_file=""):
    """Literal path of the urls.py route that calls this view function, or ''. The urls.py next to the view comes
    first: every integration of healthchecks routes its own views.add."""
    view_folder = os.path.dirname(view_file)
    for urls_file in sorted(urls_files(), key=lambda path: os.path.dirname(path) != view_folder):
        for line in source_lines_of(read_text(urls_file)):
            if re.search(r"\b{}\b".format(re.escape(function_name)), line) and URL_ROUTE_PATTERN.search(line):
                match = re.search(r"['\"]([^'\"]*)['\"]", line)
                return match.group(1) if match else ""
    return ""


VIEWS_FILE_PATTERN = re.compile(r"(^|/)views?(/[^/]+)?\.py$|(^|/)views/")


def last_route_word(route):
    """The most specific word of a url: recipes/<int:pk>/share/ -> ['shar']."""
    words = route_words(re.sub(r"<[^>]*>|\(\?P<[^>]*>[^)]*\)", "", route))
    return [("/", words[-1])] if words else []


def path_words(names):
    return [("/", name) for name in names]


# Slack Bolt passes ack, the callback that acknowledges the event, to every listener: @app.action(...) def f(ack, ...)
BOLT_ACK_NAMES = {"ack"}
BOLT_ACK_TYPES = {"Ack", "AsyncAck"}


def is_used_elsewhere(name, file_path):
    """The function name is used outside its own file (urls.py, a router, an import): a views function nothing
    names is a helper no route serves (central_open_procdump)."""
    return any(path != file_path for path, _, _ in name_uses(name)) or sum(
        1 for path, _, _ in name_uses(name) if path == file_path) > 1


def is_bolt_listener(function_node):
    """A Slack Bolt listener (@app.action, @app.view, @app.command): its first parameter is ack (or typed Ack). Slack
    calls it with a signed event, it is no url a user calls with an object id."""
    arguments = function_node.args.posonlyargs + function_node.args.args + function_node.args.kwonlyargs
    return any(argument.arg in BOLT_ACK_NAMES or argument.annotation is not None
               and attribute_chain(argument.annotation)[-1:] in ([name] for name in BOLT_ACK_TYPES)
               for argument in arguments)


def has_object_parameter(function_node):
    """A handler that gets an object id from the url: a parameter besides self, request, *args and **kwargs
    (and besides what the framework injects)."""
    injected = injected_parameter_names(function_node) | flag_parameter_names(function_node)
    return any(name not in NOT_OBJECT_PARAMETERS and name not in injected for name in
               [argument.arg for argument in function_node.args.posonlyargs + function_node.args.args
                + function_node.args.kwonlyargs])


def flag_parameter_names(function_node):
    """Parameters that are a flag, not an id: force: bool, force: Optional[bool] = False, dry_run=True."""
    arguments = function_node.args
    positional = arguments.posonlyargs + arguments.args
    defaults = [None] * (len(positional) - len(arguments.defaults)) + list(arguments.defaults) \
        + list(arguments.kw_defaults)
    names = set()
    for argument, default in zip(positional + arguments.kwonlyargs, defaults):
        annotation_names = {item.id for item in ast.walk(argument.annotation) if isinstance(item, ast.Name)} \
            if argument.annotation is not None else set()
        if annotation_names and annotation_names <= {"bool", "Optional"} or isinstance(default, ast.Constant) \
                and isinstance(default.value, bool):
            names.add(argument.arg)
    return names


MIXIN_VERBS = {"DestroyModelMixin": "delete", "UpdateModelMixin": "patch", "RetrieveModelMixin": "get",
               "CreateModelMixin": "post"}


def included_mixins(base_names):
    """Base names with the DRF mixins they include: ModelViewSet has all, RetrieveUpdateAPIView has two."""
    names = set(base_names)
    for name in base_names:
        for mixin in MIXIN_VERBS:
            if name == "ModelViewSet" or mixin.replace("ModelMixin", "") in name and not name.endswith("Mixin") \
                    or name == "ReadOnlyModelViewSet" and mixin == "RetrieveModelMixin":
                names.add(mixin)
    return names


def base_definitions(base_commit, file_path):
    """Names of view classes (with their base names and methods) and module functions in the base version."""
    base_text = read_base_version(base_commit, file_path) if base_commit else None
    base_tree = parse_python(base_text) if base_text else None
    classes, functions = {}, set()
    for node in base_tree.body if base_tree is not None else []:
        if isinstance(node, ast.ClassDef):
            classes[node.name] = (set(class_base_names(node)), {statement.name for statement in node.body if isinstance(
                statement, (ast.FunctionDef, ast.AsyncFunctionDef))})
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions.add(node.name)
    return classes, functions, base_text or ""


CLIENT_DATA_PATTERN = re.compile(r"request\.(data|POST|query_params|GET|body)|\(data=")


GLOBAL_DJANGO_MODELS = {"Permission", "ContentType", "Site"}   # django.contrib rows shared by every user


def global_django_model(call_node):
    """Permission of Permission.objects.all(): a model of django.contrib that belongs to no user."""
    chain = attribute_chain(call_node)
    return chain[0] if len(chain) >= 3 and chain[1] == "objects" and chain[0] in GLOBAL_DJANGO_MODELS else ""


def named_model(node, repository_index):
    """The model a node reads: Model.objects.f(), Model.active.f() (a manager of its own), model = Model or
    queryset = Model.objects.all() in the body of a view class; empty for other nodes."""
    if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id in CLASS_MODEL_ATTRIBUTES
                                            for target in node.targets) and isinstance(node.value, ast.Name):
        return repository_index.model_for(node.value.id) or ""
    if not isinstance(node, ast.Call):
        return ""
    chain = attribute_chain(node)
    if len(chain) >= MANAGER_CALL_CHAIN_LENGTH and repository_index.model_for(chain[0]) \
            and chain[1][:1].islower() and chain[1] not in QUERY_MANAGERS:
        return repository_index.model_for(chain[0])   # ConditionalOffer.active.filter(...): a manager the model names itself
    return queried_model(node, repository_index) or global_django_model(node)


CLASS_MODEL_ATTRIBUTES = {"model", "queryset"}


def has_no_owner(nodes, repository_index):
    """The code reaches only models that belong to no user (Raffle, Promotion): another user sees the same rows."""
    if repository_index is None:
        return False
    models = {named_model(node, repository_index) for root in nodes for node in ast.walk(root)} - {""}
    return bool(models) and not any(repository_index.is_owned(model) for model in models)   # no link to anyone


def is_base_view_class(class_name):
    """Other classes of the repository inherit the view and no route serves it (no Name.as_view, no urls file)."""
    uses = name_uses(class_name)
    inherited = any(re.match(r"\s*class\s+\w+\(.*\b{}\b".format(re.escape(class_name)), text) for _, _, text in uses)
    routed = any(URLS_FILE_PATTERN.search(file_path) or re.search(r"\b{}\.as_view\(".format(re.escape(class_name)), text)
                 for file_path, _, text in uses)
    return inherited and not routed


def gets_own_object(class_node):
    """get_object reads the object only by the user who calls it: UserProductTour.objects.filter(user=self.request.user,
    name=name).first(), get_object_or_404(Profile, user=request.user): the user's own row, nobody else's to refuse."""
    for statement in class_node.body:
        if not (isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and statement.name == "get_object"):
            continue
        lookups = [node for node in own_nodes(statement) if isinstance(node, ast.Call) and (
            called_name(node) == OBJECT_SHORTCUT_NAME or len(attribute_chain(node)) >= MANAGER_CALL_CHAIN_LENGTH
            and attribute_chain(node)[1] in QUERY_MANAGERS)]
        return bool(lookups) and all(any(keyword.arg and keyword.arg.split("__")[0].startswith(OWNER_FIELD_NAMES)
                                         and mentions_current_user(keyword.value) for keyword in chain_keywords(node))
                                     for node in lookups)
    return False


def is_open_to_anonymous(class_node):
    """permission_classes = () or (AllowAny,) in the class body (also with an annotation): nobody has to sign in, so
    there is no other signed-in user to refuse (obtain a token, verify an email, reset a password)."""
    for statement in class_node.body:
        targets = statement.targets if isinstance(statement, ast.Assign) else [getattr(statement, "target", None)]
        value = getattr(statement, "value", None)
        if any(isinstance(target, ast.Name) and target.id == "permission_classes" for target in targets) \
                and isinstance(value, (ast.List, ast.Tuple)):
            return all(attribute_chain(item)[-1:] == ["AllowAny"] for item in value.elts)
    return False


def is_view_decorator(decorator):
    """@router.get("/x"), @app.route(...), @login_required, @require_POST, @api_view: a decorator of a view; @cached,
    @lru_cache or @retry on a helper that takes request is not."""
    if isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute) \
            and decorator.func.attr in ROUTE_DECORATOR_METHODS:
        return True
    return any(re.search(r"login_required|permission|^require_|csrf|api_view|^action$|route|endpoint", name)
               for name in attribute_chain(decorator))


def new_endpoints(file_path, changed_lines, base_commit=None, repository_index=None):
    """(line, url words, HTTP verb or '') of endpoints the branch adds that reach an object of a user: view classes,
    viewset actions with an object (detail=True or an id parameter), standard handlers (destroy, update, retrieve,
    create, get or post with an id ...), view functions with an id parameter, URL routes. A url word is
    ('/', word): a segment of the path, or ('', word): a word of the class name."""
    base_classes, base_functions, base_text = base_definitions(base_commit, file_path)
    base_lines = {line.strip() for line in base_text.splitlines()}
    if URLS_FILE_PATTERN.search(file_path):
        source_lines = source_lines_of(read_text(file_path))
        urls_tree = parsed_repository_file(file_path)
        framework_names = django_imported_names(urls_tree) if urls_tree is not None else set()
        endpoints = []
        for line_number in sorted(changed_lines):
            line = source_lines[line_number - 1] if line_number <= len(source_lines) else ""
            if URL_ROUTE_PATTERN.search(line) and line.strip() not in base_lines \
                    and not routes_framework_view(line, framework_names) \
                    and "".join(line.split()) not in "".join(base_text.split()) \
                    and ("register(" in line or "<" in line or "(?P" in line):   # a route with an object id
                match = re.search(r"['\"]([^'\"]*)['\"]", source_lines[line_number - 1])
                endpoints.append((line_number, last_route_word(match.group(1)) if match else [], ""))
        return endpoints
    syntax_tree = parsed_repository_file(file_path)
    if syntax_tree is None:
        return []
    endpoints = []
    module_functions = {node.name: node for node in syntax_tree.body
                        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    for node in syntax_tree.body:
        if isinstance(node, ast.ClassDef) and is_view_class(node) and (
                serves_request_user(node) or gets_own_object(node) or is_open_to_anonymous(node)
                or not class_reaches_object(node, repository_index, syntax_tree)):
            continue   # /me/ (get_object returns request.user) or a constant answer: nobody else's object
        if isinstance(node, ast.ClassDef) and is_view_class(node) and is_base_view_class(node.name):
            continue   # AsyncFormView: the subclasses are the endpoints, each with its own finding
        if isinstance(node, ast.ClassDef) and is_view_class(node) and is_signed_webhook_class(node):
            continue   # GitHubWebhookView: another server posts to it and signs the body, no user to refuse
        if isinstance(node, ast.ClassDef) and is_view_class(node):
            class_words = [("", word) for word in route_words(re.sub(r"(View|ViewSet|APIView)$", "", node.name))]
            base_class = base_classes.get(node.name)
            if base_class is None and node.lineno in changed_lines:
                bases = set(class_base_names(node))
                mixins = included_mixins(bases) & set(MIXIN_VERBS)
                if mixins:   # one endpoint for each method that reaches an object: retrieve, update, destroy, create
                    endpoints.extend((node.lineno, [], verb) for verb in sorted({MIXIN_VERBS[mixin] for mixin in mixins}))
                elif not any(name.endswith("ViewSet") for name in bases):
                    endpoints.append((node.lineno, class_words, ""))   # APIView, View: its own get/post below
            elif base_class is not None and node.lineno in changed_lines:
                for mixin in sorted(set(class_base_names(node)) - included_mixins(base_class[0])):
                    if mixin in MIXIN_VERBS and MIXIN_VERBS[mixin] != "get":
                        endpoints.append((node.lineno, [], MIXIN_VERBS[mixin]))
            class_without_owner = has_no_owner([node], repository_index)
            if class_without_owner:   # the class itself (one endpoint per mixin): its rows belong to no user
                endpoints = [endpoint for endpoint in endpoints if endpoint[0] != node.lineno]
            for statement in node.body:
                if not (isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and statement.lineno in changed_lines):
                    continue
                if base_class is not None and statement.name in base_class[1]:
                    continue
                if has_no_owner([statement], repository_index) or class_without_owner and not has_no_owner(
                        [statement], repository_index) and not any(isinstance(item, ast.Call) and queried_model(
                            item, repository_index) for item in ast.walk(statement)):
                    continue   # reaches only rows of no user
                action = next((decorator for decorator in statement.decorator_list
                               if VIEW_DECORATOR_NAMES.intersection(attribute_chain(decorator))), None)
                if action is not None:
                    detail = keyword_value(action, "detail") if isinstance(action, ast.Call) else None
                    methods = keyword_value(action, "methods") if isinstance(action, ast.Call) else None
                    reads_only = methods is None or all(is_literal_text(item) and item.value.lower() == "get"
                                                        for item in getattr(methods, "elts", [None]))
                    if not is_true_constant(detail) and not has_object_parameter(statement) and (
                            reads_only or not CLIENT_DATA_PATTERN.search(node_source(statement))):
                        continue   # the user's own rows, no id from the client: no object of another user to reach
                    url_path = keyword_value(action, "url_path") if isinstance(action, ast.Call) else None
                    name = (url_path.value if is_literal_text(url_path) else statement.name).lower()
                    endpoints.append((statement.lineno, path_words({name, name.replace("_", "-")}), ""))
                elif statement.name in STANDARD_HANDLER_VERBS and statement.name != "list" and (
                        statement.name not in ("get", "post") or has_object_parameter(statement)):
                    endpoints.append((statement.lineno, [], STANDARD_HANDLER_VERBS[statement.name]))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.lineno in changed_lines \
                and node.name not in base_functions and not has_no_owner([node], repository_index) and (
                parameter_names(node)[:1] == [VIEW_REQUEST_PARAMETER] and (VIEWS_FILE_PATTERN.search(file_path)
                                                                          or any(map(is_view_decorator, node.decorator_list)))
                or any(VIEW_DECORATOR_NAMES.intersection(attribute_chain(decorator)) for decorator in node.decorator_list)) \
                and not is_bolt_listener(node) and not is_server_callback_view(node) \
                and has_object_parameter(node) and reaches_object(node, module_functions, repository_index) and (
                    VIEW_DECORATOR_NAMES.intersection(name for decorator in node.decorator_list
                                                      for name in attribute_chain(decorator))
                    or any(map(is_view_decorator, node.decorator_list)) or is_used_elsewhere(node.name, file_path)):
            route = view_function_route(node.name, file_path)
            endpoints.append((node.lineno, last_route_word(route) if route else path_words(route_words(node.name)), ""))
    return endpoints


def is_signed_webhook_class(class_node):
    """A view class named for a webhook whose code checks a signature of the body (hmac, a signature header): the
    caller is a server that holds the secret, not a user of the site."""
    source = node_source(class_node)
    return bool(re.search(r"(?i)webhook", class_node.name)) and bool(
        re.search(r"(?i)hmac|signature|verify_\w*sign", source))


def django_imported_names(syntax_tree):
    """Names a urls module imports from Django itself (from django.contrib.sitemaps import views, from
    django.views.static import serve): views of the framework, they serve no object of a user."""
    names = set()
    for node in syntax_tree.body:
        if isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] == "django":
            names.update(alias.asname or alias.name for alias in node.names)
    return names


def routes_framework_view(line, framework_names):
    """path('sitemap-<slug:section>.xml', views.sitemap, ...): the view of the route is a name imported from Django."""
    match = re.search(r"['\"][^'\"]*['\"]\s*,\s*([A-Za-z_]\w*)", line)
    return bool(match) and match.group(1) in framework_names and match.group(1) != "include"


def application_name(file_path):
    """Name of the Django application of a code file: the folder that holds views.py, urls.py (support)."""
    parts = file_path.split("/")
    return parts[-2] if len(parts) >= 2 else ""


def denial_tests(changed_lines_by_file, application):
    """(text of the test, text shared by the tests of its file) of tests the branch changed in this application
    where another user is refused: 403/404, or 400 and nothing written."""
    tests = []
    for file_path, changed_lines in changed_lines_by_file.items():
        if not is_test_file(file_path):
            continue
        refused = [(text, shared_text) for first_line, last_line, text, shared_text in refused_tests(file_path)
                   if not changed_lines.isdisjoint(range(first_line, last_line + 1))]
        if refused and (not application or application in file_path or application in read_text(file_path)):
            tests.extend(refused)
    return tests


def refused_tests(file_path):
    """(first line, last line, text of the test, text shared by the tests of the file) of every test of the file where
    another user is refused. The file is read once: each file with endpoints asks for the tests of the whole branch."""
    try:
        file_state = os.stat(file_path)
    except OSError:
        return ()
    return refused_tests_of_version(file_path, file_state.st_mtime_ns, file_state.st_size)


@functools.lru_cache(maxsize=None)
def refused_tests_of_version(file_path, _modified, _size):
    syntax_tree = parsed_repository_file(file_path)
    if syntax_tree is None:
        return ()
    test_nodes = [node for node in ast.walk(syntax_tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                  and node.name.startswith("test")]
    source_lines = source_lines_of(read_text(file_path))
    helpers = {node.name: node for node in ast.walk(syntax_tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
               and node not in test_nodes}
    refused = []
    for node in test_nodes:
        first_line, last_line = node_line_range(node)   # with decorators: @pytest.mark.parametrize('method', ...)
        # self.assert_hidden(url): the status is compared in a helper of the file
        called = {called_name(item) for item in ast.walk(node) if isinstance(item, ast.Call)}
        text = "\n".join(source_lines[first_line - 1:last_line] + [node_source(helpers[name]) for name in sorted(called & set(helpers))])
        if DENIAL_TEST_PATTERN.search(text) or REFUSED_WRITE_PATTERN.search(text) and NOTHING_WRITTEN_PATTERN.search(text) \
                or NAMED_REFUSAL_PATTERN.search(node.name) or ROW_NOT_FOUND.search(text):
            refused.append(([node] + [helpers[name] for name in sorted(called & set(helpers))], first_line, last_line, text))
    if not refused:
        return ()
    shared_values = shared_test_values(syntax_tree, test_nodes)
    owner_logins = {login for node in test_nodes for login in test_logins(node)
                    if not DENIAL_TEST_PATTERN.search(node_source(node))}
    tests = []
    for (node, *used), first_line, last_line, text in refused:
        # logs in as a user none of the passing tests of the file logs in as (bob, while they log in as alice)
        other_login = owner_logins and test_logins(node) and not test_logins(node) & owner_logins
        # or somebody signs in and gets 403: a member with a lower right, who may be the user of a passing test too
        is_told = NAMED_REFUSAL_PATTERN.search(node.name) or OTHER_USER_PATTERN.search(node.name + text) or other_login or test_logins(node) and FORBIDDEN_PATTERN.search(text)
        if is_told and not is_only_row_not_found(node, text) or asks_for_row_of_another(node, used, shared_values):
            parts = [child for item in (node, *used) for child in ast.walk(item)]   # def page_url(row): return f"{ENDPOINT}page/{row.pk}/"
            names = {child.id for child in parts if isinstance(child, ast.Name)} | {
                child.attr for child in parts if isinstance(child, ast.Attribute)} | set(parameter_names(node))
            shared_text = " ".join(value for name, value in shared_values if name in names)
            tests.append((first_line, last_line, text.lower(), shared_text.lower()))
    return tuple(tests)


def is_only_row_not_found(node, text):
    """raises(Order.DoesNotExist) is all that speaks of a refusal: a deleted row and a wrong id end so too."""
    return not (DENIAL_TEST_PATTERN.search(text) or REFUSED_WRITE_PATTERN.search(text) and NOTHING_WRITTEN_PATTERN.search(text) or NAMED_REFUSAL_PATTERN.search(node.name))


LOGIN_CALLS = {"login", "force_login", "force_authenticate"}
FORBIDDEN_PATTERN = re.compile(r"\b403\b|HTTP_403_FORBIDDEN|\bFORBIDDEN\b|assertForbidden")


def test_logins(test_node):
    """Who the test logs in as: the source of the username or user of client.login/force_login/force_authenticate."""
    logins = set()
    for node in ast.walk(test_node):
        if isinstance(node, ast.Call) and called_name(node) in LOGIN_CALLS:
            value = keyword_value(node, "username") or keyword_value(node, "user") or (node.args[0] if node.args else None)
            if value is not None:
                logins.add(node_source(value))
    return logins


def shared_test_values(syntax_tree, test_nodes):
    """(name, value text) of values the tests of a file share: module and class constants, self.x set in setUp or
    a fixture, fixture functions by name."""
    test_ids = {id(node) for node in test_nodes}
    values = []
    pending = [syntax_tree]
    while pending:
        node = pending.pop()
        if id(node) in test_ids:
            continue
        pending.extend(ast.iter_child_nodes(node))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            values.append((node.name, node_source(node)))
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                name = target.id if isinstance(target, ast.Name) else target.attr if isinstance(target, ast.Attribute) else ""
                if name:
                    values.append((name, node_source(node.value)))
    return [(name, value) for name, value in values if not name.startswith("test")]


def class_lines(file_path):
    syntax_tree = parsed_repository_file(file_path)
    return {node.lineno for node in ast.walk(syntax_tree) if isinstance(node, ast.ClassDef)} if syntax_tree else set()


def covers_endpoint(test, words, verb):
    text, shared_text = test
    if verb and not re.search(r"\.{0}\(|['\"]{0}['\"]".format(verb), text):
        return False
    if not words:
        return True
    both = text + " " + shared_text
    if all(prefix == "" for prefix, _ in words):   # every word of the class name, or the name in one piece: /recompute/ does not name a ComputeView
        stems = [re.escape(word) for _, word in words]
        return all(re.search(r"(?<![a-z])" + stem, both) for stem in stems) or len(stems) > 1 and re.search(r"[a-z0-9]*".join(stems), both) is not None
    # a word of a url segment: /share, hc-add-apprise, or after _ inside it (/add_apprise/ for the word appris)
    return any(re.search(r"[/\-_]" + re.escape(word), both) for _, word in words)


def existing_tests_of_folder(file_path):
    """{test file: all its lines} of the test files under the folder of a code file (app/tests/test_add.py): a test
    that is already there and calls the endpoint as another user covers it too (a view moved to a new file)."""
    folder = os.path.dirname(file_path)
    if not folder:
        return {}
    # one list for all folders; git reads some characters of a name as a mask
    only = ["--", folder + "/"] if re.search(r"[*?\[\\:]", folder) else []
    listed = [path for path in (run_git(["ls-files", *only]) or "").splitlines() if only or path.startswith(folder + "/")]
    return {path: set(range(1, len(source_lines_of(read_text(path))) + 1)) for path in listed
            if is_test_file(path) and path.endswith(".py") and os.path.isfile(path)}


def new_view_names(changed_lines_by_file):
    """Names of the module classes and functions the branch adds in its Python files outside urls and tests."""
    names = set()
    for file_path, changed_lines in changed_lines_by_file.items():
        if not is_python_code_file(file_path) or is_test_file(file_path) or URLS_FILE_PATTERN.search(file_path):
            continue
        syntax_tree = parsed_repository_file(file_path)
        names.update(node.name for node in (syntax_tree.body if syntax_tree else []) if isinstance(
            node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.lineno in changed_lines)
    return names


ROUTE_NAME_PATTERN = re.compile(r"""\bname\s*=\s*['"]([\w:.-]+)['"]""")


def view_route_names(class_name):
    """Route names of path(..., ClassName.as_view(), name='api-search') lines in the repository."""
    return {match for _, _, text in name_uses(class_name) if class_name + ".as_view(" in text
            for match in ROUTE_NAME_PATTERN.findall(text)}


def route_tested_in_folder(file_path, line_number):
    """A test already in the folder of the view calls its route by name (reverse('api-search')) and is refused: the
    response says the user has no permission until assignRole(...)."""
    source_lines = source_lines_of(read_text(file_path))
    match = re.match(r"\s*class\s+(\w+)", source_lines[line_number - 1]) if line_number <= len(source_lines) else None
    route_names = view_route_names(match.group(1)) if match else set()
    if not route_names:
        return False
    tests = denial_tests(existing_tests_of_folder(file_path), application_name(file_path))
    return any("'{}'".format(name.lower()) in text or '"{}"'.format(name.lower()) in text
               for text, _ in tests for name in route_names)


def shared_lookup_untested(file_path, endpoints, untested):
    """The verbs of a viewset's mixins (line of the class, no words) all reach the object through one get_object and
    get_queryset: a test that another user gets 404 for one of them shows the filter for all. A verb the class does
    not serve (http_method_names without "patch") is no endpoint."""
    syntax_tree = parsed_repository_file(file_path)
    served = {}
    for node in (syntax_tree.body if syntax_tree is not None else []):
        if isinstance(node, ast.ClassDef):
            for statement in node.body:
                if isinstance(statement, ast.Assign) and any(isinstance(target, ast.Name)
                                                             and target.id == "http_method_names"
                                                             for target in statement.targets) \
                        and isinstance(statement.value, (ast.List, ast.Tuple)):
                    served[node.lineno] = {item.value.lower() for item in statement.value.elts if is_literal_text(item)}
    covered_lines = {endpoint[0] for endpoint in endpoints if not endpoint[1] and endpoint[2]
                     and endpoint not in untested and endpoint[2] in served.get(endpoint[0], {endpoint[2]})}
    return [endpoint for endpoint in untested if not (not endpoint[1] and endpoint[2] and (
        endpoint[0] in covered_lines or endpoint[2] not in served.get(endpoint[0], {endpoint[2]})))]


# Code that asks who the user is: request.user (more than whether someone is signed in), current_user, the user model
USER_OWNER_PATTERN = (r"request\.user\b|request\.auth\b|current_user|get_current_user|AUTH_USER_MODEL|get_user_model"
                      r"|ForeignKey\(\s*['\"]?(auth\.)?User\b|authenticated_entity|\bg\.user\b")
USER_SIGNED_IN_ONLY_PATTERN = re.compile(r"request\.user\.is_(?:authenticated|anonymous)\b")


@functools.lru_cache(maxsize=None)
def repository_has_user_owners():
    """Some code outside the tests (and outside comments) asks who the user is: request.user beyond
    is_authenticated, current_user, a ForeignKey to the user model. Without it (a sandbox
    behind one shared password, a run report behind a login switch) the rows belong to nobody."""
    output = grep_python_files(USER_OWNER_PATTERN, "-n")
    for line in output.splitlines():
        path, _, rest = line.partition(":")
        code = rest.partition(":")[2].split("#")[0]
        if is_test_file(path) or not re.search(USER_OWNER_PATTERN, USER_SIGNED_IN_ONLY_PATTERN.sub("", code)):
            continue
        return True
    return False


DENIAL_STATUS_CODES = {401, 403, 404}


@functools.lru_cache(maxsize=None)
def has_parametrized_denial_suite():
    """A test parametrized over the models or views builds each url from the case (reverse(f"{basename}-list")) and
    expects 403 or 404: one suite checks the denial of every endpoint the router registers, a new endpoint is in it."""
    output = run_git(["grep", "-l", "-I", "-E", r"""reverse\(f['"]""", "--", "*.py"]) or ""
    for file_path in output.splitlines():
        if not is_test_file(file_path):
            continue
        syntax_tree = parsed_repository_file(file_path)
        for node in ast.walk(syntax_tree) if syntax_tree is not None else []:
            if not (isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and parametrized_names(node)):
                continue
            builds_url = any(isinstance(item, ast.Call) and called_name(item) == "reverse" and item.args
                             and isinstance(item.args[0], ast.JoinedStr) for item in ast.walk(node))
            expects_denial = any(isinstance(item, ast.Compare) and any(
                isinstance(part, ast.Constant) and part.value in DENIAL_STATUS_CODES
                or isinstance(part, (ast.Name, ast.Attribute)) and re.search(
                    r"FORBIDDEN|NOT_FOUND|UNAUTHORIZED", node_source(part))
                for part in [item.left] + item.comparators) for item in ast.walk(node))
            if builds_url and expects_denial:
                return True
    return False


PROGRAM_FILES = ("pyproject.toml", "setup.py", "setup.cfg", "Pipfile", "requirements.txt", "manage.py")
TEST_NAME_PATTERN = re.compile(r"test", re.IGNORECASE)   # a cheap first look at a path; is_test_file reads some files


def program_folders():
    """Folders that hold a program with its own dependencies: tests of two of them load other code by the same names."""
    listed = (run_git(["ls-files", "--cached", "--others", "--exclude-standard", "--", *PROGRAM_FILES, *("*/" + name for name in PROGRAM_FILES)])
              or "").splitlines()
    return {os.path.dirname(path) for path in listed}


MOST_DATA_FILES = 200
MOST_DATA_BYTES = 5_000_000


def data_in(folder):
    """{(name, bytes)} of the files of a folder of samples; None for a folder without files, one with Python code (what it imports may be of its own) and one too large to compare."""
    listed = (run_git(["ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", ":(literal)" + folder]) or "").split("\0")
    files = [path for path in listed if os.path.isfile(path)]
    if not files or len(files) > MOST_DATA_FILES or any(path.endswith(".py") for path in files) or sum(map(os.path.getsize, files)) > MOST_DATA_BYTES:
        return None
    try:
        return frozenset((path[len(folder):], Path(path).read_bytes()) for path in files)
    except OSError:
        return None


def check_test_copies(changed_lines_by_file, base_commit, findings, notes):
    """DUPLICATE_TEST: a test, a helper or a fixture of the tests that the branch wrote and that the tests of the project
    have already."""
    changed = {path: lines for path, lines in changed_lines_by_file.items() if path.endswith(".py") and is_test_file(path)}
    if not changed:
        return
    folders = program_folders()
    in_folder = collections.defaultdict(set)   # folder -> the names of its Python files
    listed = (run_git(["ls-files", "--cached", "--others", "--exclude-standard", "--", "*.py"]) or "").splitlines()
    for path in listed:
        in_folder[os.path.dirname(path)].add(os.path.basename(path))
    paths = [path for path in listed
             if TEST_NAME_PATTERN.search(path) and os.path.isfile(path) and not is_excluded(path)]
    by_word = collections.defaultdict(set)   # word -> the files that have it

    def root_of(path):
        while path and path not in folders:
            path = os.path.dirname(path)
        return path

    def old_texts():
        gone = (run_git(["diff", "--name-only", "--no-renames", "--diff-filter=D", "-z", base_commit, "--", "*.py"]) or "").split("\0")
        return {path: read_base_version(base_commit, path) for path in (*changed, *filter(TEST_NAME_PATTERN.search, gone))}

    def test_files(words):
        if not by_word:
            for path in paths:
                for word in set(re.findall(r"\w+", read_text(path) or "")):
                    by_word[word].add(path)
        found = set.intersection(*(by_word.get(word, set()) for word in words)) if words else set(paths)
        return [path for path in sorted(found) if path in changed or is_test_file(path)]

    project = Project(lambda path: read_text(path) if os.path.isfile(path) else None, root_of,
                      lambda path: in_folder.get(os.path.dirname(path), set()), data_in)

    def is_allowed(copy):
        rule_id = "DUPLICATE_TEST/" + ("test-repeat" if copy.is_test else "test-helper")
        return is_allowed_at(copy.own.file, copy.own.line, {rule_id}, frozenset(changed_lines_by_file.get(copy.own.file, ())))

    for copy in find_test_copies(project, changed, old_texts, test_files, is_allowed):
        if copy.is_test:
            findings.add(CHECK, copy.own.file, copy.own.line, "DUPLICATE_TEST", copy.message, copy.fix, sub_rule="test-repeat")
        else:
            findings.add(CHECK, copy.own.file, copy.own.line, "DUPLICATE_TEST", copy.message, copy.fix, sub_rule="test-helper")
    if project.left_out:
        notes.append("not checked for repeated tests: {} test files ({} ...), together they are too much to read at once".format(
            len(project.left_out), project.left_out[0]))


def check_denial_tests(changed_lines_by_file, findings, base_commit=None, repository_index=None):
    """NO_DENIAL_TEST: a new endpoint and no test of the repository calls it as another user and expects a denial
    (403, 404, or 400 with nothing written)."""
    if not repository_has_user_owners():
        return   # no code asks who the user is: every caller sees the same rows, nobody's object to refuse
    if not project_model().django.used:
        return   # whose rows a table holds is read from Django models only
    if has_parametrized_denial_suite():
        return   # @parametrize("model", registry.all_models): reverse(f"{name}-detail") as another user -> 404
    new_views = new_view_names(changed_lines_by_file)
    code_files = [path for path in sorted(changed_lines_by_file) if is_python_code_file(path) and not is_test_file(path)]
    trees = filter(None, map(parsed_repository_file, code_files))   # one at a time: all of them are too much memory
    expect_name_uses(node.name for tree in trees for node in tree.body   # is_base_view_class asks for each of them
                     if isinstance(node, ast.ClassDef) and is_view_class(node))
    for file_path in code_files:
        changed_lines = changed_lines_by_file[file_path]
        if repository_index is not None:
            repository_index.current_file = file_path   # model names of this file resolve by its imports (model_for)
        endpoints = new_endpoints(file_path, changed_lines, base_commit, repository_index)
        if URLS_FILE_PATTERN.search(file_path):   # the route of a new view: the view's own finding covers it
            source_lines = source_lines_of(read_text(file_path))
            endpoints = [endpoint for endpoint in endpoints if not new_views.intersection(
                re.findall(r"\w+", source_lines[endpoint[0] - 1]))]
        if not endpoints:
            continue
        tests = denial_tests(changed_lines_by_file, application_name(file_path))
        # tests already in the folder count only by a segment of the endpoint's url (/add_apprise/), not by words
        # of a class name that any older test may hold
        existing_tests = [] if not any(prefix == "/" for _, words, _ in endpoints for prefix, _ in words) else \
            denial_tests(existing_tests_of_folder(file_path), application_name(file_path))
        untested = [(line, words, verb) for line, words, verb in endpoints
                    if not any(covers_endpoint(test, words, verb) for test in tests) and not (
                        any(prefix == "/" for prefix, _ in words)
                        and any(covers_endpoint(test, words, verb) for test in existing_tests))]
        if untested:
            untested = [endpoint for endpoint in untested if not route_tested_in_folder(file_path, endpoint[0])]
        if untested:
            untested = shared_lookup_untested(file_path, endpoints, untested)
        kept_at = {line: private_rows_at(file_path, line) for line in {endpoint[0] for endpoint in untested}}
        untested = [endpoint for endpoint in untested if kept_at[endpoint[0]][0] and not refused_somewhere(file_path, endpoint[0], kept_at[endpoint[0]][1])]
        doubts = {line: doubts_at(file_path, line, kept_at[line][0].split(" ")[0]) for line in {endpoint[0] for endpoint in untested}}
        add_untested(findings, file_path, [endpoint for endpoint in untested if not doubts[endpoint[0]]], kept_at, ())
        doubted = [endpoint for endpoint in untested if doubts[endpoint[0]]]
        add_untested(findings, file_path, doubted, kept_at, doubts[reported_line(file_path, doubted)] if doubted else ())


def reported_line(file_path, untested):
    """The first handler, or the class when nothing else is open."""
    handler_lines = [line for line, _, _ in untested if line not in class_lines(file_path)]
    return (handler_lines or sorted({line for line, _, _ in untested}))[0]


def add_untested(findings, file_path, untested, kept_at, doubts):
    if not untested:
        return
    lines, place = sorted({line for line, _, _ in untested}), reported_line(file_path, untested)
    message = "new endpoints (lines {}){} no test calls them as another user and " \
              "expects a denial (403, 404, or 400 with nothing written): a test for a missing id or for the " \
              "owner does not show that another user is refused.".format(
                  ", ".join(str(line) for line in lines[:MAXIMUM_LISTED_CALLERS]),
                  KEPT_TO_USERS + kept_at[place][0] + ";")
    hint = "for each of these endpoints add a test where another user calls it with an object that is not theirs and gets 403 or 404"
    findings.add(CHECK, file_path, place, "NO_DENIAL_TEST", "{} ({}): {}".format(DOUBTED, "; ".join(doubts), message) if doubts else message, hint)


def doubts_at(file_path, line_number, table_name):
    found = endpoint_at(file_path, line_number)
    return test_doubts(*found, table_name) if found is not None else []


def endpoint_at(file_path, line_number):
    """(node, file) of the view of the line, also of the one a route serves; None when it is not known."""
    if URLS_FILE_PATTERN.search(file_path):
        return routed_view(file_path, line_number)
    node = definition_at(file_path, line_number)
    return (node, file_path) if node is not None else None


def definition_at(file_path, line_number):
    """The class or function of the line: a def, or the class around a handler."""
    syntax_tree = parsed_repository_file(file_path)
    return next((node for node in (ast.walk(syntax_tree) if syntax_tree is not None else ())
                 if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.lineno == line_number), None)


def private_rows_at(file_path, line_number):
    found = endpoint_at(file_path, line_number)
    return hands_out_private_row(*found) if found is not None else ("", "")


def refused_somewhere(file_path, line_number, verb):
    """Any test of the repository names the route and is refused as another user."""
    found = endpoint_at(file_path, line_number)
    marks = route_marks(*found) if found is not None else []
    return any(names_endpoint(test, marks, verb) for test in denial_tests(tests_naming(marks), "")) if marks else False


QUERY_COUNT_TEST_PATTERN = re.compile(
    r"django_assert_(?:max_)?num_queries|assertNumQueries|CaptureQueriesContext|zeal_context|NPlusOneError")


@functools.lru_cache(maxsize=None)
def zeal_on_for_all_tests():
    """django-zeal is switched on for every test: a conftest.py runs the tests in zeal_context and the settings put
    "zeal" in INSTALLED_APPS (without the app zeal patches nothing and every test passes). Then any test of an
    endpoint with two rows or more fails on an N+1."""
    def files_with(pattern, *paths):
        exit_code, output, _ = run_process(["git", "grep", "-l", "-I", "-E", "-e", pattern, "--"] + list(paths))
        return exit_code == 0 and bool(output.strip())
    return files_with(r"\bzeal_context\b", "*conftest.py") and files_with(
        r"""['"]zeal['"]""", "*settings*.py", "*settings/*.py")


def query_count_tests(changed_lines_by_file, application):
    """(text of the test, text shared by the tests of its file) of tests the branch changed in this application that
    count the queries of what they call (or any changed test, when django-zeal watches every test)."""
    tests = []
    for file_path, changed_lines in changed_lines_by_file.items():
        if not is_test_file(file_path) or not file_path.endswith(".py"):
            continue
        source_text = read_text(file_path)
        if application and application not in file_path and application not in source_text:
            continue
        syntax_tree = parsed_repository_file(file_path)
        if syntax_tree is None:
            continue
        test_nodes = [node for node in ast.walk(syntax_tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                      and node.name.startswith("test")]
        shared_values = shared_test_values(syntax_tree, test_nodes)
        source_lines = source_lines_of(source_text)
        for node in test_nodes:
            first_line, last_line = node_line_range(node)
            if not changed_lines.intersection(range(first_line, last_line + 1)):
                continue
            text = "\n".join(source_lines[first_line - 1:last_line])
            names = {child.id for child in ast.walk(node) if isinstance(child, ast.Name)} | set(parameter_names(node))
            shared_text = " ".join(value for name, value in shared_values if name in names)
            if zeal_on_for_all_tests() or QUERY_COUNT_TEST_PATTERN.search(text + " " + shared_text):
                tests.append((text.lower(), shared_text.lower()))
    return tests


def view_route_marks(view_name):
    """How a test calls the view: the literal part of its urls.py path (orders/report/) and the name= of the route
    for reverse(); empty when no route names the view."""
    for urls_file in urls_files():
        for line in source_lines_of(read_text(urls_file)):
            if not (re.search(r"\b{}\b".format(re.escape(view_name)), line) and URL_ROUTE_PATTERN.search(line)):
                continue
            route_match = re.search(r"['\"]([^'\"]*)['\"]", line)
            name_match = re.search(r"\bname\s*=\s*['\"]([^'\"]+)['\"]", line)
            route = re.sub(r"<[^>]*>.*$|\(\?P<.*$|^\^|\$$", "", route_match.group(1) if route_match else "").strip("/")
            return [mark.lower() for mark in (route, name_match.group(1) if name_match else "") if mark]
    return []


def calls_view(test, marks):
    text, shared_text = test
    return any(mark in text or mark in shared_text for mark in marks)


def serves_plain_columns(view, repository_index, file_path):
    """The serializer of the list view is a ModelSerializer with only Meta (no declared field, no method, no depth)
    and Meta.fields names only columns of its model (no many-to-many, no reverse relation, no property): a page of
    rows is one query, a query count test would show nothing."""
    definitions = nearest_definitions(repository_index.serializers_by_name.get(view.get("serializer") or "", []),
                                      file_path)
    if len(definitions) != 1 or definitions[0][2]:
        return False
    serializer_file, serializer_line, _ = definitions[0]
    syntax_tree = parsed_repository_file(serializer_file)
    class_node = next((node for node in ast.walk(syntax_tree) if isinstance(node, ast.ClassDef)
                       and node.lineno == serializer_line), None) if syntax_tree is not None else None
    if class_node is None or not any("ModelSerializer" in base for base in class_base_names(class_node)):
        return False
    body = [statement for statement in class_node.body if not (isinstance(statement, ast.Expr)
                                                                and isinstance(statement.value, ast.Constant))]
    metas = [statement for statement in body if isinstance(statement, ast.ClassDef) and statement.name == "Meta"]
    declared = [statement for statement in body if statement not in metas]
    if len(metas) != 1 or not all(
            isinstance(statement, ast.Assign) and len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Name)
            and isinstance(statement.value, ast.Call) and called_name(statement.value) in SCALAR_SERIALIZER_FIELDS
            and keyword_value(statement.value, "source") is None for statement in declared):
        return False
    field_names = meta_field_names(metas[0])
    model_key = repository_index.model_for(serializer_meta_model(class_node), serializer_file)
    if not field_names or model_key is None or model_key not in repository_index.models_by_name:
        return False
    model_fields, foreign_keys = repository_index.models_by_name[model_key][1:3]
    view_tree = parsed_repository_file(file_path)
    annotated = {keyword.arg for node in (ast.walk(view_tree) if view_tree is not None else ())
                 if isinstance(node, ast.Call) and called_name(node) == "annotate"
                 and view["first_line"] <= node.lineno <= view["last_line"] for keyword in node.keywords}
    return all(name in ("id", "pk") or name in annotated or name in model_fields and (
        name in foreign_keys or "many" not in repository_index.relation_kinds.get(name, ())) for name in field_names)


SCALAR_SERIALIZER_FIELDS = {"CharField", "IntegerField", "BooleanField", "DateTimeField", "DateField", "FloatField",
                            "DecimalField", "UUIDField"}   # title = CharField(read_only=True): an annotated column


TEST_FUNCTION_PATTERN = re.compile(r"^\s*(?:async\s+)?def\s+test|^\s*class\s+\w*Tests?\w*\(|\bdoctest\b", re.MULTILINE)


def repository_has_python_tests():
    """The repository has at least one Python test, also one not committed yet: without any, "no test for this endpoint" says nothing
    about the branch. The tests.py that startapp makes holds an import and no test."""
    return any(is_test_file(path) and path.endswith(".py") and TEST_FUNCTION_PATTERN.search(read_text(path) or "")
               for path in (run_git(["ls-files", "--cached", "--others", "--exclude-standard", "--", "*.py"]) or "").splitlines())


def is_generic_base_view(file_path, class_line):
    """A base of list views, not a route: it sets model = None (or queryset = None), or its get_queryset reads
    self.model or self.serializer_class that the class itself never sets (SimpleListAPIView of awx)."""
    syntax_tree = parsed_repository_file(file_path)
    class_node = next((node for node in ast.walk(syntax_tree) if isinstance(node, ast.ClassDef)
                       and node.lineno == class_line), None) if syntax_tree is not None else None
    if class_node is None:
        return False
    assigned = {}
    for statement in class_node.body:
        if isinstance(statement, (ast.Assign, ast.AnnAssign)) and statement.value is not None:
            for target in statement.targets if isinstance(statement, ast.Assign) else [statement.target]:
                if isinstance(target, ast.Name):
                    assigned[target.id] = statement.value
    if any(isinstance(assigned.get(name), ast.Constant) and assigned[name].value is None
           for name in ("model", "queryset")):
        return True
    read = {node.attr for statement in class_node.body if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef))
            and statement.name == "get_queryset" for node in ast.walk(statement)
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "self"}
    generic = read & {"model", "serializer_class"}
    return bool(generic) and not generic & set(assigned) and "queryset" not in assigned


def check_query_count_tests(changed_lines_by_file, findings, repository_index, base_commit=None):
    """NO_QUERY_COUNT_TEST: a new list endpoint (ListAPIView, a viewset) and no test changed by the branch calls it
    (its url path or route name) and counts its queries. Only a test that measures shows that the number of queries
    does not grow with rows. A view that was a list endpoint in the base is not new."""
    for file_path, changed_lines in sorted(changed_lines_by_file.items()):
        if not (is_python_code_file(file_path) and not is_test_file(file_path)) or repository_index is None:
            continue
        base_classes = base_definitions(base_commit, file_path)[0]
        new_list_views = [view for view in repository_index.entries_by_file.get(file_path, {}).get("views", [])
                          if view["is_list_view"] and view["class_line"] in changed_lines
                          and not LIST_VIEW_BASES.intersection(base_classes.get(view["name"], (set(),))[0])]
        if not new_list_views:
            continue
        tests = query_count_tests(changed_lines_by_file, application_name(file_path))
        for view in new_list_views:
            if serves_plain_columns(view, repository_index, file_path):
                continue   # GateSerializer: Meta.fields = ("id", "name"): one query for the page, nothing per row
            if is_generic_base_view(file_path, view["class_line"]):
                continue   # BaseViewSet: model = None: its subclasses are the endpoints, each one checked itself
            marks = view_route_marks(view["name"])
            words = [("", word) for word in route_words(re.sub(r"(View|ViewSet|APIView)$", "", view["name"]))]
            if any(calls_view(test, marks) if marks else covers_endpoint(test, words, "") for test in tests):
                continue
            findings.add(BLOCKING, file_path, view["first_line"], "NO_QUERY_COUNT_TEST",
                         "{} is a new list endpoint and no test changed by the branch counts its queries: a query per "
                         "row stays unseen until production.".format(view["name"]),
                         "add a test that creates several rows (3 or more) and calls the endpoint inside "
                         "django_assert_num_queries(<n>) (pytest-django) or self.assertNumQueries(<n>); n must not "
                         "depend on the number of rows")


def policy_skip_line_numbers(syntax_tree):
    """Lines of pytest hooks (def pytest_collection_modifyitems) and fixtures: a skip there selects tests by a rule
    (marker, environment), it does not silence one failing test."""
    line_numbers = set()
    for node in ast.walk(syntax_tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        is_fixture = any("fixture" in attribute_chain(decorator.func if isinstance(decorator, ast.Call) else decorator)
                         for decorator in node.decorator_list)
        if node.name.startswith("pytest_") or is_fixture:
            line_numbers.update(range(node.lineno, node.end_lineno + 1))
    return line_numbers


IMPORT_ERROR_NAMES = {"ImportError", "ModuleNotFoundError"}
CONDITIONAL_SKIP_NAMES = {"skipIf", "skipUnless", "skipif"}


def optional_dependency_skip_lines(syntax_tree):
    """Lines of @skipIf(not have_apprise, ...) / @pytest.mark.skipif(...) whose condition reads only names set in a
    module-level try: import apprise ... except ImportError: have_apprise = False: the test runs where the optional
    dependency is installed, an environment skip, not a hidden failure."""
    guard_names = set()
    for node in syntax_tree.body:
        if isinstance(node, ast.Try) and any(handler.type is not None and IMPORT_ERROR_NAMES.intersection(
                permission_names(handler.type)) for handler in node.handlers):
            for item in ast.walk(node):
                if isinstance(item, ast.Assign):
                    guard_names.update(target.id for target in item.targets if isinstance(target, ast.Name))
                elif isinstance(item, (ast.Import, ast.ImportFrom)):
                    guard_names.update((alias.asname or alias.name).split(".")[0] for alias in item.names)
    line_numbers = set()
    if not guard_names:
        return line_numbers
    for node in ast.walk(syntax_tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        for decorator in node.decorator_list:
            if not (isinstance(decorator, ast.Call) and called_name(decorator) in CONDITIONAL_SKIP_NAMES and decorator.args):
                continue
            condition_names = {item.id for item in ast.walk(decorator.args[0]) if isinstance(item, ast.Name)}
            if condition_names and condition_names <= guard_names:
                line_numbers.update(range(decorator.lineno, decorator.end_lineno + 1))
    return line_numbers


# skipif(not redis_healthcheck()), skipif(not apps.is_installed('businesses')): a service or an app of the environment
ENVIRONMENT_CHECK_PATTERN = re.compile(r"health|available|installed|enabled|supported|vendor|platform", re.IGNORECASE)
# skip(reason='HTX-868'), skip(reason='pytest-asyncio is not supported in this version'): a ticket or a missing feature
EXPLAINED_SKIP_REASON_PATTERN = re.compile(r"\b[A-Z][A-Z0-9]+-\d+\b|#\d+|https?://|not supported|unsupported|"
                                           r"requires?\b|\bonly\b|not available|not installed|\buseless with\b|not applicable|"
                                           r"unavailable|disabled (?:in|by) (?:the )?(?:settings|config)|\bmanual|"
                                           r"did not (?:occur|happen)|"
                                           # 'init yara was removed from objects.py', 'module no longer supported',
                                           # 'cannot run under VCR replay', 'Not many paths are actually invalid': the
                                           # tested behaviour is gone or the case cannot be built here
                                           r"\b(?:was|were|has been|have been) removed\b|\bno longer\b|\bcannot\b|"
                                           r"\bcan'?t be\b|\bnot many\b", re.IGNORECASE)
UNCONDITIONAL_SKIP_NAMES = {"skip", "xfail"}
# shutil.which("ffmpeg"), path.is_dir(), config.getoption("--flag"), os.getenv(...): the machine or the run, not the code
ENVIRONMENT_CALL_NAMES = {"which", "is_dir", "is_file", "isdir", "isfile", "getoption", "getenv", "find_spec"}
# A helper that probes the machine (a temporary file, a path, the platform) tells the environment, not the code under test
PROBE_MODULE_NAMES = {"os", "sys", "shutil", "tempfile", "platform", "socket", "sysconfig"}
# skipIf(settings.USE_TZ, ...), skipIf(swapper.is_swapped(...)), skipUnless(os.path.exists(FFMPEG_BINARY)): a setting,
# the platform or a file of the machine the tests run on
ENVIRONMENT_MODULE_NAMES = {"settings", "swapper", "sys", "os", "platform", "shutil"}
# skipIf(DJANGO_VERSION >= (6, 1)), skipIf(sys.version_info < (3, 12)): the version of the framework or Python
ENVIRONMENT_VERSION_PATTERN = re.compile(r"(^|_)version(_info)?$", re.IGNORECASE)
# except ImportError as error: raise unittest.SkipTest("django-sendfile not installed"): the machine lacks something
ENVIRONMENT_EXCEPTION_NAMES = {"ImportError", "ModuleNotFoundError", "UnicodeEncodeError", "UnicodeDecodeError"}
DATABASE_FEATURE_SKIP_NAMES = {"skipIfDBFeature", "skipUnlessDBFeature"}   # a feature of the database backend


def environment_probe_names(scope_body):
    """Names in the scope that stand for the environment: x = shutil.which(...), x = os.getenv(...), and functions
    of the scope that work with os, tempfile, shutil, platform or sys (def _case_sensitive(directory))."""
    names = set()
    for statement in scope_body:
        if isinstance(statement, ast.Assign) and is_environment_condition(statement.value):
            names.update(target.id for target in statement.targets if isinstance(target, ast.Name))
        elif isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(
                isinstance(item, ast.Name) and item.id in PROBE_MODULE_NAMES for item in ast.walk(statement)):
            names.add(statement.name)
    return names


def is_environment_condition(condition, probe_names=frozenset()):
    """The condition asks the environment (a service health check, an installed app, the database vendor, the
    platform, os.environ, a binary or a path, a name from environment_probe_names), not the result of the code under
    test."""
    if reads_database_backend(condition):
        return True
    names = {called_name(item) for item in ast.walk(condition) if isinstance(item, ast.Call)} | {
        item.attr for item in ast.walk(condition) if isinstance(item, ast.Attribute)}
    variables = {item.id for item in ast.walk(condition) if isinstance(item, ast.Name)}
    return any(ENVIRONMENT_CHECK_PATTERN.search(name) for name in names if name) or "environ" in names \
        or bool(variables & ENVIRONMENT_MODULE_NAMES) \
        or any(ENVIRONMENT_VERSION_PATTERN.search(name) for name in names | variables if name) \
        or is_feature_detection(condition) \
        or bool(ENVIRONMENT_CALL_NAMES & names) or bool(probe_names & (variables | names))


def is_feature_detection(condition):
    """hasattr(hashlib, "file_digest"): the module of the interpreter has the feature or has not (not hasattr(self, ...))."""
    return any(isinstance(item, ast.Call) and called_name(item) == "hasattr" and len(item.args) == 2
               and isinstance(item.args[0], ast.Name) and item.args[0].id != "self" and is_literal_text(item.args[1])
               for item in ast.walk(condition))


def is_skip_statement(statement):
    """self.skipTest("..."), pytest.skip("..."), raise unittest.SkipTest("..."), raise pytest.skip(msg)."""
    if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call):
        return called_name(statement.value) in ("skip", "skipTest")
    return isinstance(statement, ast.Raise) and ("SkipTest" in node_source(statement) or isinstance(
        statement.exc, ast.Call) and called_name(statement.exc) in ("skip", "skipTest"))


def is_mark_skip_statement(statement):
    """pytestmark = pytest.mark.skip(...), pytestmark.append(pytest.mark.skip(...)): the module is skipped."""
    return isinstance(statement, (ast.Assign, ast.AugAssign, ast.Expr)) and any(
        isinstance(item, ast.Call) and called_name(item) in UNCONDITIONAL_SKIP_NAMES and "mark" in attribute_chain(item.func)
        for item in ast.walk(statement))


def is_base_class_condition(condition):
    """self.__class__.__name__ == "ExerciseCrudApiTestCase", type(self).__name__ == "...": the test asks which class
    runs it, so the abstract base class is skipped and its subclasses run."""
    return isinstance(condition, ast.Compare) and any(is_literal_text(item) for item in [condition.left, *condition.comparators]) \
        and any(isinstance(item, ast.Attribute) and item.attr == "__name__" and (
            isinstance(item.value, ast.Attribute) and item.value.attr == "__class__"
            or isinstance(item.value, ast.Call) and called_name(item.value) == "type") for item in ast.walk(condition))


def inherited_skip_lines(syntax_tree):
    """Lines of @skip("Model is not lockable") on a test of a subclass whose body is only pass or
    super().test_x(): the test of the base class does not apply to this model, the subclass has no test of its own."""
    line_numbers = set()
    for class_node in ast.walk(syntax_tree):
        if not (isinstance(class_node, ast.ClassDef) and class_node.bases):
            continue
        for method in class_node.body:
            if not (isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)) and method.name.startswith("test")):
                continue
            skips = [decorator for decorator in method.decorator_list if isinstance(decorator, ast.Call)
                     and called_name(decorator) == "skip" and "mark" not in attribute_chain(decorator)
                     and skip_reason_text(decorator)]
            if skips and all(is_inherited_body(statement, method.name) for statement in method.body):
                for decorator in skips:
                    line_numbers.update(range(decorator.lineno, decorator.end_lineno + 1))
    return line_numbers


def is_inherited_body(statement, method_name):
    """pass, a text, or super().<method_name>()."""
    if isinstance(statement, ast.Pass):
        return True
    if not isinstance(statement, ast.Expr):
        return False
    call = statement.value
    return isinstance(call, ast.Constant) or isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) \
        and call.func.attr == method_name and isinstance(call.func.value, ast.Call) and called_name(call.func.value) == "super"


def skip_reason_text(call):
    reason = keyword_value(call, "reason") or (call.args[0] if call.args else None)
    return reason.value if is_literal_text(reason) else ""


def conditional_skip_reason_text(call):
    """The reason of skipif(condition, reason=...) / skipUnless(condition, "reason"): the keyword or the last argument."""
    reason = keyword_value(call, "reason") or (call.args[-1] if len(call.args) > 1 else None)
    return reason.value if is_literal_text(reason) else ""


def is_inert_skip_marker(statement):
    """A statement pytest.mark.skip("...") alone on its line: it marks nothing, the test below still runs."""
    return isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call) \
        and "mark" in attribute_chain(statement.value.func)


def is_documented_xfail(call):
    """@pytest.mark.xfail(reason="DNS and Domains getting rendered on multiple lines"): the test still runs and the
    reason describes the known defect; a reason that names a failure of the test itself (typo, flaky, fix later)
    or no reason stays reported."""
    reason = skip_reason_text(call)
    return called_name(call) == "xfail" and "mark" in attribute_chain(call.func) and bool(reason.strip()) \
        and not is_failure_reason(reason)


def is_strict_xfail(call):
    """xfail(strict=True): the test must fail, a pass breaks the run: the expected failure is tracked, not silenced.
    xfail(raises=UnicodeDecodeError): the test runs and any other error breaks it."""
    strict, raises = keyword_value(call, "strict"), keyword_value(call, "raises")
    narrow = raises is not None and not any((attribute_chain(one) or [""])[-1] in ("Exception", "BaseException", "AssertionError")
                                            for one in ast.walk(raises) if isinstance(one, (ast.Name, ast.Attribute)))
    return called_name(call) == "xfail" and (isinstance(strict, ast.Constant) and strict.value is True or narrow)


def parametrized_names(function_node):
    """Argument names of @pytest.mark.parametrize('a, b', ...) decorators of the test."""
    names = set()
    for decorator in function_node.decorator_list:
        if isinstance(decorator, ast.Call) and called_name(decorator) == "parametrize" and decorator.args \
                and is_literal_text(decorator.args[0]):
            names.update(name.strip() for name in decorator.args[0].value.split(","))
    return names


def explained_skip_lines(syntax_tree):
    """Lines of skips that say why: skipif() on the environment (also in pytestmark = [...]), skip() with a ticket or
    a missing feature as the reason, and pytest.skip() of one parametrize combination (if aggregator_type == ...:
    pytest.skip(...)): the test runs elsewhere or the gap is tracked, not a red test made green."""
    line_numbers = set()
    module_probes = environment_probe_names(syntax_tree.body)
    for node in ast.walk(syntax_tree):
        if isinstance(node, ast.Call) and (
                called_name(node) in CONDITIONAL_SKIP_NAMES and node.args and (
                    is_environment_condition(node.args[0], module_probes)
                    or EXPLAINED_SKIP_REASON_PATTERN.search(conditional_skip_reason_text(node)))
                or called_name(node) in UNCONDITIONAL_SKIP_NAMES
                and EXPLAINED_SKIP_REASON_PATTERN.search(skip_reason_text(node))
                or is_strict_xfail(node) or is_documented_xfail(node)):
            line_numbers.update(range(node.lineno, node.end_lineno + 1))
        elif isinstance(node, ast.Expr) and is_inert_skip_marker(node):
            line_numbers.update(range(node.lineno, node.end_lineno + 1))
        elif isinstance(node, ast.Call) and called_name(node) in DATABASE_FEATURE_SKIP_NAMES:
            line_numbers.update(range(node.lineno, node.end_lineno + 1))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            parameters = parametrized_names(node)
            probes = module_probes | environment_probe_names(node.body)
            for branch in ast.walk(node):
                if not isinstance(branch, ast.If):
                    continue
                tested = {item.id for item in ast.walk(branch.test) if isinstance(item, ast.Name)}
                if not (tested & parameters or is_environment_condition(branch.test, probes)
                        or is_base_class_condition(branch.test)):
                    continue
                for statement in branch.body:
                    if is_skip_statement(statement):
                        line_numbers.update(range(statement.lineno, statement.end_lineno + 1))
        elif isinstance(node, ast.ExceptHandler) and node.type is not None \
                and permission_names(node.type) <= ENVIRONMENT_EXCEPTION_NAMES:
            for statement in node.body:   # except ImportError: pytestmark.append(pytest.mark.skip("no httmock"))
                if is_skip_statement(statement) or is_mark_skip_statement(statement):
                    line_numbers.update(range(statement.lineno, statement.end_lineno + 1))
    return line_numbers


DATABASE_SETTING_NAMES = {"DATABASES", "DB_ENGINE"}   # settings.DB_ENGINE != 'django.db.backends.sqlite3'
CONNECTION_NAMES = {"connection", "connections"}      # connection.vendor, connections[db].features.can_...


def reads_database_backend(node):
    """The expression reads which database runs the tests: settings.DATABASES / DB_ENGINE, connection.vendor,
    connection.features."""
    names = {item.id for item in ast.walk(node) if isinstance(item, ast.Name)}
    attributes = {item.attr for item in ast.walk(node) if isinstance(item, ast.Attribute)}
    return bool(attributes & DATABASE_SETTING_NAMES) or bool(names & CONNECTION_NAMES and attributes & {"vendor", "features"})


def database_backend_functions(syntax_tree, file_path):
    """Names of functions the test module imports from this project (from InvenTree.helpers_db import
    bulk_insert_returns_pks) whose body reads the database backend."""
    found = set()
    for node in syntax_tree.body:
        if not (isinstance(node, ast.ImportFrom) and node.module and not node.level):
            continue
        target = module_file_near(node.module, file_path)
        module_tree = parsed_repository_file(target) if target else None
        if module_tree is None:
            continue
        functions = {item.name: item for item in module_tree.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))}
        found.update(alias.asname or alias.name for alias in node.names
                     if alias.name in functions and reads_database_backend(functions[alias.name]))
    return found


def database_skip_lines(syntax_tree, file_path):
    """Lines of skips chosen by the database the tests run on: @skipIf(connection.vendor ...), or
    if settings.DB_ENGINE != ...: self.skipTest(...), or if not bulk_insert_returns_pks(Model): self.skipTest(...) with
    a helper that reads connection.features: an environment skip, the test runs on the other backends."""
    backend_functions = None
    def is_backend_condition(condition):
        nonlocal backend_functions
        if reads_database_backend(condition):
            return True
        called = {called_name(item) for item in ast.walk(condition) if isinstance(item, ast.Call)}
        if not called:
            return False
        if backend_functions is None:
            backend_functions = database_backend_functions(syntax_tree, file_path)
        return bool(called & backend_functions)
    line_numbers = set()
    for node in ast.walk(syntax_tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            for decorator in node.decorator_list:
                if isinstance(decorator, ast.Call) and called_name(decorator) in CONDITIONAL_SKIP_NAMES \
                        and decorator.args and is_backend_condition(decorator.args[0]):
                    line_numbers.update(range(decorator.lineno, decorator.end_lineno + 1))
        elif isinstance(node, ast.If) and is_backend_condition(node.test):
            for statement in node.body:
                skips = isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call) and \
                    called_name(statement.value) == "skipTest" or isinstance(statement, ast.Raise) and \
                    "SkipTest" in node_source(statement)
                if skips:
                    line_numbers.update(range(statement.lineno, statement.end_lineno + 1))
    return line_numbers


# skipif(cond, reason="flaky on CI"), if x: pytest.skip("broken, fix later"): the reason names a failure, not a selection
# ("Fail: add mock", "fails when run in the suite", "Memory leak exists", "The implementation is wrong", "Ran out of coding time");
# "noble and later use dhcpcd" names versions
FAILURE_SKIP_REASON_PATTERN = re.compile(r"\bbug|flak|(?<!and )(?<!or )\blater\b|\btodo\b|\bbroken\b|\bfix(?:me)?\b|never pass|\btypo"
                                         r"|^\W*fail\b|\bfails? (?:in|when)\b|\bleak|\bwrong\b|(?:out of|had the|no|enough)\s+(?:coding\s+)?time\b"
                                         # 'missing moderation perms in private threads': a known access gap of the code
                                         r"|\b(?:missing|lacks?|lacking)\s+(?:\w+\s+){0,2}?(?:perm(?:ission)?s?|access|"
                                         r"authori[sz]ation|checks?|validation)\b",
                                         re.IGNORECASE)
# a pytest hook that reads the run (a CLI option, an ini value, the environment) or the markers of the items
HOOK_SELECTION_NAMES = {"getoption", "getini", "getenv", "environ", "keywords", "get_closest_marker", "iter_markers"}
# errors of the machine a test runs on: OSError with its subclasses, a module or a function that is not there
ENVIRONMENT_ERROR_NAMES = {name for name, value in vars(builtins).items() if isinstance(value, type)
                           and issubclass(value, (OSError, ImportError, NotImplementedError))}
SETUP_METHOD_NAMES = {"setUp", "setUpClass", "setup_method", "setup_class", "setup_module", "setup_function"}


# values sys.platform has on Python 3; 'linux2', 'linux3' were Python 2 only
PYTHON3_PLATFORM_PATTERN = re.compile(r"^(?:linux|win32|cygwin|msys|darwin|aix\d*|emscripten|wasi|ios|android|sunos\d*|"
                                      r"(?:free|open|net|dragonfly)bsd\d*)$")


# @pytest.mark.skipif("sys.platform == 'darwin'") on one line, for a file the parser of Python 3 cannot read
PYTHON_TEXT_CONDITION_SKIP_PATTERN = re.compile(r"\bmark\.(skipif|xfail)\(\s*(['\"])(.+?)\2\s*\)")


PYTHON_CLASSIFIER_PATTERN = re.compile(r"Programming Language :: Python :: (\d)\b")
PYTHON2_REQUIRES_PATTERN = re.compile(r"python_requires\s*=\s*['\"][^'\"]*(?:<\s*3\b|==\s*2\b|<=\s*2\b)")


@functools.lru_cache(maxsize=None)
def is_python2_project():
    """The project runs on Python 2: setup.py, setup.cfg or pyproject.toml list only Python 2 versions in the
    classifiers, or python_requires stops before 3. sys.platform there is 'linux2'."""
    majors = set()
    for name in ("setup.py", "setup.cfg", "pyproject.toml"):
        text = read_text(name)
        if PYTHON2_REQUIRES_PATTERN.search(text):
            return True
        majors.update(PYTHON_CLASSIFIER_PATTERN.findall(text))
    return majors == {"2"}


def platform_comparison_value(expression, python2=False):
    """True or False for sys.platform == / != a value Python 3 never has ('linux2'), with not around it; None for
    anything else, and for every value in a Python 2 file or project ('linux2' is Linux there)."""
    if python2 or is_python2_project():
        return None
    if isinstance(expression, ast.UnaryOp) and isinstance(expression.op, ast.Not):
        value = platform_comparison_value(expression.operand)
        return None if value is None else not value
    if isinstance(expression, ast.Compare) and len(expression.ops) == 1 and isinstance(expression.ops[0], (ast.Eq, ast.NotEq)):
        sides = [expression.left, expression.comparators[0]]
        platform = [side for side in sides if attribute_chain(side) == ["sys", "platform"]]
        literal = [side.value for side in sides if is_literal_text(side)]
        if platform and literal and not PYTHON3_PLATFORM_PATTERN.match(literal[0]):
            return isinstance(expression.ops[0], ast.NotEq)
    return None


def is_constant_condition(node, skip_name="skipif", python2=False):
    """The condition makes the skip unconditional: a literal (True, 1), a text pytest evaluates that is a literal
    ("True", "1") or compares sys.platform with a value Python 3 never has ("sys.platform != 'linux2'" in skipif,
    "sys.platform == 'linux2'" in skipUnless). A text that reads the environment ("sys.platform == 'darwin'") is a
    condition like any other; a text that does not parse stays reported."""
    if not isinstance(node, ast.Constant):
        return False
    if not isinstance(node.value, str):
        return True
    try:
        expression = ast.parse(node.value.strip(), mode="eval").body
    except SyntaxError:
        return True
    if isinstance(expression, ast.Constant):
        return True
    value = platform_comparison_value(expression, python2)
    return value is not None and value == (skip_name != "skipUnless")


# 'IPv6 pretty-printing broken on OSX, see bug 1409135': the failure is tracked by a ticket
SKIP_TICKET_PATTERN = re.compile(r"\b(?:bug|issue|ticket)\s*#?\d+|#\d+|\b[A-Z][A-Z0-9]+-\d+\b|https?://", re.IGNORECASE)
# a base class of the framework, not a project class whose tests a subclass inherits
FRAMEWORK_TEST_BASE_PATTERN = re.compile(r"(^|\.)(?:object|TestCase|\w*TestCase|SimpleTestCase)$")


def is_failure_reason(text):
    return bool(text) and bool(FAILURE_SKIP_REASON_PATTERN.search(text)) and not SKIP_TICKET_PATTERN.search(text)


def is_selecting_skip_statement(statement):
    """self.skipTest(...), pytest.skip(...), raise SkipTest(...) or pytest.xfail(...) whose reason names no failure."""
    xfails = isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call) \
        and called_name(statement.value) == "xfail" and "pytest" in attribute_chain(statement.value.func)
    return (is_skip_statement(statement) or xfails) and not is_failure_reason(skip_statement_reason(statement))


def skip_statement_reason(statement):
    call = statement.value if isinstance(statement, ast.Expr) else getattr(statement, "exc", None)
    return skip_reason_text(call) if isinstance(call, ast.Call) else ""


def has_assertion(statements):
    return any(test_check_kind(item) == "assertion" for item in walk_same_scope(statements))


def asks_for_a_file(test):
    """if not wands.exists(): the data of the test is not on this machine, whatever was checked before."""
    return any(isinstance(node, ast.Call) and called_name(node) in ("exists", "is_file", "is_dir", "isfile", "isdir", "which") for node in ast.walk(test))


def is_environment_error_handler(handler):
    """except OSError, except (ConnectionError, NotImplementedError): the machine cannot do the preparation step (no
    symbolic links, no service, no module). Any other error, Exception too, may come from the tested code."""
    caught = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    return all(isinstance(error, ast.Name) and error.id in ENVIRONMENT_ERROR_NAMES for error in caught)


# what the tested code itself raises when it is wrong
ERRORS_OF_THE_CODE = {"Exception", "BaseException", "AssertionError", "ValueError", "TypeError", "KeyError", "IndexError", "AttributeError", "LookupError",
                      "ArithmeticError", "ZeroDivisionError", "NameError", "RecursionError", "UnicodeDecodeError", "UnicodeEncodeError", "UnicodeError"}
MISSING_MEANS_REASON_PATTERN = re.compile(r"(?i)\b(?:un|not )(?:available|reachable|installed|configured|supported)|\bno (?:access|network|connection|internet)\b"
                                          r"|\bno\b.{1,40}\bavailable\b|\b(?:requires?|required|needs?|missing|cannot connect|is down|offline)\b")


def is_missing_means_handler(handler):
    """except WebDriverException: pytest.skip("Selenium unavailable"): a named error that is no slip of the tested code, and the reason
    says what the machine lacks. An assertion inside the try still fails: this handler does not catch it."""
    caught = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type] if handler.type is not None else []
    names = [(attribute_chain(error) or [""])[-1] for error in caught]
    return bool(names) and all(name and name not in ERRORS_OF_THE_CODE for name in names) and any(
        is_skip_statement(statement) and MISSING_MEANS_REASON_PATTERN.search(ast.unparse(statement)) for statement in handler.body)


def selecting_skip_lines(syntax_tree):
    """Lines of skips that select tests by a condition that is not a constant (a distro flag, a helper of the
    platform, a HAVE_* flag, a missing file or service, a CLI option): @skipif(IS_RHEL, ...), @skipUnless(present(), ...),
    if not HAVE_X: pytest.skip(...) before the checks of the test, a skip in a fixture or setUp under if/except, a skip
    in a helper the tests call, a skip in a test when a preparation step meets an error of the machine (except
    OSError), xfail of one parametrize case with the known bug in the reason, a pytest hook that skips by an option or
    a marker. A reason that names a failure (bug, flaky, later, TODO, broken) stays reported."""
    line_numbers = set()
    classes_by_name = {node.name: node for node in ast.walk(syntax_tree) if isinstance(node, ast.ClassDef)}
    def add(node):
        line_numbers.update(range(node.lineno, node.end_lineno + 1))
    def add_skips(statements):
        for statement in statements:
            if is_selecting_skip_statement(statement):
                add(statement)
    for node in ast.walk(syntax_tree):
        condition = (node.args[0] if node.args else keyword_value(node, "condition")) if isinstance(node, ast.Call) else None
        if condition is not None and called_name(node) in CONDITIONAL_SKIP_NAMES | {"xfail"} \
                and ("mark" in attribute_chain(node.func) or called_name(node) in {"skipIf", "skipUnless"}) \
                and not is_constant_condition(condition, called_name(node)) and not is_failure_reason(conditional_skip_reason_text(node)):
            add(node)
        elif isinstance(node, (ast.BoolOp, ast.IfExp)):
            # names or [pytest.param("missing", marks=pytest.mark.skip(...))]: the skipped case stands in when data is missing
            for item in ast.walk(node):
                if isinstance(item, ast.Call) and called_name(item) == "param" and keyword_value(item, "marks") is not None:
                    add(item)
        elif isinstance(node, ast.ClassDef) and node.bases and not all(
                FRAMEWORK_TEST_BASE_PATTERN.search(".".join(attribute_chain(base))) for base in node.bases):
            # class LXCSnapshotTests(LibvirtSnapshotTests): def test_x(self): self.skipTest("not supported with LXC"): an
            # inherited test that does not apply to the subclass
            for method in node.body:
                if isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)) and method.name.startswith("test"):
                    statements = [item for item in method.body if not (isinstance(item, ast.Expr) and is_literal_text(item.value))]
                    if len(statements) == 1:
                        add_skips(statements)
        elif isinstance(node, ast.ClassDef) and node.bases:
            # class AbstractDriverTestCase(_VirtDriverTestCase): def test_live_migration(self): self.skipTest("not
            # implemented in the base driver"): the test a base class of the file defines does not apply here
            inherited = inherited_test_names(node, classes_by_name)
            for method in node.body:
                if isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)) and method.name in inherited:
                    statements = [item for item in method.body if not (isinstance(item, ast.Expr) and is_literal_text(item.value))]
                    if len(statements) == 1:
                        add_skips(statements)
        elif isinstance(node, ast.Call) and called_name(node) == "param" and keyword_value(node, "marks") is not None:
            for mark in ast.walk(keyword_value(node, "marks")):
                if isinstance(mark, ast.Call) and called_name(mark) == "xfail" and not mark.args \
                        and skip_reason_text(mark) and not is_failure_reason(skip_reason_text(mark)):
                    add(mark)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            is_fixture = any("fixture" in attribute_chain(decorator.func if isinstance(decorator, ast.Call) else decorator)
                             for decorator in node.decorator_list)
            is_test = node.name.startswith("test") and not is_fixture
            if node.name.startswith("pytest_"):
                names = {called_name(item) for item in ast.walk(node) if isinstance(item, ast.Call)} | {
                    item.attr for item in ast.walk(node) if isinstance(item, ast.Attribute)}
                if names & HOOK_SELECTION_NAMES:
                    add(node)
                continue
            if not (is_test or is_fixture or node.name in SETUP_METHOD_NAMES):
                # a helper the tests call (def _skip_or_fail_no_pg(reason)): the call site decides when it skips
                add_skips(walk_same_scope(node.body))
                continue
            first_check = min((item.lineno for item in walk_same_scope(node.body) if test_check_kind(item)),
                              default=node.end_lineno + 1)
            if is_test and parametrized_names(node):
                first_check = node.end_lineno + 1   # @parametrize("model", MODELS): if <case cannot>: pytest.skip(...)
            for branch in walk_same_scope(node.body):
                if isinstance(branch, ast.If) and not is_constant_condition(branch.test) and (
                        branch.lineno < first_check or asks_for_a_file(branch.test)) \
                        or isinstance(branch, ast.ExceptHandler) and not is_test:
                    add_skips(branch.body)
                    if isinstance(branch, ast.If) and not has_assertion(branch.body):
                        add_skips(branch.orelse)   # if <on the build server>: pytest.fail(...), else: pytest.skip(...)
                elif isinstance(branch, ast.Try) and not has_assertion(branch.body):
                    for handler in branch.handlers:
                        if is_environment_error_handler(handler):
                            add_skips(handler.body)
                if isinstance(branch, ast.Try):
                    for handler in branch.handlers:
                        if is_missing_means_handler(handler):
                            add_skips(handler.body)
    for branch in syntax_tree.body:   # try: urlopen(server) except OSError: pytest.skip("not reachable", allow_module_level=True)
        for handler in branch.handlers if isinstance(branch, ast.Try) else ():
            if is_environment_error_handler(handler) or is_missing_means_handler(handler):
                add_skips(handler.body)
    for branch in syntax_tree.body:   # if not HAVE_X: pytest.skip(..., allow_module_level=True)
        if isinstance(branch, ast.If) and not is_constant_condition(branch.test):
            add_skips(branch.body)
    return line_numbers


def inherited_test_names(class_node, classes_by_name, seen=None):
    """Names of the test methods the base classes of the file define (followed up the bases in the file)."""
    seen = set() if seen is None else seen
    names = set()
    for base in class_node.bases:
        base_name = base.id if isinstance(base, ast.Name) else ""
        base_node = classes_by_name.get(base_name)
        if base_node is None or base_name in seen:
            continue
        seen.add(base_name)
        names.update(item.name for item in base_node.body
                     if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name.startswith("test"))
        names |= inherited_test_names(base_node, classes_by_name, seen)
    return names


SCRIPT_TEST_TITLE_PATTERN = re.compile(r"\(\s*(['\"`])(.+?)\1")


def python_test_names_by_line(syntax_tree):
    """Line -> (name, lines of the body) of the test function whose decorators or body hold it."""
    names = {}
    for node in ast.walk(syntax_tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            first_line = min([node.lineno] + [decorator.lineno for decorator in node.decorator_list])
            body_lines = (node.body[0].lineno, node.end_lineno)
            for line_number in range(first_line, node.end_lineno + 1):
                names.setdefault(line_number, (node.name, body_lines))
    return names


def script_test_body_lines(source_lines, line_number):
    """(first, last) line of the body of it('...', () => {...}) that starts on the line: up to the closing })."""
    indent = len(source_lines[line_number - 1]) - len(source_lines[line_number - 1].lstrip())
    for last_line in range(line_number + 1, len(source_lines) + 1):
        line = source_lines[last_line - 1]
        if line.strip().startswith("})") and len(line) - len(line.lstrip()) <= indent:
            return line_number + 1, last_line - 1
    return line_number + 1, line_number


MINIMUM_BODY_LINE_LENGTH = 3   # ')' and 'pass' say nothing about where a test came from


def normalized_code(text):
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


def is_new_test(test_name, body_text, base_text):
    """The skipped test is one the branch writes: neither its name nor its body is in the base version (a test of
    a known bug or of unfinished work). A renamed old test keeps its body: that is a red test made "green"."""
    if not test_name or base_text is None:
        return bool(test_name)
    if test_name in base_text:
        return False
    body_lines = [line for line in normalized_code(body_text).splitlines() if len(line) > MINIMUM_BODY_LINE_LENGTH]
    base_lines = set(normalized_code(base_text).splitlines())
    old_lines = sum(1 for line in body_lines if line in base_lines)
    return not body_lines or old_lines * 2 < len(body_lines)   # half of the body is old: a renamed test


# Checks of a test: assert, self.assert*() and self.fail() raise AssertionError; pytest.fail(), pytest.raises() and
# pytest.warns() raise the outcome exception of pytest, which derives from BaseException only
PYTEST_OUTCOME_CALLS = {"fail", "raises", "warns"}


def test_check_kind(node):
    """'assertion' for assert, self.assert*() and self.fail(); 'outcome' for pytest.fail(), pytest.raises(),
    pytest.warns(); None for anything else."""
    if isinstance(node, ast.Assert):
        return "assertion"
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
        return None
    owner = node.func.value.id if isinstance(node.func.value, ast.Name) else ""
    if owner == "self" and (node.func.attr.startswith("assert") or node.func.attr == "fail"):
        return "assertion"
    if owner == "pytest" and node.func.attr in PYTEST_OUTCOME_CALLS:
        return "outcome"
    return None


def conditional_skip_starts_here(source_lines, number):
    """A skip by a condition that is not a constant starts on this line (the condition may be on the next):
    Playwright test.skip(process.env.X !== 'true', ...), test.skip(isMobile, ...), it.runIf(entry.toggle)(...); or the
    line picks it or it.skip by a condition (const maybe = available ? describe : describe.skip). A reason that names
    a failure (bug, flaky, later) stays reported."""
    line = source_lines[number - 1]
    statement = []   # the skip call, up to three lines, up to the end of its statement
    for next_line in source_lines[number - 1:number + 2]:
        statement.append(next_line)
        if next_line.rstrip().endswith((";", "{")):
            break
    joined = " ".join(statement)
    if any(FAILURE_SKIP_REASON_PATTERN.search(text) for _, text in SCRIPT_STRING_PATTERN.findall(joined)):
        return False
    for pattern in (SCRIPT_CONDITIONAL_SKIP_PATTERN, SCRIPT_ANY_CONDITION_SKIP_PATTERN,
                    SCRIPT_ANY_CONDITION_FIRST_ARGUMENT_PATTERN):
        match = pattern.search(joined)
        if match and match.start() < len(line):
            return True
    return ".skip" in line and bool(SCRIPT_TERNARY_SKIP_PATTERN.search(" ".join(source_lines[max(number - 2, 0):number + 1])))


SCRIPT_STRING_PATTERN = re.compile(r"(['\"`])(.*?)\1")


# the comment above a skipped test says it stays skipped on purpose: /** DON'T COMMIT THIS WITHOUT THE "SKIP" COMMAND */
SCRIPT_INTENDED_SKIP_COMMENT_PATTERN = re.compile(r"\bskip|\bmanual|\bby hand\b|\brun (?:it )?locally\b|\bon demand\b",
                                                  re.IGNORECASE)


def is_script_utility(source_lines, line_number):
    """test.skip('seed alignment test document', ...) under a comment that says it is run by hand and stays skipped
    (/** Used to download the images ... DON'T COMMIT THIS WITHOUT THE "SKIP" COMMAND. */): a script kept in the test
    file, not a test that was made green. A comment that names a failure (broken, flaky, fix later) stays reported."""
    comment = []
    for previous in range(line_number - 2, max(line_number - 12, -1), -1):
        text = source_lines[previous].strip()
        if not text.startswith(COMMENT_LINE_STARTS):
            break
        comment.append(text)
    text = " ".join(comment)
    return bool(SCRIPT_INTENDED_SKIP_COMMENT_PATTERN.search(text)) and not is_failure_reason(text)


KNOWN_BUG_LIST_PATTERN = re.compile(r"(bug|known|issue)[^/]*\.md$", re.IGNORECASE)


@functools.lru_cache(maxsize=None)
def known_bug_list_texts():
    """Texts of the Markdown lists of known bugs in the repository (KNOWN_BUGS.md, known-issues.md)."""
    names = [name for name in (run_git(["ls-files", "*.md"]) or "").splitlines() if KNOWN_BUG_LIST_PATTERN.search(name)]
    return tuple((name, read_text(name) or "") for name in names)


def documented_known_bug(title, file_path):
    """A skipped test whose title or file is written in a list of known bugs (KNOWN_BUGS.md: «Tests:
    `tests/files/viewer.spec.ts`»): the skip has a reason the team keeps."""
    for list_name, text in known_bug_list_texts():
        folder = os.path.dirname(list_name)
        relative = os.path.relpath(file_path, folder).replace(os.sep, "/") if folder else file_path
        if (title and len(title) >= 12 and title in text) or (not relative.startswith("..") and relative in text):
            return True
    return False


MAXIMUM_COMMENT_LOOKBACK_LINES = 6


def ticket_comment_above(source_lines, line_number):
    """A comment right above the skip, among its decorators, names a ticket (# TODO(efried): Bug #1784020 over
    @unittest.expectedFailure): the known failure is tracked."""
    for previous in range(line_number - 2, max(line_number - 2 - MAXIMUM_COMMENT_LOOKBACK_LINES, -1), -1):
        text = source_lines[previous].strip()
        if text.startswith(COMMENT_LINE_STARTS):
            if SKIP_TICKET_PATTERN.search(text):
                return True
        elif not text.startswith("@"):
            return False
    return False


# Modules that export it, test, describe and their fit/xit forms; a bare global name is the framework's too
TEST_FRAMEWORK_MODULES = {"vitest", "@jest/globals", "jest", "mocha", "jasmine", "bun:test", "node:test",
                          "@playwright/test", "@testing-library/jest-dom"}
SCRIPT_BARE_TEST_NAME_PATTERN = re.compile(r"(?<![.\w$])([fx](?:it|test|describe))(\()")


def without_own_test_names(line, source_text):
    """The line with fit(...), xit(...) and the like left out where the file binds that name itself (const fit =
    countChipsThatFit, function fit(), an import from its own module): a call of a project function, not the focused
    or skipped test of Jest, Jasmine or Mocha."""
    def replace(match):
        origin = script_name_origin(source_text, match.group(1))
        framework = origin == "global" or origin[len("import:"):] in TEST_FRAMEWORK_MODULES
        return match.group(0) if framework else "_" + match.group(1) + match.group(2)
    return SCRIPT_BARE_TEST_NAME_PATTERN.sub(replace, line)


def check_test_file(file_path, changed_lines, findings, base_commit=None):
    """Skip and xfail markers the branch adds: a red test made "green" by skipping it."""
    language = TEST_LANGUAGE_BY_SUFFIX.get(os.path.splitext(file_path)[1], "javascript")
    source_text = read_text(file_path)
    source_lines = source_lines_of(source_text)
    base_text = read_base_version(base_commit, file_path) if base_commit else None
    text_lines, policy_lines, test_names, for_good = set(), set(), {}, set()
    if language == "python":
        syntax_tree = parsed_repository_file(file_path)
        if syntax_tree is not None:
            text_lines, policy_lines = docstring_line_numbers(syntax_tree), policy_skip_line_numbers(syntax_tree)
            text_lines |= {line for node in ast.walk(syntax_tree) if isinstance(node, (ast.Constant, ast.JoinedStr)) and node.end_lineno > node.lineno
                           and (isinstance(node, ast.JoinedStr) or isinstance(node.value, str))
                           for line in range(node.lineno + 1, node.end_lineno + 1)}   # a test file written out as a text
            # not checked: an environment skip (an optional dependency, the database backend)
            text_lines |= optional_dependency_skip_lines(syntax_tree) | database_skip_lines(syntax_tree, file_path) \
                | explained_skip_lines(syntax_tree) | inherited_skip_lines(syntax_tree) | selecting_skip_lines(syntax_tree) | quoted_skip_lines(syntax_tree, source_lines)
            test_names, for_good = python_test_names_by_line(syntax_tree), lines_skipped_for_good(syntax_tree, file_path)
            check_swallowed_asserts(file_path, syntax_tree, changed_lines, findings)
            check_mock_recursion(file_path, syntax_tree, changed_lines, findings)
        else:   # a Python 2 test file: @pytest.mark.skipif("sys.platform != 'linux2'") read from the line
            text_lines = {number for number, line in enumerate(source_lines, start=1)
                          if (match := PYTHON_TEXT_CONDITION_SKIP_PATTERN.search(line))
                          and not is_constant_condition(ast.Constant(match.group(3)), match.group(1), python2=True)}
    skip_pattern = TEST_SKIP_PATTERNS_BY_LANGUAGE[language][0][0]
    if language == "javascript":   # not checked: a skip by the platform or the environment (as the Python skips)
        environment_names = set(SCRIPT_ENVIRONMENT_NAME_PATTERN.findall(source_text))
        text_lines |= {number for number, line in enumerate(source_lines, start=1)
                       if SCRIPT_ENVIRONMENT_SKIP_PATTERN.search(line) or any(
                           name in environment_names for name in SCRIPT_SKIP_CONDITION_NAME_PATTERN.findall(line))
                       or conditional_skip_starts_here(source_lines, number)}
    for line_number in sorted(changed_lines - text_lines):
        if line_number > len(source_lines):
            continue
        line = source_lines[line_number - 1].strip()
        if line.startswith(COMMENT_LINE_STARTS + IMPORT_LINE_STARTS):
            continue
        if language == "javascript":
            line = without_own_test_names(line, source_text)
        if ticket_comment_above(source_lines, line_number):
            continue
        for pattern, message, fix_hint in TEST_SKIP_PATTERNS_BY_LANGUAGE[language]:
            if not pattern.search(line):   # nearly every line: the body of the test is not looked for
                continue
            if line_number in policy_lines:
                findings.add(CHECK, file_path, line_number, "TEST_SKIPPED", "a pytest hook or fixture skips tests.",
                             "confirm it selects tests by a rule (a marker, the environment), not to hide failing ones",
                             sub_rule="skip-hook")
                break
            if line_number in for_good:
                findings.add(CHECK, file_path, line_number, "TEST_SKIPPED", "the test is switched off for good: the skip has no condition, and its "
                             "reason is missing or says that something is broken.", "make the test pass, delete it with the behaviour it checked, "
                             "or name the ticket in the reason", sub_rule="skipped-for-good")
                break
            title_match = SCRIPT_TEST_TITLE_PATTERN.search(line)
            if language == "python":
                test_name, body_range = test_names.get(line_number, (None, (0, -1)))
            else:
                test_name = title_match and title_match.group(2)
                body_range = script_test_body_lines(source_lines, line_number)
            body_text = "\n".join(source_lines[body_range[0] - 1:body_range[1]])
            if pattern is skip_pattern and language == "javascript" \
                    and (documented_known_bug(test_name, file_path) or test_name and is_script_utility(source_lines, line_number)):
                break
            if pattern is skip_pattern and is_new_test(test_name, body_text, base_text):
                findings.add(CHECK, file_path, line_number, "TEST_SKIPPED", "a new test is added skipped (skip, fixme, "
                             "xfail): it runs nothing yet.", "confirm the reason (a known bug with a ticket) or make "
                             "it pass in this branch", sub_rule="new-test-skipped")
                break
            findings.add(BLOCKING, file_path, line_number, "TEST_SKIPPED", message, fix_hint.format(allow_command("TEST_SKIPPED", "<file>:<line>")),
                         sub_rule=sub_rule_of("TEST_SKIPPED", "skip" if pattern is skip_pattern else "only"))
            break


# except clauses that catch the failure of a check: assertion -> AssertionError and its bases, outcome -> BaseException
ASSERTION_CATCHING_NAMES = {"AssertionError", "Exception", "BaseException"}
OUTCOME_CATCHING_NAMES = {"BaseException"}
# Calls of an except block that leave no trace of the failure: logging, print, a skip of the test
SILENT_CALL_NAMES = {"print", "debug", "info", "warning", "warn", "error", "exception", "critical", "log", "print_exc",
                     "print_exception", "skip", "skipTest", "xfail"}


def caught_names(handler):
    """Last names of the exception classes of an except clause; None for a bare except."""
    if handler.type is None:
        return None
    types = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    return {item.attr if isinstance(item, ast.Attribute) else getattr(item, "id", "") for item in types}


def is_silent_statement(statement):
    """pass, continue, ..., a text, or a call of logging, print or a skip: the failure leaves no trace."""
    if isinstance(statement, (ast.Pass, ast.Continue)):
        return True
    if not isinstance(statement, ast.Expr):
        return False
    if isinstance(statement.value, ast.Constant):
        return True
    function = statement.value.func if isinstance(statement.value, ast.Call) else None
    name = function.attr if isinstance(function, ast.Attribute) else getattr(function, "id", "")
    return name in SILENT_CALL_NAMES


def swallowing_handler(handler, check_kinds):
    """The except clause catches the failure of a check in the try and leaves no trace of it. A handler that keeps
    the error (errors.append(error), failure = error), returns a value or does other work hands the failure to
    the test in another way: a collector of a thread, a fake server, a fallback."""
    names = caught_names(handler)
    catches = names is None or ("assertion" in check_kinds and names & ASSERTION_CATCHING_NAMES) \
        or ("outcome" in check_kinds and names & OUTCOME_CATCHING_NAMES)
    return bool(catches) and all(is_silent_statement(statement) for statement in handler.body)


def names_assertion_error(handler):
    """except AssertionError (alone or in a tuple): the handler names the failure of the check itself."""
    return handler.type is not None and "AssertionError" in (caught_names(handler) or set())


def plain_dotted(node):
    """"a.b.c" of a Name or Attribute chain; None for anything else (a call, a subscript)."""
    names = []
    while isinstance(node, ast.Attribute):
        names.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    return ".".join([node.id] + names[::-1])


def module_aliases(syntax_tree):
    """{local name: dotted module path} of the imports of a file: import a.b as x, from a import b as x, import a."""
    aliases = {}
    for node in ast.walk(syntax_tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                aliases[alias.asname or alias.name.split(".")[0]] = alias.name if alias.asname else alias.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for alias in node.names:
                aliases[alias.asname or alias.name] = node.module + "." + alias.name
    return aliases


def patched_target(call, aliases):
    """(dotted target, side_effect node) of patch("a.b.c", side_effect=f) or patch.object(a.b, "c", side_effect=f),
    mocker.patch included; None when the call is no such patch or the target is not a plain text."""
    name = plain_dotted(call.func) or ""
    side_effect = next((keyword.value for keyword in call.keywords if keyword.arg == "side_effect"), None)
    if side_effect is None or not call.args:
        return None
    if name.split(".")[-1] == "patch" and isinstance(call.args[0], ast.Constant) and isinstance(call.args[0].value, str):
        return call.args[0].value, side_effect
    if name.endswith("patch.object") and len(call.args) > 1 and isinstance(call.args[1], ast.Constant) \
            and isinstance(call.args[1].value, str):
        owner = plain_dotted(call.args[0])
        if owner:
            head, _, rest = owner.partition(".")
            owner = aliases.get(head, head) + ("." + rest if rest else "")
            return owner + "." + call.args[1].value, side_effect
    return None


def quoted_skip_lines(syntax_tree, source_lines):
    """Lines whose marker stands inside a text on one line: self.assertFalse(matches("@unittest.skip")): a test of a tool that
    looks for markers. pytest.skip("reason") keeps its call outside of the text."""
    quoted, pattern = {}, TEST_SKIP_PATTERNS_BY_LANGUAGE["python"][0][0]
    for node in ast.walk(syntax_tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.end_lineno == node.lineno and pattern.search(node.value):
            quoted.setdefault(node.lineno, []).append((node.col_offset, node.end_col_offset))
    lines = set()
    for number, spans in quoted.items():
        rest = source_lines[number - 1].encode()   # the columns of the tree count bytes
        for start, end in spans:
            rest = rest[:start] + b" " * (end - start) + rest[end:]
        if not pattern.search(rest.decode(errors="replace").strip()):
            lines.add(number)
    return lines


def visible_functions(functions, node, parents):
    """Of the functions of one name those the name means at the node: of the nearest function around it that defines one, else of the
    module. def validate(...) inside another test, or a method, is another function."""
    def scope_of(item):
        above = parents.get(item)
        while above is not None and not isinstance(above, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)):
            above = parents.get(above)
        return above
    scope = scope_of(node)
    while scope is not None:
        found = [one for one in functions if scope_of(one) is scope]
        if found and not isinstance(scope, ast.ClassDef):
            return found
        scope = scope_of(scope)
    return []


def check_mock_recursion(file_path, syntax_tree, changed_lines, findings):
    """patch("a.b.c", side_effect=f) where f (or a lambda) calls a.b.c through the module: under the patch that name is
    the mock itself, so f calls itself again, endlessly (with a sleep in f the test hangs and the
    model spends an hour on a «deadlock» in the code). A name imported with from a.b import c is bound to the real
    function and is no recursion."""
    aliases = module_aliases(syntax_tree)
    functions, parents = {}, None
    for node in ast.walk(syntax_tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions.setdefault(node.name, []).append(node)
    for call in ast.walk(syntax_tree):
        found = patched_target(call, aliases) if isinstance(call, ast.Call) else None
        if not found:
            continue
        target, side_effect = found
        if isinstance(side_effect, ast.Lambda):
            bodies = [side_effect]
        elif isinstance(side_effect, ast.Name):
            if side_effect.id not in functions:
                continue
            parents = parents or build_parent_map(syntax_tree)
            bodies = visible_functions(functions[side_effect.id], call, parents)
        else:
            continue
        for body in bodies:
            for inner in ast.walk(body):
                dotted = plain_dotted(inner.func) if isinstance(inner, ast.Call) else None
                if not dotted or "." not in dotted:
                    continue
                head, _, rest = dotted.partition(".")
                if aliases.get(head, head) + "." + rest != target:
                    continue
                if not changed_lines.intersection({call.lineno, inner.lineno}):
                    continue
                findings.add(BLOCKING, file_path, inner.lineno, "MOCK_RECURSION",
                             "the side_effect of the patch of {} on line {} calls {} itself: under the patch that "
                             "name is the mock, so the call runs the side_effect again, endlessly (RecursionError, or "
                             "a hung test when it sleeps).".format(target, call.lineno, dotted),
                             "keep the real function in a variable before the patch (real = {}) and call that "
                             "variable in the side_effect".format(dotted),
                             sub_rule=sub_rule_of("MOCK_RECURSION", "patch"))


def guards_work_of_a_helper(try_node, checks, test_lines):
    """Outside of a test, and the try goes on to work after its last check: drop_zones() asserts that the zone is there, deletes
    it and logs "nothing to delete". There the assert asks, it checks no result."""
    if try_node.lineno in test_lines:
        return False
    last_line = max(node.end_lineno for node, _ in checks)
    return any(isinstance(node, ast.stmt) and node.lineno > last_line and not is_silent_statement(node)
               for node in walk_same_scope(try_node.body))


def is_told_by_a_flag(try_node, syntax_tree):
    """valid = False; try: assert ...; valid = True; except AssertionError: pass; return valid: the last thing the try does is to
    write down that nothing failed, and what comes after it reads that. A log line or a print of it decides nothing."""
    last = (try_node.orelse or try_node.body)[-1]
    if not isinstance(last, ast.Assign) or len(last.targets) != 1 or not isinstance(last.value, ast.Constant) or not isinstance(last.targets[0], (ast.Name, ast.Attribute, ast.Subscript)):
        return False
    target = last.targets[0]
    around = [node for node in ast.walk(syntax_tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
              and node.lineno <= try_node.lineno and node.end_lineno >= try_node.end_lineno]
    outer, inner = (choose(around, key=lambda node: node.lineno, default=syntax_tree) for choose in (min, max))
    shared = {name for node in ast.walk(inner) if isinstance(node, (ast.Nonlocal, ast.Global)) for name in node.names}
    scope = inner if isinstance(target, ast.Name) and target.id not in shared else outer
    if isinstance(target, ast.Name) and target.id in names_taken_by(scope):
        return False
    places = places_of_a_flag(target, scope)
    return is_other_before(try_node, target, last.value, scope, places) and is_read_after(try_node, last, scope, places)


def names_taken_by(function):
    arguments = getattr(function, "args", None)
    return {node.arg for node in ast.walk(arguments) if isinstance(node, ast.arg)} if arguments is not None else set()


def places_of_a_flag(target, scope):
    """Every place of it in the scope, without the functions inside that have a parameter of that name."""
    text, found, pending = node_source(target), [], [scope]
    while pending:
        node = pending.pop()
        if node.__class__ is target.__class__ and node_source(node) == text:
            found.append(node)
        pending.extend(child for child in ast.iter_child_nodes(node) if not (
            isinstance(target, ast.Name) and isinstance(child, NESTED_SCOPE_NODES) and target.id in names_taken_by(child)))
    return found


def is_other_before(try_node, target, value, scope, places):
    """The flag says something else when the assert fails: above the try it got another value, or none at all. valid = True above the try and
    again as its last line says the same either way."""
    stores = [node for node in places if isinstance(node.ctx, ast.Store) and node.lineno < try_node.lineno]
    if not stores:
        return not isinstance(target, ast.Attribute)      # self.valid may have got it in setUp()
    nearest = max(stores, key=lambda node: node.lineno)
    given = [node.value for node in ast.walk(scope) if isinstance(node, ast.Assign) and nearest in node.targets or isinstance(node, ast.AnnAssign) and node.target is nearest]
    return bool(given) and given[0] is not None and node_source(given[0]) != node_source(value)


def is_read_after(try_node, last, scope, places):
    """The next thing that happens to it is a read that decides something. In a loop around the try the condition of the loop comes after it too."""
    silent = {id(inner) for node in ast.walk(scope) if isinstance(node, ast.stmt) and only_says_it(node) for inner in ast.walk(node)}
    told = [node for node in places if id(node) not in silent or not isinstance(node.ctx, ast.Load)]
    if any(isinstance(node, ast.While) and node.lineno < try_node.lineno and node.end_lineno >= try_node.end_lineno
           and any(inner in told for inner in ast.walk(node.test)) for node in ast.walk(scope)):
        return True
    later = sorted((node.lineno, not isinstance(node.ctx, ast.Load)) for node in told if node.lineno > last.end_lineno)
    if not later or later[0][1]:
        return False
    # ok = False; for case in cases: try: assert ...; ok = True: one case that passes hides the others
    loops = [node for node in ast.walk(scope) if isinstance(node, (ast.For, ast.AsyncFor, ast.While)) and node.lineno < try_node.lineno and node.end_lineno >= try_node.end_lineno]
    inside = max(loops, key=lambda node: node.lineno, default=None)
    return inside is None or later[0][0] <= inside.end_lineno or any(isinstance(node.ctx, ast.Store) and inside.lineno < node.lineno < try_node.lineno for node in places)


def only_says_it(statement):
    """print(valid), if valid: print("ok"), if not valid: return, word = "PASS" if valid else "FAIL": the test passes all the same."""
    return is_silent_statement(statement) or isinstance(statement, ast.Assign) or isinstance(statement, ast.Return) and statement.value is None or isinstance(statement, ast.If) and all(map(only_says_it, statement.body + statement.orelse))


def check_swallowed_asserts(file_path, syntax_tree, changed_lines, findings):
    """An assert inside try whose except catches AssertionError (or Exception, BaseException, bare) and only
    passes, logs or skips: a failing assert is swallowed and the test passes (ASSERT_SWALLOWED_CHECK)."""
    check_mode = read_check_mode("ASSERT_SWALLOWED_CHECK")
    if check_mode == SETTING_OFF:
        return
    severity = BLOCKING if check_mode == SETTING_BLOCK else CHECK
    try_types = tuple(getattr(ast, name) for name in ("Try", "TryStar") if hasattr(ast, name))
    test_lines = {line for node in ast.walk(syntax_tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                  and node.name.startswith("test") for line in range(node.lineno, node.end_lineno + 1)}
    for try_node in ast.walk(syntax_tree):
        if not isinstance(try_node, try_types):
            continue
        checks = [(node, test_check_kind(node))
                  for node in walk_same_scope(try_node.body, NESTED_SCOPE_NODES + try_types)]
        checks = [(node, kind) for node, kind in checks if kind is not None]
        if not checks or guards_work_of_a_helper(try_node, checks, test_lines) or is_told_by_a_flag(try_node, syntax_tree):
            continue
        check_lines = {node.lineno for node, _ in checks}
        for handler in try_node.handlers:
            if not swallowing_handler(handler, {kind for _, kind in checks}):
                continue
            if not changed_lines.intersection(check_lines | set(range(handler.lineno, handler.end_lineno + 1))):
                continue
            caught = "a bare except" if handler.type is None else "except " + node_source(handler.type)
            form = "assertion" if names_assertion_error(handler) else "broad"
            findings.add(severity, file_path, handler.lineno, "ASSERT_SWALLOWED",
                         "{} catches the failure of the assert on line {} and only passes, logs or skips: the test "
                         "passes when the assert fails.".format(caught, min(check_lines)),
                         "keep the assert outside the try, or catch only the exact error the code under test raises; "
                         "an expected error: pytest.raises(...) or self.assertRaises(...)",
                         sub_rule=sub_rule_of("ASSERT_SWALLOWED", form))
