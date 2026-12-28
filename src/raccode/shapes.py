"""Signatures, query prints and comparisons of Python functions: what tells that two of them ask or decide the same."""
import re

from raccode.model.conditions import query_conditions
from raccode.syntax import (
    ast, attribute_chain, cached_child_nodes, called_name, function_arguments, is_constant_value, is_literal_text,
    node_source, own_nodes, parameter_names,
)

DUPLICATE_BLOCK_STATEMENTS = 3

COMPOUND_STATEMENT_TYPES = tuple(
    node_type for node_type in (
        ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith, ast.Try,
        getattr(ast, "TryStar", None), getattr(ast, "Match", None),
    ) if node_type is not None
)


def collect_local_names(function_node):
    """Parameters and variables of a function: renamed in a copy, so they are left out of its shape."""
    local_names = {argument.arg for argument in function_arguments(function_node.args)}
    global_names = set()
    for node in ast.walk(function_node):
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            local_names.add(node.id)
        elif isinstance(node, ast.arg):
            local_names.add(node.arg)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            local_names.add(node.name)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            global_names.update(node.names)
    return local_names - global_names


def body_without_docstring(function_node):
    body = function_node.body
    if body and isinstance(body[0], ast.Expr) and is_literal_text(body[0].value):
        return body[1:]
    return body


def function_signature(function_node):
    arguments = function_node.args
    names = []
    for argument in function_arguments(arguments):
        prefix = "*" if argument is arguments.vararg else "**" if argument is arguments.kwarg else ""
        names.append(prefix + argument.arg)
    return "{}({})".format(function_node.name, ", ".join(names))


def first_docstring_line(node):
    docstring = ast.get_docstring(node)
    return docstring.strip().splitlines()[0][:100] if docstring and docstring.strip() else ""


UPPER_CONSTANT_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{2,}$")


PREDICATE_SIDE_OPERATORS = (ast.Lt, ast.LtE, ast.Gt, ast.GtE)
PREDICATE_SIGNS = {ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">="}
OPPOSITE_SIGNS = {"<": ">=", ">=": "<", ">": "<=", "<=": ">"}
TURNED_SIGNS = {"<": ">", ">": "<", "<=": ">=", ">=": "<="}
MINIMUM_PREDICATE_TERMS = 3   # a + b <= c: one sum compared with a value


def predicate_term(node, parameters, local_names):
    """A term of a compared sum, independent of names: a field of the argument (attr:date_joined), a module constant
    (name:TRIAL_DAYS), a number, or a call of these (call:timedelta(days=name:TRIAL_DAYS)); None for anything else."""
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return "num:{!r}".format(node.value)
    if isinstance(node, ast.Name):
        if node.id not in local_names and UPPER_CONSTANT_PATTERN.match(node.id):
            return "name:" + node.id
        return None
    if isinstance(node, ast.Attribute):
        names, current_node = [], node
        while isinstance(current_node, ast.Attribute):
            names.append(current_node.attr)
            current_node = current_node.value
        if isinstance(current_node, ast.Name) and current_node.id in parameters:
            return "attr:" + ".".join(reversed(names))
        return None
    if isinstance(node, ast.Call) and isinstance(node.func, (ast.Name, ast.Attribute)):
        chain = attribute_chain(node.func)
        if not chain or chain[0] in local_names:
            return None
        arguments = []
        for argument in node.args:
            arguments.append(predicate_term(argument, parameters, local_names))
        for keyword in node.keywords:
            value = predicate_term(keyword.value, parameters, local_names) if keyword.arg else None
            arguments.append("{}={}".format(keyword.arg, value) if value else None)
        if any(argument is None for argument in arguments):
            return None
        return "call:{}({})".format(chain[-1], ",".join(arguments))
    return None


def signed_terms(node, sign, parameters, local_names, terms):
    """Terms of a + b - c with their signs; False if one of them is not a predicate term."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub)):
        return signed_terms(node.left, sign, parameters, local_names, terms) and signed_terms(
            node.right, sign if isinstance(node.op, ast.Add) else -sign, parameters, local_names, terms)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return signed_terms(node.operand, -sign, parameters, local_names, terms)
    term = predicate_term(node, parameters, local_names)
    if term is None:
        return False
    terms.append(("+" if sign > 0 else "-") + term)
    return True


NESTED_SCOPE_TYPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)


def own_function_nodes(function_node):
    """Nodes of a function's own code: like ast.walk, but nested def, async def, lambda and class bodies are left out
    (they are indexed as functions of their own). Kept on the node: the print of a function reads them twice."""
    try:
        return iter(function_node.review_own_function_nodes)
    except AttributeError:
        pass
    found, pending = [], list(cached_child_nodes(function_node))
    while pending:
        node = pending.pop()
        if isinstance(node, NESTED_SCOPE_TYPES):
            continue
        found.append(node)
        pending.extend(cached_child_nodes(node))
    found = tuple(found)
    try:
        function_node.review_own_function_nodes = found
    except AttributeError:
        pass
    return iter(found)


CREATING_METHODS = {"create", "get_or_create", "update_or_create", "bulk_create"}   # a new row, not the argument's
CONSTRUCTING_METHODS = {"model", "__class__", "get_serializer", "get_form"}   # self.model(...): a new object


def makes_new_object(function):
    """True for a call that builds a new object from an attribute: self.model(pk=pk), self.__class__(),
    self.form_class(data), self.Meta.Row(), self.get_serializer(data=d), cls.from_dict(d) (a classmethod
    factory). Their fields are not fields of the argument."""
    if not isinstance(function, ast.Attribute):
        return False
    name = function.attr
    if name in CREATING_METHODS or name in CONSTRUCTING_METHODS or name.endswith("_class") or name[:1].isupper():
        return True
    return isinstance(function.value, ast.Name) and function.value.id == "cls"


def argument_read_root(node):
    """The name a value is read from: self in self.order.invoices.get(pk=1) and in self.get_queryset().get(pk=1);
    None for a literal, for an object the function makes itself (Stats(), cls(), self.model(), cls.from_dict(d),
    self.model.objects.create()) and for a row it reads by itself through a manager (Ticket.objects.get(...),
    self.model.objects.filter(...))."""
    called_root = False
    while isinstance(node, (ast.Call, ast.Attribute, ast.Subscript)):
        if isinstance(node, ast.Call):
            if makes_new_object(node.func):
                return None
            called_root = isinstance(node.func, ast.Name)
            node = node.func
        else:
            if isinstance(node, ast.Attribute) and node.attr == "objects":
                return None
            node = node.value
    return node.id if isinstance(node, ast.Name) and not called_root else None


def argument_read_locals(function_node, local_names):
    """Local names assigned from an argument, self or another such local (inv = self.get_object(), previous =
    self._contexts.pop(key)): their fields are fields of the object the function gets, like fields of a parameter.
    One such assignment anywhere in the function's own code is enough. Nested def, lambda and class bodies are not
    the function's code."""
    assignments = []
    for node in own_function_nodes(function_node):
        if isinstance(node, ast.Assign):
            assignments += [(target.id, node.value) for target in node.targets if isinstance(target, ast.Name)]
        elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and isinstance(node.target, ast.Name) and node.value:
            assignments.append((node.target.id, node.value))
    roots = set(parameter_names(function_node))
    pending = [(name, argument_read_root(value)) for name, value in assignments if name in local_names]
    pending = [(name, root) for name, root in pending if root is not None and name not in roots]
    found = set()
    changed = True
    while changed:
        changed = False
        for name, root in pending:
            if name not in found and (root in roots or root in found):
                found.add(name)
                changed = True
    return found


def function_predicate_prints(function_node):
    """(line, print, sign) of comparisons of sums such as joined + timedelta(days=N) <= now(): the print is the same when
    the comparison is written the other way round (now() - joined >= timedelta(days=N)), negated or with another
    strictness, so two functions with one print decide the same fact. The sign, "<=", is that of the print: ">" says the opposite,
    "<" puts the equal values on the other side. Fields count of parameters and of locals read from them (inv = self.get_object())."""
    comparisons = [node for node in own_function_nodes(function_node) if isinstance(node, ast.Compare)
                   and len(node.ops) == 1 and isinstance(node.ops[0], PREDICATE_SIDE_OPERATORS)]
    if not comparisons:
        return []
    local_names = collect_local_names(function_node)
    parameters = (set(parameter_names(function_node)) - {"self", "cls"}) | argument_read_locals(
        function_node, local_names)
    prints = []
    denied = {id(node.operand) for node in own_function_nodes(function_node) if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not)}
    for node in comparisons:
        terms = []
        if not (signed_terms(node.left, 1, parameters, local_names, terms)
                and signed_terms(node.comparators[0], -1, parameters, local_names, terms)):
            continue
        kinds = {term[1:].split(":", 1)[0] for term in terms}
        if len(terms) < MINIMUM_PREDICATE_TERMS or "attr" not in kinds or not kinds & {"call", "name"}:
            continue
        negated = sorted(("-" if term[0] == "+" else "+") + term[1:] for term in terms)
        sign = PREDICATE_SIGNS[type(node.ops[0])]
        if id(node) in denied:
            sign = OPPOSITE_SIGNS[sign]
        if negated < sorted(terms):   # b - a > 0 is a - b < 0
            sign = TURNED_SIGNS[sign]
        prints.append((node.lineno, "|".join(min(sorted(terms), negated)), sign))
    return prints


QUERY_PRINT_METHODS = {"filter", "exclude", "get", "order_by", "only", "defer", "values", "values_list", "aggregate",
                       "annotate", "first", "last", "latest", "earliest", "exists", "count", "in_bulk", "distinct"}
NOT_QUERY_FIELDS = {"defaults", "create_defaults", "filter", "distinct"}   # Count("x", filter=Q(...), distinct=True)
ALIAS_KEYWORD_METHODS = {"aggregate", "annotate", "alias"}   # aggregate(first=Min("x")): first is a name, x the field


def query_field_name(text):
    """created_at__date -> created_at; -created_at -> created_at; user_id -> user."""
    field = text.lstrip("-?").split("__")[0]
    return field[:-3] if field.endswith("_id") and len(field) > 3 else field


ORDERING_FIELD_METHODS = {"order_by", "latest", "earliest", "distinct"}   # their texts are fields
PROJECTION_METHODS = {"only", "defer", "values", "values_list"}           # columns, not rows: left out
FIELD_FUNCTIONS = {"Min", "Max", "Count", "Sum", "Avg", "F", "OuterRef", "Coalesce", "Lower", "Upper"}
CONDITION_METHODS = {"filter", "get", "exclude"}


def collect_query_fields(node, fields):
    """Fields named inside an argument of a query: Q(status=...) keywords, Min("created_at"), F("price")."""
    for inner in ast.walk(node):
        if isinstance(inner, ast.keyword) and inner.arg:
            fields.add(query_field_name(inner.arg))
        elif isinstance(inner, ast.Call) and called_name(inner) in FIELD_FUNCTIONS:
            fields.update(query_field_name(argument.value) for argument in inner.args[:1] if is_literal_text(argument))


QUERY_MANAGERS = {"objects", "_default_manager", "_base_manager"}
QUERYSET_RETURNING_METHODS = {"all", "none", "filter", "exclude", "order_by", "distinct", "annotate", "alias",
                              "select_related", "prefetch_related", "only", "defer", "using", "select_for_update"}


def query_chain_model(chain, self_model, queryset_variables):
    """(model, index of the first method) of a read: Order.objects.filter, Order._default_manager.filter,
    self.model.objects.filter (the class has model = Order), qs.filter (queryset_variables: {qs: (Order, line)});
    (None, 0) for anything else."""
    if len(chain) >= 3 and chain[1] in QUERY_MANAGERS and chain[0][:1].isupper():
        return chain[0], 2
    if self_model and len(chain) >= 4 and chain[:2] == ["self", "model"] and chain[2] in QUERY_MANAGERS:
        return self_model, 3
    if len(chain) >= 2 and chain[0] in queryset_variables:
        return queryset_variables[chain[0]][0], 1
    return None, 0


def bound_target_names(target):
    """Names a target binds: qs in qs = ..., a and b in a, *b = ...; not the names inside d[qs.count()] or self.qs."""
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, ast.Starred):
        return bound_target_names(target.value)
    if isinstance(target, (ast.Tuple, ast.List)):
        return [name for element in target.elts for name in bound_target_names(element)]
    return []


def queryset_variables_of(function_node, self_model):
    """{name: (model, line of its first assignment)} of the locals that only ever hold a queryset of one model:
    qs = Order.objects.filter(a), qs = qs.exclude(b). A name also bound otherwise (a parameter, a loop, a tuple
    target, except ... as, global, another model, list(qs)) is left out, and so is a name assigned from a left
    out one (b = qs.filter(a) when qs is later Invoice rows)."""
    assignments, rejected = [], set(parameter_names(function_node))
    for node in own_nodes(function_node):
        targets = []
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            assignments.append((node.lineno, node.col_offset, node.targets[0].id, node.value))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
            assignments.append((node.lineno, node.col_offset, node.target.id, node.value))
        elif isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.AugAssign, ast.NamedExpr, ast.comprehension)):
            targets = [node.target]
        elif isinstance(node, ast.withitem) and node.optional_vars is not None:
            targets = [node.optional_vars]
        elif isinstance(node, ast.ExceptHandler) and node.name:
            rejected.add(node.name)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            rejected.update(node.names)
        rejected.update(name for target in targets for name in bound_target_names(target))
    variables, sources = {}, {}
    for line, _, name, value in sorted(assignments, key=lambda item: item[:2]):
        chain = attribute_chain(value) if isinstance(value, ast.Call) else []
        model, start = query_chain_model(chain, self_model, variables)
        if name in rejected or not model or not set(chain[start:]) <= QUERYSET_RETURNING_METHODS \
                or variables.get(name, (model, 0))[0] != model:
            rejected.add(name)
            variables.pop(name, None)
            continue
        variables.setdefault(name, (model, line))
        if start == 1 and chain[0] != name:
            sources.setdefault(name, set()).add(chain[0])
    while True:   # b = qs.filter(a): b is left out when qs is
        dropped = [name for name in variables if sources.get(name, set()) & rejected]
        if not dropped:
            return variables
        rejected.update(dropped)
        for name in dropped:
            variables.pop(name)


def class_models_of_methods(syntax_tree):
    """{method node: model} for methods of a class that says model = Order (a view, an admin, a form). Only
    module and class bodies (and their if/try blocks) are walked: a class inside a function is left out."""
    models = {}
    pending = list(syntax_tree.body)
    while pending:
        class_node = pending.pop()
        if isinstance(class_node, (ast.If, ast.Try)):
            pending.extend(class_node.body + class_node.orelse + getattr(class_node, "finalbody", []))
            continue
        if not isinstance(class_node, ast.ClassDef):
            continue
        pending.extend(class_node.body)
        model = ""
        for statement in class_node.body:
            if isinstance(statement, ast.Assign) and isinstance(statement.value, ast.Name) and \
                    statement.value.id[:1].isupper() and any(isinstance(target, ast.Name) and target.id == "model"
                                                             for target in statement.targets):
                model = statement.value.id
        if model:
            models.update((statement, model) for statement in class_node.body
                          if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)))
    return models


# lookups that compare with a value or a list of values: status=X, status__exact=X, status__in=[X, Y] are one
# condition; status__startswith, created_at__gt are other conditions
EQUALITY_LOOKUPS = {"exact", "iexact", "in"}

KEY_BATCH_MARK = "__in"


def query_condition_name(text):
    """The column a condition compares, with its relation path and its lookup unless it is an equality:
    person__name__in -> person__name, user_id -> user, worker__startswith stays. person__name and person__kind,
    worker and worker__startswith are different conditions."""
    parts = text.lstrip("-?").split("__")
    if len(parts) > 1 and parts[-1] in EQUALITY_LOOKUPS:
        parts.pop()
    if parts[-1].endswith("_id") and len(parts[-1]) > 3:
        parts[-1] = parts[-1][:-3]
    return "__".join(parts)


def condition_values(keyword):
    """Sorted sources of the constants a condition compares with: status=NEW -> [NEW], status__in=[NEW, OPEN] ->
    [NEW, OPEN]; None when the value is not written in the code (a parameter, a request value)."""
    lookup = re.sub(r"__i?exact$", "", keyword.arg)
    if lookup == query_condition_name(lookup) and is_constant_value(keyword.value):
        return [node_source(keyword.value)]   # parameter__name="service_api_key"
    if lookup.endswith("__in") and isinstance(keyword.value, (ast.List, ast.Tuple, ast.Set)) \
            and keyword.value.elts and all(is_constant_value(element) for element in keyword.value.elts):
        return sorted(node_source(element) for element in keyword.value.elts)
    return None


LEFT_OUT = "not "
TURNED = {"True": "False", "False": "True"}
CONSTANTS, MODEL_ROWS, GIVEN_LIST, GIVEN_VALUE = "constants", "rows", "list", "value"   # what a condition compares with: values written in the code, keys of the
# rows of a model, a list or one value of the program


def signed_condition(condition, function_node):
    """(name, [is taken, kind, *values]) of a condition with its side. [True, CONSTANTS, NEW] for state=NEW, [False, CONSTANTS, NEW] for exclude(state=NEW), which
    may be the rows of state__in=[OLD, DONE] written another way; what is left out by True is taken by False. exclude(a=1, b=2) leaves out only the rows both fit:
    "not a" and "not b" without values. A batch by keys (thread__in=threads) and one row (thread=thread) read in other shapes."""
    keyword, is_left_out, is_alone = condition
    name, values, kind, is_list = query_condition_name(keyword.arg), condition_values(keyword), CONSTANTS, keyword.arg.endswith("__in")
    if values is None and is_list:
        name += KEY_BATCH_MARK
        values, kind = subquery_source_model(keyword.value, function_node), MODEL_ROWS
    if values is None and isinstance(keyword.value, ast.Call) and called_name(keyword.value) == "get_for_model" and len(keyword.value.args) == 1:
        values, kind = ["content type of " + node_source(keyword.value.args[0])], CONSTANTS   # scope_type=...get_for_model(Rack)
    if not is_alone:
        return (LEFT_OUT if is_left_out else "") + name, None
    if values is None:
        values, kind = [node_source(keyword.value)], GIVEN_LIST if is_list else GIVEN_VALUE
    if is_left_out and len(values) == 1 and values[0] in TURNED:
        return name, [True, kind, TURNED[values[0]]]
    return name, [not is_left_out, kind, *values]


def subquery_source_model(value, function_node):
    """pipeline_id__in=Subquery(api_subquery) where api_subquery = APIDeployment._base_manager.filter(...): the keys
    come from the rows of another model ("rows of APIDeployment"); two reads that take the keys from different models
    select different rows. None when the value is not a query of a model written in the function."""
    if isinstance(value, ast.Call) and called_name(value) == "Subquery" and value.args:
        value = value.args[0]
    if isinstance(value, ast.Name):
        assigned = [node.value for node in own_nodes(function_node) if isinstance(node, ast.Assign)
                    and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) and node.targets[0].id == value.id]
        value = assigned[0] if len(assigned) == 1 else None
    chain = attribute_chain(value) if isinstance(value, ast.Call) else []
    if len(chain) >= 3 and chain[0][:1].isupper() and chain[1] in ("objects", "_base_manager", "_default_manager"):
        return ["rows of " + chain[0]]
    return None


def query_read_keys(function_node, queryset_variables):
    """({id of a call: key of the read it is part of}, {key: uses}): the calls of one chain
    (X.objects.filter(a).exclude(b)) and of one local queryset (qs = X.objects.filter(a); qs.exists()) are one read;
    its use comes from the last call of each chain that is not the assignment of the queryset: "check" (exists,
    count), "write" (update, delete) or "rows"."""
    calls = [node for node in own_nodes(function_node) if isinstance(node, ast.Call)]
    inner = {id(node.func.value) for node in calls if isinstance(node.func, ast.Attribute)
             and isinstance(node.func.value, ast.Call)}
    assigned = {id(node.value): node.targets[0].id for node in own_nodes(function_node) if isinstance(node, ast.Assign)
                and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)}
    keys, uses = {}, {}
    # for task in X.objects.filter(a): task.enabled = ...; task.save(): the rows are read to be changed, a write
    saved_loops = {id(node.iter) for node in own_nodes(function_node) if isinstance(node, ast.For)
                   and isinstance(node.target, ast.Name) and any(
                       isinstance(item, ast.Call) and called_name(item) in {"save", "delete"}
                       and attribute_chain(item.func)[:1] == [node.target.id]
                       for statement in node.body for item in ast.walk(statement))}
    for outer in calls:
        if id(outer) in inner:
            continue
        chain = attribute_chain(outer)
        defines = assigned.get(id(outer)) in queryset_variables   # qs = X.objects.filter(a), not found = ....exists()
        key = ("var", chain[0]) if chain and chain[0] in queryset_variables else \
            ("var", assigned[id(outer)]) if defines else ("call", id(outer))
        if not defines and chain:
            uses.setdefault(key, set()).add("check" if chain[-1] in CHECK_QUERY_METHODS else
                                            "write" if chain[-1] in WRITE_QUERY_METHODS or id(outer) in saved_loops
                                            else "rows")
        current = outer
        while isinstance(current, ast.Call):
            keys[id(current)] = key
            current = current.func.value if isinstance(current.func, ast.Attribute) else None
            while isinstance(current, (ast.Attribute, ast.Subscript)):
                current = current.value
    return keys, uses


def function_query_prints(function_node, self_model=""):
    """{model: [sorted fields, [[use, sorted conditions, {condition: [[is taken, kind, *sorted values]]}] of each read]]}
    of the reads of a model of the function (nested functions apart) through Model.objects,
    Model._default_manager, self.model.objects (self_model: the class has model = X) or a local queryset
    (qs = X.objects.filter(a); qs.filter(b)). fields: the fields of filter, exclude, get, Q(...), order_by and
    aggregate(Min("x")); the columns of only() and values() are left out, and so is a model read only with get()
    (one row by its key). Conditions of a read: the compared columns with their relation path (filter, exclude, get, Q), without
    a filter added under an if (an optional filter of a list). Two reads with the same conditions may select the same
    rows written differently (exclude(status=CLOSED) and filter(status__in=[NEW, OPEN])); one condition compared with
    different constants (status=NEW, status__in=[NEW, PAID]) selects different rows. A read with OuterRef is a
    subquery of an annotation: its use is "subquery"."""
    prints, groups, subquery_reads = {}, {}, set()
    queryset_variables = None
    read_keys = None
    optional_calls = {id(inner) for node in own_nodes(function_node) if isinstance(node, ast.If)
                      for statement in node.body + node.orelse for inner in ast.walk(statement)}
    for node in own_nodes(function_node):
        method = called_name(node) if isinstance(node, ast.Call) else ""
        if method not in QUERY_PRINT_METHODS or method in PROJECTION_METHODS:
            continue
        chain = attribute_chain(node)
        if queryset_variables is None:
            queryset_variables = queryset_variables_of(function_node, self_model)
            read_keys, read_uses = query_read_keys(function_node, queryset_variables)
        model, start = query_chain_model(chain, self_model, queryset_variables)
        if not model or (start == 1 and (node.lineno <= queryset_variables[chain[0]][1] or not set(
                chain[1:]) <= QUERYSET_RETURNING_METHODS | QUERY_PRINT_METHODS)):   # qs.filter before qs = ...
            continue
        fields, methods = prints.setdefault(model, (set(), set()))
        read_key = read_keys.get(id(node), id(node))
        read_conditions, read_values = groups.setdefault(model, {}).setdefault(read_key, (set(), {}))
        is_optional = start == 1 and id(node) in optional_calls   # if status: qs = qs.filter(status=status)
        methods.add(method)
        for keyword in node.keywords:
            if not keyword.arg:
                continue
            if method in ALIAS_KEYWORD_METHODS:
                collect_query_fields(keyword.value, fields)
                continue
            fields.add(query_field_name(keyword.arg))
            if any(isinstance(inner, ast.Call) and called_name(inner) == "OuterRef" for inner in ast.walk(keyword.value)):
                subquery_reads.add(read_key)
        for argument in node.args:
            if method in ORDERING_FIELD_METHODS and is_literal_text(argument) and \
                    re.fullmatch(r"-?[a-z_][a-z0-9_]*(__[a-z0-9_]+)*", argument.value):
                fields.add(query_field_name(argument.value))
            else:
                collect_query_fields(argument, fields)
        for condition in query_conditions(node) if method in CONDITION_METHODS and not is_optional else ():
            if condition.keyword.arg in NOT_QUERY_FIELDS:
                continue
            name, values = signed_condition(condition, function_node)
            read_conditions.add(name)
            if values is not None:
                read_values.setdefault(name, []).append(values)
    def read_use(key):
        found = read_uses.get(key, {"rows"}) if key not in subquery_reads else {"subquery"}
        return next(iter(found)) if len(found) == 1 else "mixed"
    return {model: [sorted(fields - NOT_QUERY_FIELDS),
                    [[read_use(key), sorted(found), values] for key, (found, values) in groups.get(model, {}).items() if found]]
            for model, (fields, methods) in prints.items()
            if fields - NOT_QUERY_FIELDS and methods != {"get"}}   # get(): one row by its key, not a condition


CHECK_QUERY_METHODS = {"exists", "count", "aexists", "acount"}   # the async ORM names of the same queries
WRITE_QUERY_METHODS = {"update", "delete", "aupdate", "adelete"}

