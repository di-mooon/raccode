"""Can somebody load a class of the project without its name? A library, a test runner or a loader of the project finds it by its base.

    is_loaded_by_base(file, line, name)   True when somebody can, or when a base is not known: nobody may call such a class unused"""
import builtins
import functools
import os
import re
import sys

from raccode.core import grep_python_files, python_files_with
from raccode.model.api import ClassInfo
from raccode.model import base
from raccode.shared import files_with, project_model
from raccode.syntax import ast

NOT_PRODUCT_PATH_PATTERN = re.compile(r"(^|/)(tests?|testing|migrations|node_modules)/|(^|/)(test_[^/]*|[^/]*_test|conftest)\.py$")
STANDARD_LIBRARY = set(sys.stdlib_module_names) | {"typing_extensions", "builtins", "__future__"}
# The project creates, raises or names every heir of these itself (in a route, a setting, an argument): no library looks for them
VALUE_BASE_PATTERN = re.compile(
    r"(Exception|Error|Warning)$"
    r"|^(rest_framework\.(serializers|permissions|throttling|pagination|parsers|renderers|authentication|filters|fields|views|viewsets|generics"
    r"|mixins|exceptions)"
    r"|django\.(forms|views|http|utils|core\.(exceptions|validators|paginator)"
    r"|db\.models\.(manager|query|expressions|functions|fields|lookups|aggregates|enums|Manager|QuerySet|Field|\w+Field|Func|Expression|\w+Choices)"
    r"|contrib\.auth\.(mixins|forms|views|backends)|middleware|template\.(base|Node)|urls\.converters)"
    r"|django_filters|pydantic|pydantic_settings|marshmallow|attrs?|msgspec|sqlmodel|wtforms|flask_wtf|starlette\.(middleware|requests|responses)"
    r"|graphene\.(InputObjectType|Enum)|numpy|enumfields|requests)(\.|$)")
# a network and a data set too: the program makes them, torch is given the object
VALUE_OR_MODEL_BASE_PATTERN = re.compile(VALUE_BASE_PATTERN.pattern + r"|^(torch|tensorflow|keras)\.")
# luigi --module tasks Report, manim scenes.py Square, locust Visitor: the name of the class is typed on the command line
RUN_BY_NAME_PATTERN = re.compile(r"^(luigi|manim|manimlib|locust|scrapy)\.")
PLAIN_METACLASSES = {"abc.ABCMeta", "ABCMeta", "type", "enum.EnumMeta", "enum.EnumType"}
PLAIN_DECORATOR_PATTERN = re.compile(r"(^|\.)(dataclass|total_ordering|final|define|frozen|attrs|s|unique|runtime_checkable"
                                     r"|python_2_unicode_compatible|dataclass_transform|deprecated|add_metaclass)$")
# An heir of another library base may be found by the library, unless the project names the other heirs: at least two and two thirds of them
NAMED_HEIRS_MINIMUM, NAMED_HEIRS_SHARE = 2, 2 / 3
TAKES_CLASSES = r"\bisclass\b|\bisinstance\([^()]+, type\)|__subclasses__"
WALKS_MODULES = r"\b(getmembers|iter_modules|walk_packages|find_modules|import_submodules|autodiscover_modules|__subclasses__)\b"
TAKES_CLASSES_PATTERN, WALKS_MODULES_PATTERN = re.compile(TAKES_CLASSES), re.compile(WALKS_MODULES)
READS_NAMESPACE_PATTERN = re.compile(r"__dict__|\bvars\(|\bdir\(|sys\.modules|\bglobals\(")
FUNCTION_TYPES = (ast.FunctionDef, ast.AsyncFunctionDef)
MOST_HELPERS_BETWEEN = 4   # load_sections() -> classes_in_packages() -> declared(): deeper than that nobody hands the base on
MODULE_LOADERS = {"import_module", "__import__", "spec_from_file_location", "exec_module", "load_module", "load_source"}
MODULE_TEXT_PATTERN = re.compile(r"\w+([./]\w+)*[./]?")
DOTTED_TEXT_PATTERN = re.compile(r"[\w.]{3,120}")
LOADS_MODULES = r"\b({})\(".format("|".join(sorted(MODULE_LOADERS)))


def is_loaded_by_base(file_path, line_number, name, quiet_bases=VALUE_BASE_PATTERN):
    """quiet_bases: libraries whose heirs only the project itself makes."""
    model = project_model()
    info = model.class_by_name(file_path, name)
    if info is None or info.line != line_number:
        return True   # a class of a file the model cannot read: nothing is known about it
    own, outside, is_known = bases_above(info)
    if not is_known or any(library_base.startswith("unittest.") for library_base in outside):
        return True
    asked, walked = class_loaders(os.getcwd())
    if any(item.short_name in asked for item in own) or is_walked(file_path, walked) or is_loaded_by_file_name(file_path, name):
        return True
    if any(RUN_BY_NAME_PATTERN.search(library_base) for library_base in outside):
        return True
    return any(not quiet_bases.search(library_base) and not are_heirs_named(library_base, info) for library_base in outside
               if not library_base.startswith("unittest."))


def bases_above(info):
    """(classes of the project above it, names of the bases outside the project, all of it is known). The standard library asks for no heirs,
    only unittest does."""
    model = project_model()
    own, outside, is_known = [], [], True
    for item in info.mro:
        if not isinstance(item, ClassInfo):
            continue
        for library_base in item.bases:
            if library_base is None:
                is_known = False
            elif not library_base.file:
                top = library_base.name.split(".")[0]
                if top in STANDARD_LIBRARY or "." not in library_base.name and hasattr(builtins, library_base.name):
                    outside.extend([library_base.name] if top == "unittest" else [])
                elif top in project_names(model) and not library_base.external:
                    is_known = False
                else:
                    outside.append(library_base.name)
        if item.metaclass and item.metaclass not in PLAIN_METACLASSES:
            is_known = False
        if item is not info:
            own.append(item)
            if "__init_subclass__" in item.own_methods or any(
                    decorator is None or not PLAIN_DECORATOR_PATTERN.search(decorator) for decorator in item.decorators):
                is_known = False
    return own, outside, is_known


def project_names(model):
    return product_files(model.root, len(model.files))[1]


@functools.lru_cache(maxsize=2)
def product_files(_root, _count):
    files = [file for file in project_model().files if file.endswith(".py") and not NOT_PRODUCT_PATH_PATTERN.search(file)]
    return files, {part for file in files for part in file[:-len(".py")].split("/")}


def are_heirs_named(library_base, info):
    """The project names the other heirs of this library base outside of their own code: it finds them itself."""
    word = base.last_part(library_base)
    if any(item is not None and item.name == library_base for item in info.bases) and files_with(word, "*.py") == [info.file]:
        lines = [line for line in (project_model().source(info.file) or "").splitlines() if re.search(r"\b{}\b".format(re.escape(word)), line)]
        if sum(not line.startswith(("from ", "import ")) for line in lines) == 1:
            return False   # only this class stands on the base: the classes of the project need not be read
    others = {item.key: item.short_name for item in project_model().subclasses(library_base)
              if item.key != info.key and not NOT_PRODUCT_PATH_PATTERN.search(item.file)}
    if len(others) < NAMED_HEIRS_MINIMUM:
        return False
    used = used_names(frozenset(others.values()))
    named = sum(name in used for name in others.values())
    return named >= NAMED_HEIRS_MINIMUM and named >= NAMED_HEIRS_SHARE * len(others)


@functools.lru_cache(maxsize=64)
def used_names(names):
    """Those of the names product code reads (a name, an attribute, the end of a dotted text) outside a class of the same name; an import
    and a place among the bases of a class are no use."""
    found = set()
    for file in python_files_with(names, r"\b({})\b", "--untracked"):
        tree = None if NOT_PRODUCT_PATH_PATTERN.search(file) or found >= names else project_model().tree(file)
        pending = [(tree, frozenset())] if tree is not None else []
        while pending:
            node, inside = pending.pop()
            if isinstance(node, ast.ClassDef):
                inside = inside | {node.name}
                pending.extend((part, inside) for part in node.decorator_list + [keyword.value for keyword in node.keywords] + node.body)
                continue
            name = (node.id if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) else node.attr if isinstance(node, ast.Attribute)
                    else base.last_part(node.value) if is_matching_text(node, DOTTED_TEXT_PATTERN) else None)
            if name in names and name not in inside:
                found.add(name)
            pending.extend((part, inside) for part in ast.iter_child_nodes(node))
    return found


def is_matching_text(node, pattern):
    return isinstance(node, ast.Constant) and isinstance(node.value, str) and pattern.fullmatch(node.value) is not None


@functools.lru_cache(maxsize=2)
def class_loaders(_folder):
    """(names of the bases whose heirs the project collects itself, files and folders whose classes it takes without asking for a base)."""
    asked, walked, helpers = set(), set(), {}
    model = project_model()
    for file in sorted(set(grep_python_files("{}|{}".format(TAKES_CLASSES, WALKS_MODULES), "-l", "--untracked").splitlines())):
        tree = None if NOT_PRODUCT_PATH_PATTERN.search(file) else model.tree(file)
        if tree is None:
            continue
        text = model.source(file) or ""
        nodes = list(ast.walk(tree))
        if WALKS_MODULES_PATTERN.search(text) or READS_NAMESPACE_PATTERN.search(text) or any(loader + "(" in text for loader in MODULE_LOADERS):
            helpers.update(asking_parameters(nodes))
        bases, loads_modules = set(), False
        for call in nodes:
            if not isinstance(call, ast.Call):
                continue
            called = base.last_part(base.dotted_text(call.func) or (call.func.attr if isinstance(call.func, ast.Attribute) else ""))
            if called == "issubclass" and len(call.args) == 2:
                wanted = call.args[1].elts if isinstance(call.args[1], ast.Tuple) else [call.args[1]]
                bases.update(base.last_part(base.dotted_text(item) or "") for item in wanted)
            elif called == "__subclasses__" and isinstance(call.func, ast.Attribute):
                bases.add(base.last_part(base.dotted_text(call.func.value) or ""))
            elif called in MODULE_LOADERS and call.args and not isinstance(call.args[0], ast.Constant):
                loads_modules = True
        asked |= bases
        if TAKES_CLASSES_PATTERN.search(text) and not any(library_base[:1].isupper() for library_base in bases) and (
                loads_modules or WALKS_MODULES_PATTERN.search(text) or READS_NAMESPACE_PATTERN.search(text)):
            walked |= {os.path.dirname(file)} | named_modules(nodes, file)
    return (asked | classes_handed_to(helpers)) - {""}, walked


def is_loaded_by_file_name(file_path, name):
    """The class is called as its file, and the project takes the class of a module by the name of this module: a folder of plugins."""
    stem = os.path.splitext(os.path.basename(file_path))[0]
    before, found, after = plain_name(name).partition(plain_name(stem))
    if not found or not plain_name(stem):
        return False
    return any(stem == name if texts is None else before + after in ("", "".join(texts), *texts) for texts in file_name_loaders(os.getcwd()))


def plain_name(name):
    return name.replace("_", "").lower()


@functools.lru_cache(maxsize=2)
def file_name_loaders(_folder):
    """How the project names the class it takes from a module it loads by a computed name. None: by the same name,
    getattr(import_module(package + name), name); ("plugin",): with this text beside it, getattr(module, name.title() + "Plugin").
    import_module(path) with getattr(module, class_name) says nothing: that class is named somewhere."""
    forms = set()
    for file in sorted(set(grep_python_files(LOADS_MODULES, "-l", "--untracked").splitlines())):
        tree = None if NOT_PRODUCT_PATH_PATTERN.search(file) or "getattr(" not in (project_model().source(file) or "") else project_model().tree(file)
        if tree is None:
            continue
        functions = [node for node in ast.walk(tree) if isinstance(node, FUNCTION_TYPES)]
        loaders = MODULE_LOADERS | {function.name for function in functions if any(is_loader_call(node, MODULE_LOADERS) for node in ast.walk(function))}
        for scope in functions + [tree]:
            nodes = list(base.own_nodes(scope))
            given = {target.id: node.value for node in nodes if isinstance(node, ast.Assign) for target in node.targets if isinstance(target, ast.Name)}
            for node in nodes:
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "getattr" and len(node.args) > 1:
                    call = given.get(node.args[0].id) if isinstance(node.args[0], ast.Name) else node.args[0]
                    if is_loader_call(call, loaders):
                        forms.update(form_of_name(node.args[1], given, {name for argument in call.args for name in names_used_in(argument)}))
    return forms


def form_of_name(wanted, given, module_names):
    """[None], [the texts it is put together with], or [] when the name of the class has nothing to do with that of the module."""
    if isinstance(wanted, ast.Name) and wanted.id not in module_names:
        wanted = given.get(wanted.id, wanted)
    if not names_used_in(wanted, with_part_of=True) & module_names:
        return []
    texts = (plain_name(node.value) for node in ast.walk(wanted) if isinstance(node, ast.Constant) and isinstance(node.value, str))
    return [None if isinstance(wanted, (ast.Name, ast.Attribute)) else tuple(filter(None, texts))]


def is_loader_call(node, loaders):
    return isinstance(node, ast.Call) and node.args and base.last_part(
        base.dotted_text(node.func) or (node.func.attr if isinstance(node.func, ast.Attribute) else "")) in loaders and any(names_used_in(item) for item in node.args)


def names_used_in(node, with_part_of=False):
    """What the value of an expression is made of: variables, attributes and items, each written out whole. entry[0] and entry[1], job.module and
    job.handler are two values of one object. with_part_of: path.split(".")[-1] is made of path too."""
    if isinstance(node, (ast.Name, ast.Attribute)):
        text = base.dotted_text(node)
        return {text} - {"self", "cls", "__name__", "__package__"} if text else names_used_in(node.value, with_part_of)
    if isinstance(node, ast.Subscript) and not isinstance(node.slice, ast.Slice):
        return {ast.unparse(node)} | (names_used_in(node.value, True) if with_part_of and isinstance(node.value, ast.Call) else set())
    if isinstance(node, ast.Call):
        parts = [*node.args, *(item.value for item in node.keywords), *([node.func.value] if isinstance(node.func, ast.Attribute) else [])]
    else:
        parts = [node.value] if isinstance(node, ast.Subscript) else list(ast.iter_child_nodes(node))
    return {name for part in parts for name in names_used_in(part, with_part_of)}


def asking_parameters(nodes):
    """{function: {parameter: its position}} of the functions that look for the heirs of a class they are given:
    def declared(module, base): return [item for item in vars(module).values() if issubclass(item, base)]."""
    found = {}
    for function in nodes:
        if isinstance(function, FUNCTION_TYPES):
            places = places_of_parameters(function)
            asked = {argument.id for call in ast.walk(function) if isinstance(call, ast.Call) and base.last_part(base.dotted_text(call.func) or "") == "issubclass"
                     and len(call.args) == 2 for argument in ast.walk(call.args[1]) if isinstance(argument, ast.Name) and argument.id in places}
            if asked:
                found[function.name] = {name: places[name] for name in asked}
    return found


def places_of_parameters(function):
    """{name: position in a call}; self and cls are no arguments of a call, a parameter by name only has the position None."""
    ordered = [item.arg for item in function.args.posonlyargs + function.args.args]
    ordered = ordered[1:] if ordered[:1] in (["self"], ["cls"]) else ordered
    return {**{name: position for position, name in enumerate(ordered)}, **{item.arg: None for item in function.args.kwonlyargs}}


def classes_handed_to(helpers):
    """The classes the project gives to these functions, also through a function that only hands the base on."""
    classes, pending, known = set(), helpers, set(helpers)
    for _round in range(MOST_HELPERS_BETWEEN):
        if not pending:
            break
        further = {}
        for file in python_files_with(pending, r"\b({})\(", "--untracked"):
            tree = None if NOT_PRODUCT_PATH_PATTERN.search(file) else project_model().tree(file)
            for function, call in calls_with_function(tree) if tree is not None else ():
                called = base.last_part(base.dotted_text(call.func) or (call.func.attr if isinstance(call.func, ast.Attribute) else ""))
                places = places_of_parameters(function) if function is not None else {}
                for name, position in pending.get(called, {}).items():
                    given = [keyword.value for keyword in call.keywords if keyword.arg == name] + (call.args[position:position + 1] if position is not None else [])
                    for word in (base.dotted_text(value) or "" for value in given):
                        if word in places:
                            further.setdefault(function.name, {})[word] = places[word]
                        elif base.last_part(word)[:1].isupper():
                            classes.add(base.last_part(word))
        pending = {name: places for name, places in further.items() if name not in known}
        known |= set(pending)
    return classes


def calls_with_function(tree):
    """[(the innermost function around it or None, call)]"""
    pending = [(None, tree)]
    while pending:
        function, node = pending.pop()
        if isinstance(node, ast.Call):
            yield function, node
        inner = node if isinstance(node, FUNCTION_TYPES) else function
        pending.extend((inner, part) for part in ast.iter_child_nodes(node))


def named_modules(nodes, file):
    """The modules and packages of the project a loader imports or names in a text: it may walk them."""
    model, names = project_model(), set()
    folder = [part for part in os.path.dirname(file).split("/") if part]
    for node in nodes:
        if isinstance(node, ast.ImportFrom):
            package = folder[:len(folder) - node.level + 1] if node.level else []
            names.update(".".join(package + [part for part in (node.module, alias.name) if part]) for alias in node.names)
        elif isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif is_matching_text(node, MODULE_TEXT_PATTERN) and re.search(r"\w[./]\w", node.value):
            names.add(node.value.strip("./").replace("/", "."))
    files = {model.path_of(name) for name in names} - {None}
    return {os.path.dirname(path) if path.endswith("__init__.py") else path for path in files if not NOT_PRODUCT_PATH_PATTERN.search(path)}


def is_walked(file, walked):
    """The file, or a folder above it, is walked; a loader in the root folder walks only the files next to it."""
    parts = file.split("/")
    return file in walked or any("/".join(parts[:size]) in walked for size in range(1, len(parts))) or len(parts) == 1 and "" in walked
