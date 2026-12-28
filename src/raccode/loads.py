"""Relations the querysets of views load and how serializers are used."""
import functools
import re

from raccode.core import COMMENT_LINE_STARTS, IMPORT_LINE_STARTS, is_test_file, run_process
from raccode.syntax import (
    ast, attribute_chain, build_parent_map, called_name, class_base_names, enclosing_node, holds_nodes,
    is_false_constant, is_literal_text, is_true_constant, keyword_value,
)
from raccode.index import (
    COMMON_VIEW_CALLS, PREFETCH_METHODS, parsed_repository_file, prefetched_relation_names, prefetched_relation_paths,
)
from raccode.facts import is_definition_or_import, is_test_module, name_uses
from raccode.endpoints import files_with_function, repository_class_nodes


def view_loaded_names(view, repository_index):
    """prefetched names of a view with those of the get_queryset it inherits when it has none of its own (or calls
    super().get_queryset()), and those of the project's helpers its queryset goes through."""
    inherits = not view["has_get_queryset"] or view.get("calls_super_queryset")
    return view["prefetched"] + (inherited_loads(view, repository_index) if inherits else []) + [
        name for helper in view.get("queryset_helpers", ()) for name in helper_loaded_names(helper)] + sorted(
        attribute_applied_loads(view["name"], view.get("class_line", 0))) + sorted(
        admin_applied_loads(view.get("queryset_model", ""))) + sorted(
        serializer_eager_loads(view.get("serializer", "")))


APPLIED_ATTRIBUTE_PATTERN = re.compile(r"(?:select|prefetch)_related\(\s*\*\s*self\.(\w+)")
MAX_CLASS_ATTRIBUTE_DEPTH = 4


@functools.lru_cache(maxsize=None)
def applied_load_attributes():
    """Class attributes a base view of the project hands to the ORM: queryset.select_related(*self.select_related),
    .prefetch_related(*self.prefetch_related_fields); a view that sets such an attribute loads what it lists."""
    exit_code, output, _ = run_process(["git", "grep", "-h", "-I", "-E",
                                        r"(select|prefetch)_related\(\s*\*\s*self\.", "--", "*.py"])
    return frozenset(APPLIED_ATTRIBUTE_PATTERN.findall(output)) if exit_code == 0 else frozenset()


def class_attribute_value(class_name, attribute, depth=0):
    """The value node of a class-level attribute in the class or its nearest base of the project, or None."""
    if depth > MAX_CLASS_ATTRIBUTE_DEPTH:
        return None
    for class_node in repository_class_nodes(class_name):
        for statement in class_node.body:
            if isinstance(statement, ast.Assign) and any(isinstance(target, ast.Name) and target.id == attribute
                                                         for target in statement.targets):
                return statement.value
    for class_node in repository_class_nodes(class_name):
        for base_name in class_base_names(class_node):
            value = class_attribute_value(base_name, attribute, depth + 1)
            if value is not None:
                return value
    return None


def listed_relation_names(value, depth=0):
    """First parts of the paths a class attribute lists: ["owner", "tags__kind"], a sum of lists, or the list of
    another class (OrderAdmin.list_select_related + ["item"]); "?" for anything the code computes."""
    if isinstance(value, (ast.List, ast.Tuple, ast.Set)):
        return set().union(*(listed_relation_names(item, depth) for item in value.elts))
    if is_literal_text(value):
        return {value.value.split("__")[0]}
    if isinstance(value, ast.BinOp) and isinstance(value.op, ast.Add):
        return listed_relation_names(value.left, depth) | listed_relation_names(value.right, depth)
    if isinstance(value, ast.Constant) and value.value in (None, False):
        return set()
    chain = attribute_chain(value)
    if len(chain) == 2 and depth < MAX_CLASS_ATTRIBUTE_DEPTH:
        other = class_attribute_value(chain[0], chain[1])
        if other is not None:
            return listed_relation_names(other, depth + 1)
    return {"?"}


@functools.lru_cache(maxsize=None)
def attribute_applied_loads(class_name, class_line):
    """Names a view loads through attributes its base class applies (see applied_load_attributes)."""
    attributes = applied_load_attributes()
    if not attributes or not class_name:
        return frozenset()
    nodes = [node for node in repository_class_nodes(class_name) if not class_line or node.lineno == class_line]
    names = set()
    for attribute in attributes:
        for class_node in nodes:
            value = next((statement.value for statement in class_node.body if isinstance(statement, ast.Assign)
                          and any(isinstance(target, ast.Name) and target.id == attribute
                                  for target in statement.targets)), None)
            if value is None:
                value = next((found for base_name in class_base_names(class_node)
                              for found in [class_attribute_value(base_name, attribute)] if found is not None), None)
            if value is not None:
                names |= listed_relation_names(value)
    return frozenset(names)


@functools.lru_cache(maxsize=None)
def extends_by_admin_loads():
    exit_code, _, _ = run_process(["git", "grep", "-q", "-I", "-E", r"\.extend\(.*\blist_select_related\b", "--", "*.py"])
    return exit_code == 0


@functools.lru_cache(maxsize=None)
def admin_applied_loads(model_name):
    """list_select_related of the admin registered for the model, when a base view of the project adds it to what it
    loads: self.select_related.extend(admin_site.list_select_related); @register(Order) class OrderAdmin: ..."""
    if not model_name:
        return frozenset()
    if not extends_by_admin_loads():
        return frozenset()
    exit_code, output, _ = run_process(["git", "grep", "-l", "-I", "-E", r"^\s+list_select_related\s*=", "--", "*.py"])
    names = set()
    for file_path in output.splitlines() if exit_code == 0 else []:
        syntax_tree = None if is_test_module(file_path) else parsed_repository_file(file_path)
        registered = {}   # admin class name -> model names: admin.site.register(Order, OrderAdmin)
        for node in ast.walk(syntax_tree) if syntax_tree else []:
            if isinstance(node, ast.Call) and called_name(node) == "register" and len(node.args) >= 2:
                registered.setdefault((attribute_chain(node.args[1]) or [""])[-1], set()).add(
                    (attribute_chain(node.args[0]) or [""])[-1])
        for class_node in ast.walk(syntax_tree) if syntax_tree else []:
            if not isinstance(class_node, ast.ClassDef):
                continue
            models = set(registered.get(class_node.name, ())) | {
                (attribute_chain(argument) or [""])[-1] for decorator in class_node.decorator_list
                if isinstance(decorator, ast.Call) and called_name(decorator) == "register" for argument in decorator.args}
            if model_name not in models:
                continue
            value = next((statement.value for statement in class_node.body if isinstance(statement, ast.Assign)
                          and any(isinstance(target, ast.Name) and target.id == "list_select_related"
                                  for target in statement.targets)), None)
            if value is not None:
                names |= listed_relation_names(value)
    return frozenset(names)


@functools.lru_cache(maxsize=None)
def serializer_eager_loads(serializer_name, depth=0):
    """Names a serializer loads for its own rows: a method of it (or of a base) that runs select_related or
    prefetch_related on the queryset it takes (setup_eager_loading(queryset)) and that code outside the class calls
    (a view base: serializer_class.setup_eager_loading(queryset))."""
    if not serializer_name or depth > MAX_CLASS_ATTRIBUTE_DEPTH:
        return frozenset()
    names = set()
    for class_node in repository_class_nodes(serializer_name):
        for statement in class_node.body:
            if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and statement.args.args and any(
                    isinstance(node, ast.Call) and called_name(node) in PREFETCH_METHODS
                    and attribute_chain(node.func)[:1] == [statement.args.args[-1].arg]
                    for node in ast.walk(statement)) and method_called_by_name(statement.name):
                names.update(prefetched_relation_names(statement))
        for base_name in class_base_names(class_node):
            if base_name.endswith("Serializer") and base_name not in ("ModelSerializer", "Serializer",
                                                                     "HyperlinkedModelSerializer"):
                names |= serializer_eager_loads(base_name, depth + 1)
    return frozenset(names)


@functools.lru_cache(maxsize=None)
def method_called_by_name(method_name):
    """Some code of the project calls .<method_name>( or reads it with getattr(..., "<method_name>")."""
    exit_code, _, _ = run_process(["git", "grep", "-q", "-I", "-E",
                                   r"\.{0}\(|['\"]{0}['\"]".format(re.escape(method_name)), "--", "*.py"])
    return exit_code == 0


@functools.lru_cache(maxsize=None)
def helper_loaded_names(function_name):
    """Names select_related/prefetch_related load in every definition of a function or method of the project."""
    names = set()
    for file_path in files_with_function(function_name):
        if is_test_file(file_path):
            continue
        syntax_tree = parsed_repository_file(file_path)
        for node in ast.walk(syntax_tree) if syntax_tree else []:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
                names.update(prefetched_relation_names(node))
    return sorted(names)


def inherited_loads(view, repository_index):
    """Names the get_queryset of the nearest base view class with one loads (bases the index knows as views)."""
    pending, seen = list(view.get("bases", [])), {view["name"]}
    while pending:
        name = pending.pop(0)
        if name in seen:
            continue
        seen.add(name)
        if name not in repository_index.view_classes:
            if name.endswith("Mixin"):   # OrderPositionViewSetMixin.get_queryset: no view of its own, the index
                loads = sorted({item for node in repository_class_nodes(name) for statement in node.body
                                if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef))
                                and statement.name == "get_queryset" for item in prefetched_relation_names(statement)})
                if loads:
                    return loads
            continue
        bases, loads = repository_index.view_classes[name]
        if loads:
            return list(loads)
        pending += bases
    return []


@functools.lru_cache(maxsize=None)
def helper_loaded_paths(function_name):
    """Every path (with its prefixes) select_related/prefetch_related load in the definitions of a function of
    the project: with_photo_summary_relations(qs) prefetches main_file__embedded_media."""
    paths = set()
    for file_path in files_with_function(function_name):
        syntax_tree = None if is_test_file(file_path) else parsed_repository_file(file_path)
        for node in ast.walk(syntax_tree) if syntax_tree else []:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
                paths.update(prefetched_relation_paths(node))
    return frozenset(paths)


def view_loaded_paths(view, view_file):
    """Paths a view loads in its own class and in the project's helpers its queryset goes through; when the class
    branches on self.action, only what the branch of the list action loads (if self.action == "list": ...)."""
    class_node = view_class_node(view, view_file)
    action_tests = [node for node in ast.walk(class_node) if isinstance(node, (ast.If, ast.IfExp))
                    and any(attribute_chain(item) == ["self", "action"] for item in ast.walk(node.test))] \
        if class_node is not None else []
    if not action_tests:
        return set(view.get("prefetched_paths", ())).union(
            *(helper_loaded_paths(helper) for helper in view.get("queryset_helpers", ())))
    paths = set()
    for test_node in action_tests:
        if isinstance(test_node, ast.If) and isinstance(test_node.test, ast.Compare) \
                and len(test_node.test.ops) == 1 and isinstance(test_node.test.ops[0], (ast.Eq, ast.In)) \
                and any(item.value == "list" for item in ast.walk(test_node.test.comparators[0]) if is_literal_text(item)):
            body = ast.Module(body=test_node.body, type_ignores=[])
            paths |= set(prefetched_relation_paths(body))
            paths = paths.union(*(helper_loaded_paths(called_name(call)) for call in ast.walk(body)
                                  if isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
                                  and call.func.id not in COMMON_VIEW_CALLS))
    return paths


ACCESS_CLASS_APPLY_PATTERN = r"(select|prefetch)_related\(\s*\*\s*[A-Za-z_.]+\.(select|prefetch)_related\b"


@functools.lru_cache(maxsize=None)
def access_class_loads(model_name):
    """Names an access (permission) class of the model lists for the project's base class to apply:
    class HostAccess(BaseAccess): model = Host; prefetch_related = ('groups',), and the base runs
    qs.prefetch_related(*self.prefetch_related) in its get_queryset (awx user.get_queryset(model))."""
    return frozenset(path.split("__")[0] for path in access_class_paths(model_name))


@functools.lru_cache(maxsize=None)
def access_class_paths(model_name):
    """Paths, with every prefix, the access class of the model loads: 'admin_role__members' gives admin_role and
    admin_role__members."""
    if not model_name:
        return frozenset()
    exit_code, _, _ = run_process(["git", "grep", "-q", "-I", "-E", ACCESS_CLASS_APPLY_PATTERN, "--", "*.py"])
    if exit_code != 0:
        return frozenset()
    exit_code, output, _ = run_process(["git", "grep", "-l", "-I", "-E",
                                        r"^\s+(select|prefetch)_related\s*=\s*[\(\[]", "--", "*.py"])
    names = set()
    for file_path in output.splitlines() if exit_code == 0 else []:
        syntax_tree = None if is_test_file(file_path) else parsed_repository_file(file_path)
        for class_node in ast.walk(syntax_tree) if syntax_tree else []:
            if not isinstance(class_node, ast.ClassDef):
                continue
            values = {statement.targets[0].id: statement.value for statement in class_node.body
                      if isinstance(statement, ast.Assign) and len(statement.targets) == 1
                      and isinstance(statement.targets[0], ast.Name)}
            if (attribute_chain(values.get("model")) or [""])[-1] != model_name:
                continue
            for attribute in ("select_related", "prefetch_related"):
                value = values.get(attribute)
                if isinstance(value, (ast.Tuple, ast.List)):
                    for item in value.elts:
                        parts = item.value.split("__") if is_literal_text(item) else []
                        names.update("__".join(parts[:index]) for index in range(1, len(parts) + 1))
    return frozenset(names)


def view_class_node(view, view_file):
    syntax_tree = parsed_repository_file(view_file)
    return next((node for node in ast.walk(syntax_tree) if isinstance(node, ast.ClassDef)
                 and node.lineno == view["class_line"]), None) if syntax_tree else None


def goes_through_access_class(view, view_file):
    """The view takes its rows from an inherited get_queryset (no queryset = of its own) or asks for them by model
    (self.request.user.get_queryset(self.model)): the project may build them through an access class of the model."""
    if view.get("queryset_line"):
        return False
    if not view["has_get_queryset"] or view.get("calls_super_queryset"):
        return True
    class_node = view_class_node(view, view_file)
    return class_node is not None and any(
        isinstance(node, ast.Call) and called_name(node) == "get_queryset" and node.args
        and attribute_chain(node.args[0]) == ["self", "model"] for node in ast.walk(class_node))


ONE_ROW_LOOKUPS = {"pk", "id"}


def serves_one_row(view, view_file, repository_index):
    """The view answers with one object (see serves_one_object), or every return of its get_queryset filters by the
    primary key or by a one-to-one field of the model (filter(user=self.request.user) over a OneToOneField): at most
    one row, so a relation costs one more query, not one per row."""
    if view.get("single_object"):
        return True
    if not view.get("has_get_queryset"):
        return False
    class_node = view_class_node(view, view_file)
    method = next((statement for statement in class_node.body if isinstance(statement, (
        ast.FunctionDef, ast.AsyncFunctionDef)) and statement.name == "get_queryset"), None) if class_node else None
    model = repository_index.model_for(view.get("queryset_model") or view.get("model", ""), view_file)
    if method is None or not model:
        return False
    field_classes = {}
    for name in [model] + sorted(repository_index.model_ancestors(model)):
        for field, field_class in repository_index.model_field_classes.get(name, {}).items():
            field_classes.setdefault(field, field_class)
    one_row_fields = ONE_ROW_LOOKUPS | {field for field, field_class in field_classes.items() if "OneToOne" in field_class}
    one_row_fields |= {field + "_id" for field in one_row_fields}
    returns = [node.value for node in ast.walk(method) if isinstance(node, ast.Return) and node.value is not None]
    return bool(returns) and all(any(
        isinstance(call, ast.Call) and called_name(call) in ("filter", "get")
        and any(keyword.arg in one_row_fields for keyword in call.keywords) for call in ast.walk(value))
        for value in returns)


@functools.lru_cache(maxsize=None)
def serializer_reused_for_rows(class_name):
    """The serializer is a base of another class or is called with many= somewhere: some use serializes a list."""
    subclass_pattern = re.compile(r"class\s+\w+\(.*\b{}\b".format(re.escape(class_name)))
    return any(subclass_pattern.search(text) or "many" in text for _, _, text in name_uses(class_name))


@functools.lru_cache(maxsize=None)
def serializer_used_for_one_object(class_name):
    """The class is only called, on one line, without many= (no serializer_class = X, no subclass, no import-only
    use elsewhere that could pass it on): every instance serializes one object."""
    call_pattern = re.compile(r"\b{}\((.*)$".format(re.escape(class_name)))
    calls = 0
    for _, _, text in name_uses(class_name):
        stripped = text.strip()
        if re.match(r"(class|def)\s+{}\b".format(re.escape(class_name)), stripped) \
                or stripped.startswith(COMMENT_LINE_STARTS + IMPORT_LINE_STARTS) or stripped.startswith(class_name + ",") \
                or stripped == class_name + ",":
            continue   # its definition, an import (one name per line in a parenthesized import)
        match = call_pattern.search(text)
        rest = match.group(1) if match else ""
        if not match or "many" in rest or rest.count("(") + 1 > rest.count(")"):
            return False   # serializer_class = X, a base class, many=True, or a call that goes on to the next line
        calls += 1
    return calls > 0


SCHEMA_DOC_CALLS = {"extend_schema", "extend_schema_view", "extend_schema_field", "extend_schema_serializer",
                    "OpenApiResponse", "OpenApiExample", "swagger_auto_schema", "inline_serializer",
                    "PolymorphicProxySerializer"}
ONE_OBJECT_VIEW_BASE = re.compile(r"(GenericViewSet|ViewSet|GenericAPIView|APIView|(Retrieve|Update|Destroy|Create)\w*APIView"
                                  r"|(Retrieve|Update|Destroy|Create)ModelMixin)$")


def is_many_call(call_node):
    """The call passes many= with a value other than False."""
    many = keyword_value(call_node, "many")
    return many is not None and not is_false_constant(many)


def view_serializes_rows(class_node):
    """A view class lists rows through its serializer: a list base (ListModelMixin, ModelViewSet, a base the code
    does not know) or a get_serializer(..., many=True) / get_serializer_class()(..., many=True) of its own."""
    if any(not ONE_OBJECT_VIEW_BASE.match(name) for name in class_base_names(class_node)):
        return True
    return any(isinstance(node, ast.Call) and is_many_call(node)
               and (called_name(node) == "get_serializer" or isinstance(node.func, ast.Call))
               for node in ast.walk(class_node))


def serializer_use_kind(node, parents):
    """How one use of a serializer name serializes: "doc" (an OpenAPI schema argument), "one" (a call without
    many=, serializer_class of a detail=True action, returned by get_serializer_class of a view that lists
    nothing through it), "rows" for anything else."""
    current = node
    while current in parents and not isinstance(current, ast.stmt):
        parent = parents[current]
        if isinstance(parent, ast.Call) and called_name(parent) in SCHEMA_DOC_CALLS and parent.func is not current:
            return "doc"
        if isinstance(parent, ast.keyword) and parent.arg in ("responses", "request"):
            return "doc"
        current = parent
    parent = parents.get(node)
    if isinstance(parent, ast.Call) and parent.func is node:
        outer_class = parents.get(current)
        if isinstance(outer_class, ast.ClassDef):
            # results = PublicPhotoDetailSerializer(): a field of another serializer, once per its row; one object
            # when that serializer only ever serializes one (a response schema of a detail endpoint)
            outer_kind = serializer_uses_kind(outer_class.name) \
                if not is_many_call(parent) and outer_class.name != node_name(node) else "rows"
            return outer_kind if outer_kind in ("one", "doc") else "rows"
        return "rows" if is_many_call(parent) else "one"
    if isinstance(parent, ast.keyword) and parent.arg == "serializer_class":
        action_call = parents.get(parent)
        if isinstance(action_call, ast.Call) and called_name(action_call) == "action" \
                and is_true_constant(keyword_value(action_call, "detail")):
            return "one"
        return "rows"
    if isinstance(parent, ast.Return):
        function_node = parents.get(parent)
        while function_node is not None and not isinstance(function_node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function_node = parents.get(function_node)
        class_node = parents.get(function_node) if function_node is not None else None
        if function_node is not None and function_node.name == "get_serializer_class" \
                and isinstance(class_node, ast.ClassDef) and not view_serializes_rows(class_node):
            return "one"
    return "rows"


def node_name(node):
    return node.id if isinstance(node, ast.Name) else getattr(node, "attr", "")


def serializer_name_nodes(syntax_tree, class_name):
    """Name and attribute nodes that name the class (serializers.ActivationReadSerializer counts once)."""
    return [node for node in ast.walk(syntax_tree)
            if isinstance(node, ast.Name) and node.id == class_name
            or isinstance(node, ast.Attribute) and node.attr == class_name]


@functools.lru_cache(maxsize=None)
def serializer_serves_one_object_everywhere(class_name):
    """Every use of the serializer in the code (tests left out) serializes one object or only documents the schema:
    ActivationReadSerializer(activation).data, return serializers.X from get_serializer_class of a view without a
    list, serializer_class=X of @action(detail=True), a call spread over lines with many=False."""
    return serializer_uses_kind(class_name) == "one"


ONE_OBJECT_CHECKS_PENDING = set()


@functools.lru_cache(maxsize=None)
def serializer_uses_kind(class_name):
    """"rows" when some use serializes rows, "one" when some use serializes one object and the rest only document
    the schema, "doc" when every use documents the schema, "" without uses."""
    if class_name in ONE_OBJECT_CHECKS_PENDING:
        return "rows"   # a serializer nested in itself through other serializers
    ONE_OBJECT_CHECKS_PENDING.add(class_name)
    try:
        files = sorted({file_path for file_path, _, _ in name_uses(class_name)
                        if file_path.endswith(".py") and not is_test_file(file_path)})
        kinds = set()
        for file_path in files:
            syntax_tree = parsed_repository_file(file_path)
            if syntax_tree is None:
                return "rows"
            parents = build_parent_map(syntax_tree)
            for node in serializer_name_nodes(syntax_tree, class_name):
                kinds.add(serializer_use_kind(node, parents))
                if "rows" in kinds:
                    return "rows"
        return "one" if "one" in kinds else ("doc" if kinds else "")
    finally:
        ONE_OBJECT_CHECKS_PENDING.discard(class_name)


def function_loaded_paths(function_node, class_node):
    """Paths a function loads itself, in the methods of its class it calls (self.apply_annotations(qs)) and in
    the project's functions it calls."""
    paths = set(prefetched_relation_paths(function_node))
    methods = {statement.name: statement for statement in (class_node.body if class_node is not None else [])
               if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef))}
    for call in ast.walk(function_node):
        if not isinstance(call, ast.Call):
            continue
        chain = attribute_chain(call.func)
        if len(chain) == 2 and chain[0] == "self" and chain[1] in methods and methods[chain[1]] is not function_node:
            paths.update(prefetched_relation_paths(methods[chain[1]]))
        elif isinstance(call.func, ast.Name) and call.func.id not in COMMON_VIEW_CALLS:
            paths.update(helper_loaded_paths(call.func.id))
    return paths


# get_serializer_class, get_unversioned_serializer_class (a mixin's get_serializer_class calls it): picks the serializer
SERIALIZER_CHOICE_METHOD_PATTERN = re.compile(r"^get_\w*serializer_class$")


@functools.lru_cache(maxsize=None)
def views_choosing_serializer(serializer_name):
    """View classes whose get_serializer_class() returns the serializer (if SAFE_METHODS: return XReadSerializer):
    the serializer is not their serializer_class, so the index does not link them."""
    classes = []
    for file_path, line_number, text in name_uses(serializer_name):
        if not (file_path.endswith(".py") and re.match(r"\s*return\s+([\w.]+\.)?{}\s*$".format(re.escape(serializer_name)),
                                                       text)):
            continue
        syntax_tree = parsed_repository_file(file_path)
        for node in ast.walk(syntax_tree) if syntax_tree is not None else []:
            if isinstance(node, ast.ClassDef) and any(
                    isinstance(statement, ast.FunctionDef) and SERIALIZER_CHOICE_METHOD_PATTERN.match(statement.name)
                    and statement.lineno <= line_number <= (statement.end_lineno or statement.lineno)
                    for statement in node.body):
                classes.append(node)
    return tuple(classes)


def serializer_call_site_loads(class_name):
    """Paths every call of the serializer with many=True loads in the function around it; None when there is no
    such call or one is outside a function (a nested field: the parent's queryset decides)."""
    files = sorted({file_path for file_path, _, _ in name_uses(class_name)
                    if file_path.endswith(".py") and not is_test_file(file_path)})
    loaded = None
    for file_path in files:
        syntax_tree = parsed_repository_file(file_path)
        if syntax_tree is None:
            return None
        parents = build_parent_map(syntax_tree)
        for node in serializer_name_nodes(syntax_tree, class_name):
            call = parents.get(node)
            if not (isinstance(call, ast.Call) and call.func is node and is_many_call(call)):
                continue
            function_node = enclosing_node(call, parents, (ast.FunctionDef, ast.AsyncFunctionDef))
            if function_node is None:
                return None
            paths = function_loaded_paths(function_node, enclosing_node(function_node, parents, ast.ClassDef))
            loaded = paths if loaded is None else loaded & paths
    return frozenset(loaded) if loaded is not None else None


@holds_nodes
@functools.lru_cache(maxsize=256)
def file_loaded_paths(syntax_tree):
    return frozenset(prefetched_relation_paths(syntax_tree))


@functools.lru_cache(maxsize=None)
def serializers_declaring_field(field_class):
    """Serializers that declare the field class with source='*' (meta_data = MetaDataField(source='*')); empty
    when one use has another source or sits outside a class body: the value is not the serializer's row then."""
    names = set()
    for file_path in sorted({file_path for file_path, _, _ in name_uses(field_class)
                             if file_path.endswith(".py") and not is_test_file(file_path)}):
        syntax_tree = parsed_repository_file(file_path)
        if syntax_tree is None:
            return frozenset()
        declared = set()
        for class_node in ast.walk(syntax_tree):
            for statement in class_node.body if isinstance(class_node, ast.ClassDef) else []:
                if isinstance(statement, ast.Assign) and isinstance(statement.value, ast.Call) \
                        and called_name(statement.value) == field_class:
                    source = keyword_value(statement.value, "source")
                    if not (is_literal_text(source) and source.value == "*"):
                        return frozenset()
                    names.add(class_node.name)
                    declared.add(id(statement.value))
        if any(isinstance(node, ast.Call) and called_name(node) == field_class and id(node) not in declared
               for node in ast.walk(syntax_tree)):
            return frozenset()
    return frozenset(names)


@functools.lru_cache(maxsize=None)
def serializer_called_with_many(class_name):
    """Some code (tests left out) calls the serializer itself with many=True."""
    for file_path in sorted({file_path for file_path, _, _ in name_uses(class_name)
                             if file_path.endswith(".py") and not is_test_file(file_path)}):
        syntax_tree = parsed_repository_file(file_path)
        if syntax_tree is None:
            return True
        name_nodes = {id(node) for node in serializer_name_nodes(syntax_tree, class_name)}
        if any(isinstance(node, ast.Call) and id(node.func) in name_nodes and is_many_call(node)
               for node in ast.walk(syntax_tree)):
            return True
    return False


def serializer_subclasses(class_name):
    """Names of the classes that list the serializer among their bases."""
    pattern = re.compile(r"class\s+(\w+)\(.*\b{}\b".format(re.escape(class_name)))
    return sorted({match.group(1) for _, _, text in name_uses(class_name) for match in [pattern.search(text)] if match})


def serializer_used_besides_subclasses(class_name):
    """Some line uses the serializer itself: a call, serializer_class = X, a mention in a dict."""
    pattern = re.compile(r"class\s+\w+\(.*\b{}\b".format(re.escape(class_name)))
    return any(not is_definition_or_import(text, class_name) and not pattern.search(text)
               for _, _, text in name_uses(class_name))
