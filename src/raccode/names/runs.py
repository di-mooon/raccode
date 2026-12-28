"""Does a view of Django have a route? A page that is missing in a view nobody can open stops nothing. Of all other code names/reached.py tells whether it runs.

    runs = Runs(model)
    runs.is_view_used(file, line)    False: the line stands in a view of Django that has no route

Every use of the name counts, unless the object is known to be of another class. Tests do not count: they are no user of the program."""
import ast

from raccode.model.base import FUNCTION_NODES, ExternalClass, all_nodes, is_test_path, parameters_of
from raccode.model.reach import HARMLESS_DECORATORS, named_by_text, named_nodes

STEPS = 6


class Runs:
    def __init__(self, model):
        self.model, self.is_unread_urls = model, lambda file: False

    def is_view_used(self, file, line):
        """The view around the line has a route: some code names the function or the class, or one made of it. A page or a text with the same word is no route,
        a urls module that no other one includes neither. True where the code around is no view."""
        node = next((item for item in self.model.tree(file).body if item.lineno <= line <= item.end_lineno), None)
        if not self.model.django.urls:
            return True
        if isinstance(node, FUNCTION_NODES):
            function = self.model.function_info(node, file)
            parameters = [*node.args.posonlyargs, *node.args.args]
            if function is None or not parameters or parameters[0].arg not in ("request", "req", "_request") or any(
                    not (name or "?").startswith(HARMLESS_DECORATORS) and self.model.lookup(name or "?") is None for name in function.decorators):
                return True
            return self._is_named_by_code(function, STEPS)
        info = self.model.class_info(node, file) if isinstance(node, ast.ClassDef) else None
        if info is None or not any(isinstance(item, ExternalClass) and item.name.startswith("django.views.") for item in info.mro):
            return True
        return any(self._is_class_named_by_code(item) for item in [info, *self.model.subclasses(info)])

    def _is_named_by_code(self, function, steps):
        name = function.node.name
        if named_by_text(self.model, function.dotted):
            return True
        for path in self.model.files_with(name):
            if is_test_path(path) or self.model.tree(path) is None or self.is_unread_urls(path):
                continue
            taken = {alias.asname or alias.name.partition(".")[0] for node in all_nodes(self.model.tree(path)) if isinstance(node, (ast.Import, ast.ImportFrom)) for alias in node.names}
            for found in named_nodes(self.model, path).get(name, ()):
                root = found
                while isinstance(root, ast.Attribute):
                    root = root.value
                if isinstance(found, ast.Attribute) and not (isinstance(root, ast.Name) and root.id in taken) or self._is_of_another(found, path, function):   # user.following is no view
                    continue
                caller = self._outer_function(path, found.lineno)
                if caller is None or steps == 0 or caller.key != function.key and (caller.cls is not None or self._is_named_by_code(caller, steps - 1)):
                    return True
        return False

    def _is_class_named_by_code(self, info):
        if named_by_text(self.model, info.name) or any(not (name or "?").startswith(HARMLESS_DECORATORS) for name in info.decorators):
            return True
        for path in self.model.files_with(info.short_name):
            if is_test_path(path) or self.model.tree(path) is None or self.is_unread_urls(path):
                continue
            bases = {id(part) for item in all_nodes(self.model.tree(path)) if isinstance(item, ast.ClassDef) for base in item.bases for part in ast.walk(base)}
            if any(id(found) not in bases and not (path == info.file and info.node.lineno <= found.lineno <= info.node.end_lineno) for found in named_nodes(self.model, path).get(info.short_name, ())):
                return True
        return False

    def _outer_function(self, file, line):
        """The method or the function of the module around the line; a function inside runs with it. None: the line runs when the module is read."""
        block = self.model.tree(file).body
        while block:
            around = next((item for item in block if item.lineno <= line <= item.end_lineno), None)
            if isinstance(around, FUNCTION_NODES):
                return self.model.function_info(around, file)
            block = [part for field in ("body", "orelse", "finalbody", "handlers") for part in getattr(around, field, None) or ()] if around is not None else None
        return None

    def _is_of_another(self, found, path, function):
        """x.name where the class of x is known and has nothing to do with the class of the method; other.name() of another module."""
        if isinstance(found, ast.Name):
            if function.cls is not None or self._is_local(found, path):
                return True
            definition = self.model.resolve(found, path)
            return definition is not None and definition.kind == "function" and definition.name != function.dotted
        kind = self.model.type_of(found.value, path)
        if kind is None:
            return False
        if kind.kind == "module" or function.cls is None:
            definition = self.model.resolve(found, path)
            return definition is not None and definition.name != function.dotted
        info = self.model.class_info(kind.definition) if kind.definition is not None and kind.kind in ("instance", "class") else None
        if info is None:
            return kind.kind == "instance" and (kind.name or "").startswith("builtins.")
        family = {item.name for item in info.mro} | {item.name for item in self.model.subclasses(info)}
        return function.cls.name not in family and not info.unknown_base

    def _is_local(self, found, path):
        """The name is a parameter or a variable of the function around it."""
        around = self.model.enclosing_function(found, path)
        return around is not None and (any(item.name == found.id for item in parameters_of(around.node))
                                       or any(isinstance(node, ast.Name) and node.id == found.id and isinstance(node.ctx, ast.Store) for node in ast.walk(around.node)))
