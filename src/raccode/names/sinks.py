"""Functions of the project that hand a parameter on as names of a query: def sort_queryset(queryset, allowed, default): queryset.order_by(...).
The names stand at the call, the query stands in the function: nobody sees them together."""
import ast

from raccode.model.base import Record, parameters_of

BY_KEYS = {"filter", "exclude", "get", "get_or_create", "update_or_create"}
BY_VALUE = {"order_by", "latest", "earliest"}
BY_ELEMENTS = BY_VALUE | {"values", "values_list", "only", "defer"}
SAME_ROWS = {"all", "filter", "exclude", "order_by", "select_related", "prefetch_related", "distinct", "using", "reverse", "none"}
KEEPS_MODEL = SAME_ROWS | {"annotate", "alias", "only", "defer", "select_for_update"}
MANAGERS = {"objects", "_default_manager", "_base_manager"}
QUERY_CALLS = tuple(name + "(" for name in sorted(BY_KEYS | BY_ELEMENTS))


class Sink(Record):
    """rows and names are parameters of the function; way says how the names are given: value, elements or keys."""
    __slots__ = ("function", "rows", "names", "way")


class QuerySinks:
    def __init__(self, model):
        self.model = model
        self._found = {}   # {FunctionInfo: [Sink]}

    def of(self, function):
        """Sinks of one function of the project: it is read when a call of it is looked at, never the whole project."""
        if function not in self._found:
            self._found[function] = list(self._read(function))
        return self._found[function]

    def _read(self, function):
        parameters = {item.name: item for item in parameters_of(function.node) if item.kind not in ("vararg", "kwarg")}
        source = self.model.source(function.file)
        if len(parameters.keys() - {"self", "cls"}) < 2 or not any(word in source for word in QUERY_CALLS):
            return
        for node in ast.walk(function.node):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in BY_KEYS | BY_ELEMENTS \
                    and self.model.enclosing_function(node, function.file) == function:
                yield from self._sinks_of(function, parameters, node, node.func.attr)

    def _sinks_of(self, function, parameters, call, method):
        rows = parameters.get(root_name(call.func.value))
        if rows is None or rows.name in ("self", "cls"):
            return
        if method in BY_KEYS:
            for keyword in call.keywords:
                if keyword.arg is None and isinstance(keyword.value, ast.Name) and keyword.value.id in parameters \
                        and not self._is_set(function.node, keyword.value.id):
                    yield Sink(function=function, rows=rows, names=parameters[keyword.value.id], way="keys")
            return
        for argument in call.args:
            starred = isinstance(argument, ast.Starred)
            for name in {item.id for item in ast.walk(argument) if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Load)}:
                if starred and name in parameters and isinstance(argument.value, ast.Name) and not self._is_set(function.node, name):
                    yield Sink(function=function, rows=rows, names=parameters[name], way="elements")
                elif not starred and method in BY_VALUE:
                    if name in parameters and not self._is_set(function.node, name):
                        yield Sink(function=function, rows=rows, names=parameters[name], way="value")
                    allowed = parameters.get(self._allowed(function.node, name))
                    if allowed is not None and allowed is not rows:
                        yield Sink(function=function, rows=rows, names=allowed, way="elements")

    @staticmethod
    def _is_set(function, name):
        return any(isinstance(item, ast.Name) and item.id == name and isinstance(item.ctx, ast.Store) for item in ast.walk(function))

    @staticmethod
    def _allowed(function, name):
        """X of a test `name in X` in the function."""
        for item in ast.walk(function):
            if isinstance(item, ast.Compare) and len(item.ops) == 1 and isinstance(item.ops[0], ast.In) and isinstance(item.left, ast.Name) \
                    and item.left.id == name and isinstance(item.comparators[0], ast.Name):
                return item.comparators[0].id
        return None


def root_name(node):
    """queryset of queryset.filter(active=True).order_by(...); None for order.lines.order_by(...), those are rows of another model"""
    while not isinstance(node, ast.Name):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in KEEPS_MODEL:
            node = node.func.value
        elif isinstance(node, ast.Attribute) and node.attr in MANAGERS:
            node = node.value
        else:
            return None
    return node.id
