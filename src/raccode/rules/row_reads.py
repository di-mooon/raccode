"""row_reads.py - what a function asks the database for one row it gets.

RowReads(model).of(function, parameter, table) -> [RowRead]: the relations read from the row (order.customer, order.customer.city), the
queries over its rows (order.lines.count()), also through properties and methods of the model, functions the row is handed to and
the __str__ of an object that is shown. A read whose way cannot be followed is left out."""
import ast

from raccode.syntax import own_nodes

MAX_STEPS = 4   # functions between the row and the read
ONE, MANY, QUERY = "one", "many", "query"   # a related object, rows a prefetch answers, a query that nothing loaded answers
LAZY_STEPS = {"all", "filter", "exclude", "order_by", "distinct", "annotate", "alias", "reverse", "using", "only", "defer", "select_related", "prefetch_related",
              "values", "values_list", "union", "extra"}
ASKING_STEPS = {"get", "first", "last", "count", "exists", "aggregate", "in_bulk", "earliest", "latest", "iterator"}
FROM_CACHE = {"count", "exists"}   # the prefetched rows answer them
ALL_READ_BY = {"list", "tuple", "set", "frozenset", "sorted", "len", "sum", "any", "all", "max", "min", "dict", "enumerate", "bool", "next", "str", "iter", "map", "zip",
               "join", "format", "format_html", "format_html_join", "mark_safe"}
SHOWN_BY = {"str", "format", "format_html", "force_str", "escape", "conditional_escape"}
KEEPING = ("cache", "memoize")   # @lru_cache: the next row may not ask again
OWN_CACHE = {"fields_cache", "_prefetched_objects_cache", "is_cached"}   # the code looks itself whether the object is loaded
ANY_NAME = "*"
CONTENT_TYPE = "django.contrib.contenttypes.models.ContentType"


class RowRead:
    """path: ("customer", "city") from the row; kind: ONE, MANY or QUERY; sure: no condition stands before it;
    direct: written in the function itself, not in one it calls."""
    __slots__ = ("path", "kind", "file", "line", "sure", "direct")

    def __init__(self, path, kind, file, line, sure=True, direct=True):
        self.path, self.kind, self.file, self.line, self.sure, self.direct = tuple(path), kind, file, line, sure, direct

    def behind(self, path, file, line, sure):
        return RowRead(tuple(path) + self.path, self.kind, file, line, sure and self.sure, False)

    @property
    def lookup(self):
        return "__".join(self.path)


class Row:
    """An object reached from the row; table: ModelInfo or None (a model of a library)."""
    def __init__(self, table, path):
        self.table, self.path = table, tuple(path)


class Rows(Row):
    """Rows of a relation of the row; plain: exactly the ones a prefetch loads."""
    def __init__(self, table, path, plain):
        super().__init__(table, path)
        self.plain = plain


class RowReads:
    def __init__(self, model):
        self.model, self.known = model, {}

    def of(self, function, parameter, table, steps=0):
        """The reads in the order of the text; the paths start at the row. A row that knows its owner (the lines of order.lines.all() have
        their order) is not asked for it."""
        key = function.key, parameter, table.name
        if key not in self.known:
            self.known[key] = []   # a function that calls itself
            if steps < MAX_STEPS and not any(any(word in (name or "") for word in KEEPING) and "cached_property" not in name for name in function.decorators):
                self.known[key] = [read for read in _Body(self, function, parameter, table, steps).reads()
                                   if self.turn_back(read, table) or read.kind == QUERY]
        return self.known[key]

    def turn_back(self, read, table):
        """payments.order is the row itself: leaves such steps out of the path; False when nothing is left."""
        path, tables, came = [], [table], []
        for name in read.path:
            relation = tables[-1].relations.get(name) if tables[-1] is not None else None
            back = came[-1].field if came and came[-1] is not None and came[-1].kind in ("reverse_fk", "reverse_o2o") else None
            if back is not None and back.name == name:
                path.pop(), tables.pop(), came.pop()
                continue
            path.append(name)
            came.append(relation)
            tables.append(self.model.django.model(relation.target) if relation is not None and relation.target else None)
        if len(path) < len(read.path) and not path:
            return False
        read.path = tuple(path)
        return True

    def of_method(self, table, name, steps=0):
        """Reads of a method or property of the model for the object itself."""
        method = table.cls.methods.get(name) if table is not None else None
        if getattr(method, "node", None) is None or method.is_static or method.is_classmethod or not method.parameters:
            return []
        return self.of(method, method.parameters[0].name, table, steps)

    def of_shown(self, table, steps=0):
        """Reads of str(object)."""
        return self.of_method(table, "__str__", steps)

    def result(self, table, name):
        """The object a property gives: a Row from the object itself, when the body only returns it."""
        method = table.cls.methods.get(name)
        returns = [item for item in own_nodes(method.node) if isinstance(item, ast.Return)] if getattr(method, "node", None) is not None else []
        if len(returns) != 1 or returns[0].value is None or not method.parameters:
            return None
        found = _Body(self, method, method.parameters[0].name, table, MAX_STEPS).locate(returns[0].value)
        return found if type(found) is Row and found.path else None


class _Body:
    def __init__(self, owner, function, parameter, table, steps):
        self.owner, self.model, self.function, self.file, self.steps = owner, owner.model, function, function.file, steps
        self.nodes = list(own_nodes(function.node))
        self.parents = {id(child): parent for parent in self.nodes + [function.node] for child in ast.iter_child_nodes(parent)}
        self.names, self.found = {parameter: Row(table, ())}, []
        self.values = {item.targets[0].id: item.value for item in self.nodes if isinstance(item, ast.Assign) and len(item.targets) == 1 and isinstance(item.targets[0], ast.Name)}
        self.follow_names(parameter)

    def follow_names(self, parameter):
        stored = [item.id for item in self.nodes if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Store)]
        if parameter in stored:
            self.names = {}
        for _ in range(2):   # user = order.user; city = user.city
            for item in self.nodes:
                target, value, is_loop = None, None, False
                if isinstance(item, ast.Assign) and len(item.targets) == 1:
                    target, value = item.targets[0], item.value
                elif isinstance(item, ast.NamedExpr):
                    target, value = item.target, item.value
                elif isinstance(item, (ast.For, ast.comprehension)):
                    target, value, is_loop = item.target, item.iter, True
                if is_loop and isinstance(target, ast.Tuple) and len(target.elts) == 2 and isinstance(value, ast.Call) and _called_name(value) == "enumerate" and value.args:
                    target, value = target.elts[1], value.args[0]
                if not isinstance(target, ast.Name) or stored.count(target.id) != 1:
                    continue
                known = self.locate(value)
                if is_loop:
                    known = Row(known.table, known.path) if isinstance(known, Rows) and known.plain else None
                if known is not None:
                    self.names[target.id] = known

    # ---------- expressions ----------
    def locate(self, node):
        if isinstance(node, ast.Name):
            return self.names.get(node.id)
        if isinstance(node, ast.Attribute):
            owner = self.locate(node.value)
            if type(owner) is not Row or owner.table is None:
                return None
            relation = owner.table.relations.get(node.attr)
            if relation is None:
                behind = self.owner.result(owner.table, node.attr) if self.steps < MAX_STEPS and node.attr not in owner.table.fields and getattr(
                    owner.table.cls.methods.get(node.attr), "is_property", False) else None
                return Row(behind.table, owner.path + behind.path) if behind is not None else None
            table = self.model.django.model(relation.target) if relation.target else None
            return Rows(table, owner.path + (node.attr,), True) if relation.many else Row(table, owner.path + (node.attr,))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in LAZY_STEPS:
            owner = self.locate(node.func.value)
            return Rows(owner.table, owner.path, owner.plain and node.func.attr == "all") if isinstance(owner, Rows) else None
        if isinstance(node, ast.BoolOp):
            return self.locate(node.values[0])
        return None

    def is_sure(self, node, path):
        """Every row gets to the node: no condition stands before it, except whether the row has the object:
        order.customer.name if order.customer_id else "-"."""
        child, parent = node, self.parents.get(id(node))
        while parent is not None:
            if isinstance(parent, (ast.ExceptHandler, ast.match_case)) or not self.lets_pass(parent, child, path) \
                    or any(self.may_leave(item, path) for item in statements_before(parent, child)):
                return False
            child, parent = parent, self.parents.get(id(parent))
        return True

    def lets_pass(self, parent, child, path):
        """The conditions of the parent let every row with the object get to the child."""
        if isinstance(parent, (ast.If, ast.IfExp, ast.While)):
            return child is parent.test or self.has_object(parent.test, path) is (is_in(child, parent.body))
        if isinstance(parent, ast.BoolOp):
            before = parent.values[:next(place for place, item in enumerate(parent.values) if item is child)]
            return all(self.has_object(item, path) is isinstance(parent.op, ast.And) for item in before)
        if isinstance(parent, ast.Compare):   # 0 < a < b stops early
            return child is parent.left or child is parent.comparators[0]
        if isinstance(parent, (ast.For, ast.AsyncFor)) and is_in(child, parent.body):
            return self.goes_round(parent.iter)
        if isinstance(parent, ast.comprehension) and child is not parent.iter:
            return all(self.has_object(item, path) is True for item in parent.ifs[:next((place for place, item in enumerate(parent.ifs) if item is child), 0)])
        if isinstance(parent, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            before = parent.generators[:next((place for place, item in enumerate(parent.generators) if item is child), len(parent.generators))]
            return all(self.goes_round(generator.iter) and all(self.has_object(item, path) is True for item in generator.ifs) for generator in before)
        return True

    def goes_round(self, rows):
        """The loop has something to go through: rows of the row, a query for it, or values written in the code."""
        if isinstance(rows, ast.Call) and _called_name(rows) in ("enumerate", "sorted", "list", "reversed", "set") and rows.args:
            rows = rows.args[0]
        return isinstance(self.locate(rows), Rows) or self.names_row(rows) and getattr(self.model.type_of(rows, self.file), "kind", None) == "queryset" or isinstance(rows, (ast.Tuple, ast.List, ast.Set)) and bool(rows.elts)

    def may_leave(self, statement, path):
        """The statement ends the function (or the round of the loop) for some rows that have the object."""
        for item in nodes_of(statement):
            if not isinstance(item, (ast.Return, ast.Raise, ast.Break, ast.Continue)):
                continue
            child, parent, is_known = item, self.parents.get(id(item)), False
            while child is not statement and not is_known:
                is_known = isinstance(parent, (ast.For, ast.While)) and isinstance(item, (ast.Break, ast.Continue)) or isinstance(parent, ast.ExceptHandler) or isinstance(parent, ast.If) and self.has_object(parent.test, path) is (not is_in(child, parent.body))
                child, parent = parent, self.parents.get(id(parent))
            if not is_known:
                return True
        return False

    def has_object(self, test, path):
        """What the test says about the object at the path: True when it is there, False when it is missing, None: it asks something else."""
        if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
            found = self.has_object(test.operand, path)
            return None if found is None else not found
        if isinstance(test, ast.BoolOp):
            wanted = isinstance(test.op, ast.And)
            return wanted if all(self.has_object(item, path) is wanted for item in test.values) else None
        if isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], (ast.Is, ast.IsNot)) and ast.unparse(test.comparators[0]) == "None":
            found = self.has_object(test.left, path)
            return found if found is None or isinstance(test.ops[0], ast.IsNot) else not found
        if isinstance(test, ast.Call) and _called_name(test) == "hasattr" and len(test.args) == 2 and isinstance(test.args[1], ast.Constant):
            row = self.locate(test.args[0])
            return True if type(row) is Row and row.path + (test.args[1].value,) == tuple(path)[:len(row.path) + 1] else None
        if isinstance(test, ast.Call) and isinstance(test.func, ast.Attribute) and test.func.attr in ("exists", "count") and not test.args:
            test = test.func.value
        found = self.locate(test.value if isinstance(test, ast.NamedExpr) else test)
        if isinstance(found, Row) and found.path and found.path == tuple(path)[:len(found.path)]:
            return True
        owner = self.locate(test.value) if isinstance(test, ast.Attribute) and test.attr.endswith("_id") else None
        return True if type(owner) is Row and owner.path + (test.attr[:-3],) == tuple(path)[:len(owner.path) + 1] else None

    # ---------- reads ----------
    def add(self, node, path, kind):
        keys = [()] if path else [()] + [(item.attr[:-3],) for item in ast.walk(node) if isinstance(item, ast.Attribute) and item.attr.endswith("_id")]
        self.found.append(RowRead(path, kind, self.file, node.lineno, any(self.is_sure(node, tuple(path) + key) for key in keys)))   # Zone.objects.get(pk=order.zone_id)

    def add_behind(self, node, path, reads):
        self.found += [read.behind(path, self.file, node.lineno, self.is_sure(node, tuple(path) + read.path)) for read in reads]

    def reads(self):
        if any(isinstance(node, ast.Attribute) and node.attr in OWN_CACHE or self.asks_for_annotation(node) for node in self.nodes):
            return []
        for node in self.nodes:
            if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
                self.read_attribute(node)
            elif isinstance(node, ast.Call):
                self.read_call(node)
            if isinstance(node, (ast.FormattedValue, ast.BinOp)):
                self.read_text(node)
            if isinstance(node, ast.expr):
                self.read_rows(node)
        filled = self.filled() if self.found else ()
        return sorted([read for read in self.found if not any(path == read.path[:len(path)] or path[-1] == ANY_NAME and path[:-1] == read.path[:len(path) - 1]
                                                             for path in filled)], key=lambda read: read.line)

    def asks_for_annotation(self, node):
        """hasattr(order, "lines_count"): the list annotates the value, the rest of the function is for one object. A computed name may be one."""
        if not (isinstance(node, ast.Call) and _called_name(node) in ("hasattr", "getattr") and len(node.args) > (_called_name(node) == "getattr") + 1):
            return False
        row, name = self.locate(node.args[0]), node.args[1].value if isinstance(node.args[1], ast.Constant) else None
        return type(row) is Row and row.table is not None and name not in row.table.fields and name not in row.table.relations and name not in row.table.cls.methods

    def filled(self, steps=3):
        """Paths the code sets itself, also in the functions it gives the row to: order.customer = found, setattr(order, name, found), self.fill(order).
        ANY_NAME as the last step: the name is computed."""
        found = set()
        for node in self.nodes:
            if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store) and type(self.locate(node.value)) is Row:
                found.add(self.locate(node.value).path + (node.attr,))
            if not isinstance(node, ast.Call):
                continue
            given = [(place, self.locate(value)) for place, value in list(enumerate(node.args)) + [(word.arg, word.value) for word in node.keywords if word.arg]]
            given = [(place, value) for place, value in given if type(value) is Row]
            if _called_name(node) == "setattr" and given and len(node.args) == 3:
                found.add(given[0][1].path + (node.args[1].value if isinstance(node.args[1], ast.Constant) else ANY_NAME,))
            owner = self.locate(node.func.value) if isinstance(node.func, ast.Attribute) else None
            method = owner.table.cls.methods.get(node.func.attr) if type(owner) is Row and owner.table is not None else None
            handed = [(method, method.parameters[0].name, owner)] if getattr(method, "node", None) is not None and method.parameters and not method.is_static else []
            handed += [(function, name, value) for function in (self.model.resolve_call(node, self.file) or () if given else ()) for name, value in arguments_of(function, given)]
            for function, name, value in handed if steps else ():
                found |= {value.path + path for path in _Body(self.owner, function, name, value.table, self.steps).filled(steps - 1)}
        return found

    def read_attribute(self, node):
        owner = self.locate(node.value)
        if type(owner) is not Row or owner.table is None:
            return
        relation = owner.table.relations.get(node.attr)
        if relation is not None:
            if not relation.many and relation.target != CONTENT_TYPE:
                self.add(node, owner.path + (node.attr,), ONE)
            return
        method = owner.table.cls.methods.get(node.attr) if node.attr not in owner.table.fields else None
        if getattr(method, "is_property", False) or getattr(method, "decorators", None) and any((name or "").endswith("cached_property") for name in method.decorators):
            self.add_behind(node, owner.path, self.owner.of_method(owner.table, node.attr, self.steps + 1))

    def read_call(self, node):
        name = node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id if isinstance(node.func, ast.Name) else ""
        owner = self.locate(node.func.value) if isinstance(node.func, ast.Attribute) else None
        if type(owner) is Row and owner.table is not None:
            method = owner.table.cls.methods.get(name)
            if getattr(method, "node", None) is not None and not method.is_property:
                self.add_behind(node, owner.path, self.owner.of_method(owner.table, name, self.steps + 1))
            return
        given = [(place, self.locate(value)) for place, value in list(enumerate(node.args)) + [(word.arg, word.value) for word in node.keywords if word.arg]]
        if name not in ALL_READ_BY and any(isinstance(value, Rows) for _place, value in given):
            self.read_handed_rows(node, [(place, value) for place, value in given if isinstance(value, Rows)])
        given = [(place, value) for place, value in given if type(value) is Row and value.table is not None]
        if name in SHOWN_BY:
            for _place, value in given:
                self.show(node, value)
        elif given and self.steps < MAX_STEPS:
            for function in self.model.resolve_call(node, self.file) or ():
                self.read_function(node, function, given)
        if name in ASKING_STEPS and isinstance(node.func, ast.Attribute) and not isinstance(owner, Rows) and self.names_row(node):
            rows = self.model.type_of(node.func.value, self.file)
            if rows is not None and rows.kind in ("queryset", "manager"):
                self.add(node, (), QUERY)

    def names_row(self, node):
        return any(isinstance(item, ast.Name) and item.id in self.names for item in ast.walk(node))

    def read_handed_rows(self, node, given):
        """comma_list(order.lines.all()): the function goes through its argument."""
        for function in self.model.resolve_call(node, self.file) or ():
            for name, value in arguments_of(function, given):
                body = _Body(self.owner, function, name, value.table, MAX_STEPS)
                body.names = {name: Rows(value.table, ("",), True)}
                stored = min([item.lineno for item in body.nodes if isinstance(item, ast.Name) and item.id == name and isinstance(item.ctx, ast.Store)], default=None)
                if any(is_read_through(item, name) and body.is_sure(item, ("",)) and (stored is None or getattr(item, "iter", item).lineno <= stored) for item in body.nodes):
                    self.add(node, value.path, MANY if value.plain else QUERY)

    def read_function(self, node, function, given):
        for name, value in arguments_of(function, given):
            self.add_behind(node, value.path, self.owner.of(function, name, value.table, self.steps + 1))

    def read_text(self, node):
        """f"{order.customer}", "%s" % order.customer"""
        if isinstance(node, ast.BinOp):
            is_text = isinstance(node.op, ast.Mod) and isinstance(node.left, ast.Constant) and isinstance(node.left.value, str)
            values = (node.right.elts if isinstance(node.right, ast.Tuple) else [node.right]) if is_text else []
        else:
            values = [node.value]
        for value in map(self.locate, values):
            if type(value) is Row:
                self.show(node, value)

    def show(self, node, value):
        if value.table is not None:
            self.add_behind(node, value.path, self.owner.of_shown(value.table, self.steps + 1))

    def read_rows(self, node):
        """A queryset over the rows of the row, at the place that runs it."""
        rows = self.locate(node)
        if rows is None and isinstance(node, (ast.Name, ast.Call)) and self.is_run_by(node, self.parents.get(id(node))):
            asked = self.values.get(node.id) if isinstance(node, ast.Name) else node
            if isinstance(asked, ast.Call) and self.names_row(asked) and getattr(self.model.type_of(asked, self.file), "kind", None) == "queryset":
                self.add(node, (), QUERY)
            return
        if not isinstance(rows, Rows) or isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            return
        parent = self.parents.get(id(node))
        if isinstance(parent, ast.Attribute):
            call = self.parents.get(id(parent))
            if isinstance(call, ast.Call) and call.func is parent and parent.attr in ASKING_STEPS:
                is_kept = parent.attr in FROM_CACHE or parent.attr == "first" and rows.table is not None and rows.table.ordering is not None
                self.add(node, rows.path, MANY if rows.plain and is_kept and not call.args else QUERY)
            return
        if self.is_run_by(node, parent) or isinstance(parent, ast.Subscript) and node is parent.value or isinstance(parent, (ast.FormattedValue, ast.Return)):
            self.add(node, rows.path, MANY if rows.plain else QUERY)

    @staticmethod
    def is_run_by(node, parent):
        """for line in <node>, list(<node>), if <node>, *<node>"""
        return isinstance(parent, (ast.For, ast.comprehension)) and node is parent.iter or isinstance(parent, ast.Starred) \
            or isinstance(parent, (ast.If, ast.IfExp)) and node is parent.test \
            or isinstance(parent, ast.Call) and node in parent.args and _called_name(parent) in ALL_READ_BY


def arguments_of(function, given):
    """[(name of the parameter, value)] of [(place or name, value)]"""
    names = [parameter.name for parameter in function.parameters if parameter.kind not in ("vararg", "kwarg")]
    if function.cls is not None and not function.is_static:
        names = names[1:]
    found = [(place if isinstance(place, str) else names[place] if place < len(names) else None, value) for place, value in given]
    return [(name, value) for name, value in found if name in names]


def nodes_of(statement):
    """The statement and all in it, without the bodies of functions and classes."""
    found, pending = [], [statement]
    while pending:
        node = pending.pop()
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            found.append(node)
            pending.extend(ast.iter_child_nodes(node))
    return found


def is_in(node, body):
    return node is body or isinstance(body, list) and any(item is node for item in body)


def statements_before(parent, child):
    """The statements of the same block above the child."""
    for name in ("body", "orelse", "finalbody"):
        block = getattr(parent, name, None)
        if isinstance(block, list) and is_in(child, block):
            above = block[:next(place for place, item in enumerate(block) if item is child)]
            return above + parent.body if name == "orelse" and isinstance(parent, (ast.Try, ast.For, ast.While)) else above
    return []


def is_read_through(node, name):
    return isinstance(node, (ast.For, ast.comprehension)) and isinstance(node.iter, ast.Name) and node.iter.id == name \
        or isinstance(node, ast.Call) and _called_name(node) in ALL_READ_BY and any(isinstance(item, ast.Name) and item.id == name for item in node.args)


def _called_name(call):
    return call.func.attr if isinstance(call.func, ast.Attribute) else call.func.id if isinstance(call.func, ast.Name) else ""
