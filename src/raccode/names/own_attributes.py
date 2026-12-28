"""self.x is read, and no code of the project gives the object an x: not the class, its bases or its subclasses, not `other.x = ...`.
The line stops the program with AttributeError when it runs."""
import ast
import re

from raccode.model.base import ExternalClass, all_nodes, dotted_text, is_test_path, last_part
from raccode.names.closed import MISSING
from raccode.names.queries import Hit

FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
MADE_FOR_OTHERS = re.compile(r"mixin|^_?(?:Base|Abstract)[A-Z_]|(?:Base|Interface|Protocol)$", re.IGNORECASE)
OPEN_BASES = ("builtins.object", "typing.Generic", "abc.ABC")   # bases of a library that add nothing
KEEPS_SELF = {"property", "cached_property", "classmethod", "abstractmethod", "override", "final", "contextmanager", "asynccontextmanager", "wraps", "lru_cache",
              "cache", "setter", "getter", "deleter", "overload", "singledispatchmethod"}


class OwnAttributes:
    def __init__(self, offers):
        self.model, self.offers = offers.model, offers
        self._named_as_base = self._named = self._other_names = None
        self._fills = {}

    def find(self, file):
        """One hit for a name of a class: the first place that reads it."""
        tree, told = None if is_test_path(file) else self.model.tree(file), set()
        for cls in [node for node in all_nodes(tree) if isinstance(node, ast.ClassDef)] if tree is not None else ():
            reads = [read for method in cls.body if isinstance(method, FUNCTIONS) for read in reads_of(method)]
            if not reads or MADE_FOR_OTHERS.search(cls.name):
                continue
            info = self.model.enclosing_class(reads[0], file)
            if info is None or info.node is not cls or any(isinstance(item, ExternalClass) and item.name not in OPEN_BASES for item in info.mro):
                continue
            missing = {}   # the cheap question first: the others read the whole project
            for read in sorted(reads, key=lambda node: (node.lineno, node.col_offset)):
                if read.attr in missing or (cls.name, read.attr) in told or read.value.id == "cls" and hasattr(type, read.attr):   # cls.mro()
                    continue
                self.offers.budget.check()
                missing[read.attr] = (read, self.offers.attribute(info, read.attr))
            missing = {name: found for name, found in missing.items() if found[1].state == MISSING}
            if not missing or not self.is_whole(info) or any(self.fills_itself(item) for item in info.mro if not isinstance(item, ExternalClass)):
                continue
            asked = names_asked_for(cls)
            for name, (read, answer) in missing.items():
                if name not in asked and not self.is_given_aside(info, name):
                    told.add((cls.name, name))
                    yield Hit(sub_rule="own-attribute", file=file, line=read.lineno, name="{}.{}".format(read.value.id, name), answer=answer)

    def is_given_aside(self, info, name):
        """An assignment the search by classes passes by: in a function inside a method, to a new object that is called self (self = klass(); self.x = 1),
        an import in the body of the class, a function outside of classes that is handed the object: def build(self): self.x = 1."""
        for item in info.mro:
            if isinstance(item, ExternalClass):
                continue
            if any(gives_attribute(node, name) for node in ast.walk(item.node)) or name in names_imported_in_body(item.node):
                return True
        return any(gives_attribute(node, name) and isinstance(node.value, ast.Name) and node.value.id == "self"
                   for file in self.model.files_with(name) if not is_test_path(file) and "self." + name in self.model.source(file) for node in nodes_outside_classes(self.model.tree(file)))

    def fills_itself(self, item):
        """The class gets attributes in a way that names none of them: __dict__, set_all(self, locals()), a decorator of __init__, X.__bases__ += (This,)."""
        if item.key not in self._fills:
            self._fills[item.key] = self._is_joined_to_bases(item) or any(self._is_filling(node, item.file) for node in ast.walk(item.node))
        return self._fills[item.key]

    def _is_filling(self, node, file):
        if isinstance(node, ast.Attribute):
            return node.attr == "__dict__"
        if isinstance(node, FUNCTIONS):
            return node.name in ("__init__", "__new__", "__post_init__") and any(last_part(dotted_text(part) or "") not in KEEPS_SELF for part in node.decorator_list)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "__setattr__" and node.args:   # object.__setattr__(self, name, value)
            return True
        if not isinstance(node, ast.Call) or not any(isinstance(value, ast.Name) and value.id == "self" for value in node.args + [keyword.value for keyword in node.keywords]):
            return False
        if any(isinstance(value, ast.Call) and dotted_text(value.func) in ("locals", "vars") for value in node.args + [keyword.value for keyword in node.keywords]):
            return True
        called = [target for target in self.model.resolve_call(node, file) if getattr(target, "node", None) is not None]
        return any(isinstance(part, ast.Name) and part.id in ("setattr", "vars") or isinstance(part, ast.Attribute) and part.attr == "__dict__"
                   for target in called if isinstance(target.node, FUNCTIONS) for part in ast.walk(target.node))

    def _is_joined_to_bases(self, item):
        return any("__bases__" in line and re.search(r"\b{}\b".format(re.escape(item.short_name)), line)
                   for file in self.model.files_with("__bases__") for line in (self.model.source(file) or "").split("\n"))

    def is_whole(self, info, is_at_hand=False):
        """The class with its bases (none of a library) is all there is: somebody uses it (is_at_hand: the caller holds an object of it), and no class the model
        could not follow is built on it."""
        if self._named_as_base is None:
            self._read_names()
        if any(self._is_base_of_two_kinds(base, item.file) for item in info.mro if not isinstance(item, ExternalClass) for base in item.node.bases):
            return False
        if any(name in self._named_as_base for name in self._other_names.get(info.short_name, set()) - {info.short_name}):   # Older = Box; class Box(Older)
            return False
        if any(count > sum(base is not None for item in self.model.subclasses(info, direct=True) for base in item.bases if base is not None and base.name == info.name)
               for count in [self._named_as_base.get(info.short_name, 0)]):
            return False
        return is_at_hand or any(item.short_name in self._named for item in [info] + self.model.subclasses(info))

    def _is_base_of_two_kinds(self, base, file):
        """try: from library import Base ... except ImportError: Base = object. With the library there, the class has its attributes."""
        tree = self.model.tree(file)
        return isinstance(base, ast.Name) and tree is not None and any(
            isinstance(node, (ast.Import, ast.ImportFrom)) and any((alias.asname or alias.name) == base.id for alias in node.names) for node in all_nodes(tree)) and any(
            isinstance(node, ast.Name) and node.id == base.id and isinstance(node.ctx, ast.Store) or isinstance(node, ast.ClassDef) and node.name == base.id
            for node in all_nodes(tree))

    def _read_names(self):
        """Names that stand in a list of bases, with their number, and those code uses elsewhere than in an import or a list of bases."""
        self._named_as_base, self._named, self._other_names = {}, set(), {}
        for file in self.model.passing(self.model.files):
            tree = self.model.tree(file)
            bases = set()
            for node in all_nodes(tree) if tree is not None else ():
                if isinstance(node, ast.Assign) and isinstance(node.value, (ast.Name, ast.Attribute)):
                    self._other_names.setdefault(last_part(dotted_text(node.value) or ""), set()).update(target.id for target in node.targets if isinstance(target, ast.Name))
                if isinstance(node, ast.ClassDef):
                    for base in node.bases:
                        bases.update(id(item) for item in ast.walk(base))
                        name = last_part(dotted_text(base) or "")
                        self._named_as_base[name] = self._named_as_base.get(name, 0) + 1
            for node in all_nodes(tree) if tree is not None else ():
                if isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Load) and id(node) not in bases:
                    self._named.add(node.id if isinstance(node, ast.Name) else node.attr)


def reads_of(method):
    """self.x of the method where self is the object: its first parameter, given no other value, in a method no decorator of a library changes."""
    first = next(iter(method.args.posonlyargs + method.args.args), None)
    names = [last_part(dotted_text(item.func if isinstance(item, ast.Call) else item) or "") for item in method.decorator_list]
    if first is None or first.arg not in ("self", "cls") or any(name not in KEEPS_SELF for name in names):
        return []
    found, pending = [], list(method.body)
    while pending:
        node = pending.pop()
        if isinstance(node, ast.Name) and node.id == first.arg and not isinstance(node.ctx, ast.Load):
            return []
        if isinstance(node, (*FUNCTIONS, ast.Lambda)) and any(item.arg == first.arg for item in node.args.posonlyargs + node.args.args) or isinstance(node, ast.ClassDef):
            continue
        if isinstance(node, ast.comprehension) and first.arg in {item.id for item in ast.walk(node.target) if isinstance(item, ast.Name)}:
            return []
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == first.arg and isinstance(node.ctx, ast.Load):
            found.append(node)
        pending.extend(ast.iter_child_nodes(node))
    return found


def names_asked_for(cls):
    """Names the class speaks of as a text (hasattr(self, "x"), object.__setattr__(self, "x", 1), a list of slots) or reads in a try that catches AttributeError."""
    found = set()
    for node in ast.walk(cls):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.isidentifier():
            found.add(node.value)
        elif isinstance(node, ast.Try) and any("AttributeError" in ast.unparse(handler.type) for handler in node.handlers if handler.type is not None):
            found.update(item.attr for part in node.body for item in ast.walk(part) if isinstance(item, ast.Attribute))
    return found


def gives_attribute(node, name):
    return isinstance(node, ast.Attribute) and node.attr == name and not isinstance(node.ctx, ast.Load)


def names_imported_in_body(cls):
    return {(alias.asname or alias.name).split(".")[0] for node in nodes_outside_functions(cls) if isinstance(node, (ast.Import, ast.ImportFrom)) for alias in node.names}


def nodes_outside_functions(cls):
    pending = list(cls.body)
    while pending:
        node = pending.pop()
        if not isinstance(node, (*FUNCTIONS, ast.ClassDef, ast.Lambda)):
            yield node
            pending.extend(ast.iter_child_nodes(node))


def nodes_outside_classes(tree):
    pending = [tree] if tree is not None else []
    while pending:
        node = pending.pop()
        if not isinstance(node, ast.ClassDef):
            yield node
            pending.extend(ast.iter_child_nodes(node))
