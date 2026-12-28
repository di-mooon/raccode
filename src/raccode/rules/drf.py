"""DRF views and serializers."""
import functools
import os
import re

from raccode.core import BLOCKING, CHECK, is_test_file, read_text, run_process, sub_rule_of
from raccode.syntax import (
    ast, attribute_chain, build_parent_map, called_name, class_base_names, is_literal_text, is_true_constant,
    keyword_value, own_nodes,
)
from raccode.shapes import (
    QUERYSET_RETURNING_METHODS, QUERY_MANAGERS, query_chain_model, queryset_variables_of,
)
from raccode.index import (
    COMMON_VIEW_CALLS, MODEL_KEY_MARK, MAX_MODEL_PARENT_DEPTH, MAX_NESTED_SERIALIZER_DEPTH, PREFETCH_METHODS,
    RELATED_FIELDS_WITHOUT_QUERY, SERVED_SETTINGS_PATTERN, TEST_SETTINGS_FILE_PATTERN, parsed_repository_file,
    prefetched_relation_names, prefetched_relation_paths,
)
from raccode.facts import (
    imported_from, imported_module_files, model_managers, name_uses, nearest_definitions, user_owner_fields,
)
from raccode.endpoints import repository_class_nodes
from raccode.rules.loops import FACT, PROVEN, is_small_slice
from raccode.rules.long_lists import is_form_off, long_answer
from raccode.rules.query_certain import SHORT_LIST
from raccode.rules.query_proofs import (
    as_a_list, is_plain_rows, open_step_of_relation, open_step_of_rows, proof_of_list, with_relations_of_methods, without_loaded_paths, without_loaded_relations,
)
from raccode.loads import (
    access_class_loads, goes_through_access_class, helper_loaded_paths, serializer_subclasses, serves_one_row,
    view_class_node, view_loaded_names,
)


def relations_not_prefetched(relations, prefetched_names):
    if "?" in prefetched_names:
        return []
    return [relation for relation in relations if relation["name"] not in prefetched_names
            and not ("*" in prefetched_names and not relation["many"])]


# rest_framework_guardian ObjectPermissionsFilter, paperless PermittedObjectsFilter: rows the user may see
PERMISSION_FILTER_PATTERN = re.compile(r"Permi|Owner|Visible|Access")
ROLE_PERMISSION_PATTERN = re.compile(r"Role|ModelPermission")   # DjangoModelPermissions, RolePermission: by table


def describe_relations(relations):
    descriptions = []
    for relation in relations:
        description = relation["name"] + (" (many)" if relation["many"] else "")
        if description not in descriptions:
            descriptions.append(description)
    return ", ".join(descriptions)


def suggest_prefetch(relations):
    single = sorted({relation["name"] for relation in relations if not relation["many"] and "=" not in relation["name"]})
    many = sorted({relation["name"] for relation in relations if relation["many"] and "=" not in relation["name"]})
    parts = []
    if single:
        parts.append(".select_related({})".format(", ".join(repr(name) for name in single)))
    if many:
        parts.append(".prefetch_related({})".format(", ".join(repr(name) for name in many)))
    return "".join(parts) or ".select_related(...)/.prefetch_related(...) for the relations Meta.depth reads"


def rows_method(view, view_file):
    """The get_queryset that gives the rows although the view names a queryset: "get_queryset", "BaseView.get_queryset". "" when
    there is none or it starts from that queryset (super().get_queryset(), self.queryset)."""
    pending, seen = [view_class_node(view, view_file)], set()
    while pending and len(seen) < MAX_NESTED_SERIALIZER_DEPTH * 4:
        node = pending.pop(0)
        if node is None or id(node) in seen:
            continue
        seen.add(id(node))
        method = next((item for item in node.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == "get_queryset"), None)
        if method is not None:
            chains = [attribute_chain(item) for item in ast.walk(method) if isinstance(item, (ast.Attribute, ast.Call))]
            starts_from_it = any(chain[:1] == ["super"] or chain[-1:] == ["get_queryset"] or chain[:2] == ["self", "queryset"] for chain in chains)
            return "" if starts_from_it else "get_queryset" if node.name == view["name"] else node.name + ".get_queryset"
        for base_name in class_base_names(node):
            if base_name and base_name != node.name:
                pending.extend(repository_class_nodes(base_name))
    return ""


def advice_for_view(view, view_file, relations):
    """Where the relations are to be loaded: a queryset that get_queryset replaces changes nothing."""
    loaded, method = suggest_prefetch(relations), rows_method(view, view_file)
    if method or not view.get("manager"):
        return "add {} to the queryset in {}".format(loaded.lstrip("."), method or "get_queryset")
    return "queryset = {}{}".format(view["manager"], loaded)


VIEW_SIDE_PATTERN = re.compile(r"(?:new )?(\w+) uses (\w+), which reads (.+?); the queryset does not load them: ")
SERIALIZER_SIDE_PATTERN = re.compile(r"(\w+) (?:now )?reads (.+?); (\w+) \((.+?):\d+\) does not load it in its queryset: ")
LOOK_TOO_PATTERN = re.compile(r" Not proven, look too: (.+?)\.")


def tell_each_view_once(findings, repository_index):
    """A changed serializer and its changed view are checked each with its own file and tell of the same missing relations. The one
    that names more or proves more stays. Of two equal ones: that of the view, where the relation is to be loaded; that of the serializer
    when its own field reads the relation (source="rows.count") and a method gives the rows: the field may be changed instead."""
    def names_in(text, finding):
        """(the relations the finding tells of, those with the ones it only asks to look at)"""
        told = {name.replace(" (many)", "") for name in text.split(", ")}
        also = LOOK_TOO_PATTERN.search(finding[4])
        return told, told | set(also[1].split(", ") if also else ())

    def is_covered(names, by_names):
        return all(mine <= others for mine, others in zip(names, by_names))

    def is_hint(finding):
        return finding.sub_rule.endswith(("-hint", "unproven"))

    def is_nested(serializer_name, names):
        return any(relation.get("serializer") and relation["name"] in names
                   for _, _, relations in repository_index.serializers_by_name.get(serializer_name, []) for relation in relations)

    views = {}
    for finding in findings.findings:
        said = VIEW_SIDE_PATTERN.match(finding[4]) if finding[3] == "DRF_N_PLUS_ONE" else None
        if said:
            views.setdefault((finding[1], *said.groups()[:2]), []).append((names_in(said[3], finding), finding))
    repeated = set()
    for finding in findings.findings if views else ():
        said = SERIALIZER_SIDE_PATTERN.match(finding[4]) if finding[3] == "DRF_N_PLUS_ONE" else None
        for relations, other in views.get((said[4], said[3], said[1]), ()) if said else ():
            own = names_in(said[2], finding)
            view_can_go = is_covered(relations, own) and is_hint(other) >= is_hint(finding)
            serializer_can_go = is_covered(own, relations) and is_hint(finding) >= is_hint(other)
            is_line_to_change = other[5].startswith("queryset = ")
            if serializer_can_go and (not view_can_go or is_line_to_change or is_nested(said[1], {name.split("__")[0] for name in own[0]})):
                repeated.add(id(finding))
            elif view_can_go:
                repeated.add(id(other))
    findings.findings = [finding for finding in findings.findings if id(finding) not in repeated]


def query_cost(view, form):
    """Severity, words and form for relations a view does not load: a list makes one query per row."""
    if view["is_list_view"]:
        return BLOCKING, "one query per row", form
    if view.get("gives_rows"):
        return CHECK, "one query per row", form
    return CHECK, "one more query for each relation", "unproven"


def split_by_proof(relations, form, view, view_file, serializer_name, repository_index, serializer_file=None):
    """(the relations to name, the form of the finding, what stays open as a text): the proven relations alone when there are any."""
    open_steps = {item["name"]: open_step_of_relation(view["name"], view_file, view["first_line"], serializer_name, item["name"], repository_index, serializer_file)
                  for item in relations}
    proven = [item for item in relations if not open_steps[item["name"]]]
    if proven:
        return proven, form, also_to_check([item["name"] for item in relations if open_steps[item["name"]]])
    return relations, "unproven" if set(open_steps.values()) == {SHORT_LIST} else form if form == "unproven" else form + "-hint", " Not proven: {}.".format("; ".join(dict.fromkeys(open_steps.values())))


def also_to_check(names):
    return " Not proven, look too: {}.".format(", ".join(names)) if names else ""


def parent_cached_relations(view, view_file, repository_index):
    """Foreign keys every row of the view already holds: get_queryset returns rows of a parent's reverse manager
    (self.request.organizer.devices.order_by('pk'), order.refunds.all()); Django puts that parent object into each
    row (device.organizer), no query. Every return of get_queryset must go through the same parent name."""
    class_node = view_class_node(view, view_file) if view["has_get_queryset"] else None
    function_node = next((statement for statement in class_node.body if isinstance(
        statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and statement.name == "get_queryset"), None) \
        if class_node is not None else None
    if function_node is None:
        return set()
    assigned = {}
    for node in ast.walk(function_node):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            assigned.setdefault(node.targets[0].id, []).append(node.value)

    def parents_of(expression, depth=0):
        chain = attribute_chain(expression)
        found = {chain[index - 1] for index in range(2, len(chain))
                 if chain[index] in repository_index.models_by_reverse_name or chain[index].endswith("_set")}
        if chain and chain[0] in assigned and depth < MAX_NESTED_SERIALIZER_DEPTH:
            inherited = [parents_of(value, depth + 1) for value in assigned[chain[0]]]
            found |= set.intersection(*inherited)
        return found

    returns = [node.value for node in ast.walk(function_node) if isinstance(node, ast.Return) and node.value is not None]
    if not returns:
        return set()
    return set.intersection(*(parents_of(value) for value in returns)) - {"self", "request"}


ROW_SETTING_VIEW_METHODS = ("get_queryset", "get_object", "list", "retrieve")


def view_set_row_attributes(view, view_file):
    """Names the view (or a base view of the project) sets on its rows in Python: for order in qs: order.total =
    compute(order) in get_queryset, obj.items = ... in get_object. The serializer reads that value from the row; it
    is no relation of the model, nothing for select_related to load."""
    class_node = view_class_node(view, view_file)
    names, pending, seen = set(), [class_node] if class_node is not None else [], set()
    while pending and len(seen) < MAX_NESTED_SERIALIZER_DEPTH * 4:
        node = pending.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        for method in node.body:
            if not (isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and method.name in ROW_SETTING_VIEW_METHODS):
                continue
            for item in ast.walk(method):
                if isinstance(item, ast.Assign):
                    names.update(target.attr for target in item.targets if isinstance(target, ast.Attribute)
                                 and isinstance(target.value, ast.Name) and target.value.id not in ("self", "cls"))
        for base_name in class_base_names(node):
            if base_name and base_name != node.name:
                pending.extend(repository_class_nodes(base_name))
    return names


def relations_model(relations):
    return next((relation["model"] for relation in relations if relation.get("model")), "")


def serves_rows_of_another_model(view, relations, file_path, repository_index):
    """queryset = Project.objects..., and the serializer prints the commits of the one project: the queryset of the view finds the
    parent, the rows come from its relation, which the place that calls the serializer answers for."""
    own = repository_index.model_for(view.get("queryset_model") or "", file_path)
    printed = relations_model(relations)
    if not own or not printed or own == printed or own.split(MODEL_KEY_MARK)[0] == printed.split(MODEL_KEY_MARK)[0]:
        return False
    fields = set(repository_index.model_field_index(own) or ()) | set(repository_index.model_relations(own))
    return not any(relation["name"].split("__")[0].split(".")[0] in fields for relation in relations if relation.get("name"))


def lists_rows_of_users(view, file_path, repository_index):
    """QUERYSET_NOT_FILTERED: the class-level queryset of the view is served as it is and its rows belong to users
    or tenants. Nothing in the view or its base views limits it: no get_queryset, filter_queryset or list, no
    admin-only permission, no filter backend that filters by the user, and the view reads its rows."""
    model = repository_index.model_for(view.get("queryset_model", ""), file_path) or view.get("queryset_model", "")
    if not model or not repository_index.rows_belong_to_users(model):
        return False
    facts = repository_index.inherited_access_facts(view)
    if {"scoped", "admin"} & facts or "no_rows" in view.get("access_facts", []):
        return False
    if "object_checked" in facts and "lists" not in facts:
        return False   # retrieve and destroy only, through get_object that checks the object: nothing is listed
    permissions = {fact[len("permission:"):] for fact in facts if fact.startswith("permission:")} \
        or repository_index.default_permission_classes
    if "lists" not in facts and permissions & repository_index.object_permission_classes:
        return False   # a detail view: get_object() runs has_object_permission of the project's permission class
    if any(ROLE_PERMISSION_PATTERN.search(name) for name in repository_index.default_permission_classes) \
            and not user_owner_fields(repository_index, model, with_audit=False):
        return False   # rows of a company or order shared by role (RolePermission by default), no user owns one
    return not any(fact.startswith("filter:") and (fact[len("filter:"):] in repository_index.user_filter_classes
                                                   or PERMISSION_FILTER_PATTERN.search(fact))
                   for fact in facts)


PAGINATOR_BASE_PATTERN = re.compile(r"Paginat")   # plane BaseViewSet(..., BasePaginator): it pages in list()
SINGLETON_MODEL_PATTERN = re.compile(r"Singleton|^Solo|SoloModel")   # one row of settings
NOT_DRF_VIEW_MODULES = ("wagtail",)   # wagtail.admin.viewsets.model.ModelViewSet: admin views, not DRF


def routed_actions(class_name):
    """The actions of every route of a viewset: View.as_view({"get": "retrieve"}) or {"get": View.retrieve.__name__};
    None when a use routes all of them (router.register(View), a plain as_view()) or a subclass may route more."""
    actions, routed = set(), False
    for file_path in {use[0] for use in name_uses(class_name) if not is_test_file(use[0])}:   # tests build their own
        syntax_tree = parsed_repository_file(file_path)
        if syntax_tree is None:
            return None
        parents = build_parent_map(syntax_tree)
        for node in ast.walk(syntax_tree):
            if isinstance(node, ast.ClassDef) and class_name in class_base_names(node):
                return None
            if not (isinstance(node, ast.Name) and node.id == class_name and isinstance(node.ctx, ast.Load)):
                continue
            attribute = parents.get(node)
            if isinstance(attribute, ast.Attribute) and attribute.attr != "as_view":
                continue   # View.retrieve.__name__ inside a mapping, View.queryset: not a route
            call = parents.get(attribute)
            if isinstance(parents.get(node), (ast.ImportFrom, ast.alias)) or isinstance(parents.get(node), ast.ClassDef):
                continue
            if not (isinstance(attribute, ast.Attribute) and isinstance(call, ast.Call) and call.args
                    and isinstance(call.args[0], ast.Dict)):
                return None
            for action in call.args[0].values:
                chain = attribute_chain(action)
                if is_literal_text(action):
                    actions.add(action.value)
                elif chain[-1:] == ["__name__"] and len(chain) >= 2:
                    actions.add(chain[-2])
                else:
                    return None
            routed = True
    return actions if routed else None


def is_unpaginated_list_exempt(view, file_path, repository_index):
    """UNPAGINATED_LIST is not for: a view whose bases page themselves (BasePaginator), a Wagtail admin viewset,
    a view of a singleton settings model, a viewset no route lists (as_view without "list"), a list() that serves
    a fixed list read from files instead of rows."""
    bases, pending, seen = [], list(view.get("bases", [])), set()
    while pending:
        name = pending.pop(0)
        if name in seen:
            continue
        seen.add(name)
        bases.append(name)
        pending += repository_index.view_access.get(name, ([], set()))[0]
    if any(PAGINATOR_BASE_PATTERN.search(name) for name in bases):
        return True
    syntax_tree = parsed_repository_file(file_path)
    origins = imported_from(syntax_tree) if syntax_tree is not None else {}
    if any(origins.get(name, ("", ""))[0].split(".")[0] in NOT_DRF_VIEW_MODULES for name in view.get("bases", [])):
        return True
    model = repository_index.model_for(view.get("model", ""), file_path) or view.get("model", "")
    if model and any(SINGLETON_MODEL_PATTERN.search(name)
                     for name in {model} | repository_index.model_ancestors(model)):
        return True
    if project_sets_default_pagination():
        return True
    class_node = view_class_node(view, file_path)
    if class_node is None:
        return False
    if switches_pagination_off(class_node):
        return True   # pagination_class = None, pagination_disabled = True: the list is whole on purpose
    if class_node.name.endswith("Mixin") or (not view["queryset_line"] and serializer_subclasses(class_node.name)):
        return True   # a base view without a queryset of its own: each subclass that lists rows sets its paging
    if (not view["queryset_line"] or view.get("queryset_empty")) and not view["has_get_queryset"]:
        own_list = next((item for item in class_node.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                         and item.name == "list"), None)
        if own_list is not None and not any(
                isinstance(node, ast.Attribute) and (node.attr in ("objects", "get_queryset", "filter_queryset",
                                                                   "queryset", "paginate_queryset"))
                for node in ast.walk(own_list)):
            return True   # Response(self.templates_and_groups), sum of other views' lists: no table of its own
    if lists_only_when_filtered(class_node):
        return True
    actions = routed_actions(class_node.name)
    return actions is not None and "list" not in actions


@functools.lru_cache(maxsize=None)
def project_sets_default_pagination():
    """Some Python file of the project, also one the review skips (a settings.py headed "DO NOT EDIT"), names
    DEFAULT_PAGINATION_CLASS: REST_FRAMEWORK pages every list by default."""
    exit_code, output, _ = run_process(["git", "grep", "-n", "-I", "-E",
                                        r"DEFAULT_PAGINATION_CLASS['\"]?\s*[]:=]", "--", "*.py"])
    if exit_code != 0:
        return False
    loaded = production_settings_files()
    for line in output.splitlines():
        file_path, _, rest = line.partition(":")
        text = rest.partition(":")[2]
        if file_path not in loaded or text.lstrip().startswith("#") or re.search(
                r"DEFAULT_PAGINATION_CLASS['\"]?\s*[]:=]\s*(=\s*)?None\b", text):
            continue
        return True
    return False


@functools.lru_cache(maxsize=None)
def production_settings_files():
    """Settings files the project loads when it serves: settings.py, settings/base|common|prod|production|__init__.py,
    and the module DJANGO_SETTINGS_MODULE names in manage.py, wsgi.py or asgi.py; test and CI settings left out."""
    exit_code, output, _ = run_process(["git", "ls-files", "--", "*.py"])
    files = output.splitlines() if exit_code == 0 else []
    named = set()
    for file_path in files:
        if file_path.rsplit("/", 1)[-1] in ("manage.py", "wsgi.py", "asgi.py"):
            for module in re.findall(r"DJANGO_SETTINGS_MODULE['\"]\s*,\s*['\"]([\w.]+)['\"]", read_text(file_path) or ""):
                named.add(module.replace(".", "/") + ".py")
                named.add(module.replace(".", "/") + "/__init__.py")
    served = {path for path in files if not TEST_SETTINGS_FILE_PATTERN.search(path) and (
        SERVED_SETTINGS_PATTERN.search(path) or any(path == item or path.endswith("/" + item) for item in named))}
    # what a served settings module imports is served too: settings/__init__.py does from .libs import *
    known, pending = set(files), list(served)
    while pending:
        path = pending.pop()
        syntax_tree = parsed_repository_file(path)
        folder = os.path.dirname(path)
        # include("settings.dist.py") of django-split-settings: a file of the same folder named in a literal
        included = [os.path.join(folder, item.value)[:-len(".py")] for item in ast.walk(syntax_tree)
                    if is_literal_text(item) and item.value.endswith(".py")] if syntax_tree is not None else []
        for stem in list(imported_module_files(syntax_tree, path) if syntax_tree is not None else ()) + included:
            for candidate in (stem + ".py", stem + "/__init__.py"):
                matches = [item for item in known if item == candidate or item.endswith("/" + candidate)]
                for item in matches:
                    if item not in served and not TEST_SETTINGS_FILE_PATTERN.search(item):
                        served.add(item)
                        pending.append(item)
    return frozenset(served)


def switches_pagination_off(class_node):
    """A class-level paging attribute set to a constant: pagination_class = None, pagination_disabled = True."""
    return any(isinstance(statement, ast.Assign) and isinstance(statement.value, ast.Constant)
               and statement.value.value in (None, True, False) and any(
                   isinstance(target, ast.Name) and "paginat" in target.id.lower() for target in statement.targets)
               for statement in class_node.body)


def lists_only_when_filtered(class_node):
    """get_queryset lists rows only for a filter the request names, and nothing without it: filter_args =
    build_filter_args(request, ...); if not filter_args: return X.objects.none(); return X.objects.filter(**filter_args)
    (or queryset = None; if filter_args: queryset = ...filter(**filter_args)): the list is the rows of that filter."""
    method = next((item for item in class_node.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                   and item.name == "get_queryset"), None)
    if method is None:
        return False
    def is_nothing(value):
        return value is None or isinstance(value, ast.Constant) and value.value is None \
            or isinstance(value, ast.Call) and called_name(value) == "none"
    tested = {item.id for node in ast.walk(method) if isinstance(node, ast.If) for item in ast.walk(node.test)
              if isinstance(item, ast.Name)}
    filters = [node for node in ast.walk(method) if isinstance(node, ast.Call) and called_name(node) == "filter"]
    gives_nothing = any(isinstance(node, ast.Return) and is_nothing(node.value) for node in ast.walk(method)) or any(
        isinstance(node, ast.Assign) and is_nothing(node.value) for node in method.body)
    narrowed = bool(filters) and all(any(
        keyword.arg is None and isinstance(keyword.value, ast.Name) and keyword.value.id in tested
        for keyword in node.keywords) for node in filters)
    return gives_nothing and narrowed


def check_drf(file_path, changed_lines, repository_index, findings):
    entry = repository_index.entries_by_file.get(file_path, {})
    for view in entry.get("views", []):
        if not changed_lines.intersection(range(view["first_line"], view["last_line"] + 1)):
            continue
        view = as_a_list(view, file_path, repository_index)
        relations = without_key_only_fields([relation for serializer_file, line, serializer_relation_list in nearest_definitions(
                         repository_index.serializers_by_name.get(view["serializer"], []), file_path)
                     for relation in repository_index.with_depth_expanded(with_relations_of_methods(
                         serializer_relation_list, view["serializer"], serializer_file, line, repository_index), serializer_file)])
        prefetched = view_loaded_names(view, repository_index)
        if goes_through_access_class(view, file_path):
            prefetched = prefetched + sorted(access_class_loads(relations_model(relations)))
        prefetched = prefetched + sorted(parent_cached_relations(view, file_path, repository_index)) \
            + sorted(view_set_row_attributes(view, file_path))
        # one object: its own relations cost one more query each; nested ones under a list of it are one per row
        missing_relations = [] if serves_one_row(view, file_path, repository_index) \
            else relations_not_prefetched(relations, prefetched)
        missing_relations += nested_relations_not_prefetched(dict(view, prefetched=prefetched), repository_index)
        if view.get("no_rows") or view.get("not_orm") or serves_rows_of_another_model(view, relations, file_path, repository_index):
            missing_relations = []   # /me/: one object, the queryset is never read
        if missing_relations:
            missing_relations = without_loaded_relations(missing_relations, view["name"], file_path, view["first_line"],
                                                         view["serializer"], repository_index)
        if missing_relations:
            severity, cost, form = query_cost(view, "view")
            missing_relations, form, open_steps = split_by_proof(missing_relations, form, view, file_path, view["serializer"], repository_index)
            findings.add(severity, file_path, view.get("fix_line") or view["first_line"], "DRF_N_PLUS_ONE",
                         "{} uses {}, which reads {}; the queryset does not load them: {}.{}".format(
                             view["name"], view["serializer"], describe_relations(missing_relations), cost, open_steps),
                         advice_for_view(view, file_path, missing_relations), sub_rule=sub_rule_of("DRF_N_PLUS_ONE", form))
        is_new_view = view["class_line"] in changed_lines
        # the rows of one parent from the URL (annotations of /tasks/<pk>/): bounded, not the whole table
        if is_new_view and view["is_list_view"] and not view["has_pagination"] and not repository_index.has_default_pagination \
                and not view.get("parent_limited") and not is_unpaginated_list_exempt(view, file_path, repository_index) \
                and (proof := proof_of_list(view["name"], file_path, view["first_line"], repository_index)) != FACT:
            form = "list" if proof == PROVEN else proof
            if is_form_off("UNPAGINATED_LIST", form):
                form = long_answer(repository_index, view["name"], file_path, view["first_line"]) or form
            findings.add(CHECK, file_path, view["first_line"], "UNPAGINATED_LIST",
                         "{} returns a list without pagination (no pagination_class, no DEFAULT_PAGINATION_CLASS).".format(view["name"]),
                         "set pagination_class, or DEFAULT_PAGINATION_CLASS in REST_FRAMEWORK settings",
                         sub_rule=sub_rule_of("UNPAGINATED_LIST", form))
        if view["queryset_line"] in changed_lines and view.get("queryset_unfiltered") and not view["has_get_queryset"] \
                and not view.get("no_rows") \
                and lists_rows_of_users(view, file_path, repository_index):
            findings.add(CHECK, file_path, view["queryset_line"], "QUERYSET_NOT_FILTERED",
                         "{} serves every {} to anyone its permission_classes let in.".format(view["name"], view["queryset_model"]),
                         "if the objects belong to users or organizations, filter by request.user in get_queryset",
                         sub_rule="list-not-scoped")
    for serializer_name, line, relations in entry.get("serializers", []):
        relations = with_relations_of_methods(relations, serializer_name, file_path, line, repository_index)
        changed_relations = [relation for relation in without_key_only_fields(
                                 repository_index.without_model_methods(relations, file_path))
                             if relation["line"] in changed_lines]
        if not changed_relations:
            continue
        for view_file, view in repository_index.views_by_serializer.get(serializer_name, []):
            view = as_a_list(view, view_file, repository_index)
            if view.get("no_rows") or view.get("not_orm") or serves_one_row(view, view_file, repository_index):
                continue   # one object: a relation is one more query, not one per row
            if view["serializer"] != serializer_name:
                continue   # get_serializer_class() gives the list another one
            if imports_name_from_other_file(view_file, serializer_name, file_path):
                continue   # api/v3/views.py imports the BuildSerializer of api/v3, not this one of api/v2
            loaded = view_loaded_names(view, repository_index)
            if goes_through_access_class(view, view_file):
                loaded = loaded + sorted(access_class_loads(relations_model(changed_relations)))
            loaded = loaded + sorted(parent_cached_relations(view, view_file, repository_index)) \
                + sorted(view_set_row_attributes(view, view_file))
            missing_relations = relations_not_prefetched(changed_relations, loaded)
            if missing_relations:
                missing_relations = without_loaded_relations(missing_relations, view["name"], view_file, view["first_line"],
                                                             serializer_name, repository_index)
            if missing_relations:
                severity, cost, form = query_cost(view, "changed")
                missing_relations, form, open_steps = split_by_proof(missing_relations, form, view, view_file, serializer_name, repository_index, file_path)
                findings.add(severity, file_path, missing_relations[0]["line"], "DRF_N_PLUS_ONE",
                             "{} now reads {}; {} ({}:{}) does not load it in its queryset: {}.{}".format(
                                 serializer_name, describe_relations(missing_relations), view["name"], view_file,
                                 view["first_line"], cost, open_steps),
                             "add {} to the queryset in {} of the view".format(suggest_prefetch(missing_relations), method)
                             if (method := rows_method(view, view_file)) else "add {} to the view's queryset".format(suggest_prefetch(missing_relations)),
                             sub_rule=sub_rule_of("DRF_N_PLUS_ONE", form))
                break


@functools.lru_cache(maxsize=None)
def reads_key_only(field_class, depth=0):
    """A project field class built on PrimaryKeyRelatedField (FlexibleTicketRelatedField) that does not override
    to_representation: DRF serializes the foreign key column, no query for the related row."""
    if field_class in RELATED_FIELDS_WITHOUT_QUERY:
        return True
    nodes = repository_class_nodes(field_class) if field_class and depth < MAX_NESTED_SERIALIZER_DEPTH else ()
    return bool(nodes) and all(
        not any(isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef))
                and statement.name in ("to_representation", "use_pk_only_optimization") for statement in node.body)
        and any(reads_key_only(base, depth + 1) for base in class_base_names(node)) for node in nodes)


def without_key_only_fields(relations):
    """Relations that read the related row: a single foreign key through a key-only field class reads no row, a field class built on
    SerializerMethodField reads what the method of the serializer reads."""
    return [relation for relation in relations if not relation.get("field_class") or not is_method_field(relation["field_class"]) and (
        relation.get("many") or relation["field_class"].endswith("Serializer") or not reads_key_only(relation["field_class"]))]


@functools.lru_cache(maxsize=None)
def is_method_field(field_class, depth=0):
    if field_class == "SerializerMethodField":
        return True
    nodes = repository_class_nodes(field_class) if depth < MAX_NESTED_SERIALIZER_DEPTH else ()
    return bool(nodes) and all(any(is_method_field(base, depth + 1) for base in class_base_names(node) if base) for node in nodes)


def nested_relations_not_prefetched(view, repository_index):
    """Relations nested serializers read below a relation the view loads: the queryset has
    select_related('book'), BookSerializer reads book.cover_image through a nested serializer."""
    if "?" in view["prefetched"]:
        return []
    loaded_paths = set(view.get("prefetched_paths", []))
    missing = []
    for item in serializer_relation_items(view["serializer"], repository_index):
        path = item["name"]
        if "__" not in path or path in loaded_paths or path.rsplit("__", 1)[0] not in loaded_paths:
            continue
        if "*" in view["prefetched"] and not item["many"]:
            continue
        if is_back_reference(item, repository_index):
            continue   # images = exerciseimage_set prefetched, image.exercise: the prefetch set it to the parent row
        missing.append(item)
    return missing


def is_back_reference(item, repository_index):
    """The last relation of a nested path is the foreign key back to the row above it, reached over a reverse
    relation (exercise.exerciseimage_set, then image.exercise): prefetch_related of a reverse foreign key fills
    that cache with the parent row, no query."""
    parts = item["name"].split("__")
    if len(parts) < 2 or not (item.get("model") and item.get("parent_model")):
        return False
    child = repository_index.model_for(item["model"])
    parent = repository_index.model_for(item["parent_model"])
    if not child or not parent:
        return False
    parent_fields = repository_index.model_field_index(parent) or {}
    if parts[-2] in parent_fields or parts[-2] in repository_index.model_relations(parent):
        return False   # a forward relation of the parent: its row may point to another parent
    return repository_index.model_relations(child).get(parts[-1], "") == parent


def serializer_relation_items(serializer_name, repository_index, prefix="", depth=0, parent_many=False,
                              parent_model=""):
    """Relations a serializer reads through nested serializers, with their paths: {"name": "tariff__parent",
    "many": True when this or a parent relation is many, "line"}."""
    if depth >= MAX_NESTED_SERIALIZER_DEPTH:
        return []
    items = []
    for _, _, relations in repository_index.serializers_by_name.get(serializer_name, [])[:1]:
        for relation in relations:
            if "=" in relation["name"]:
                continue
            path, is_many = prefix + relation["name"], parent_many or relation["many"]
            items.append({"name": path, "many": is_many, "line": relation["line"], "model": relation.get("model", ""),
                          "parent_model": parent_model})
            below = nested_prefix(relation, path, repository_index)
            steps = relation["through"] if below else []
            items += [{"name": "__".join([path, *steps[:number]]), "many": is_many, "line": relation["line"], "model": "", "parent_model": ""} for number in range(1, len(steps) + 1)]
            if below:
                items += serializer_relation_items(relation["serializer"], repository_index, below, depth + 1,
                                                   is_many, "" if steps else relation.get("model", ""))
    return items


def nested_prefix(relation, path, repository_index):
    """Where the relations of the nested serializer start: AuthorSerializer(source="editor.profile") reads editor__profile__...
    "" without a nested serializer, or when a later step is no relation of the project: a property may take its row from anywhere."""
    steps = relation.get("through") or []
    if not relation.get("serializer") or not all(repository_index.relation_kinds.get(step, set()) & {"one", "many"} or step in repository_index.default_reverse_names
                                                 for step in steps):
        return ""
    return "__".join([path, *steps]) + "__"


def is_plain_column(name, repository_index):
    """The name is a model field of the repository that is only ever a plain column (a date, a JSON field), never a
    relation: an unknown name (a reverse one-to-one, ParentalKey, GenericRelation) is not one."""
    kinds = repository_index.relation_kinds.get(name, set())
    return bool(kinds) and not kinds & {"one", "many"}


def serializer_relation_paths(serializer_name, repository_index, prefix="", depth=0):
    """Relation paths a serializer reads through nested serializers: ["tariff", "tariff__parent"]. A dotted
    source (source='starts_at.year') whose first part is a plain column of a model is not a relation."""
    if depth >= MAX_NESTED_SERIALIZER_DEPTH:
        return []
    paths = []
    for _, _, relations in repository_index.serializers_by_name.get(serializer_name, [])[:1]:
        for relation in relations:
            if "=" in relation["name"]:
                continue
            if "serializer" not in relation and is_plain_column(relation["name"], repository_index):
                continue   # source='created_at.year' reads the row's own column
            path = prefix + relation["name"]
            paths.append(path)
            below = nested_prefix(relation, path, repository_index)
            if below:
                paths += ["__".join([path, *relation["through"][:number]]) for number in range(1, len(relation["through"]) + 1)]
                paths += serializer_relation_paths(relation["serializer"], repository_index, below, depth + 1)
    return paths


def loaded_relation_paths(expression, assigned_values):
    """Literal paths given to select_related/prefetch_related along the expression (and the variable it names);
    None when the expression loads nothing explicitly or computes the names."""
    pending, seen_names, nodes = [expression], set(), []
    while pending:   # follow variables: page = self.paginate_queryset(queryset) -> queryset = ...select_related(...)
        for node in ast.walk(pending.pop()):
            nodes.append(node)
            if isinstance(node, ast.Name) and node.id in assigned_values and node.id not in seen_names:
                seen_names.add(node.id)
                pending.append(assigned_values[node.id])
    paths, has_loading = set(), False
    for node in nodes:
        if isinstance(node, ast.Call) and called_name(node) in PREFETCH_METHODS:
            has_loading = True
            for argument in node.args:
                if not is_literal_text(argument):
                    return None
                parts = argument.value.split("__")
                paths.update("__".join(parts[:index]) for index in range(1, len(parts) + 1))
    return paths if has_loading else None


def class_loaded_paths(class_node):
    """Paths a view class loads in its queryset or get_queryset; None when the class does not define them, computes the
    names or calls select_related() without names (all foreign keys: depth unknown)."""
    defines_queryset = any(
        (isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and statement.name == "get_queryset")
        or (isinstance(statement, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "queryset"
                                                      for target in statement.targets))
        for statement in class_node.body)
    names = prefetched_relation_names(class_node)
    if not defines_queryset or "?" in names or "*" in names:
        return None
    return set(prefetched_relation_paths(class_node))


def uses_view_queryset(expression, assigned_values):
    """The expression (or a variable it names) calls self.get_queryset() or reads self.queryset."""
    pending, seen_names = [expression], set()
    while pending:
        for node in ast.walk(pending.pop()):
            if isinstance(node, ast.Call) and attribute_chain(node.func) == ["self", "get_queryset"]:
                return True
            if isinstance(node, ast.Attribute) and attribute_chain(node) == ["self", "queryset"]:
                return True
            if isinstance(node, ast.Name) and node.id in assigned_values and node.id not in seen_names:
                seen_names.add(node.id)
                pending.append(assigned_values[node.id])
    return False


def expression_helper_paths(expression, assigned_values):
    """Paths the project's own functions and queryset methods along the expression (and the variables it names)
    load: self.queryset.all().with_item_counts() where PlaybookQuerySet.with_item_counts prefetches labels."""
    pending, seen_names, paths = [expression], set(), set()
    while pending:
        for node in ast.walk(pending.pop()):
            if isinstance(node, ast.Call):
                name = called_name(node)
                if name and name not in COMMON_VIEW_CALLS and name not in QUERYSET_RETURNING_METHODS:
                    paths |= helper_loaded_paths(name)
            if isinstance(node, ast.Name) and node.id in assigned_values and node.id not in seen_names:
                seen_names.add(node.id)
                pending.append(assigned_values[node.id])
    return paths


def loads_relations_anywhere(function_node):
    """The function (nested functions included) calls select_related, prefetch_related or
    prefetch_related_objects somewhere: what a plain queryset of it loads is not known for sure."""
    return any(isinstance(node, ast.Call) and called_name(node) in PREFETCH_METHODS | {"prefetch_related_objects"}
               for node in ast.walk(function_node))


def without_empty_querysets(function_node, queryset_variables):
    """The queryset variables less those that may hold no rows: qs = Goal.objects.none(), and b = qs.filter(a)
    when qs is one of them (any assignment counts)."""
    chains = {}
    for node in own_nodes(function_node):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            target, value = node.targets[0].id, node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
            target, value = node.target.id, node.value
        else:
            continue
        chains.setdefault(target, []).append(attribute_chain(value) if isinstance(value, ast.Call) else [])
    empty = {name for name, name_chains in chains.items() if any("none" in chain for chain in name_chains)}
    while True:
        added = {name for name, name_chains in chains.items() if name not in empty
                 and any(chain[:1] and chain[0] in empty for chain in name_chains)}
        if not added:
            return {name: known for name, known in queryset_variables.items() if name not in empty}
        empty |= added


def first_manager_of_variables(function_node, queryset_variables):
    """{name: manager attribute} of the queryset variables whose first assignment reads a manager:
    rows = Goal.objects.filter(a) gives {rows: objects}; rows = other.filter(a) gives nothing."""
    managers = {}
    for node in own_nodes(function_node):
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
        elif isinstance(node, ast.AnnAssign) and node.value is not None:   # rows: QuerySet = Goal.objects.filter(a)
            target = node.target
        else:
            continue
        if not (isinstance(target, ast.Name) and target.id in queryset_variables
                and node.lineno == queryset_variables[target.id][1]):
            continue
        chain = attribute_chain(node.value) if isinstance(node.value, ast.Call) else []
        if len(chain) >= 3 and chain[1] in QUERY_MANAGERS:
            managers[target.id] = chain[1]
    return managers


def plain_query_model(expression, call_line, queryset_variables, variable_managers):
    """(model, manager attribute) of an expression that reads rows of a model with no relations loaded:
    Goal.objects.filter(user=user).order_by('x') gives (Goal, objects); a local queryset of such reads assigned
    before the line (rows = Goal.objects.filter(a); rows.order_by('b')) gives the manager of its first assignment,
    "" when it is not known; ("", "") for anything else (none() reads no rows)."""
    if isinstance(expression, ast.Name):
        known = queryset_variables.get(expression.id)
        if not known or known[1] >= call_line:
            return "", ""
        return known[0], variable_managers.get(expression.id, "")
    chain = attribute_chain(expression) if isinstance(expression, ast.Call) else []
    model, start = query_chain_model(chain, "", queryset_variables)
    if not model or not set(chain[start:]) <= QUERYSET_RETURNING_METHODS - PREFETCH_METHODS - {"none"}:
        return "", ""
    if start == 1:
        known_line = queryset_variables[chain[0]][1]
        return (model, variable_managers.get(chain[0], "")) if known_line < call_line else ("", "")
    return model, chain[1]


def manager_class_loads(manager_name, repository_index, depth=0):
    """The manager class (or the base it inherits get_queryset from) loads relations in get_queryset."""
    if manager_name not in repository_index.managers or depth > MAX_MODEL_PARENT_DEPTH:
        return False
    base_names, loads = repository_index.managers[manager_name]
    if loads is not None:
        return loads
    return any(manager_class_loads(base, repository_index, depth + 1) for base in base_names)


def manager_loads_relations(model, manager_attribute, repository_index):
    """The manager the query goes through loads relations in its get_queryset (objects = EventManager() on the
    model or on an abstract parent). _base_manager is a plain manager; an unknown manager (a local queryset,
    _default_manager) counts when any manager of the model loads."""
    if manager_attribute == "_base_manager":
        return False
    managers = model_managers(model, repository_index)
    if manager_attribute in ("", "_default_manager"):
        return any(manager_class_loads(name, repository_index) for name in managers.values())
    return manager_attribute in managers and manager_class_loads(managers[manager_attribute], repository_index)


def check_nested_serializer_queries(file_path, syntax_tree, changed_lines, repository_index, findings):
    """XSerializer(queryset, many=True) in a function: relations its serializer (and the nested ones) read that the
    queryset does not load (select_related('tariff') while the serializer reads tariff.parent; a plain
    Goal.objects.filter(...) in a service, a Celery task or a command while the serializer reads source='checkins.count')."""
    parent_by_node = build_parent_map(syntax_tree)
    for function_node in ast.walk(syntax_tree):
        if not isinstance(function_node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        owner = parent_by_node.get(function_node)
        queryset_variables, variable_managers = None, {}
        assigned_values = {}
        assignments = sorted((node for node in own_nodes(function_node)   # a nested function has its own names
                              if isinstance(node, ast.Assign) and len(node.targets) == 1
                              and isinstance(node.targets[0], ast.Name)),
                             key=lambda node: (node.lineno, node.col_offset))
        for node in assignments:   # the last assignment in the text wins
            assigned_values[node.targets[0].id] = node.value
        for node in own_nodes(function_node):
            if not (isinstance(node, ast.Call) and node.lineno in changed_lines and (node.args or keyword_value(node, "instance"))
                    and called_name(node).endswith("Serializer") and is_true_constant(keyword_value(node, "many"))):
                continue
            rows = node.args[0] if node.args else keyword_value(node, "instance")
            if is_small_slice(rows, function_node) or isinstance(rows, ast.Name) and is_small_slice(assigned_values.get(rows.id), function_node):
                continue   # the first five rows: a few queries
            while isinstance(rows, ast.Subscript) and isinstance(rows.slice, ast.Slice):   # XSerializer(queryset[:50], many=True)
                rows = rows.value
            loaded = loaded_relation_paths(rows, assigned_values)
            if loaded is None and isinstance(owner, ast.ClassDef) and uses_view_queryset(rows, assigned_values):
                loaded = class_loaded_paths(owner)   # @action: XSerializer(self.paginate_queryset(self.get_queryset()))
            if loaded is None and not loads_relations_anywhere(function_node):
                if queryset_variables is None:
                    queryset_variables = without_empty_querysets(function_node, queryset_variables_of(function_node, ""))
                    variable_managers = first_manager_of_variables(function_node, queryset_variables)
                model, manager_attribute = plain_query_model(rows, node.lineno, queryset_variables,
                                                             variable_managers)
                if model and not manager_loads_relations(model, manager_attribute, repository_index):
                    loaded = set()   # a service, a task, a command: Goal.objects.filter(user=user) loads no relation
            if loaded is None and is_plain_rows(rows, file_path, repository_index):
                loaded = set()
            if loaded is None:
                continue
            loaded = set(loaded) | expression_helper_paths(rows, assigned_values)
            missing = [path for path in dict.fromkeys(serializer_relation_paths(called_name(node), repository_index))
                       if path not in loaded]
            missing = without_loaded_paths(missing, node, file_path, repository_index) if missing else missing
            if missing:
                open_steps = {path: open_step_of_rows(node, file_path, path, repository_index) for path in missing}
                proven = [path for path in missing if not open_steps[path]]
                rest = also_to_check([path for path in missing if open_steps[path]])
                missing = proven or missing
                findings.add(BLOCKING, file_path, node.lineno, "DRF_N_PLUS_ONE",
                             "{} reads {}, the queryset loads {}: one query per row for each.{}".format(
                                 called_name(node), ", ".join(missing),
                                 "only " + ", ".join(sorted(loaded)) if loaded else "none of them",
                                 rest if proven else " Not proven: {}.".format("; ".join(dict.fromkeys(open_steps.values())))),
                             "add {} to select_related/prefetch_related".format(
                                 ", ".join(repr(path) for path in missing)), sub_rule=sub_rule_of("DRF_N_PLUS_ONE", "call" if proven else "unproven" if set(open_steps.values()) == {SHORT_LIST} else "call-hint"))


@functools.lru_cache(maxsize=None)
def imports_name_from_other_file(use_path, name, defining_path):
    """The file imports the name from a module that is not the defining file: from .serializers import
    BuildSerializer in api/v3/views.py is api/v3/serializers.py, not api/v2/serializers.py."""
    if not defining_path or use_path == defining_path:
        return False
    text = read_text(use_path)
    for found in re.finditer(r"^\s*from\s+(\.*)([\w.]*)\s+import\s+(\([^)]*\)|[^\n]*)", text, re.MULTILINE):
        if not re.search(r"\b{}\b".format(re.escape(name)), found.group(3)):
            continue
        dots, module = found.group(1), found.group(2)
        if dots:
            folder = os.path.dirname(use_path)
            for _ in range(len(dots) - 1):
                folder = os.path.dirname(folder)
            target = os.path.normpath(os.path.join(folder, *module.split("."))) if module else folder
        else:
            target = module.replace(".", "/")
        defined = os.path.normpath(defining_path)
        candidates = (target + ".py", os.path.join(target, "__init__.py"))
        in_package = (os.sep + target + os.sep) in (os.sep + defined)   # re-exported by the package's __init__
        return not in_package and not any(defined == candidate or defined.endswith(os.sep + candidate)
                                          for candidate in candidates)
    return False
