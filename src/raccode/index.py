"""Facts of the models, serializers and views of a file, and the repository index with its cache."""
import collections
import functools
import json
import os
import posixpath
import re
import sys
import threading
import time

from raccode.runtime import source_hash
from raccode.processes import holds_a_lock
from raccode.core import MODELS_FILE_PATTERN, is_test_file, read_text, run_git
from raccode.source import files_without_room, read_in_room
from raccode.syntax import (
    ast, attribute_chain, called_name, class_base_names, constant_value, decorator_name, is_false_constant,
    is_literal_text, is_true_constant, iterate_constant_assignments, iterate_functions, keyword_value, node_line_range,
    own_nodes, parse_python, value_kind,
)
from raccode.js import MINIMUM_CONSTANT_TEXT_LENGTH, index_script_source
from raccode.shapes import (
    class_models_of_methods, first_docstring_line, function_predicate_prints, function_query_prints, function_signature,
)

INDEX_FORMAT_VERSION = 57
MAX_NESTED_SERIALIZER_DEPTH = 3
MAX_MODEL_PARENT_DEPTH = 5
MODEL_KEY_MARK = "::"   # file::Model: the key of a model whose name several files define
SELF_REFERENCE = "self"

QUERYSET_METHODS = {
    "all", "filter", "exclude", "get", "first", "last", "count", "exists", "create", "get_or_create",
    "update_or_create", "update", "delete", "aggregate", "annotate", "values", "values_list", "in_bulk",
    "earliest", "latest", "order_by", "distinct", "only", "defer", "select_for_update", "bulk_create",
    "bulk_update", "iterator",
}
PREFETCH_METHODS = {"select_related", "prefetch_related"}

MANAGER_READS = {"all", "count", "exists", "first", "last"}   # source="rows.count": methods of a manager
# Model fields that are relations: "one" object or "many" objects; related_name gives the reverse relation
RELATION_FIELD_KINDS = {"ForeignKey": "one", "OneToOneField": "one", "GenericForeignKey": "one",
                        "TreeForeignKey": "one", "ManyToManyField": "many", "TaggableManager": "many"}
LIST_VIEW_BASES = {"ModelViewSet", "ReadOnlyModelViewSet", "ListAPIView", "ListCreateAPIView", "ListModelMixin"}
RELATED_FIELDS_WITHOUT_QUERY = {"PrimaryKeyRelatedField", "HyperlinkedRelatedField"}   # read the key only


def serializer_meta_model(class_node):
    """Model class name of Meta.model of a serializer, or empty when the class does not set it itself."""
    for statement in class_node.body:
        if isinstance(statement, ast.ClassDef) and statement.name == "Meta":
            for meta_statement in statement.body:
                if isinstance(meta_statement, ast.Assign) and any(
                        isinstance(target, ast.Name) and target.id == "model" for target in meta_statement.targets):
                    return (attribute_chain(meta_statement.value) or [""])[-1]
    return ""


def meta_field_names(meta_node, attribute="fields"):
    """The names of Meta.fields (or Meta.exclude) written as a list or tuple; None for "__all__" or a computed value."""
    for statement in meta_node.body:
        if isinstance(statement, ast.Assign) and any(isinstance(target, ast.Name) and target.id == attribute
                                                     for target in statement.targets) \
                and isinstance(statement.value, (ast.List, ast.Tuple)) \
                and all(is_literal_text(item) for item in statement.value.elts):
            return [item.value for item in statement.value.elts]
    return None


def serializer_relations(class_node):
    """Serializer fields that read related objects: {"name", "line", "many"}, with "model" of Meta.model when set."""
    relations = []
    meta_model = serializer_meta_model(class_node)
    for statement in class_node.body:
        if isinstance(statement, ast.ClassDef) and statement.name == "Meta":
            for meta_statement in statement.body:
                if (isinstance(meta_statement, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "depth"
                                                                   for target in meta_statement.targets)
                        and isinstance(meta_statement.value, ast.Constant) and meta_statement.value.value):
                    relations.append({"name": "depth={}".format(meta_statement.value.value),
                                      "line": meta_statement.lineno, "many": True,
                                      "fields": meta_field_names(statement),
                                      "exclude": meta_field_names(statement, "exclude") or [],
                                      "declared": sorted(
                                          target.id for item in class_node.body if isinstance(item, ast.Assign)
                                          for target in item.targets if isinstance(target, ast.Name))})
            continue
        if not (isinstance(statement, ast.Assign) and len(statement.targets) == 1
                and isinstance(statement.targets[0], ast.Name) and isinstance(statement.value, ast.Call)):
            continue
        field_name, field_call = statement.targets[0].id, statement.value
        field_class = called_name(field_call)
        source_node = keyword_value(field_call, "source")
        source_text = source_node.value if is_literal_text(source_node) else ""
        many_node = keyword_value(field_call, "many")
        is_many = isinstance(many_node, ast.Constant) and many_node.value is True
        relation_name = source_text.split(".")[0] if source_text and source_text != "*" else field_name
        if field_class == "SerializerMethodField" or is_true_constant(keyword_value(field_call, "write_only")):
            continue   # write_only: the field takes input and is never read from the object into a response
        if source_text == "*":
            continue   # _links = LinksSerializer(source="*"): the nested serializer reads the same row
        if field_class.endswith("Serializer") or (field_class.endswith("RelatedField") and (
                is_many or field_class not in RELATED_FIELDS_WITHOUT_QUERY)):
            relations.append({"name": relation_name, "line": statement.lineno, "many": is_many,
                              "serializer": field_class if field_class.endswith("Serializer") else "",
                              "field_class": field_class, "through": source_text.split(".")[1:]})
        elif "." in source_text:
            relations.append({"name": relation_name, "line": statement.lineno, "many": False, "reads": source_text.split(".")[1]})
    if meta_model:
        for relation in relations:
            relation["model"] = meta_model
    return relations


def prefetched_relation_names(class_node):
    """First parts of the names given to select_related/prefetch_related in a class; "*" for select_related()
    without names (all foreign keys), "?" for names the code computes (unknown: treated as everything)."""
    names = set()
    for node in ast.walk(class_node):
        if not (isinstance(node, ast.Call) and called_name(node) in PREFETCH_METHODS):
            continue
        if not node.args and called_name(node) == "select_related":
            names.add("*")
        for argument in node.args:
            if isinstance(argument, ast.Call) and called_name(argument) == "Prefetch" and argument.args:
                argument = argument.args[0]
            names.add(argument.value.split("__")[0] if is_literal_text(argument) else "?")
    return sorted(names)


def prefetched_relation_paths(class_node):
    """Every path select_related/prefetch_related load in a class, with its prefixes:
    'book__cover_image' gives 'book' and 'book__cover_image'."""
    paths = set()
    for node in ast.walk(class_node):
        if not (isinstance(node, ast.Call) and called_name(node) in PREFETCH_METHODS):
            continue
        for argument in node.args:
            prefix, inner_queryset = "", None
            if isinstance(argument, ast.Call) and called_name(argument) == "Prefetch" and argument.args:
                inner_queryset = keyword_value(argument, "queryset") or (
                    argument.args[1] if len(argument.args) > 1 else None)
                argument = argument.args[0]
            if not is_literal_text(argument):
                continue
            parts = argument.value.split("__")
            paths.update("__".join(parts[:index]) for index in range(1, len(parts) + 1))
            if inner_queryset is not None:   # Prefetch('activities', queryset=Activity.objects.select_related('emoji'))
                prefix = argument.value + "__"
                for inner_node in ast.walk(inner_queryset):
                    if isinstance(inner_node, ast.Call) and called_name(inner_node) in PREFETCH_METHODS:
                        for inner_argument in inner_node.args:
                            if is_literal_text(inner_argument):
                                inner_parts = (prefix + inner_argument.value).split("__")
                                paths.update("__".join(inner_parts[:index]) for index in range(1, len(inner_parts) + 1))
                            elif isinstance(inner_argument, ast.Starred):   # select_related(*names): not readable
                                paths.add(prefix + UNKNOWN_PREFETCH_PATH)
    return sorted(paths)


UNKNOWN_PREFETCH_PATH = "?"   # the names a prefetch loads are computed: every relation counts as loaded

ROW_SOURCE_METHODS = {"get_queryset", "get", "list"}
COMMON_VIEW_CALLS = {"all", "filter", "exclude", "order_by", "annotate", "values", "values_list", "distinct",
                     "select_related", "prefetch_related", "only", "defer", "get", "none", "using", "first", "last",
                     "count", "exists", "aggregate", "get_queryset", "filter_queryset", "paginate_queryset",
                     "get_serializer", "get_paginated_response", "get_object", "Response", "super", "Prefetch",
                     "Q", "F", "Count", "Sum", "Max", "Min", "Exists", "OuterRef", "Subquery", "Value", "Case", "When",
                     "len", "list", "int", "str", "dict", "set", "getattr", "isinstance", "get_object_or_404",
                     "is_valid", "save", "pop", "append", "items", "keys", "update", "format", "join", "split",
                     "lower", "strip", "startswith", "endswith", "replace", "Coalesce", "Cast", "Lower"}


def drf_view_summary(class_node):
    """What the DRF checks need to know about a view class."""
    view = {"name": class_node.name, "serializer": "", "queryset_line": 0, "queryset_unfiltered": False, "model": "",
            "has_pagination": False, "has_get_queryset": False, "queryset_empty": False}
    for statement in class_node.body:
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and statement.name == "get_queryset":
            view["has_get_queryset"] = True
        if not (isinstance(statement, ast.Assign) and len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Name)):
            continue
        target_name, value_chain = statement.targets[0].id, attribute_chain(statement.value)
        if target_name == "serializer_class" and value_chain:
            view["serializer"] = value_chain[-1]
        elif target_name == "queryset" and value_chain:
            view["queryset_line"], view["model"] = statement.lineno, value_chain[0]
            view["queryset_unfiltered"] = isinstance(statement.value, ast.Call) and not {
                "filter", "exclude", "none"}.intersection(value_chain)
            view["queryset_model"] = next((name for name in value_chain if name[:1].isupper() and not name.isupper()), "")
            view["queryset_empty"] = value_chain[-1] == "none"
            before, _, after = ".".join(value_chain).partition(view["queryset_model"] + ".") if view["queryset_model"] else ("", "", "")
            view["manager"] = before + view["queryset_model"] + "." + after.split(".")[0] if after else ""   # shop.Order.objects
        elif target_name == "pagination_class":
            view["has_pagination"] = not (isinstance(statement.value, ast.Constant) and statement.value.value is None)
    view["prefetched"] = prefetched_relation_names(class_node)
    view["prefetched_paths"] = prefetched_relation_paths(class_node)
    view["bases"] = class_base_names(class_node)
    row_sources = [statement for statement in class_node.body if isinstance(
        statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and statement.name in ROW_SOURCE_METHODS]
    # get_queryset returns super().get_queryset().filter(...): what the base loads stays loaded
    view["calls_super_queryset"] = any(
        isinstance(node, ast.Call) and called_name(node) == "get_queryset" and attribute_chain(node)[:1] == ["super"]
        for source in row_sources for node in ast.walk(source))
    # with_photo_summary_relations(qs), qs.with_item_counts(): a helper of the project may load the relations
    view["queryset_helpers"] = sorted({called_name(node) for source in row_sources for node in ast.walk(source)
                                       if isinstance(node, ast.Call) and called_name(node)
                                       and called_name(node) not in COMMON_VIEW_CALLS})
    # what the class's own get_queryset loads: a subclass without get_queryset inherits it (netbox BaseViewSet
    # prefetches what its serializer reads)
    view["get_queryset_loads"] = sorted({name for statement in class_node.body if isinstance(
        statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and statement.name == "get_queryset"
        for name in prefetched_relation_names(statement)})
    prefetch_lines = [node.lineno for node in ast.walk(class_node)
                      if isinstance(node, ast.Call) and called_name(node) in PREFETCH_METHODS]
    get_queryset_lines = [statement.lineno for statement in class_node.body if isinstance(
        statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and statement.name == "get_queryset"]
    view["fix_line"] = (min(prefetch_lines) if prefetch_lines else view["queryset_line"]
                        or (get_queryset_lines[0] if get_queryset_lines else class_node.lineno))
    has_own_rows = view["serializer"] or view["queryset_line"] or view["has_get_queryset"] or any(
        isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and statement.name == "list"
        for statement in class_node.body)
    # without serializer_class, queryset, get_queryset or list() it lists nothing itself: a base class (BaseViewSet)
    view["serves_request_user"] = serves_request_user(class_node)
    queryset_sources = [statement for statement in class_node.body if isinstance(
        statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and statement.name == "get_queryset" or isinstance(
        statement, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "queryset" for target in statement.targets)]
    view["not_orm"] = any(isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "objects"
                          for source in queryset_sources for node in ast.walk(source))   # PairedData.objects(asset)
    # get_queryset returns get_user_assignments(asset, user): the function builds the queryset and its prefetch
    view["not_orm"] = view["not_orm"] or any(
        isinstance(node, ast.Return) and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name)
        for source in queryset_sources if isinstance(source, (ast.FunctionDef, ast.AsyncFunctionDef))
        for node in ast.walk(source))
    view["not_orm"] = view["not_orm"] or any(builds_search_rows(source) for source in queryset_sources
                                             if isinstance(source, (ast.FunctionDef, ast.AsyncFunctionDef)))
    has_own_list = any(isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and statement.name == "list"
                       for statement in class_node.body)
    view["no_rows"] = view["serves_request_user"] or view["queryset_empty"] and not (
        view["has_get_queryset"] or has_own_list)   # /me/: queryset = User.objects.none(), get_object: request.user
    # queryset = Photo.objects.none() "for the schema only", list() builds its rows; an APIView never reads queryset
    view["no_rows"] = view["no_rows"] or answers_without_view_rows(class_node)
    view["is_list_view"] = bool(LIST_VIEW_BASES.intersection(class_base_names(class_node))) and bool(has_own_rows) \
        and not view["no_rows"]
    view["parent_limited"] = lists_one_parent(class_node)
    view["first_line"], view["last_line"] = node_line_range(class_node)
    view["class_line"] = class_node.lineno
    view["single_object"] = serves_one_object(class_node)
    view["access_facts"] = view_access_facts(class_node)
    return view


def builds_search_rows(function_node):
    """get_queryset builds its rows with a class of a search engine, not the ORM: qs = Search(using=es, index=...)
    .extra(...); return qs. Every return goes back to a direct call of a class name (not a QuerySet) and nothing in
    the method reads Model.objects or super().get_queryset()."""
    if any(isinstance(node, ast.Attribute) and node.attr in ("objects", "get_queryset", "queryset")
           for node in ast.walk(function_node)):
        return False
    assigned = {node.targets[0].id: node.value for node in ast.walk(function_node) if isinstance(node, ast.Assign)
                and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)}

    def root_call(expression, depth=0):
        while isinstance(expression, (ast.Call, ast.Attribute, ast.Subscript)):
            if isinstance(expression, ast.Call) and isinstance(expression.func, ast.Name):
                return expression.func.id
            expression = expression.func if isinstance(expression, ast.Call) else expression.value
        if isinstance(expression, ast.Name) and expression.id in assigned and depth < MAX_NESTED_SERIALIZER_DEPTH:
            return root_call(assigned[expression.id], depth + 1)
        return ""
    roots = [root_call(node.value) for node in ast.walk(function_node) if isinstance(node, ast.Return) and node.value]
    return bool(roots) and all(name[:1].isupper() and not name.endswith("QuerySet") for name in roots)


NO_QUERYSET_VIEW_BASES = {"APIView", "View"}   # their handlers never read the queryset attribute
HANDLERLESS_VIEW_BASES = {"APIView", "View", "GenericAPIView"}   # no get/post of their own: the class's methods answer
ROW_HANDLER_MIXIN_PATTERN = re.compile(r"List|Retrieve|Detail|Model|ViewSet|Update|Destroy|Create")
VIEW_ROW_ATTRIBUTES = {"get_queryset", "get_object", "filter_queryset", "queryset"}   # paginate_queryset(rows): any rows


def answers_without_view_rows(class_node):
    """The view never serves its queryset: every base is a plain APIView (its queryset attribute is only for the
    schema), or its own list()/get() builds the rows itself and no method reads self.queryset, get_queryset(),
    filter_queryset() or get_object()."""
    methods = [statement for statement in class_node.body if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef))]
    reads_rows = any(isinstance(node, ast.Attribute) and node.attr in VIEW_ROW_ATTRIBUTES
                     and isinstance(node.value, ast.Name) and node.value.id == "self"
                     or isinstance(node, ast.Call) and called_name(node) in ("list", "get")
                     and attribute_chain(node)[:1] == ["super"]
                     for method in methods for node in ast.walk(method))
    if reads_rows or not class_node.bases:
        return False
    bases = set(class_base_names(class_node))
    names = {method.name for method in methods}
    if bases <= NO_QUERYSET_VIEW_BASES:
        return bool(names & {"get", "post", "put", "patch", "delete"})
    # GenericAPIView (+ a permission mixin) with its own get()/post(): no inherited handler lists or retrieves rows,
    # and its own handlers only parse input with the serializer (BatchCommandExecuteView)
    if bases & HANDLERLESS_VIEW_BASES and all(base in HANDLERLESS_VIEW_BASES or base.endswith("Mixin")
                                               and not ROW_HANDLER_MIXIN_PATTERN.search(base) for base in bases):
        return bool(names & {"get", "post", "put", "patch", "delete"})
    return "list" in names and not any(re.search(r"Retrieve|Model|Update|Destroy", base) for base in bases)


# QUERYSET_NOT_FILTERED: what says the rows of a view are limited to the user, or that the view lists nothing
ROW_SCOPING_METHODS = {"get_queryset", "filter_queryset", "list"}
ADMIN_PERMISSION_PATTERN = re.compile(r"Admin|Superuser")
READ_FOR_ALL_PATTERN = re.compile(r"ReadOnly|OrRead")
ROW_READING_CALLS = {"get_queryset", "get_object", "filter_queryset", "paginate_queryset"}
OBJECT_CHECK_METHODS = {"get_object", "check_object_permissions"}
LISTING_BASE_PATTERN = re.compile(r"List|^(ModelViewSet|ReadOnlyModelViewSet)$")
# bases of a view that answers without reading its queryset: it only creates, updates or deletes rows
NO_ROWS_BASE_PATTERN = re.compile(r"^((Create|Update|Destroy)\w*(APIView|Mixin)|GenericAPIView|APIView|GenericViewSet"
                                  r"|ViewSet|View)$")


def view_access_facts(class_node):
    """Facts of a view class (its own body) for QUERYSET_NOT_FILTERED: "scoped" (it defines get_queryset,
    filter_queryset or list), "admin" (permission_classes needs an admin), "filter:<Name>" (a filter backend),
    "no_rows" (a create/update/delete view that never reads its queryset: CreateAPIView, a GenericAPIView whose
    get answers about request.user)."""
    facts = set()
    methods = [statement for statement in class_node.body if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef))]
    if any(method.name in ROW_SCOPING_METHODS for method in methods):
        facts.add("scoped")
    if any(method.name in OBJECT_CHECK_METHODS for method in methods):
        facts.add("object_checked")
    for statement in class_node.body:
        if not (isinstance(statement, ast.Assign) and len(statement.targets) == 1
                and isinstance(statement.targets[0], ast.Name)):
            continue
        names = [node.id if isinstance(node, ast.Name) else node.attr for node in ast.walk(statement.value)
                 if isinstance(node, (ast.Name, ast.Attribute))]
        if statement.targets[0].id == "permission_classes":
            facts.update("permission:" + name for name in names if name[:1].isupper())
        if statement.targets[0].id == "permission_classes" and not any(
                isinstance(node, ast.BinOp) for node in ast.walk(statement.value)) and any(
                ADMIN_PERMISSION_PATTERN.search(name) and not READ_FOR_ALL_PATTERN.search(name) for name in names):
            facts.add("admin")
        elif statement.targets[0].id == "filter_backends":
            facts.update("filter:" + name for name in names if name[:1].isupper())
    bases = [attribute_chain(base)[-1] if attribute_chain(base) else "" for base in class_node.bases]
    reads_rows = any(isinstance(node, ast.Attribute) and (node.attr in ROW_READING_CALLS or node.attr == "queryset")
                     and isinstance(node.value, ast.Name) and node.value.id == "self"
                     for method in methods for node in ast.walk(method))
    if bases and all(NO_ROWS_BASE_PATTERN.match(name) for name in bases) and not reads_rows:
        facts.add("no_rows")
    method_names = {method.name for method in methods}
    if bases and not reads_rows and all(DETAIL_BASE_PATTERN.match(name) for name in bases) and all(
            method_names & handlers for word, handlers in DETAIL_BASE_HANDLERS.items() if any(word in name for name in bases)):
        facts.add("no_rows")   # RetrieveAPIView whose own get() answers from request.user.active_organization
    return sorted(facts)


# QUERYSET_NOT_FILTERED/base-scopes-rows: a base class of the view (a mixin, the project's own ModelViewSet) limits
# the rows to the user in a hook every request runs: get_queryset, filter_queryset, initial, dispatch, setup,
# restrict_queryset. A limit is a call of a permission helper with the user (nautobot qs.restrict(request.user, action),
# django-guardian get_objects_for_user(user, perm), qs.for_user(user), visible_to(user), accessible_by(user)) or a
# filter/exclude whose argument is the user (filter(owner=self.request.user), filter(Q(members=user))).
VIEW_PART_PATTERN = re.compile(r"View|Mixin")
SCOPING_HOOK_METHODS = {"get_queryset", "filter_queryset", "initial", "dispatch", "setup", "restrict_queryset"}
RESTRICTING_CALL_PATTERN = re.compile(r"^(restrict\w*|get_objects_for_\w+|\w*for_user|visible\w*|accessible\w*"
                                      r"|viewable\w*|permitted\w*|authorized\w*|filter_by_(user|permission)\w*)$")


def mentions_user(node):
    """request.user, self.request.user, user, current_user, self.user: an expression that names the user."""
    return any(isinstance(item, ast.Attribute) and item.attr in ("user", "current_user")
               or isinstance(item, ast.Name) and item.id in ("user", "current_user", "request_user")
               for item in ast.walk(node))


def restricts_rows_to_user(class_node):
    """A hook method of the class (SCOPING_HOOK_METHODS) limits rows to the user: see VIEW_PART_PATTERN."""
    for method in class_node.body:
        if not (isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)) and method.name in SCOPING_HOOK_METHODS):
            continue
        for node in ast.walk(method):
            if not isinstance(node, ast.Call):
                continue
            name = called_name(node) or ""
            arguments = list(node.args) + [keyword.value for keyword in node.keywords]
            if (RESTRICTING_CALL_PATTERN.match(name) or name in ("filter", "exclude")) and any(
                    mentions_user(argument) for argument in arguments):
                return True
    return False


def view_part_access_facts(class_node):
    """Access facts of a base class of views (not a view itself): "scoped" only when it limits rows to the user
    (a mixin's get_queryset may only add prefetch_related), plus its permission_classes and filter_backends."""
    facts = {fact for fact in view_access_facts(class_node) if fact not in ("scoped", "no_rows", "object_checked")}
    if restricts_rows_to_user(class_node):
        facts.add("scoped")
    return sorted(facts)


DETAIL_BASE_PATTERN = re.compile(r"^(Retrieve|Update|Destroy|Create)\w*APIView$")
DETAIL_BASE_HANDLERS = {"Retrieve": {"get", "retrieve"}, "Update": {"put", "patch", "update", "partial_update"},
                        "Destroy": {"delete", "destroy"}, "Create": {"post", "create"}}


def filters_by_user(class_node):
    """The class defines filter_queryset that reads the user (request.user, self.request.user): a filter backend
    that limits rows to the ones of the user."""
    return any(isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and statement.name == "filter_queryset"
               and any(isinstance(node, ast.Attribute) and node.attr == "user" for node in ast.walk(statement))
               for statement in class_node.body)


def serves_one_object(class_node, is_list_serializer=False):
    """The view answers with one object: RetrieveUpdateDestroyAPIView and the like without a List base, or a ViewSet
    whose own list() serializes one object (no many=True): a relation costs one more query, not one per row.
    is_list_serializer: the serializer looked at is the one the view gives the list."""
    bases = [name for name in class_base_names(class_node) if not name.endswith("Mixin")]   # UnifiedJobDeletionMixin
    if bases and all(re.match(r"(Retrieve|Update|Destroy|Create)\w*APIView$", name) for name in bases):
        return True
    mixins = [name for name in class_base_names(class_node) if name.endswith("Mixin")]
    if [name for name in bases if name] == ["GenericViewSet"] and mixins and not any("List" in name for name in mixins) \
            and not any(isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and statement.name == "list"
                        for statement in class_node.body):
        return True   # RetrieveModelMixin, DestroyModelMixin, GenericViewSet: no list route, one object per answer
    if takes_submitted_data_only(class_node) or not is_list_serializer and lists_with_other_serializer(class_node) \
            or answers_with_get_object(class_node, bases):
        return True
    for statement in class_node.body:
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and statement.name == "list" and all(
                isinstance(item, ast.Raise) or isinstance(item, ast.Expr) and is_literal_text(item.value)
                for item in statement.body):
            return True   # def list(...): raise PermissionDenied(...): only the actions of one object answer
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and statement.name == "list" and any(
                isinstance(node, ast.Call) and called_name(node) in ("values", "values_list")
                and isinstance(node.func, ast.Attribute) for node in ast.walk(statement)):
            return True   # list() serializes .values() rows: dicts, no model object to read a relation from
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and statement.name == "list":
            serializer_calls = [node for node in ast.walk(statement) if isinstance(node, ast.Call) and (
                "serializer" in called_name(node).lower() or called_name(node).endswith("Serializer"))]
            return bool(serializer_calls) and not any(keyword.arg == "many" for call in serializer_calls
                                                      for keyword in call.keywords)
    return False


def lists_with_other_serializer(class_node):
    """serializer_class = JobSerializer and serializer_action_classes = {"list": JobListSerializer, ...}: the rows of a
    list go through the other serializer, the default one serves the actions of one object."""
    default_name, action_maps = "", []
    for statement in class_node.body:
        if not (isinstance(statement, ast.Assign) and len(statement.targets) == 1
                and isinstance(statement.targets[0], ast.Name)):
            continue
        if statement.targets[0].id == "serializer_class":
            default_name = (attribute_chain(statement.value) or [""])[-1]
        elif isinstance(statement.value, ast.Dict):
            action_maps.append(statement.value)
    if bool(default_name) and any(
            is_literal_text(key) and key.value == "list" and (attribute_chain(value) or [default_name])[-1] != default_name
            for action_map in action_maps for key, value in zip(action_map.keys, action_map.values) if key is not None):
        return True
    return picks_list_serializer(class_node)


def picks_list_serializer(class_node):
    """get_serializer_class: if self.action == "list": return CustomToolListSerializer; return CustomToolSerializer:
    the list goes through its own serializer, the other one serves the actions of one object."""
    method = next((item for item in class_node.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                   and item.name == "get_serializer_class"), None)
    if method is None:
        return False
    def names_list(item):
        return is_literal_text(item) and item.value == "list" or isinstance(item, (ast.Tuple, ast.List, ast.Set)) \
            and any(is_literal_text(element) and element.value == "list" for element in item.elts)
    own_default = next(((attribute_chain(statement.value) or [""])[-1] for statement in class_node.body
                        if isinstance(statement, ast.Assign) and any(isinstance(target, ast.Name)
                                                                     and target.id == "serializer_class"
                                                                     for target in statement.targets)), "")

    def returned_names(statements):   # return self.serializer_class: the class's own serializer_class
        names = [(attribute_chain(item.value) or [""])[-1] for item in statements
                 if isinstance(item, ast.Return) and item.value is not None]
        return [own_default if name == "serializer_class" else name for name in names]
    returns = returned_names(method.body)
    default = returns[-1] if returns else ""
    for node in method.body:
        if isinstance(node, ast.If) and isinstance(node.test, ast.Compare) and len(node.test.ops) == 1 \
                and isinstance(node.test.ops[0], (ast.Eq, ast.In)) and attribute_chain(node.test.left)[-1:] == ["action"] \
                and names_list(node.test.comparators[0]):
            listed = returned_names(node.body)
            default = default or (returned_names(node.orelse) or [""])[-1]   # if action == "list": ... else: return X
            return bool(default) and bool(listed) and all(name and name != default for name in listed)
    return False


PLAIN_VIEW_BASES = {"GenericAPIView", "APIView"}


def answers_with_get_object(class_node, bases):
    """A plain GenericAPIView whose handler reads self.get_object() and never lists rows (no list() call, no
    many=True): it answers with one object, so a relation costs one more query, not one per row."""
    if not bases or not set(bases) <= PLAIN_VIEW_BASES:
        return False
    calls = [node for statement in class_node.body if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef))
             for node in ast.walk(statement) if isinstance(node, ast.Call)]
    if any(called_name(call) in ("list", "paginate_queryset") or keyword_value(call, "many") is not None
           and not is_false_constant(keyword_value(call, "many")) for call in calls):
        return False
    if any(attribute_chain(call.func) == ["self", "get_object"] for call in calls):
        return True
    # ProfileView: no queryset of its own, the handler serializes one object it builds itself (request.user, the
    # current user of a helper, a dict), never with many=True
    has_queryset = any(isinstance(statement, ast.Assign) and any(
        isinstance(target, ast.Name) and target.id == "queryset" for target in statement.targets)
        or isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and statement.name == "get_queryset"
        for statement in class_node.body)
    return not has_queryset and any(
        called_name(call) in ("get_serializer", "to_representation") or called_name(call).endswith("Serializer")
        for call in calls)


def takes_submitted_data_only(class_node):
    """A create view: no queryset, no list(), and every serializer it makes reads request data (X(data=...)): it
    answers with what one request submitted, not with rows of a table."""
    methods = [statement for statement in class_node.body if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef))]
    if any(method.name in ("list", "get_queryset", "get_object") for method in methods) or any(
            isinstance(statement, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "queryset"
                                                      for target in statement.targets) for statement in class_node.body):
        return False
    serializer_calls = [node for method in methods for node in ast.walk(method) if isinstance(node, ast.Call)
                        and called_name(node).endswith("Serializer")]
    return bool(serializer_calls) and all(not call.args and keyword_value(call, "data") is not None
                                          and keyword_value(call, "many") is None for call in serializer_calls)


def gets_object_by_url_kwargs(node):
    """get_object_or_404(Task..., pk=self.kwargs['pk']) or Task.objects.get(pk=self.kwargs[...]) inside the node: one
    parent object by the id in the URL; also by the id in the query string (?project=1: request.query_params, GET)."""
    for call in ast.walk(node):
        if not (isinstance(call, ast.Call) and called_name(call) in ("get_object_or_404", "get")):
            continue
        if any(isinstance(item, ast.Attribute) and attribute_chain(item)[-2:] == ["self", "kwargs"]
               for item in ast.walk(call)):
            return True
        # get_object_or_404(Project, pk=request.query_params.get("project")): not query_params.get("x") itself
        is_object_lookup = called_name(call) == "get_object_or_404" or "objects" in attribute_chain(call)
        arguments = call.args + [keyword.value for keyword in call.keywords]
        if is_object_lookup and any(isinstance(item, ast.Attribute) and item.attr in ("query_params", "GET")
                                    and "request" in attribute_chain(item)
                                    for argument in arguments for item in ast.walk(argument)):
            return True
    return False


def gets_object_by_names(node, names):
    """get_object_or_404(Project, pk=project_pk) or Project.objects.get(pk=project_pk), project_pk taken from the URL
    or the query string: one parent object."""
    return bool(names) and isinstance(node, ast.Call) and (
        called_name(node) == "get_object_or_404" or called_name(node) == "get" and "objects" in attribute_chain(node)) \
        and any(isinstance(item, ast.Name) and item.id in names
                for argument in node.args + [keyword.value for keyword in node.keywords] for item in ast.walk(argument))


PARENT_OBJECT_ATTRIBUTE_PATTERN = re.compile(r"(?:^|_)parent(?:_object)?$")   # self.parent_object of a mixin


def is_parent_value(node, parent_names, parent_properties):
    """project, project.id, self.task, self.parent_object: the one parent object the rows belong to."""
    if isinstance(node, ast.Attribute) and node.attr in ("id", "pk"):
        node = node.value
    if isinstance(node, ast.Name):
        return node.id in parent_names
    return isinstance(node, ast.Attribute) and attribute_chain(node)[:1] == ["self"] and (
        node.attr in parent_properties or bool(PARENT_OBJECT_ATTRIBUTE_PATTERN.search(node.attr)))


def lists_one_parent(class_node):
    """get_queryset filters the rows by one parent object from the URL: filter(task=task) where task is got by
    self.kwargs['pk'] in get_queryset or in a property of the class (self.task): the list is bounded by that
    parent, not the whole table."""
    methods = [statement for statement in class_node.body if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef))]
    parent_properties = {method.name for method in methods if method.name != "get_queryset" and any(
        decorator_name(decorator) in ("property", "cached_property") for decorator in method.decorator_list)
        and gets_object_by_url_kwargs(method)}
    for method in methods:
        if method.name != "get_queryset":
            continue
        # project_pk = self.request.query_params.get("project"); get_object_or_404(Project, pk=project_pk)
        request_names = {target.id for node in ast.walk(method) if isinstance(node, ast.Assign) and any(
            isinstance(item, ast.Attribute) and item.attr in ("query_params", "GET", "kwargs")
            for item in ast.walk(node.value)) for target in node.targets if isinstance(target, ast.Name)}
        parent_names = {target.id for node in ast.walk(method) if isinstance(node, ast.Assign)
                        and (gets_object_by_url_kwargs(node.value)
                             or is_parent_value(node.value, set(), parent_properties)
                             or gets_object_by_names(node.value, request_names))
                        for target in node.targets if isinstance(target, ast.Name)}
        for node in ast.walk(method):
            if isinstance(node, ast.Return) and isinstance(node.value, ast.Call) and attribute_chain(node.value)[:1] \
                    and attribute_chain(node.value)[0] in parent_names:
                return True   # return project.update_ml_backends_state(): the rows of that one parent
            if not (isinstance(node, ast.Call) and called_name(node) == "filter"):
                continue
            # keywords of the filter and of the Q(...) inside it: filter(Q(task=task) & Q(was_cancelled=False))
            for item in [keyword.value for call in ast.walk(node) if isinstance(call, ast.Call) for keyword in call.keywords]:
                if is_parent_value(item, parent_names, parent_properties):
                    return True
    return False


def serves_request_user(class_node):
    """The view's get_object returns the user who calls it (return self.request.user): an endpoint like /me/, one
    object, never another user's one."""
    for statement in class_node.body:
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and statement.name == "get_object":
            returns = [node for node in own_nodes(statement) if isinstance(node, ast.Return)]
            return bool(returns) and all(node.value is not None and attribute_chain(node.value)[-2:] == [
                "request", "user"] and not isinstance(node.value, ast.Call) for node in returns)
    return False


def manager_summary(class_node, base_names):
    """[name, base names, loads] of a manager class (its name or a base ends with Manager): loads is True when its
    own get_queryset calls select_related/prefetch_related, False when it has get_queryset without them, None
    when it has none (it inherits get_queryset from its bases); None for a class that is not a manager."""
    if not (class_node.name.endswith("Manager") or any(name.endswith("Manager") for name in base_names)):
        return None
    loads = None
    for statement in class_node.body:
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and statement.name == "get_queryset":
            loads = any(isinstance(node, ast.Call) and called_name(node) in PREFETCH_METHODS
                        for node in ast.walk(statement))
    return [class_node.name, base_names, loads]


def manager_scopes_rows(class_node):
    """The manager's own get_queryset narrows every row to an account: super().get_queryset().filter(
    organization=UserContext.get_organization()), filter(user=current_user()): a lookup through it never reaches the
    rows of another account."""
    for statement in class_node.body:
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and statement.name == "get_queryset":
            return any(isinstance(node, ast.Call) and called_name(node) == "filter" and any(
                keyword.arg and (TENANT_PATTERN.search(keyword.arg.split("__")[0].removesuffix("_id"))
                                 or keyword.arg.split("__")[0].startswith(OWNER_FIELD_NAMES))
                for keyword in node.keywords) for node in ast.walk(statement))
    return False


def model_manager_classes(class_node):
    """[attribute, class] of the classes a model instantiates in its body, managers among them: objects =
    EventManager(), objects = Loader(), objects = EventManager.from_queryset(EventQuerySet)() give ["objects",
    "EventManager"]; fields are left out. Only a class the index knows as a manager counts at lookup."""
    managers = []
    for statement in class_node.body:
        if not (isinstance(statement, ast.Assign) and len(statement.targets) == 1
                and isinstance(statement.targets[0], ast.Name) and isinstance(statement.value, ast.Call)):
            continue
        function = statement.value.func
        if isinstance(function, ast.Call):   # Manager.from_queryset(QuerySet)()
            chain = attribute_chain(function.func)[:-1]
        else:
            chain = attribute_chain(function)
        if chain and chain[-1][:1].isupper() and not chain[-1].endswith(("Field", "Key", "Relation")):
            managers.append([statement.targets[0].id, chain[-1]])
    return managers


def reverse_relation_names(class_node):
    """[related_name, model name] for each ForeignKey or OneToOneField of a model that sets a literal related_name:
    parent.related_name.all() yields the rows of this model."""
    names = []
    for statement in class_node.body:
        if isinstance(statement, ast.Assign) and isinstance(statement.value, ast.Call) \
                and called_name(statement.value) in RELATION_FIELD_KINDS:
            related_name_node = keyword_value(statement.value, "related_name")
            if is_literal_text(related_name_node) and not related_name_node.value.endswith("+"):
                names.append([related_name_node.value, class_node.name])
    return names


def model_field_kinds(class_node):
    """[field name, kind] of a model class: "one" or "many" for relations (with the reverse names from
    related_name), "plain" for the other fields."""
    fields = []
    for statement in class_node.body:
        if not (isinstance(statement, ast.Assign) and len(statement.targets) == 1
                and isinstance(statement.targets[0], ast.Name) and isinstance(statement.value, ast.Call)):
            continue
        field_class = called_name(statement.value)
        relation_kind = RELATION_FIELD_KINDS.get(field_class)
        if relation_kind:
            fields.append([statement.targets[0].id, relation_kind])
            related_name_node = keyword_value(statement.value, "related_name")
            if is_literal_text(related_name_node) and not related_name_node.value.endswith("+"):
                fields.append([related_name_node.value, "one" if field_class == "OneToOneField" else "many"])
        elif field_class.endswith("Field"):
            fields.append([statement.targets[0].id, "plain"])
    return fields


INDEXED_FIELD_KEYWORDS = ("db_index", "unique", "primary_key")
FEW_VALUES_FIELD = "few"   # choices or boolean without an index: an index rarely helps a filter on it


def meta_indexed_field_names(class_node):
    """Fields named in class Meta: indexes, unique_together, index_together (any position of a composite index)."""
    names = set()
    for statement in class_node.body:
        if not (isinstance(statement, ast.ClassDef) and statement.name == "Meta"):
            continue
        for meta_statement in statement.body:
            if not (isinstance(meta_statement, ast.Assign) and len(meta_statement.targets) == 1
                    and isinstance(meta_statement.targets[0], ast.Name)):
                continue
            if meta_statement.targets[0].id not in ("indexes", "unique_together", "index_together", "constraints"):
                continue
            for node in ast.walk(meta_statement.value):
                if is_literal_text(node):
                    names.add(node.value.lstrip("-"))
                # Index(fields=[...], condition=Q(status=QUEUED)): a query with status=QUEUED reads the partial index
                if isinstance(node, ast.Call) and called_name(node) == "Q":
                    names.update(keyword.arg.split("__")[0] for keyword in node.keywords if keyword.arg)
    return names


def is_unmanaged_model(class_node):
    """class Meta: managed = False: Django does not create or migrate the table (a view, a legacy table)."""
    return any(isinstance(statement, ast.ClassDef) and statement.name == "Meta" and any(
        isinstance(item, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "managed"
                                             for target in item.targets) and is_false_constant(item.value)
        for item in statement.body) for statement in class_node.body)


def model_index_summary(class_node):
    """[model name, base class names, {field name: True (has an index), False (none) or FEW_VALUES_FIELD},
    {foreign key: target}, {field: its field class, except a field with db_index=False}]."""
    indexed_in_meta = meta_indexed_field_names(class_node)
    fields, relations, field_classes = {}, {}, {}
    for statement in class_node.body:
        if not (isinstance(statement, ast.Assign) and len(statement.targets) == 1
                and isinstance(statement.targets[0], ast.Name) and isinstance(statement.value, ast.Call)):
            continue
        field_class = called_name(statement.value)
        if not field_class.endswith("Field") and field_class not in RELATION_FIELD_KINDS:
            continue
        field_name = statement.targets[0].id
        # ManyToManyField, TaggableManager: a lookup joins the through table on its indexed foreign keys
        is_indexed = field_name in indexed_in_meta or field_class in (
            "ForeignKey", "OneToOneField", "TreeForeignKey", "ManyToManyField", "TaggableManager")
        for keyword_name in INDEXED_FIELD_KEYWORDS:
            keyword_node = keyword_value(statement.value, keyword_name)
            if isinstance(keyword_node, ast.Constant) and keyword_node.value is True:
                is_indexed = True
        db_index_node = keyword_value(statement.value, "db_index")
        if isinstance(db_index_node, ast.Constant) and db_index_node.value is False:
            is_indexed = field_name in indexed_in_meta
        is_few_values = keyword_value(statement.value, "choices") is not None or "Boolean" in field_class
        fields[field_name] = True if is_indexed else (FEW_VALUES_FIELD if is_few_values else False)
        if is_indexed or db_index_node is None:   # an explicit db_index=False keeps a custom class from adding one
            field_classes[field_name] = field_class   # KpiUidField: its own __init__ may set unique=True
        if field_class in ("ForeignKey", "OneToOneField", "TreeForeignKey"):
            target = statement.value.args[0] if statement.value.args else keyword_value(statement.value, "to")
            if isinstance(target, ast.Constant) and isinstance(target.value, str):
                relations[field_name] = target.value   # "shop.Profile": resolve_model_links reads the app label
            elif isinstance(target, ast.Call):
                relations[field_name] = called_name(target)   # get_user_model()
            elif target is not None:
                relations[field_name] = (attribute_chain(target) or [""])[-1]   # settings.AUTH_USER_MODEL, User
            if field_name in relations and is_true_constant(keyword_value(statement.value, "null")):
                relations[field_name] += NULLABLE_MARK
    if is_unmanaged_model(class_node):
        fields = dict.fromkeys(fields, True)   # a database view or a table of another system: no migration adds an index
    for field_name in indexed_in_meta:
        if field_name.isidentifier() and field_name not in fields:
            fields[field_name] = True   # Host: unique_together (name, inventory) where name comes from an abstract parent
    return [class_node.name, class_base_names(class_node), fields, relations, field_classes]


# UNINDEXED_FILTER only on a table that grows with use: a missed finding is better than a false one. The last word of
# the model name (JobEvent, AuditLog, Payment) names rows that are added all the time; a creation time the model sets
# itself (auto_now_add=True, a created_at date field of its own body) says the same, and so does a OneToOneField to the
# user (one row per user: UserSettings, Profile). A timestamp of an abstract mixin
# (TimeStampedModel) or a foreign key alone is on reference tables too (settings, choices, environments): not a signal.
GROWING_MODEL_WORDS = {"event", "log", "message", "order", "job", "history", "notification", "audit", "transaction",
                       "payment", "entry", "record", "result", "run", "task", "comment"}
CREATION_FIELD_NAMES = {"created", "created_at", "created_on", "date_created", "timestamp"}


def model_growth_reason(class_node):
    """Why the table of a model grows with use ("name JobEvent", "created auto_now_add"), or "" for none."""
    words = re.findall(r"[A-Z][a-z]+|[a-z]+", class_node.name)
    if words and re.sub(r"(ie)?s$", lambda match: "y" if match.group(1) else "", words[-1].lower()) in GROWING_MODEL_WORDS:
        return "name {}".format(class_node.name)
    if words and words[-1] == "User" or any((attribute_chain(base) or [""])[-1] in ("AbstractUser", "AbstractBaseUser")
                                            for base in class_node.bases):
        return "user table"   # one row per sign-up; AbstractUser.email has no index
    for statement in class_node.body:
        if not (isinstance(statement, ast.Assign) and len(statement.targets) == 1
                and isinstance(statement.targets[0], ast.Name) and isinstance(statement.value, ast.Call)):
            continue
        field_name, field_class = statement.targets[0].id, called_name(statement.value)
        target = statement.value.args[0] if statement.value.args else keyword_value(statement.value, "to")
        if field_class == "OneToOneField" and target is not None and (
                (attribute_chain(target) or [""])[-1] in ("AUTH_USER_MODEL", "User")
                or isinstance(target, ast.Call) and called_name(target) == "get_user_model"
                or is_literal_text(target) and target.value.split(".")[-1] == "User"):
            return "one row per user"
        if field_class not in ("DateTimeField", "DateField") or has_unique_name_field(class_node):
            continue   # hostname = CharField(unique=True): a registry of named things (cluster nodes), not added by use
        if is_true_constant(keyword_value(statement.value, "auto_now_add")):
            return "{} auto_now_add".format(field_name)
        if field_name in CREATION_FIELD_NAMES:
            return "creation time {}".format(field_name)
    return ""


REGISTRY_NAME_FIELDS = {"name", "hostname"}


def has_unique_name_field(class_node):
    """A name or hostname of the model's own body with unique=True: each row is a named thing someone registers."""
    return any(isinstance(statement, ast.Assign) and len(statement.targets) == 1
               and isinstance(statement.targets[0], ast.Name) and statement.targets[0].id in REGISTRY_NAME_FIELDS
               and isinstance(statement.value, ast.Call) and is_true_constant(keyword_value(statement.value, "unique"))
               for statement in class_node.body)


def sets_index_itself(class_node):
    """A field class whose __init__ passes unique=True, db_index=True or primary_key=True to super().__init__()."""
    if not class_node.name.endswith("Field"):
        return False
    for statement in class_node.body:
        if isinstance(statement, ast.FunctionDef) and statement.name == "__init__":
            for node in own_nodes(statement):
                if isinstance(node, ast.Call) and attribute_chain(node)[:1] == ["super"] and called_name(node) == "__init__" \
                        and any(is_true_constant(keyword_value(node, name)) for name in INDEXED_FIELD_KEYWORDS):
                    return True
    return False


PROPERTY_DECORATORS = {"property", "cached_property"}
RELATED_QUERY_METHODS = {"all", "filter", "exclude", "count", "exists", "aggregate", "first", "last", "order_by",
                         "values_list", "annotate"}
PROPERTY_QUERY = "query"         # the property runs Model.objects...: a prefetch does not help
PROPERTY_RELATION = "relation"   # the property reads a related manager of self: prefetch_related may serve it


def property_query_kind(function_node):
    """PROPERTY_QUERY, PROPERTY_RELATION or empty: how the body of a property reads the database."""
    kind = ""
    for node in ast.walk(function_node):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        chain = attribute_chain(node)
        if "objects" in chain and node.func.attr in QUERYSET_METHODS:
            return PROPERTY_QUERY
        if chain[:1] == ["self"] and len(chain) >= 3 and node.func.attr in RELATED_QUERY_METHODS:
            kind = PROPERTY_RELATION
    return kind


def model_method_names(class_node):
    """Names of the methods of a model class: @property, @cached_property and plain ones."""
    return sorted({statement.name for statement in class_node.body
                   if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef))})


def query_properties(class_node):
    """[property name, kind, model] of the @property and @cached_property methods of a model; kind is empty for a
    property that runs no query (PythonConfig.queue next to PythonModule.queue, which does)."""
    properties = []
    for statement in class_node.body:
        if not isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        decorator_names = {attribute_chain(decorator)[-1] for decorator in statement.decorator_list
                           if attribute_chain(decorator)}
        if PROPERTY_DECORATORS.intersection(decorator_names):
            properties.append([statement.name, property_query_kind(statement), class_node.name])
    return properties


def annotating_functions(syntax_tree):
    """[function name, names] of the functions whose querysets annotate names: .annotate(has_variations=Count(...))."""
    functions = []
    for node in ast.walk(syntax_tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names = sorted({keyword.arg for item in ast.walk(node) if isinstance(item, ast.Call)
                            and called_name(item) == "annotate" for keyword in item.keywords if keyword.arg})
            if names:
                functions.append([node.name, names])
    return functions


def instance_attribute_names(class_node):
    """Names a class that is not a model sets on self in __init__ (self.consumed_capacity = 0): plain values of an
    object, read with no query."""
    names = set()
    for statement in class_node.body:
        if not (isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and statement.name == "__init__"):
            continue
        for node in ast.walk(statement):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(
                node, (ast.AnnAssign, ast.AugAssign)) else []
            names.update(target.attr for target in targets if isinstance(target, ast.Attribute)
                         and isinstance(target.value, ast.Name) and target.value.id == "self")
    return sorted(names)


def index_python_source(source_text, file_path, syntax_tree=None):
    """What the index keeps for one Python file: constants, names for --find, queries, models, DRF serializers and views."""
    entry = {"constants": [], "symbols": [], "serializers": [], "views": [],
             "model_fields": [], "models": [], "reverse_relations": [], "query_properties": [], "managers": [],
             "model_managers": [], "growing_models": [], "model_methods": [],
             "default_pagination": bool(SERVED_SETTINGS_PATTERN.search(file_path)) and not TEST_SETTINGS_FILE_PATTERN.search(
                 file_path) and any(re.search(r"DEFAULT_PAGINATION_CLASS['\"]?\s*[]:=]", line) and not line.lstrip(
                 ).startswith("#") and not re.search(r"DEFAULT_PAGINATION_CLASS['\"]?\s*[]:=]\s*(=\s*)?None\b", line)
                 for line in source_text.splitlines() if "DEFAULT_PAGINATION_CLASS" in line)}
    syntax_tree = syntax_tree or parse_python(source_text)
    if syntax_tree is None:
        return entry
    is_models_file = bool(MODELS_FILE_PATTERN.search(file_path))
    for qualified_name, value_node, statement in iterate_constant_assignments(syntax_tree):
        value = constant_value(value_node)
        if value is not None:
            entry["constants"].append([qualified_name, statement.lineno, value])
    for node in ast.walk(syntax_tree):
        if not isinstance(node, ast.ClassDef):
            continue
        entry["symbols"].append(["class", node.name, node.lineno, node.name, first_docstring_line(node)])
        base_names = class_base_names(node)
        if any("Serializer" in name for name in base_names):
            entry["serializers"].append([node.name, node.lineno, serializer_relations(node)])
            entry.setdefault("serializer_models", []).append(
                [node.name, serializer_meta_model(node), [name for name in base_names if "Serializer" in name]])
        if any(name.endswith("ViewSet") or name.endswith("APIView") or name in LIST_VIEW_BASES for name in base_names):
            entry["views"].append(drf_view_summary(node))
        elif VIEW_PART_PATTERN.search(node.name) or any(VIEW_PART_PATTERN.search(name) for name in base_names):
            # a base of views that is not a view itself: ModelViewSetMixin, nautobot ModelViewSet(..., ModelViewSet_)
            entry.setdefault("view_parts", []).append([node.name, base_names, view_part_access_facts(node)])
        if filters_by_user(node):
            entry.setdefault("user_filter_classes", []).append(node.name)
        if not is_test_file(file_path) and any(isinstance(statement, ast.FunctionDef)
                                                and statement.name == "has_object_permission" for statement in node.body):
            entry.setdefault("object_permission_classes", []).append(node.name)
        manager = manager_summary(node, base_names)
        if manager:
            entry["managers"].append(manager)
            if manager_scopes_rows(node):
                entry.setdefault("scoped_managers", []).append(node.name)
        if is_models_file or any(name.endswith("Model") for name in base_names):
            entry["model_managers"] += [[node.name] + manager for manager in model_manager_classes(node)]
            entry["model_fields"] += model_field_kinds(node)
            entry["models"].append(model_index_summary(node))
            fixed = non_editable_fields(node)
            if fixed:
                entry.setdefault("non_editable_fields", []).append([node.name, fixed])
            growth_reason = model_growth_reason(node)
            if growth_reason:
                entry["growing_models"].append([node.name, growth_reason])
            entry["reverse_relations"] += reverse_relation_names(node)
            overrides = sorted({item.name for item in node.body if isinstance(item, (
                ast.FunctionDef, ast.AsyncFunctionDef)) and item.name in ("save", "delete")}
                               | set().union(*(TREE_MODEL_WRITES.get(name, ()) for name in base_names)))
            if overrides:
                entry.setdefault("write_overrides", []).append([node.name, overrides])
            entry["query_properties"] += query_properties(node)
            entry["model_methods"].append([node.name, model_method_names(node)])
        else:
            plain = instance_attribute_names(node)
            if plain:   # TaskManagerInstance: self.consumed_capacity = 0 in __init__, a plain value, no query
                entry.setdefault("plain_attributes", []).extend(plain)
        if sets_index_itself(node):
            entry.setdefault("indexed_field_classes", []).append(node.name)
    entry["delete_signal_models"] = delete_receiver_senders(syntax_tree)
    class_models = class_models_of_methods(syntax_tree)
    for qualified_name, function_node, _ in iterate_functions(syntax_tree):
        entry["symbols"].append(["def", qualified_name, function_node.lineno, function_signature(function_node),
                                 first_docstring_line(function_node)])
        entry.setdefault("query_prints", []).extend(
            [qualified_name, function_node.lineno, model, fields, reads]
            for model, (fields, reads) in function_query_prints(
                function_node, class_models.get(function_node, "")).items())
        entry.setdefault("predicate_prints", []).extend(
            [qualified_name, line_number, predicate_print, sign]
            for line_number, predicate_print, sign in (function_predicate_prints(function_node)
                                                 if not is_test_file(file_path) else []))
    if ".annotate(" in source_text:
        entry["annotating_functions"] = annotating_functions(syntax_tree)
    if "DEFAULT_PERMISSION_CLASSES" in source_text and SETTINGS_FILE_PATTERN.search(file_path) \
            and not is_test_file(file_path):
        entry["default_permission_classes"] = default_permission_classes(syntax_tree)
    return entry


def non_editable_fields(class_node):
    """Fields of a model declared with editable=False: a ModelSerializer makes them read-only by itself."""
    names = []
    for statement in class_node.body:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Name) \
                and isinstance(statement.value, ast.Call):
            value = keyword_value(statement.value, "editable")
            if isinstance(value, ast.Constant) and value.value is False:
                names.append(statement.targets[0].id)
    return names


SETTINGS_FILE_PATTERN = re.compile(r"(^|/)settings(/|[\w.]*\.py$)|(^|/)\w*settings\w*\.py$")


def default_permission_classes(syntax_tree):
    """Class names of REST_FRAMEWORK["DEFAULT_PERMISSION_CLASSES"] in a settings file: the dict key or an item
    assignment; "core.api_permissions.HasObjectPermission" -> HasObjectPermission."""
    values = []
    for node in ast.walk(syntax_tree):
        if isinstance(node, ast.Dict):
            values += [value for key, value in zip(node.keys, node.values)
                       if isinstance(key, ast.Constant) and key.value == "DEFAULT_PERMISSION_CLASSES"]
        elif isinstance(node, ast.Assign) and any(isinstance(target, ast.Subscript) and isinstance(target.slice, ast.Constant)
                                                  and target.slice.value == "DEFAULT_PERMISSION_CLASSES"
                                                  for target in node.targets):
            values.append(node.value)
    return sorted({item.value.rsplit(".", 1)[-1] for value in values for item in ast.walk(value)
                   if isinstance(item, ast.Constant) and isinstance(item.value, str) and item.value})


class RepositoryIndex:
    def __init__(self, code_files, maximum_read=None, entries=None):
        """maximum_read: with more files than that to read anew the index stays empty (is_unread). entries: of these files,
        read already."""
        loaded = load_index_entries(code_files, maximum_read) if entries is None else entries
        self.is_unread = loaded is None
        self.code_files = None if entries is not None else code_files   # all code files of the project, None: only a part is known
        self.entries_by_file = loaded or {}
        self.constants_by_value = {}         # (language, kind, value) -> [(name, file, line)]
        self.model_field_classes = {}        # model -> {field without its own index keyword: field class}
        self.growing_models = {}             # model class name -> why its table grows with use (UNINDEXED_FILTER)
        self.indexed_field_classes = set()   # field classes whose __init__ sets unique/db_index/primary_key
        self.query_prints = {}               # model -> [(name, file, line, reads)] of Model.objects reads
        self.predicate_prints = {}           # print -> [(name, file, line, sign)] of comparisons of sums
        self.reported_predicate_pairs = set()   # SIMILAR_FUNCTION pairs of compared sums: two new functions, one finding
        self.reported_query_pairs = set()    # SIMILAR_QUERY pairs already reported: two new functions, one finding
        self.serializers_by_name = {}        # name -> [(file, line, relations)]
        self.views_by_serializer = {}        # serializer name -> [(file, view)]
        self.view_classes = {}               # view class name -> (base names, names its own get_queryset loads)
        self.view_access = {}                # view class name -> (base names, access facts) for QUERYSET_NOT_FILTERED
        self.view_parts = {}                 # base class of views that is not a view -> (base names, access facts)
        self.user_filter_classes = set()     # classes whose filter_queryset reads the user: filter backends
        self.relation_kinds = {}             # model field name -> {"one", "many", "plain"}
        self.models_by_name = {}             # model key -> (base keys, {field: indexed}, {fk field: target key})
        self.model_files = {}                # model class name -> files that define a class of that name
        self.current_file = None             # the file the checks read now: model_for resolves names from its imports
        self._file_imports = {}
        self.models_by_reverse_name = {}     # related_name of a foreign key -> {models that declare it}
        self.write_overrides = {}            # model class name -> {"save", "delete"} it defines itself
        self.delete_signal_models = set()    # models with a pre_delete/post_delete receiver of their own
        self.managers = {}                   # manager class name -> (base names, loads: True, False, None)
        self.managers_by_model = {}          # model class name -> {attribute: manager class name} of its body
        self.scoped_managers = set()         # manager classes whose own get_queryset filters by an account
        self._user_model_names = None
        self._descendant_counts = None
        self.query_properties = {}           # property name of a model -> {PROPERTY_QUERY, PROPERTY_RELATION}
        self.property_models = {}            # property name -> {model key: kind, "" when it runs no query}
        self.plain_attributes = set()        # names a class that is not a model sets on self in __init__
        self.annotating_functions = {}       # function name -> names its querysets annotate (QUERY_IN_PROPERTY)
        self.model_methods = {}              # model class name -> names of its methods (properties included)
        self.has_default_pagination = False
        self.default_permission_classes = set()   # REST_FRAMEWORK DEFAULT_PERMISSION_CLASSES of the settings files
        self.object_permission_classes = set()    # permission classes of the project that define has_object_permission
        self.non_editable = {}                    # model class name -> fields declared with editable=False
        self.changed_lines_by_file = {}      # file -> lines the branch changed: a copy into two new places
        self.whole_project = False           # --base is a tree (the empty tree): every line counts as changed
        for file_path, entry in self.entries_by_file.items():
            for model in entry.get("models", []):
                files = self.model_files.setdefault(model[0], [])
                if file_path not in files:
                    files.append(file_path)
        for file_path, entry in self.entries_by_file.items():
            language = "python" if file_path.endswith(".py") else "script"
            for name, line_number, value in entry["constants"]:
                if is_meaningful_constant_value(value):
                    self.constants_by_value.setdefault((language, value_kind(value), value), []).append(
                        (name, file_path, line_number))
            self.add_code(file_path, language, entry)
            self.add_django_parts(file_path, entry)
        self.resolve_model_links()
        self.inherit_serializer_models()
        self.serializers_by_name = {name: [(file_path, line_number, self.without_model_methods(relations, file_path))
                                           for file_path, line_number, relations in items]
                                    for name, items in self.serializers_by_name.items()}

    def inherit_serializer_models(self):
        """Relations of a serializer whose Meta does not set model (class Meta(OrderPositionSerializer.Meta)) get
        the Meta.model of the nearest base serializer that sets it."""
        declared = {}
        for entry in self.entries_by_file.values():
            for name, model, bases in entry.get("serializer_models", []):
                declared.setdefault(name, (model, bases))
        def model_of(name, depth=0):
            model, bases = declared.get(name, ("", []))
            if model or depth > MAX_NESTED_SERIALIZER_DEPTH:
                return model
            return next((found for base in bases if base != name for found in [model_of(base, depth + 1)] if found), "")
        for name, items in self.serializers_by_name.items():
            for _, _, relations in items:
                missing = [relation for relation in relations if not relation.get("model")]
                inherited = model_of(name) if missing else ""
                for relation in missing if inherited else []:
                    relation["model"] = inherited

    def add_code(self, file_path, language, entry):
        """Queries and comparisons of the functions of one file."""
        for qualified_name, line_number, model, _fields, reads in entry.get("query_prints", []):
            self.query_prints.setdefault(model, []).append((qualified_name, file_path, line_number, reads))
        for qualified_name, line_number, predicate_print, sign in entry.get("predicate_prints", []):
            self.predicate_prints.setdefault(predicate_print, []).append((qualified_name, file_path, line_number, sign))

    def add_django_parts(self, file_path, entry):
        """Serializers, views, model fields and the pagination setting of one file."""
        self.user_filter_classes.update(entry.get("user_filter_classes", []))
        self.default_permission_classes.update(entry.get("default_permission_classes", []))
        self.object_permission_classes.update(entry.get("object_permission_classes", []))
        for model_name, names in entry.get("non_editable_fields", []):
            self.non_editable.setdefault(model_name, set()).update(names)
        for serializer_name, line_number, relations in entry.get("serializers", []):
            self.serializers_by_name.setdefault(serializer_name, []).append((file_path, line_number, relations))
        for view in entry.get("views", []):
            self.view_classes.setdefault(view["name"], (view.get("bases", []), view.get("get_queryset_loads", [])))
            self.view_access.setdefault(view["name"], (view.get("bases", []), view.get("access_facts", [])))
            if view["serializer"]:
                self.views_by_serializer.setdefault(view["serializer"], []).append((file_path, view))
        for name, bases, facts in entry.get("view_parts", []):
            self.view_parts.setdefault(name, (bases, facts))
        for field_name, kind in entry.get("model_fields", []):
            self.relation_kinds.setdefault(field_name, set()).add(kind)
        key = functools.partial(self.model_key, file_path=file_path)
        for model_name, base_names, fields, relations, field_classes in entry.get("models", []):
            self.models_by_name.setdefault(key(model_name), (base_names, fields, relations))
            self.model_field_classes.setdefault(key(model_name), field_classes)
        for model_name, growth_reason in entry.get("growing_models", []):
            self.growing_models.setdefault(key(model_name), growth_reason)
        for related_name, model_name in entry.get("reverse_relations", []):
            self.models_by_reverse_name.setdefault(related_name, set()).add(key(model_name))
        self.indexed_field_classes.update(entry.get("indexed_field_classes", []))
        for model_name, methods in entry.get("write_overrides", []):
            self.write_overrides.setdefault(key(model_name), set()).update(methods)
        self.delete_signal_models.update(key(model_name) for model_name in entry.get("delete_signal_models", []))
        for manager_name, base_names, loads in entry.get("managers", []):
            self.managers.setdefault(manager_name, (base_names, loads))
        self.scoped_managers.update(entry.get("scoped_managers", []))
        for model_name, attribute, manager_name in entry.get("model_managers", []):
            self.managers_by_model.setdefault(key(model_name), {}).setdefault(attribute, manager_name)
        for property_name, kind, model_name in entry.get("query_properties", []):
            if kind:
                self.query_properties.setdefault(property_name, set()).add(kind)
            self.property_models.setdefault(property_name, {})[key(model_name)] = kind
        self.plain_attributes.update(entry.get("plain_attributes", []))
        for function_name, names in entry.get("annotating_functions", []):
            self.annotating_functions.setdefault(function_name, set()).update(names)
        for model_name, method_names in entry.get("model_methods", []):
            self.model_methods.setdefault(key(model_name), set()).update(method_names)
        self.has_default_pagination = self.has_default_pagination or entry.get("default_pagination", False)

    def model_key(self, model_name, file_path):
        """Key of a model in the index: its name, or file::name when several files define a model of that name
        (Profile in accounts/models.py and in shop/models.py). A bare name of such a model is not in the index:
        a check that does not resolve it with model_for sees an unknown model and reports nothing."""
        return model_name if len(self.model_files.get(model_name, ())) < 2 else file_path + MODEL_KEY_MARK + model_name

    def model_keys(self, model_name):
        """Keys of all models of that name."""
        return [self.model_key(model_name, file_path) for file_path in self.model_files.get(model_name, ())]

    @functools.cached_property
    def default_reverse_names(self):
        """What Django calls the way back over a OneToOneField without related_name: user.profile for class Profile."""
        return {name.lower() for name in self.model_files}

    def model_for(self, model_name, file_path=None):
        """Key of the model a name in file_path (default: the file the checks read now) means: the one model of that
        name; of several, the one the file defines, imports (from app.models import Profile, from .models import
        Profile) or, without an import of the name, the one of its own app folder. None when unknown or ambiguous."""
        if MODEL_KEY_MARK in (model_name or ""):
            return model_name if model_name in self.models_by_name else None
        files = self.model_files.get(model_name, ())
        if len(files) < 2:
            return model_name if model_name in self.models_by_name else None
        file_path = file_path or self.current_file
        defining_file = self.defining_file(model_name, files, file_path) if file_path else None
        return self.model_key(model_name, defining_file) if defining_file else None

    def defining_file(self, model_name, files, file_path):
        if file_path in files:
            return file_path
        imports, star_modules = self.file_imports(file_path)
        if model_name in imports:
            modules = [imports[model_name]]
        elif star_modules:
            modules = star_modules
        else:   # no import of the name: a model of the same app folder (app/views.py uses app/models.py)
            folder = posixpath.dirname(file_path)
            matches = [item for item in files if model_app_folder(item) == "" or folder == model_app_folder(item)
                       or folder.startswith(model_app_folder(item) + "/")]
            return matches[0] if len(matches) == 1 else None
        matches = [item for item in files if any(module_defines(item, file_path, *module) for module in modules)]
        return matches[0] if len(matches) == 1 else None

    def file_imports(self, file_path):
        """({local name: (level, module)} of from-imports, [(level, module)] of star imports) of a file."""
        if file_path not in self._file_imports:
            names, star_modules = {}, []
            syntax_tree = parsed_repository_file(file_path) if os.path.isfile(file_path) else None
            for node in ast.walk(syntax_tree) if syntax_tree is not None else ():
                if isinstance(node, ast.ImportFrom):
                    for alias in node.names:
                        if alias.name == "*":
                            star_modules.append((node.level, node.module or ""))
                        else:
                            names[alias.asname or alias.name] = (node.level, node.module or "")
            self._file_imports[file_path] = (names, star_modules)
        return self._file_imports[file_path]

    def resolve_model_links(self):
        """Parent and foreign key target names of a model that several files define become the key of the model
        the file of the declaring model means; an unresolved one stays a bare name, which the index does not know."""
        def resolved(name, file_path, labelled_target=False):
            bare = name.removesuffix(NULLABLE_MARK)
            label, _, model_name = bare.rpartition(".") if labelled_target else ("", "", bare)
            bare, suffix = model_name or bare, name[len(bare):]
            files = self.model_files.get(bare, ())
            if len(files) < 2:
                return bare + suffix
            labelled = [item for item in files if posixpath.basename(model_app_folder(item)) == label] if label else []
            if len(labelled) == 1:   # ForeignKey("shop.Profile"): the model of the app shop
                return self.model_key(bare, labelled[0]) + suffix
            return (self.model_for(bare, file_path) or bare) + suffix
        done = set()
        for file_path, entry in self.entries_by_file.items():
            for model in entry.get("models", []):
                key = self.model_key(model[0], file_path)
                if key in done:
                    continue
                done.add(key)
                base_names, fields, relations = self.models_by_name[key]
                self.models_by_name[key] = ([resolved(name, file_path) for name in base_names], fields,
                                            {field: resolved(target, file_path, True) for field, target in relations.items()})

    def is_model_method(self, model_name, name):
        """The name is a method or property of the model (or a parent model the index knows) and no field of it:
        source='stats.total' reads a property, not a relation, whatever the body of the property does."""
        if model_name is None or model_name not in self.models_by_name:
            return False
        classes = [model_name] + sorted(self.model_ancestors(model_name))
        if any(name in self.models_by_name[item][1] or name in self.models_by_name[item][2] for item in classes):
            return False
        for declaring_model in self.models_by_reverse_name.get(name, ()):
            targets = self.models_by_name.get(declaring_model, ((), {}, {}))[2].values()
            if any(target.removesuffix(NULLABLE_MARK) in classes for target in targets):
                return False   # related_name of a foreign key to this model: a reverse relation
        return any(name in self.model_methods.get(item, ()) for item in classes)

    def without_model_methods(self, relations, file_path):
        """Relations of a serializer without those whose first part is a method of its Meta.model, a plain column of
        it (title_parts = PartsSerializer() over a JSONField) or Meta.depth over fields that hold no relation."""
        kept = []
        for relation in relations:
            model = self.model_for(relation["model"], file_path) if relation.get("model") else None
            if model and (self.is_model_method(model, relation["name"])
                          or self.is_plain_model_column(model, relation["name"])):
                continue
            if model and relation.get("fields") is not None and not any(
                    name in self.model_relations(model) or self.is_many_field(model, name)
                    for name in relation["fields"]):
                continue   # depth = 1, fields = ["id", "settings"]: no relation to follow
            kept.append(dict(relation, many=True) if self.is_read_by_manager(relation) else relation)
        return self.with_depth_expanded(kept, file_path)

    def is_read_by_manager(self, relation):
        """source="rows.count" over many rows: select_related fails there. stats.count of one related object is its field."""
        return relation.get("reads") in MANAGER_READS and (relation["name"].endswith("_set") or self.relation_kinds.get(relation["name"]) == {"many"})

    def with_depth_expanded(self, relations, file_path):
        """Meta.depth replaced by the relation fields of Meta.model it follows (fields and exclude of Meta applied,
        fields the serializer declares itself left out): ManyToMany fields read many rows, a foreign key one. A model
        the index does not know proves nothing: its depth is dropped."""
        expanded = []
        for relation in relations:
            if not relation["name"].startswith("depth="):
                expanded.append(relation)
                continue
            model = self.model_for(relation["model"], file_path) if relation.get("model") else None
            if not model:
                continue
            names = set(self.model_relations(model)) | {
                name for name in (self.model_field_index(model) or {}) if self.is_many_field(model, name)}
            if relation.get("fields") is not None:
                names &= set(relation["fields"])
            names -= set(relation.get("exclude") or ()) | set(relation.get("declared") or ())
            expanded += [{"name": name, "line": relation["line"], "many": self.is_many_field(model, name),
                          "model": relation["model"]} for name in sorted(names)]
        return expanded

    def is_plain_model_column(self, model, name):
        """A field of the model that is no relation: relation fields are indexed, this one is not."""
        fields = self.model_field_index(model) or {}
        return name in fields and fields[name] is not True and name not in self.model_relations(model)

    def is_many_field(self, model, name):
        fields = self.model_field_index(model) or {}
        return fields.get(name) is True and "many" in self.relation_kinds.get(name, ())

    def model_field_index(self, model_name, depth=0):
        """{field: indexed} of a model with the fields of its abstract parents, or None for an unknown model."""
        if model_name not in self.models_by_name or depth > MAX_MODEL_PARENT_DEPTH:
            return None
        base_names, fields = self.models_by_name[model_name][:2]
        merged = {}
        for base_name in base_names:
            merged.update(self.model_field_index(base_name, depth + 1) or {})
        merged.update(fields)
        merged.update((field, True) for field, field_class in self.model_field_classes.get(model_name, {}).items()
                      if field_class in self.indexed_field_classes)
        return merged

    def model_relations(self, model_name, depth=0):
        """{foreign key field: target model name} of a model with the ones of its abstract parents."""
        if model_name not in self.models_by_name or depth > MAX_MODEL_PARENT_DEPTH:
            return {}
        base_names, _, relations = self.models_by_name[model_name]
        merged = {}
        for base_name in base_names:
            merged.update(self.model_relations(base_name, depth + 1))
        merged.update({field: target.rstrip(NULLABLE_MARK) for field, target in relations.items()})
        return merged

    def nullable_relations(self, model_name):
        entry = self.models_by_name.get(model_name)
        return {field for field, target in (entry[2] if entry else {}).items() if target.endswith(NULLABLE_MARK)}

    def user_model_names(self):
        if self._user_model_names is None:
            self._user_model_names = set(USER_MODEL_REFERENCES) | {
                name for name, entry in self.models_by_name.items() if USER_MODEL_BASES.intersection(entry[0])}
        return self._user_model_names

    def owner_fields(self, model_name, with_audit=True):
        """Fields of a model that name the user it belongs to: a foreign key to the user model, or a field with an
        owner name (user, owner, author, ...). with_audit=False leaves out created_by of a base model that many
        models share (an audit field: who made the row, not whose it is)."""
        fields = self.model_field_index(model_name) or {}
        user_models = self.user_model_names()
        to_user = {field for field, target in self.model_relations(model_name).items() if target in user_models
                   and not NOT_OWNER_ROLE_PATTERN.search(field)}
        named = {field for field in to_user if field.startswith(OWNER_FIELD_NAMES)}
        owners = named if len(to_user) > 1 else to_user   # several links to users: only an owner name says who owns
        owners = owners | set(OWNER_FIELD_NAMES).intersection(fields)
        return sorted(owners if with_audit else owners - self.audit_fields(model_name))

    def is_owned(self, model_name, seen=None):
        """The model is a user, names its owner, or links to a model that is owned (a relation to a model of nobody,
        a range or a benefit of an offer, does not make the rows of anybody)."""
        seen = set() if seen is None else seen
        if model_name in seen:
            return False
        seen.add(model_name)
        if model_name in self.user_model_names() or self.owner_fields(model_name):
            return True
        return any(target not in self.models_by_name or self.is_owned(target, seen)
                   for target in self.model_relations(model_name).values() if target != SELF_REFERENCE)

    def non_editable_fields(self, model_name, depth=0):
        """editable=False fields of the model and of its abstract parents the index knows."""
        name = model_name.split(MODEL_KEY_MARK)[-1]
        found = set(self.non_editable.get(name, ()))
        if model_name in self.models_by_name and depth <= MAX_MODEL_PARENT_DEPTH:
            for base_name in self.models_by_name[model_name][0]:
                found |= self.non_editable_fields(base_name, depth + 1)
        return found

    def rows_belong_to_users(self, model_name, depth=0):
        """The rows of the model belong to users or tenants: it is the user model, has a foreign key to the user
        model (not a role: assigned_to, reviewer), a foreign key to a tenant (organization, team, workspace), or a
        required foreign key to a model whose rows belong to users (a Comment of a user's Post). A field named user
        that is not a foreign key (a CharField of an ansible login) is not a link to a user."""
        if model_name in self.user_model_names():
            return True
        if model_name not in self.models_by_name or depth > MAX_MODEL_PARENT_DEPTH:
            return False
        nullable = self.nullable_relations(model_name)
        for field, target in self.model_relations(model_name).items():
            if NOT_OWNER_ROLE_PATTERN.search(field) or target == SELF_REFERENCE:
                continue
            if target in self.user_model_names():
                return True
            if (TENANT_PATTERN.search(field) or TENANT_PATTERN.search(target)) and self.tenant_has_members(target):
                return True
            if field not in nullable and target != model_name and self.rows_belong_to_users(target, depth + 1):
                return True
        return False

    def tenant_has_members(self, model_name):
        """Users can belong to the tenant model: it links to the user model (a foreign key or a ManyToMany field), or
        another model links both (Membership: user + organization). An organization of a public reference catalogue
        that no user belongs to scopes nothing; a model the index does not know counts as a tenant."""
        model = self.model_for(model_name) or model_name
        if model not in self.models_by_name:
            return True
        users = self.user_model_names()
        family = {model} | self.model_ancestors(model)
        if any(target in users for target in self.model_relations(model).values()):
            return True
        if any("ManyToMany" in field_class for name in family
               for field_class in self.model_field_classes.get(name, {}).values()):
            return True
        for _, _, relations in self.models_by_name.values():
            targets = {target.rstrip(NULLABLE_MARK) for target in relations.values()}
            if targets & users and targets & family:
                return True   # Membership(user, organization), a Profile with user and organization
        # the user model itself names the tenant: User.organization (also a custom user model of the project)
        return any({target.rstrip(NULLABLE_MARK) for target in self.models_by_name[name][2].values()} & family
                   for name in users if name in self.models_by_name)

    def inherited_access_facts(self, view):
        """Access facts of a view with those of its base view classes the index knows, and "lists" when a base
        (DRF or of the project) lists rows: ListModelMixin, ModelViewSet, ListAPIView."""
        facts, pending, seen = set(view.get("access_facts", [])), list(view.get("bases", [])), {view["name"]}
        while pending:
            name = pending.pop(0)
            if LISTING_BASE_PATTERN.search(name):
                facts.add("lists")
            if name in seen or name not in self.view_access and name not in self.view_parts:
                continue
            seen.add(name)
            bases, base_facts = self.view_access[name] if name in self.view_access else self.view_parts[name]
            facts.update(fact for fact in base_facts if fact != "no_rows")   # a subclass may list what its base does not
            pending += bases
        return facts

    def owned_parent_fields(self, model_name, with_audit=True):
        """{foreign key field: parent model} of relations to models that belong to users."""
        return {field: target for field, target in self.model_relations(model_name).items()
                if target in self.models_by_name and self.owner_fields(target, with_audit)
                and not USER_PROFILE_MODEL_PATTERN.search(target) and not NOT_OWNER_ROLE_PATTERN.search(field)}

    def model_ancestors(self, model_name, depth=0):
        if model_name not in self.models_by_name or depth > MAX_MODEL_PARENT_DEPTH:
            return set()
        ancestors = set()
        for base_name in self.models_by_name[model_name][0]:
            if base_name in self.models_by_name:
                ancestors |= {base_name} | self.model_ancestors(base_name, depth + 1)
        return ancestors

    def audit_fields(self, model_name):
        """AUDIT_OWNER_FIELDS of the model declared in a parent model that at least AUDIT_BASE_MINIMUM_MODELS
        models inherit (BaseModel with created_by in every model of plane): ownership goes by project or
        workspace there, not by the user who created the row."""
        if self._descendant_counts is None:
            self._descendant_counts = collections.Counter(
                ancestor for name in self.models_by_name for ancestor in self.model_ancestors(name))
        audit = set()
        for ancestor in self.model_ancestors(model_name):
            _, fields, relations = self.models_by_name[ancestor]
            if self._descendant_counts[ancestor] >= AUDIT_BASE_MINIMUM_MODELS:
                audit |= AUDIT_OWNER_FIELDS.intersection(set(dict(fields)) | set(dict(relations)))
        entry = self.models_by_name.get(model_name)
        own_fields = set(dict(entry[1])) | set(dict(entry[2])) if entry else set()
        return audit - own_fields

    def shared_base_soft_delete_fields(self, model_name):
        """SOFT_DELETE_FIELDS (deleted_at) the model inherits from a parent model that at least
        AUDIT_BASE_MINIMUM_MODELS models inherit (SoftDeleteModel of every model of the project): the delete endpoint
        of the project sets it; a client that sends it only hides its own row, it reaches no other account."""
        self.audit_fields(model_name)   # fills the descendant counts
        found = set()
        for ancestor in self.model_ancestors(model_name):
            _, fields, relations = self.models_by_name[ancestor]
            if self._descendant_counts[ancestor] >= AUDIT_BASE_MINIMUM_MODELS:
                found |= SOFT_DELETE_FIELDS.intersection(set(dict(fields)) | set(dict(relations)))
        entry = self.models_by_name.get(model_name)
        own_fields = set(dict(entry[1])) | set(dict(entry[2])) if entry else set()
        return found - own_fields

    def constants_with_value(self, language, value, except_file=None, except_line=None):
        return [item for item in self.constants_by_value.get((language, value_kind(value), value), [])
                if not (item[1] == except_file and item[2] == except_line)]


def model_app_folder(file_path):
    """Folder of the app of a models file: app for app/models.py and app/models/profile.py."""
    folder = posixpath.dirname(file_path)
    return posixpath.dirname(folder) if posixpath.basename(folder) == "models" else folder


def module_defines(model_file, importing_file, level, module):
    """from <module> import X (level dots before it) in importing_file reaches model_file: the module itself or a
    file of that package (from app.models import X with app/models/x.py)."""
    model_module = model_file[:-3].removesuffix("/__init__")
    module_path = module.replace(".", "/")
    if level:
        folder = posixpath.dirname(importing_file)
        for _ in range(level - 1):
            folder = posixpath.dirname(folder)
        target = posixpath.join(folder, module_path) if module_path else folder
        return model_module == target or model_module.startswith(target + "/") if target else True
    if not module_path:
        return False
    return model_module == module_path or model_module.endswith("/" + module_path) \
        or model_module.startswith(module_path + "/") or "/" + module_path + "/" in model_module


def is_meaningful_constant_value(value):
    if isinstance(value, str):
        return len(value) >= MINIMUM_CONSTANT_TEXT_LENGTH
    return value not in (0, 1, -1, 2)


def index_cache_path():
    git_path = run_git(["rev-parse", "--git-path", "raccode-index.json"])
    return git_path.strip() if git_path else None


KEPT_READ_AGAIN = 5   # so many files the check after an edit reads each time before it writes the whole cache anew


def load_index_entries(code_files, maximum_read=None, save_seconds=None):
    """Index entries for all files; unchanged files come from the cache, the rest are read again. maximum_read: None
    instead of entries when more files than that are to be read (the check after an edit has no time for it).
    save_seconds: the cache is also written each time so many seconds were spent on reading (a build that may be killed)."""
    cache_path = index_cache_path()
    cache_key = [INDEX_FORMAT_VERSION, sys.version_info[0], sys.version_info[1],
                 source_hash("index")]   # an index written by another version of the checks is never read
    cached_files = read_index_cache(cache_path, cache_key)
    entries_by_file, new_cache_files, read = {}, {}, 0
    cache_changed, saved_at = set(cached_files) != set(code_files), time.monotonic()
    for file_path in code_files:
        try:
            file_status = os.stat(file_path)
        except OSError:
            continue
        stamp = [file_status.st_size, file_status.st_mtime_ns]
        cached = cached_files.get(file_path)
        if cached and cached.get("stamp") == stamp:
            entry = cached["entry"]
        else:
            read += 1
            if maximum_read is not None and read > maximum_read:
                return None
            entry = index_entry_of(file_path)
            if entry is None:
                files_without_room.add(file_path)
                entries_by_file[file_path] = index_python_source("", file_path) if file_path.endswith(".py") else index_script_source("")
                continue   # not kept: next time there may be more memory
            cache_changed = True
        entries_by_file[file_path] = entry
        new_cache_files[file_path] = {"stamp": stamp, "entry": entry}
        if save_seconds is not None and read and time.monotonic() - saved_at > save_seconds:
            write_index_cache(cache_path, cache_key, {**cached_files, **new_cache_files})
            saved_at = time.monotonic()
    if cache_changed and (maximum_read is None or read >= KEPT_READ_AGAIN):
        write_index_cache(cache_path, cache_key, new_cache_files)
    return entries_by_file


def index_entry_of(file_path):
    """None: not enough memory for this file."""
    try:
        source_text = read_text(file_path)
        return index_python_source(source_text, file_path) if file_path.endswith(".py") else index_script_source(source_text)
    except MemoryError:
        return None


def read_index_cache(cache_path, cache_key):
    """File -> its stamp and entry; {} without a cache of this version."""
    if cache_path and os.path.isfile(cache_path):
        try:
            with open(cache_path, encoding="utf-8") as cache_file:
                cache = json.load(cache_file)
            if isinstance(cache, dict) and cache.get("key") == cache_key and isinstance(cache.get("files"), dict):
                return cache["files"]
        except (OSError, ValueError):
            pass
    return {}


def write_index_cache(cache_path, cache_key, files):
    """Written next to the cache and renamed: a killed process leaves the old one. On Windows the rename fails while
    another process reads the old one: it stays then."""
    if not cache_path:
        return
    temporary_path = "{}.{}.tmp".format(cache_path, os.getpid())
    try:
        with open(temporary_path, "w", encoding="utf-8") as cache_file:
            json.dump({"key": cache_key, "files": files}, cache_file, separators=(",", ":"))
        os.replace(temporary_path, cache_path)
    except OSError:
        try:
            os.remove(temporary_path)
        except OSError:
            pass


SERVED_SETTINGS_PATTERN = re.compile(
    r"(^|/)settings(_\w+)?\.py$|(^|/)settings/(__init__|base|common|prod|production|defaults?)\.py$")
TEST_SETTINGS_FILE_PATTERN = re.compile(r"(^|/)(tests?|ci)/|test|(^|/)ci\.py$|conftest")

OWNER_FIELD_NAMES = ("user", "owner", "author", "created_by", "account")
AUDIT_OWNER_FIELDS = {"created_by"}   # an owner only when the model declares it itself
AUDIT_BASE_MINIMUM_MODELS = 5
SOFT_DELETE_FIELDS = {"deleted_at", "is_deleted"}   # the soft delete mark of a shared base model
USER_MODEL_REFERENCES = ("User", "AUTH_USER_MODEL", "get_user_model", "AbstractUser")
USER_MODEL_BASES = {"AbstractUser", "AbstractBaseUser"}
NULLABLE_MARK = "?"
TENANT_PATTERN = re.compile(r"(?i)^(organi[sz]ation|org|tenant|team|workspace|company)$|Organi[sz]ation$|Tenant$")
USER_PROFILE_MODEL_PATTERN = re.compile(r"(User|Profile|Member|Employee|Staff|Person|Account)$")
NOT_OWNER_ROLE_PATTERN = re.compile(r"initiator|responsible|assign|manager|operator|moderator|reviewer|approver|"
                                    r"updated_by|modified_by|deleted_by|closed_by|blocked|blacklist|editor|curator|"
                                    r"^last_|referr|invited_by|inviter|support|admin|staff")

# a tree library base keeps its own columns per row: treebeard's delete() moves the paths of the other nodes, mptt's
# save() and delete() rebuild lft/rght; queryset.update()/delete() and bulk_update leave the tree broken
TREE_MODEL_WRITES = {"MP_Node": ("delete",), "NS_Node": ("delete",), "AL_Node": ("delete",),
                     "MPTTModel": ("save", "delete")}
DELETE_SIGNALS = {"pre_delete", "post_delete"}


def delete_receiver_senders(syntax_tree):
    """Models with a @receiver(post_delete, sender=Model) in the file: deleting a row runs that code (removes the
    file of an image), the model's own delete step."""
    senders = set()
    for node in ast.walk(syntax_tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            if not (isinstance(decorator, ast.Call) and called_name(decorator) == "receiver" and decorator.args):
                continue
            signals = decorator.args[0].elts if isinstance(decorator.args[0], (ast.List, ast.Tuple)) else decorator.args[:1]
            sender = keyword_value(decorator, "sender")
            if any(attribute_chain(signal)[-1:] and attribute_chain(signal)[-1] in DELETE_SIGNALS for signal in signals) \
                    and isinstance(sender, (ast.Name, ast.Attribute)):
                senders.add(attribute_chain(sender)[-1])
    return sorted(senders)


PARSED_FILES_KEPT = 256   # trees of the last files: callers of one function are read again and again; all trees of
                          # a big project (nova, 4843 files) were 250 MB of the memory


PARSED_TEXT_KEPT = 6_000_000   # characters of their texts, less in a giant project: keep_parsed_text(). With what the checks note at the nodes a character takes 140 bytes
_parsed_files, _parsed_text, _parsed_share = collections.OrderedDict(), [0], [1]   # path -> (tree, length of the text), the last asked at the end
_parsed_lock = threading.Lock()
_file_notes = {}   # (folder, path) -> {question: short answer} read from its tree: they stay when the tree goes


@holds_a_lock
def parsed_repository_file(file_path):
    """The parsed file, None for a file that is not Python or does not parse. The checks only read the tree."""
    if not file_path.endswith(".py"):
        return None
    with _parsed_lock:
        if file_path in _parsed_files:
            _parsed_files.move_to_end(file_path)
            return _parsed_files[file_path][0]
    text = read_text(file_path)
    tree = read_in_room(file_path, lambda: parse_python(text))
    with _parsed_lock:
        if file_path in _parsed_files:   # another thread was faster: all of them get one tree
            return _parsed_files[file_path][0]
        _parsed_files[file_path] = tree, len(text)
        _parsed_text[0] += len(text)
        while len(_parsed_files) > 1 and (len(_parsed_files) > PARSED_FILES_KEPT or _parsed_text[0] > PARSED_TEXT_KEPT * _parsed_share[0]):
            _parsed_text[0] -= _parsed_files.popitem(last=False)[1][1]
    return tree


def keep_parsed_text(share):
    """share: what part of PARSED_TEXT_KEPT, 1 for a project of the usual size."""
    _parsed_share[0] = share


def notes_of_file(file_path):
    return _file_notes.setdefault((os.getcwd(), file_path), {})


def forget_notes():
    """A new run: the files may have changed since the last one."""
    _file_notes.clear()


@holds_a_lock
def forget_parsed_files():
    with _parsed_lock:
        _parsed_files.clear()
        _file_notes.clear()
        _parsed_text[0] = 0


parsed_repository_file.cache_clear = forget_parsed_files   # as functools.lru_cache has it
