"""Does a name mean the same in the modules of both functions (a module of clones/api.py)?

Two functions with the same text do different work when a name in it stands for something else in each module: __file__, a
constant or a helper each module defines its own way, a class each imports from the package around it. Such a name is a
place that differs, like a constant in the text: to call the other function in its place changes what the code does.
What cannot be told apart from the code (a star import, a value computed in a loop) counts as the same."""
import ast
import builtins
import collections
import hashlib
import os
import re

from raccode.clones.match import SAVED_PER_HOLE, Hole, Word
from raccode.clones.report import CORE, SHOWN_TEXT
from raccode.model.base import all_nodes
from raccode.clones.script_code import bound_names

FUNCTION_TYPES = (ast.FunctionDef, ast.AsyncFunctionDef)
# what Python itself gives every module
OWN_NAMES = {"__file__", "__name__", "__package__", "__path__", "__spec__", "__doc__", "globals"}
FOLDER_CALLS = {"dirname", "parent", "with_name", "joinpath"}
CHANGING_METHODS = {"add", "append", "appendleft", "clear", "discard", "extend", "insert", "pop", "popitem", "remove",
                    "setdefault", "update"}
SECRET_PATTERN = re.compile(r"key|token|secret|passw|pwd|credential|auth|dsn|salt|url", re.IGNORECASE)
EXACT = "/"   # before the path of an import that names a file of this project for sure


class Module:
    """What the names at the top of a file stand for."""

    def __init__(self, path, tree):
        self.path, self.folder = path, path.rsplit("/", 1)[0] if "/" in path else ""
        self.values, self.has_star = collections.defaultdict(list), False   # name -> [(kind, node or import path)]
        self.read(tree.body)
        self.changed = set(changed_names(tree))

    def read(self, statements):
        for node in statements:
            if isinstance(node, (*FUNCTION_TYPES, ast.ClassDef)):
                self.values[node.name].append(("definition", node))
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                self.values_of_import(node, self.values)
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    for name, value in named_values(target, node.value):
                        self.values[name].append(("value", value))
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
                self.values[node.target.id].append(("value", node.value))
            elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
                self.values[node.target.id].append(("value", node.value))
            for part in ("body", "orelse", "finalbody") if isinstance(node, (ast.If, ast.Try, ast.With)) else ():
                self.read(getattr(node, part, ()))
            for handler in getattr(node, "handlers", ()):
                self.read(handler.body)

    def values_of_import(self, node, values):
        """from .models import Award in app/awards/api.py: /app.awards.models.Award."""
        for alias in node.names:
            if isinstance(node, ast.Import):
                path = alias.name if alias.asname else alias.name.split(".")[0]
                values[alias.asname or path].append(("import", self.around(path) + path))
            elif alias.name == "*":
                self.has_star = True
            else:
                path = ".".join([*filter(None, [node.module]), alias.name])
                folders = self.path.split("/")[:-node.level] if node.level else []
                values[alias.asname or alias.name].append(
                    ("import", EXACT + ".".join([*folders, path]) if node.level else self.around(path) + path))

    def around(self, import_path):
        """A script imports the file next to it by its bare name: from settings import RATE."""
        first = import_path.split(".")[0]

        def is_module(folder):
            place = os.path.join(folder, first)
            return os.path.isfile(place + ".py") or os.path.isdir(place)
        return EXACT + self.folder.replace("/", ".") + "." if self.folder and is_module(self.folder) and not is_module("") else ""

    def meanings(self, name, function=None):
        """[(kind, node or import path)] of the name in the function: its own imports come first."""
        inside = self.imports_in(function) if function is not None else {}
        return inside.get(name) or self.values.get(name, [])

    def imports_in(self, function):
        """What the function itself imports, kept on its node: it is asked for every name of it."""
        if not hasattr(function, "own_imports"):
            function.own_imports = collections.defaultdict(list)
            for node in all_nodes(function):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    self.values_of_import(node, function.own_imports)
        return function.own_imports


def named_values(target, value):
    """[(name, its value)]: also of RATE, FEE = 2, 1; the whole value when it is not written out for each name."""
    if isinstance(target, ast.Name):
        return [(target.id, value)]
    if not isinstance(target, (ast.Tuple, ast.List)):
        return []
    parts = value.elts if isinstance(value, (ast.Tuple, ast.List)) and len(value.elts) == len(target.elts) else [
        value] * len(target.elts)
    return [found for inner, part in zip(target.elts, parts) for found in named_values(inner, part)]


def changed_names(tree):
    """Names of the module its functions change: _cache[key] = value, handlers.append(handler), global counter."""
    for node in all_nodes(tree):
        if isinstance(node, ast.Global):
            yield from node.names
        elif isinstance(node, ast.Subscript) and not isinstance(node.ctx, ast.Load) and isinstance(node.value, ast.Name):
            yield node.value.id
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in CHANGING_METHODS \
                and isinstance(node.func.value, ast.Name):
            yield node.func.value.id


def module_of(path):
    tree = CORE.parsed_repository_file(path)
    if tree is None:
        return None
    if not hasattr(tree, "module_names"):   # kept with the tree: asked for every pair of a file
        tree.module_names = Module(path, tree)
    return tree.module_names


def is_same_import(first, second):
    """The same module may be written from another root (app.models.Award and src.app.models.Award), or a name taken from
    the package that hands it on (app.Award and app.models.Award)."""
    are_exact = first.startswith(EXACT) and second.startswith(EXACT)
    own, other = first.lstrip(EXACT).split("."), second.lstrip(EXACT).split(".")
    shorter, longer = sorted((own, other), key=len)
    return own == other or own[-1] == other[-1] and (
        not are_exact and longer[-len(shorter):] == shorter or longer[:len(shorter) - 1] == shorter[:-1] and len(shorter) > 1)


def is_defined_in(import_path, path):
    """Does app.awards.models.Award name something of the file app/awards/models.py?"""
    own = path[:-3].split("/") if path.endswith(".py") else path.split("/")
    own = own[:-1] if own[-1] == "__init__" else own
    parts = import_path.lstrip(EXACT).split(".")[:-1]
    return bool(parts) and (own[-len(parts):] == parts or parts[-len(own):] == own)


def without_text(node):
    """A definition without its docstring, for the comparison."""
    body = node.body[1:] if ast.get_docstring(node, clean=False) is not None else node.body
    head = [node.args] if isinstance(node, FUNCTION_TYPES) else [*node.bases, *node.keywords]
    return "|".join(map(ast.dump, [*node.decorator_list, *head, *body]))


def free_names(node):
    shared = {name for item in ast.walk(node) if isinstance(item, ast.Global) for name in item.names}
    own = {item.id for item in ast.walk(node) if isinstance(item, ast.Name) and not isinstance(item.ctx, ast.Load)} | {
        item.arg for item in ast.walk(node) if isinstance(item, ast.arg)}
    return sorted({item.id for item in ast.walk(node) if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Load)}
                  - own | shared)


def mark_of(node, kind):
    """The text of a value or a definition as a short mark, kept with the node: hundreds of functions may read one class of 40 000 lines."""
    if not hasattr(node, "text_mark"):
        text = without_text(node) if kind == "definition" else ast.dump(node)
        node.text_mark = hashlib.sha256(text.encode("utf-8", "surrogatepass")).digest()
    return node.text_mark


def names_read_by(node):
    if not hasattr(node, "names_read"):
        node.names_read = free_names(node)
    return node.names_read


def is_logger(node):
    """logging.getLogger(__name__): every module logs under its own name, so a shared function does too. A logger of a
    name that is written out is a value like any other."""
    if not isinstance(node, ast.Call):
        return False
    name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
    return name.replace("_", "").lower() == "getlogger" and not node.keywords and all(
        isinstance(argument, ast.Name) and argument.id == "__name__" for argument in node.args)


def reads_only_the_folder(node):
    """Is every __file__ in the node the start of a path: os.path.dirname(__file__), Path(__file__).parent? For two modules
    of one folder that is the same path."""
    parents = {id(kid): item for item in ast.walk(node) for kid in ast.iter_child_nodes(item)}
    for item in ast.walk(node):
        if isinstance(item, ast.Name) and item.id == "__file__":
            above = parents.get(id(item))
            while above is not None and isinstance(above, (ast.Call, ast.Attribute)):
                name = above.attr if isinstance(above, ast.Attribute) else getattr(above.func, "attr", getattr(above.func, "id", ""))
                if name in FOLDER_CALLS:
                    break
                above = parents.get(id(above))
            else:
                return False
    return True


def is_same_in_both(name, own, other, own_node, other_node, known):
    """own, other: Module; own_node, other_node: where the name is read; known: what was compared already. A helper is the
    same when all it reads is the same too."""
    if name in OWN_NAMES and name not in own.values and name not in other.values:
        if name == "__file__" and own.folder == other.folder:
            return reads_only_the_folder(own_node) and reads_only_the_folder(other_node)
        return own.path == other.path
    functions = [node if isinstance(node, FUNCTION_TYPES) else None for node in (own_node, other_node)]
    first, second = own.meanings(name, functions[0]), other.meanings(name, functions[1])
    if not first or not second:
        # only one module gives the name a meaning of its own: from io import open
        return not first and not second or own.has_star or other.has_star or not hasattr(builtins, name)
    if (name in own.changed or name in other.changed) and all(kind == "value" for kind, _ in first + second):
        return False   # each module keeps its own state in it
    key = tuple(value if kind == "import" else id(value) for kind, value in first + second)
    if key not in known:
        known[key] = True   # two helpers that call each other
        pairs = [[is_same_meaning(one, another, own, other, known) for another in second] for one in first]
        known[key] = any(map(any, pairs)) if all(kind == "import" for kind, _ in first + second) \
            else all(map(any, pairs)) and all(map(any, zip(*pairs)))   # try: import ujson as json: one way is the same
    return known[key]


def is_same_meaning(first, second, own, other, known):
    (kind, value), (other_kind, other_value) = first, second
    if kind == other_kind == "import":
        return is_same_import(value, other_value)
    if "import" in (kind, other_kind):
        return is_defined_in(value, other.path) if kind == "import" else is_defined_in(other_value, own.path)
    if kind != other_kind or type(value) is not type(other_value):
        return False
    if kind == "value" and is_logger(value) and is_logger(other_value):
        return True
    return mark_of(value, kind) == mark_of(other_value, kind) and all(is_same_in_both(name, own, other, value, other_value, known)
                                        for name in names_read_by(value) if name != getattr(value, "name", None))


def text_of(name, module, node):
    """RATE = 5, or only the name when its value is no constant, too long to show or a secret by its name."""
    values = [value for kind, value in module.meanings(name, node) if kind == "value"]
    text = repr(values[0].value) if len(values) == 1 and isinstance(values[0], ast.Constant) else ""
    return "{} = {}".format(name, text) if text and len(text) <= SHOWN_TEXT and not SECRET_PATTERN.search(name) else name


def node_of(entry):
    """The function or class of an entry in the syntax tree."""
    tree = CORE.parsed_repository_file(entry.file)
    if entry.kind != "class":
        return CORE.function_node_at(tree, entry.line, entry.name)
    return next((node for node in ast.walk(tree) if isinstance(node, ast.ClassDef) and node.name == entry.short_name
                 and entry.line <= node.lineno <= entry.end_line), None)


def places_bound_to_modules(own, other, names):
    """Name -> Hole for each of the names both functions read that means something else in the module of the other one."""
    if own.file == other.file:
        return {}
    if not own.file.endswith(".py"):
        return {name: Hole(*(Word("bound", name, entry.line) for entry in (own, other))) for name in bound_names(own, other, sorted(names))}
    modules = [module_of(entry.file) for entry in (own, other)]
    if None in modules:
        return {}
    nodes, known = [node_of(entry) for entry in (own, other)], {}
    if None in nodes:
        return {}
    return {name: Hole(*(Word("bound", text_of(name, module, node), entry.line)
                         for module, node, entry in zip(modules, nodes, (own, other))))
            for name in sorted(names) if not is_same_in_both(name, *modules, *nodes, known)}


def defaults_of(node):
    """[(name of the parameter, its default or None)] in the order of the signature."""
    arguments = node.args
    plain = [*arguments.posonlyargs, *arguments.args]
    values = [None] * (len(plain) - len(arguments.defaults)) + [*arguments.defaults, *arguments.kw_defaults]
    return [(argument.arg, value) for argument, value in zip([*plain, *arguments.kwonlyargs], values)]


def places_of_signature(own, other):
    """A parameter that has another value when nobody passes it: access_type="read" against access_type="listen"."""
    nodes = [node_of(entry) if entry.file.endswith(".py") and entry.kind != "class" else None for entry in (own, other)]
    if None in nodes:
        return []
    first, second = map(defaults_of, nodes)
    if [name for name, _ in first] != [name for name, _ in second] and len(first) != len(second):
        named = dict(second)
        both = [(name, value, name, named[name]) for name, value in first if name in named]
    else:
        both = [(name, value, other_name, other_value) for (name, value), (other_name, other_value) in zip(first, second)]
    return [Hole(*(Word("bound", key if value is None else "{}={}".format(key, " ".join(ast.unparse(value).split())), entry.line)
                   for key, value, entry in ((name, value, own), (other_name, other_value, other))))
            for name, value, other_name, other_value in both
            if (None if value is None else ast.dump(value)) != (None if other_value is None else ast.dump(other_value))]


def add_places_to(pair, region):
    """The same for lines chosen after add_module_places: they are read anew, without the names of the modules."""
    found = places_bound_to_modules(pair.own, pair.other, {value for kind, value in region.words if kind == "global"})
    whole = pair.match.whole
    places = [*found.values(), *(places_of_signature(pair.own, pair.other)
                                 if (region.own_lines, region.other_lines) == (whole.own_lines, whole.other_lines) else ())]
    region.holes, region.saved = [*region.holes, *places], region.saved - SAVED_PER_HOLE * len(places)


def add_module_places(pair):
    """Counts the names that mean something else in each module, and parameters with another default, among the places that
    differ."""
    match = pair.match
    if match.region is None:
        return
    found = places_bound_to_modules(pair.own, pair.other, {value for kind, value in match.words | match.region.words
                                                           if kind == "global"})
    signature = places_of_signature(pair.own, pair.other)
    for part in {id(part): part for part in (match, match.whole, match.region)}.values():
        read = {value for kind, value in part.words if kind == "global"}
        places = [hole for name, hole in found.items() if name in read]
        if part is not match.region or part.own_lines == match.whole.own_lines and part.other_lines == match.whole.other_lines:
            places += signature   # the call of the whole function; a part of it has parameters of its own
        part.holes, part.saved = [*part.holes, *places], part.saved - SAVED_PER_HOLE * len(places)
