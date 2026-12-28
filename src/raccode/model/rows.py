"""How many rows: answers for rules, made from the project model (model/api.py).

row_bound(model, node, file)   at most how many items an expression gives, with the reason; None when nothing proves a bound"""
import ast
import sys

from raccode.model.base import (
    FUNCTION_NODES, ExternalClass, Record, constant_value, dotted_text, is_test_path, keyword_value, last_part, own_nodes,
)
from raccode.model.changes import attribute_changes, constant_changes, local_changes, set_from_outside

PASS_ON = {"list", "tuple", "set", "frozenset", "sorted", "reversed", "enumerate", "iter"}   # builtins that give the items of their argument
MAPPING_VIEWS = {"items", "keys", "values", "copy"}
KEEPS_ROWS = {"all", "filter", "exclude", "order_by", "distinct", "annotate", "alias", "reverse", "using", "only", "defer", "select_related",
              "prefetch_related", "select_for_update", "iterator", "values", "values_list", "none"}
SQL_STEPS = {"all", "scalars", "unique", "fetchall", "order_by", "filter", "where", "options", "offset", "execution_options", "distinct", "mappings"}
EXPRESSIONS = ("django.db.models.", "django.contrib.postgres.")   # F(), Case(), Lower(): their texts name columns
OWN_QUERY = {"Subquery", "Exists", "OuterRef", "Value", "ArraySubquery"}   # rows of another query, or a plain value
AGGREGATES = {"Count", "Sum", "Avg", "Max", "Min", "StdDev", "Variance", "ArrayAgg", "StringAgg", "BoolAnd", "BoolOr", "BitAnd", "BitOr", "JSONBAgg"}
MAY_REPEAT = {"Func", "RawSQL", "ExpressionWrapper"}   # may hold a function like unnest() that makes several rows of one
PAGE_READERS = {"get_paginated_response", "get_paginated_response_schema", "get_results", "get_next_link", "get_previous_link", "get_first_link", "get_last_link",
                "get_schema_fields", "get_schema_operation_parameters", "to_html", "get_html_context", "get_count", "get_page_number"}
FIXED_TYPES = {"builtins.tuple", "builtins.frozenset", "builtins.range", "builtins.str"}
MAX_DEPTH = 6


class RowBound(Record):
    """limit: the largest number of items, None when only the kind is known.
    kind: slice (limit None: up to a variable), page, unique (a filter by a unique key), keys (unique key in a list of known length), choices, literal,
    setting, range, parent (rows of one parent object: relation says which, limit is not known)."""
    __slots__ = ("limit", "kind", "detail", "relation", "file", "line")


# ---------- a bound of the number of items ----------
def row_bound(model, node, file):
    return _Bounds(model).of(node, file, 0)


def _length(numbers):
    try:
        return len(numbers)
    except OverflowError:   # no list is so long
        return sys.maxsize


def _less(first, second):
    """The stronger of two bounds of the same rows."""
    if first is None or second is None:
        return first or second
    if first.limit is None or second.limit is None:
        return first if first.limit is not None else second
    return first if first.limit <= second.limit else second


class _Bounds:
    def __init__(self, model):
        self.model, self.django = model, model.django

    def made(self, limit, kind, node, file, detail=None, relation=None):
        return RowBound(limit=limit, kind=kind, detail=detail, relation=relation, file=file, line=getattr(node, "lineno", None))

    def of(self, node, file, depth):
        if node is None or depth > MAX_DEPTH:
            return None
        node = self.model.current(node, file)
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            whole = not any(isinstance(item, ast.Starred) for item in node.elts)
            return self.made(len(node.elts), "literal", node, file) if whole else None
        if isinstance(node, ast.Dict):
            return self.made(len(node.keys), "literal", node, file) if None not in node.keys else None
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            found = self.of(node.generators[0].iter, file, depth + 1) if len(node.generators) == 1 else None
            return found
        if isinstance(node, ast.Subscript):
            return self._subscript(node, file, depth)
        if isinstance(node, ast.IfExp):
            first, second = self.of(node.body, file, depth + 1), self.of(node.orelse, file, depth + 1)
            both = first is not None and second is not None and first.limit is not None and second.limit is not None
            return (first if first.limit >= second.limit else second) if both else None
        if isinstance(node, ast.Call):
            return self._call(node, file, depth)
        if isinstance(node, ast.Await) and isinstance(node.value, ast.Call):
            return self._call(node.value, file, depth, True)
        if isinstance(node, ast.Name):
            return self._name(node, file, depth)
        if isinstance(node, ast.Attribute):
            return self._attribute(node, file, depth)
        return None

    # ---- slices and names ----
    def _number(self, node, file):
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            value = self._number(node.operand, file)
            return -value if value is not None else None
        value = self.django.constant(node, file)
        if value is None and node is not None:
            value = self._setting(node)
            value = self.django.constant(value.node, value.file) if value is not None else None
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    def _may_be_none(self, node, file):
        """None is one of the values the code shows for the expression."""
        if constant_value(node, "") is None:
            return True
        if isinstance(node, ast.BoolOp):   # size or None
            return self._may_be_none(node.values[-1], file) or isinstance(node.op, ast.And) and any(self._may_be_none(item, file) for item in node.values)
        if isinstance(node, ast.IfExp):
            return self._may_be_none(node.body, file) or self._may_be_none(node.orelse, file)
        dotted = dotted_text(node) or ""
        if dotted.startswith("settings.") and dotted.count(".") == 1:
            return any(constant_value(item.node, "") is None for item in self.django.setting(last_part(dotted)))
        found = self.model.type_of(node, file)
        if found is not None:
            return found.optional or found.kind == "none"
        if isinstance(node, ast.Attribute):
            owner = self.model.type_of(node.value, file)
            info = self.model.class_info(owner.definition) if owner is not None and owner.definition is not None else None
            family = [info] + self.model.subclasses(info) if info is not None else []
            return any(constant_value(value, "") is None for item in family if node.attr in item.attributes
                       for value, _function, _statement in item.attributes[node.attr].assignments)
        frames = self.model.frames(node, file) if isinstance(node, ast.Name) else []
        reaching = self.model.scope(frames[-1].node).reaching(node.id, frames[-1].steps, self.model.around([frames[-1]], node)) if frames else []
        return any(not flag and constant_value(binding.parameter.default if binding.kind == "parameter" else binding.value, "") is None
                   for binding, flag in reaching if binding.kind != "parameter" or binding.parameter is not None)

    def _setting(self, node):
        """SettingValue of settings.NAME when the project gives it one value."""
        dotted = dotted_text(node) or ""
        if dotted.split(".")[0] != "settings" or dotted.count(".") != 1:
            return None
        name = last_part(dotted)
        found = self.django.setting(name)
        return found[0] if len(found) == 1 and not self.django.settings_elsewhere and not self.django.setting_unknown(name) and name not in self.model.changed_names(found[0].file) else None

    def _subscript(self, node, file, depth):
        if not isinstance(node.slice, ast.Slice):
            return None
        inner = self.of(node.value, file, depth + 1)
        step = self._number(node.slice.step, file) if node.slice.step is not None else 1
        if step is None or step < 1:   # rows[10:0:-1]: never more than the rows there are
            return inner
        lower, upper = self._number(node.slice.lower, file) if node.slice.lower else 0, self._number(node.slice.upper, file)
        limit = None
        if node.slice.upper is None:
            limit = -lower if lower is not None and lower < 0 else None   # rows[-5:]
            if limit is None:
                return inner
        elif self._may_be_none(node.slice.upper, file):
            return inner   # rows[:None] is all rows
        elif upper is not None and lower is not None and upper >= 0 and lower >= 0:
            limit = _length(range(lower, upper, step))
        elif upper is not None and upper < 0:
            return inner   # rows[:-1]
        return _less(self.made(limit, "slice", node, file, ast.unparse(node.slice)), inner)

    def _name(self, node, file, depth):
        frames = self.model.frames(node, file)
        for frame in reversed(frames[1:]):
            scope = self.model.scope(frame.node)
            if isinstance(frame.node, ast.ClassDef) and frame is not frames[-1] or not scope.binds(node.id):
                continue
            if frame is not frames[-1]:
                bindings = [binding for binding in scope.all_bindings(node.id)]
            else:
                bindings = [binding for binding, _flag in scope.reaching(node.id, frame.steps, self.model.around([frame], node))]
            if len(bindings) != 1 or bindings[0].value is None or getattr(bindings[0].value, "lineno", None) is None:
                return None
            return self._bound_value(bindings[0], node.id, frame.node, file, depth)
        definition = self.model.resolve(node, file)
        if definition is None or definition.ambiguous or definition.kind not in ("constant", "class") or not definition.file:
            return None
        if definition.kind == "class":
            return self._members(self.model.class_info(definition), node, file)
        value = self.model.value_of(definition)
        if value is None or self._may_grow(value, definition.file) and constant_changes(self.model, definition):
            return None
        return self.of(value, definition.file, depth + 1)

    def _bound_value(self, binding, name, place, file, depth):
        statement = binding.statement
        simple = isinstance(statement, (ast.Assign, ast.AnnAssign)) and statement.value is binding.value or isinstance(statement, ast.NamedExpr)
        if not simple or name in self.model.scope(place).poisoned or self._may_grow(binding.value, file) and local_changes(self.model, place, name, file):
            return None   # a target of a loop, a part of a tuple, or a list that is filled later
        targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
        return self.of(binding.value, file, depth + 1) if any(isinstance(target, ast.Name) and target.id == name for target in targets) else None

    def _may_grow(self, value, file):
        """The object is a container that code can add items to."""
        if isinstance(value, (ast.Tuple, ast.GeneratorExp, ast.Constant)):
            return False
        found = self.model.type_of(value, file)
        if found is None and self._is_statement(value, file, 0):
            return False
        return found is None or not (found.kind in ("queryset", "manager", "class") or found.name in FIXED_TYPES)

    # ---- choices, settings, attributes ----
    def _members(self, info, node, file):
        """Number of members of an Enum or of Choices; None when the class makes some of them in a way that is not a plain assignment."""
        if info is None or not self.model.is_subclass(info, "enum.Enum") or info.unknown_base:
            return None
        count = 0
        for cls in info.mro:
            if isinstance(cls, ExternalClass):
                continue
            if any(keyword.arg == "metaclass" for keyword in cls.node.keywords) or any(cls.find(name)[1] is not None and not isinstance(cls.find(name)[0], ExternalClass)
                                                                                      for name in ("choices", "values", "labels", "names", "__iter__")):
                return None
            for statement in cls.node.body:
                if isinstance(statement, ast.Assign) and all(isinstance(target, ast.Name) for target in statement.targets):
                    names = [target.id for target in statement.targets]
                    count += sum(name == "__empty__" or not (name.startswith("_") and name.endswith("_")) for name in names)   # no value is a choice too
                elif isinstance(statement, ast.AnnAssign) and statement.value is not None:
                    count += 1
                elif not isinstance(statement, FUNCTION_NODES + (ast.AnnAssign, ast.Expr, ast.Pass)):
                    return None
        return self.made(count, "choices", node, file, info.name)

    def _attribute(self, node, file, depth):
        setting = self._setting(node)
        if setting is not None:
            found = self.of(setting.node, setting.file, depth + 1)
            return self.made(found.limit, "setting", node, file, dotted_text(node)) if found is not None and found.limit is not None else None
        owner = self.model.type_of(node.value, file)
        rows = self._parent_rows(node, file)
        if rows is not None or owner is None:
            return rows
        info = self.model.class_info(owner.definition) if owner.definition is not None else None
        if info is None:
            return None
        if owner.kind == "class" and node.attr in ("choices", "values", "labels", "names", "__members__") and self.model.is_subclass(info, "enum.Enum"):
            return self._members(info, node, file)
        nested = info.find(node.attr)[1]
        if owner.kind == "class" and hasattr(nested, "own_attributes"):
            return self._members(nested, node, file)
        attribute = info.attributes.get(node.attr)
        if attribute is None or attribute.in_init or len(attribute.assignments) != 1 or attribute.value is None:
            return None
        family = [info] + self.model.subclasses(info)
        for item in family:   # class C(Other, Mixin): the attribute may come from Other
            theirs = item.attributes.get(node.attr)
            if theirs is None or theirs.owner.key != attribute.owner.key or item.unknown_base:
                return None
        if owner.kind == "instance" and self._is_field(attribute) or attribute_changes(self.model, family, node.attr):
            return None
        return self.of(attribute.value, attribute.file, depth + 1)

    def _is_field(self, attribute):
        """The value is only the default of a constructor argument: dataclass, NamedTuple, pydantic, attrs."""
        if attribute.annotation is None:
            return False
        plain = {"builtins.object", "abc.ABC", "typing.Generic", "typing.Protocol"}
        outside = [item.name for item in attribute.owner.mro if isinstance(item, ExternalClass)]
        return bool(attribute.owner.decorators) or any(not name.startswith(("django.views.", "rest_framework.")) and name not in plain for name in outside)

    def _parent_rows(self, node, file):
        """order.lines: the rows of one order."""
        owner = self.model.type_of(node.value, file)
        parent = self.django.model(owner) if owner is not None and owner.kind == "instance" else None
        relation = parent.relations.get(node.attr) if parent is not None else None
        return self.made(None, "parent", node, file, parent.name, relation) if relation is not None and relation.many else None

    # ---- calls ----
    def _call(self, node, file, depth, awaited=False):
        func = node.func
        if isinstance(func, ast.Name):
            definition = self.model.resolve(func, file)
            name = definition.name if definition is not None else ""
            if name.startswith("builtins."):
                return self._builtin(node, last_part(name), file, depth)
        if isinstance(func, ast.Attribute):
            owner = self.model.type_of(func.value, file)
            if owner is not None and owner.kind in ("queryset", "manager"):
                return self._rows(node, file, depth)
            if owner is not None and owner.name.startswith("sqlalchemy.") or owner is None and self._is_statement(func.value, file, 0):
                return self._statement(node, file, depth)
            if owner is not None and owner.name in ("django.core.paginator.Paginator",) and func.attr in ("page", "get_page"):
                return self._page(func.value, node, file)
            if func.attr == "paginate_queryset":
                return self._rest_page(node, owner, file)
            if func.attr in MAPPING_VIEWS and not node.args and (owner is None or owner.kind == "instance" and owner.name.startswith("builtins.")):
                return self.of(func.value, file, depth + 1)
        return self._returned(node, file, depth, awaited)

    def _builtin(self, node, name, file, depth):
        if name in PASS_ON and node.args:
            return self.of(node.args[0], file, depth + 1)
        if name == "range" and node.args:
            numbers = [self._number(item, file) for item in node.args]
            if None in numbers or len(numbers) == 3 and numbers[2] == 0:
                return None
            return self.made(_length(range(*numbers)), "range", node, file)
        if name == "zip" and node.args:
            found = [self.of(item, file, depth + 1) for item in node.args]
            known = [item for item in found if item is not None and item.limit is not None]
            return min(known, key=lambda item: item.limit) if known else None
        if name in ("map", "filter") and len(node.args) == 2:
            return self.of(node.args[1], file, depth + 1)
        return None

    def _returned(self, node, file, depth, awaited=False):
        """A function of the project with one return."""
        functions = self.model.resolve_call(node, file)
        if len(functions) != 1 or functions[0].node.decorator_list and not functions[0].is_static and not functions[0].is_classmethod:
            return None
        inner = list(own_nodes(functions[0].node))
        if functions[0].is_async is not awaited or any(isinstance(item, (ast.Yield, ast.YieldFrom)) for item in inner):
            return None
        returns = [item.value for item in inner if isinstance(item, ast.Return)]
        return self.of(returns[0], functions[0].file, depth + 1) if len(returns) == 1 else None

    def _page(self, paginator, node, file):
        """Paginator(rows, 25).page(n)."""
        call = paginator
        if self.model.stores_of("per_page", tests=False):
            return None
        if isinstance(paginator, ast.Name):
            frame = self.model.frames(paginator, file)[-1]
            values = [binding.value for binding, _flag in self.model.scope(frame.node).reaching(paginator.id, frame.steps, self.model.around([frame], paginator))]
            call = values[0] if len(values) == 1 else None
        if not isinstance(call, ast.Call):
            return None
        size = call.args[1] if len(call.args) > 1 else keyword_value(call, "per_page")
        orphans = call.args[2] if len(call.args) > 2 else keyword_value(call, "orphans")
        limit = self._number(size, file) if size is not None else None
        return self.made(limit, "page", node, file, ast.unparse(size) if size is not None else None) if limit is not None and orphans is None else None

    def _rest_page(self, node, owner, file):
        """self.paginate_queryset(rows) of a DRF view; a method of a base class runs for its subclasses too."""
        info = self.model.class_info(owner.definition) if owner is not None and owner.definition is not None else None
        if info is None or not self.model.is_subclass(info, "rest_framework.generics.GenericAPIView"):
            return None
        family = [info] + self.model.subclasses(info)
        if any(name in item.methods or name in item.attributes for item in family for name in ("paginate_queryset", "paginator")):
            return None
        limits = [_page_size(self.model, item) for item in family]
        return self.made(max(limits), "page", node, file) if None not in limits else None

    def _is_statement(self, node, file, depth):
        """select(Order).where(...), db.query(Order).filter(...), also through a local name."""
        while isinstance(node, (ast.Call, ast.Await)):
            if isinstance(node, ast.Await):
                node = node.value
                continue
            if self._called(node, file) in ("sqlalchemy.select", "sqlmodel.select", "sqlalchemy.future.select", "sqlalchemy.sql.select"):
                return True
            owner = self.model.type_of(node.func.value, file) if isinstance(node.func, ast.Attribute) else None
            if owner is not None and owner.name.startswith("sqlalchemy."):
                return True
            node = getattr(node.func, "value", None)
        return depth < MAX_DEPTH and any(self._is_statement(item, file, depth + 1) for item in self._values_of(node, file))

    def _statement(self, node, file, depth):
        """select(Order).limit(10), session.execute(statement).scalars().all()."""
        name = node.func.attr
        if name == "limit" and node.args:
            limit = self._number(node.args[0], file)
            if limit is None and self._may_be_none(node.args[0], file):
                return None
            return self.made(limit, "slice", node, file, ast.unparse(node.args[0]))
        if name in ("execute", "scalars", "stream", "exec") and node.args:
            return self.of(node.args[0], file, depth + 1)
        return self.of(node.func.value, file, depth + 1) if name in SQL_STEPS else None

    # ---- querysets ----
    def _rows(self, node, file, depth):
        """A chain of queryset calls: the filters of the chain together may name a unique key."""
        chain, root = [], node
        while isinstance(root, ast.Call) and isinstance(root.func, ast.Attribute):
            chain.append((root.func.attr, root))
            root = root.func.value
        if any(name not in KEEPS_ROWS for name, _call in chain):
            return self._returned(node, file, depth) if len(chain) == 1 or chain[0][0] not in KEEPS_ROWS else None
        if any(self.model.resolve_call(call, file) for _name, call in chain):
            return None   # a manager of the project with its own filter()
        if any(name == "none" for name, _call in chain):
            return self.made(0, "literal", node, file, "none()")
        rows = self.model.type_of(root, file)
        info = self.django.model(rows) if rows is not None and rows.kind in ("queryset", "manager") else None
        inner = self.of(root, file, depth + 1)
        if info is None or info.unknown_base:
            return inner
        single, listed = self._equal_fields(chain, info, file)
        unique = self._unique_sets(info) if self._row_once(node, info, file, 0) else []   # a join may repeat a row
        found = next((key for key in unique if set(key) <= set(single)), None)
        if found is not None:
            return self.made(1, "unique", node, file, ", ".join(found))
        for name, bound in listed.items():
            if (name,) in unique and bound is not None and bound.limit is not None:
                return _less(self.made(bound.limit, "keys", node, file, name), inner)
        if inner is None:
            for name in single:
                relation = info.relations.get(name)
                if relation is not None and relation.kind in ("fk", "generic"):
                    return self.made(None, "parent", node, file, relation.target, relation)
        return inner

    def _unique_sets(self, info):
        found = [tuple(item) for item in info.unique_sets]
        found += [(field.name,) for field in info.fields.values() if field.unique or field.primary_key]
        return found

    def _equal_fields(self, chain, info, file):
        """({field: value} compared with one value, {field: bound} compared with a list)."""
        single, listed = {}, {}
        key = info.primary_key.name if info.primary_key is not None else "id"
        for name, call in chain:
            for word in call.keywords if name == "filter" else ():
                if word.arg is None:
                    continue
                parts = word.arg.split("__")
                field = key if parts[0] == "pk" else parts[0]
                field = field[:-3] if field.endswith("_id") and field not in info.fields and field[:-3] in info.fields else field
                if len(parts) == 1 or parts[1:] in (["exact"], ["pk"], ["id"]):
                    if self._is_one_value(word.value, info.fields.get(field), file):
                        single[field] = word.value
                elif parts[1:] == ["in"]:
                    rows = self.model.type_of(word.value, file)
                    if rows is not None and rows.kind == "queryset" or not self._may_be_expression(word.value, file, 0):   # [F("slug")] is no list of values
                        listed[field] = self.of(word.value, file, 1)
        return single, listed

    def _is_one_value(self, value, field, file):
        """A unique column holds one row per value, but any number of rows with NULL; F("x") compares with another column."""
        if isinstance(value, ast.Constant):
            return value.value is not None
        if self._may_be_expression(value, file, 0):
            return False
        if field is not None and field.null is False:
            return True
        found = self.model.type_of(value, file)
        return found is not None and not found.optional and found.kind != "none"

    def _may_be_expression(self, value, file, depth):
        """The value names a column of the row or rows of another query: F("title"), F("title") + "x", a function that returns one."""
        found = self.model.type_of(value, file)
        if found is not None and found.name.startswith("builtins.") and not found.name.startswith(("builtins.list", "builtins.tuple", "builtins.set", "builtins.dict")):
            return False
        for node in ast.walk(value):
            if isinstance(node, ast.Call):
                name = self._called(node, file)
                if last_part(name) in OWN_QUERY or name.startswith(EXPRESSIONS) and not name.startswith("django.db.models.manager.") and last_part(name) not in KEEPS_ROWS:
                    return True
                functions = self.model.resolve_call(node, file) if depth < MAX_DEPTH else []
                if any(self._may_be_expression(item.value, function.file, depth + 1) for function in functions if function.name != "__init__"
                       for item in own_nodes(function.node) if isinstance(item, ast.Return) and item.value is not None):
                    return True
            elif isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Load) and depth < MAX_DEPTH:
                definition = self.model.resolve(node, file) if dotted_text(node) else None
                constant = self.model.value_of(definition) if definition is not None and definition.kind == "constant" else None
                values = [(item, file) for item in self._values_of(node, file)] + ([(constant, definition.file)] if constant is not None else [])
                if any(self._may_be_expression(item, other, depth + 1) for item, other in values):
                    return True
        return False

    def _called(self, node, file):
        """Dotted name of the function a call runs; an empty text when it is not known."""
        definition = self.model.resolve(node.func, file) if isinstance(node, ast.Call) and dotted_text(node.func) else None
        return definition.name if definition is not None else ""

    def _values_of(self, node, file):
        """Expressions a local name may stand for."""
        frames = self.model.frames(node, file) if isinstance(node, ast.Name) else []
        if not frames:
            return []
        found = self.model.scope(frames[-1].node).reaching(node.id, frames[-1].steps, self.model.around([frames[-1]], node))
        return [binding.value for binding, _flag in found if binding.kind in ("assign", "annotation") and isinstance(binding.value, ast.AST)]

    # ---- one row of the table is one item ----
    def _row_once(self, node, info, file, depth):
        """No row of the model comes twice: nothing on the way of the queryset joins a relation with many rows."""
        if depth > MAX_DEPTH or not self._sorted_once(info, set(), 0):
            return False
        names = set()
        while isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in KEEPS_ROWS:
            texts = self._lookups(node, names, file)
            if texts is None or not all(self._one_each(text, info, names) for text in texts):
                return False
            node = node.func.value
        if isinstance(node, ast.Call):   # orders_of(user): what the function returns
            functions = self.model.resolve_call(node, file)
            returns = [item.value for item in own_nodes(functions[0].node) if isinstance(item, ast.Return)] if len(functions) == 1 else []
            return len(returns) == 1 and not functions[0].node.decorator_list and self._row_once(returns[0], info, functions[0].file, depth + 1)
        if isinstance(node, ast.Name):
            values = self._values_of(node, file)
            frames = self.model.frames(node, file)
            every = self.model.scope(frames[-1].node).all_bindings(node.id) if frames else []
            return len(values) == 1 and len(every) == 1 and self._row_once(values[0], info, file, depth + 1)
        if not isinstance(node, ast.Attribute):
            return False
        relation = self._parent_rows(node, file)
        if relation is not None and (relation.relation.through or "m2m" in relation.relation.kind and relation.relation.field is None):
            return False
        return self._plain_manager(self.model.type_of(node, file), info, depth)

    def _sorted_once(self, info, names, depth):
        """Meta.ordering names columns of the row itself; order_by("customer") takes the ordering of the customer."""
        if info.ordering is None:
            return True
        texts = self._texts(info.ordering, info.cls.file, False) if depth < MAX_DEPTH else None
        return texts is not None and all(self._one_each(text, info, names, depth + 1) for text in texts)

    def _plain_manager(self, found, info, depth):
        """The manager gives the rows of the table: get_queryset() of the library, or one of the project that joins nothing."""
        if found is None or found.kind != "manager":
            return False
        cls = self.model.class_info(found.definition) if found.definition is not None else None
        if cls is None:
            return found.name.startswith("django.db.models.")
        if any(name in cls.methods for name in ("all", "using", "_clone", "_chain")):
            return False
        owner, member = cls.find("get_queryset")
        if owner is None:
            return False
        if isinstance(owner, ExternalClass):
            return owner.name.startswith("django.db.models.")
        returns = [item.value for item in own_nodes(member.node) if isinstance(item, ast.Return)] if hasattr(member, "parameters") else []
        node, names = returns[0] if len(returns) == 1 else None, set()
        while isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in KEEPS_ROWS:
            texts = self._lookups(node, names, member.file)
            if texts is None or not all(self._one_each(text, info, names) for text in texts):
                return False
            node = node.func.value
        return node is not None and ast.unparse(node) == "super().get_queryset()" and all(isinstance(item, ExternalClass) for item in owner.mro[1:])

    def _lookups(self, call, names, file):
        """Texts of the call that name columns; None when a part cannot be read. New names of annotate() go to `names`."""
        method, found = call.func.attr, []
        if method in ("all", "distinct", "reverse", "using", "only", "defer", "select_related", "prefetch_related", "select_for_update", "iterator", "none"):
            return []
        for item in call.args:
            texts = self._texts(item, file, False)
            if texts is None:
                return None
            found += texts
        for word in call.keywords:
            if word.arg is None:
                return None
            if method in ("filter", "exclude"):
                found.append(word.arg)
            elif word.arg not in ("flat", "named"):
                names.add(word.arg)
            compared = method in ("filter", "exclude") or word.arg in ("flat", "named")
            if compared and self._may_be_expression(word.value, file, 0) and not isinstance(word.value, ast.Call):
                return None
            texts = self._texts(word.value, file, compared)
            if texts is None:
                return None
            found += texts
        return found

    def _texts(self, node, file, value, window=False):
        """value: the node is compared with a column, its texts are data. window: inside Window(), where an aggregate groups nothing."""
        if isinstance(node, ast.Constant):
            return [node.value] if isinstance(node.value, str) and not value else []
        if isinstance(node, (ast.BinOp, ast.UnaryOp, ast.List, ast.Tuple)):
            parts = [child for child in ast.iter_child_nodes(node) if isinstance(child, ast.expr)]
        elif isinstance(node, ast.Call) and self._called(node, file).startswith(EXPRESSIONS):
            name = last_part(self._called(node, file))
            if name in OWN_QUERY or name in AGGREGATES and not window:   # an aggregate gives one row per group
                return []
            if name in MAY_REPEAT:
                return None
            found = [word.arg for word in node.keywords if name in ("Q", "When") and word.arg != "then"]
            parts, value = node.args + [word.value for word in node.keywords if word.arg != "output_field"], False
            texts = [self._texts(part, file, name in ("Q", "When") and part not in node.args, window or name == "Window") for part in parts]
            return None if None in texts or None in found else found + [text for item in texts for text in item]
        elif isinstance(node, ast.Name) and self._values_of(node, file):
            parts = [item for item in self._values_of(node, file) if not value or self._called(item, file).startswith(EXPRESSIONS)]
        else:
            text = self.django.constant(node, file) if not value else None
            return [text] if isinstance(text, str) else [] if value else None
        found = []
        for part in parts:
            texts = self._texts(part, file, value, window) if not isinstance(part, ast.Starred) else None
            if texts is None:
                return None
            found += texts
        return found

    def _one_each(self, text, info, names, depth=0):
        """The column belongs to the row itself or to the one object a foreign key leads to."""
        current = info
        for part in text.lstrip("-+").split("__"):
            if current is None:
                return False
            if part in ("?", "pk", "id") or current is info and part in names:
                return True
            relation = current.relations.get(part)
            if relation is None or not relation.forward:
                relation = next((item for item in current.relations.values() if not item.forward and item.related_query_name == part), None)
            if relation is not None:
                if relation.many or relation.kind not in ("fk", "o2o", "reverse_o2o"):
                    return False
                current = self.django.model(relation.target) if relation.target else None
                if current is None and text.lstrip("-+").endswith(part):
                    return True
                continue
            return part in current.fields or part.endswith("_id") and part[:-3] in current.relations
        return current is info or self._sorted_once(current, set(), depth)   # the text ends at a relation: order_by("customer")


def _page_size(model, info):
    """Largest page self.paginate_queryset(rows) gives: page_size, or max_page_size when the client may ask for another size; None: not known."""
    django = model.django
    if not _has_pages(model, info) or attribute_changes(model, [info], "pagination_class") or set_from_outside(model, [info], "pagination_class"):
        return None
    if any(not is_test_path(file) for name in ("page_size", "max_page_size", "max_limit", "default_limit", "_paginator", "paginator") for _to, _value, _node, file in model.stores_of(name, tests=False)):
        return None   # self.paginator.page_size = 5000
    attribute = info.attributes.get("pagination_class")
    if attribute is not None:
        definition = model.resolve(attribute.value, attribute.file) if attribute.value is not None and dotted_text(attribute.value) else None
        name = definition.name if definition is not None else None
    else:
        name = _rest_setting(model, "DEFAULT_PAGINATION_CLASS")
    if not isinstance(name, str):
        return None
    pages = model.class_info(name)
    options = {} if pages is None else pages.attributes
    if pages is not None and (pages.unknown_base or set(pages.methods) - PAGE_READERS - {name for name in pages.methods if name.startswith("_")}):
        return None   # get_page_size(), get_limit(), page_size as a property

    def option(key):
        found = options.get(key)
        return django.constant(found.value, found.file) if found is not None else None
    known = pages is not None and model.is_subclass(pages, "rest_framework.pagination.BasePagination") or name.startswith("rest_framework.pagination.")
    if not known:
        return None
    limits = name.endswith("LimitOffsetPagination") or pages is not None and model.is_subclass(pages, "rest_framework.pagination.LimitOffsetPagination")
    own = "default_limit" if limits else "page_size"
    usual = option(own) if own in options else _rest_setting(model, "PAGE_SIZE")
    if limits or option("page_size_query_param") is not None or "page_size_query_param" in options and constant_value(options["page_size_query_param"].value, "") is not None:
        largest = option("max_limit" if limits else "max_page_size")   # the client asks for a size: up to this one, the usual one when it asks for none
        return max(usual or 0, largest) if isinstance(largest, int) and (usual is None or isinstance(usual, int)) else None
    return usual if isinstance(usual, int) else None


def _has_pages(model, info):
    """The pages of the view are those of the library, nothing of it is written anew."""
    if info.unknown_base or not model.is_subclass(info, "rest_framework.generics.GenericAPIView"):
        return False   # APIView and ViewSet know no pages, whatever the settings say
    if {"_paginator", "paginator"} & set(info.attributes):   # self._paginator = None
        return False
    return not any(name in info.methods and not isinstance(info.find(name)[0], ExternalClass) for name in ("pagination_class", "paginator", "paginate_queryset", "get_paginated_response"))


def _rest_setting(model, key):
    if model.django.settings_elsewhere or model.django.setting_unknown("REST_FRAMEWORK", key):
        return None
    values = []
    for setting in model.django.setting("REST_FRAMEWORK"):
        if isinstance(setting.node, ast.Dict):
            values += [constant_value(value) for name, value in zip(setting.node.keys, setting.node.values) if constant_value(name) == key]
    return values[0] if len(set(values)) == 1 else None
