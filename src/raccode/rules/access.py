"""Access to objects, secrets, request data in logs, fields a client may write."""
import codecs
import collections
import math
import os
import re
import unicodedata

from raccode.core import (
    BLOCKING, CHECK, COMMENT_LINE_STARTS, DOUBTED, IMPORT_LINE_STARTS, is_test_file, read_text, source_lines_of, sub_rule_of,
)
from raccode import owner_fields
from raccode.access_doubts import read_doubts
from raccode.guards import CHOOSES_RIGHTS
from raccode.hidden_rows import fills_a_narrowed_form, generic_read, kept_row, misses_visibility
from raccode.open_links import form_links, serializer_links, written_link
from raccode.row_access import beside_the_check, first_use, is_out_of_play, names_its_user, open_helper, open_read, shown_by
from raccode.logged_body import body_proof, is_private_name
from raccode.logged_objects import given_back
from raccode.secret_names import HOLDS_SECRET_NAMES_PATTERN, LOG_SECRET_WORD_PATTERN, NOT_SECRET_NAME_PATTERN, TOKEN_QUALIFIER_PATTERN, is_log_secret_name
from raccode.serializer_input import possible_fields
from raccode.shared import project_model
from raccode.syntax import (
    ast, attribute_chain, build_parent_map, called_name, class_base_names, decorator_name, is_literal_text,
    iterate_functions, keyword_value, node_line_range, node_source, own_nodes, parameter_names,
    subscript_key,
)
from raccode.index import (
    MAX_MODEL_PARENT_DEPTH, MODEL_KEY_MARK, OWNER_FIELD_NAMES, RELATION_FIELD_KINDS, TENANT_PATTERN,
    parsed_repository_file,
)
from raccode.facts import (
    BROWSER_TEST_FOLDER_PATTERN, HTTP_LIBRARIES, HTTP_METHODS, MANAGER_CALL_CHAIN_LENGTH, OBJECT_KEY_LOOKUPS,
    OBJECT_SHORTCUT_NAME, REQUEST_DATA_ATTRIBUTES, REQUEST_INPUT_NAMES,
    VALUE_CONVERSION_CALLS, VIEW_REQUEST_PARAMETER, chain_keywords, changed_functions, docstring_line_numbers,
    is_command_line_program, is_dev_settings_file, is_library_model_field, is_logging_call,
    is_rehearsal_script, is_view_class, model_label, model_managers, name_uses, queried_model, user_owner_fields,
)
from raccode.endpoints import (
    PROTECTED_FIELD_CLASSES, WRITE_VIEW_METHODS, is_drf_allow_any, mentions_current_user,
    public_endpoint_evidence, repository_class_nodes,
)


def manager_class_scopes(manager_name, repository_index, depth=0):
    """The manager class or one of its bases narrows its rows to an account in get_queryset (manager_scopes_rows)."""
    if manager_name in repository_index.scoped_managers:
        return True
    if manager_name not in repository_index.managers or depth > MAX_MODEL_PARENT_DEPTH:
        return False
    return any(manager_class_scopes(base.split(".")[-1], repository_index, depth + 1)
               for base in repository_index.managers[manager_name][0])


def lookup_through_scoped_manager(call_node, model_name, repository_index):
    """Workflow.objects.get(id=...) where objects = WorkflowModelManager() and that manager filters by the
    organization of the request in get_queryset."""
    chain = attribute_chain(call_node)
    if len(chain) < 3 or not model_name:
        return False
    manager = model_managers(model_name, repository_index).get(chain[1])
    return bool(manager) and manager_class_scopes(manager, repository_index)


# A view that names its own permission (not only "logged in") checks access before the lookup: plane allow_permission
GENERIC_PERMISSION_NAMES = {"IsAuthenticated", "IsAuthenticatedOrReadOnly", "AllowAny", "BasePermission", "object"}
PERMISSION_DECORATOR_PATTERN = re.compile(r"(?i)permission|role")
MODEL_PERMISSION_DECORATORS = {"permission_required", "login_required", "permission_classes"}
MEMBERSHIP_LOOKUP_PARTS = {"member", "members"}   # project__project_projectmember__member=...
USER_PARAMETER_NAMES = {"user", "request", "owner", "author", "account", "current_user", "actor", "member"}
ID_PARAMETER_PATTERN = re.compile(r"(^|_)(id|ids|pk|pks)$")
OWNER_SERIALIZER_FIELDS = set(OWNER_FIELD_NAMES) | {"organization"}
OBJECT_QUERY_METHODS = {"get", "filter"}
OBJECT_PERMISSION_CALLS = {"check_object_permissions", "has_object_permission", "has_perm"}
# the model's own access check for the user: task.has_permission(user), page.permissions_for_user(request.user),
# policy.user_has_permission(request.user, "change") (wagtail)
OBJECT_ACCESS_METHOD_PATTERN = re.compile(r"^(?:has_permission|permissions_for_user|user_has_(?:any_)?permissions?|user_can_\w+)$")
# for fn in hooks.get_hooks("before_serve_document"): access rules plugged in as hooks (wagtail collection restrictions)
ACCESS_HOOK_PATTERN = re.compile(r"^before_serve\w*$|^\w*permission\w*$")
STAFF_ONLY_PATTERN = re.compile(r"(?i)admin|staff|superuser")
REQUEST_PAYLOAD_ATTRIBUTES = {"data", "POST", "GET", "body", "query_params", "headers", "META", "FILES"}
SERIALIZER_PAYLOAD_NAMES = {"validated_data", "initial_data"}
NARROWING_METHODS = {"get", "getlist", "pop", "keys"}   # one field of the payload, not all of it
SECRET_NAME_PATTERN = re.compile(
    r"(?i)(api_?key|secret|token|password|passwd|webhook|bearer|private_?key|access_?key|auth(?!or))")
MINIMUM_SECRET_LENGTH = 12
SECRET_MASK_LENGTH = 4
SETTING_NAME_VALUE_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]*$")
WORDS_VALUE_PATTERN = re.compile(r"^[A-Za-z]+[0-9]{0,2}([_\-.:/@][A-Za-z]+[0-9]{0,2})*$")   # names, dotted paths
URL_VALUE_PATTERN = re.compile(r"^(https?://|/)")
URL_CREDENTIALS_PATTERN = re.compile(r"(?i)//[^/@\s:]+:[^/@\s]+@|[?&](api_?key|key|token|secret|password)=[^&\s]+")
KNOWN_SECRET_PATTERN = re.compile(
    # provider formats of the gitleaks rules (MIT): a finding whatever the name, the path filters aside
    r"\b(sk_live_|sk_test_|rk_live_|xox[abposr]-|gh[pousr]_|github_pat_|glpat-|AKIA)[A-Za-z0-9\-_]{{{0},}}"
    r"|-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----\s*[A-Za-z0-9+/=]{{20,}}"   # with its body
    r"|hooks\.slack\.com/services/[A-Za-z0-9/]{{{0},}}"
    r"|^Bearer\s+[A-Za-z0-9\-_.=+/]{{{0},}}".format(MINIMUM_SECRET_LENGTH))


def iterate_view_functions(syntax_tree):
    """(function, class or None) of methods of view classes and module functions whose first parameter is request."""
    for node in syntax_tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and parameter_names(node)[:1] == [VIEW_REQUEST_PARAMETER]:
            yield node, None
        elif isinstance(node, ast.ClassDef) and is_view_class(node):
            for statement in node.body:
                if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    yield statement, node


STAFF_ONLY_BASE_PATTERN = re.compile(r"(?i)(admin|staff|superuser)\w*(required|permission|only)")


def is_staff_only(function_node, class_node):
    """permission_classes of the class, a base mixin (AdministratorPermissionRequiredMixin) or the decorators of the
    method name an admin or staff permission."""
    nodes = decorators_of_the_action(function_node, class_node)
    if class_node is not None and any(STAFF_ONLY_BASE_PATTERN.search(base) for base in class_base_names(class_node)):
        return True
    if class_node is not None and not has_own_permissions(function_node, class_node):
        nodes += [statement.value for statement in class_node.body if isinstance(statement, ast.Assign)
                  and any(isinstance(target, ast.Name) and target.id == "permission_classes" for target in statement.targets)]
    return any(map(names_staff_only, nodes))


def names_staff_only(node):
    """IsAdminUser in the expression; "IsAdminUser | IsOwner" lets others in as well, "~IsAdminUser" lets in everybody else."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return names_staff_only(node.left) and names_staff_only(node.right)
    if isinstance(node, (ast.Name, ast.Attribute)):
        return bool(STAFF_ONLY_PATTERN.search(".".join(attribute_chain(node))))
    return not (isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Invert)) and any(map(names_staff_only, ast.iter_child_nodes(node)))


def decorators_of_the_action(function_node, class_node):
    """The decorators of a method and, for @stats.mapping.post, those of the action stats whose rights it has."""
    found = list(function_node.decorator_list)
    chains = [attribute_chain(node) for node in found if isinstance(node, ast.Attribute)] if class_node is not None else []
    names = {chain[0] for chain in chains if len(chain) == 3 and chain[1] == "mapping"}
    return found + [node for statement in class_node.body if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and statement.name in names
                    for node in statement.decorator_list if isinstance(node, ast.Call) and decorator_name(node) in ("action", "detail_route", "list_route")] if names else found


def has_own_permissions(function_node, class_node):
    """@action(permission_classes=[...]): for this method they stand in place of those of the class, unless the class chooses them by code."""
    return any(isinstance(call, ast.Call) and decorator_name(call) in ("action", "detail_route", "list_route") and any(
        keyword.arg == "permission_classes" for keyword in call.keywords) for call in decorators_of_the_action(function_node, class_node)) and not any(
            isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and statement.name in CHOOSES_RIGHTS for statement in class_node.body)


def named_permissions(node):
    """The last names: IsOwner of permissions.IsOwner. The module says nothing about the right."""
    inner = {id(item.value) for item in ast.walk(node) if isinstance(item, ast.Attribute)}
    return {item.attr if isinstance(item, ast.Attribute) else item.id for item in ast.walk(node)
            if isinstance(item, (ast.Name, ast.Attribute)) and id(item) not in inner}


# @allow_write_foirequest, @can_edit_project, @require_team_member: a decorator of the project named after the model
# with a verb of access loads the object from the URL and checks the user's right to it before the view runs
ACCESS_DECORATOR_VERB_PATTERN = re.compile(r"(?i)^(?:allow|can|check|require|requires|ensure|verify|must)_")


def guarded_by_model_decorator(function_node, model_names):
    """A decorator of the view whose name starts with a verb of access and names one of the models: froide's
    @allow_write_or_moderate_foirequest before FoiMessage.objects.filter(request=foirequest)."""
    names = {model_label(name).split(".")[-1].lower().replace("_", "") for name in model_names if name}
    for decorator in function_node.decorator_list:
        name = decorator_name(decorator)
        if ACCESS_DECORATOR_VERB_PATTERN.search(name) and any(
                model and model in name.lower().replace("_", "") for model in names):
            return True
    return False


def has_permission_guard(function_node, class_node):
    """The method or its class names a permission of its own, not only IsAuthenticated: @allow_permission(...),
    @permission_classes([ProjectMemberPermission]), permission_classes = [ProjectEntityPermission]."""
    for decorator in function_node.decorator_list:
        name = decorator_name(decorator)
        if name == "permission_classes" and isinstance(decorator, ast.Call) and \
                named_permissions(decorator) - GENERIC_PERMISSION_NAMES - {name}:
            return True
        if PERMISSION_DECORATOR_PATTERN.search(name) and name not in MODEL_PERMISSION_DECORATORS:
            return True
    if class_node is None or has_own_permissions(function_node, class_node):
        return False
    return any(isinstance(statement, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "permission_classes"
                                                         for target in statement.targets)
               and named_permissions(statement.value) - GENERIC_PERMISSION_NAMES for statement in class_node.body)


def grants_model_permission(function_node, model_name):
    """@permission_required("app.change_model") (or a list of them) on the function names a default Django permission
    (add, change, delete, view) of the looked-up model: a right over every row of the table, granted on purpose (staff
    tools). A custom permission (app.view_own_model, app.access_model) may cover only own rows: not this fact."""
    short_name = model_name.rsplit(MODEL_KEY_MARK, 1)[-1].rsplit(".", 1)[-1].lower()
    for decorator in function_node.decorator_list:
        if not (isinstance(decorator, ast.Call) and decorator_name(decorator) == "permission_required"):
            continue
        names = [item.value for argument in decorator.args for item in ast.walk(argument) if is_literal_text(item)]
        if names and all(re.fullmatch(r"[\w.]*\.(?:add|change|delete|view)_{}".format(re.escape(short_name)), name) for name in names):
            return True
    return False


def query_chain_top(call_node, parents):
    """The last call of Model.objects.filter(...).filter(...).first(): the filters of the whole chain."""
    node = call_node
    while True:
        attribute = parents.get(node)
        call = parents.get(attribute)
        if not (isinstance(attribute, ast.Attribute) and attribute.value is node and isinstance(call, ast.Call)
                and call.func is attribute):
            return node
        node = call


def chain_scoped_to_user(top_call, scope):
    """The conditions of the chain keep the rows to the user (query_scope), or it filters by the tenant of the request
    or by membership (project__project_projectmember__member)."""
    keywords = narrowing_keywords(top_call)
    return scope == SCOPED or hands_user_to_chain(top_call) or scoped_by_request_tenant(keywords) or any(
        keyword.arg and MEMBERSHIP_LOOKUP_PARTS.intersection(keyword.arg.split("__")) for keyword in keywords)


def hands_user_to_chain(top_call):
    """A call of the chain gets the user as an argument: PersonGroup.objects.owned_by(user).filter(pk=group_id), the
    manager's method narrows the rows to the user before the lookup by id."""
    call = top_call
    while isinstance(call, ast.Call):
        if any(isinstance(argument, ast.Name) and argument.id in USER_PARAMETER_NAMES for argument in call.args):
            return True
        call = call.func.value if isinstance(call.func, ast.Attribute) else None
    return False


def scoped_by_request_tenant(keywords):
    """organizer=self.request.organizer: the lookup is narrowed by the tenant a middleware put on the request after
    checking the user's access (pretix request.organizer / request.event), not by a value the client sends."""
    for keyword in keywords:
        chain = attribute_chain(keyword.value) if isinstance(keyword.value, ast.Attribute) else []
        if keyword.arg and chain[-2:-1] == [VIEW_REQUEST_PARAMETER] and chain[-1] == keyword.arg.split("__")[0] \
                and chain[-1] not in REQUEST_PAYLOAD_ATTRIBUTES | REQUEST_INPUT_NAMES:
            return True
    return False


def checks_object_owner(function_node):
    """The function compares something with request.user (or a variable holding it) or calls an object permission
    check."""
    user_names = {target.id for node in own_nodes(function_node) if isinstance(node, ast.Assign)
                  and mentions_current_user(node.value) for target in node.targets if isinstance(target, ast.Name)}
    for node in own_nodes(function_node):
        if isinstance(node, ast.Compare) and (mentions_current_user(node) or any(
                isinstance(item, ast.Name) and item.id in user_names for item in ast.walk(node))):
            return True
        if isinstance(node, ast.Call) and called_name(node) in OBJECT_PERMISSION_CALLS:
            return True
        # task.project.has_permission(request.user) / task.has_permission(user): the model's own access check for
        # the user (a permission class's has_permission(request, view) gets the request, not the user)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and OBJECT_ACCESS_METHOD_PATTERN.match(node.func.attr) \
                and any(mentions_current_user(argument) or isinstance(argument, ast.Name) and argument.id in user_names
                        for argument in node.args):
            return True
        if isinstance(node, ast.Call) and called_name(node) == "get_hooks" and node.args \
                and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str) \
                and ACCESS_HOOK_PATTERN.match(node.args[0].value):
            return True
    return False


def checked_by_callers(function_node, class_node):
    """A helper of the class (self.delete_draft(draft_id, ...)) whose every caller in the class looks up the object by
    the same id and checks its owner before the call: the id reaching the helper is already checked."""
    if class_node is None:
        return False
    parameters = parameter_names(function_node)
    calls = []
    for method in class_node.body:
        if not isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)) or method is function_node:
            continue
        for node in own_nodes(method):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                    and node.func.attr == function_node.name and attribute_chain(node.func.value) == ["self"]:
                calls.append((method, node))
    if not calls:
        return False
    for method, call in calls:
        passed = {argument.id for argument in call.args if isinstance(argument, ast.Name)}
        passed |= {keyword.value.id for keyword in call.keywords if keyword.arg in parameters
                   and isinstance(keyword.value, ast.Name)}
        looked_up = {keyword.value.id for node in own_nodes(method) if isinstance(node, ast.Call)
                     for keyword in node.keywords if keyword.arg in OBJECT_KEY_LOOKUPS and isinstance(keyword.value, ast.Name)
                     and node.lineno < call.lineno}
        if not (passed & looked_up and checks_object_owner(method)):
            return False
    return True


def is_request_value(node, view_parameters):
    """A value the client sends: a parameter of the view (pk from the URL), request data or self.kwargs."""
    if isinstance(node, ast.Call) and called_name(node) in VALUE_CONVERSION_CALLS and node.args:
        node = node.args[0]
    if isinstance(node, ast.Name):
        return node.id in view_parameters
    return bool(REQUEST_INPUT_NAMES.intersection(attribute_chain(node)))


def unscoped_object_lookup(call_node, view_parameters):
    """Model of Model.objects.get/filter(pk=<from the request>) or get_object_or_404(Model, pk=...) whose lookups do
    not name the current user; empty when the lookup is scoped or is not one of these."""
    chain = attribute_chain(call_node)
    name = called_name(call_node)
    if name == OBJECT_SHORTCUT_NAME and call_node.args and isinstance(call_node.args[0], ast.Name):
        model_name, positional = call_node.args[0].id, call_node.args[1:]
    elif name in OBJECT_QUERY_METHODS and len(chain) == MANAGER_CALL_CHAIN_LENGTH and chain[1] == "objects":
        model_name, positional = chain[0], call_node.args
    else:
        return ""
    if positional or mentions_current_user(call_node) or scoped_by_request_tenant(call_node.keywords):
        return ""
    if any(keyword.arg is None or keyword.arg.startswith(OWNER_FIELD_NAMES) for keyword in call_node.keywords):
        return ""
    key_values = [keyword.value for keyword in call_node.keywords if keyword.arg in OBJECT_KEY_LOOKUPS]
    return model_name if any(is_request_value(value, view_parameters) for value in key_values) else ""


# reads of a row that are wrong too often to be claimed: they keep their names, and ask
OPEN_ON_PURPOSE = {"OBJECT_NOT_FILTERED/" + name for name in ("kept-row-by-id", "view-get-by-id", "lookup-without-owner", "generic-view-any-row", "parent-not-checked")}

LINKS_BY_ID = {"meta-relation-any-row", "form-choice-any-row", "related-field-any-row", "written-id-any-row"}


def ask_instead(findings, file_path, line, doubts):
    """OBJECT_NOT_FILTERED just reported here, with something on the way that was not understood, becomes a question of its own: nothing is left out,
    nothing is claimed. A read of a row asks in any case: the project may show these rows to everybody. A link says what was not looked at."""
    last = findings.findings[-1] if findings.findings else None
    asked = findings.__dict__.setdefault("asked", [])   # a second read of the line is not reported again: its doubts do not belong to the first one
    if last is None or any(last is item for item in asked):
        return
    asked.append(last)
    if doubts and last[1:4] == (file_path, line, "OBJECT_NOT_FILTERED"):
        findings.findings.pop()
        findings.add(CHECK, file_path, line, "OBJECT_NOT_FILTERED", "{} ({}): {}".format(
            DOUBTED, "; ".join(dict.fromkeys(doubts[:MAXIMUM_DOUBTS])), last[4]), last[5], sub_rule=sub_rule_of("OBJECT_NOT_FILTERED", "unproven"))
        asked.append(findings.findings[-1])
    elif last[1:4] == (file_path, line, "OBJECT_NOT_FILTERED") and "OBJECT_NOT_FILTERED/" + last.sub_rule.rsplit("/", 1)[-1] in OPEN_ON_PURPOSE:
        findings.findings[-1] = last.replaced(severity=CHECK, message="{} (the rows may be open to everybody on purpose): {}".format(DOUBTED, last[4]))
        asked.append(findings.findings[-1])
    elif last[1:4] == (file_path, line, "OBJECT_NOT_FILTERED") and last.sub_rule.rsplit("/", 1)[-1] in LINKS_BY_ID:
        findings.findings[-1] = last.replaced(message="{} (what the link shows or changes of the other user was not looked at): {}".format(DOUBTED, last[4]))
        asked.append(findings.findings[-1])


def check_object_access(file_path, syntax_tree, changed_lines, repository_index, findings):
    """OBJECT_NOT_FILTERED: a view reads an object of a model that belongs to users by an id from the request only."""
    parents = build_parent_map(syntax_tree)
    for function_node, class_node in iterate_view_functions(syntax_tree):
        first_line, last_line = node_line_range(function_node)
        if not changed_lines.intersection(range(first_line, last_line + 1)):
            continue
        if checks_object_owner(function_node) or is_staff_only(function_node, class_node) \
                or has_permission_guard(function_node, class_node) or checked_by_callers(function_node, class_node) \
                or calls_user_access_check(function_node) or dispatch_checks_user(class_node):
            continue
        view_parameters = set(parameter_names(function_node)) - {"self", "cls", VIEW_REQUEST_PARAMETER}
        for node in own_nodes(function_node):
            if not (isinstance(node, ast.Call) and node.lineno in changed_lines):
                continue
            model_name = unscoped_object_lookup(node, view_parameters)
            top_call = query_chain_top(node, parents)
            if model_name and (chain_scoped_to_user(top_call, query_scope(top_call, (), view_parameters, function_node)[0])
                               or grants_model_permission(function_node, model_name)):
                continue   # @permission_required("shop.change_note"): a right over every Note
            if model_name and (has_job_decorator(function_node)
                               or lookup_through_scoped_manager(node, repository_index.model_for(model_name, file_path),
                                                                repository_index)
                               or narrowed_by_request_helper(function_node, query_chain_top(node, parents))
                               or narrowed_by_tenant_object(chain_keywords(query_chain_top(node, parents)), view_parameters)
                               or object_checked_after_lookup(function_node, query_chain_top(node, parents))
                               or narrowed_by_checked_parent(function_node, node)
                               or class_node is not None and is_open_by_design(class_node, file_path, repository_index)
                               or runs_as_background_job(function_node)):
                continue
            model = repository_index.model_for(model_name, file_path) if model_name else None
            owner_fields = sorted((set(OWNER_FIELD_NAMES).intersection(repository_index.model_field_index(model) or {})
                                   - repository_index.audit_fields(model))) if model else []
            if model and not owner_fields and beside_the_check(node, file_path) and open_read(node, file_path) and not is_out_of_play(node, file_path):
                findings.add(CHECK, file_path, node.lineno, "OBJECT_NOT_FILTERED",
                             "the check of this address looks at another part of it, and {0} is read by its own id: who may open the parent gets any {0}.".format(
                                 model_name),
                             "add the checked parent to the lookup, or check this object as well", sub_rule="parent-not-checked")
                ask_instead(findings, file_path, node.lineno, read_doubts(node, file_path))
            elif owner_fields and open_read(node, file_path) and not is_out_of_play(node, file_path) and not fills_a_narrowed_form(node, file_path):
                findings.add(BLOCKING, file_path, node.lineno, "OBJECT_NOT_FILTERED",
                             "{0} is read by an id from the request without {1}=request.user: any logged-in user "
                             "gets any {0} by its id.".format(model_name, owner_fields[0]),
                             "add {}=request.user to the lookup, or take the object from self.get_queryset() filtered "
                             "by the user".format(owner_fields[0]), sub_rule="view-get-by-id")
                ask_instead(findings, file_path, node.lineno, read_doubts(node, file_path))
            elif owner_fields and (first_use(node, file_path) or names_its_user(node, file_path)) and not is_out_of_play(node, file_path) and not fills_a_narrowed_form(node, file_path):
                findings.add(CHECK, file_path, node.lineno, "OBJECT_NOT_FILTERED",
                             "{0} has an owner ({1}) and is read by an id from the request without {1}=request.user, and no other code of the project "
                             "shows that its rows are open to everybody.".format(model_name, owner_fields[0]),
                             "add {}=request.user to the lookup when the rows are private".format(owner_fields[0]), sub_rule="first-read-by-id")
                ask_instead(findings, file_path, node.lineno, read_doubts(node, file_path))


MAXIMUM_DOUBTS = 3
REQUEST_PAYLOAD_PARTS = {"POST", "GET", "data", "query_params", "kwargs", "FILES", "body", "headers", "META"}


def is_request_scope_value(node):
    """request.space, self.request.user, request.user.team: what the server attached to the request (the tenant or
    the user of the session), not what the client sent (request.data, request.GET, URL kwargs)."""
    chain = attribute_chain(node)
    if chain[:1] == ["self"]:
        chain = chain[1:]
    return len(chain) >= 2 and chain[0] == "request" and chain[1] not in REQUEST_PAYLOAD_PARTS \
        and not isinstance(node, ast.Call)


# What a condition of a query says about the rows it keeps: only rows of the user, any row a client names by a value
# it sends (Q(pk=pk)), or neither (Q(is_public=True), Q(pk=pk, status="published"): the code decides which rows)
SCOPED, OPEN, NEUTRAL = "scoped", "open", "neutral"
EXCLUDE_METHOD = "exclude"
COMPUTING_METHODS = {"annotate", "alias"}
# the methods that keep every row: the user named there (a Prefetch, an Exists for is_liked) narrows nothing
NOT_NARROWING_METHODS = COMPUTING_METHODS | {"prefetch_related", "select_related", "order_by", "only", "defer", "extra",
                                           "values", "values_list", "aggregate", "update"}


def narrowing_keywords(call_node):
    """chain_keywords without the calls that do not narrow the rows to them: exclude(user=user), annotate(...)."""
    keywords, node = [], call_node
    while isinstance(node, ast.Call):
        if called_name(node) not in NOT_NARROWING_METHODS | {EXCLUDE_METHOD}:
            keywords += node.keywords
        node = node.func.value if isinstance(node.func, ast.Attribute) else None
    return keywords


def joined_scope(parts, is_or):
    """The scope of conditions joined by OR (one open branch opens the rows) or by AND (one scoped part keeps them)."""
    scopes = {scope for scope, _ in parts}
    open_keywords = [keyword for scope, keywords in parts if scope == OPEN for keyword in keywords]
    if is_or and OPEN in scopes:
        return OPEN, open_keywords
    if SCOPED in scopes:
        return SCOPED, []
    return (OPEN, open_keywords) if scopes == {OPEN} else (NEUTRAL, [])


class ConditionScope:
    """Reads the scope of the conditions of one query: SCOPED, OPEN or NEUTRAL, with the keywords that open the rows."""

    def __init__(self, owner_fields, outside_names, function_node):
        self.owner_fields = owner_fields
        self.outside_names = outside_names
        self.function_node = function_node
        self.user_annotations = set()   # annotate(is_member=Exists(...request.user...)): filter(is_member=True)

    def of_keyword(self, keyword):
        value = keyword.value
        if keyword.arg and keyword.arg.endswith("__isnull") and names_owner(keyword, self.owner_fields):
            # Q(space=request.space) | Q(space__isnull=False): the rows of every space; isnull=True: the common rows
            return (OPEN if isinstance(value, ast.Constant) and value.value is False else NEUTRAL), []
        from_url = isinstance(value, ast.Name) and value.id in self.outside_names   # get(self, request, user)
        if mentions_current_user(value) or is_user_value(value) and not from_url \
                or keyword.arg and keyword.arg.split("__")[0] in self.user_annotations:
            return SCOPED, []
        is_outside = outside_value(value, self.outside_names) and not is_request_scope_value(value)
        if not is_outside and names_owner(keyword, self.owner_fields):
            return SCOPED, []
        return (OPEN, [keyword]) if is_outside and keyword.arg not in SECRET_LOOKUP_NAMES else (NEUTRAL, [])

    def of_condition(self, node, seen=frozenset()):
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.BitOr, ast.BitAnd)):
            return joined_scope([self.of_condition(node.left, seen), self.of_condition(node.right, seen)],
                                isinstance(node.op, ast.BitOr))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Invert):
            return self.of_inverted(node.operand, seen)
        if isinstance(node, ast.Call) and called_name(node) == "Q":
            connector = keyword_value(node, "_connector")
            parts = [self.of_condition(argument, seen) for argument in node.args]
            parts += [self.of_keyword(keyword) for keyword in node.keywords if not (keyword.arg or "").startswith("_")]
            return joined_scope(parts, connector is not None and "OR" in ast.dump(connector))
        if isinstance(node, ast.Name) and node.id not in seen:
            return self.of_name(node.id, seen | {node.id})
        if query_model_name(node):
            return self.of_query(node)
        return (SCOPED if mentions_current_user(node) else NEUTRAL), []

    def of_inverted(self, node, seen):
        """~Q(user=request.user), exclude(user=request.user): the rows of the others; ~~Q(...) is Q(...) again."""
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Invert):
            return self.of_condition(node.operand, seen)
        return NEUTRAL, []

    def of_name(self, name, seen):
        """scope = Q(user=request.user), then scope |= Q(pk=pk) or scope.add(Q(pk=pk), Q.OR) in the function body; a
        branch of an if adds what its test allows (staff), so it is not read. Two assignments: not known."""
        scope = None
        for statement in self.function_node.body if self.function_node is not None else ():
            if isinstance(statement, ast.Assign) and any(isinstance(target, ast.Name) and target.id == name
                                                         for target in statement.targets):
                if scope is not None:
                    return NEUTRAL, []
                scope = self.of_condition(statement.value, seen)
            elif isinstance(statement, ast.AugAssign) and isinstance(statement.op, (ast.BitOr, ast.BitAnd)) \
                    and isinstance(statement.target, ast.Name) and statement.target.id == name and scope is not None:
                scope = joined_scope([scope, self.of_condition(statement.value, seen)],
                                     isinstance(statement.op, ast.BitOr))
            elif isinstance(statement, ast.Expr) and scope is not None and len(getattr(statement.value, "args", ())) == 2 \
                    and attribute_chain(statement.value) == [name, "add"]:
                added, connector = statement.value.args
                scope = joined_scope([scope, self.of_condition(added, seen)], "OR" in ast.dump(connector))
        return scope if scope is not None else (NEUTRAL, [])

    def of_query(self, top_call):
        calls, node = [], top_call
        while isinstance(node, ast.Call):
            calls.append(node)
            node = node.func.value if isinstance(node.func, ast.Attribute) else None
        parts = []
        for call in reversed(calls):   # an annotation is made before the filter that reads it
            name = called_name(call)
            if name in COMPUTING_METHODS:
                self.user_annotations.update(keyword.arg for keyword in call.keywords
                                             if keyword.arg and mentions_current_user(keyword.value))
            if name in NOT_NARROWING_METHODS:
                continue
            if name == EXCLUDE_METHOD:
                parts += [self.of_inverted(argument, frozenset()) for argument in call.args]
                continue
            parts += [self.of_condition(argument) for argument in call.args]
            parts += [self.of_keyword(keyword) for keyword in call.keywords if keyword.arg]
        open_keywords = [keyword for scope, keywords in parts if scope == OPEN for keyword in keywords]
        return (SCOPED, []) if SCOPED in {scope for scope, _ in parts} else (NEUTRAL, open_keywords)


def query_scope(top_call, owner_fields, outside_names, function_node):
    """(SCOPED or NEUTRAL, the keywords by which a client names any row) of the calls along a query chain.
    Q(user=request.user) | Q(pk=pk) is not scoped: the other branch gives any row by its id. Q(user=request.user) |
    Q(is_public=True) is: the code decides which rows of the others are open."""
    return ConditionScope(owner_fields, outside_names, function_node).of_query(top_call)


def query_model_name(node):
    """Post of Post.objects.filter(...)...: the node is a query written in place; empty for other nodes."""
    chain = attribute_chain(node) if isinstance(node, ast.Call) else []
    return chain[0] if len(chain) >= MANAGER_CALL_CHAIN_LENGTH and chain[1] == "objects" else ""


def outside_value(node, id_parameters):
    """A value from outside: request data, URL kwargs, validated data, or an id parameter of the function."""
    if isinstance(node, ast.Call) and called_name(node) in VALUE_CONVERSION_CALLS and node.args:
        node = node.args[0]
    if isinstance(node, ast.Name):
        return node.id in id_parameters or node.id in SERIALIZER_PAYLOAD_NAMES
    chain = attribute_chain(node)
    return bool((REQUEST_INPUT_NAMES | {"validated_data"}).intersection(chain))


def names_owner(keyword, owner_fields):
    """user=..., ticket__author=...: the lookup names an owner field of the model or of a parent."""
    parts = [part[:-3] if part.endswith("_id") else part for part in (keyword.arg or "").split("__")]
    return parts[0] in owner_fields or any(part in owner_fields or part in OWNER_FIELD_NAMES for part in parts[1:])


def is_scoped(keywords, owner_fields):
    """A lookup names the owner (user=..., ticket__author=...) or unpacks **kwargs."""
    return any(keyword.arg is None or names_owner(keyword, owner_fields) for keyword in keywords)


def narrowed_by_object(keywords, relation_fields, id_parameters):
    """filter(id=..., task=task): the lookup is narrowed by a related object the code already has."""
    for keyword in keywords:
        if keyword.arg and keyword.arg.split("__")[0] in relation_fields and isinstance(keyword.value, ast.Name) \
                and not outside_value(keyword.value, id_parameters):
            return True
    return False


def acting_functions(syntax_tree):
    """(function, class or None, its id parameters) of views and of functions that act for a user: they get a user
    or a request and an id."""
    seen, parent_by_node = set(), build_parent_map(syntax_tree)
    for function_node, class_node in iterate_view_functions(syntax_tree):
        seen.add(id(function_node))
        parameters = set(parameter_names(function_node)) - {"self", "cls", VIEW_REQUEST_PARAMETER}
        yield function_node, class_node, parameters, BLOCKING
    for qualified_name, function_node, _ in iterate_functions(syntax_tree):
        owner = parent_by_node.get(function_node)
        if id(function_node) in seen or isinstance(owner, ast.ClassDef) and any(
                base.endswith(("Admin", "Permission", "AdminSite")) for base in class_base_names(owner)):
            continue
        parameters = set(parameter_names(function_node))
        if parameters & USER_PARAMETER_NAMES:
            yield function_node, None, {name for name in parameters if ID_PARAMETER_PATTERN.search(name)}, CHECK


SECRET_LOOKUP_NAMES = {"secret", "token", "secret_key", "access_token"}
# check_can_view_workflow(page, request.user), permitted_document_ids(user), user_has_issue_permission(user.id, ...),
# self.validate_access_with_partial_perms(user=user, ...): an access check of the project for this user
USER_ACCESS_CALL_PATTERN = re.compile(r"(?i)permission|permitted|perms$|access|^check_can|^can_|^user_can")


def is_user_value(node):
    """request.user, request.user.id, user, self.user, owner_user: the user the code acts for."""
    if mentions_current_user(node):
        return True
    chain = attribute_chain(node)
    return bool(chain) and any(part == "user" or part.endswith("_user") for part in chain)


REFUSING_COMPARE_OPERATORS = (ast.NotEq, ast.IsNot, ast.NotIn)


JOB_DECORATOR_NAMES = {"shared_task", "task", "periodic_task", "job", "actor", "background", "db_task", "db_periodic_task"}


def has_job_decorator(function_node):
    """@shared_task, @app.task, @job (django-rq), @actor (dramatiq): a worker runs the function; a request parameter
    of it is the task's own request context (error_callback(request, exc, tb, rule_id)), not a client's request."""
    return any(JOB_DECORATOR_NAMES & set(attribute_chain(decorator.func if isinstance(decorator, ast.Call) else decorator))
               for decorator in function_node.decorator_list)


def runs_as_background_job(function_node):
    """@shared_task, @app.task, @job (django-rq), @actor (dramatiq), or the function handed by name to a job starter
    (start_job_async_or_sync(async_reimport_background, ...)): not called with a client's request."""
    if has_job_decorator(function_node):
        return True
    name = function_node.name
    pattern = re.compile(r"[(,]\s*([\w.]+\.)?{}\s*[,)]".format(re.escape(name)))
    uses = name_uses(name)
    if any(pattern.search(text) and not re.search(r"\bdef\s+{}\b".format(re.escape(name)), text)
           for _, _, text in uses):
        return True
    # start_job_async_or_sync(\n    async_reimport_background,\n    ...): the argument on a line of its own
    for use_file in sorted({use_file for use_file, _, text in uses if re.fullmatch(r"\s*([\w.]+\.)?{}\s*,?\s*".format(
            re.escape(name)), text)}):
        tree = parsed_repository_file(use_file)
        if tree is not None and any(
                isinstance(call, ast.Call) and any(
                    isinstance(argument, ast.Name) and argument.id == name
                    or isinstance(argument, ast.Attribute) and argument.attr == name
                    for argument in list(call.args) + [keyword.value for keyword in call.keywords])
                for call in ast.walk(tree)):
            return True
    return False


def is_open_by_design(class_node, file_path, repository_index):
    """The view class is AllowAny (or empty permission_classes) and the code says why (public_endpoint_evidence):
    the objects it serves are public on purpose."""
    for statement in class_node.body:
        if isinstance(statement, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "permission_classes"
                                                     for target in statement.targets):
            is_open = is_drf_allow_any(statement.value) or isinstance(statement.value, (ast.List, ast.Tuple)) \
                and not statement.value.elts
            return is_open and bool(public_endpoint_evidence(class_node, file_path, repository_index))
    return False


def lookup_target_name(function_node, call_node):
    """The name the lookup is assigned to: attachment = get_object_or_404(Attachment, id=id) -> "attachment"."""
    for node in own_nodes(function_node):
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None \
                and any(item is call_node for item in ast.walk(node.value)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if len(targets) == 1 and isinstance(targets[0], ast.Name):
                return targets[0].id
    return ""


SCOPING_HELPER_PATTERN = re.compile(r"(?i)organi[sz]ation|tenant|scope|for_user|restrict|visible|accessible")


def narrowed_by_request_helper(function_node, call_node):
    """The queryset of the lookup goes through a helper together with the request before it is read:
    qs = Pipeline.objects.filter(id=pipeline_id); qs = filter_queryset_by_organization(qs, request, "organization"),
    or filter_queryset_by_organization(Workflow.objects.filter(id=workflow_id), request).get(): the helper narrows
    it to the account of the request."""
    name = lookup_target_name(function_node, call_node)
    for node in own_nodes(function_node):
        if not (isinstance(node, ast.Call) and node.args and SCOPING_HELPER_PATTERN.search(called_name(node))) \
                or any(item is node for item in ast.walk(call_node)):
            continue
        arguments = [*node.args, *(keyword.value for keyword in node.keywords)]
        if not any(VIEW_REQUEST_PARAMETER in attribute_chain(argument) for argument in arguments):
            continue
        first = node.args[0]
        if any(item is call_node for item in ast.walk(first)) \
                or name and isinstance(first, ast.Name) and first.id == name:
            return True
    return False


def narrowed_by_tenant_object(keywords, view_parameters):
    """get(id=workflow_id, organization=organization): the lookup names the account (tenant) by an object the code
    already holds, not by a value of the request."""
    return any(keyword.arg and TENANT_PATTERN.search(keyword.arg.split("__")[0]) and isinstance(keyword.value, ast.Name)
               and keyword.value.id not in view_parameters for keyword in keywords)


def object_checked_after_lookup(function_node, call_node):
    """The code checks the object it looked up: it passes it to an access check of the project
    (check_download_attachment_permission(request.user_permissions, attachment.category, ..., attachment)), or
    compares a field of it and refuses (if pipeline.organization.organization_id != organization_id: return 404)."""
    name = lookup_target_name(function_node, call_node)
    if not name:
        return False
    def mentions(node):
        return any(isinstance(item, ast.Name) and item.id == name for item in ast.walk(node))
    for node in own_nodes(function_node):
        if isinstance(node, ast.Call) and USER_ACCESS_CALL_PATTERN.search(called_name(node)) and any(
                mentions(argument) for argument in [*node.args, *(keyword.value for keyword in node.keywords)]):
            return True
        if isinstance(node, ast.If) and any(isinstance(statement, (ast.Return, ast.Raise)) for statement in node.body) \
                and any(isinstance(item, ast.Compare) and any(isinstance(operator, REFUSING_COMPARE_OPERATORS)
                                                              for operator in item.ops)
                        and any(isinstance(side, ast.Attribute) and attribute_chain(side)[:1] == [name]
                                for side in [item.left, *item.comparators]) for item in ast.walk(node.test)):
            return True
    return False


def narrowed_by_checked_parent(function_node, call_node):
    """A lookup narrowed by a parent the function got through an access check: photo = self._get_photo(request,
    photo_id, write=True); get_object_or_404(MetadataEdit, pk=edit_id, photo=photo)."""
    checked = set()
    for node in own_nodes(function_node):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) \
                and isinstance(node.value, ast.Call) and (called_name(node.value) == "get_object" or any(
                    "request" in attribute_chain(argument) or is_user_value(argument)
                    for argument in [*node.value.args, *(keyword.value for keyword in node.value.keywords)])):
            checked.add(node.targets[0].id)
    return any(keyword.arg not in ("pk", "id") and isinstance(keyword.value, ast.Name) and keyword.value.id in checked
               for keyword in call_node.keywords)


def calls_user_access_check(function_node):
    """The function calls an access check of the project with the user: it raises or returns when the user may
    not reach the object, before or after the lookup."""
    for node in own_nodes(function_node):
        if isinstance(node, ast.Call) and USER_ACCESS_CALL_PATTERN.search(called_name(node)) and any(
                is_user_value(argument) or attribute_chain(argument)[:1] == ["request"]
                and any(part.startswith("user") for part in attribute_chain(argument))
                for argument in [*node.args, *(keyword.value for keyword in node.keywords)]):
            return True   # request.user_permissions: the permissions of the user of the request
    return False


def dispatch_checks_user(class_node):
    """The view's dispatch() compares the user with the object of the URL and refuses: every handler is guarded."""
    return class_node is not None and any(
        isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == "dispatch"
        and checks_object_owner(item) for item in class_node.body)


# cover_image_asset -> FileAsset: the uploader of a picture of the row does not own the row
MEDIA_RELATION_PATTERN = re.compile(r"asset|image|logo|avatar|cover|attachment|photo|icon|thumbnail")


def after_handled_by_parent(function_node, node, parent_by_node):
    """response = super().post(request, ...) ran first and the lookup sits under an if on that response (saved =
    response.status_code == 302; if saved: ...): the parent view already read this object through its own
    permission check, the lookup only reloads it."""
    responses = set()
    for statement in function_node.body:
        if isinstance(statement, ast.Assign) and isinstance(statement.value, ast.Call) \
                and isinstance(statement.value.func, ast.Attribute) and statement.value.func.attr == function_node.name \
                and isinstance(statement.value.func.value, ast.Call) and called_name(statement.value.func.value) == "super" \
                and statement.lineno < node.lineno:
            responses |= {target.id for target in statement.targets if isinstance(target, ast.Name)}
    if not responses:
        return False
    for statement in ast.walk(function_node):   # saved = getattr(response, ...) == 302: a value of the response
        if isinstance(statement, ast.Assign) and statement.lineno < node.lineno and any(
                isinstance(item, ast.Name) and item.id in responses for item in ast.walk(statement.value)):
            responses |= {target.id for target in statement.targets if isinstance(target, ast.Name)}
    ancestor = parent_by_node.get(node)
    while ancestor is not None and ancestor is not function_node:
        if isinstance(ancestor, ast.If) and any(isinstance(item, ast.Name) and item.id in responses
                                                for item in ast.walk(ancestor.test)):
            return True
        ancestor = parent_by_node.get(ancestor)
    return False


def after_get_object(function_node, node):
    """def data(self, request, pk): self.get_object(); ...; Task.objects.select_for_update().get(pk=pk): the view's
    get_object() ran check_object_permissions for this pk before, the second lookup only locks the same row."""
    return any(isinstance(item, ast.Call) and attribute_chain(item.func) in (
        ["self", "get_object"], ["self", "check_object_permissions"], ["self", "aget_object"])
               and item.lineno < node.lineno for item in ast.walk(function_node)) and any(
        isinstance(item, ast.keyword) and item.arg in ("pk", "id") and isinstance(item.value, ast.Name)
        and item.value.id == "pk" for item in ast.walk(node))


def check_unscoped_lookups(file_path, syntax_tree, changed_lines, repository_index, findings):
    """OBJECT_NOT_FILTERED: an object of a model that belongs to users is looked up by an id from outside without its
    owner, in a view or in a function that acts for a user; a nested route filters by a parent id without checking
    the parent's owner."""
    if re.search(r"(^|/)(admin|permissions)(\.py$|/)", file_path):
        return
    parent_by_node = build_parent_map(syntax_tree)
    for function_node, class_node, id_parameters, severity in acting_functions(syntax_tree):
        first_line, last_line = node_line_range(function_node)
        if not changed_lines.intersection(range(first_line, last_line + 1)):
            continue
        if checks_object_owner(function_node) or is_staff_only(function_node, class_node) \
                or has_permission_guard(function_node, class_node) or checked_by_callers(function_node, class_node) \
                or calls_user_access_check(function_node) or dispatch_checks_user(class_node):
            continue
        reported = set()
        for node in own_nodes(function_node):
            if not (isinstance(node, ast.Call) and node.lineno in changed_lines) or node.lineno in reported:
                continue
            model_name = queried_model(node, repository_index)
            if not model_name:
                continue
            top_call = query_chain_top(node, parent_by_node)
            keywords = chain_keywords(top_call)
            owners = user_owner_fields(repository_index, model_name, with_audit=False)
            parents = {field: parent for field, parent in
                       repository_index.owned_parent_fields(model_name, with_audit=False).items()
                       if user_owner_fields(repository_index, parent, with_audit=False)
                       and not MEDIA_RELATION_PATTERN.search(field)}
            if any(keyword.arg in SECRET_LOOKUP_NAMES for keyword in keywords):
                continue   # id=..., secret=<from the link of an email>: knowing the secret is the access check
            if grants_model_permission(function_node, model_name):
                continue   # @permission_required("customercare.change_supportticket"): a right over every row
            if guarded_by_model_decorator(function_node, [model_name, *parents.values()]):
                continue   # @allow_write_foirequest: the decorator checked the user's right to the FoiRequest
            if after_handled_by_parent(function_node, node, parent_by_node):
                continue
            if after_get_object(function_node, top_call):
                continue   # self._object = self.get_object(); Task.objects.select_for_update().get(pk=pk): checked
            if object_checked_after_lookup(function_node, top_call) or narrowed_by_checked_parent(function_node, top_call) \
                    or class_node is not None and is_open_by_design(class_node, file_path, repository_index):
                continue
            if has_job_decorator(function_node):
                continue   # a Celery task or a job function: the ids come from the code that queued it
            if lookup_through_scoped_manager(top_call, model_name, repository_index) \
                    or narrowed_by_request_helper(function_node, top_call):
                continue   # objects = OrganizationManager(), filter_queryset_by_organization(qs, request): narrowed
            owner_fields = owners or list(parents)
            scope, open_keywords = query_scope(top_call, owner_fields, id_parameters, function_node)
            if chain_scoped_to_user(top_call, scope) or is_scoped(narrowing_keywords(top_call), owner_fields) \
                    or narrowed_by_object(keywords, repository_index.model_relations(model_name), id_parameters):
                continue
            for keyword in keywords + [item for item in open_keywords if item not in keywords]:
                if not keyword.arg or not outside_value(keyword.value, id_parameters):
                    continue
                field = keyword.arg.split("__")[0]
                field = field[:-3] if field.endswith("_id") and field[:-3] in parents else field
                form = "owner" if field in ("pk", "id") and owners else "parent"
                if field in ("pk", "id") and owners:
                    message = "{0} is looked up by an id from outside without its owner ({1}): any user reaches any " \
                              "{0} by its id.".format(model_label(model_name), owners[0])
                    hint = "add {}=<the current user> to the lookup, or take it from the user's queryset".format(owners[0])
                elif field in ("pk", "id") and parents:
                    parent_field, parent = sorted(parents.items())[0]
                    message = "{0} is looked up by an id from outside, and nothing checks that its {1} belongs to the " \
                              "user: any user reaches any {0} by its id.".format(model_label(model_name), model_label(parent))
                    hint = "add {}__{}=<the current user> to the lookup".format(
                        parent_field, repository_index.owner_fields(parent, with_audit=False)[0])
                elif field in parents:
                    parent = parents[field]
                    message = "{0} rows are filtered by the {1} id from outside, and nothing checks that this {1} " \
                              "belongs to the user: any user lists the rows of any {1}.".format(model_label(model_name), model_label(parent))
                    hint = "add {}__{}=<the current user> to the filter, or get the {} by the user first".format(
                        field, repository_index.owner_fields(parent, with_audit=False)[0], model_label(parent))
                else:
                    continue
                kept_at = open_read(node, file_path) or open_helper(node, file_path) or first_use(node, file_path)
                if not kept_at and not names_its_user(node, file_path) or is_out_of_play(node, file_path) or fills_a_narrowed_form(node, file_path) or severity == CHECK and runs_as_background_job(function_node):
                    break
                if severity == CHECK:
                    message = "if the id comes from the client: " + message
                message += " " + shown_by(kept_at) if kept_at else \
                    " The query names the user itself, but another condition beside it lets other rows in."
                findings.add(severity, file_path, node.lineno, "OBJECT_NOT_FILTERED", message, hint,
                             sub_rule=sub_rule_of("OBJECT_NOT_FILTERED", form))
                ask_instead(findings, file_path, node.lineno, read_doubts(node, file_path))
                reported.add(node.lineno)
                break


def check_open_links(file_path, syntax_tree, changed_lines, repository_index, findings):
    """OBJECT_NOT_FILTERED: a client links the row of somebody else by its id: a relation in Meta.fields, the choices of a form field,
    an id of the body written into a foreign key."""
    for node in ast.walk(syntax_tree):
        links = []
        if isinstance(node, ast.ClassDef) and changed_lines.intersection(range(node.lineno, node.end_lineno + 1)):
            links = [("field" if link.declared else "relation", link)
                     for link in serializer_links(node, file_path)]
            links = links or [("choice", link) for link in form_links(node, file_path)]
            links = one_for_a_table(links)
            hint = "narrow the queryset of the field to the current user in __init__, or check the owner in {}"
        elif isinstance(node, (ast.Call, ast.Assign)) and node.lineno in changed_lines:
            link = written_link(node, file_path)
            links = [("written", link)] if link is not None else []
            hint = "read the row with the current user in the query first, then store it"
            report_hidden_rows(node, file_path, findings)
        for form, link in links:
            line = link.node.lineno
            if line in changed_lines or node.lineno in changed_lines:
                findings.add(CHECK, file_path, line, "OBJECT_NOT_FILTERED",
                             ("{} offers every {} as a choice of this search form: a user sees the {} of somebody else in it. {}" if link.searched else
                              "{} may be the id of any {} in the data of the client: a user links the {} of somebody else. {}").format(
                                 link.field, link.table, link.table, shown_by(link.place)),
                             hint.format(("clean_" if form == "choice" else "validate_") + link.field.split(",")[0]), sub_rule=sub_rule_of("OBJECT_NOT_FILTERED", form))
                ask_instead(findings, file_path, line, link.doubts)


def report_hidden_rows(node, file_path, findings):
    """A query of a generic view, and one that leaves out the rule who may see a row."""
    found = generic_read(node, file_path)
    if found:
        findings.add(CHECK, file_path, node.lineno, "OBJECT_NOT_FILTERED",
                     "a client names the rows by their ids, and this view of any table reads them for everybody: {} is one of its tables, "
                     "and other code keeps its rows to who may see them: {}.".format(*found),
                     "narrow the query to the current user the way the other views do", sub_rule="generic-view-any-row")
        ask_instead(findings, file_path, node.lineno, read_doubts(node, file_path))
        return
    found = misses_visibility(node, file_path)
    if found:
        findings.add(CHECK, file_path, node.lineno, "OBJECT_NOT_FILTERED",
                     "{} is read by an id of the client and limited to the tenant alone; other queries also ask whether this user may see the row: {}.".format(*found),
                     "add the same condition to this query", sub_rule="visibility-not-asked")
        ask_instead(findings, file_path, node.lineno, read_doubts(node, file_path))
        return
    found = kept_row(node, file_path) if (file_path, node.lineno, "OBJECT_NOT_FILTERED") not in findings.seen_keys else None
    if found and not is_out_of_play(node, file_path):
        findings.add(CHECK, file_path, node.lineno, "OBJECT_NOT_FILTERED",
                     "{} is read by an id of the client, and nothing asks whether this user may see the row. Other code keeps these rows to their "
                     "users: {}.".format(*found), "narrow the query the way the other code does", sub_rule="kept-row-by-id")
        ask_instead(findings, file_path, node.lineno, read_doubts(node, file_path))


def one_for_a_table(links):
    """Eight relations of a serializer to the same table are one finding that names them all."""
    kept = {}
    for sub_rule, link in links:
        known = kept.get(link.table)
        kept[link.table] = (sub_rule, link) if known is None else (known[0], known[1]._replace(field=known[1].field + ", " + link.field))
    return list(kept.values())


def payload_text(node):
    """request.data, request.POST, ..., serializer.validated_data or validated_data; empty for anything else."""
    if isinstance(node, ast.Name) and node.id in SERIALIZER_PAYLOAD_NAMES:
        return node.id
    if not isinstance(node, ast.Attribute):
        return ""
    chain = attribute_chain(node)
    # request.FILES prints <MultiValueDict: {'file': [<InMemoryUploadedFile: a.csv (text/csv)>]}>: names, no content
    is_request_payload = node.attr in REQUEST_PAYLOAD_ATTRIBUTES and node.attr != "FILES" \
        and chain[-2:-1] == [VIEW_REQUEST_PARAMETER]
    return ".".join(chain) if node.attr in SERIALIZER_PAYLOAD_NAMES or is_request_payload else ""


SECRET_PRODUCING_CALL_PREFIXES = ("make_", "get_", "generate_", "create_", "issue_", "build_", "encode_", "new_")
PASSTHROUGH_CALLS = {"dict", "list", "tuple", "set", "str", "repr", "format", "join", "dumps", "sorted", "urlencode",
                     "items", "values", "copy", "deepcopy", "encode", "decode", "loads", "literal_eval", "pformat",
                     "model_dump", "dict_items"}   # parsing or copying passes the value on whole
OBJECT_STATE_CALLS = {"vars", "model_to_dict"}
RESPONSE_BODY_ATTRIBUTES = {"text", "content"}
TOKEN_REQUEST_PATTERN = re.compile(r"(?i)token|grant_type|client_secret|password|refresh|login|sign_?in")
TOKEN_REQUEST_ARGUMENTS = {"url", "data", "json", "params", "body", "content"}   # not headers or auth: they only carry a key
USER_OBJECT_PATTERN = re.compile(r"(?i)user|account|profile|customer|member|credential|client")


def is_http_call(call_node):
    chain = attribute_chain(call_node.func)
    return len(chain) >= 2 and chain[-1] in HTTP_METHODS and (chain[0] in HTTP_LIBRARIES or "session" in chain[-2].lower()
                                                            or "client" in chain[-2].lower())


TOKEN_REQUEST_KEY_PATTERN = re.compile(r"(?i)grant_type|client_secret|password|passwd|passphrase|^pass$|refresh|^code$|assertion")   # {"token": key} only signs the request


CLAIMS_READER = re.compile(r"(?i)jwt|jws|jwe|jose|token|signer")


PLACEHOLDER_PATTERN = re.compile(r"{(\w*)[^{}]*}|%\((\w+)\)")


def printed_names(node):
    """The names a text takes out of a dictionary: "{iss} {exp}".format(**claims), "%(user)s" % values; None for another expression."""
    if isinstance(node, ast.Call) and called_name(node) == "format" and isinstance(node.func, ast.Attribute) and is_literal_text(node.func.value) \
            and any(keyword.arg is None for keyword in node.keywords):
        text = node.func.value.value
    elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) and is_literal_text(node.left) and "%(" in node.left.value:
        text = node.left.value
    else:
        return None
    return {name for match in PLACEHOLDER_PATTERN.finditer(text) for name in match.groups() if name}


def printed_values(source, names, function_node, seen=()):
    """The values of a dictionary written in the function that a text prints: "%(value)s" % {"value": api_key}, also dict(value=api_key), of a
    name that gets several of them, of one put together from others. A dictionary that comes from elsewhere adds nothing."""
    parts, pairs = [], []
    if isinstance(source, ast.Name) and source.id not in seen:
        parts = [node.value for node in own_nodes(function_node) if isinstance(node, (ast.Assign, ast.AugAssign)) and any(
            isinstance(target, ast.Name) and target.id == source.id for target in (node.targets if isinstance(node, ast.Assign) else [node.target]))]
        seen = (*seen, source.id)
    elif isinstance(source, ast.Dict):
        parts = [value for key, value in zip(source.keys, source.values) if key is None]
        pairs = [(key.value if is_literal_text(key) else None, value) for key, value in zip(source.keys, source.values) if key is not None]
    elif isinstance(source, ast.Call) and isinstance(source.func, ast.Name) and source.func.id == "dict":
        parts = source.args + [word.value for word in source.keywords if word.arg is None]
        pairs = [(word.arg, word.value) for word in source.keywords if word.arg is not None]
    elif isinstance(source, ast.Call) and isinstance(source.func, ast.Attribute) and source.func.attr == "copy":
        parts = [source.func.value]
    elif isinstance(source, ast.BinOp) and isinstance(source.op, ast.BitOr):
        parts = [source.left, source.right]
    elif isinstance(source, ast.IfExp):
        parts = [source.body, source.orelse]
    return [value for name, value in pairs if name is None or name in names] + [
        value for part in parts for value in printed_values(part, names, function_node, seen)]


def gives_claims(call_node):
    """jwt.decode(token, key): the claims of a token, not the token; decode(body, "utf-8"), codecs.decode(body), ujson.decode(body) give the whole."""
    if any(keyword.arg not in ("encoding", "errors") for keyword in call_node.keywords) or CLAIMS_READER.search(node_source(call_node.func)):
        return True
    return len(call_node.args) > 1 and not (is_literal_text(call_node.args[1]) and is_encoding(call_node.args[1].value))


def is_encoding(text):
    try:
        return bool(codecs.lookup(text))
    except (LookupError, ValueError):   # no such encoding, or no name at all
        return False


class TaintedNames(dict):
    """{local name: the secret it holds whole}, with the helpers of the project that give an argument back whole."""

    def __init__(self, file_path):
        super().__init__()
        self.file_path = file_path

    def kept_by_helper(self, call_node):
        """ids of the arguments that make_cache_key(token) -> "access_" + token puts into its result."""
        arguments = list(call_node.args) + [keyword.value for keyword in call_node.keywords]
        return given_back(call_node, self.file_path) if any(not isinstance(argument, ast.Constant) for argument in arguments) else set()


def is_token_request(call_node):
    """An outgoing request that gets a token: the literal text of its url or body names a token, a grant, a client
    secret or a password (a key put into the url, like bot{settings.BOT_TOKEN}, does not count)."""
    arguments = list(call_node.args[:2]) + [keyword.value for keyword in call_node.keywords
                                            if keyword.arg in TOKEN_REQUEST_ARGUMENTS]
    keys = {id(key) for argument in arguments for node in ast.walk(argument) if isinstance(node, ast.Dict) for key in node.keys if key is not None}
    return any(is_literal_text(node) and (TOKEN_REQUEST_KEY_PATTERN if id(node) in keys else TOKEN_REQUEST_PATTERN).search(node.value)
               for argument in arguments for node in ast.walk(argument))


def auth_response_names(function_node):
    """Names that hold the response of an outgoing request for a token: its body holds the tokens."""
    names = set()
    for node in own_nodes(function_node):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and is_http_call(node.value) \
                and is_token_request(node.value):
            names.update(target.id for target in node.targets if isinstance(target, ast.Name))
    return names


def is_user_receiver(function_node):
    return any(called_name(decorator) == "receiver" and USER_OBJECT_PATTERN.search(node_source(decorator))
               for decorator in function_node.decorator_list if isinstance(decorator, ast.Call))


def is_user_object(node, function_node):
    """An object of a user or an account: all its fields hold a password hash, tokens, personal data."""
    text = node.id if isinstance(node, ast.Name) else node_source(node)
    return bool(USER_OBJECT_PATTERN.search(text)) or text == "instance" and is_user_receiver(function_node)


def secret_source(node, tainted, auth_responses, function_node):
    """What secret the node itself is: request data, a token, a password, a user object, the body of a token response."""
    text = payload_text(node)
    if text:
        return text
    if isinstance(node, ast.Name):
        if node.id in tainted:
            return tainted[node.id]
        return node.id if is_log_secret_name(node.id) else ""
    if isinstance(node, ast.Attribute):
        if node.attr == "__dict__":
            return node_source(node) if is_user_object(node.value, function_node) else ""
        if node.attr in RESPONSE_BODY_ATTRIBUTES and isinstance(node.value, ast.Name) and node.value.id in auth_responses:
            return "the body of the {} response".format(node.value.id)
        return node_source(node) if is_log_secret_name(node.attr) else ""
    if isinstance(node, ast.Subscript) and is_literal_text(subscript_key(node)) and is_log_secret_name(
            subscript_key(node).value):
        return node_source(node)
    if isinstance(node, ast.Call):
        name = called_name(node)
        if name in OBJECT_STATE_CALLS and node.args:
            if not is_user_object(node.args[0], function_node):
                return ""
            return "{}({}), every field of the object".format(name, node_source(node.args[0]))
        if name == "json" and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) \
                and node.func.value.id in auth_responses:
            return "the body of the {} response".format(node.func.value.id)
        if name == "get" and node.args and is_literal_text(node.args[0]) and is_log_secret_name(node.args[0].value):
            return node_source(node)
        if TOKEN_QUALIFIER_PATTERN.search(name):   # access_token_cache_key(token): the name of the helper says which token it is
            kept = tainted.kept_by_helper(node)
            if any(id(argument) in kept and isinstance(argument, ast.Name) and is_log_secret_name(argument.id, bare_token=True) for argument in node.args):
                return node_source(node)
        if is_log_secret_name(name, bare_token=True) and (name.startswith(SECRET_PRODUCING_CALL_PREFIXES)
                                                         or LOG_SECRET_WORD_PATTERN.fullmatch(name)):
            return node_source(node)
    return ""


def whole_secret(expression, tainted, auth_responses, function_node):
    """The secret an expression carries whole: not one field of it, not a value passed through a filter or a mask,
    not a value only tested in a condition."""
    narrowed, printed = set(), {}
    for node in ast.walk(expression):
        if isinstance(node, ast.Subscript):
            narrowed.add(id(node.value))
        elif isinstance(node, ast.IfExp):
            narrowed.add(id(node.test))
        elif isinstance(node, ast.Compare):
            narrowed.update(id(operand) for operand in [node.left] + node.comparators)
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            narrowed.add(id(node.operand))
        names = printed_names(node)
        if names is not None and not any(is_log_secret_name(name, bare_token=True) for name in names):
            for source in [node.right] if isinstance(node, ast.BinOp) else [keyword.value for keyword in node.keywords if keyword.arg is None]:
                values = printed_values(source, names, function_node)
                text = next(filter(None, (whole_secret(value, tainted, auth_responses, function_node) for value in values)), "")
                if text:
                    printed[id(source)] = text
                else:
                    narrowed.add(id(source))
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute) and node.func.attr in NARROWING_METHODS:
                narrowed.add(id(node.func.value))
            if called_name(node) not in PASSTHROUGH_CALLS or called_name(node) == "decode" and node.args and gives_claims(node):
                kept = tainted.kept_by_helper(node)
                narrowed.update(id(argument) for argument in list(node.args) + [keyword.value for keyword in node.keywords] if id(argument) not in kept)
    pending = [expression]
    while pending:
        node = pending.pop()
        if id(node) in narrowed:
            continue
        text = printed.get(id(node)) or secret_source(node, tainted, auth_responses, function_node)
        if text:
            return text
        if isinstance(node, (ast.Lambda, ast.Attribute)):   # a field of an object is not the object: api_key_obj.pk
            continue
        if isinstance(node, ast.Call):   # the arguments and the object of a method, not the name of the function
            pending.extend(list(node.args) + [keyword.value for keyword in node.keywords])
            if isinstance(node.func, ast.Attribute):
                pending.append(node.func.value)
            continue
        pending.extend(ast.iter_child_nodes(node))
    return ""


def logged_payload(call_node, function_node, tainted, auth_responses):
    """A secret passed whole to a log call: request or validated data, a token, a password, a user object."""
    for argument in list(call_node.args) + [keyword.value for keyword in call_node.keywords]:
        if isinstance(argument, ast.Constant):
            continue
        text = whole_secret(argument, tainted, auth_responses, function_node)
        if text:
            return text
    return ""


QUERY_STRING_ATTRIBUTES = {"GET", "query_params"}
PLAIN_OUTGOING_HEADER_PATTERN = re.compile(r"(?i)^(user-agent|accept(-\w+)?|content-type|referer|origin|"
                                           r"x-requested-with|cache-control|connection)$")


def logged_parts(call_node):
    """The values a log call prints, an f-string split into its {...} parts."""
    for argument in list(call_node.args) + [keyword.value for keyword in call_node.keywords]:
        if isinstance(argument, ast.JoinedStr):
            yield from (part.value for part in argument.values if isinstance(part, ast.FormattedValue))
        elif not isinstance(argument, ast.Constant):
            yield argument


def sends_only_plain_headers(function_node, response_name):
    """response = requests.post(..., headers=headers) with headers = {"User-Agent": ...} of this function and no auth=:
    the request the code sent itself carries no key."""
    dictionaries = {target.id: node.value for node in own_nodes(function_node) if isinstance(node, ast.Assign)
                    and isinstance(node.value, ast.Dict) for target in node.targets if isinstance(target, ast.Name)}
    for node in own_nodes(function_node):
        if not (isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)
                and any(isinstance(target, ast.Name) and target.id == response_name for target in node.targets)):
            continue
        call = node.value
        headers = keyword_value(call, "headers")
        headers = dictionaries.get(headers.id) if isinstance(headers, ast.Name) else headers
        if keyword_value(call, "auth") is not None or keyword_value(call, "cookies") is not None \
                or not isinstance(headers, ast.Dict):
            return False
        return all(key is not None and is_literal_text(key) and PLAIN_OUTGOING_HEADER_PATTERN.match(key.value)
                   for key in headers.keys)
    return False


def is_url_or_own_header_payload(text, function_node):
    """request.GET or request.query_params: the query string is a part of the URL, which the access log of the server
    keeps anyway; response.request.headers of a request this function sent with only plain headers (User-Agent)."""
    chain = text.split(" ")[0].split(".")
    if chain[-1] in QUERY_STRING_ATTRIBUTES and chain[-2:-1] == [VIEW_REQUEST_PARAMETER]:
        return True
    return len(chain) == 3 and chain[1:] == [VIEW_REQUEST_PARAMETER, "headers"] \
        and sends_only_plain_headers(function_node, chain[0])


def tainted_names(function_node, auth_responses, file_path):
    """Local names that hold a secret whole, by the line they get it: payload = {'link': make_token(user)}."""
    assignments = sorted((node for node in own_nodes(function_node) if isinstance(node, ast.Assign)),
                         key=lambda node: node.lineno)
    tainted = TaintedNames(file_path)
    for node in assignments:
        text = whole_secret(node.value, tainted, auth_responses, function_node)
        for target in node.targets:
            if isinstance(target, ast.Name):
                if text and not HOLDS_SECRET_NAMES_PATTERN.search(target.id):
                    tainted[target.id] = text if target.id in text else "{} (from {})".format(target.id, text)
                else:
                    tainted.pop(target.id, None)
    return tainted


PLAIN_SERIALIZER_BASES = {"Serializer", "ModelSerializer"}
FAILURE_STATUS_OPERATORS = (ast.NotEq, ast.NotIn, ast.Gt, ast.GtE)


def declared_serializer_fields(class_node):
    """Names of the fields of a serializer that extends Serializer or ModelSerializer: its class attributes and the
    strings of Meta.fields; None when the fields are not known (another base, '__all__', Meta.exclude, no fields)."""
    if not set(class_base_names(class_node)) & PLAIN_SERIALIZER_BASES:
        return None
    names = {target.id for statement in class_node.body if isinstance(statement, ast.Assign)
             for target in statement.targets if isinstance(target, ast.Name)}
    for statement in class_node.body:
        if isinstance(statement, ast.ClassDef) and statement.name == "Meta":
            for item in statement.body:
                values = [node.value for node in ast.walk(item) if isinstance(node, ast.Constant)]
                if isinstance(item, ast.Assign) and any(
                        isinstance(target, ast.Name) and target.id == "exclude" for target in item.targets) \
                        or "__all__" in values:
                    return None
                names.update(value for value in values if isinstance(value, str))
    return names or None


def is_secret_free_serializer(class_node, file_path):
    """The serializer declares its fields, and none of them is a password, a token or a key: its validated data is
    ordinary data."""
    if class_node is None:
        return False
    fields = declared_serializer_fields(class_node)
    if fields is None:   # "__all__", another base class: the project model knows the fields
        fields = possible_fields(class_node, file_path)
        return fields is not None and not any(is_private_name(name) for name in fields)
    return fields is not None and not any(is_log_secret_name(name, bare_token=True) for name in fields)


def is_success_test(test, auth_responses):
    """The whole test is one success check of a response of the function: response.ok, status_code == 200,
    status_code in (200, 201), status_code < 300, 200 <= status_code < 300."""
    if isinstance(test, ast.Attribute) and test.attr == "ok":
        return isinstance(test.value, ast.Name) and test.value.id in auth_responses
    if not isinstance(test, ast.Compare):
        return False
    operands = [test.left] + list(test.comparators)
    statuses = [item for item in operands if isinstance(item, ast.Attribute) and item.attr == "status_code"
                and isinstance(item.value, ast.Name) and item.value.id in auth_responses]
    if len(statuses) != 1:
        return False
    position = operands.index(statuses[0])
    checks = []
    for index, operator in enumerate(test.ops):
        other = operands[index + 1] if index == position else operands[index]
        if index != position and index + 1 != position:
            return False
        codes = [item.value for item in ast.walk(other) if isinstance(item, ast.Constant)]
        if not codes or not all(isinstance(code, int) for code in codes):
            return False
        status_left = index == position
        if isinstance(operator, (ast.Eq, ast.In)):
            checks.append(all(200 <= code < 300 for code in codes))
        elif isinstance(operator, ast.Lt if status_left else ast.Gt):
            checks.append(codes[0] <= 300)   # status_code < 300
        elif isinstance(operator, ast.LtE if status_left else ast.GtE):
            checks.append(codes[0] < 300)
        elif isinstance(operator, ast.GtE if status_left else ast.LtE) and len(test.ops) == 2:
            checks.append(codes[0] >= 200)   # 200 <= status_code (with < 300 next to it)
        else:
            return False
    return bool(checks) and all(checks)


def failure_branch_lines(function_node, auth_responses):
    """Lines of if response.status_code != 200 / >= 400 / not in (...) and if not response.ok: the response there is
    an error, its body carries no token."""
    line_numbers = set()
    for node in own_nodes(function_node):
        if not isinstance(node, ast.If):
            continue
        fails = any(isinstance(item, ast.Compare) and isinstance(item.left, ast.Attribute)
                    and item.left.attr == "status_code" and isinstance(item.left.value, ast.Name)
                    and item.left.value.id in auth_responses and isinstance(item.ops[0], FAILURE_STATUS_OPERATORS)
                    or isinstance(item, ast.UnaryOp) and isinstance(item.op, ast.Not)
                    and isinstance(item.operand, ast.Attribute) and item.operand.attr == "ok"
                    and isinstance(item.operand.value, ast.Name) and item.operand.value.id in auth_responses
                    for item in ast.walk(node.test))
        if fails:
            for statement in node.body:
                line_numbers.update(range(statement.lineno, statement.end_lineno + 1))
        elif is_success_test(node.test, auth_responses):   # if response.ok: ... else: the else gets the error response
            for statement in node.orelse:
                line_numbers.update(range(statement.lineno, statement.end_lineno + 1))
    for node in own_nodes(function_node):   # try: response.raise_for_status() except ...: the response is an error
        if isinstance(node, ast.Try) and any(
                isinstance(item, ast.Call) and called_name(item) == "raise_for_status"
                and attribute_chain(item.func)[:1] and attribute_chain(item.func)[0] in auth_responses
                for statement in node.body for item in ast.walk(statement)):
            for handler in node.handlers:
                line_numbers.update(range(handler.lineno, handler.end_lineno + 1))
    return line_numbers


def logged_secret_form(text):
    """The form of the secret a log gets (a key of SUB_RULES_BY_FORM["LOG_REQUEST_DATA"]), by where the value comes
    from: "event_json (from event_body (from request.body))" is request data."""
    origin = text.rsplit("(from ", 1)[-1].rstrip(")") if "(from " in text else text
    if "the body of the" in origin:
        return "token-response"
    if origin.endswith("__dict__") or "every field of the object" in origin:
        return "object-state"
    chain = origin.split(" ")[0].split(".")
    if chain[-1] in SERIALIZER_PAYLOAD_NAMES or chain[-1] in REQUEST_PAYLOAD_ATTRIBUTES and chain[-2:-1] == [
            VIEW_REQUEST_PARAMETER]:
        return "payload"
    return "secret"


# settings.DEBUG, settings.is_development(), os.environ.get("LOG_AUTH_PAYLOAD"): a switch of debugging the operator
# turns on for a while, off in production
DEBUG_SWITCH_PATTERN = re.compile(r"(?i)\b(?:\w+\.)?(?:DEBUG|is_development|is_dev|DEV_MODE)\b|['\"]LOG_\w*(?:PAYLOAD|BODY|"
                                  r"REQUESTS?|HEADERS|DEBUG)['\"]")


def is_debug_switch_guarded(call_node, function_node):
    """The log call is inside if <debug switch>: (and not in its else)."""
    for node in own_nodes(function_node):
        test = node_source(node.test) if isinstance(node, ast.If) else ""
        is_switch = bool(test) and bool(DEBUG_SWITCH_PATTERN.search(test)) \
            and not re.search(r"isEnabledFor|getEffectiveLevel|\blevel\b", test)   # a log level is not a switch
        if is_switch and any(item is call_node for statement in node.body for item in ast.walk(statement)):
            return True
    return False


def check_logged_payload(file_path, syntax_tree, changed_lines, findings):
    """LOG_REQUEST_DATA: a log call or print writes a secret whole: request data, a token, a password, an object."""
    reported = set()
    is_terminal_program = is_command_line_program(syntax_tree)
    classes = {id(child): node for node in ast.walk(syntax_tree) if isinstance(node, ast.ClassDef)
               for child in node.body}
    for _, function_node in changed_functions(syntax_tree, changed_lines):
        auth_responses = auth_response_names(function_node)
        tainted = tainted_names(function_node, auth_responses, file_path)
        failure_lines = failure_branch_lines(function_node, auth_responses)
        harmless_payload = is_secret_free_serializer(classes.get(id(function_node)), file_path)
        for node in own_nodes(function_node):
            if not (isinstance(node, ast.Call) and node.lineno in changed_lines and node.lineno not in reported
                    and is_logging_call(node)):
                continue
            text = logged_payload(node, function_node, tainted, auth_responses)
            if text and is_url_or_own_header_payload(text, function_node):
                text = next((part_text for part in logged_parts(node)
                             for part_text in [whole_secret(part, tainted, auth_responses, function_node)]
                             if part_text and not is_url_or_own_header_payload(part_text, function_node)), "")
            if text and harmless_payload and text.split(".")[-1] in SERIALIZER_PAYLOAD_NAMES:
                continue
            if text and "the body of the" in text and node.lineno in failure_lines:
                continue
            if text and is_debug_switch_guarded(node, function_node):
                continue   # if os.environ.get("LOG_AUTH_PAYLOAD") == "true": a switch someone turns on to debug
            if text and is_terminal_program and attribute_chain(node.func) == ["print"] \
                    and logged_secret_form(text) == "secret":
                continue   # a command prints the key it made or was asked to show (--env, secret-key): no log file
            form = logged_secret_form(text) if text else ""
            if form == "payload" and text.split(".")[-1] not in SERIALIZER_PAYLOAD_NAMES:
                origin = text.rsplit("(from ", 1)[-1].rstrip(")")
                proof = body_proof(function_node, file_path, origin, {name for name, held in tainted.items() if held.rstrip(")").endswith(origin)})
                form = "unknown-body" if proof == "unknown" else form
            if text:
                reported.add(node.lineno)
                findings.add(BLOCKING, file_path, node.lineno, "LOG_REQUEST_DATA",
                             "the log gets {}: passwords, one-time codes, tokens and personal data of the client end "
                             "up in the log files.".format(text),
                             "log only the ids you need (user id, order id) or a masked value, never a secret or "
                             "the whole request, response or object",
                             sub_rule=sub_rule_of("LOG_REQUEST_DATA", form))


# 'localhost,127.0.0.1', '30/15m/ip,10/15m/key', 'mp3,wav,m4a': a list of hosts, limits or extensions
LIST_VALUE_PATTERN = re.compile(r"^[\w.:/*@-]+(?:,\s*[\w.:/*@-]+)+$")
IDENTIFIER_VALUE_PATTERN = re.compile(r"^_*[a-z][a-z0-9]{0,14}(?:_[a-z0-9]{1,15})+$")   # _wger_refresh_token, cache_write_1hr
MARKER_VALUE_PATTERN = re.compile(r"^<[^<>]*>$")   # <|startoftext|>, <your-api-key>: a marker or a placeholder
# changeme, example-key, your-api-key-here, xxxx, pässwörd: the WHOLE value is a placeholder. A long value that only
# contains such a word ("django-insecure-...secret...", "prod-password-Xk9#mQ2v") stays a secret.
PLACEHOLDER_VALUE_PATTERN = re.compile(r"^(?:change[-_ ]?me|example[\w-]*|dummy[\w-]*|fake[\w-]*|test[\w-]*"
                                       r"|your[-_][\w-]+[-_]here|x{3,}|\*{3,}|<[^>]+>|password|secret|passw(?:or)?d)$",
                                       re.IGNORECASE)
PLACEHOLDER_MINIMUM_LENGTH = 8


# cn=django-agent,dc=example,dc=com: an LDAP distinguished name names an account or a group, it is not a secret
LDAP_DN_VALUE_PATTERN = re.compile(r"^(?:(?:cn|ou|dc|uid|o|l|st|c)=[^,=]+,)+(?:cn|ou|dc|uid|o|l|st|c)=[^,=]+$",
                                   re.IGNORECASE)
SECRET_KIND_WORDS = {"password", "passwd", "secret", "token", "key", "apikey"}
SEQUENTIAL_RUNS = ("0123456789", "abcdefghijklmnopqrstuvwxyz")


def is_self_describing_dummy(plain):
    """rehearsal-password-1, smtp-secret-ABCDEF-0123456789: the value names its own kind and the rest is words, a short
    number or a sequential run (0123..., ABCD...), nothing random. prod-password-Xk9#mQ2v keeps a random part."""
    parts = [part for part in re.split(r"[-_.]+", plain) if part]
    if not any(part.lower() in SECRET_KIND_WORDS for part in parts):
        return False
    for part in parts:
        lower = part.lower()
        is_run = len(lower) >= 3 and any(lower in run for run in SEQUENTIAL_RUNS)
        if not (lower.isalpha() and (part.islower() or part.isupper()) or (part.isdigit() and len(part) <= 2)
                or is_run):
            return False
    return True


def is_placeholder_text(value):
    plain = "".join(character for character in unicodedata.normalize("NFKD", value) if not unicodedata.combining(character))
    return len(plain) < PLACEHOLDER_MINIMUM_LENGTH or bool(PLACEHOLDER_VALUE_PATTERN.match(plain)) \
        or bool(LDAP_DN_VALUE_PATTERN.match(plain)) or is_self_describing_dummy(plain)


# $1$mF86/UHC$WvcI...: a crypt(3) hash of a password, what /etc/shadow keeps, not the password itself
CRYPT_HASH_VALUE_PATTERN = re.compile(r"^\$(?:1|2[abxy]?|5|6|y|argon2(?:id|i|d)?|pbkdf2[\w-]*)\$[^\s]+$")
RATE_VALUE_PATTERN = re.compile(r"^\d+/\d*\s*(?:s|sec|second|m|min|minute|h|hour|d|day)s?$", re.IGNORECASE)
FEW_CHARACTERS = 2   # 00000000-0000-0000-0000-000000000001: a fixed id of a placeholder row, nothing random


def is_secret_value(value):
    """A text that looks like a key or a password: not a setting name, a dotted path, words, a list, an identifier,
    a marker, an example that names its kind, or a URL without credentials."""
    if len(value) < MINIMUM_SECRET_LENGTH or any(character.isspace() for character in value):
        return False
    # '🤖starscream🤖': a generated key is ASCII; a crypt hash; a rate (100000/minute); two characters repeated
    if not value.isascii() or CRYPT_HASH_VALUE_PATTERN.match(value) or RATE_VALUE_PATTERN.match(value) \
            or len(set(re.sub(r"[-_.:]", "", value))) <= FEW_CHARACTERS:
        return False
    if "{" in value or "%" in value or SETTING_NAME_VALUE_PATTERN.match(value) or WORDS_VALUE_PATTERN.match(value):
        return False
    if LIST_VALUE_PATTERN.match(value) or IDENTIFIER_VALUE_PATTERN.match(value) or MARKER_VALUE_PATTERN.match(value) \
            or is_placeholder_text(value):
        return False
    # 'settings/authentication/': a path of words; 'build-17.preview', 'v1.2.3': a version; '***CHANGED***': a mask;
    # 'phc_...', 'pk_live_...': a publishable key, public by design; 'password1234', 'polar123456789': a word and a run
    if WORDS_VALUE_PATTERN.match(value.strip("/")) or VERSION_VALUE_PATTERN.match(value) \
            or MASKED_VALUE_PATTERN.match(value) or PUBLIC_KEY_PATTERN.match(value) or is_word_and_run(value):
        return False
    if TEMPLATED_SECRET_PATTERN.match(value) or is_sequential_text(value) \
            or text_entropy(value) < SECRET_ENTROPY_MINIMUM:
        return False
    return not URL_VALUE_PATTERN.match(value) or bool(URL_CREDENTIALS_PATTERN.search(value))


# detect-secrets filters/heuristic.py (Apache-2.0): is_templated_secret, is_prefixed_with_dollar_sign; gitleaks
# allowlist (MIT): $VAR, ${VAR}, %VAR%, {{ template }}. Such a value names where the secret is, it is not the secret.
TEMPLATED_SECRET_PATTERN = re.compile(r"^\$[A-Za-z_]|^%[A-Za-z_]\w*%$|^\{\{.*\}\}$")
# Not taken: detect-secrets is_potential_uuid. Keycloak client secrets and Heroku API keys (a gitleaks rule) are uuids,
# so a uuid under a secret name stays a secret; ids are left out by their names (*_id) instead.
# detect-secrets is_sequential_string: a run of the alphabet, the digits, hex or base64 letters (abcdef..., 0123...)
SEQUENTIAL_TEXTS = ("ABCDEFGHIJKLMNOPQRSTUVWXYZ" * 2 + "0123456789" + "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789+/",
                    "0123456789" * 3, "0123456789ABCDEF" * 2 + "0123456789", "ABCDEF0123456789" * 2)
# detect-secrets limits are hex 3.0 and base64 4.5, gitleaks generic-api-key 3.5. A typed password has less than a
# generated key, so the floor is the lowest: aaaabbbb11112222 (2.0) is a filler, Xk9mQ2vLp7wq (3.58) stays a secret
SECRET_ENTROPY_MINIMUM = 3.0


def is_sequential_text(value):
    plain = re.sub(r"[-_.]", "", value).upper()
    return len(plain) >= MINIMUM_SECRET_LENGTH and any(plain in sequence for sequence in SEQUENTIAL_TEXTS)


def text_entropy(value):
    """Shannon entropy of the text in bits per character."""
    counts = collections.Counter(value)
    return -sum(count / len(value) * math.log2(count / len(value)) for count in counts.values())


VERSION_VALUE_PATTERN = re.compile(r"^v?(?:\d{4}-\d{2}-\d{2}|\d+(?:\.\d+){1,3})(?:[-.+][A-Za-z][\w-]*)?$")
MASKED_VALUE_PATTERN = re.compile(r"^([*#~=_.-])\1+[A-Za-z][A-Za-z _-]*\1{2,}$")
PUBLIC_KEY_PATTERN = re.compile(r"^(?:phc_|pk_(?:live|test)_)")   # PostHog project key, Stripe publishable key
WORD_AND_RUN_PATTERN = re.compile(r"^([A-Za-z]+)[-_.]?(\d{4,})$")


def is_word_and_run(value):
    """A word and a run of counting digits (password1234, polar123456789): a placeholder anyone types, nothing
    random. StrongPassword123! keeps a short run and a sign, it stays a secret."""
    run_match = WORD_AND_RUN_PATTERN.match(value)
    return bool(run_match) and run_match.group(2) in "1234567890" * 2


# the credentials are one token (base64, a JWT, hex): Key 'remove-defaults' in a message is a quoted word
AUTH_SCHEME_VALUE_PATTERN = re.compile(r"^(Bearer|Token|Basic|ApiKey|Api-Key|Key)\s+([A-Za-z0-9._~+/=-]{12,})$",
                                       re.IGNORECASE)
URL_PASSWORD_PATTERN = re.compile(r"[a-z][a-z0-9+.-]*://([^/@\s:]*):([^/@\s]{6,})@([^/:?\s]*)", re.IGNORECASE)
LOCAL_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "::1"}
PLACEHOLDER_PASSWORD_PATTERN = re.compile(r"^(\$\{?\w+\}?|<[^>]+>|\*+|x+|password|pass|changeme|secret|\{\w*\}|%\(\w+\)s)$",
                                          re.IGNORECASE)
RANDOM_TEXT_MINIMUM_LENGTH = 16
NOT_SECRET_SETTING_PATTERN = re.compile(r"(?i)public|model|voice|region|locale|language|version|"
                                        r"^(?!.*(api|key|secret|token|pass)).*_id$")
SETTING_READ_CALLS = {"getattr", "get", "getenv", "env", "config", "str", "int"}


def looks_random(value):
    """A key-like text: 16+ characters, letters and digits mixed, no spaces, not words or a plain URL."""
    words = [part for part in re.split(r"[-._/:\s]+", value) if len(part) >= 4 and part.isalpha()]
    return (len(value) >= RANDOM_TEXT_MINIMUM_LENGTH and is_secret_value(value) and any(c.isdigit() for c in value)
            and any(c.isalpha() for c in value) and not URL_VALUE_PATTERN.match(value) and len(words) < 2)


def secret_default_values(syntax_tree):
    """(setting name, default text) of getattr(settings, 'NAME', 'default'), os.environ.get('NAME', 'default'),
    os.getenv, env('NAME', default=...), config('NAME', default=...); ('auth', password) of auth=(user, 'password')."""
    for node in ast.walk(syntax_tree):
        if not isinstance(node, ast.Call):
            continue
        name = called_name(node)
        arguments = list(node.args)
        if name == "getattr" and len(arguments) == 3 and is_literal_text(arguments[1]) and is_literal_text(arguments[2]):
            yield arguments[1].value, arguments[2]
        elif name in SETTING_READ_CALLS and arguments and is_literal_text(arguments[0]):
            default = arguments[1] if len(arguments) > 1 else keyword_value(node, "default")
            if is_literal_text(default):
                yield arguments[0].value, default
        auth = keyword_value(node, "auth")
        if isinstance(auth, ast.Tuple) and len(auth.elts) == 2 and is_literal_text(auth.elts[1]):
            yield "auth_password", auth.elts[1]


def named_text_values(syntax_tree):
    """(name, text node) of name = "text", obj.name = "text", name="text" in a call and {"name": "text"}."""
    for node in ast.walk(syntax_tree):
        pairs = []
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            pairs = [(target.id if isinstance(target, ast.Name) else target.attr, node.value) for target in targets
                     if isinstance(target, (ast.Name, ast.Attribute))]
        elif isinstance(node, ast.Call):
            pairs = [(keyword.arg, keyword.value) for keyword in node.keywords if keyword.arg]
        elif isinstance(node, ast.Dict):
            pairs = [(key.value, value) for key, value in zip(node.keys, node.values) if is_literal_text(key)]
        for name, value in pairs:
            if is_literal_text(value):
                yield name, value


def mask_secret(value):
    return value[:SECRET_MASK_LENGTH] + "..."


AUTH_CHALLENGE_PATTERN = re.compile(r'\w+\s*=\s*"')   # realm="metrics": a parameter of a challenge, not credentials
DOCUMENTATION_KEY_PATTERN = re.compile(r"EXAMPLE")   # AKIAIOSFODNN7EXAMPLE: the sample key of the AWS documentation


DOCUMENTATION_TEXT_NAMES = {"DOCUMENTATION", "EXAMPLES", "RETURN"}   # the documentation of an Ansible module
URL_LIST_MINIMUM = 5   # a list of many URL texts: the test vectors of a URL validator, not the address of a server


def documentation_text_lines(syntax_tree):
    """Lines of the texts of DOCUMENTATION = r'''...''', EXAMPLES, RETURN at the top of a module: sample values."""
    lines = set()
    for node in syntax_tree.body if isinstance(syntax_tree, ast.Module) else ():
        if isinstance(node, ast.Assign) and is_literal_text(node.value) and any(
                isinstance(target, ast.Name) and target.id in DOCUMENTATION_TEXT_NAMES for target in node.targets):
            lines.update(range(node.value.lineno, node.value.end_lineno + 1))
    return lines


def url_list_line_numbers(syntax_tree):
    """Lines of the texts of a list, tuple or set of URL_LIST_MINIMUM or more URL texts."""
    lines = set()
    for node in ast.walk(syntax_tree):
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)) and len(node.elts) >= URL_LIST_MINIMUM and all(
                is_literal_text(item) and "://" in item.value for item in node.elts):
            lines.update(item.lineno for item in node.elts)
    return lines


FILE_NAME_PATTERN = re.compile(r"\.(?:json|txt|ya?ml|bin|onnx|model|pt|pem|crt|py|js|csv|xml|zip|gz|tar)$", re.IGNORECASE)


def url_part_line_numbers(syntax_tree):
    """Lines of the text values of a dict passed as kwargs= to a reverse call (reverse, eventreverse_absolute): the
    parts of a URL the code builds, a sample link of a preview, never a credential the code sends."""
    lines = set()
    for node in ast.walk(syntax_tree):
        if isinstance(node, ast.Call) and "reverse" in (called_name(node) or "").lower():
            kwargs = keyword_value(node, "kwargs")
            if isinstance(kwargs, ast.Dict):
                lines.update(value.lineno for value in kwargs.values if is_literal_text(value))
        # [link(order) for order in [{'code': 'F8VVL', 'secret': '6zzj...'}]]: sample rows of the URL parts above
        if isinstance(node, (ast.ListComp, ast.GeneratorExp, ast.SetComp)) and any(
                isinstance(inner, ast.Call) and "reverse" in (called_name(inner) or "").lower()
                and isinstance(keyword_value(inner, "kwargs"), ast.Dict) for inner in ast.walk(node.elt)):
            for generator in node.generators:
                if isinstance(generator.iter, (ast.List, ast.Tuple)):
                    lines.update(item.lineno for item in ast.walk(generator.iter) if is_literal_text(item))
    return lines


DEV_SECRET_FORMS = {"random-default", "secret-name", "url-password"}   # of a dev or test settings module: local values


def secret_literal_lines(syntax_tree, changed_lines):
    """{line: (description, form)} of secrets written as text: by the name they are given, or by a known key prefix;
    the form is a key of SUB_RULES_BY_FORM["SECRET_LITERAL"]."""
    found = {}
    text_lines = docstring_line_numbers(syntax_tree) | documentation_text_lines(syntax_tree)
    url_list_lines = url_list_line_numbers(syntax_tree)
    for node in ast.walk(syntax_tree):
        if is_literal_text(node) and node.lineno in changed_lines and node.lineno not in text_lines:
            known_match = KNOWN_SECRET_PATTERN.search(node.value)
            scheme_match = AUTH_SCHEME_VALUE_PATTERN.match(node.value)
            url_match = URL_PASSWORD_PATTERN.search(node.value)
            # f'Bearer resource_metadata="{url}"': a WWW-Authenticate challenge with a parameter, not a token
            is_challenge = node.value.startswith("Bearer") and bool(AUTH_CHALLENGE_PATTERN.match(node.value[6:].strip()))
            if known_match and not DOCUMENTATION_KEY_PATTERN.search(known_match.group(0)) and not is_challenge:
                found[node.lineno] = ("a text with a key ({})".format(mask_secret(known_match.group(0))), "known-key")
            elif scheme_match and is_secret_value(scheme_match.group(2)) \
                    and not AUTH_CHALLENGE_PATTERN.match(scheme_match.group(2)):   # WWW-Authenticate: Basic realm="x"
                found[node.lineno] = ("an Authorization value '{} {}'".format(
                    scheme_match.group(1), mask_secret(scheme_match.group(2))), "auth-scheme")
            elif url_match and node.lineno not in url_list_lines and not PLACEHOLDER_PASSWORD_PATTERN.match(url_match.group(2)) \
                    and url_match.group(2) != url_match.group(1) and url_match.group(3).lower() not in LOCAL_HOSTS \
                    and not is_self_describing_dummy(url_match.group(2)):   # powersync_password: names its own kind
                # postgres://app:app@localhost/app: the default of a local database, not a key of a server
                found[node.lineno] = ("a URL with a password ({})".format(mask_secret(node.value)), "url-password")
    for name, value_node in secret_default_values(syntax_tree):   # a random text as the fallback of a setting
        if value_node.lineno in changed_lines and value_node.lineno not in found and looks_random(value_node.value) \
                and not NOT_SECRET_SETTING_PATTERN.search(name) and not NOT_SECRET_NAME_PATTERN.search(name):
            found[value_node.lineno] = ("the default of {} ('{}')".format(name, mask_secret(value_node.value)),
                                        "random-default")
    url_part_lines = url_part_line_numbers(syntax_tree)
    for name, value_node in list(named_text_values(syntax_tree)) + list(secret_default_values(syntax_tree)):
        if value_node.lineno not in changed_lines or value_node.lineno in found:
            continue
        if FILE_NAME_PATTERN.search(name) or value_node.lineno in url_part_lines:
            continue   # {"tokenizer.json": "<sha256>"}: a file name; reverse(..., kwargs={"secret": "6zzj..."}): a URL part
        value = value_node.value
        is_named_secret = not NOT_SECRET_NAME_PATTERN.search(name) or bool(URL_CREDENTIALS_PATTERN.search(value))
        if SECRET_NAME_PATTERN.search(name) and is_named_secret and is_secret_value(value):
            found[value_node.lineno] = ("{} = '{}'".format(name, mask_secret(value)), "secret-name")
    return found


def check_secret_literals(file_path, syntax_tree, changed_lines, findings):
    """SECRET_LITERAL: a key, token or password written in the code (test files are not checked)."""
    if is_test_file(file_path) or BROWSER_TEST_FOLDER_PATTERN.search(file_path) or is_rehearsal_script(file_path):
        return   # tests, e2e servers and rehearsal scripts sign in with fixture values
    for line_number, (description, form) in sorted(secret_literal_lines(syntax_tree, changed_lines).items()):
        if form in DEV_SECRET_FORMS and is_dev_settings_file(file_path):
            continue
        findings.add(BLOCKING, file_path, line_number, "SECRET_LITERAL",
                     "{} is a secret written in the code: it stays in git history and in every copy of the "
                     "repository.".format(description),
                     "read it from the environment or settings (os.environ, settings.NAME), and replace the key: "
                     "the old one stays in git history", sub_rule=sub_rule_of("SECRET_LITERAL", form))


def literal_names(node):
    """Texts of a list or tuple of texts; ["__all__"] for "__all__"; None for anything else."""
    if is_literal_text(node):
        return [node.value]
    if isinstance(node, (ast.List, ast.Tuple)) and all(is_literal_text(element) for element in node.elts):
        return [element.value for element in node.elts]
    return None


def read_only_by_extra_kwargs(extra_kwargs_node):
    """Field names that extra_kwargs makes read-only: {"owner": {"read_only": True}}."""
    names = set()
    if not isinstance(extra_kwargs_node, ast.Dict):
        return names
    for key, value in zip(extra_kwargs_node.keys, extra_kwargs_node.values):
        if is_literal_text(key) and isinstance(value, ast.Dict) and any(
                is_literal_text(option) and option.value == "read_only" and isinstance(flag, ast.Constant)
                and flag.value is True for option, flag in zip(value.keys, value.values)):
            names.add(key.value)
    return names


def is_protected_class(class_name, depth=0):
    """OwnerField(serializers.HiddenField) of the project: it takes nothing from the client either."""
    if class_name in PROTECTED_FIELD_CLASSES:
        return True
    nodes = repository_class_nodes(class_name) if class_name.endswith("Field") and depth < MAX_MODEL_PARENT_DEPTH else ()
    return len(nodes) == 1 and any(is_protected_class(base, depth + 1) for base in class_base_names(nodes[0]) if base != class_name)


def is_protected_field(field_call):
    """A field declared on the serializer that the client cannot write: read_only, hidden, the current user."""
    if field_call is None:
        return False
    read_only_node = keyword_value(field_call, "read_only")
    field_class = called_name(field_call)
    return ((isinstance(read_only_node, ast.Constant) and read_only_node.value is True)
            or is_protected_class(field_class)
            or field_class.endswith("Serializer"))


def serializer_meta_parts(class_node):
    """(Meta class, {name: value node} of its assignments), or (None, {}) without a plain Meta."""
    for statement in class_node.body:
        if isinstance(statement, ast.ClassDef) and statement.name == "Meta" and not statement.bases:
            return statement, {target.id: item.value for item in statement.body if isinstance(item, ast.Assign)
                               for target in item.targets if isinstance(target, ast.Name)}
    return None, {}


def serializer_field_names(meta_values, repository_index):
    """Names in Meta.fields; the model fields for "__all__"; None when they cannot be read."""
    model_chain = attribute_chain(meta_values["model"]) if "model" in meta_values else []
    model = repository_index.model_for(model_chain[-1]) if model_chain else None
    model_fields = sorted(repository_index.model_field_index(model) or {}) if model else None
    if "fields" not in meta_values and "exclude" in meta_values:   # exclude = (...): every other field is accepted
        excluded = literal_names(meta_values["exclude"])
        return None if model_fields is None or excluded is None else [name for name in model_fields if name not in excluded]
    field_names = literal_names(meta_values.get("fields"))
    if field_names == ["__all__"]:
        field_names = model_fields
    left_out = literal_names(meta_values["exclude"]) if "exclude" in meta_values else None   # a form takes both, exclude wins
    return [name for name in field_names if name not in left_out] if field_names and left_out else field_names


def module_base_classes(class_node, module_classes, depth=0):
    """Classes of the same module the class extends, with their own bases (OwnedObjectSerializer of a
    CorrespondentSerializer)."""
    found = []
    for base_name in class_base_names(class_node):
        base = module_classes.get(base_name)
        if base is not None and base is not class_node and depth < MAX_MODEL_PARENT_DEPTH:
            found += [base] + module_base_classes(base, module_classes, depth + 1)
    return found


def is_not_user_link(field_name, model, repository_index):
    """The model field of an owner name holds no user: a text or number column (user = CharField, the name of the
    Ansible user; author = CharField of a feed entry), or a link to a model that is not a user model (owner -> Owner
    group, author -> Author of a book). organization is an owner by its target, it stays."""
    if model is None or field_name == "organization":
        return False
    target = repository_index.model_relations(model).get(field_name)
    if target:
        target_name = target.rsplit(".", 1)[-1]
        return repository_index.model_for(target_name) is not None and target_name not in repository_index.user_model_names()
    field_class = repository_index.model_field_classes.get(model, {}).get(field_name, "")
    return bool(field_class) and field_class not in RELATION_FIELD_KINDS \
        and not re.search(r"ForeignKey|OneToOne|ManyToMany|Related|Generic", field_class)


def writable_owner_fields(class_node, meta_values, repository_index, module_classes=None):
    """Owner fields (user, owner, ...) the client can write through a ModelSerializer."""
    field_names = serializer_field_names(meta_values, repository_index)
    read_only = literal_names(meta_values["read_only_fields"]) if "read_only_fields" in meta_values else []
    if field_names is None or read_only is None:
        return []
    read_only = set(read_only) | read_only_by_extra_kwargs(meta_values.get("extra_kwargs"))
    declared = {target.id: statement.value for statement in class_node.body if isinstance(statement, ast.Assign)
                and isinstance(statement.value, ast.Call) for target in statement.targets if isinstance(target, ast.Name)}
    # the class and its bases of the module that set or check the field in a method: validated_data["owner"]
    own_classes = [class_node] + module_base_classes(class_node, module_classes or {})
    method_texts = {node.value for owner_class in own_classes for statement in owner_class.body
                    if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef))
                    for node in ast.walk(statement) if is_literal_text(node)}
    method_names = {statement.name for owner_class in own_classes for statement in owner_class.body
                    if isinstance(statement, ast.FunctionDef)}
    model_chain = attribute_chain(meta_values["model"]) if "model" in meta_values else []
    model = repository_index.model_for(model_chain[-1]) if model_chain else None
    owner_names = OWNER_SERIALIZER_FIELDS | set(repository_index.owner_fields(model) if model else [])
    if model:
        read_only = read_only | repository_index.non_editable_fields(model)   # editable=False: DRF makes it read-only
    return [name for name in field_names if name in owner_names and name not in read_only
            and not is_protected_field(declared.get(name)) and name not in method_texts
            and name + "_id" not in method_texts   # validated_data["user_id"] = request.user.id overrides it
            and "validate_" + name not in method_names and not is_not_user_link(name, model, repository_index)
            and not is_library_model_field(name, model, repository_index)]


def literal_allowed_names(syntax_tree):
    """{NAME: set of texts} of module or class constants that are literal sets, lists or tuples of field names."""
    allowed = {}
    for node in ast.walk(syntax_tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            names = literal_names(node.value)
            if names is not None:
                allowed[node.targets[0].id] = set(names)
    return allowed


def check_setattr_from_request(file_path, syntax_tree, changed_lines, repository_index, findings):
    """MASS_ASSIGNMENT: setattr(obj, key, value) for every key the client sent, unless a literal list of allowed fields
    without owner fields guards it."""
    allowed = literal_allowed_names(syntax_tree)
    owner_names = set(OWNER_SERIALIZER_FIELDS)
    for model_name in repository_index.models_by_name:
        owner_names.update(repository_index.owner_fields(model_name))
    for node in ast.walk(syntax_tree):
        if not (isinstance(node, (ast.For, ast.AsyncFor)) and node.lineno in changed_lines
                and isinstance(node.target, ast.Tuple) and len(node.target.elts) == 2
                and isinstance(node.target.elts[0], ast.Name)):
            continue
        iter_chain = attribute_chain(node.iter)
        if not (iter_chain[-1:] == ["items"] and REQUEST_DATA_ATTRIBUTES.intersection(iter_chain)
                and ("request" in iter_chain or "initial_data" in iter_chain)):
            continue
        key_name = node.target.elts[0].id
        setattr_calls = [item for item in ast.walk(node) if isinstance(item, ast.Call) and called_name(item) == "setattr"
                         and len(item.args) == 3 and isinstance(item.args[1], ast.Name) and item.args[1].id == key_name]
        if not setattr_calls:
            continue
        guards = [item for item in ast.walk(node) if isinstance(item, ast.Compare) and isinstance(item.left, ast.Name)
                  and item.left.id == key_name and any(isinstance(op, ast.In) for op in item.ops)]
        guarded = False
        for guard in guards:
            container = guard.comparators[0]
            names = literal_names(container) if not isinstance(container, ast.Name) else (
                sorted(allowed[container.id]) if container.id in allowed else None)
            if names is not None and not owner_names.intersection(names):
                guarded = True
        if not guarded:
            findings.add(BLOCKING, file_path, setattr_calls[0].lineno, "MASS_ASSIGNMENT",
                         "setattr() for every field the client sends: the client sets any model field, the owner "
                         "and the counters included.",
                         "validate with a serializer, or check the key against a literal list of editable fields",
                         sub_rule="setattr-every-field")


def is_admin_form(file_path):
    """Forms of the Django admin: staff set any field there on purpose."""
    return bool(re.search(r"(^|/)admin(\.py$|/)", file_path))


def is_output_only_serializer(class_node):
    """to_representation builds its own dict without super(), and no create/update/validate: the serializer only
    prints an object (ReportsDetailSerializer), its Meta.fields never take client data."""
    methods = {statement.name: statement for statement in class_node.body
               if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef))}
    representation = methods.get("to_representation")
    if representation is None or any(name in ("create", "update", "save") or name.startswith("validate") for name in methods):
        return False
    return not any(isinstance(node, ast.Call) and called_name(node) == "super" for node in ast.walk(representation))


def imports_other_module(use_path, class_name, defining_path):
    """The file uses a same-named class of another module: it defines the name itself, or imports it from a module
    with another name (two PipelineSerializer in serializers/crud.py and serializers/internal.py)."""
    if not defining_path or use_path == defining_path:
        return False
    text = read_text(use_path)
    if re.search(r"^class\s+{}\b".format(re.escape(class_name)), text, re.MULTILINE):
        return True
    module = os.path.splitext(os.path.basename(defining_path))[0]
    for found in re.finditer(r"^\s*from\s+([\w.]+)\s+import\s+(\([^)]*\)|[^\n]*)", text, re.MULTILINE):
        if re.search(r"\b{}\b".format(re.escape(class_name)), found.group(2)):
            return found.group(1).rsplit(".", 1)[-1] != module
    return False


def passed_to_printing_helper(use_path, class_name):
    """self._fetch_single_record(pk, request, qs, PipelineSerializer): every read of that parameter in the helper of
    the file is a call of it without data= (serializer_cls(record).data): the helper only prints."""
    syntax_tree = parsed_repository_file(use_path)
    if syntax_tree is None:
        return False
    functions = {node.name: node for node in ast.walk(syntax_tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    found = False
    for call in (node for node in ast.walk(syntax_tree) if isinstance(node, ast.Call)):
        for position, argument in enumerate(call.args):
            if not (isinstance(argument, ast.Name) and argument.id == class_name):
                continue
            helper = functions.get(called_name(call))
            parameters = [item.arg for item in helper.args.args] if helper else []
            parameters = parameters[1:] if parameters[:1] in (["self"], ["cls"]) else parameters
            if position >= len(parameters):
                return False
            uses = [node for node in ast.walk(helper) if isinstance(node, ast.Name) and node.id == parameters[position]]
            calls = [node for node in ast.walk(helper) if isinstance(node, ast.Call)
                     and isinstance(node.func, ast.Name) and node.func.id == parameters[position]]
            if not calls or len(calls) != len(uses) or any(
                    keyword.arg == "data" for node in calls for keyword in node.keywords):
                return False
            found = True
    return found


def looped_and_called_without_data(file_path, line_number, class_name):
    """The class on this line is an item of a (a, X) pair of a for loop over a written list, and the loop calls the
    name it gets only with no arguments: for model, serializer_class in [(Config, X)]: serializer_class().to_repr..."""
    syntax_tree = parsed_repository_file(file_path)
    for loop in ast.walk(syntax_tree) if syntax_tree is not None else []:
        if not (isinstance(loop, (ast.For, ast.AsyncFor)) and isinstance(loop.iter, (ast.List, ast.Tuple))
                and isinstance(loop.target, ast.Tuple) and loop.iter.lineno <= line_number <= loop.iter.end_lineno):
            continue
        positions = {index for item in loop.iter.elts if isinstance(item, ast.Tuple)
                     for index, element in enumerate(item.elts) if isinstance(element, ast.Name) and element.id == class_name}
        if len(positions) != 1 or max(positions) >= len(loop.target.elts) \
                or not isinstance(loop.target.elts[max(positions)], ast.Name):
            return False
        target = loop.target.elts[max(positions)].id
        uses = [node for statement in loop.body for node in ast.walk(statement)
                if isinstance(node, ast.Name) and node.id == target]
        calls = [node for statement in loop.body for node in ast.walk(statement)
                 if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == target]
        return bool(calls) and len(calls) == len(uses) and not any(node.args or node.keywords for node in calls)
    return False


def balanced_call_arguments(text):
    """The arguments of a call up to its closing bracket: 'instance=obj).data, status=200)' -> 'instance=obj'."""
    depth = 0
    for index, character in enumerate(text):
        depth += {"(": 1, ")": -1}.get(character, 0)
        if depth < 0:
            return text[:index]
    return text


def serializer_never_takes_data(class_name, defining_path="", outer_names=()):
    """Every use of the serializer outside its definition prints an instance (X(annotation, context=...).data,
    X(annotations, many=True, read_only=True), a helper that only calls serializer_cls(record).data): no view or call
    passes client data=, so its writable fields never take input. Uses of a same-named class of another module do
    not count. A nested field (result = X(required=False)) takes input only through the serializer that declares it."""
    name = re.escape(class_name)
    calls, is_defined = 0, False
    for file_path, line_number, text in name_uses(class_name):
        if imports_other_module(file_path, class_name, defining_path):
            continue
        outer = nested_field_serializer(file_path, line_number, class_name)
        if outer and outer != class_name and outer not in outer_names \
                and len(outer_names) < MAX_MODEL_PARENT_DEPTH \
                and serializer_never_takes_data(outer, file_path, (*outer_names, class_name)):
            calls += 1   # result = X(required=False) in a serializer that itself never takes client data
            continue
        stripped = text.strip()
        if stripped.rstrip(",") == class_name and passed_to_printing_helper(file_path, class_name):
            calls += 1
            continue
        is_defined = is_defined or bool(re.match(r"class\s+{}\b".format(name), stripped))
        if re.match(r"class\s+{}\b".format(name), stripped) \
                or stripped.startswith(COMMENT_LINE_STARTS + IMPORT_LINE_STARTS) or stripped.rstrip(",") == class_name:
            continue
        if re.match(r"serializer_class\s*=", stripped) and (is_read_only_view_at(file_path, line_number) or names_it_for_the_schema(file_path, line_number)):
            calls += 1   # serializer_class = X of a List/Retrieve/Destroy view: it only prints rows
            continue
        if looped_and_called_without_data(file_path, line_number, class_name):
            calls += 1   # for config_class, serializer_class in [(VisualizerConfig, X), ...]: serializer_class()
            continue
        if re.search(r"=\s*([\w.]+\.)?{}\b(?!\()|\(([^()]*,\s*)?([\w.]+\.)?{}\s*[,)]".format(name, name), text):
            return False   # serializer_class = X, get_serializer_class returning X, a base class
        if not re.search(r"\b{}\(".format(name), text):
            continue   # the name in a docstring
        arguments = text[re.search(r"\b{}\(".format(name), text).end():].strip()
        if not arguments:   # X(\n    annotations, ...: the first argument on the next line
            source_lines = source_lines_of(read_text(file_path))
            arguments = source_lines[line_number].strip() if line_number < len(source_lines) else ""
        if re.search(r"\bread_only\s*=\s*True", text + " " + arguments) and "data=" not in text:
            calls += 1   # output = XSerializer(read_only=True): a nested field that only prints
            continue
        if re.match(r"instance\s*=", arguments) and not re.search(r"\bdata\s*=", balanced_call_arguments(arguments)):
            calls += 1   # Response(data=XSerializer(instance=obj).data): it prints the object, data= is the Response's
            continue
        first = re.match(r"(\w+)\s*(=)?", arguments)
        if not first or first.group(2) or "data=" in text or re.search(r"request|data|POST", first.group(1)):
            return False   # X(data=request.data), X(instance=...), X() with no instance
        calls += 1
    return calls > 0 or is_defined and calls == 0 and not uses_besides_definition(class_name, defining_path)


def nested_field_serializer(file_path, line_number, class_name):
    """Name of the serializer class whose body declares a field X(...) of that class on that line, or empty."""
    syntax_tree = parsed_repository_file(file_path)
    for node in ast.walk(syntax_tree) if syntax_tree is not None else []:
        if isinstance(node, ast.ClassDef) and node.name.endswith("Serializer") and any(
                isinstance(statement, ast.Assign) and statement.lineno == line_number
                and isinstance(statement.value, ast.Call) and called_name(statement.value) == class_name
                for statement in node.body):
            return node.name
    return ""


def uses_besides_definition(class_name, defining_path):
    """Lines that use the class other than its definition, imports and comments (the repository never uses it:
    no view passes data to it)."""
    return [use for use in name_uses(class_name) if not imports_other_module(use[0], class_name, defining_path)
            and not re.match(r"class\s+{}\b".format(re.escape(class_name)), use[2].strip())
            and not use[2].strip().startswith(COMMENT_LINE_STARTS + IMPORT_LINE_STARTS)]


# ObjectDetailViewMixin, ObjectBulkDestroyViewMixin: a project mixin named for a read or delete action only
READ_ONLY_VIEW_BASE = re.compile(r"^(?:ReadOnly|List|Retrieve|Destroy)\w*$|^\w*(?:Detail|List|Retrieve|Destroy|Delete)ViewMixin$")
GENERIC_VIEW_BASES = {"GenericViewSet", "GenericAPIView"}   # no handler of their own: the mixins next to them add them
WRITE_VIEW_BASE = re.compile(r"Create|Update|Edit|Write|Upsert|^(?:Model|Generic)?ViewSet$|^(?:Generic)?APIView$|^View$")


def names_it_for_the_schema(file_path, line_number):
    """class FileView(GenericAPIView): serializer_class = X, and its own post() never asks for a serializer: the name only serves the
    description of the interface. A base with handlers of its own (mixins, CreateAPIView, ViewSets) does ask."""
    syntax_tree = parsed_repository_file(file_path)
    around = [node for node in ast.walk(syntax_tree) if isinstance(node, ast.ClassDef) and node.lineno <= line_number <= node.end_lineno] if syntax_tree is not None else []
    if not around or not set(class_base_names(around[-1])) <= {"GenericAPIView", "APIView"}:
        return False
    return not any(isinstance(item, ast.Attribute) and item.attr in ("get_serializer", "get_serializer_class", "serializer_class") for item in ast.walk(around[-1]))


def is_read_only_view_at(file_path, line_number):
    """The class around this line is a List/Retrieve/Destroy view (RetrieveDestroyModelViewSet, ReadOnlyModelViewSet,
    ListAPIView) with no base or method that writes: its serializer never takes client data."""
    syntax_tree = parsed_repository_file(file_path)
    if syntax_tree is None:
        return False
    classes = [node for node in ast.walk(syntax_tree) if isinstance(node, ast.ClassDef)
               and node.lineno <= line_number <= (node.end_lineno or node.lineno)]
    if not classes:
        return False
    return is_read_only_view_class(max(classes, key=lambda node: node.lineno), MAX_MODEL_PARENT_DEPTH)


def project_class_definition(class_name):
    """The ClassDef of class_name when one Python file of the repository defines it; None otherwise."""
    definitions = [(path, line) for path, line, text in name_uses(class_name) if path.endswith(".py")
                   and re.match(r"class\s+{}\b".format(re.escape(class_name)), text.strip())]
    if len(definitions) != 1:
        return None
    syntax_tree = parsed_repository_file(definitions[0][0])
    return next((node for node in ast.walk(syntax_tree) if isinstance(node, ast.ClassDef) and node.name == class_name
                 and node.lineno == definitions[0][1]), None) if syntax_tree is not None else None


def is_read_only_view_class(view, depth):
    """A List/Retrieve/Destroy view with no base or method that writes; a base of the project
    (VisualizerConfigViewSet(PythonConfigViewSet) -> AbstractConfigViewSet(ReadOnlyModelViewSet)) is read the same way."""
    bases = class_base_names(view)
    methods = {statement.name for statement in view.body if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef))}
    if any(READ_ONLY_VIEW_BASE.match(base) for base in bases):   # ListModelMixin + GenericViewSet: the mixins decide
        bases = [base for base in bases if base not in GENERIC_VIEW_BASES]
    if any(WRITE_VIEW_BASE.search(base) for base in bases) or methods & WRITE_VIEW_METHODS:
        return False
    if any(READ_ONLY_VIEW_BASE.match(base) for base in bases):
        return True
    if depth <= 0:
        return False
    parents = [project_class_definition(base) for base in bases if not base.endswith(("Mixin", "ABCMeta", "object"))]
    return bool(parents) and all(parent is not None and is_read_only_view_class(parent, depth - 1) for parent in parents)


def form_used_only_in_admin(class_name, defining_path):
    """Every use of the form outside its definition and imports is in an admin module (ModelAdmin.form = X)."""
    uses = uses_besides_definition(class_name, defining_path)
    return bool(uses) and all(is_admin_form(use[0]) for use in uses)


def owner_states(class_node, names, file_path):
    """{name: owner_fields.OWNER_DECIDES or OWNER_UNKNOWN} of the fields a client may write."""
    if not names:
        return {}
    known, info = owner_fields.owner_fields(), project_model().function_at(class_node, file_path)
    if any(name.endswith("ModelForm") for name in class_base_names(class_node)):
        states = {name: known.form_state(info, name) if info is not None else owner_fields.OWNER_UNKNOWN for name in names}
    else:
        serializer = known.inputs.serializer_at(class_node, file_path)
        states = {name: known.state(serializer, name) if serializer is not None else owner_fields.OWNER_UNKNOWN for name in names}
    return states


def check_writable_owner(file_path, syntax_tree, changed_lines, repository_index, findings):
    """WRITABLE_OWNER: a ModelSerializer lets the client set the owner of the object."""
    module_classes = {node.name: node for node in ast.walk(syntax_tree) if isinstance(node, ast.ClassDef)}
    for class_node in ast.walk(syntax_tree):
        if not (isinstance(class_node, ast.ClassDef)
                and any(name.endswith(("ModelSerializer", "ModelForm")) for name in class_base_names(class_node))):
            continue
        meta_class, meta_values = serializer_meta_parts(class_node)
        if meta_class is None or ("fields" not in meta_values and "exclude" not in meta_values):
            continue
        meta_first, meta_last = node_line_range(meta_class)
        if class_node.lineno not in changed_lines and not changed_lines.intersection(range(meta_first, meta_last + 1)):
            continue
        if any(name.endswith("ModelForm") for name in class_base_names(class_node)) and (
                is_admin_form(file_path) or "Admin" in class_node.name
                or form_used_only_in_admin(class_node.name, file_path)):
            continue
        if is_output_only_serializer(class_node) or class_node.name.endswith("Serializer") \
                and serializer_never_takes_data(class_node.name, file_path):
            continue
        states = owner_states(class_node, writable_owner_fields(class_node, meta_values, repository_index, module_classes), file_path)
        for field_name in ([name for name in states if states[name] == owner_fields.OWNER_DECIDES] or list(states))[:1]:
            declared = [statement.lineno for statement in class_node.body if isinstance(statement, ast.Assign)
                        and any(isinstance(target, ast.Name) and target.id == field_name for target in statement.targets)]
            line = declared[0] if declared else (meta_values.get("fields") or meta_values["exclude"]).lineno
            fix_hint = ("add '{0}' to read_only_fields (or {0} = HiddenField(default=CurrentUserDefault())) and set it "
                        "in the view: serializer.save({0}=request.user)".format(field_name))
            if states[field_name] == owner_fields.OWNER_DECIDES:
                findings.add(CHECK, file_path, line, "WRITABLE_OWNER",   # at the declared field: that is where to fix it
                             "{} (an address may lead here for the staff only, or for nobody): {} accepts {} from the client (in Meta.fields, not read-only): "
                             "a user can make another user the {} of the object.".format(DOUBTED, class_node.name, field_name, field_name), fix_hint,
                             sub_rule=sub_rule_of("WRITABLE_OWNER", "ModelForm" if any(
                                 name.endswith("ModelForm") for name in class_base_names(class_node)) else "ModelSerializer"))
            else:
                findings.add(CHECK, file_path, line, "WRITABLE_OWNER",
                             "{} accepts {} from the client, and no place is found where the project decides by {} who may see or change "
                             "the object: check who sends it and what it opens.".format(class_node.name, field_name, field_name),
                             "if the client must not choose it, " + fix_hint, sub_rule=sub_rule_of("WRITABLE_OWNER", "unproven"))
