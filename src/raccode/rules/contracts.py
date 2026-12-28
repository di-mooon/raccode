"""Functions the branch changed and their callers: options, return kinds, unsaved state."""
import collections
import functools
import os
import re
import sys
import sysconfig

from raccode.core import (
    BLOCKING, CHECK, MIGRATION_FILE_PATTERN, is_test_file, read_text, run_git, run_process, source_lines_of, sub_rule_of,
)
from raccode.shared import is_in_branch, project_model
from raccode.syntax import (
    ast, attribute_chain, build_parent_map, called_name, calls_to, class_base_names, decorator_name,
    function_arguments, holds_nodes, innermost_function_at, is_literal_text, is_true_constant, iterate_functions,
    keyword_value, node_line_range, node_source, own_nodes, parameter_names, parse_python, subscript_index,
    subscript_key,
)
from raccode.shapes import body_without_docstring
from raccode.index import parsed_repository_file
from raccode.facts import (
    CONVERSION_CALL_NAMES, EXAMPLE_COPY_PATH_PATTERN, FRAMEWORK_METHOD_NAMES, MAXIMUM_LISTED_CALLERS, TEACHING_PATH_PATTERN,
    OBJECT_SHORTCUT_NAME, SINGLE_OBJECT_SOURCES, TYPING_ALIAS_PATTERN, call_sites, camel_case, changed_functions,
    describe_callers, is_django_model, is_logging_call, is_none_constant, is_view_class, model_names_in, name_uses,
    queried_object_variables, tree_names,
)
from raccode.endpoints import is_view_handler
from raccode.outside_callers import is_published_module
from raccode.copied_code import is_copied_code, is_given_out

VALIDATOR_NAME_PATTERN = re.compile(r"^_?(validate|check|verify|ensure)(_|$)|^_?is_valid")
SAVING_METHODS = {"save", "update", "bulk_update", "save_model", "save_base", "asave", "aupdate", "abulk_update"}
CALLER_SAVE_WINDOW_LINES = 5
OPTION_DEFAULT_VALUES = (True, False, None)

RETURN_KIND_BY_NODE = ((ast.List, "list"), (ast.ListComp, "list"), (ast.Tuple, "tuple"), (ast.Dict, "dict"),
                       (ast.DictComp, "dict"), (ast.Set, "set"), (ast.SetComp, "set"), (ast.GeneratorExp, "generator"))
RETURN_KIND_BY_CALL = {"list": "list", "sorted": "list", "tuple": "tuple", "dict": "dict", "set": "set",
                       "bool": "bool", "int": "int", "len": "int", "float": "float", "str": "str"}
QUERYSET_RESULT_METHODS = {"all", "filter", "exclude", "order_by", "select_related", "prefetch_related", "annotate",
                           "distinct", "only", "defer", "values_list", "none"}
OTHER_RETURN_KIND = "other"
NONE_RETURN_KIND = "None"


def model_parameters(function_node, repository_index):
    """Parameters annotated with a model or named after one (promo_code: PromoCode)."""
    names = set()
    for argument in function_arguments(function_node.args):
        if argument.arg in ("self", "cls"):
            continue
        annotated = argument.annotation is not None and model_names_in(argument.annotation, repository_index)
        # data: AnnotationIR names its class: a name like a model (Data) counts only without an annotation
        named = repository_index.model_for(camel_case(argument.arg)) if argument.annotation is None else None
        if annotated or named and is_django_model(repository_index, named):
            names.add(argument.arg)
    return names


def assigned_attributes(function_node, object_names):
    """{object: (attribute, line)} of the first obj.attr = ... for the given names."""
    assigned = {}
    for node in own_nodes(function_node):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AugAssign) else []
        for target in targets:
            if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id in object_names:
                previous = assigned.get(target.value.id)
                if previous is None or node.lineno < previous[1]:
                    assigned[target.value.id] = (target.attr, node.lineno)
    return assigned


def returned_names(function_node):
    return {item.id for node in own_nodes(function_node) if isinstance(node, (ast.Return, ast.Yield, ast.YieldFrom))
            and node.value is not None for item in ast.walk(node.value) if isinstance(item, ast.Name)}


def passes_own_parameter(file_path, line_number, function_name):
    """The call at the line passes a parameter of the function it is in: that function's callers may save it."""
    syntax_tree = parsed_repository_file(file_path)
    if syntax_tree is None:
        return True
    _, enclosing_function = innermost_function_at(syntax_tree, line_number)
    if enclosing_function is None:
        return False
    own_parameters = set()   # parameters of the function and of the functions around it (a closure passes them on)
    for _, function_node, _ in iterate_functions(syntax_tree):
        first_line, last_line = node_line_range(function_node)
        if first_line <= line_number <= last_line:
            own_parameters |= set(parameter_names(function_node)) - {"self", "cls"}
    for node in ast.walk(enclosing_function):   # for line, price in pairs(lines): assign(line, price)
        if isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)) and any(
                isinstance(item, ast.Name) and item.id in own_parameters for item in ast.walk(node.iter)):
            own_parameters |= {item.id for item in ast.walk(node.target) if isinstance(item, ast.Name)}
    return any(isinstance(node, ast.Call) and node.lineno == line_number and called_name(node) == function_name
               and any(isinstance(argument, ast.Name) and argument.id in own_parameters
                       for argument in list(node.args) + [keyword.value for keyword in node.keywords])
               for node in ast.walk(enclosing_function))


def caller_keeps_change(caller, object_is_returned, function_name):
    """The caller saves within the next lines, uses the returned object, or passes on an object it was given."""
    file_path, line_number, text = caller
    source_text = read_text(file_path)
    last_line = line_number + CALLER_SAVE_WINDOW_LINES
    syntax_tree = parse_python(source_text) if file_path.endswith(".py") else None
    if syntax_tree is not None:   # the caller may save the object later in its function: reserve() saves at the end
        _, caller_function = innermost_function_at(syntax_tree, line_number)
        if caller_function is not None:
            last_line = max(last_line, node_line_range(caller_function)[1])
    following = source_lines_of(source_text)[line_number:last_line]
    if any(re.search(r"\.a?(save|bulk_update|update|commit)\(", line) for line in [text] + following):
        return True
    if passes_own_parameter(file_path, line_number, function_name):
        return True
    passes_result_up = re.search(r"\b(return|yield)\b[^#]*\b{}\(".format(re.escape(function_name)), text)
    return object_is_returned and bool(passes_result_up)


def is_passed_as_callback(name, file_path):
    """The function is handed on as a value in its file (_store(photo, preview, change), callback=change): the
    receiver calls it on an object it saves itself."""
    pattern = re.compile(r"[(,=]\s*{}\s*[,)]".format(re.escape(name)))
    return any(use[0] == file_path and pattern.search(use[2]) and not re.match(r"\s*(async\s+)?def\s", use[2])
               for use in name_uses(name))


def report_state_not_saved(file_path, function_node, object_name, attribute_line, findings):
    """STATE_NOT_SAVED when a caller found by git grep does not save the object either."""
    attribute_name, line_number = attribute_line
    if is_passed_as_callback(function_node.name, file_path):
        return   # _store(photo, preview, change): the function that gets the callback saves the object
    callers = call_sites(function_node.name)
    object_chain = object_name.split(".")
    is_returned = object_name in returned_names(function_node) or any(
        isinstance(node, ast.Return) and node.value is not None and attribute_chain(node.value) == object_chain
        for node in own_nodes(function_node))
    lost = [caller for caller in callers if not is_test_file(caller[0])
            and not caller_keeps_change(caller, is_returned, function_node.name)]
    if lost:
        findings.add(CHECK, file_path, line_number, "STATE_NOT_SAVED",
                     "{} sets {}.{} and never saves it; the caller {} does not save it either: the change is "
                     "lost.".format(function_node.name, object_name, attribute_name, describe_callers(lost)),
                     "call {}.save(update_fields=[...]) in the function, or save/bulk_update in the caller".format(
                         object_name), sub_rule="caller-does-not-save")


def queryset_loop_variables(function_node, repository_index):
    """Variables of loops over Model.objects... inside the function: model objects it loaded itself."""
    names = set()
    for node in own_nodes(function_node):
        if isinstance(node, (ast.For, ast.AsyncFor)):
            chain = attribute_chain(node.iter)
            if "objects" in chain and repository_index.model_for(chain[0]):
                names |= {target.id for target in ast.walk(node.target) if isinstance(target, ast.Name)}
    return names


def add_loop_state_not_saved(file_path, function_node, object_name, attribute_line, findings):
    attribute_name, line_number = attribute_line
    findings.add(CHECK, file_path, line_number, "STATE_NOT_SAVED",
                 "{} sets {}.{} on objects of its loop over a queryset and never saves them: the change is "
                 "lost.".format(function_node.name, object_name, attribute_name),
                 "collect the objects and call bulk_update(objects, ['{}']), or use queryset.update()".format(
                     attribute_name), sub_rule="loop-row-not-saved")


def self_model_attributes(class_node, repository_index):
    """Attributes of self that hold a model object: __init__ does self.listen = listen (listen: PracticeListen)."""
    names = set()
    for statement in class_node.body:
        if isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name) and model_names_in(
                statement.annotation, repository_index):
            names.add(statement.target.id)
        if not (isinstance(statement, ast.FunctionDef) and statement.name == "__init__"):
            continue
        parameters = model_parameters(statement, repository_index)
        for node in own_nodes(statement):
            if (isinstance(node, ast.Assign) and isinstance(node.value, ast.Name) and node.value.id in parameters):
                names.update(target.attr for target in node.targets if isinstance(target, ast.Attribute)
                             and isinstance(target.value, ast.Name) and target.value.id == "self")
    return names


def self_attributes_returned(class_node):
    """Attributes of self a method of the class returns as they are: return self._object."""
    return {node.value.attr for statement in class_node.body if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef))
            for node in ast.walk(statement) if isinstance(node, ast.Return) and isinstance(node.value, ast.Attribute)
            and isinstance(node.value.value, ast.Name) and node.value.value.id == "self"}


def assigned_self_attributes(function_node, attribute_names):
    """{"self.listen": (field, line)} of the first self.listen.field = ... for the given attributes of self."""
    assigned = {}
    for node in own_nodes(function_node):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AugAssign) else []
        for target in targets:
            if (isinstance(target, ast.Attribute) and isinstance(target.value, ast.Attribute)
                    and isinstance(target.value.value, ast.Name) and target.value.value.id == "self"
                    and target.value.attr in attribute_names):
                object_name = "self." + target.value.attr
                previous = assigned.get(object_name)
                if previous is None or node.lineno < previous[1]:
                    assigned[object_name] = (target.attr, node.lineno)
    return assigned


def object_saved_or_passed(function_node, object_name):
    """The function saves the object (obj.save(), obj.items.update()) or passes it whole to another call."""
    object_chain = object_name.split(".")
    for node in own_nodes(function_node):
        if isinstance(node, ast.Assign) and attribute_chain(node.value) == object_chain and isinstance(node.value, (
                ast.Name, ast.Attribute)):
            return True   # summary_profile = sp: the object goes on under another name
        if not isinstance(node, ast.Call):
            continue
        chain = attribute_chain(node.func)
        if called_name(node) in SAVING_METHODS and (chain[:len(object_chain)] == object_chain or "objects" in chain):
            return True   # obj.save(), obj.items.update(...), Model.objects.filter(pk=obj.pk).update(...)
        if chain[:-1] == object_chain and (SAVING_NAME_PATTERN.search(called_name(node)) or
                                           is_true_constant(keyword_value(node, "commit"))
                                           or method_saves_self(called_name(node))):
            return True   # checkout.safe_update(update_fields=[...]), caption.store(..., commit=True), soft delete()
        arguments = list(node.args) + [keyword.value for keyword in node.keywords]
        if any(attribute_chain(argument) == object_chain for argument in arguments):
            return True
        if ("objects" in chain or called_name(node) in ROW_LOOKUP_NAMES) and any(
                attribute_chain(keyword.value) in (object_chain + ["pk"], object_chain + ["id"])
                for keyword in node.keywords):
            return True   # locked = Visit.objects.select_for_update().get(pk=visit.pk): the function works on the row
    return False


SAVING_NAME_PATTERN = re.compile(r"(?i)^a?(safe_)?(save|update|commit|persist|store)(_|$)|_(save|commit|persist)$")
ROW_LOOKUP_NAMES = {"get", "filter", "aget", "get_or_create", "update_or_create", "select_for_update", "update"}
NOT_SAVED_DOCSTRING_PATTERN = re.compile(r"(?i)\b(does ?n[o']t|do ?n[o']t|not|never|without) (save|persist|commit|"
                                         r"write)|in[- ]memory|caller (saves|persists)|saved by the caller")


@functools.lru_cache(maxsize=None)
def method_saves_self(name):
    """A method of that name defined in the repository saves its object: def delete(self): ... self.save(...) (a
    soft delete), def store_caption(self, ..., commit=True): ... self.save()."""
    if not name or name in ("save", "asave") or not re.match(r"^\w+$", name):
        return False
    exit_code, output, _ = run_process(["git", "grep", "-l", "-I", "-E", r"def {}\(self".format(name), "--", "*.py"])
    for file_path in output.splitlines()[:MAXIMUM_LISTED_CALLERS * 4] if exit_code == 0 else []:
        syntax_tree = parsed_repository_file(file_path)
        for node in ast.walk(syntax_tree) if syntax_tree is not None else []:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name and any(
                    isinstance(call, ast.Call) and called_name(call) in SAVING_METHODS and (
                        attribute_chain(call.func)[:1] == ["self"] or "super" in node_source(call.func))
                    for call in ast.walk(node)):
                return True
    return False


def returns_fields_to_save(function_node):
    """fields_to_update.append("collection_point_id") ... return fields_to_update: the function hands the caller the
    names of the fields it changed, the caller saves them with update_fields."""
    returned = returned_names(function_node)
    return any(isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in (
        "append", "extend", "add") and isinstance(node.func.value, ast.Name) and node.func.value.id in returned
        and node.args and (is_literal_text(node.args[0]) or literal_name_set(node.args[0]))
        for node in own_nodes(function_node))


def says_it_does_not_save(function_node):
    """The docstring says the function changes the object in memory only: "Doesn't save", "the caller saves"."""
    docstring = ast.get_docstring(function_node) or ""
    return bool(NOT_SAVED_DOCSTRING_PATTERN.search(docstring))


def is_known_field(repository_index, attribute, model_name=None):
    """attribute is a field or relation of the model (or of any model of the repository when the model is not known):
    page.last_published_by_user = ... for a template is an attribute in memory, there is no column to save."""
    key = repository_index.model_for(model_name) if model_name else None
    if key is not None and key in repository_index.models_by_name:
        classes = [key] + sorted(repository_index.model_ancestors(key))
        return any(attribute in repository_index.models_by_name[item][1] or attribute in
                   repository_index.models_by_name[item][2] for item in classes if item in repository_index.models_by_name)
    return any(attribute in entry[1] or attribute in entry[2] for entry in repository_index.models_by_name.values())


def first_field_assignments(function_node, object_names, repository_index, models=None):
    """{object: (attribute, line)} of the first obj.attr = ... that sets a field of a model (assigned_attributes
    without the attributes no model has)."""
    assigned = {}
    for node in own_nodes(function_node):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AugAssign) else []
        for target in targets:
            if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id in object_names \
                    and is_known_field(repository_index, target.attr, (models or {}).get(target.value.id)):
                previous = assigned.get(target.value.id)
                if previous is None or node.lineno < previous[1]:
                    assigned[target.value.id] = (target.attr, node.lineno)
    return assigned


def default_feeds_returned_value(function_node, object_name, attribute_line):
    """if not db_incident.resolve_on: db_incident.resolve_on = X; return cls(resolve_on=db_incident.resolve_on): the
    value fills the default of the object the function builds and returns (a DTO), it is not state to save."""
    attribute_name, line_number = attribute_line
    object_chain = object_name.split(".")
    returned = returned_names(function_node)
    for node in own_nodes(function_node):
        is_returned_value = isinstance(node, ast.Return) or isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id in returned for target in node.targets)
        if is_returned_value and node.value is not None and node.lineno > line_number and any(
                isinstance(item, ast.Attribute) and item.attr == attribute_name
                and attribute_chain(item.value) == object_chain for item in ast.walk(node.value)):
            return True
    return False


def sets_model_field(function_node, parameter, attribute, repository_index):
    """user.effective_permissions = ...: a property (with a setter) or method of the model of the parameter, not a
    field: it lives in memory and there is nothing to save. Unknown models and names count as fields."""
    argument = next((item for item in function_arguments(function_node.args) if item.arg == parameter), None)
    names = model_names_in(argument.annotation, repository_index) if argument is not None and argument.annotation \
        is not None else set()
    keys = {repository_index.model_for(name) for name in names} | {repository_index.model_for(camel_case(parameter))}
    keys.discard(None)
    return not keys or not all(repository_index.is_model_method(key, attribute) for key in keys)


def queue_state_not_saved(file_path, syntax_tree, changed_lines, repository_index, deferred_checks, findings):
    """STATE_NOT_SAVED: a model object (parameter, loop variable, object the function loads, or self attribute set
    from a model parameter in __init__) is changed and the function neither saves it nor passes it on."""
    parent_by_node = build_parent_map(syntax_tree)
    for _, function_node in changed_functions(syntax_tree, changed_lines):
        if function_node.name in FRAMEWORK_METHOD_NAMES or function_node.name.startswith("__") \
                or says_it_does_not_save(function_node) or returns_fields_to_save(function_node):
            continue
        returned = returned_names(function_node)
        loop_names = queryset_loop_variables(function_node, repository_index) - returned
        queried_names = queried_object_variables(function_node, repository_index) - returned
        parameters = model_parameters(function_node, repository_index)
        assigned = first_field_assignments(function_node, parameters | loop_names | queried_names, repository_index)
        owner = parent_by_node.get(function_node)
        if isinstance(owner, ast.ClassDef) and not is_view_class(owner):
            # get_object() returns self._object: the class changes the object for its caller, who saves or renders it
            handed_out = {"self." + attribute for attribute in self_attributes_returned(owner)}
            # another method of the class saves self.thread or passes it on (update_object(self.thread)): the class
            # collects the changes and writes them in one place
            handed_out |= {"self." + attribute for attribute in self_model_attributes(owner, repository_index)
                           if any(object_saved_or_passed(method, "self." + attribute) for method in owner.body
                                  if isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)))}
            assigned.update({name: value for name, value in assigned_self_attributes(
                function_node, self_model_attributes(owner, repository_index)).items() if name not in handed_out})
        for object_name, attribute_line in sorted(assigned.items()):
            if attribute_line[1] not in changed_lines or object_saved_or_passed(function_node, object_name) \
                    or default_feeds_returned_value(function_node, object_name, attribute_line) \
                    or object_name in parameters and not sets_model_field(
                        function_node, object_name, attribute_line[0], repository_index):
                continue
            if object_name in loop_names:
                add_loop_state_not_saved(file_path, function_node, object_name, attribute_line, findings)
            elif object_name in queried_names:
                findings.add(CHECK, file_path, attribute_line[1], "STATE_NOT_SAVED",
                             "{} loads {} from the database, sets {}.{} and never saves or returns it: the change is "
                             "lost.".format(function_node.name, object_name, object_name, attribute_line[0]),
                             "call {}.save(update_fields=['{}'])".format(object_name, attribute_line[0]),
                             sub_rule="loaded-row-not-saved")
            else:
                deferred_checks.append(functools.partial(
                    report_state_not_saved, file_path, function_node, object_name, attribute_line))


QUERYSET_CHAIN_NAMES = {"objects", "filter", "exclude", "all", "iterator", "select_for_update", "order_by",
                        "select_related", "prefetch_related", "annotate", "distinct"}

NOT_SAVING_CALL_PATTERN = re.compile(r"serializer|response|render|log|debug|info|warning|error|exception|print|str|repr|"
                                     r"format|len|isinstance|getattr|hasattr|message_user", re.IGNORECASE)


def model_field_names(repository_index):
    names = set()
    for model_entry in repository_index.models_by_name.values():
        names.update(model_entry[1])
    return names


def literal_name_set(node):
    """Texts of a list or tuple of literals: ['a', 'b'] -> {'a', 'b'}; None when not literal."""
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)) and all(is_literal_text(item) for item in node.elts):
        return {item.value for item in node.elts}
    return None


def collection_root(node):
    """Variable a collection expression names: goals, goals.values(), list(goals), goals.iterator()."""
    while isinstance(node, ast.Call) and not attribute_chain(node.func)[:1] == ["self"]:
        if isinstance(node.func, ast.Attribute) and node.func.attr in ("values", "items", "iterator", "all"):
            node = node.func.value
        elif isinstance(node.func, ast.Name) and node.func.id in ("list", "tuple", "sorted") and node.args:
            node = node.args[0]
        else:
            break
    return node.id if isinstance(node, ast.Name) else ""


def is_queryset_like(node, collection_names):
    chain = attribute_chain(node)
    if QUERYSET_CHAIN_NAMES.intersection(chain[1:]):
        return True
    root = collection_root(node)
    return bool(root) and (root in collection_names or root in ("queryset", "qs") or root.endswith(("_qs", "queryset")))


def item_assignment_summaries(syntax_tree, field_names):
    """{function name: {parameter position: {field: line}}} for fields a function sets on the items of a parameter
    (for goal in goals.values(): goal.x = ...) or on the parameter itself."""
    summaries = {}
    for _, function_node, _ in iterate_functions(syntax_tree):
        positions = {argument.arg: index for index, argument in enumerate(function_node.args.args)
                     if argument.arg not in ("self", "cls")}
        item_owner = {}   # loop variable -> parameter it iterates
        for node in own_nodes(function_node):
            if isinstance(node, (ast.For, ast.AsyncFor)) and isinstance(node.target, ast.Name):
                root = collection_root(node.iter)
                if root in positions:
                    item_owner[node.target.id] = root
        summary, self_handled = {}, set()
        for node in own_nodes(function_node):
            for target in (node.targets if isinstance(node, ast.Assign) else [node.target]
                           if isinstance(node, ast.AugAssign) else []):
                if (isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name)
                        and target.attr in field_names):
                    owner = item_owner.get(target.value.id, target.value.id)
                    if owner in positions:
                        summary.setdefault(positions[owner], {}).setdefault(target.attr, node.lineno)
            if isinstance(node, ast.Call):   # the callee saves the parameter itself, or passes it on
                chain = attribute_chain(node.func)
                if called_name(node) in SAVING_METHODS and chain[:1] and chain[0] in positions | item_owner.keys():
                    self_handled.add(item_owner.get(chain[0], chain[0]))
                for argument in list(node.args) + [keyword.value for keyword in node.keywords]:
                    root = collection_root(argument)
                    if root in positions or root in item_owner:
                        self_handled.add(item_owner.get(root, root))
                if "objects" in chain or "objects" in attribute_chain(node):
                    for keyword in node.keywords:   # Model.objects.filter(pk=visit.pk).update(...)
                        value_chain = attribute_chain(keyword.value)
                        if len(value_chain) == 2 and value_chain[1] in ("pk", "id") and (
                                value_chain[0] in positions or value_chain[0] in item_owner):
                            self_handled.add(item_owner.get(value_chain[0], value_chain[0]))
        for name in self_handled:
            summary.pop(positions.get(name), None)
        if summary:
            summaries[function_node.name] = summary
    return summaries


def check_partial_saves(file_path, syntax_tree, changed_lines, repository_index, findings):
    """STATE_NOT_SAVED: fields set on model objects that the save of the function leaves out (update_fields,
    bulk_update fields), bulk_update over a queryset iterated with iterator(), and objects from a serializer,
    get_object or an admin queryset changed and never saved."""
    field_names = model_field_names(repository_index)
    if not field_names:
        return
    summaries = item_assignment_summaries(syntax_tree, field_names)
    for _, function_node in changed_functions(syntax_tree, changed_lines):
        if says_it_does_not_save(function_node):
            continue
        holders, collections, iterated = {}, set(), set()   # holder variable -> "single" | collection name
        models = {}   # holder or collection -> the model of its queryset (Item.objects.filter(...) -> Item)
        for node in own_nodes(function_node):
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                name, value = node.targets[0].id, node.value
                value_chain = attribute_chain(value)
                if "objects" in value_chain[1:2] and repository_index.model_for(value_chain[0]):
                    models[name] = value_chain[0]
                if isinstance(value, (ast.DictComp, ast.ListComp, ast.SetComp)) and value.generators and \
                        is_queryset_like(value.generators[0].iter, collections):
                    collections.add(name)
                elif isinstance(value, ast.Call) and (called_name(value) in SINGLE_OBJECT_SOURCES or (
                        called_name(value) == "save" and "serializer" in "".join(attribute_chain(value.func)).lower())):
                    holders[name] = "single"
                elif is_queryset_like(value, collections) and not isinstance(value, ast.Name):
                    collections.add(name)
        for node in own_nodes(function_node):
            if isinstance(node, (ast.For, ast.AsyncFor)) and isinstance(node.target, ast.Name) and \
                    is_queryset_like(node.iter, collections):
                root = collection_root(node.iter) or node.target.id
                holders.setdefault(node.target.id, root)   # the first loop of the name: a later loop reuses it
                iter_chain = attribute_chain(node.iter)
                if "objects" in iter_chain[1:2] and repository_index.model_for(iter_chain[0]):
                    models.setdefault(root, iter_chain[0])
                collections.add(root)
                if isinstance(node.iter, ast.Call) and called_name(node.iter) == "iterator":
                    iterated.add(root)
            if isinstance(node, ast.Call) and called_name(node) == "append" and node.args and \
                    isinstance(node.args[0], ast.Name) and isinstance(node.func, ast.Attribute) and \
                    isinstance(node.func.value, ast.Name):
                holders.setdefault(node.args[0].id, node.func.value.id)
        for node in own_nodes(function_node):   # for key, setting in all_settings.items(): the name now holds other
            if isinstance(node, (ast.For, ast.AsyncFor)) and not (   # objects (a dict the function returns)
                    isinstance(node.target, ast.Name) and is_queryset_like(node.iter, collections)):
                for name in ast.walk(node.target):
                    if isinstance(name, ast.Name) and holders.get(name.id) not in (
                            None, "single", collection_root(node.iter)):
                        holders.pop(name.id)
        assigned = {}   # holder key (variable, or collection for items) -> {field: line}
        for node in own_nodes(function_node):
            for target in (node.targets if isinstance(node, ast.Assign) else [node.target]
                           if isinstance(node, ast.AugAssign) else []):
                if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and \
                        target.value.id in holders and target.attr in field_names:
                    key = target.value.id if holders[target.value.id] == "single" else holders[target.value.id]
                    if key in models and not is_known_field(repository_index, target.attr, models[key]):
                        continue   # item.num = ... on rows of Item for a template: Item has no such column
                    assigned.setdefault(key, {}).setdefault(target.attr, node.lineno)
            if isinstance(node, ast.Call) and called_name(node) in summaries:
                for position, argument in enumerate(node.args):
                    key = collection_root(argument)
                    if key in collections or key in holders:
                        key = key if key in collections or holders.get(key) == "single" else holders[key]
                        for field, line in summaries[called_name(node)].get(position, {}).items():
                            assigned.setdefault(key, {}).setdefault(field, line)
        saved, handled, save_lines = {}, set(), {}
        saved_anywhere = set()   # Instance.objects.bulk_update(stubs, ['root_uuid']): a list built from the rows
        for node in own_nodes(function_node):
            if not isinstance(node, ast.Call):
                continue
            name, chain = called_name(node), attribute_chain(node.func)
            name = {"asave": "save", "abulk_update": "bulk_update", "aupdate": "update"}.get(name, name)   # async ORM
            if len(chain) == 2 and chain[0] in holders and name not in ("save", "bulk_update", "update") and (
                    SAVING_NAME_PATTERN.search(name) or is_true_constant(keyword_value(node, "commit"))
                    or method_saves_self(name)):
                handled.add(chain[0] if holders[chain[0]] == "single" else holders[chain[0]])
                continue   # user.delete() of a soft delete that saves, caption.store(..., commit=True)
            if name == "bulk_update" and node.args and collection_root(node.args[0]) not in holders \
                    and collection_root(node.args[0]) not in collections:
                fields_node = node.args[1] if len(node.args) > 1 else keyword_value(node, "fields")
                saved_anywhere.update(literal_name_set(fields_node) or () if fields_node is not None else ())
            if name == "save" and len(chain) >= 2 and chain[0] in holders:
                key = chain[0] if holders[chain[0]] == "single" else holders[chain[0]]
                fields = literal_name_set(keyword_value(node, "update_fields")) if keyword_value(node, "update_fields") else None
                if fields is None:
                    handled.add(key)
                else:
                    saved.setdefault(key, set()).update(fields)
                    save_lines.setdefault(key, node.lineno)
            elif name == "bulk_update" and node.args:
                key = collection_root(node.args[0])
                fields_node = node.args[1] if len(node.args) > 1 else keyword_value(node, "fields")
                fields = literal_name_set(fields_node) if fields_node is not None else None
                if key in iterated:
                    findings.add(BLOCKING, file_path, node.lineno, "STATE_NOT_SAVED",
                                 "bulk_update({}) gets the queryset {} that the loop read with iterator(): iterator() "
                                 "does not keep the objects, so bulk_update loads fresh rows and the changes are lost."
                                 .format(key, key), "collect the changed objects in a list in the loop and pass the list",
                                 sub_rule="bulk-update-of-iterator")
                    handled.add(key)
                elif fields is None:
                    handled.add(key)
                else:
                    saved.setdefault(key, set()).update(fields)
                    save_lines.setdefault(key, node.lineno)
            elif name == "update" and chain and chain[0] in collections:
                saved.setdefault(chain[0], set()).update(keyword.arg for keyword in node.keywords if keyword.arg)
            else:
                is_query = "objects" in chain or name in QUERYSET_CHAIN_NAMES | {"get", "values", "values_list", "in_bulk",
                                                                                  "count", "exists", "first", "last"}
                if not NOT_SAVING_CALL_PATTERN.search(name) and name not in summaries and not is_query:
                    for argument in list(node.args) + [keyword.value for keyword in node.keywords]:
                        root = collection_root(argument)
                        if root in holders or root in collections:   # passed on whole: the callee may save it
                            handled.add(root if root in collections or holders.get(root) == "single" else holders[root])
                if "objects" in chain or "objects" in attribute_chain(node):
                    for keyword in node.keywords:   # Model.objects.filter(pk=sub.pk).update(...): the row is written
                        value_chain = attribute_chain(keyword.value)
                        if len(value_chain) == 2 and value_chain[1] in ("pk", "id") and value_chain[0] in holders:
                            holder = value_chain[0]
                            handled.add(holder if holders[holder] == "single" else holders[holder])
        max_save_line = {}
        for node in own_nodes(function_node):
            if isinstance(node, ast.Call) and called_name(node) in ("save", "bulk_update", "asave", "abulk_update"):
                chain = attribute_chain(node.func)
                key = collection_root(node.args[0]) if called_name(node) in ("bulk_update", "abulk_update") \
                    and node.args else (
                    chain[0] if chain else "")
                key = holders.get(key, key) if holders.get(key) not in (None, "single") else key
                max_save_line[key] = max(max_save_line.get(key, 0), node.lineno)
        returned_directly = {node.value.id for node in own_nodes(function_node)
                             if isinstance(node, ast.Return) and isinstance(node.value, ast.Name)}
        for key, fields in sorted(assigned.items()):
            if key in handled or (key in returned_directly and key not in saved):
                continue
            missing = {field: line for field, line in fields.items() if field not in saved.get(key, set())
                       and field not in saved_anywhere and (key not in save_lines or line < max_save_line.get(key, 0))}
            field, line = sorted(missing.items(), key=lambda item: item[1])[0] if missing else ("", 0)
            if key in save_lines:
                line = save_lines[key]   # the incomplete save is the defect: report it there
            if not missing or line not in changed_lines and not any(
                    value in changed_lines for value in fields.values()):
                continue
            if key in saved:
                message = "{} sets {} on {} but saves only {}: the change of {} is lost.".format(
                    function_node.name, ", ".join(sorted(missing)), key, ", ".join(sorted(saved[key])), field)
                hint = "add {} to update_fields / the bulk_update fields".format(", ".join(repr(f) for f in sorted(missing)))
                findings.add(CHECK, file_path, line, "STATE_NOT_SAVED", message, hint, sub_rule="field-left-out")
            elif holders.get(key) == "single" or key in collections:
                message = "{} sets {}.{} and never saves it: the change is lost.".format(function_node.name, key, field)
                findings.add(CHECK, file_path, line, "STATE_NOT_SAVED", message,
                             "call save(update_fields=[...]) or queryset.update(...)", sub_rule="changed-row-not-saved")


def is_converted_parameter(node, names):
    """int(seconds), Decimal(value): a parameter only converted, not compared with anything."""
    return (isinstance(node, ast.Call) and called_name(node) in CONVERSION_CALL_NAMES and len(node.args) == 1
            and not node.keywords and isinstance(node.args[0], ast.Name) and node.args[0].id in names)


def is_validator_without_check(function_node):
    """A validate_/check_/verify_/ensure_ function whose body only returns its input (maybe converted) or None."""
    body = body_without_docstring(function_node)
    names = set(parameter_names(function_node))
    returns = [statement for statement in body if isinstance(statement, ast.Return)]
    for statement in body:
        is_pass = isinstance(statement, ast.Pass)
        is_log = isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call) and is_logging_call(statement.value)
        is_plain_return = isinstance(statement, ast.Return) and (
            statement.value is None or (isinstance(statement.value, ast.Constant) and statement.value.value is None)
            or (isinstance(statement.value, ast.Name) and statement.value.id in names)
            or is_converted_parameter(statement.value, names)
            or (isinstance(statement.value, ast.Tuple) and statement.value.elts and all(
                (isinstance(item, ast.Name) and item.id in names) or is_converted_parameter(item, names)
                for item in statement.value.elts)))
        if not (is_pass or is_log or is_plain_return):
            return False
    return bool(returns)


PURE_METHODS = {"strip", "lstrip", "rstrip", "lower", "upper", "title", "casefold", "capitalize", "replace", "get",
                "items", "keys", "values", "startswith", "endswith", "split", "rsplit", "join", "format", "isoformat",
                "copy", "setdefault", "pop", "update", "append", "extend", "add", "date", "time", "rpartition",
                "partition", "zfill", "ljust", "rjust", "encode", "decode"}
PURE_FUNCTIONS = {"sorted", "set", "list", "tuple", "dict", "frozenset", "str", "len", "min", "max", "any", "all", "round",
                  "abs", "bool", "int", "float", "Decimal", "enumerate", "range", "zip", "reversed", "now", "localdate",
                  "localtime", "today", "super", "isinstance"}
UNCONSTRAINED_FIELD_CLASSES = {"CharField", "IntegerField", "FloatField", "DecimalField", "ListField", "DictField",
                               "Field", "ModelField", "ListSerializer"}   # any other field type refuses bad values itself
RANGE_FIELD_PAIRS = (("from", "to"), ("start", "end"), ("min", "max"), ("since", "until"), ("begin", "end"),
                     ("starts", "ends"), ("first", "last"))
FIELD_CONSTRAINT_KEYWORDS = {"min_value", "max_value", "validators", "choices", "min_length", "max_length", "allow_blank"}
CLEAN_HOOK_PATTERN = re.compile(r"^(clean|clean_\w+|validate)$")


def validator_references(syntax_tree):
    """Names of functions passed in validators=[...] in this file: their return value is ignored, only a raise counts."""
    names = set()
    for node in ast.walk(syntax_tree):
        if isinstance(node, ast.keyword) and node.arg == "validators" and isinstance(node.value, (ast.List, ast.Tuple)):
            names.update(item.id for item in node.value.elts if isinstance(item, ast.Name))
    return names


def is_pure_call(call_node, parameters):
    """A call that cannot refuse a value: a text or dict method of the input, sorted/set/len, timezone.now, super()."""
    name = called_name(call_node)
    if isinstance(call_node.func, ast.Name):
        return name in PURE_FUNCTIONS
    chain = attribute_chain(call_node.func)
    if name in PURE_FUNCTIONS and chain[:1] in (["timezone"], ["date"], ["datetime"]):
        return True
    receiver = call_node.func.value if isinstance(call_node.func, ast.Attribute) else None
    if isinstance(receiver, ast.Call) and called_name(receiver) == "super":
        return True   # super().clean(), super().validate(attrs)
    root = chain[0] if chain else ""
    return name in PURE_METHODS and (root in parameters or isinstance(receiver, (ast.Call, ast.Constant, ast.JoinedStr)))


def is_presence_test(compare_node, parameters):
    """x is None, x == '', 'name' in attrs: whether a value is there, not whether it is allowed."""
    operand = compare_node.comparators[0] if compare_node.comparators else None
    if isinstance(operand, ast.Constant) and operand.value in (None, ""):
        return True
    return isinstance(compare_node.ops[0], (ast.In, ast.NotIn)) and isinstance(operand, ast.Name) and operand.id in parameters


def only_normalizes_own_fields(function_node):
    """Model.clean(self): self.hostname = self.hostname.lower(): the body only rewrites fields from themselves, the
    documented use of Model.clean besides validation."""
    body = body_without_docstring(function_node)
    return bool(body) and all(
        isinstance(statement, ast.Assign) and len(statement.targets) == 1
        and attribute_chain(statement.targets[0])[:1] == ["self"]
        and ast.dump(statement.targets[0]).replace("Store", "Load") in ast.dump(statement.value)
        for statement in body)


def refuses_nothing(function_node):
    """Never raises, never returns a verdict (True/False, a comparison), never tests a value against an allowed set,
    calls nothing that could raise."""
    parameters = set(parameter_names(function_node))
    for node in own_nodes(function_node):
        if isinstance(node, (ast.If, ast.IfExp, ast.While)) and any(
                isinstance(item, ast.Compare) and not is_presence_test(item, parameters) for item in ast.walk(node.test)):
            return False
        if isinstance(node, (ast.If, ast.IfExp, ast.While)) and any(
                isinstance(item, ast.Call) and is_predicate_call(item) for item in ast.walk(node.test)):
            return False   # if not url.startswith(BASE_URL): return None: the value is tested, the result says so
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Call) and is_predicate_call(node.value):
            return False   # return isinstance(output, dict): a verdict the caller branches on
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in (
                "append", "extend", "add", "update", "setdefault") and \
                (attribute_chain(node.func)[:1] or [""])[0] in parameters and \
                ERROR_COLLECTOR_PATTERN.search((attribute_chain(node.func)[:1] or [""])[0]):
            return False   # errors.append("... must be text"): the caller raises with the collected errors
        if isinstance(node, (ast.Raise, ast.Assert, ast.Yield, ast.Await)) or type(node).__name__ == "Match":
            return False   # match value: case 'a' | 'b' tests the value against an allowed set
        if isinstance(node, ast.Return) and node.value is not None and (
                isinstance(node.value, (ast.Compare, ast.BoolOp)) or isinstance(node.value, ast.UnaryOp)
                or isinstance(node.value, ast.Constant) and isinstance(node.value.value, bool)):
            return False
        if isinstance(node, ast.Call) and not is_pure_call(node, parameters):
            return False
    return True


ERROR_COLLECTOR_PATTERN = re.compile(r"(?i)error|problem|issue|violation|failure|message|warning")
PREDICATE_CALL_PATTERN = re.compile(r"^(isinstance|issubclass|callable|hasattr|any|all|bool|startswith|endswith|"
                                    r"is\w*|match|fullmatch|search|exists|contains|has_\w+)$")
STUB_NAME_PATTERN = re.compile(r"(?i)fake|stub|dummy|mock|noop|null")
STUB_COMMENT_PATTERN = re.compile(r"(?i)#.*\b(disabled|no-?op|stub|intentional|on purpose|nothing to (check|validate)|"
                                  r"not needed|override)")
BEFORE_VALIDATOR_MODES = {"before", "plain", "wrap"}


def is_predicate_call(call_node):
    """isinstance(x, dict), url.startswith(BASE), re.match(...), value.isdigit(): a test of the value."""
    return bool(PREDICATE_CALL_PATTERN.match(called_name(call_node)))


def is_decorator_factory(function_node):
    """validate_bucket_status(func): def wrapper(...): ... raise ...; return wrapper. The validation is in the
    wrapper it returns, not in its own body."""
    nested = {node.name for node in function_node.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    nested |= {node.name for node in function_node.body if isinstance(node, ast.ClassDef)}   # a wrapper class
    return bool(nested) and any(isinstance(node, ast.Return) and node.value is not None and any(
        isinstance(item, ast.Name) and item.id in nested for item in ast.walk(node.value))   # return wraps(f)(wrapper)
        for node in function_node.body)


PLACEHOLDER_DOCSTRING_PATTERN = re.compile(r"(?i)\b(placeholder|legacy|deprecated|no longer used|kept (for|so)|"
                                           r"backwards? compat\w*|old migrations?|(used|referenced) (in|by) "
                                           r"(old )?migrations?|do not (remove|delete))\b")


def is_placeholder_body(function_node, source_lines):
    """def validate_tree_name(value): \"\"\"Placeholder for legacy function used in migrations.\"\"\": only a docstring
    (and pass) that says the function stays for old references (migrations import it by name)."""
    body = function_node.body
    first_line, last_line = node_line_range(function_node)
    docstring = (ast.get_docstring(function_node) or "") + " " + " ".join(
        source_lines[line - 1].split("#", 1)[1] for line in range(first_line, last_line + 1)
        if line <= len(source_lines) and "#" in source_lines[line - 1])   # pass  # kept for old migrations
    return PLACEHOLDER_DOCSTRING_PATTERN.search(docstring) is not None and all(
        isinstance(statement, ast.Pass) or isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant)
        for statement in body)


def is_lookup_by_value(value):
    """self.groups_dict[data] or [self.groups_dict[item] for item in data]: the chosen key looked up in a mapping
    (a missing key raises), not self.cleaned_data["email"] read back as it came."""
    if isinstance(value, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
        value = value.elt
    return isinstance(value, ast.Subscript) and isinstance(subscript_index(value), ast.Name) \
        and "cleaned_data" not in attribute_chain(value.value)


def is_stub_or_normalizer(function_node, class_node, file_path, source_lines):
    """A validator that is not meant to refuse: a property (clean_repo of a model), a method of a fake or stub
    driver (nova/virt/fake.py, StubDisk.validate), a body with a comment that says it is disabled on purpose, a
    pydantic before-validator (mode="before", pre=True) that only shapes the input for the type check that runs
    after it, and a clean_<field>/validate_<field> hook whose returns transform the value (strip, upper, split, join):
    Django and DRF use them to normalise."""
    decorators = [attribute_chain(item.func if isinstance(item, ast.Call) else item) for item in function_node.decorator_list]
    if any(chain[-1:] and chain[-1] in ("property", "cached_property", "setter") for chain in decorators):
        return True
    if STUB_NAME_PATTERN.search(os.path.basename(file_path)) or class_node is not None and \
            STUB_NAME_PATTERN.search(class_node.name):
        return True
    first_line, last_line = node_line_range(function_node)
    if any(STUB_COMMENT_PATTERN.search(source_lines[line - 1]) for line in range(first_line, last_line + 1)
           if line <= len(source_lines)):
        return True
    if is_decorator_factory(function_node) or is_placeholder_body(function_node, source_lines):
        return True
    for decorator in function_node.decorator_list:
        if isinstance(decorator, ast.Call) and called_name(decorator) in (
                "field_validator", "model_validator", "validator", "root_validator", "field_serializer"):
            mode = keyword_value(decorator, "mode")
            if isinstance(mode, ast.Constant) and mode.value in BEFORE_VALIDATOR_MODES or \
                    is_true_constant(keyword_value(decorator, "pre")):
                return True
    if class_node is not None and function_node.name.startswith(("clean_", "validate_")):
        returns = [node for node in own_nodes(function_node) if isinstance(node, ast.Return) and node.value is not None]
        transforms = [node for node in returns if any(
            isinstance(item, ast.Call) and called_name(item) in PURE_METHODS | {"join", "split", "sub", "str"}
            for item in ast.walk(node.value))]
        if returns and transforms:
            return True   # return self.cleaned_data["code"].strip().upper(): the field value normalised
        if returns and all(is_lookup_by_value(node.value) for node in returns):
            return True   # return self.groups_dict[data]: the chosen key turned into its object
        if any(isinstance(node, ast.Assign) and any(isinstance(item, ast.Call) and called_name(item) in PURE_METHODS
                                                     | {"join", "split", "sub"} for item in ast.walk(node.value))
               for node in own_nodes(function_node)) and returns:
            return True   # value = value.strip(); return value
    return False


def declared_field(class_node, field_name):
    for statement in class_node.body:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Name) \
                and statement.targets[0].id == field_name and isinstance(statement.value, ast.Call):
            return statement.value
    return None


def field_constrains_itself(field_call):
    """A serializer field whose own type or arguments already refuse bad values (EmailField, max_value=...)."""
    if called_name(field_call) not in UNCONSTRAINED_FIELD_CLASSES:
        return True
    if any(keyword.arg in FIELD_CONSTRAINT_KEYWORDS for keyword in field_call.keywords):
        return True
    child = keyword_value(field_call, "child")
    return isinstance(child, ast.Call) and field_constrains_itself(child)


def has_range_pair(class_node):
    """The serializer has fields that make a range together: date_from and date_to, start and end."""
    names = {target.id for statement in class_node.body if isinstance(statement, ast.Assign)
             for target in statement.targets if isinstance(target, ast.Name)}
    for statement in class_node.body:
        if isinstance(statement, ast.ClassDef) and statement.name == "Meta":
            names |= {item.value for node in ast.walk(statement) if isinstance(node, (ast.List, ast.Tuple))
                      for item in node.elts if is_literal_text(item)}
    words = [set(name.lower().split("_")) for name in names]
    return any(any(first in word for word in words) and any(second in word for word in words)
               for first, second in RANGE_FIELD_PAIRS)


def pair_checked_by_field_hook(class_node):
    """A validate_<field> hook of the class raises and reads the other field of a range pair (validate_to_tag reads
    attrs.get("from_tag") and raises): the pair is checked there, validate() may only fill defaults."""
    for statement in class_node.body:
        if not (isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and statement.name.startswith("validate_")
                and any(isinstance(node, ast.Raise) for node in ast.walk(statement))):
            continue
        own_words = set(statement.name[len("validate_"):].lower().split("_"))
        read_words = set()
        for node in ast.walk(statement):
            text = node.value if is_literal_text(node) else node.attr if isinstance(node, ast.Attribute) else ""
            read_words |= set(text.lower().split("_")) if text.isidentifier() else set()
        if any(first in own_words and second in read_words or second in own_words and first in read_words
               for first, second in RANGE_FIELD_PAIRS):
            return True
    return False


def is_overridden_hook_stub(function_node, class_node, repository_index):
    """A documented stub of a base class ("Override in subclasses", then return None or its input) whose name other
    classes of the repository define too: the subclasses do the checking, the stub lets everything pass on purpose."""
    if class_node is None or repository_index is None:
        return False
    body = body_without_docstring(function_node)
    parameters = [name for name in parameter_names(function_node) if name not in ("self", "cls")]
    is_pass_through = not body or len(body) == 1 and (
        isinstance(body[0], ast.Pass) or isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)
        or isinstance(body[0], ast.Return) and (body[0].value is None or is_none_constant(body[0].value)
                                                or isinstance(body[0].value, ast.Name)
                                                and body[0].value.id in parameters))
    if ast.get_docstring(function_node) is None and not is_pass_through or len(body) > 1:
        return False   # def validate(self, attrs): return attrs, or only a docstring: the default subclasses override
    if ast.get_docstring(function_node) is not None and is_pass_through and re.search(
            r"(?i)mixin$|^(base|abstract)|base$", class_node.name):
        return True   # ValidationMixin.validate_model_deletion: the documented hook plugins override
    own_name = class_node.name + "." + function_node.name
    return any(symbol[0] == "def" and symbol[1].endswith("." + function_node.name) and symbol[1] != own_name
               for entry in repository_index.entries_by_file.values() for symbol in entry.get("symbols", []))


def returns_instance_value(function_node, field_name):
    """clean_client_id(self): return self.instance.client_id (or self.client_id): the stored value of a field nothing
    changes here, kept as it is."""
    body = body_without_docstring(function_node)
    if len(body) == 1 and isinstance(body[0], ast.Return) and body[0].value is not None \
            and attribute_chain(body[0].value) in (["self", "instance", field_name], ["self", field_name]):
        return True
    return keeps_stored_or_submitted(function_node, field_name)


def keeps_stored_or_submitted(function_node, field_name):
    """if self.disabled: return self.instance.value; return self.cleaned_data["value"]: each return is the stored
    value (a read-only field keeps it) or the submitted value unchanged; there is no value here to refuse."""
    stored_chains = (["self", "instance", field_name], ["self", field_name])
    kinds = set()
    for node in own_nodes(function_node):
        if not isinstance(node, ast.Return):
            continue
        value = node.value
        if isinstance(value, ast.IfExp) and isinstance(value.orelse, ast.Constant) and value.orelse.value is None:
            value = value.body   # self.instance.value if self.instance else None
        if value is not None and attribute_chain(value) in stored_chains:
            kinds.add("stored")
        elif isinstance(value, ast.Subscript) and attribute_chain(value.value) == ["self", "cleaned_data"] \
                and is_literal_text(subscript_key(value)) and subscript_key(value).value == field_name:
            kinds.add("submitted")
        else:
            return False
    return "stored" in kinds


def calls_parent_version(function_node):
    """value = super().clean(value): the parent class checks the value, this override only adds a conversion."""
    return any(isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == function_node.name
               and isinstance(node.func.value, ast.Call) and called_name(node.func.value) == "super"
               for node in own_nodes(function_node))


def removes_items(function_node):
    """value.pop(key) or del value[key] on a parameter: the validator strips items from what it got."""
    parameters = set(parameter_names(function_node)) - {"self", "cls"}
    for node in own_nodes(function_node):
        if isinstance(node, ast.Delete) and any(attribute_chain(target)[:1] and attribute_chain(target)[0] in parameters
                                                or isinstance(target, ast.Subscript) and attribute_chain(target.value)[:1]
                                                and attribute_chain(target.value)[0] in parameters
                                                for target in node.targets):
            return True
        if isinstance(node, ast.Call) and called_name(node) == "pop" and isinstance(node.func, ast.Attribute):
            root = node.func.value.value if isinstance(node.func.value, ast.Subscript) else node.func.value
            if attribute_chain(root)[:1] and attribute_chain(root)[0] in parameters:
                return True
    return False


def returns_own_value_only(function_node, field_name):
    """Every return of clean_<field> gives back self.cleaned_data[field] (or .get(field)) as it came: the hook
    is a no-op that looks like a check, not a normalizer."""
    def is_own_value(node):
        if isinstance(node, ast.Subscript) and attribute_chain(node.value) == ["self", "cleaned_data"]:
            return is_literal_text(node.slice) and node.slice.value == field_name
        if isinstance(node, ast.Call) and called_name(node) == "get" and node.args \
                and attribute_chain(node.func)[:2] == ["self", "cleaned_data"]:
            return is_literal_text(node.args[0]) and node.args[0].value == field_name
        return False
    assigned = {node.targets[0].id: node.value for node in ast.walk(function_node) if isinstance(node, ast.Assign)
                and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)}
    returns = [node.value for node in ast.walk(function_node) if isinstance(node, ast.Return)]
    return bool(returns) and all(value is not None and (is_own_value(value) or isinstance(value, ast.Name)
                                                         and is_own_value(assigned.get(value.id)))
                                 for value in returns)


def check_empty_validators(file_path, syntax_tree, changed_lines, findings, repository_index=None):
    """VALIDATOR_CHECKS_NOTHING: a validator the branch added or changed that refuses nothing."""
    referenced = validator_references(syntax_tree)
    classes = {}
    for class_node in ast.walk(syntax_tree):
        if isinstance(class_node, ast.ClassDef):
            for statement in class_node.body:
                classes[id(statement)] = class_node
    source_lines = source_lines_of(read_text(file_path))
    for _, function_node in changed_functions(syntax_tree, changed_lines):
        name = function_node.name
        class_node = classes.get(id(function_node))
        if is_overridden_hook_stub(function_node, class_node, repository_index) or calls_parent_version(function_node) \
                or is_stub_or_normalizer(function_node, class_node, file_path, source_lines):
            continue
        if class_node is not None and name.startswith("clean_") and len(parameter_names(function_node)) > 1:
            continue   # clean_line_item(self, line): Django calls clean_<field>(self) only; this is a helper
        if VALIDATOR_NAME_PATTERN.search(name) and is_validator_without_check(function_node):
            findings.add(CHECK, file_path, function_node.lineno, "VALIDATOR_CHECKS_NOTHING",
                         "{} checks nothing: it only returns its input (maybe converted) or None, so every value passes "
                         "and the callers trust a check that is not there.".format(name),
                         "write the check (raise ValidationError or return False for a bad value), or delete the function "
                         "and its calls", sub_rule="returns-input-only")
            continue
        is_hook = class_node is not None and CLEAN_HOOK_PATTERN.match(name)
        is_field_hook = class_node is not None and name.startswith("validate_")
        is_field_validator = class_node is None and (name in referenced or VALIDATOR_NAME_PATTERN.search(name)
                                                     and name.startswith(("validate", "_validate")))
        if not (is_hook or is_field_hook or is_field_validator) or not refuses_nothing(function_node):
            continue
        if is_hook and name.startswith("clean_") and returns_instance_value(function_node, name[len("clean_"):]):
            continue
        if is_hook and name.startswith("clean_") and not returns_own_value_only(function_node, name[len("clean_"):]):
            continue   # return [self.cleaned_data["lang"]], return self.ip.hostname when locked: it shapes the value
        if is_field_hook and removes_items(function_node):
            continue   # settings.pop("backend_setting"): the hook drops what must not be stored, on purpose
        if is_field_hook:
            field_call = declared_field(class_node, name[len("validate_"):])
            if field_call is None or field_constrains_itself(field_call):
                continue   # the field itself refuses bad values, or it comes from the model
        if is_hook and name == "clean" and any(base.endswith("Model") for base in class_base_names(class_node)) \
                and only_normalizes_own_fields(function_node):
            continue   # Model.clean that rewrites its own fields (lower(), strip())
        if is_hook and name == "validate" and (not has_range_pair(class_node) or pair_checked_by_field_hook(class_node)):
            continue   # nothing to check between the fields, or validate_to_tag already compares it with from_tag
        hint = "raise ValidationError for the values the task forbids (range, order, allowed set), or move the " \
               "normalization out of the validator"
        if is_field_validator:
            findings.add(CHECK, file_path, function_node.lineno, "VALIDATOR_CHECKS_NOTHING",
                         "{} never raises: used in validators=[...], Django and DRF ignore what it returns, so every "
                         "value passes; a caller that trusts its name gets no check either.".format(name), hint,
                         sub_rule="validator-never-raises")
        else:
            findings.add(CHECK, file_path, function_node.lineno, "VALIDATOR_CHECKS_NOTHING",
                         "{} never raises ValidationError: it only fills or normalizes values, so a wrong or "
                         "inconsistent value passes the validation.".format(name), hint, sub_rule="hook-never-raises")


def option_parameters(function_node):
    """(argument node, position or None for keyword-only) of parameters with a default of True, False or None: a
    switch; a number or a text default (max_size=1024) is a value the code compares with, not a dead branch."""
    arguments = function_node.args
    positional = list(getattr(arguments, "posonlyargs", [])) + list(arguments.args)
    with_defaults = positional[len(positional) - len(arguments.defaults):]
    options = [(argument, positional.index(argument), default)
               for argument, default in zip(with_defaults, arguments.defaults)]
    options += [(argument, None, default) for argument, default in zip(arguments.kwonlyargs, arguments.kw_defaults)
                if default is not None]
    return [(argument, position, default.value) for argument, position, default in options
            if isinstance(default, ast.Constant) and any(default.value is value for value in OPTION_DEFAULT_VALUES)]
            # "is": min_length=1 equals True, but it is a boundary the code compares with, not a switch


def condition_line_using(function_node, name):
    """Line of the first if/elif/while/conditional expression whose test reads the name; 0 when none or when the
    function assigns the name (now = now or timezone.now(): the test reads the computed value)."""
    if any(isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Store)
           for node in own_nodes(function_node)):
        return 0
    lines = [node.lineno for node in own_nodes(function_node) if isinstance(node, (ast.If, ast.IfExp, ast.While))
             and any(isinstance(item, ast.Name) and item.id == name for item in ast.walk(node.test))]
    return min(lines) if lines else 0


class CallsInOrder:
    """[(file, call)] of a name, read file after file as far as somebody asks: most options are passed in one of the first files, and a name like get is written in
    thousands. is_open: the name is used in a way this cannot follow; then nothing after that place is read."""

    def __init__(self, name, read):
        self._name, self._read, self._files = name, read, iter(sorted({use[0] for use in name_uses(name)}))
        self.found, self.is_open = [], False

    def __iter__(self):
        position = 0
        while True:
            while position < len(self.found):
                yield self.found[position]
                position += 1
            file_path = None if self.is_open else next(self._files, None)
            if file_path is None:
                return
            syntax_tree = parsed_repository_file(file_path)
            if syntax_tree is not None:
                calls = self._read(self._name, file_path, syntax_tree)
                self.is_open = calls is None
                self.found += calls or ()
            else:
                self.is_open = file_path.endswith(".py")


CALLS_KEPT = 16   # the options of one function are asked for one after another


@holds_nodes
@functools.lru_cache(maxsize=CALLS_KEPT)   # one search per name: a function with many options asks for each
def calls_of_function(function_name):
    """The calls of the function in the repository; open when it is also used without a call (callback) or
    named as text in the arguments of a call (a loader that finds it by name)."""
    return CallsInOrder(function_name, calls_in_file)


def calls_in_file(function_name, file_path, syntax_tree):
    names = tree_names(syntax_tree)
    calls = [(file_path, node) for node in names.calls_by_name.get(function_name, ())]
    called_nodes = {id(node.func) for _, node in calls}
    if any(id(node) not in called_nodes for node in names.references_by_name.get(function_name, ())) \
            or function_name in names.text_arguments:   # loader("module", "name")(...): called by its name as text
        return None
    for alias in {alias.asname for node in ast.walk(syntax_tree) if isinstance(node, ast.ImportFrom)
                  for alias in node.names if alias.name == function_name and alias.asname}:
        calls += [(file_path, node) for node in names.calls_by_name.get(alias, ())]   # import f as g; g(...)
    return calls


def own_module_calls(calls, file_path, function_node):
    """For a module function, the calls of it: Models.get_models() of another class is not get_models() of
    discovery.py; module.get_models() and a plain or imported get_models() are."""
    if parameter_names(function_node)[:1] in (["self"], ["cls"]) or not is_module_function(file_path, function_node):
        yield from calls
        return
    module_name = module_stem(file_path)
    for caller_file, call_node in calls:
        if isinstance(call_node.func, ast.Attribute):
            syntax_tree = parsed_repository_file(caller_file)
            imported = imported_names(syntax_tree) if syntax_tree is not None else {}
            if resolved_receiver(call_node.func.value, imported)[-1:] != [module_name]:
                continue
        yield caller_file, call_node


def call_passes(call_node, position, parameter_name, is_method):
    if any(keyword.arg in (None, parameter_name) for keyword in call_node.keywords):
        return True
    if any(isinstance(argument, ast.Starred) for argument in call_node.args):
        return True
    if position is None:
        return False
    passed_position = position - 1 if is_method and isinstance(call_node.func, ast.Attribute) else position
    return len(call_node.args) > passed_position


PROTOCOL_METHODS = {"seek", "read", "write", "has_perm", "has_module_perms", "process_lhs", "process_rhs", "as_sql", "get_queryset", "to_python", "deconstruct", "emit"}
DOCUMENTED_WITHIN = 800   # characters from the name of a function to its parameter in a text about it


def is_open_to_others(file_path, function_node):
    """Written to be called from elsewhere: samples and helpers for tests, a method the protocol of a library names."""
    return TEACHING_PATH_PATTERN.search(file_path) is not None or function_node.name in PROTOCOL_METHODS and parameter_names(function_node)[:1] == ["self"]


def is_passed_in_migration(function_name, parameter_name):
    """Migrations are no callers for the other rules, and still they run."""
    named = (run_git(["grep", "-l", "-I", "-w", "-F", "-e", function_name, "--", "*.py"]) or "").split("\n")
    trees = [parsed_repository_file(path) for path in named if MIGRATION_FILE_PATTERN.search(path)]
    return any(keyword.arg == parameter_name for tree in trees if tree is not None for call in tree_names(tree).calls_by_name.get(function_name, []) for keyword in call.keywords)


def is_offered_option(file_path, function_name, parameter_name):
    """The documentation of the project tells about the parameter, or a function of another module has the same name and the same parameter: copies of one helper that are
    kept alike."""
    pattern = re.compile(r"\b{}\b.{{0,{}}}?\b{}\b".format(re.escape(function_name), DOCUMENTED_WITHIN, re.escape(parameter_name)), re.DOTALL)
    named = (run_git(["grep", "-l", "-I", "-w", "-F", "-e", function_name, "--", "*.md", "*.mdx", "*.rst", "*.ipynb"]) or "").split("\n")
    if any(pattern.search(read_text(path) or "") for path in named if path and "changelog" not in path.lower()):
        return True
    trees = [parsed_repository_file(path) for path in {use[0] for use in name_uses(function_name)} - {file_path} if path.endswith(".py") and not is_test_file(path)]
    return any(node.name == function_name and parameter_name in parameter_names(node) for tree in trees if tree is not None
               for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)))


def is_word_of_family(file_path, function_node, parameter_name):
    """The signature is not of this function alone: another function of the module with half of its words has the same optional parameter (install_agents(home=None),
    uninstall_agents(home=None)), or the package gives the function or its class out, so its options are what the package offers."""
    tree, words = parsed_repository_file(file_path), set(function_node.name.strip("_").split("_"))
    if tree is None:
        return False
    if any(len(words & set(node.name.strip("_").split("_"))) * 2 >= len(words) and parameter_name in {option.arg for option, _, _ in option_parameters(node)} for node in ast.walk(tree)
           if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.lineno != function_node.lineno):
        return True
    owners = [node.name for node in tree.body if isinstance(node, ast.ClassDef) and any(item.lineno == function_node.lineno for item in node.body)]
    return is_given_out(file_path, [function_node.name, *owners])


@functools.lru_cache(maxsize=None)
def library_signatures(module_name):
    """{function of a standard module: the names of its parameters}, read from its source: an import would run a file of the reviewed project with the same name."""
    place = os.path.join(sysconfig.get_path("stdlib"), *module_name.split("."))
    text = next((read_text(path) for path in (place + ".py", os.path.join(place, "__init__.py")) if os.path.isfile(path)), None)
    tree = parse_python(text) if text else None
    return {node.name: parameter_names(node) for node in tree.body if isinstance(node, ast.FunctionDef)} if tree is not None else {}


def is_signature_of_library(file_path, function_node, parameter_name):
    """create_connection(address, timeout=None, *, all_errors=False) in a file that imports socket: it stands in for the function of the library, whose callers pass what
    the library lets them. An option of its own that the library does not know is still the project's."""
    tree, own = parsed_repository_file(file_path), set(parameter_names(function_node))
    modules = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names} | {
        node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module and not node.level} if tree is not None else ()
    known = (library_signatures(name).get(function_node.name, ()) for name in sorted(modules) if name.partition(".")[0] in sys.stdlib_module_names)
    return any(parameter_name in names and len(own.intersection(names)) * 2 > len(own) for names in known)


def report_option_never_passed(file_path, function_node, argument, position, condition_line, form, findings):
    """OPTION_NEVER_PASSED when no call in the repository passes the parameter."""
    all_calls = calls_of_function(function_node.name)
    is_method = parameter_names(function_node)[:1] in (["self"], ["cls"])
    calls = []
    for caller_file, call_node in own_module_calls(all_calls, file_path, function_node):
        if call_passes(call_node, position, argument.arg, is_method):
            return
        calls.append((caller_file, call_node))
    if all_calls.is_open or not calls:
        return
    if form.endswith("-branch") and (any(keyword.arg == argument.arg for _, call_node in all_calls.found for keyword in call_node.keywords)
                                     or is_passed_in_migration(function_node.name, argument.arg)):
        return   # package.create_account(middle_name=...): the way from there to this function is not known
    if form.endswith("-branch") and all(is_test_file(caller_file) for caller_file, _ in calls):
        form = form[:-len("-branch")]   # the program calls it in a way nobody sees: by its name, from a table
    if form == "switch-branch" and (is_copied_code(file_path) or is_word_of_family(file_path, function_node, argument.arg)):
        form = "switch"
    if form.endswith("-branch") and is_signature_of_library(file_path, function_node, argument.arg):
        form = form[:-len("-branch")]
    if form.endswith("-branch") and is_offered_option(file_path, function_node.name, argument.arg):
        form = "off-value" if form == "off-value-branch" else "switch"
    callers = [(caller_file, call_node.lineno, "") for caller_file, call_node in calls]
    findings.add(CHECK, file_path, argument.lineno, "OPTION_NEVER_PASSED",
                 "parameter {} of {}, read at line {}: no caller passes it ({}), so it is always the default and "
                 "the code for other values never runs.".format(argument.arg, function_node.name, condition_line,
                                                                describe_callers(callers)),
                 "pass it where the task needs it, or remove the parameter and the branch",
                 sub_rule=sub_rule_of("OPTION_NEVER_PASSED", form))


def valued_parameters(function_node):
    """(argument, position or None, default) of parameters whose default is 0 or '' (week_start=0): off by default."""
    arguments = function_node.args
    positional = list(getattr(arguments, "posonlyargs", [])) + list(arguments.args)
    with_defaults = positional[len(positional) - len(arguments.defaults):]
    pairs = [(argument, positional.index(argument), default) for argument, default in zip(with_defaults, arguments.defaults)]
    pairs += [(argument, None, default) for argument, default in zip(arguments.kwonlyargs, arguments.kw_defaults)
              if default is not None]
    return [(argument, position, default.value) for argument, position, default in pairs if isinstance(default, ast.Constant)
            and not isinstance(default.value, bool) and default.value in (0, "")]
            # 0 or '' makes the code that reads it do nothing (x - week_start): a switch; batch_size=500 is a value


def result_with_default(test, name, default):
    """What the condition gives when the parameter keeps its default (0 or ''): True, False or None (other values decide:
    value < minimum)."""
    if isinstance(test, ast.Name) and test.id == name:
        return bool(default)
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        result = result_with_default(test.operand, name, default)
        return None if result is None else not result
    if isinstance(test, ast.BoolOp):
        results = [result_with_default(item, name, default) for item in test.values]
        decisive = isinstance(test.op, ast.Or)   # one True decides an or, one False an and
        return decisive if decisive in results else None if None in results else not decisive
    if not isinstance(test, ast.Compare) or len(test.ops) != 1:
        return None
    left, operator, right = test.left, test.ops[0], test.comparators[0]
    if not (isinstance(left, ast.Name) and left.id == name):
        return None
    if isinstance(right, ast.Name) and right.id.isupper():   # depth > MAXIMUM_DEPTH: 0 is over no limit
        return False if isinstance(operator, (ast.Gt, ast.GtE)) else None
    try:
        value = ast.literal_eval(right)
        return bool(COMPARISONS[type(operator)](default, value)) if type(operator) in COMPARISONS else None
    except (ValueError, TypeError):
        return None


COMPARISONS = {ast.Eq: lambda left, right: left == right, ast.NotEq: lambda left, right: left != right,
               ast.Gt: lambda left, right: left > right, ast.GtE: lambda left, right: left >= right,
               ast.Lt: lambda left, right: left < right, ast.LtE: lambda left, right: left <= right,
               ast.In: lambda left, right: left in right, ast.NotIn: lambda left, right: left not in right,
               ast.Is: lambda left, right: left is right, ast.IsNot: lambda left, right: left is not right}


def dead_branches(function_node, name, default):
    """[(line of the condition, first and last line of the branch)] that never run while no call passes the parameter: the condition is
    false for the default alone, or true with an else. Nothing when the function assigns the name."""
    if not condition_line_using(function_node, name):
        return []
    found = []
    for node in own_nodes(function_node):
        if isinstance(node, (ast.If, ast.IfExp, ast.While)):
            result = result_with_default(node.test, name, default)
            dead = node.body if result is False else node.orelse if result else None
            if dead:
                nodes = dead if isinstance(dead, list) else [dead]
                found.append((node.lineno, nodes[0].lineno, nodes[-1].end_lineno))
    for node in [function_node, *own_nodes(function_node)]:
        for block in (getattr(node, field, None) for field in ("body", "orelse", "finalbody")):
            for statement, after in zip(block, block[1:]) if isinstance(block, list) else ():
                if isinstance(statement, ast.If) and not statement.orelse and isinstance(statement.body[-1], (ast.Return, ast.Raise)) \
                        and result_with_default(statement.test, name, default):   # if strip: return text.strip(); the lines after it wait for strip=False
                    found.append((statement.lineno, after.lineno, block[-1].end_lineno))
    return sorted(found)


def line_of_dead_branch(function_node, name, default):
    """Line of the first condition with a branch that never runs with the default; 0 when none."""
    return min((line for line, _, _ in dead_branches(function_node, name, default)), default=0)


def first_read_line(function_node, name):
    lines = [node.lineno for node in own_nodes(function_node)
             if isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Load)]
    return min(lines) if lines else 0


def keyword_options(function_node):
    """(name, line) of options read from **kwargs: kwargs.get('dry_run'), kwargs.pop('compact', False)."""
    kwarg = function_node.args.kwarg.arg if function_node.args.kwarg is not None else ""
    if not kwarg:
        return []
    options = []
    for node in own_nodes(function_node):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("get", "pop") \
                and isinstance(node.func.value, ast.Name) and node.func.value.id == kwarg and node.args \
                and is_literal_text(node.args[0]):
            options.append((node.args[0].value, node.lineno))
    return options


def required_keyword_options(function_node):
    """Options popped from **kwargs with no default: client = kwargs.pop("client"). The code cannot run without them, so
    something passes them even when no call by name does: a decorator that injects the option (@sts_client("acm") sets
    kwargs["client"]), get_form_kwargs() of a view, a router that builds the kwargs. Not a pop guarded by
    'x' in kwargs or 'x' not in kwargs, nor one in a try that catches KeyError: that one is optional."""
    kwarg = function_node.args.kwarg.arg if function_node.args.kwarg is not None else ""
    if not kwarg:
        return set()
    guarded = {node.left.value for node in own_nodes(function_node)
               if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], (ast.In, ast.NotIn))
               and is_literal_text(node.left) and isinstance(node.comparators[0], ast.Name)
               and node.comparators[0].id == kwarg}
    in_key_error_try = {id(inner) for node in own_nodes(function_node) if isinstance(node, ast.Try)
                        and any(handler.type is not None and re.search(r"'(?:KeyError|LookupError)'", ast.dump(handler.type))
                                for handler in node.handlers)   # except Exception around the whole body is no guard
                        for statement in node.body for inner in ast.walk(statement)}
    return {node.args[0].value for node in own_nodes(function_node)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "pop"
            and isinstance(node.func.value, ast.Name) and node.func.value.id == kwarg and len(node.args) == 1
            and not node.keywords and is_literal_text(node.args[0]) and id(node) not in in_key_error_try} - guarded


def parent_keyword_options(function_node):
    """Options read with kwargs.get() and left in kwargs that go on to super().__init__(**kwargs): an option of the
    parent class (validators= of a model field, passed by field definitions and migrations), not one of its own."""
    kwarg = function_node.args.kwarg.arg if function_node.args.kwarg is not None else ""
    forwarded = kwarg and any(
        isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Call)
        and called_name(node.func.value) == "super" and any(
            keyword.arg is None and isinstance(keyword.value, ast.Name) and keyword.value.id == kwarg
            for keyword in node.keywords) for node in own_nodes(function_node))
    if not forwarded:
        return set()
    popped = {node.args[0].value for node in own_nodes(function_node) if isinstance(node, ast.Call)
              and isinstance(node.func, ast.Attribute) and node.func.attr == "pop"
              and isinstance(node.func.value, ast.Name) and node.func.value.id == kwarg
              and node.args and is_literal_text(node.args[0])}
    return {name for name, _ in keyword_options(function_node)} - popped


def is_graphql_resolver(function_node):
    """resolve_<field>(root, info, ...): graphene and strawberry call it with the arguments of the query."""
    return function_node.name.startswith("resolve_") and "info" in parameter_names(function_node)[:3]


def defaulted_keyword_options(function_node):
    """Options only given a default before kwargs go on: kwargs["max_length"] = kwargs.get("max_length", 200) or
    kwargs.setdefault("max_length", 200). The value is the parent's option; no code of this class reads it."""
    kwarg = function_node.args.kwarg.arg if function_node.args.kwarg is not None else ""
    names = set()
    for node in own_nodes(function_node) if kwarg else []:
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "setdefault" \
                and isinstance(node.func.value, ast.Name) and node.func.value.id == kwarg and node.args \
                and is_literal_text(node.args[0]):
            names.add(node.args[0].value)
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Subscript) \
                and isinstance(node.targets[0].value, ast.Name) and node.targets[0].value.id == kwarg:
            key = subscript_index(node.targets[0])
            if is_literal_text(key):
                names.add(key.value)
    return names


OPTION_LIST_NAME_PATTERN = re.compile(r"(?:KWARGS|ARGS|OPTIONS|PARAMS|KEYS)(?:_|$)")


@functools.lru_cache(maxsize=None)
def is_option_passed_by_name(option):
    """The option is written as text where options are collected and passed on as **dict: a string of a
    module-level constant tuple or list of options (LIST_SERIALIZER_KWARGS = ('allow_empty', 'min_length')), or a key of a dict
    a function returns (a social-auth pipeline step: return {"clean_username": name})."""
    output = run_git(["grep", "-l", "-I", "-F", "-e", "'{}'".format(option), "-e", '"{}"'.format(option),
                      "--", "*.py"]) or ""
    for file_path in filter(None, output.split("\n")):
        syntax_tree = parsed_repository_file(file_path)
        if syntax_tree is None:
            continue
        for node in syntax_tree.body:
            if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id.isupper()
                                                    and OPTION_LIST_NAME_PATTERN.search(target.id)
                                                    for target in node.targets) \
                    and isinstance(node.value, (ast.Tuple, ast.List, ast.Set)) \
                    and any(is_literal_text(item) and item.value == option for item in node.value.elts):
                return True
        for node in ast.walk(syntax_tree):
            if isinstance(node, ast.Return) and isinstance(node.value, ast.Dict) \
                    and any(key is not None and is_literal_text(key) and key.value == option for key in node.value.keys):
                return True
    return False


WRAPPING_ONLY_DECORATORS = {"lru_cache", "cache", "cached", "wraps", "retry", "contextmanager", "timeout"}


def queue_option_never_passed(file_path, syntax_tree, base_syntax_tree, changed_lines, deferred_checks):
    """OPTION_NEVER_PASSED candidates: a parameter with a default the branch added and the code reads, or an option
    the branch reads from **kwargs. Not in samples and examples: a demo shows the other values of an API on purpose."""
    if EXAMPLE_COPY_PATH_PATTERN.search(file_path):
        return
    base_functions = {name: node for name, node, _ in iterate_functions(base_syntax_tree)} \
        if base_syntax_tree is not None else {}
    classes = {id(statement): node for node in ast.walk(syntax_tree) if isinstance(node, ast.ClassDef)
               for statement in node.body}
    for qualified_name, function_node in changed_functions(syntax_tree, changed_lines):
        base_function = base_functions.get(qualified_name)
        if function_node.name == "__init__" and id(function_node) in classes:
            base_options = {name for name, _ in keyword_options(base_function)} if base_function is not None else set()
            base_options |= parent_keyword_options(function_node) | defaulted_keyword_options(function_node) \
                | required_keyword_options(function_node)
            for name, line in keyword_options(function_node):
                if name not in base_options and line in changed_lines:
                    deferred_checks.append(functools.partial(
                        report_keyword_option_never_passed, file_path, classes[id(function_node)].name, name, line))
            continue
        if function_node.name in FRAMEWORK_METHOD_NAMES or function_node.name.startswith("__") \
                or is_view_handler(function_node):   # an @action: the router passes kwargs (format=, pk=)
            continue
        if is_graphql_resolver(function_node):
            continue   # resolve_url(root, info, *, size=None): GraphQL passes the field arguments of the query
        if any(decorator_name(decorator) == "receiver" for decorator in function_node.decorator_list):
            continue   # a signal receiver: signal.send(sender, lazy=True) passes its options, not a call by name
        if any(isinstance(decorator, ast.Call) and decorator.keywords and decorator_name(decorator) not in
               WRAPPING_ONLY_DECORATORS for decorator in function_node.decorator_list):
            continue   # @registry.register(namespace=...), @app.get(path, ...): the framework calls it with user input
        wizard_class = classes.get(id(function_node))
        is_wizard_hook = wizard_class is not None and any(
            base.endswith("WizardView") for base in class_base_names(wizard_class))   # formtools passes step=
        base_parameters = set(parameter_names(base_function)) if base_function is not None else set()
        if is_wizard_hook:
            base_parameters.add("step")
        candidates = []
        for argument, position, default in option_parameters(function_node):
            branch_line = 0 if is_published_module(file_path) or is_open_to_others(file_path, function_node) else line_of_dead_branch(function_node, argument.arg, default)
            candidates.append((argument, position, branch_line or condition_line_using(function_node, argument.arg),
                               "switch-branch" if branch_line else "switch"))
        for argument, position, default in valued_parameters(function_node):
            branch_line = 0 if is_open_to_others(file_path, function_node) else line_of_dead_branch(function_node, argument.arg, default)
            candidates.append((argument, position, branch_line or first_read_line(function_node, argument.arg),
                               "off-value-branch" if branch_line else "off-value"))
        for argument, position, use_line, form in candidates:
            if argument.arg in base_parameters or not use_line or argument.lineno not in changed_lines:
                continue
            deferred_checks.append(functools.partial(
                report_option_never_passed, file_path, function_node, argument, position, use_line, form))
        base_options = {name for name, _ in keyword_options(base_function)} if base_function is not None else set()
        base_options |= required_keyword_options(function_node)
        for name, line in keyword_options(function_node):
            if name not in base_options and line in changed_lines:
                deferred_checks.append(functools.partial(
                    report_keyword_option_never_passed, file_path, function_node.name, name, line))


SERIALIZER_CLASS_REFERENCE_NAMES = {"serializer_class", "get_serializer_class"}


@holds_nodes
@functools.lru_cache(maxsize=CALLS_KEPT)   # one search per name: a function with many options asks for each
def construction_calls(name):
    """Calls that create or call name: Name(...), and get_serializer(...) of views whose serializer_class is name;
    open when name is also passed around in a way this cannot follow (a subclass, an argument)."""
    return CallsInOrder(name, constructions_in_file)


def constructions_in_file(name, file_path, syntax_tree):
    names = tree_names(syntax_tree)
    calls = [(file_path, node) for node in names.calls_by_name.get(name, ())]
    name_nodes = [node for node in names.references_by_name.get(name, ()) if isinstance(node, ast.Name)]
    parents = build_parent_map(syntax_tree) if name_nodes else {}
    as_serializer_class = False
    for node in name_nodes:   # Name and Call nodes are apart: a call above adds nothing here, the order is kept
        if not isinstance(parents.get(node), ast.Call) \
                and not isinstance(parents.get(node), (ast.Import, ast.ImportFrom, ast.alias)):
            parent = parents.get(node)
            targets = [target.id for target in getattr(parent, "targets", []) if isinstance(target, ast.Name)]
            enclosing = parent
            while enclosing is not None and not isinstance(enclosing, (ast.FunctionDef, ast.AsyncFunctionDef)):
                enclosing = parents.get(enclosing)
            if set(targets) & SERIALIZER_CLASS_REFERENCE_NAMES or isinstance(parent, ast.keyword) and \
                    parent.arg in SERIALIZER_CLASS_REFERENCE_NAMES or isinstance(parent, ast.Return) and \
                    enclosing is not None and enclosing.name in SERIALIZER_CLASS_REFERENCE_NAMES:
                as_serializer_class = True
            elif isinstance(parent, ast.Call) and node in parent.args or isinstance(parent, ast.ClassDef):
                return None
    if as_serializer_class:   # the view creates it itself, without options, plus its get_serializer(...) calls
        calls.append((file_path, ast.Call(func=ast.Name(id=name, ctx=ast.Load()), args=[], keywords=[], lineno=1)))
        calls += [(file_path, node) for node in names.calls_by_name.get("get_serializer", ())]
    return calls


def report_keyword_option_never_passed(file_path, function_name, option, line_number, findings):
    """OPTION_NEVER_PASSED for an option read from **kwargs that no call passes."""
    calls = construction_calls(function_name)
    if any(any(keyword.arg in (None, option) for keyword in call_node.keywords) for _, call_node in calls) or calls.is_open or not calls.found:
        return
    if is_option_passed_by_name(option):
        return   # LIST_SERIALIZER_KWARGS = (..., 'min_length'), return {"clean_username": name}: passed as **dict
    callers = [(caller_file, call_node.lineno, "") for caller_file, call_node in calls.found]
    findings.add(CHECK, file_path, line_number, "OPTION_NEVER_PASSED",
                 "option {} read from **kwargs of {} at line {}: no call passes {}= ({}), so the code for it never "
                 "runs.".format(option, function_name, line_number, option, describe_callers(callers)),
                 "pass it where the task needs it, or remove the option and its code", sub_rule="kwargs-option")


def return_kind(value):
    if value is None or (isinstance(value, ast.Constant) and value.value is None):
        return NONE_RETURN_KIND
    for node_type, kind in RETURN_KIND_BY_NODE:
        if isinstance(value, node_type):
            return kind
    if isinstance(value, ast.Compare) or (isinstance(value, ast.UnaryOp) and isinstance(value.op, ast.Not)):
        return "bool"
    if isinstance(value, ast.Constant) and type(value.value) in (bool, int, float, str):
        return type(value.value).__name__
    if isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id in RETURN_KIND_BY_CALL:
        return RETURN_KIND_BY_CALL[value.func.id]
    if isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute) and value.func.attr in QUERYSET_RESULT_METHODS:
        return "queryset"
    return OTHER_RETURN_KIND


def annotation_text(node):
    if node is None:
        return ""
    text = node_source(node)
    return TYPING_ALIAS_PATTERN.sub(lambda name_match: name_match.group(1).lower(), text.replace("typing.", ""))


def return_shape(function_node):
    """(is a generator, normalized return annotation, set of return kinds, lines of return and yield)."""
    is_generator, kinds, lines = False, set(), []
    for node in own_nodes(function_node):
        if isinstance(node, (ast.Yield, ast.YieldFrom)):
            is_generator = True
            lines.append(node.lineno)
        elif isinstance(node, ast.Return):
            kinds.add(return_kind(node.value))
            lines.append(node.lineno)
    return is_generator, annotation_text(function_node.returns), kinds, lines


def normalized_annotation(annotation):
    """Optional[X], Union[X, None] and X | None are one type; the quotes of a forward reference say nothing."""
    text = "".join(annotation.split()).replace("typing.", "")
    if "Literal[" not in text:
        text = text.replace("'", "").replace('"', "")
    optional = re.fullmatch(r"Optional\[(.+)\]", text)
    if optional:
        text = optional.group(1) + "|None"
    union = re.fullmatch(r"Union\[(.+)\]", text)
    if union:
        text = union.group(1).replace(",", "|")
    return "|".join(sorted(text.split("|")))


def return_changes(base_shape, current_shape):
    """Words for each way the return of a function changed."""
    base_generator, base_annotation, base_kinds, _ = base_shape
    current_generator, current_annotation, current_kinds, _ = current_shape
    changes = []
    if base_generator != current_generator:
        changes.append("is now a generator (yield)" if current_generator else "is no longer a generator")
    base_values, current_values = base_kinds - {NONE_RETURN_KIND}, current_kinds - {NONE_RETURN_KIND}
    known_kinds = OTHER_RETURN_KIND not in base_values | current_values
    same_returns = known_kinds and base_values and base_kinds == current_kinds   # the fix of a stale annotation
    if base_annotation and current_annotation and not same_returns and \
            normalized_annotation(base_annotation) != normalized_annotation(current_annotation):
        changes.append("return annotation {} -> {}".format(base_annotation, current_annotation))
    # every kind it returns now it already returned on another path: the callers handle each of them
    if known_kinds and base_values and base_values != current_values and not (
            current_values and current_kinds <= base_kinds):
        changes.append("returns {} instead of {}".format(", ".join(sorted(current_values)) or NONE_RETURN_KIND,
                                                         ", ".join(sorted(base_values))))
    return changes


TUPLE_RESULT_METHODS = {"get_or_create", "update_or_create"}
OPTIONAL_RESULT_METHODS = {"first", "last"}
MAPPING_RESULT_METHODS = {"aggregate"}
MAPPING_METHODS = {"get", "items", "keys", "values", "copy", "update", "pop", "setdefault"}
MISSING_EXCEPTION_PATTERN = re.compile(r"DoesNotExist|ObjectDoesNotExist|Http404|NotFound|KeyError|LookupError")
TUPLE_CLASS_PATTERN = re.compile(r"namedtuple|NamedTuple|tuple|dict|TypedDict|Mapping")
# uses a caller makes of the value that a new form breaks
USES_BROKEN_BY_FORM = {"mapping": {"unpack", "attribute", "index"}, "tuple": {"key", "attribute", "spread"},
                       "object": {"key", "index", "unpack", "spread"}, "generator": {"len", "index"}}


def tree_classes(syntax_tree):
    """Class name -> its node (the last one of the name) of a syntax tree, found once per tree."""
    classes = getattr(syntax_tree, "_review_classes", None)
    if classes is None:
        classes = {node.name: node for node in ast.walk(syntax_tree) if isinstance(node, ast.ClassDef)}
        syntax_tree._review_classes = classes
    return classes


def return_forms(function_node, syntax_tree):
    """Forms of the values a function returns (mapping, tuple, object, optional, generator, ...) and whether it
    raises when the row is missing (Model.objects.get, get_object_or_404, raise ...DoesNotExist)."""
    classes = tree_classes(syntax_tree) if syntax_tree else {}
    forms, raises_missing = set(), False
    for node in own_nodes(function_node):
        if isinstance(node, (ast.Yield, ast.YieldFrom)):
            forms.add("generator")
        elif isinstance(node, ast.Raise) and node.exc is not None and MISSING_EXCEPTION_PATTERN.search(node_source(node.exc)):
            raises_missing = True
        elif isinstance(node, ast.Call):
            chain = attribute_chain(node.func)
            if chain[-1:] == ["get"] and "objects" in chain or chain[-1:] == [OBJECT_SHORTCUT_NAME]:
                raises_missing = True
    for node in own_nodes(function_node):
        if not isinstance(node, ast.Return):
            continue
        value = node.value
        kind = return_kind(value)
        if kind == NONE_RETURN_KIND:
            forms.add("optional")
        elif kind == "dict":
            forms.add("mapping")
        elif kind in ("tuple", "generator"):
            forms.add(kind)
        elif isinstance(value, ast.Call):
            name = called_name(value)
            chain = attribute_chain(value.func)
            if name in TUPLE_RESULT_METHODS:
                forms.add("tuple")
            elif name in OPTIONAL_RESULT_METHODS:
                forms.add("optional")
            elif name in MAPPING_RESULT_METHODS:
                forms.add("mapping")
            elif name == "get" and "objects" in chain or name in ("create", OBJECT_SHORTCUT_NAME):
                forms.add("object")
            elif isinstance(value.func, ast.Name) and name in classes and not TUPLE_CLASS_PATTERN.search(
                    " ".join(node_source(base) for base in classes[name].bases)
                    + " ".join(node_source(decorator) for decorator in classes[name].decorator_list)):
                forms.add("object")
    return forms, raises_missing


def caller_uses(caller_file, line_number, function_name, partial=False):
    """How the caller at the line uses the returned value: unpack, key, index, attribute, spread, len, iterate,
    none-check, catches-missing; None when the value goes somewhere this cannot follow (returned, passed on).
    partial: the uses that can be followed, even when the value also goes on somewhere."""
    syntax_tree = parsed_repository_file(caller_file)
    if syntax_tree is None:
        return None
    calls = [node for node in calls_to(syntax_tree, function_name) if node.lineno == line_number]
    if not calls:
        return None
    call = calls[0]
    parents = build_parent_map(syntax_tree)
    _, enclosing = innermost_function_at(syntax_tree, line_number)
    uses = set()
    ancestor = parents.get(call)
    while ancestor is not None and not isinstance(ancestor, (ast.FunctionDef, ast.AsyncFunctionDef)):
        if isinstance(ancestor, ast.Try) and any(handler.type is not None and MISSING_EXCEPTION_PATTERN.search(
                node_source(handler.type)) for handler in ancestor.handlers):
            uses.add("catches-missing")
        ancestor = parents.get(ancestor)
    parent = parents.get(call)
    if isinstance(parent, ast.Await):   # await Model.method(...): the value is what the await gives
        call, parent = parent, parents.get(parent)
    if isinstance(parent, ast.Expr):
        return uses   # the value is dropped: no use to break
    if isinstance(parent, ast.keyword) and parent.arg is None or isinstance(parent, ast.Dict) and call in parent.values \
            and None in parent.keys:
        return uses | {"spread"}
    if isinstance(parent, ast.Attribute):
        return uses | {"key" if parent.attr in MAPPING_METHODS else "attribute"}
    if isinstance(parent, ast.Subscript) and parent.value is call:
        return uses | {"key" if is_literal_text(subscript_key(parent)) else "index"}
    if isinstance(parent, ast.Assign) and len(parent.targets) == 1:
        target = parent.targets[0]
        if isinstance(target, (ast.Tuple, ast.List)):
            return uses | {"unpack"}
        if isinstance(target, ast.Name) and enclosing is not None:
            later_uses = name_uses_after(enclosing, target.id, line_number, parents, partial)
            return None if later_uses is None else uses | later_uses
    return None


def name_uses_after(function_node, name, line_number, parents, partial=False):
    """Uses of a local name after the line it gets the value; None when it is returned or passed on whole."""
    uses = set()
    for node in own_nodes(function_node):
        if not (isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Load)
                and node.lineno > line_number):
            continue
        parent = parents.get(node)
        if isinstance(parent, ast.Attribute):
            uses.add("key" if parent.attr in MAPPING_METHODS else "attribute")
        elif isinstance(parent, ast.Subscript) and parent.value is node:
            uses.add("key" if is_literal_text(subscript_key(parent)) else "index")
        elif isinstance(parent, ast.Compare) and any(isinstance(item, ast.Constant) and item.value is None
                                                     for item in [parent.left] + parent.comparators) \
                or isinstance(parent, (ast.If, ast.IfExp, ast.While, ast.BoolOp)) \
                or isinstance(parent, ast.UnaryOp) and isinstance(parent.op, ast.Not):
            uses.add("none-check")
        elif isinstance(parent, ast.Compare):
            continue   # compared with a value: works for any form
        elif isinstance(parent, ast.Call) and called_name(parent) == "len":
            uses.add("len")
        elif isinstance(parent, (ast.For, ast.comprehension)):
            uses.add("iterate")
        elif isinstance(parent, ast.keyword) and parent.arg is None:
            uses.add("spread")
        elif isinstance(parent, ast.Assign) and isinstance(parent.targets[0], (ast.Tuple, ast.List)):
            uses.add("unpack")
        elif not partial:
            return None
    return uses


def broken_uses(new_forms, uses, raised_missing):
    """Uses of the caller that the new return breaks."""
    broken = set()
    for form in new_forms:
        broken |= uses & USES_BROKEN_BY_FORM.get(form, set())
    if raised_missing and "optional" in new_forms and "catches-missing" in uses and "none-check" not in uses:
        broken.add("catches-missing")
    return broken


USE_WORDS = {"unpack": "unpacks it", "key": "reads it by key", "index": "indexes it", "attribute": "reads its attributes",
             "spread": "spreads it with **", "len": "takes len()", "catches-missing": "catches DoesNotExist and then "
             "reads the value without a None check"}


SCALAR_BREAKING_USES = {"unpack", "index", "key", "spread", "len", "iterate"}   # a bool or a number has none of these
SCALAR_RETURN_KINDS = {"bool", "int", "float"}
STRING_BREAKING_USES = {"unpack", "key", "spread"}   # a str has no keys, and unpacks only by character
CALLER_FILE_SUFFIXES = (".py", ".pyi")


def modules_named_in(syntax_tree):
    """Names that `import x`, `import x.y`, `import x as y` give in the file, read once for a tree."""
    if not hasattr(syntax_tree, "modules_named"):
        syntax_tree.modules_named = {alias.asname or alias.name.split(".")[0] for node in ast.walk(syntax_tree) if isinstance(node, ast.Import) for alias in node.names}
    return syntax_tree.modules_named


def is_unrelated_caller(caller_file, line_number, function_node, defining_file):
    """The line is no call of this function: another language (a .json, a .tsx), the name in a string or a comment,
    or for a method a call on an imported module (subprocess.run, time.ctime are not Analyzer.run), for a module
    function a call on anything but its module."""
    if not caller_file.endswith(CALLER_FILE_SUFFIXES):
        return True
    syntax_tree = parsed_repository_file(caller_file)
    if syntax_tree is None:
        return False
    calls = [node for node in calls_to(syntax_tree, function_node.name) if node.lineno <= line_number <= getattr(node, "end_lineno", node.lineno)]
    if not calls or all(runs_another_function(call, caller_file, function_node, defining_file) for call in calls):
        return True
    if parameter_names(function_node)[:1] not in (["self"], ["cls"]):
        if not is_module_function(defining_file, function_node):
            return False
        module_name = module_stem(defining_file)
        imported = imported_names(syntax_tree)
        return all(isinstance(call.func, ast.Attribute) and resolved_receiver(call.func.value, imported)[-1:]
                   != [module_name] for call in calls)   # Files.get_file_by_id() is not get_file_by_id() of files.py
    modules = modules_named_in(syntax_tree)
    # self.client.call_tool() inside the class of call_tool: a method of the object it wraps (an SDK client)
    return all(isinstance(call.func, ast.Attribute) and (
        isinstance(call.func.value, ast.Name) and call.func.value.id in modules
        or caller_file == defining_file and attribute_chain(call.func.value)[:1] == ["self"]
        and len(attribute_chain(call.func.value)) == 2) for call in calls)


def runs_another_function(call, caller_file, function_node, defining_file):
    """The imports and the types of the caller lead to a function of the same name somewhere else: masker.mask() of features/masker.py is not mask() of
    redaction/masker.py. For a method the classes must have nothing to do with each other: a call on the base class may run the method of the class below it."""
    model = project_model()
    changed = model.function_info(function_node, defining_file)
    found = model.resolve_call(call, caller_file) if changed is not None else []
    if not found or any(getattr(item, "node", None) is None for item in found):
        return False
    return not any(item.file == changed.file and item.qualname == changed.qualname or None not in (item.cls, changed.cls) and (
        model.is_subclass(item.cls, changed.cls.name) or model.is_subclass(changed.cls, item.cls.name)) for item in found)


def module_stem(file_path):
    """Name a module is imported by: routers/files.py -> files, pkg/bar/__init__.py -> bar."""
    parts = file_path.split("/")
    stem = parts[-1].rsplit(".", 1)[0]
    return parts[-2] if stem == "__init__" and len(parts) > 1 else stem


def imported_names(syntax_tree):
    """Local name -> dotted name it is bound to by the imports of the file: import foo.bar as fb -> fb: foo.bar,
    from foo import bar as b -> b: foo.bar, import foo.bar -> foo: foo."""
    names = {}
    for node in ast.walk(syntax_tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    names[alias.asname] = alias.name
                else:
                    names.setdefault(alias.name.split(".")[0], alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                names[alias.asname or alias.name] = ".".join(part for part in (node.module, alias.name) if part)
    return names


def resolved_receiver(receiver, imported):
    """Dotted parts of the object a call is made on, its first name resolved through the imports: fb.func() with
    import foo.bar as fb -> [foo, bar]."""
    chain = attribute_chain(receiver)
    if not chain:
        return []
    return imported.get(chain[0], chain[0]).split(".") + chain[1:]


def is_module_function(file_path, function_node):
    syntax_tree = parsed_repository_file(file_path)
    return syntax_tree is not None and any(
        isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_node.name
        and node.lineno == function_node.lineno for node in syntax_tree.body)


def tests_new_return_classes(caller_file, function_node):
    """The caller's module tests the value for every class the new annotation names (-> list[dict] | MCPAppResult
    and isinstance(result, MCPAppResult) there): the code that uses the value is written for the new kind."""
    names = {item.id for item in ast.walk(function_node.returns) if isinstance(item, ast.Name)
             and item.id[:1].isupper() and item.id not in TYPING_NAMES} if function_node.returns is not None else set()
    syntax_tree = parsed_repository_file(caller_file) if names else None
    if syntax_tree is None:
        return False
    tested = {attribute_chain(item)[-1] for node in ast.walk(syntax_tree) if isinstance(node, ast.Call)
              and called_name(node) == "isinstance" and len(node.args) == 2
              for item in ([node.args[1]] + (node.args[1].elts if isinstance(node.args[1], ast.Tuple) else []))
              if attribute_chain(item)}
    return names <= tested


TYPING_NAMES = {"Optional", "Union", "List", "Dict", "Tuple", "Set", "Any", "Iterable", "Iterator", "Sequence",
                "Mapping", "Callable", "Awaitable", "Generator", "AsyncIterator", "AsyncGenerator", "Literal", "None"}


CONTEXT_MANAGER_DECORATORS = {"contextmanager", "asynccontextmanager"}
CONTEXT_MANAGER_CHANGE = "is now a context manager, only a with statement gets its value"


def is_made_context_manager(function_node):
    return any((attribute_chain(item) or [""])[-1] in CONTEXT_MANAGER_DECORATORS for item in function_node.decorator_list)


def is_entered(caller_file, line_number, function_name):
    """with connect() as connection: the caller is written for a context manager. stack.enter_context(connect()) enters it as well."""
    syntax_tree = parsed_repository_file(caller_file)
    for node in ast.walk(syntax_tree) if syntax_tree is not None else ():
        entered = [item.context_expr for item in node.items] if isinstance(node, (ast.With, ast.AsyncWith)) else \
            node.args[:1] if isinstance(node, ast.Call) and called_name(node) in ("enter_context", "enter_async_context", "enterContext", "enterAsyncContext") else []
        for item in entered:
            if isinstance(item, ast.Call) and called_name(item) == function_name and item.lineno <= line_number <= (item.end_lineno or item.lineno):
                return True
    return False


def works_with_anything(caller_file, line_number, function_name):
    """len(find()), if find():, for row in find():, with find(): and the like say nothing of the kind of the value; list and dict, a generator and a list all have it."""
    syntax_tree = parsed_repository_file(caller_file)
    calls = [node for node in calls_to(syntax_tree, function_name) if node.lineno == line_number] if syntax_tree is not None else []
    parents = build_parent_map(syntax_tree) if calls else {}
    for call in calls:
        parent = parents.get(call)
        if isinstance(parent, ast.Await):
            call, parent = parent, parents.get(parent)
        if not (isinstance(parent, (ast.Expr, ast.For, ast.AsyncFor, ast.comprehension, ast.withitem, ast.If, ast.While, ast.Assert, ast.BoolOp, ast.JoinedStr, ast.FormattedValue))
                or isinstance(parent, ast.UnaryOp) and isinstance(parent.op, ast.Not) or isinstance(parent, ast.Compare) and isinstance(parent.ops[0], (ast.Is, ast.IsNot))
                or isinstance(parent, ast.Call) and called_name(parent) in ("len", "bool", "list", "tuple", "set", "sorted", "enumerate", "str", "repr", "print", "any", "all")):
            return False
    return bool(calls)


def is_caller_rewritten(caller_file, line_number):
    """The branch changed the call or the function around it: whoever did it had the new value before their eyes."""
    if is_in_branch(caller_file, line_number):
        return True
    syntax_tree = parsed_repository_file(caller_file)
    around = [node for _, node, _ in iterate_functions(syntax_tree) if node.lineno <= line_number <= (node.end_lineno or node.lineno)] if syntax_tree is not None else []
    return bool(around) and any(is_in_branch(caller_file, line) for line in range(min(node.lineno for node in around), max(node.end_lineno for node in around) + 1))


def report_changed_return(file_path, function_node, changes, line_number, forms, findings):
    """CHANGED_RETURN with the existing callers (git grep): the callers whose use of the value the new return breaks;
    without them, all callers if the change is of a known kind and a caller's use cannot be followed."""
    callers = [caller for caller in call_sites(function_node.name)
               if not (caller[0] == file_path and caller[1] == function_node.lineno)
               and not is_unrelated_caller(caller[0], caller[1], function_node, file_path)]
    if CONTEXT_MANAGER_CHANGE in changes or "is no longer a generator" in changes:   # @contextmanager became a function that gives one: with reset(): works as before
        callers = [caller for caller in callers if not is_entered(caller[0], caller[1], function_node.name)]
    if not callers:
        return
    base_forms, new_forms, raised_missing, old_breaking = forms
    broken, unknown = [], []
    for caller in callers:
        uses = caller_uses(caller[0], caller[1], function_node.name)
        if (uses if uses is not None else caller_uses(caller[0], caller[1], function_node.name, partial=True) or set()) \
                & old_breaking:
            continue   # a use the old value did not support: the caller is written for the new one
        if uses is None:
            if caller[0] != file_path and not is_caller_rewritten(*caller[:2]) and not tests_new_return_classes(caller[0], function_node) \
                    and not works_with_anything(caller[0], caller[1], function_node.name):   # a caller of the same file was seen by whoever changed the function
                unknown.append(caller)
            continue
        caller_broken = broken_uses(new_forms - base_forms, uses, raised_missing)
        if caller_broken:
            broken.append((caller, caller_broken))
    if broken:
        findings.add(CHECK, file_path, line_number, "CHANGED_RETURN",
                     "{} now returns {} (was {}); unchanged callers use the old value: {}.".format(
                         function_node.name, ", ".join(sorted(new_forms)) or "None",
                         ", ".join(sorted(base_forms)) + (", raises when missing" if raised_missing else "") or "a plain value",
                         "; ".join("{}:{} {}".format(caller[0], caller[1], ", ".join(USE_WORDS.get(use, use)
                                                                                     for use in sorted(uses)))
                                   for caller, uses in broken[:MAXIMUM_LISTED_CALLERS])),
                     "update each caller to the new value in this branch, or keep the old return",
                     sub_rule="callers-use-old-value")
    elif changes and unknown:
        findings.add(CHECK, file_path, line_number, "CHANGED_RETURN",
                     "{} {}; callers written for the old value may break (len(), indexing, a second loop, a truth "
                     "test): callers: {}.".format(function_node.name, "; ".join(changes), describe_callers(unknown)),
                     "open each caller and check it works with the new value, or keep the old return kind",
                     sub_rule="return-kind-changed")


def uses_old_return_lacks(base_function, function_node, base_forms):
    """Uses of a caller that fail on the old return: a caller that makes one is written for the new value (unpacks
    the new tuple, reads keys of the new dict, checks the None the new annotation adds)."""
    lacking = set().union(*(USES_BROKEN_BY_FORM.get(form, set()) for form in base_forms))
    kinds = return_shape(base_function)[2] - {NONE_RETURN_KIND}
    members = annotation_members(annotation_text(base_function.returns)) - {"", "none"}
    if kinds and kinds <= SCALAR_RETURN_KINDS or members and members <= {"bool", "int", "float"}:
        lacking |= SCALAR_BREAKING_USES
    if kinds == {"str"} or members == {"str"}:
        lacking |= STRING_BREAKING_USES
    if "none" in annotation_members(annotation_text(function_node.returns)) and "none" not in annotation_members(
            annotation_text(base_function.returns)) and NONE_RETURN_KIND not in return_shape(base_function)[2]:
        lacking.add("none-check")
    return lacking


SEQUENCE_ANNOTATIONS = {"tuple", "list", "sequence"}
SEQUENCE_RETURN_KINDS = {"list", "tuple", "set"}
PERMISSIVE_ANNOTATIONS = {"", "none", "any", "object"}   # callers could not rely on a value of these


def annotation_members(annotation):
    """Outer type names of a normalized annotation: 'JsonResponse|None' -> {'jsonresponse', 'none'}."""
    return {re.sub(r"\[.*", "", member).split(".")[-1].lower() for member in normalized_annotation(annotation).split("|")}


def is_subclass_annotation(base_annotation, current_annotation, syntax_tree):
    """The new annotation is a class whose bases name the old one: class TriggerListResponse(CursorPaginatedResponse[X])."""
    current_name = re.sub(r"\[.*", "", "".join(current_annotation.split())).split(".")[-1]
    base_text = "".join(base_annotation.split())
    if not re.fullmatch(r"\w+", current_name) or not base_text:
        return False
    base_outer = re.sub(r"\[.*", "", base_text).split(".")[-1]
    texts = [node_source(base) for node in ast.walk(syntax_tree) if isinstance(node, ast.ClassDef)
             and node.name == current_name for base in node.bases]
    pattern = re.compile(r"^\s*class\s+{}\((.*)".format(re.escape(current_name)))
    texts += [found.group(1) for _, _, text in name_uses(current_name) for found in [pattern.match(text)] if found]
    return any(base_text in "".join(text.split()) or re.search(r"\b{}\b".format(re.escape(base_outer)), text)
               for text in texts)


def base_returned_kinds(function_node):
    """Kinds the function really returns, a returned local name followed to its literal (tool_specs = [] -> list);
    empty when one return cannot be followed."""
    literals = {}
    for node in own_nodes(function_node):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            literals.setdefault(node.targets[0].id, set()).add(return_kind(node.value))
    kinds = set()
    for node in own_nodes(function_node):
        if isinstance(node, ast.Return):
            kind = return_kind(node.value)
            if isinstance(node.value, ast.Name):
                followed = literals.get(node.value.id, {OTHER_RETURN_KIND})
                kind = next(iter(followed)) if len(followed) == 1 else OTHER_RETURN_KIND
            if kind in (OTHER_RETURN_KIND, NONE_RETURN_KIND):
                return set()
            kinds.add(kind)
    return kinds


KIND_OF_TYPE = {"str": "text", "bytes": "bytes", "int": "number", "float": "number", "bool": "number", "complex": "number", "decimal": "number", "dict": "mapping", "defaultdict": "mapping",
                "ordereddict": "mapping", "counter": "mapping", "mapping": "mapping", "mutablemapping": "mapping", "list": "rows", "set": "rows", "frozenset": "rows", "sequence": "rows", "deque": "rows"}
UNKNOWN_TYPES = {"any", "object", "self", "optional", "callable", "type", "iterable", "iterator", "generator", "collection", "contextmanager", "abstractcontextmanager", "asynciterator", "asyncgenerator",
                 "awaitable", "coroutine", "literal", "annotated", "namedtuple"}


def is_another_kind(base_annotation, current_annotation, syntax_tree):
    """No value of the old type is a value of the new one: a text became a list, a list a dict, a pair a triple, a dict an object. Two classes may be parent and child."""
    before, after = (kinds_of_annotation(text, syntax_tree) for text in (base_annotation, current_annotation))
    if before is None or after is None or before & after or "tuple" in before | after and all(any(kind.startswith("tuple") for kind in kinds) for kinds in (before, after)):
        return False
    return not {"object"} & (before | after) or not {"number"} & (before | after)   # np.float64 is a float


def kinds_of_annotation(annotation, syntax_tree):
    """{"text", "mapping", "tuple of 2", "object"}; None when one of the types says nothing."""
    kinds = set()
    for member in split_outside_brackets(normalized_annotation(annotation), "|"):
        name, _, inner = member.partition("[")
        first = name.partition(".")[0]
        if name in ("", "None"):
            continue
        dotted, name = "." in name, name.rpartition(".")[2]
        if name.lower() in UNKNOWN_TYPES or len(name) < 3:
            return None
        if name.lower() == "tuple":
            kinds.add("tuple of {}".format(len(split_outside_brackets(inner[:-1], ","))) if inner and "..." not in inner else "tuple")
        elif name.lower() in KIND_OF_TYPE and (name.islower() or name in ("Decimal", "OrderedDict", "Counter", "Mapping", "MutableMapping", "Sequence", "Dict", "List", "Set", "FrozenSet", "Deque", "DefaultDict")):
            kinds.add(KIND_OF_TYPE[name.lower()])
        elif is_plain_class(name, syntax_tree) or dotted and first in imported_names(syntax_tree) and re.fullmatch(r"(?!.*(?:Path|Dict|List|Array|Row))[A-Z][a-z]\w*", name):
            kinds.add("object")
        else:
            return None
    return kinds or None


def split_outside_brackets(text, mark):
    parts, depth = [""], 0
    for letter in text:
        depth += (letter == "[") - (letter == "]")
        if letter == mark and not depth:
            parts.append("")
        else:
            parts[-1] += letter
    return parts


def is_plain_class(name, syntax_tree):
    """A class that is no dict, text, list or tuple by its bases. A name of a type (Pair = tuple[str, str]) is not known; of a class from outside only the name speaks."""
    found = [node for node in ast.walk(syntax_tree) if isinstance(node, ast.ClassDef) and node.name == name]
    for file in project_model().files_with(name) if not found else ():
        info = project_model().class_by_name(file, name)
        if info is not None:
            found = [info.node]
            break
    if not found:
        return name in imported_names(syntax_tree) and re.fullmatch(r"[A-Z][a-z]\w*", name) is not None and not any(re.search(r"^{}\s*(?::[^=]*)?=|^type\s+{}\b".format(name, name), project_model().source(
            file), re.MULTILINE) for file in project_model().files_with(name)) and not re.search(r"(?i)path|url|uuid|markup|string|text|dict|list|tuple|array|row|record|result|enum|mapping|type|json", name)
    if any(getattr(item, "name", None) in ("__len__", "__iter__", "__getitem__", "__getattr__") for node in found for item in node.body):
        return False   # made to be used like the dict or the list it takes the place of
    return all(not re.search(r"(?i)dict|str\b|int\b|float|list|tuple|mapping|sequence|enum|protocol|root_?model", node_source(item)) for node in found for item in node.bases)


def compatible_return_change(change, base_function, function_node, syntax_tree):
    """A change no caller written for the old value can trip on: the old annotation promised nothing (None, Any), the
    new one drops None or is a subclass, both are HTTP responses (the framework sends any), a tuple became a list,
    the annotation was fixed to the class the same constructor call already returned, a generator now returns a list."""
    if change == "is no longer a generator":
        return_kinds = return_shape(function_node)[2] - {NONE_RETURN_KIND}
        return bool(return_kinds) and return_kinds <= SEQUENCE_RETURN_KINDS
    if not change.startswith("return annotation "):
        return False
    base_annotation, current_annotation = annotation_text(base_function.returns), annotation_text(function_node.returns)
    base_members, current_members = annotation_members(base_annotation), annotation_members(current_annotation)
    if base_members <= PERMISSIVE_ANNOTATIONS or current_members < base_members:
        return True
    if [ast.dump(item) for item in base_function.body] == [ast.dump(item) for item in function_node.body]:
        return True   # only the annotation was corrected: the values are the same
    if not is_another_kind(base_annotation, current_annotation, syntax_tree):
        return True   # dict -> dict[str, Any], Loader -> Loader | FastLoader: whether a caller breaks on it is seen by type checkers only
    if current_members == base_members | {"none"} and NONE_RETURN_KIND in return_shape(base_function)[2]:
        return True   # the old code already returned None: the annotation now says so
    if all("response" in member for member in base_members | current_members):
        return True
    if base_members <= SEQUENCE_ANNOTATIONS and current_members <= SEQUENCE_ANNOTATIONS and \
            len(base_members) == len(current_members) == 1:
        items = [re.sub(r"^\w+", "", "".join(text.split())) for text in (base_annotation, current_annotation)]
        if items[0] == items[1]:
            return True   # tuple -> list of the same items: len, loop and index still work
    if current_members == base_members | {"none"} and any(
            argument.annotation is not None and normalized_annotation(annotation_text(argument.annotation))
            == normalized_annotation(current_annotation) for argument in function_node.args.args
            + function_node.args.kwonlyargs):
        return True   # grants: list | None in, list | None out: None comes back only to a caller that passed None
    returned = base_returned_kinds(base_function)
    if returned and returned <= current_members:
        return True   # -> Optional[dict] over return tool_specs (= []): the annotation now says what it returned
    current_classes = [member for member in normalized_annotation(current_annotation).split("|") if member != "None"]
    if len(current_classes) == 1 and any(
            isinstance(node, ast.ClassDef) and node.name == re.sub(r"\[.*", "", current_classes[0]).split(".")[-1]
            and any((attribute_chain(base) or [""])[-1] == "Protocol" for base in node.bases)
            for node in ast.walk(syntax_tree)):
        return True   # Popen -> class Started(Protocol): the protocol names what the callers may use of the old value
    base_calls = {called_name(node.value) for node in own_nodes(base_function)
                  if isinstance(node, ast.Return) and isinstance(node.value, ast.Call)}
    current_calls = {called_name(node.value) for node in own_nodes(function_node)
                     if isinstance(node, ast.Return) and isinstance(node.value, ast.Call)}
    if base_calls and base_calls == current_calls and all(name[:1].isupper() for name in base_calls) and all(isinstance(node.value, ast.Call) for node in own_nodes(
            function_node) if isinstance(node, ast.Return) and node.value is not None):
        return True
    current_classes = [member for member in normalized_annotation(current_annotation).split("|") if member != "None"]
    return len(current_classes) == 1 and len(base_members - {"none"}) == 1 and \
        is_subclass_annotation(normalized_annotation(base_annotation).replace("|None", "").replace("None|", ""),
                               current_classes[0], syntax_tree)


def is_renamed_class(base_function, function_node, base_syntax_tree):
    """-> Worker became -> Agent, and the project has no Worker any more: a class got another name, its objects are the same."""
    before, after = (normalized_annotation(annotation_text(item.returns)) for item in (base_function, function_node))
    named = imported_names(base_syntax_tree).get(before)
    if named is None or not re.fullmatch(r"[A-Z]\w*", before) or not re.fullmatch(r"[A-Z]\w*", after):
        return False
    module = named.rpartition(".")[0].replace(".", "/")
    files = [file for file in project_model().files if module and (file == module + ".py" or file.endswith(("/" + module + ".py", "/" + module + "/__init__.py")))]
    return bool(files) and not any(re.search(r"^\s*class\s+{}\b".format(before), text) for _, _, text in name_uses(before))


def queue_changed_return(file_path, syntax_tree, base_syntax_tree, changed_lines, deferred_checks):
    """CHANGED_RETURN candidates: a function of the base branch whose return kind or form the branch changed."""
    if base_syntax_tree is None:
        return
    base_functions = {name: node for name, node, _ in iterate_functions(base_syntax_tree)}
    # @overload stubs, a property getter and its setter: several defs of one name; which base def is this one's is unknown
    repeated_names = {name for tree in (base_syntax_tree, syntax_tree) for name, count in collections.Counter(
        name for name, _, _ in iterate_functions(tree)).items() if count > 1}
    for qualified_name, function_node in changed_functions(syntax_tree, changed_lines):
        base_function = base_functions.get(qualified_name)
        if base_function is None or function_node.name.startswith("__") or qualified_name in repeated_names \
                or is_renamed_class(base_function, function_node, base_syntax_tree):
            continue
        current_shape = return_shape(function_node)
        changes = [change for change in return_changes(return_shape(base_function), current_shape)
                   if not compatible_return_change(change, base_function, function_node, syntax_tree)]
        base_forms, raised_missing = return_forms(base_function, base_syntax_tree)
        new_forms, raises_missing = return_forms(function_node, syntax_tree)
        if is_made_context_manager(function_node):   # its yield is not a return: the callers get a context manager
            if is_made_context_manager(base_function):
                continue
            changes, new_forms, raises_missing = [CONTEXT_MANAGER_CHANGE], base_forms, raised_missing
        form_changed = bool(new_forms - base_forms) or raised_missing and not raises_missing
        annotation_line = [function_node.returns.lineno] if function_node.returns is not None else []
        changed_return_lines = sorted(changed_lines.intersection(current_shape[3] + annotation_line))
        if (changes or form_changed) and changed_return_lines:
            deferred_checks.append(functools.partial(
                report_changed_return, file_path, function_node, changes, changed_return_lines[-1],
                (base_forms, new_forms, raised_missing and not raises_missing,
                 uses_old_return_lacks(base_function, function_node, base_forms))))
