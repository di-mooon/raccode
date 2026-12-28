"""Views and endpoints: who may call them, what they read and answer."""
import collections
import functools
import os
import re

from raccode.core import PLAIN_GREP, is_test_file, read_text, run_process, source_lines_of
from raccode.syntax import (
    ast, attribute_chain, build_parent_map, called_name, class_base_names, holds_nodes, is_false_constant,
    is_literal_text, is_true_constant, keyword_value, node_line_range, own_nodes, parameter_names,
)
from raccode.shapes import QUERY_MANAGERS
from raccode.index import (
    MAX_MODEL_PARENT_DEPTH, OWNER_FIELD_NAMES, SELF_REFERENCE, TENANT_PATTERN, parsed_repository_file,
)
from raccode.facts import (
    MANAGER_CALL_CHAIN_LENGTH, OAUTH_COMPLETE_CALLS, OBJECT_KEY_LOOKUPS, REQUEST_INPUT_NAMES, SAVE_METHODS,
    SERVER_CALLBACK_NAME_PATTERN, VALUE_CONVERSION_CALLS, VIEW_DECORATOR_NAMES, VIEW_REQUEST_PARAMETER, is_test_module,
    name_uses, queried_model,
)


def mentions_current_user(node):
    """The expression reads request.user (or self.request.user)."""
    return any(isinstance(item, ast.Attribute) and attribute_chain(item)[-2:] == [VIEW_REQUEST_PARAMETER, "user"]
               for item in ast.walk(node))


def permission_names(node):
    return {(attribute_chain(item) or [""])[-1] for item in ast.walk(node) if isinstance(item, (ast.Name, ast.Attribute))}


SUBQUERY_WRAPPERS = {"Subquery", "Exists", "ArraySubquery"}


# a field a client must not set on a row it may edit: soft delete, access, roles, secrets, ownership
SENSITIVE_FIELD_PATTERN = re.compile(r"^(?:is_)?(?:deleted|active|staff|superuser|admin|role|roles|permissions?|"
                                     r"password|\w*token|secret|api_key|owner|user|verified|approved)(?:_at|_by|_id)?$")
READ_ONLY_VIEW_BASES = {"ReadOnlyModelViewSet", "ListAPIView", "RetrieveAPIView", "ListModelMixin",
                        "RetrieveModelMixin", "GenericViewSet", "GenericAPIView", "ViewSet", "APIView", "View",
                        "ListView", "DetailView", "TemplateView", "ViewSetMixin"}
WRITE_VIEW_METHODS = {"post", "put", "patch", "create", "update", "partial_update", "perform_create",
                      "perform_update"}
READ_ACTION_WORDS = {"list", "retrieve", "GET", "SAFE_METHODS", "metadata"}


@functools.lru_cache(maxsize=None)
def serializer_takes_input(serializer_name, repository_index, defining_path=""):
    """Some code may hand client data to the serializer: Name(data=...), a subclass, a nested field without
    read_only=True, serializer_class of a view that writes, a return in get_serializer_class outside a
    list/retrieve branch, or any other use the code cannot read. Only output uses mean it never accepts input.
    A file that defines or imports a same-named class of another module uses that other class."""
    exit_code, output, _ = run_process(["git", "grep", "-l", "-I", "-w", serializer_name, "--", "*.py"])
    for file_path in output.splitlines() if exit_code == 0 else []:
        if is_test_file(file_path):
            continue   # tests post data to every serializer: that is no use of the application
        syntax_tree = parsed_repository_file(file_path)
        if syntax_tree is None:
            return True
        if defining_path and uses_same_named_class(syntax_tree, file_path, serializer_name, defining_path):
            continue
        if serializer_used_for_input(syntax_tree, serializer_name, repository_index):
            return True
    return False


def uses_same_named_class(syntax_tree, use_path, class_name, defining_path):
    """The file defines a class of that name itself, or imports the name from a module that is neither the defining
    file nor a package above it (from plane.api.serializers import X while X of plane/app/serializers/x.py)."""
    if use_path == defining_path:
        return False
    if any(isinstance(node, ast.ClassDef) and node.name == class_name for node in syntax_tree.body):
        return True
    defined = os.path.splitext(defining_path)[0]
    for node in ast.walk(syntax_tree):
        if not (isinstance(node, ast.ImportFrom) and any(alias.name == class_name for alias in node.names)):
            continue
        module_path = (node.module or "").replace(".", "/")
        if node.level:
            base = os.path.dirname(use_path)
            for _ in range(node.level - 1):
                base = os.path.dirname(base)
            module_path = os.path.normpath(os.path.join(base, module_path)) if module_path else base
            matches = defined == module_path or defined.startswith(module_path.rstrip("/") + "/")
        else:
            matches = defined.endswith("/" + module_path) or defined == module_path \
                or ("/" + module_path + "/") in ("/" + defined)
        return not matches
    return False


def serializer_used_for_input(syntax_tree, serializer_name, repository_index):
    parents = {}
    for node in ast.walk(syntax_tree):
        for child in ast.iter_child_nodes(node):
            parents[id(child)] = node
    for node in ast.walk(syntax_tree):
        if not (isinstance(node, ast.Name) and node.id == serializer_name
                or isinstance(node, ast.Attribute) and node.attr == serializer_name):
            continue
        if isinstance(parents.get(id(node)), ast.Attribute):
            continue   # the inner part of a longer chain: the outer node is checked
        if not serializer_use_is_output(node, parents, repository_index):
            return True
    return False


def serializer_use_is_output(node, parents, repository_index):
    parent = parents.get(id(node))
    if isinstance(parent, ast.ClassDef) and node in parent.bases:
        return False   # class Sub(Name): the subclass may take input
    if isinstance(parent, ast.Call) and parent.func is node:
        names = {keyword.arg for keyword in parent.keywords}
        if names & {"data", "partial"} or len(parent.args) >= 2:
            return data_keys_whitelisted(parent, parents)
        holder = parents.get(id(parent))
        if isinstance(holder, ast.Assign) and isinstance(parents.get(id(holder)), ast.ClassDef):
            return is_true_constant(keyword_value(parent, "read_only"))   # a nested field of another serializer
        return True   # Name(instance), Name(rows, many=True): output
    if isinstance(parent, ast.Assign) and parent.value is node and isinstance(parents.get(id(parent)), ast.ClassDef) \
            and any(isinstance(target, ast.Name) and target.id == "serializer_class" for target in parent.targets):
        return not view_class_writes(parents[id(parent)], repository_index) \
            or routes_only_own_handlers(parents[id(parent)])
    if isinstance(parent, ast.Return):
        branch = parents.get(id(parent))
        while branch is not None and not isinstance(branch, (ast.If, ast.FunctionDef, ast.AsyncFunctionDef)):
            branch = parents.get(id(branch))
        return isinstance(branch, ast.If) and parent in [item for item in ast.walk(ast.Module(body=branch.body))] \
            and bool(READ_ACTION_WORDS & {item.value for item in ast.walk(branch.test) if is_literal_text(item)}
                     | {item.attr for item in ast.walk(branch.test) if isinstance(item, ast.Attribute)}
                     | {item.id for item in ast.walk(branch.test) if isinstance(item, ast.Name)})
    if isinstance(parent, ast.Dict) and node in parent.values:
        key = parent.keys[parent.values.index(node)]
        return is_literal_text(key) and key.value in READ_ACTION_WORDS
    if isinstance(parent, (ast.ImportFrom, ast.alias)):
        return True
    if isinstance(parent, ast.keyword) and parent.arg in ("responses", "response_serializer"):
        return True
    return False


def is_account_link(field, target, user_models):
    """The relation names who the row belongs to: an owner name (user, owner, author, created_by, account), a tenant
    (organization, team, workspace) by field or target, or any link to the user model (members, assignees)."""
    return field.startswith(OWNER_FIELD_NAMES) or bool(TENANT_PATTERN.search(field)) \
        or bool(target) and (bool(TENANT_PATTERN.search(target)) or target in user_models) \
        or bool(SENSITIVE_FIELD_PATTERN.search(field))


def owned_by_account(index, model_name, seen=None):
    """The rows belong to accounts: the model is a user model, links to one, has a relation with an owner name
    (owner -> Organization), or links to such a model; an unknown model counts as owned. Unlike is_owned, an owner
    name on a plain value field (user = CharField()) is no account."""
    seen = set() if seen is None else seen
    if model_name in seen:
        return False
    seen.add(model_name)
    user_models = index.user_model_names()
    if model_name in user_models or model_name not in index.models_by_name:
        return True
    return any(target in user_models or field.startswith(OWNER_FIELD_NAMES) or target != SELF_REFERENCE
               and owned_by_account(index, target, seen) for field, target in index.model_relations(model_name).items())


PROTECTED_FIELD_CLASSES = {"HiddenField", "ReadOnlyField", "SerializerMethodField", "StringRelatedField"}


def declared_field_is_protected(call_node):
    """A declared serializer field the client cannot set: read_only=True, HiddenField, SerializerMethodField,
    ReadOnlyField or StringRelatedField. A writable field with default=CurrentUserDefault() is not: a value sent by the client wins."""
    return called_name(call_node) in PROTECTED_FIELD_CLASSES or is_true_constant(keyword_value(call_node, "read_only"))


SERIALIZER_OF_VIEW_NAMES = {"get_serializer", "get_serializer_class", "serializer_class"}


def routes_only_own_handlers(class_node):
    """Every use of the viewset is View.as_view({"post": "create", ...}), each action it maps is a method of the class
    itself and none of them reads the view's serializer (self.get_serializer, self.serializer_class): the
    inherited handlers that would build serializer_class from the request are never routed."""
    own = {item.name: item for item in class_node.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))}
    if any(isinstance(node, ast.Attribute) and node.attr in SERIALIZER_OF_VIEW_NAMES
           for item in own.values() for node in ast.walk(item)):
        return False
    routed = False
    for file_path in {use[0] for use in name_uses(class_node.name)}:
        syntax_tree = parsed_repository_file(file_path)
        if syntax_tree is None:
            return False
        parents = build_parent_map(syntax_tree)
        for node in ast.walk(syntax_tree):
            if isinstance(node, ast.ClassDef) and class_node.name in class_base_names(node):
                return False   # a subclass may route more
            if not (isinstance(node, ast.Name) and node.id == class_node.name):
                continue
            attribute = parents.get(node)
            call = parents.get(attribute)
            if not (isinstance(attribute, ast.Attribute) and attribute.attr == "as_view" and isinstance(call, ast.Call)
                    and call.args and isinstance(call.args[0], ast.Dict)):
                return False   # router.register(View), a plain as_view(): every inherited action is routed
            actions = call.args[0].values
            if not all(is_literal_text(action) and action.value in own for action in actions):
                return False
            routed = True
    return routed


def is_key_list(node):
    """ALLOWED_FIELDS, ("name", "description"), self.WRITABLE: a fixed list of keys, not the request."""
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return all(is_literal_text(item) for item in node.elts)
    name = node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else ""
    return name.isupper()   # a constant of keys by convention; a local name may hold request.data.keys()


def data_keys_whitelisted(call_node, parents):
    """Name(instance, data=filtered) where filtered = {k: v for k, v in request.data.items() if k in ALLOWED_FIELDS}
    or {k: request.data[k] for k in WRITABLE_FIELDS if k in request.data} in the same function: only the keys of a
    fixed list reach the serializer."""
    data = keyword_value(call_node, "data")
    if not isinstance(data, ast.Name):
        return False
    function_node = parents.get(id(call_node))
    while function_node is not None and not isinstance(function_node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        function_node = parents.get(id(function_node))
    if function_node is None:
        return False
    values = [statement.value for statement in ast.walk(function_node) if isinstance(statement, ast.Assign)
              and any(isinstance(target, ast.Name) and target.id == data.id for target in statement.targets)]
    if not values or not all(isinstance(value, ast.DictComp) and len(value.generators) == 1 for value in values):
        return False
    for value in values:
        generator = value.generators[0]
        key = value.key
        from_list = is_key_list(generator.iter) and isinstance(generator.target, ast.Name) \
            and isinstance(key, ast.Name) and key.id == generator.target.id
        filtered = isinstance(key, ast.Name) and any(
            isinstance(test, ast.Compare) and isinstance(test.left, ast.Name) and test.left.id == key.id
            and len(test.ops) == 1 and isinstance(test.ops[0], ast.In) and is_key_list(test.comparators[0])
            for test in generator.ifs)
        if not (from_list or filtered):
            return False
    return True


def view_class_writes(class_node, repository_index, depth=0):
    """The view can take a request body: a write method of its own or a base that is not a read-only view."""
    if any(isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name in WRITE_VIEW_METHODS
           for item in class_node.body):
        return True
    for base in class_base_names(class_node):
        if base in READ_ONLY_VIEW_BASES or base.endswith("Mixin") and not any(
                word in base for word in ("Create", "Update", "Destroy", "Bulk", "Write", "Edit")):
            continue
        known = repository_class_nodes(base) if depth < MAX_MODEL_PARENT_DEPTH else []
        if not known or any(view_class_writes(item, repository_index, depth + 1) for item in known):
            return True
    return False


@functools.lru_cache(maxsize=None)
def files_by_class_name():
    """Name of a class -> tracked Python files with "class Name", from one git grep of the repository."""
    exit_code, output, _ = run_process([*PLAIN_GREP, "-o", r"class\s+[A-Za-z0-9_]+", "--", "*.py"])
    files = {}
    for line in output.split("\n") if exit_code == 0 else []:
        file_path, _, text = line.partition("\0")
        if text:
            files.setdefault(text.split()[-1], {})[file_path] = True
    return files


@functools.lru_cache(maxsize=None)
def files_by_function_name():
    """Name of a function or method -> tracked Python files with "def name(", from one git grep of the repository."""
    exit_code, output, _ = run_process([*PLAIN_GREP, "-o", r"def\s+[A-Za-z0-9_]+\(", "--", "*.py"])
    files = {}
    for line in output.split("\n") if exit_code == 0 else []:
        file_path, _, text = line.partition("\0")
        if text:
            files.setdefault(text[:-1].split()[-1], {})[file_path] = True
    return files


CLASS_SEARCHES_BEFORE_MAP = FUNCTION_SEARCHES_BEFORE_MAP = 3
function_searches = []   # as class_searches
class_searches = []   # names asked so far: a small review asks for one or two, one grep each is cheaper than the map


def files_with_class(class_name):
    class_searches.append(class_name)
    if len(class_searches) > CLASS_SEARCHES_BEFORE_MAP and re.fullmatch(r"[A-Za-z0-9_]+", class_name):
        return files_by_class_name().get(class_name, ())
    exit_code, output, _ = run_process([*PLAIN_GREP, "-l", r"class\s+{}\b".format(re.escape(class_name)), "--", "*.py"])
    return output.split("\0")[:-1] if exit_code == 0 else ()


def files_with_function(function_name):
    function_searches.append(function_name)
    if len(function_searches) > FUNCTION_SEARCHES_BEFORE_MAP and re.fullmatch(r"[A-Za-z0-9_]+", function_name):
        return files_by_function_name().get(function_name, ())
    exit_code, output, _ = run_process([*PLAIN_GREP, "-l", r"def\s+{}\(".format(re.escape(function_name)), "--", "*.py"])
    return output.split("\0")[:-1] if exit_code == 0 else ()


@holds_nodes
@functools.lru_cache(maxsize=None)
def repository_class_nodes(class_name):
    """Every definition of a class of that name in the repository (git grep for "class Name")."""
    nodes = []
    for file_path in files_with_class(class_name):
        syntax_tree = parsed_repository_file(file_path)
        nodes += [node for node in ast.walk(syntax_tree) if isinstance(node, ast.ClassDef)
                  and node.name == class_name] if syntax_tree else []
    return tuple(nodes)


@holds_nodes
@functools.lru_cache(maxsize=256)
def serializer_guarded_node_ids(function_node):
    """Ids of the nodes in a per-row method that run no query per row: the decorators (their arguments are built once),
    the operands after getattr(obj, "annotated") or obj.attribute in an `or` (a fallback for a missing annotation),
    and the whole method when it tests the prefetch cache itself."""
    texts = {item.value for item in ast.walk(function_node) if is_literal_text(item)}
    names = {called_name(item) for item in ast.walk(function_node) if isinstance(item, ast.Call)}
    if any("prefetched" in name.lower() for name in names) or "_prefetched_objects_cache" in texts or any(
            isinstance(item, ast.Attribute) and item.attr == "_prefetched_objects_cache" for item in ast.walk(function_node)):
        return frozenset(id(item) for item in ast.walk(function_node))
    ids = {id(item) for decorator in function_node.decorator_list for item in ast.walk(decorator)}
    for item in ast.walk(function_node):
        if isinstance(item, ast.BoolOp) and isinstance(item.op, ast.Or) and len(item.values) >= 2 \
                and isinstance(item.values[0], ast.Call) and called_name(item.values[0]) == "getattr":
            ids.update(id(inner) for value in item.values[1:] for inner in ast.walk(value))
        if isinstance(item, ast.If) and (is_detail_view_test(item.test) or is_serializer_memo_test(item)):
            ids.update(id(inner) for statement in item.body for inner in ast.walk(statement))
    return frozenset(ids)


def is_serializer_memo_test(if_node):
    """if not hasattr(self, "names"): self.names = {...User.objects.filter(pk__in=ids)}: the result is kept on the
    serializer, the query runs once for the whole list."""
    test = if_node.test
    if not (isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not) and isinstance(test.operand, ast.Call)
            and called_name(test.operand) == "hasattr" and len(test.operand.args) == 2
            and attribute_chain(test.operand.args[0]) == ["self"] and is_literal_text(test.operand.args[1])):
        return False
    attribute = test.operand.args[1].value
    return any(isinstance(node, ast.Assign) and any(attribute_chain(target) == ["self", attribute]
                                                     and isinstance(target, ast.Attribute) for target in node.targets)
               for statement in if_node.body for node in ast.walk(statement))


def is_detail_view_test(test):
    """if self.is_detail_view: / if view.action == "retrieve": / getattr(view, "action", None) == "retrieve" and ...:
    the branch runs for one object, never per row."""
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And):
        return any(is_detail_view_test(value) for value in test.values)
    chain = attribute_chain(test)
    if len(chain) >= 2 and chain[0] == "self" and "detail" in chain[-1].lower():
        return True
    if not (isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq)
            and is_literal_text(test.comparators[0]) and test.comparators[0].value == "retrieve"):
        return False
    left = test.left
    if isinstance(left, ast.Call) and called_name(left) == "getattr" and len(left.args) >= 2:
        return is_literal_text(left.args[1]) and left.args[1].value == "action"
    return (attribute_chain(left) or [""])[-1] == "action"


@holds_nodes
@functools.lru_cache(maxsize=256)
def detail_only_methods(class_node):
    """Methods of a serializer that run only for one object: every self.<method>( call in the class is in the
    branch of a detail test (if view.action == "retrieve" and ...: obj = self.get_current_version(obj))."""
    def own_method(call):
        chain = attribute_chain(call.func) if isinstance(call, ast.Call) else []
        return chain[1] if len(chain) == 2 and chain[0] == "self" else ""
    detail_calls = {id(inner): own_method(inner) for item in ast.walk(class_node)
                    if isinstance(item, ast.If) and is_detail_view_test(item.test)
                    for statement in item.body for inner in ast.walk(statement) if own_method(inner)}
    unguarded = {own_method(item) for item in ast.walk(class_node) if own_method(item) and id(item) not in detail_calls}
    return frozenset(set(detail_calls.values()) - unguarded)


STANDARD_HANDLER_VERBS = {"list": "get", "retrieve": "get", "create": "post", "update": "put", "partial_update": "patch",
                          "destroy": "delete", "get": "get", "post": "post", "put": "put", "patch": "patch",
                          "delete": "delete"}

NOT_OBJECT_PARAMETERS = {"self", VIEW_REQUEST_PARAMETER, "format", "fmt", "lang", "language",
                         "locale"}   # js_catalog(request, lang); exchange(self, request, fmt=None) of a format suffix


DEPENDENCY_MARKERS = {"Depends", "Security"}


def injected_parameter_names(function_node):
    """FastAPI parameters the framework fills in, not the client: user: User = Depends(current_user),
    session: Annotated[Session, Depends(get_session)]."""
    arguments = function_node.args
    positional = arguments.posonlyargs + arguments.args
    defaults = [None] * (len(positional) - len(arguments.defaults)) + list(arguments.defaults) \
        + list(arguments.kw_defaults)
    names = set()
    for argument, default in zip(positional + arguments.kwonlyargs, defaults):
        markers = [item for item in (default, argument.annotation) if item is not None]
        if any(isinstance(inner, ast.Call) and called_name(inner) in DEPENDENCY_MARKERS
               for marker in markers for inner in ast.walk(marker)):
            names.add(argument.arg)
    return names


def passes_parameter(argument, parameters):
    """The argument is a parameter of the function, or one converted (pk, int(pk), str(pk)), or a value the client
    sent (request.data['id'], self.kwargs['pk'])."""
    while isinstance(argument, ast.Call) and called_name(argument) in VALUE_CONVERSION_CALLS and argument.args:
        argument = argument.args[0]
    if isinstance(argument, ast.Name):
        return argument.id in parameters
    return bool((REQUEST_INPUT_NAMES - {"request"}).intersection(attribute_chain(argument)))


def caller_names(function_node):
    """Names of the function that only ever hold request.user or what is reached from it: user = request.user."""
    values = collections.defaultdict(list)
    for node in own_nodes(function_node):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    values[target.id].append(node.value)
    bound = collections.Counter(node.id for node in own_nodes(function_node) if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store))
    names, before = set(), None
    while names != before:
        before = set(names)
        names = {name for name, sources in values.items() if bound[name] == len(sources)
                 and all(starts_at_caller(source, before) for source in sources)}
    return names


def starts_at_caller(node, names):
    """request.user, a row or rows reached from it (request.user.orders.all()), a serializer of these and its .data.
    names: caller_names of the function."""
    while True:
        if isinstance(node, ast.Name):
            return node.id in names
        if isinstance(node, ast.Attribute):
            if attribute_chain(node) in ([VIEW_REQUEST_PARAMETER, "user"], ["self", VIEW_REQUEST_PARAMETER, "user"]):
                return True
            node = node.value
        elif isinstance(node, ast.Subscript):
            node = node.value
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            node = node.func
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id[:1].isupper():
            node = node.args[0] if node.args else keyword_value(node, "instance")
        else:
            return False


def reaches_object(function_node, module_functions, repository_index, seen=None, parameters=None):
    """The function reads a model, or hands a parameter from the url (an id) to code outside the module that may read
    one (a function of the same module is followed). False: an error page that only renders a template with its code,
    a view that answers a constant: there is no object of another user to refuse."""
    if repository_index is None:
        return True
    seen = set() if seen is None else seen
    seen.add(function_node.name)
    if parameters is None:
        parameters = set(parameter_names(function_node)) - NOT_OBJECT_PARAMETERS \
            - injected_parameter_names(function_node)
    if any(isinstance(node, ast.Call) and called_name(node) in SIGNED_LINK_CALLS
           and any(passes_parameter(argument, parameters) for argument in node.args) for node in own_nodes(function_node)):
        return False   # TimestampSigner().unsign_object(signed_payload): the server signed the ids, the client cannot pick others
    for node in own_nodes(function_node):
        if isinstance(node, ast.Attribute) and node.attr == "kwargs":
            return True   # self.kwargs['pk']
        if not isinstance(node, ast.Call):
            continue
        chain = attribute_chain(node)
        if len(chain) == MANAGER_CALL_CHAIN_LENGTH and chain[1] in QUERY_MANAGERS and chain[2] in WHOLE_TABLE_AGGREGATES:
            continue   # OrmQ.objects.count(): a number of the whole table, no object of anybody
        if queried_model(node, repository_index) or called_name(node) in ("get_object", "get_queryset") or len(
                chain) >= 3 and chain[1] in QUERY_MANAGERS and chain[0][:1].isupper():   # Board.objects.all()
            return True
        name = node.func.id if isinstance(node.func, ast.Name) else ""
        if called_name(node) in SIGNAL_SEND_CALLS and any(keyword.arg == "sender" for keyword in node.keywords):
            continue   # user_search.send(sender=self, query=...): a signal tells listeners, it looks nothing up
        if called_name(node) in VALUE_CONVERSION_CALLS or chain[:1] == ["super"]:
            continue   # int(pk) reads nothing; super().get(request, *args, **kwargs) of a view without a queryset
        if called_name(node) in URL_AND_SIGNATURE_CALLS:
            continue   # reverse(name, kwargs=kwargs) builds a url; TimestampSigner().unsign_object(token) checks a signature
        if name in module_functions:
            if name not in seen and reaches_object(module_functions[name], module_functions, repository_index, seen):
                return True
            continue
        passed = [argument for argument in node.args if passes_parameter(argument, parameters)] + [
            keyword.value for keyword in node.keywords if keyword.arg != "status" and passes_parameter(keyword.value, parameters)]
        if passed and not all(starts_at_caller(value, caller_names(function_node)) for value in passed):
            return True   # status=error_code is the code of the answer, not a lookup; UserSerializer(request.user).data is no input
    return False


SIGNAL_SEND_CALLS = {"send", "send_robust"}
# calls that read no row: build a url from the values, or check the signature of a link the server signed
SIGNED_LINK_CALLS = {"unsign", "unsign_object"}
URL_AND_SIGNATURE_CALLS = {"reverse", "reverse_lazy", "url_for"} | SIGNED_LINK_CALLS
WHOLE_TABLE_AGGREGATES = {"count", "exists"}
ORM_WRITE_METHODS = SAVE_METHODS | {"create", "update", "bulk_create", "bulk_update", "get_or_create", "update_or_create"}
RESPONSE_CALLS = {"Response", "JsonResponse", "HttpResponse"}


def is_constant(node):
    try:
        ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return False
    return True


def local_plain_serializer(class_node, serializer_name, module_tree):
    """serializer_class names a serializer of the same module without Meta.model: input fields only, no rows."""
    for node in module_tree.body if module_tree is not None else []:
        if isinstance(node, ast.ClassDef) and node.name == serializer_name:
            return not any(isinstance(item, ast.ClassDef) and item.name == "Meta" for item in node.body) \
                and not any("Model" in base for base in class_base_names(node))
    return False


def answers_constant_without_writes(class_node, methods):
    """The view takes no id (no self.kwargs, no url parameter, no pk=/id= lookup), writes no row and every handler
    answers a constant (Response({'status': 'ok'})): a magic login link sent by email, no object of a user to refuse
    or to show."""
    handlers = [method for method in methods.values() if is_view_handler(method)]
    if not handlers or any(set(parameter_names(method)) - NOT_OBJECT_PARAMETERS - {"args", "kwargs"} for method in handlers):
        return False
    for method in methods.values():
        for node in own_nodes(method):
            if isinstance(node, ast.Attribute) and node.attr == "kwargs" and attribute_chain(node)[:1] == ["self"]:
                return False
            if isinstance(node, ast.Call) and (called_name(node) in ORM_WRITE_METHODS or any(
                    keyword.arg in OBJECT_KEY_LOOKUPS for keyword in node.keywords)):
                return False
    for method in handlers:
        for node in own_nodes(method):
            if isinstance(node, ast.Return) and node.value is not None and not (
                    isinstance(node.value, ast.Call) and called_name(node.value) in RESPONSE_CALLS
                    and all(is_constant(argument) for argument in node.value.args)
                    and all(is_constant(keyword.value) for keyword in node.value.keywords)):
                return False
    return True


REQUEST_ADDRESS_HELPER_PATTERN = re.compile(r"get_(client|remote|real)_(ip|addr|address|host)s?$")   # get_remote_hosts(request)
OWN_PERMISSION_HOOKS = {"check_permissions", "check_object_permissions"}
SIGNATURE_CHECK_CALLS = {"compare_digest"}
# self.webhook.validate_token(payload, headers, request), verify_signature(request): a key check of the caller
SIGNATURE_CHECK_NAME_PATTERN = re.compile(r"^(?:validate|verify|check)_\w*(?:token|signature|hmac|secret|webhook)\w*$")
ANONYMOUS_USER_TESTS = {"is_authenticated", "is_anonymous"}
READ_ONLY_VERBS = {"get", "head", "options"}
CALLER_INPUT_ATTRIBUTES = {"data", "query_params", "GET", "POST", "user", "session", "body", "META", "headers",
                           "COOKIES", "FILES", "auth"}


def has_own_access_control(class_node):
    """permission_classes is open on purpose when the class decides access itself: it overrides check_permissions,
    verifies a request signature (hmac.compare_digest: a webhook with its key), or is a read-only view without
    authentication that takes nothing from the caller and so answers the same to everyone (instance info)."""
    methods = {statement.name: statement for statement in class_node.body
               if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef))}
    if OWN_PERMISSION_HOOKS & set(methods):
        return True
    if any(isinstance(node, ast.Call) and (called_name(node) in SIGNATURE_CHECK_CALLS
                                           or SIGNATURE_CHECK_NAME_PATTERN.match(called_name(node)))
           for node in ast.walk(class_node)):
        return True
    if handlers_check_permission_first(methods):
        return True
    return handles_anonymous_user(class_node) or answers_same_to_everyone(class_node, methods)


HTTP_HANDLER_NAMES = {"get", "post", "put", "patch", "delete", "head"}
PERMISSION_TEST_CALLS = {"has_perm", "has_perms", "has_object_permission", "has_permission"}


def handlers_check_permission_first(methods):
    """Every HTTP handler of the class starts with a call of a project function that tests the user's permission
    and raises without it: project = get_and_check_project(request, pk, ("change_project",)), whose body runs
    request.user.has_perm(perm, project) and raises NotFound."""
    handlers = [method for name, method in methods.items() if name in HTTP_HANDLER_NAMES]
    if not handlers:
        return False
    for handler in handlers:
        first_calls = [called_name(node) for statement in handler.body[:2] for node in ast.walk(statement)
                       if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)]
        if not any(function_checks_permission(name) for name in first_calls):
            return False
    return True


@functools.lru_cache(maxsize=None)
def function_checks_permission(function_name):
    """Every definition of the module-level function in the project tests a permission of the user (has_perm and the
    like) and raises."""
    exit_code, output, _ = run_process(["git", "grep", "-l", "-I", "-E",
                                        r"^def\s+{}\(".format(re.escape(function_name)), "--", "*.py"])
    definitions = []
    for file_path in output.splitlines() if exit_code == 0 else []:
        syntax_tree = None if is_test_module(file_path) else parsed_repository_file(file_path)
        definitions += [node for node in (syntax_tree.body if syntax_tree else [])
                        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name]
    return bool(definitions) and all(denies_without_permission(definition) for definition in definitions)


def denies_without_permission(function_node):
    """if not request.user.has_perm(perm, obj): raise NotFound() — a raise in the branch where the permission test
    failed (not has_perm(...), has_perm(...) is False)."""
    for node in ast.walk(function_node):
        if not isinstance(node, ast.If):
            continue
        test = node.test
        negated = isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not) and isinstance(test.operand, ast.Call) \
            and called_name(test.operand) in PERMISSION_TEST_CALLS
        negated = negated or isinstance(test, ast.Compare) and len(test.ops) == 1 \
            and isinstance(test.ops[0], (ast.Is, ast.Eq)) and isinstance(test.left, ast.Call) \
            and called_name(test.left) in PERMISSION_TEST_CALLS and is_false_constant(test.comparators[0])
        if negated and any(isinstance(statement, ast.Raise) for statement in node.body):
            return True
    return False


def handles_anonymous_user(node):
    """The view tests request.user.is_authenticated itself: it answers a signed-out caller on purpose (session
    status, an invitation that asks to sign in)."""
    return any(isinstance(item, ast.Attribute) and item.attr in ANONYMOUS_USER_TESTS and "user" in attribute_chain(item)
               for item in ast.walk(node))


# ALLOW_ANY: what in the code says the endpoint is open on purpose
PUBLIC_ENDPOINT_TEXT_PATTERN = re.compile(
    r"(?i)\b(public(ly)?|non-authenticated|unauthenticated|anonymous(ly)?|without (an? )?(login|account|"
    r"authentication|signing in|session)|no (login|authentication|session)|before (the )?(login|sign[- ]?in|sign[- ]?up)|"
    r"deliberately|intentionally|on purpose)\b")
# open by their nature: signing in, signing up, issuing or refreshing a token (the caller has no session yet)
AUTH_FLOW_CLASS_PATTERN = re.compile(r"Login|SignUp|Signup|Token(Refresh|Provision)")
AUTH_FLOW_FUNCTION_PATTERN = re.compile(r"(^|_)(login|signup|sign_up)(_|$)")
# a webhook is open only with a key check of the caller in its code (checks_caller_key): an open one is the hole
CALLER_KEY_CHECK_PATTERN = re.compile(r"^(?:is_|validate_|verify_|check_)\w*(?:token|signature|hmac|secret|payload)\w*$")
SECRET_SETTING_PATTERN = re.compile(r"SECRET|TOKEN|KEY")
LINK_KEY_SUFFIXES = ("token", "slug")   # initialization_token=..., share__slug=...: knowing the link is the access
CALLER_CREDENTIAL_KEYS = {"Authorization", "HTTP_AUTHORIZATION", "SESSION_COOKIE_NAME"}
STATE_READING_ATTRIBUTES = {"objects", "get_object", "get_queryset", "queryset", "filter_queryset", "paginate_queryset"}
MIXIN_HANDLERS = {"Create": "create", "Update": "update", "Destroy": "destroy", "List": "list", "Retrieve": "retrieve"}


def says_public_in_text(node, file_path):
    """The docstring of the class or function, or a comment in its lines, says it is open on purpose: "Non-authenticated
    REST API endpoint", "permission_classes is deliberately left empty", "# public share link"."""
    documents = [ast.get_docstring(item) or "" for item in [node] + [statement for statement in node.body
                 if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef))]]
    first_line, last_line = node_line_range(node)
    first_line = min([first_line] + [decorator.lineno for decorator in getattr(node, "decorator_list", [])])
    lines = source_lines_of(read_text(file_path))[max(first_line - 1, 0):last_line]
    comments = [line.split("#", 1)[1] for line in lines if "#" in line]
    return any(PUBLIC_ENDPOINT_TEXT_PATTERN.search(text) for text in documents + comments)


def checks_caller_key(node):
    """The code checks a key the caller sends: hmac.new/compare_digest, verify_signature(...), is_payload_valid(),
    validate_token(...), or a request header compared with a secret of the settings."""
    for item in ast.walk(node):
        if isinstance(item, ast.Call):
            name = called_name(item)
            if name in SIGNATURE_CHECK_CALLS or name == "new" and attribute_chain(item.func)[:1] == ["hmac"] \
                    or CALLER_KEY_CHECK_PATTERN.match(name):
                return True
        if isinstance(item, ast.Compare):
            sides = [item.left, *item.comparators]
            from_request = any(part in ("headers", "META") for side in sides for part in attribute_chain(side)
                               or [part for sub in ast.walk(side) for part in attribute_chain(sub)])
            from_settings = any(isinstance(sub, ast.Attribute) and SECRET_SETTING_PATTERN.search(sub.attr)
                                and attribute_chain(sub)[:1] == ["settings"] for side in sides for sub in ast.walk(side))
            if from_request and from_settings:
                return True
    return False


def link_key_lookup(node):
    """A lookup by a key the link carries: initialization_token=..., share__slug=..., anchor=...: whoever has the link
    may see the object, the key is the access check."""
    for item in ast.walk(node):
        if isinstance(item, ast.keyword) and item.arg:
            parts = item.arg.split("__")
            if any(part.endswith(LINK_KEY_SUFFIXES) for part in parts):
                return True
    return False


def reads_caller_credentials(node):
    """The endpoint authenticates the caller itself: it reads the Authorization header or the session cookie
    (request.headers.get("Authorization"), request.COOKIES.get(settings.SESSION_COOKIE_NAME))."""
    for item in ast.walk(node):
        if isinstance(item, ast.Constant) and item.value in CALLER_CREDENTIAL_KEYS:
            return True
        if isinstance(item, ast.Attribute) and item.attr in CALLER_CREDENTIAL_KEYS:
            return True
    return False


def reads_no_stored_state(node):
    """The endpoint reads and writes no row: no Model.objects, no get_object/get_queryset/queryset, no save() and
    no create/update/destroy of a DRF base it does not override (a validator of posted data, a poll counter in the
    cache, a static SCIM schema): there is nothing of a user to protect."""
    if isinstance(node, ast.ClassDef):
        methods = {statement.name for statement in node.body if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef))}
        for base in class_base_names(node):
            if "Model" in base or any(word in base and handler not in methods for word, handler in MIXIN_HANDLERS.items()):
                return False
        if any(isinstance(statement, ast.Assign) and any(isinstance(target, ast.Name) and target.id in ("queryset", "model")
                                                         for target in statement.targets) for statement in node.body):
            return False
    for item in ast.walk(node):
        if isinstance(item, ast.Attribute) and item.attr in STATE_READING_ATTRIBUTES:
            return False
        if isinstance(item, ast.Call) and called_name(item) in ORM_WRITE_METHODS | {"delete"}:
            return False
    return True


def serves_only_reference_rows(class_node, repository_index, file_path):
    """A read-only view whose querysets read only models whose rows belong to nobody (Language, Country): reference
    data the same for every caller."""
    if repository_index is None or not isinstance(class_node, ast.ClassDef):
        return False
    if any(re.search(r"Create|Update|Destroy|^ModelViewSet$|^GenericViewSet$", base) for base in class_base_names(class_node)):
        return False
    models = set()
    for item in ast.walk(class_node):
        if isinstance(item, ast.Call) and called_name(item) in ORM_WRITE_METHODS | {"delete"}:
            return False
        if isinstance(item, ast.Attribute) and item.attr == "objects":
            chain = attribute_chain(item)
            names = [part for part in chain[:-1] if part[:1].isupper()]   # Language.translation_services.through
            if names:
                models.add(names[-1])
    resolved = [repository_index.model_for(model, file_path) for model in models]
    return bool(resolved) and all(model and model in repository_index.models_by_name
                                  and not repository_index.rows_belong_to_users(model) for model in resolved)


def checks_allow_list_of_object(node):
    """if asset.entity_type not in [FileAsset.USER_AVATAR, ...]: return 400: the endpoint serves only the kinds of
    objects listed as public."""
    return any(isinstance(item, ast.Compare) and any(isinstance(operator, ast.NotIn) for operator in item.ops)
               and isinstance(item.left, ast.Attribute) and isinstance(item.left.value, ast.Name)
               and item.left.value.id not in ("request", "self")
               and isinstance(item.comparators[0], (ast.List, ast.Tuple, ast.Set)) and len(item.comparators[0].elts) > 1
               for item in ast.walk(node))


def public_endpoint_evidence(node, file_path, repository_index=None):
    """Why an AllowAny or empty permission_classes endpoint is open on purpose, "" when the code does not say so:
    the class or function documents it, signs the caller in (login, token refresh, webhook), finds the object by a
    link key, authenticates the caller itself, keeps no state, serves reference rows or an allow-list of kinds."""
    name = getattr(node, "name", "")
    if says_public_in_text(node, file_path):
        return "documented"
    if isinstance(node, ast.ClassDef) and AUTH_FLOW_CLASS_PATTERN.search(name) \
            or not isinstance(node, ast.ClassDef) and AUTH_FLOW_FUNCTION_PATTERN.search(name):
        return "sign-in flow"
    if checks_caller_key(node):
        return "caller key check"   # a webhook (or any endpoint) that verifies the signature or secret itself
    if link_key_lookup(node):
        return "link key"
    if reads_caller_credentials(node):
        return "own authentication"
    if reads_no_stored_state(node):
        return "no stored state"
    if serves_only_reference_rows(node, repository_index, file_path):
        return "reference rows"
    if checks_allow_list_of_object(node):
        return "allow-list"
    return ""


def is_conditional_permission(function_node):
    """permission_classes = [AllowAny] in a method (get_permissions) that also assigns a closed list in another
    branch: the method opens only some actions."""
    if function_node is None:
        return False
    values = [statement.value for statement in ast.walk(function_node) if isinstance(statement, ast.Assign)
              and any(isinstance(target, ast.Name) and target.id == "permission_classes" for target in statement.targets)]
    return any(not is_drf_allow_any(value) and not (isinstance(value, (ast.List, ast.Tuple)) and not value.elts)
               for value in values)


def is_drf_allow_any(node):
    """The value names DRF AllowAny itself (AllowAny, permissions.AllowAny), not a project class like
    AllowAnyOrReadScope: a class of the project is its own decision."""
    return any(isinstance(item, ast.Name) and item.id == "AllowAny" or isinstance(item, ast.Attribute)
               and item.attr == "AllowAny" for item in ast.walk(node))


def is_plain_django_view(class_node, module_tree):
    """Every base of the class is imported from django.views (View, TemplateView): DRF permission_classes there is
    only an attribute, it neither opens nor closes the view."""
    if module_tree is None or not class_node.bases:
        return False
    django_names = {alias.asname or alias.name for node in ast.walk(module_tree) if isinstance(node, ast.ImportFrom)
                    and (node.module or "").startswith("django.views") for alias in node.names}
    return all(base in django_names for base in class_base_names(class_node))


def answers_same_to_everyone(class_node, methods):
    """authentication_classes = () and every handler is a read (get/head/options) that reads no url id, no request
    input and no user, and writes no row."""
    has_no_authentication = any(
        isinstance(statement, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "authentication_classes"
                                                  for target in statement.targets)
        and isinstance(statement.value, (ast.Tuple, ast.List)) and not statement.value.elts
        for statement in class_node.body)
    handlers = [method for method in methods.values() if is_view_handler(method)]
    # a ViewSet's own list() is a read too, when no base brings a write handler (StatusViewSet(ViewSet) of a probe)
    read_verbs = READ_ONLY_VERBS | ({"list"} if not any(re.search(r"Create|Update|Destroy|Model|Write|Edit", base)
                                                         for base in class_base_names(class_node)) else set())
    if not has_no_authentication or not handlers or any(method.name not in read_verbs for method in handlers):
        return False
    for method in methods.values():
        if set(parameter_names(method)) - NOT_OBJECT_PARAMETERS - {"args", "kwargs"}:
            return False
        for node in own_nodes(method):
            if isinstance(node, ast.Attribute) and (node.attr == "kwargs" and attribute_chain(node)[:1] == ["self"]
                                                    or node.attr in CALLER_INPUT_ATTRIBUTES):
                return False
            if isinstance(node, ast.Call) and called_name(node) in ORM_WRITE_METHODS:
                return False
    return True


REDIRECT_LOADING_CALLS = {"get_object", "get_object_or_404", "get_queryset", "filter", "get_list_or_404"}
AUTHENTICATION_VIEW_PATTERN = re.compile(r"^(Login|Logout|Signup|SignUp|Register)\w*View$")


def class_reaches_object(class_node, repository_index, module_tree=None):
    """A view class that reads a model, has a queryset, or takes an id from the url in one of its methods."""
    if repository_index is None:
        return True
    methods = {statement.name: statement for statement in class_node.body
               if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef))}
    if any(AUTHENTICATION_VIEW_PATTERN.search(name) for name in class_base_names(class_node)):
        return False   # LoggedLoginView(auth_views.LoginView): signs the caller in or out, no object of a user
    if any(name.endswith("RedirectView") for name in class_base_names(class_node)) and not any(
            isinstance(node, ast.Attribute) and node.attr == "objects" or isinstance(node, ast.Call)
            and called_name(node) in REDIRECT_LOADING_CALLS for node in ast.walk(class_node)):
        return False   # MetadataRedirectView: builds the URL from self.kwargs, the view it redirects to checks access
    for statement in class_node.body:
        if not isinstance(statement, ast.Assign):
            continue
        names = {target.id for target in statement.targets if isinstance(target, ast.Name)}
        if names & {"queryset", "model"} or "serializer_class" in names and not (
                isinstance(statement.value, ast.Name) and local_plain_serializer(class_node, statement.value.id, module_tree)
                and answers_constant_without_writes(class_node, methods)):
            return True
    if answers_constant_without_writes(class_node, methods):
        return False
    return any(reaches_object(method, methods, repository_index, parameters=None if is_view_handler(method) else set())
               for method in methods.values())   # a helper's parameters are not the url's: _swagger_ui_resource(filename)


def is_view_handler(function_node):
    """A method the router calls with the url values: get, retrieve, an @action."""
    return function_node.name in STANDARD_HANDLER_VERBS or any(
        VIEW_DECORATOR_NAMES.intersection(attribute_chain(decorator)) for decorator in function_node.decorator_list)


def is_server_callback_view(function_node):
    """A view another server calls: it completes an OAuth sign-in (the state parameter guards it), or its name says it is
    a webhook and it reads the raw body (request.body, json.loads) that the other server posts."""
    calls = [node for node in ast.walk(function_node) if isinstance(node, ast.Call)]
    if any(called_name(node) in OAUTH_COMPLETE_CALLS for node in calls):
        return True
    reads_raw_body = any(isinstance(node, ast.Attribute) and node.attr in ("body", "stream")
                         and attribute_chain(node.value)[-1:] == [VIEW_REQUEST_PARAMETER] for node in ast.walk(function_node))
    return bool(SERVER_CALLBACK_NAME_PATTERN.search(function_node.name)) and reads_raw_body
