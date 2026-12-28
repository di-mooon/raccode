"""Texts a variable, a list or a dictionary may hold, read from the code around it without running the data flow.

    written = Texts(model)
    written.values(node, file)     -> [(text, node, file)] that one text variable may be
    written.elements(node, file)   -> the same of the items of a list
    written.keys(node, file)       -> the same of the keys of a dictionary given with **

Only texts that are written somewhere are given; what comes from outside is left out, so a rule can speak about these alone."""
import ast
import functools

from raccode.model.base import SCOPE_NODES, constant_value, dotted_text, own_nodes

STRIPS = {"lstrip", "strip", "removeprefix"}
CHANGES = STRIPS | {"rstrip", "removesuffix", "replace", "lower", "upper"}
MAX_DEPTH = 5
TESTS = (ast.If, ast.IfExp, ast.While)
COMPOUND = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith, ast.Try, ast.ExceptHandler)


class Inside:
    """A function or a module read once: its own nodes, the block of each statement, the statements with blocks, what is done with each variable."""

    def __init__(self, scope):
        self.nodes, self.uses = list(own_nodes(scope)), {}
        blocks = [block for item in [scope] + self.nodes for block in (
            getattr(item, field, None) for field in ("body", "orelse", "finalbody")) if isinstance(block, list)]
        self.blocks = {id(statement): block for block in blocks for statement in block}
        self.compound = [item for item in self.nodes if isinstance(item, COMPOUND)]
        self.tests = [item for item in self.nodes if isinstance(item, TESTS)]
        self.deleted = {constant_value(target.slice) for item in ast.walk(scope) if isinstance(item, ast.Delete)   # del options["name"]
                        for target in item.targets if isinstance(target, ast.Subscript)}
        for name, use in uses_of(self.nodes):
            self.uses.setdefault(name, []).append(use)


def once(question):
    """The answer about a node is kept until the next file: rows = rows.filter(...) under twenty conditions, each asked for the ones before it,
    would be a million questions. The same text found on two ways is given once."""
    @functools.wraps(question)
    def asked(self, node, file, depth=0):
        key = (question.__name__, id(node), depth)
        if key not in self.kept:
            self.budget.check()
            found = question(self, node, file, depth)
            self.kept[key] = (node, list(dict.fromkeys(found)) if isinstance(found, list) else found)   # the node is held, so its id stays its own
        return self.kept[key][1]
    return asked


class Texts:
    def __init__(self, model, budget):
        self.model, self.budget, self.kept = model, budget, budget.kept

    # ---------- the code around a variable ----------
    def _scope(self, node, file):
        """What the function around a place, or the module, holds. It is noted at the node: the model may let the tree go, the note goes with it."""
        function = self.model.enclosing_function(node, file)
        scope = function.node if function is not None else self.model.tree(file)
        if not hasattr(scope, "names_inside"):
            scope.names_inside = Inside(scope)
        return scope.names_inside

    def _constant(self, node, file):
        """(value node, file) of a module constant or a class attribute; None for another name."""
        if dotted_text(node) is None:
            return None
        owner = None
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in ("self", "cls"):
            info = self.model.enclosing_class(node, file)
            attribute = info.attributes.get(node.attr) if info is not None else None
            if attribute is None or attribute.in_init or attribute.computed or len(attribute.assignments) != 1 or attribute.value is None:
                return None
            if any(node.attr in item.own_attributes for item in self.model.subclasses(info)):
                return None
            return attribute.value, attribute.file
        definition = self.model.resolve(node, file) if owner is None else None
        value = self.model.value_of(definition)
        return (value, definition.file) if value is not None else None

    def bindings(self, name, node, file):
        """[(kind, value, statement)] of what the function does with a variable before the place, dead assignments left out.
        kind: value, item (x[key] = ...), call (x.append(...))."""
        scope = self._scope(node, file)
        found = scope.uses.get(name, ())
        plain = [statement for kind, _value, statement in found if kind == "value"]
        loops = [item for item in scope.compound if isinstance(item, (ast.For, ast.While, ast.AsyncFor)) and covers(item, node)] \
            if found else ()

        def reaches(statement):
            if self._cut_off(scope, statement, node):
                return False
            if statement.lineno > node.lineno:
                return any(covers(loop, statement) for loop in loops)
            return not any(statement.lineno < other.lineno <= node.lineno and other is not statement and self._always(scope, other, node)
                           and not covers(other, node) for other in plain)
        return [item for item in found if reaches(item[2])], scope

    def _cut_off(self, scope, statement, node):
        """The statement stands in another branch than the place, or in a block that ends with return, raise, continue or break."""
        for item in scope.compound:
            if not covers(item, statement):
                continue
            block = next((part for part in (getattr(item, field, None) for field in ("body", "orelse"))
                          if part and covers_lines(part, statement)), None)
            if block is None or covers_lines(block, node):
                continue
            if leaves(block) or isinstance(item, ast.If) and covers(item, node) and not covers(item.test, node):
                return True
        return False

    def _always(self, scope, statement, node):
        """The assignment stands in a block that also holds the place: it runs before it."""
        block = scope.blocks.get(id(statement))
        return block is not None and covers_lines(block, node)

    # ---------- one text ----------
    @once
    def values(self, node, file, depth):
        if depth > MAX_DEPTH or node is None:
            return []
        if isinstance(node, ast.Constant):
            return [(node.value, node, file)] if isinstance(node.value, str) else []
        if isinstance(node, ast.IfExp):
            return self.values(node.body, file, depth + 1) + self.values(node.orelse, file, depth + 1)
        if isinstance(node, ast.BoolOp):
            return [found for item in node.values for found in self.values(item, file, depth + 1)]
        if isinstance(node, ast.JoinedStr):   # f"-{field}"
            parts = [part for part in node.values if not isinstance(part, ast.Constant)]
            signs = [part.value for part in node.values if isinstance(part, ast.Constant)]
            if len(parts) == 1 and not "".join(signs).strip("-+"):
                return self.values(parts[0].value, file, depth + 1)
            return []
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            if constant_value(node.left) in ("-", "+", ""):
                return self.values(node.right, file, depth + 1)
            return []
        if isinstance(node, ast.Subscript):   # {"name": "title"}[key]
            return self._values_of_mapping(node.value, file, depth)
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute) and node.func.attr == "get" and node.args:
                default = node.args[1] if len(node.args) > 1 else None
                return self._values_of_mapping(node.func.value, file, depth) + self.values(default, file, depth + 1)
            if isinstance(node.func, ast.Attribute) and node.func.attr in CHANGES and not node.keywords:
                arguments = [constant_value(item) for item in node.args]   # "customer_name".replace("customer_", "customer__")
                if len(arguments) == (2 if node.func.attr == "replace" else len(arguments[:1])) and all(isinstance(item, str) for item in arguments):
                    return [(changed(text, node.func.attr, arguments), place, where)
                            for text, place, where in self.values(node.func.value, file, depth + 1)]
            return []
        if isinstance(node, (ast.Name, ast.Attribute)):
            constant = self._constant(node, file)
            if constant is not None:
                return self.values(constant[0], constant[1], depth + 1)
        if isinstance(node, ast.Name):
            found, _scope = self.bindings(node.id, node, file)
            texts = [text for kind, value, _statement in found if kind == "value" for text in self.values(value, file, depth + 1)]
            allowed = self._allowed(node, file, depth)
            only = self._only_values(node, file)
            if only is None:
                return texts + allowed
            return [found for found in texts + allowed if found[0] in only]   # {"size": "size"}.get(sort), then if field in ("name", "-name"):
        return []

    @once
    def _values_of_mapping(self, node, file, depth):
        """Texts of the values of a dictionary that is written out."""
        if isinstance(node, ast.Dict):
            return [found for value in node.values for found in self.values(value, file, depth + 1)]
        constant = self._constant(node, file)
        if constant is not None:
            return self._values_of_mapping(constant[0], constant[1], depth + 1) if depth < MAX_DEPTH else []
        if isinstance(node, ast.Name) and depth < MAX_DEPTH:
            found, _scope = self.bindings(node.id, node, file)
            return [text for kind, value, _statement in found if kind == "value" and isinstance(value, ast.Dict)
                    for text in self._values_of_mapping(value, file, depth + 1)]
        return []

    def _allowed(self, node, file, depth):
        """if sort in ALLOWED: the variable is one of these texts there."""
        found = []
        for test, _around in self.membership(node, file):
            found += self.elements(test.comparators[0], file, depth + 1)
        return found

    def _only_values(self, node, file):
        """The texts that `if field == "name"` or `if field in ("name", "-name")` around the place lets through; None when no such question is written out."""
        for item in self._scope(node, file).tests:
            if not any(covers(part, node) for part in (item.body if isinstance(item.body, list) else [item.body])):
                continue
            for test in [item.test, *(item.test.values if isinstance(item.test, ast.BoolOp) and isinstance(item.test.op, ast.And) else ())]:
                if not isinstance(test, ast.Compare) or len(test.ops) != 1:
                    continue
                sides = [test.left, test.comparators[0]]
                if isinstance(test.ops[0], ast.Eq) and any(getattr(side, "id", None) == node.id for side in sides):
                    texts = [constant_value(side) for side in sides if isinstance(side, ast.Constant)]
                elif isinstance(test.ops[0], ast.In) and getattr(sides[0], "id", None) == node.id and isinstance(sides[1], (ast.List, ast.Tuple, ast.Set)) \
                        and all(isinstance(one, ast.Constant) for one in sides[1].elts):
                    texts = [one.value for one in sides[1].elts]
                else:
                    continue
                if texts:
                    return set(texts)
        return None

    def membership(self, node, file):
        """Comparisons `name in X` / `name not in X` of the function that let the place see only the names of X."""
        scope = self._scope(node, file)
        for item in scope.tests:
            tests, stops = [], False
            if item.lineno <= node.lineno:
                body = item.body if isinstance(item.body, list) else [item.body]
                if any(covers(part, node) for part in body):
                    tests = positive(item.test)
                elif isinstance(item, ast.If) and not covers(item, node) and leaves(item.body):
                    tests, stops = negative(item.test), True
            if tests and any(isinstance(other, ast.Name) and other.id == node.id and isinstance(other.ctx, ast.Store)
                             and item.lineno < other.lineno < node.lineno for other in scope.nodes):
                continue   # the variable has another value by now
            for test in tests:
                left = test.left
                while isinstance(left, ast.Call) and isinstance(left.func, ast.Attribute) and left.func.attr in STRIPS:
                    left = left.func.value
                if isinstance(left, ast.Subscript) and isinstance(left.slice, ast.Slice):
                    left = left.value
                if isinstance(left, ast.Name) and left.id == node.id:
                    yield test, stops

    # ---------- items of a list ----------
    @once
    def elements(self, node, file, depth):
        if depth > MAX_DEPTH or node is None:
            return []
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            found = []
            for item in node.elts:
                found += self.elements(item.value, file, depth + 1) if isinstance(item, ast.Starred) else [
                    text for text in self.values(item, file, depth + 1) if isinstance(item, ast.Constant) or not isinstance(item, ast.Name)]
            return found
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.BitOr)):
            return self.elements(node.left, file, depth + 1) + self.elements(node.right, file, depth + 1)
        if isinstance(node, ast.IfExp):
            return self.elements(node.body, file, depth + 1) + self.elements(node.orelse, file, depth + 1)
        if isinstance(node, ast.Call) and dotted_text(node.func) in ("list", "tuple", "set", "sorted", "frozenset") and len(node.args) == 1:
            return self.elements(node.args[0], file, depth + 1)
        if isinstance(node, (ast.Name, ast.Attribute)):
            constant = self._constant(node, file)
            if constant is not None:
                return self.elements(constant[0], constant[1], depth + 1)
        if isinstance(node, ast.Name):
            found, _scope = self.bindings(node.id, node, file)
            texts, removed = [], set()
            for kind, value, _statement in found:
                if kind in ("value", "more"):
                    texts += self.elements(value, file, depth + 1)
                elif kind == "call" and value.func.attr == "append" and value.args:
                    texts += self.values(value.args[0], file, depth + 1)
                elif kind == "call" and value.func.attr == "extend" and value.args:
                    texts += self.elements(value.args[0], file, depth + 1)
                elif kind == "call" and value.func.attr == "insert" and len(value.args) > 1:
                    texts += self.values(value.args[1], file, depth + 1)
                elif kind == "call" and value.func.attr in ("remove", "discard") and value.args:
                    removed.add(constant_value(value.args[0]))
            return [item for item in texts if item[0] not in removed]
        return []

    # ---------- keys of a dictionary ----------
    @once
    def keys(self, node, file, depth):
        if depth > MAX_DEPTH or node is None:
            return []
        if isinstance(node, ast.Dict):
            found = []
            for key, value in zip(node.keys, node.values):
                found += self.keys(value, file, depth + 1) if key is None else (
                    [(key.value, key, file)] if isinstance(key, ast.Constant) and isinstance(key.value, str) else [])
            return found
        if isinstance(node, ast.Call) and dotted_text(node.func) == "dict":
            found = [text for argument in node.args for text in self.keys(argument, file, depth + 1)]
            for keyword in node.keywords:
                found += [(keyword.arg, keyword.value, file)] if keyword.arg else self.keys(keyword.value, file, depth + 1)
            return found
        if isinstance(node, ast.IfExp):
            return self.keys(node.body, file, depth + 1) + self.keys(node.orelse, file, depth + 1)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            return self.keys(node.left, file, depth + 1) + self.keys(node.right, file, depth + 1)
        if isinstance(node, (ast.Name, ast.Attribute)):
            constant = self._constant(node, file)
            if constant is not None:
                return self.keys(constant[0], constant[1], depth + 1)
        if isinstance(node, ast.Name):
            return self._keys_of_variable(node, file, depth)
        return []

    def _keys_of_variable(self, node, file, depth):
        found, scope = self.bindings(node.id, node, file)
        texts, removed = [], set()
        # criteria = {...}; Order.filter(**criteria); if a: criteria = {...} elif b: criteria = {...}; Line.filter(**criteria): the first one is of the first query
        begins = max([statement.lineno for kind, _value, statement in found if kind == "value" and statement.lineno <= node.lineno], default=0)
        used = [item.lineno for item in scope.nodes if isinstance(item, ast.keyword) and item.arg is None and isinstance(item.value, ast.Name) and item.value.id == node.id]
        for kind, value, _statement in found:
            if any(_statement.lineno < line < begins for line in used):
                continue
            if kind in ("value", "more"):
                texts += self.keys(value, file, depth + 1)
            elif kind == "item":
                texts += [(value.value, value, file)] if isinstance(value, ast.Constant) and isinstance(value.value, str) else []
            elif value.func.attr == "update":
                for argument in value.args:
                    texts += self.keys(argument, file, depth + 1)
                for keyword in value.keywords:
                    texts += [(keyword.arg, keyword.value, file)] if keyword.arg else self.keys(keyword.value, file, depth + 1)
            elif value.func.attr == "setdefault" and value.args:
                texts += self.values(value.args[0], file, depth + 1) if isinstance(value.args[0], ast.Constant) else []
            elif value.func.attr == "pop" and value.args:
                removed.add(constant_value(value.args[0]))
        return [item for item in texts if item[0] not in removed | scope.deleted]


def covers(outer, inner):
    """The code of one node lies inside the other."""
    if not hasattr(inner, "lineno") or not hasattr(outer, "lineno"):
        return False
    return (outer.lineno, outer.col_offset) <= (inner.lineno, inner.col_offset) and \
        (inner.end_lineno, inner.end_col_offset) <= (outer.end_lineno, outer.end_col_offset)


def uses_of(nodes):
    """(name of a variable, (kind, value, statement)) of the assignments and method calls among the nodes, in their order."""
    for item in nodes:
        if isinstance(item, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and item.value is not None:
            for target in item.targets if isinstance(item, ast.Assign) else [item.target]:
                if isinstance(target, ast.Name):
                    yield target.id, ("value", item.value, item)
                elif isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name):
                    yield target.value.id, ("item", target.slice, item)
        elif isinstance(item, ast.AugAssign) and isinstance(item.target, ast.Name):
            yield item.target.id, ("more", item.value, item)
        elif isinstance(item, ast.Call) and isinstance(item.func, ast.Attribute) and isinstance(item.func.value, ast.Name):
            yield item.func.value.id, ("call", item, item)


def covers_lines(block, inner):
    """The code of a node lies inside the statements of a block."""
    return (block[0].lineno, block[0].col_offset) <= (inner.lineno, inner.col_offset) and \
        (inner.end_lineno, inner.end_col_offset) <= (block[-1].end_lineno, block[-1].end_col_offset)


def changed(text, method, arguments):
    """What a method of str makes of the text; lower() and upper() take no argument."""
    return getattr(text, method)(*arguments if method not in ("lower", "upper") else ())


def leaves(block):
    return bool(block) and isinstance(block[-1], (ast.Return, ast.Raise, ast.Continue, ast.Break))


def positive(test):
    """`x in Y` parts that hold when the test is true."""
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.In):
        return [test]
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And):
        return [found for item in test.values for found in positive(item)]
    return []


def negative(test):
    """`x not in Y` parts that are false when the test is false."""
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.NotIn):
        return [test]
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        return positive(test.operand)
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.Or):
        return [found for item in test.values for found in negative(item)]
    return []


__all__ = ["SCOPE_NODES", "Texts", "covers"]
