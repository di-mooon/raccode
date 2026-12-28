"""Conditions around a line that no caller makes true: if encode: where every call leaves encode at its default False.

    Conditions(model, ways).never_hold(file, line)

The values are looked for in the whole project: the constants all calls give to a parameter, the constants a variable, a module or an attribute
of self is ever set to. One value that is not known, or a function that a library calls or that somebody hands over as a value, and nothing is said."""
import ast

from raccode.flow.api import atoms
from raccode.model.base import FUNCTION_NODES, ExternalClass, all_nodes, block_statements, own_nodes, parameters_of
from raccode.model.framework_calls import NOBODY, call_answer
from raccode.model.reach import references

DEPTH = 3
LEAVES = (ast.Return, ast.Raise, ast.Continue, ast.Break)
CONSTANT_SETTINGS = ("settings", "config", "conf", "constants", "env")   # a file somebody changes by hand for his machine


class Conditions:
    def __init__(self, model, ways):
        self.model, self.ways = model, ways
        self._outside = None
        self.forget()

    def forget(self):
        """An answer found on the way of another question may be cut short: names/reached.py begins each question without them."""
        self._kept, self._parameters, self._asked = {}, {}, set()

    def never_hold(self, file, line):
        if (file, line) not in self._kept:
            self._kept[file, line] = False   # asked again on its own way: a circle says nothing
            self._kept[file, line] = any(self._is_never_true(guard, file, function) for guard, function in self._around(file, line))
        return self._kept[file, line]

    def _around(self, file, line):
        """(Guard, def around it) of the conditions that hold at the line: the if around it, and one before it that leaves the block."""
        found, function = [], None
        block = self.model.tree(file).body
        while block:
            node = next((item for item in block if item.lineno <= line <= item.end_lineno), None)
            if node is None:
                break
            for before in block[:block.index(node)] if isinstance(node, ast.stmt) else ():
                if isinstance(before, ast.If) and not before.orelse and isinstance(before.body[-1], LEAVES):
                    found += [(guard, function) for guard in atoms(before.test, False)]
            if isinstance(node, FUNCTION_NODES):
                function = node
            if isinstance(node, (ast.If, ast.While)):
                inside = node.body[0].lineno <= line <= node.body[-1].end_lineno
                if inside or isinstance(node, ast.If) and node.orelse and node.orelse[0].lineno <= line:
                    found += [(guard, function) for guard in atoms(node.test, inside)]
            parts = [part for field in ("body", "orelse", "finalbody", "handlers", "cases") for part in getattr(node, field, None) or ()]
            block = [inner for part in parts for inner in ([part] if isinstance(part, ast.stmt) else part.body)]
            if any(not isinstance(part, ast.stmt) for part in parts):   # the statements of several branches stand in one list: none of them comes before the other
                block = [item for item in block if item.lineno <= line <= item.end_lineno]
            elif isinstance(node, (ast.If, ast.Try, ast.For, ast.While)):
                block = next((list(getattr(node, field)) for field in ("body", "orelse", "finalbody") if getattr(node, field, None) and getattr(node, field)[0].lineno <= line <= getattr(node, field)[-1].end_lineno), [])
        return found

    def _is_never_true(self, guard, file, function):
        values = self._values(guard.left, file, function, DEPTH)
        if values is None:
            return False
        others = [None] if guard.right is None else self._values(guard.right, file, function, DEPTH) if not isinstance(guard.right, (ast.Tuple, ast.List, ast.Set)) else self._listed(guard.right)
        if others is None or guard.op == "isinstance":
            return False
        return not any(self._holds(guard.op, value, other) == guard.positive for value in values for other in others)

    @staticmethod
    def _listed(node):
        return [[item.value for item in node.elts]] if all(isinstance(item, ast.Constant) for item in node.elts) else None

    @staticmethod
    def _holds(operator, value, other):
        """True, False, or None when the comparison itself fails: then it is neither."""
        try:
            return {"truthy": lambda: bool(value), "is": lambda: value is other, "==": lambda: value == other, "in": lambda: value in other, "<": lambda: value < other,
                    "<=": lambda: value <= other, ">": lambda: value > other, ">=": lambda: value >= other}[operator]()
        except (TypeError, KeyError):
            return None

    # ---------- the values ----------
    def _values(self, node, file, function, depth):
        """[constant] the expression may have, None: not known."""
        if isinstance(node, ast.Constant):
            return [node.value]
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            values = self._values(node.operand, file, function, depth)
            return None if values is None else [not value for value in values]
        if depth == 0:
            return None
        if isinstance(node, ast.Name):
            return self._values_of_name(node.id, file, function, depth)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "self" and function is not None:
            info = self.model.function_info(function, file)
            return self._values_of_attribute(info.cls, node.attr, depth) if info is not None and info.cls is not None else None
        return None

    def _values_of_name(self, name, file, function, depth):
        if function is not None:
            stores = [item for item in ast.walk(function) if isinstance(item, ast.Name) and item.id == name and not isinstance(item.ctx, ast.Load)]
            is_parameter = any(item.name == name for item in parameters_of(function))
            if is_parameter:
                info = self.model.function_info(function, file)
                return self._values_of_parameter(info, name, depth) if not stores and info is not None else None
            if stores:
                return self._constants(name, own_nodes(function), len(stores), file, function, depth)
            if any(isinstance(item, (ast.Global, ast.Nonlocal)) and name in item.names for item in ast.walk(function)):
                return None
            info = self.model.function_info(function, file)
            if info is None or info.outer is not None:   # a name of the function around it
                return None
        return self._values_of_module(name, file)

    def _constants(self, name, nodes, count, file, function, depth):
        """The values of name = value, when nothing else sets the name."""
        values = []
        for item in nodes:
            if isinstance(item, ast.Assign) and any(isinstance(target, ast.Name) and target.id == name for target in item.targets) or isinstance(
                    item, ast.AnnAssign) and item.value is not None and isinstance(item.target, ast.Name) and item.target.id == name:
                found = self._values(item.value, file, function, depth - 1)
                if found is None:
                    return None
                values += found
                count -= 1
        return values if count == 0 and values else None

    def _values_of_module(self, name, file):
        """DEBUG = False at the top of the file, and nobody sets it to something else."""
        tree = self.model.tree(file)
        entries = self.model.project.summary(file)["n"].get(name, ())
        if len(entries) != 1 or entries[0][0] != "v" or any(word in file.rpartition("/")[2] for word in CONSTANT_SETTINGS) or name in self.model.changed_names(file):
            return None
        if any(name in self.model.project.summary(path)["o"] for path in self.model.files_with(name)) or any(isinstance(item, ast.Global) and name in item.names for item in all_nodes(tree)):
            return None
        for item in block_statements(tree.body):
            if isinstance(item, (ast.Assign, ast.AnnAssign)) and isinstance(item.value, ast.Constant) and item.lineno == entries[0][1]:
                return [item.value.value]
        return None

    def _values_of_attribute(self, info, name, depth):
        """What the classes of the family set self.name to. What a method sets that nobody calls does not count."""
        if info.unknown_base or name in self._set_from_outside():
            return None
        values, family = [], [item for item in info.mro if not isinstance(item, ExternalClass)] + self.model.subclasses(info)
        if any(isinstance(item, ExternalClass) and not item.name.startswith(("builtins.", "abc.", "typing.", "enum.")) for item in info.mro):
            return None
        for item in family:
            if name in item.own_methods or item.unknown_base:
                return None
            for node in all_nodes(item.node):
                if isinstance(node, ast.Attribute) and node.attr == name and not isinstance(node.ctx, ast.Load) or isinstance(node, ast.Name) and node.id == name and not isinstance(node.ctx, ast.Load):
                    found = self._stored(node, item, depth)
                    if found is None:
                        return None
                    values += found
        return values or None

    def _stored(self, node, info, depth):
        file = info.file
        statement = self.ways.parents(file).get(node)
        if not isinstance(statement, (ast.Assign, ast.AnnAssign)) or isinstance(statement, ast.AnnAssign) and statement.value is None:
            return None
        around = self.model.enclosing_function(node, file)
        if isinstance(node, ast.Name) and around is not None and around.cls is not None:   # a variable of a method with the same name
            return []
        found = self._values(statement.value, file, around.node if around is not None else None, depth - 1)
        if found is None and around is not None and around.name != "__init__" and self.ways.is_never_called(around):
            return []
        return found

    def _set_from_outside(self):
        if self._outside is None:
            self._outside = {name for file in self.model.files for name in self.model.project.summary(file)["o"]}
        return self._outside

    def _values_of_parameter(self, info, name, depth):
        key = info.key, name
        if key not in self._parameters:
            if key in self._asked:
                return None
            self._asked.add(key)
            self._parameters[key] = self._given(info, name, depth)
            self._asked.discard(key)
        return self._parameters[key]

    def _given(self, info, name, depth):
        parameters = parameters_of(info.node)
        own = next((item for item in parameters if item.name == name), None)
        if own is None or own.kind not in ("positional", "keyword"):
            return None
        calls = self._calls_of(info)
        if calls is None:
            return None
        default = self._values(own.default, info.file, None, 1) if own.default is not None else None
        values = []
        places = [item.name for item in parameters if item.kind == "positional"]
        if info.cls is not None and not info.is_static:
            places = places[1:]
        for file, call in calls:
            given = next((item.value for item in call.keywords if item.arg == name), None)
            if given is None:
                if any(item.arg is None for item in call.keywords) or any(isinstance(item, ast.Starred) for item in call.args):
                    return None
                index = places.index(name) if name in places else None
                given = call.args[index] if index is not None and index < len(call.args) else None
            if given is None:
                if default is None:
                    return None
                values += default
                continue
            around = self.model.enclosing_function(call, file)
            found = self._values(given, file, around.node if around is not None else None, depth - 1)
            if found is None:
                return None
            values += found
        return values or None

    def _calls_of(self, info):
        """[(file, call)] of all calls outside of tests, None when some use is no plain call."""
        found = []
        if info.name == "__init__" and info.cls is not None:
            if info.cls.unknown_base or info.cls.decorators:
                return None
            for item in [info.cls, *self.model.subclasses(info.cls)]:
                if item is not info.cls and "__init__" in item.own_methods:
                    continue
                for file, node, parents in references(self.model, item):
                    if isinstance(parents[0], ast.ClassDef) and node in parents[0].bases or self.ways.is_only_named(node, file):
                        continue
                    if not (isinstance(parents[0], ast.Call) and parents[0].func is node):
                        return None
                    found.append((file, parents[0]))
        elif call_answer(info).verdict != NOBODY or info.node.decorator_list and not (info.is_static or info.is_classmethod):
            return None
        for file, node, is_this in self.ways.uses(info):
            call = self.ways.parents(file).get(node)
            if is_this is None or not (isinstance(call, ast.Call) and call.func is node):
                return None
            found.append((file, call))
        return found or None
