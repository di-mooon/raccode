"""Does a library call this function, or read this name, by itself? One answer for every rule, so that no rule keeps names of its own.

    answer = call_answer(function)                 a FunctionInfo of the project model: a method or a function of a module
    answer = call_answer_at(file, line, name)      the same for a def at a place
    answer = read_answer(class_info, name)         an attribute of the body of a class, also of its class Meta
    answer.verdict                                 CALLED, NOBODY or UNDECIDED; answer.reason says why, answer.library names the library

CALLED: the library the class or the decorator comes from calls or reads the name, or a text the project gives to the library names it
(list_display, method="...", as_view({"get": "..."}), a dotted path). NOBODY: every base and decorator is known and none of them does. What the
code of the project itself calls, hands over as a value (path("a/", view), default=make_code) or names in a template is not looked for: ask for
its callers beside this. The methods a dataclass makes for itself do not count as readers of its fields. UNDECIDED: a library without a table, a
base or a decorator that is not known, fields made at run time, a mixin without heirs. A rule stays silent then.

The names stand in data/framework_calls.txt, made from the sources of the libraries by ci/rc_framework_calls_gen.py. They count only for a class
or a decorator that the code imports from the library. Lines of the file, by library: «[name versions|top packages]»; «:module»; «Class|bases|names it has or
reads on itself»; «=second name|class» where the short name leaves it open; «?names it asks other objects for with getattr»; «~names it
reads on other objects»; «*class|shape|condition» for names it puts together; «@decorator|what it does», a star stands for any name; «!fixtures|names
of the fixtures it makes», «!by_path|names it calls on a class a setting names by its path»,
«!by_shape|names it calls on an object of any class that has them»,
«!stands_on|other libraries whose objects it asks»."""
import ast
import builtins
import functools
import os
import re
import sys
from typing import NamedTuple

from raccode.runtime import PACKAGE_FOLDER
from raccode.model.api import ClassInfo
from raccode.model.base import all_nodes, constant_value, dotted_text, last_part, own_nodes
from raccode.model.library import TRANSPARENT_DECORATORS
from raccode.shared import project_model

DATA = os.path.join(PACKAGE_FOLDER, "data", "framework_calls.txt")
CALLED, NOBODY, UNDECIDED = "called", "nobody", "undecided"


class CallAnswer(NamedTuple):
    verdict: str
    reason: str
    library: str = ""


# ---------- the table ----------
class Library:
    """The names of one library; a line of a class is taken apart when it is asked for."""

    def __init__(self, title="", lines=()):
        self.name, _blank, versions = title.partition(" ")
        self.has_attributes = versions != "documentation"   # a page names the methods to write, not every attribute the class reads
        self.lines_of, self.second, self.asked, self.read = {}, {}, frozenset(), frozenset()
        self.built, self.decorators, self.open_decorators, self.options, self._short, self._names = [], {}, [], {}, None, {}
        self._stands_on, self._below = None, {}
        module = ""
        for line in lines:
            mark = line[:1]
            if mark == ":":
                module = line[1:]
            elif mark == "=":
                place, _bar, full = line[1:].partition("|")
                self.second[place] = full
            elif mark == "?":
                self.asked = frozenset(line[1:].split())
            elif mark == "~":
                self.read = frozenset(line[1:].split())
            elif mark == "*":
                self.built.append(line[1:].split("|"))
            elif mark == "@":
                decorator, _bar, text = line[1:].partition("|")
                if "*" in decorator:
                    self.open_decorators.append((re.compile(re.escape(decorator).replace(r"\*", r"[\w.]+")), text))
                else:
                    self.decorators[decorator] = text
            elif mark == "!":
                owner, _bar, text = line[1:].partition("|")
                self.options[owner] = frozenset(text.split())
            elif mark:
                short, _bar, rest = line.partition("|")
                self.lines_of[module + "." + short] = module, rest

    def defined_name(self, name):
        """The class of the table a dotted name of an import stands for, None for a name the table does not have."""
        if name in self.lines_of:
            return name
        if name in self.second:
            return self.second[name]
        if self._short is None:
            self._short = {}
            for full in self.lines_of:
                self._short.setdefault(full.rpartition(".")[2], []).append(full)
        module, _dot, short = name.rpartition(".")
        found = self._short.get(short, ())
        if len(found) > 1:
            found = [full for full in found if full.startswith(module + ".")]
        return found[0] if len(found) == 1 else None

    @property
    def stands_on(self):
        """The top packages of the other libraries its classes have as bases."""
        if self._stands_on is None:
            self._stands_on = self.options.get("stands_on", frozenset()) | {base.partition(".")[0] for full in self.lines_of for base in self.entry(full)[0]} - {full.partition(".")[0] for full in self.lines_of}
        return self._stands_on

    def names_below(self, full):
        """What the classes of the library under this one have: GitHubOAuth2Adapter.authorize_url under OAuth2Adapter, whose heirs all must say it."""
        if full not in self._below:
            below = {full}
            for _round in range(4):
                below |= {item for item in self.lines_of if not below.isdisjoint(self.entry(item)[0])}
            self._below[full] = frozenset().union(*(self.entry(item)[1] for item in below))
        return self._below[full]

    def entry(self, full):
        """(bases, names) of a class of the table."""
        found = self._names.get(full)
        if found is None:
            module, rest = self.lines_of[full]
            bases, _bar, names = rest.partition("|")
            found = self._names[full] = tuple(base if "." in base else module + "." + base for base in bases.split(",") if base), frozenset(names.split())
        return found


@functools.lru_cache(maxsize=None)
def sections():
    """{top package: (library with its versions, lines)} of the data file."""
    found = {}
    if os.path.exists(DATA):   # missing only while the generator makes it
        with open(DATA, encoding="utf-8") as handle:
            for part in handle.read().split("\n[")[1:]:
                head, _end, body = part.partition("\n")
                title, _bar, packages = head.rstrip("]").partition("|")
                for package in packages.split():
                    found[package] = title, body
    return found


@functools.lru_cache(maxsize=None)
def library_of(dotted):
    """The table of the library a dotted name comes from, None without one."""
    top = dotted.partition(".")[0]
    if top not in sections():
        return None
    return library_named(*sections()[top])


@functools.lru_cache(maxsize=None)
def library_named(title, body):
    return Library(title, body.split("\n"))


def other_library(model, family, name):
    """A library the project uses beside the ones above the class, made for objects of those: django-filter asks a view of REST framework for
    filterset_fields. None when no such one asks for the name."""
    above = {full.partition(".")[0] for _library, full in family.classes}
    for library in dict.fromkeys(library_named(*section) for section in sections().values()):
        if name in library.asked and library not in family.libraries and library.name != "python" and not above.isdisjoint(library.stands_on) \
                and any(model.files_with(package) for package, section in sections().items() if library_named(*section) is library):
            return library
    return None


@functools.lru_cache(maxsize=None)
def library_line(dotted):
    """(((library, class, names), ...) of a class of a library and of all classes above it, the tables know all of them)."""
    if is_silent_base(dotted):
        return (), True
    if dotted.startswith("builtins."):
        return ((library_named("python", ""), dotted, frozenset(dir(getattr(builtins, last_part(dotted), object)))),), True
    library = library_of(dotted)
    full = library.defined_name(dotted) if library is not None else None
    if full is None:
        return (), False
    bases, names = library.entry(full)
    found, is_whole = [(library, full, names)], True
    for base in bases:
        above, is_known = library_line(base) if base != full else ((), True)
        is_whole = is_whole and is_known
        found.extend(item for item in above if item not in found)
    return tuple(found), is_whole


SILENT_BASES = {"object", "builtins.object", "typing.Generic", "typing.Protocol", "abc.ABC", "typing.NamedTuple", "typing.TypedDict"}


def is_silent_base(dotted):
    """A base that calls nothing: it says only how the class is used."""
    return dotted.replace("typing_extensions.", "typing.") in SILENT_BASES


# ---------- the classes of the project ----------
class ClassFamily:
    """A class of the project with its heirs, and what the libraries above them say."""

    def __init__(self, model, info):
        self.model, self.info = model, info
        self.heirs = [info] + [item for item in model.subclasses(info) if item != info]
        self.lines, self.open_reason, self._own = {}, "", None
        for heir in self.heirs:
            self.lines[heir.key] = self.line_of(heir)
        self.classes = list(dict.fromkeys(entry[:2] for line in self.lines.values() for entry in line))
        self.libraries = list(dict.fromkeys(library for library, _full in self.classes))

    def line_of(self, info):
        found = []
        for item in info.mro:
            if not isinstance(item, ClassInfo):
                continue
            for taker in [*item.decorators, item.metaclass]:   # what is defined in the project is code of the project
                definition = self.model.lookup(taker) if taker else None
                if taker and library_of(taker) is None and not hasattr(builtins, taker) and (definition is None or not definition.file):
                    self.open_reason = self.open_reason or "{} takes the class {}".format(taker, item.short_name)
            for base in item.bases:
                if base is None:
                    self.open_reason = self.open_reason or "a base of {} is not known".format(item.short_name)
                elif not base.file:
                    line, is_known = library_line(base.name if "." in base.name else "builtins." + base.name)
                    if not is_known:
                        self.open_reason = self.open_reason or "{} is not in the tables".format(base.name)
                    found.extend(entry for entry in line if entry not in found)
        return found

    def own_classes(self):
        """The heirs and every class of the project above them."""
        if self._own is None:
            self._own = list({item.key: item for heir in self.heirs for item in heir.mro if isinstance(item, ClassInfo)}.values())
        return self._own


def family_of(model, info):
    kept = model.__dict__.setdefault("class_families", {})
    if info.key not in kept:
        kept[info.key] = ClassFamily(model, info)
    return kept[info.key]


def is_waiting_for_heirs(info):
    """class AuditMixin without an heir in the project: who takes it is not to be seen."""
    return bool(re.search(r"Mixin\d*$|^(Abstract|Base)[A-Z_]|(Base|Abstract)$", info.short_name))


# ---------- decorators ----------
ONLY_WRAPPING = {"staticmethod", "classmethod", "property", "functools.cached_property", "django.utils.functional.cached_property", "functools.wraps",
                 "typing.type_check_only", "asyncio.coroutine"} | set(TRANSPARENT_DECORATORS)
ACCESSOR_NAMES = {"setter", "deleter", "getter", "expression", "comparator", "inplace", "update_expression"}   # @total.setter, @total.expression of a hybrid


def decorator_answer(model, function):
    """Who takes the function because of its decorators; None when they only wrap it."""
    is_open = None
    for node, own_name in zip(function.node.decorator_list, function.decorators):
        names = [own_name, *names_by_owner(model, node, function.file)]
        name = next((item for item in names if item and registered_by(item) is not None), own_name)
        text = registered_by(name)
        if text in SPECIAL_DECORATORS:
            return SPECIAL_DECORATORS[text](model, function, node, library_of(name).name)
        if text:
            return CallAnswer(CALLED, "@{} {}".format(name, text), library_of(name).name)
        if text == "" or not ONLY_WRAPPING.isdisjoint(names) or name is not None and last_part(name) in ACCESSOR_NAMES or is_own_wrapper(model, node, function):
            continue
        is_open = is_open or CallAnswer(UNDECIDED, "the decorator {} may register it".format(name or ast.unparse(node)[:60]))
    return is_open


GROUP_MAKERS = {"click.group", "click.core.Group.group", "flask.cli.AppGroup.group", "flask.sansio.app.App.cli.group"}


def names_by_owner(model, node, file):
    """@register.filter -> django.template.Library.filter: the method of the object that stands before the dot, by every class above it."""
    func = node.func if isinstance(node, ast.Call) else node
    if not isinstance(func, ast.Attribute):
        return []
    definition = model.resolve(func.value, file) if func.attr == "register" else None   # @area.register of functools.singledispatch
    generic = model.function_info(definition) if definition is not None else None
    if generic is not None and any(name and "singledispatch" in name for name in generic.decorators):
        return ["functools.singledispatch.register"]
    rest, owner = func.attr, func.value
    while model.type_of(owner, file) is None:   # app.on_after_configure.connect: the type of app
        if not isinstance(owner, ast.Attribute):
            return []
        rest, owner = owner.attr + "." + rest, owner.value
    found = model.type_of(owner, file)
    maker = model.function_info(found) if found.kind == "function" else None
    if maker is not None:   # @main.command() under @click.group() def main(): the decorator made a group of the function
        made = [name for item, own in zip(maker.node.decorator_list, maker.decorators) if item is not node for name in [own, *names_by_owner(model, item, maker.file)]]
        return ["click.core.Group." + rest] if any(name in GROUP_MAKERS for name in made) else []
    info = model.class_info(found)
    bases = [base.name for item in info.mro if isinstance(item, ClassInfo) for base in item.bases if base is not None and not base.file] \
        if isinstance(info, ClassInfo) else [found.name]
    return ["{}.{}".format(name, rest) for base in bases for name in [base, *(full for _library, full, _names in library_line(base)[0])]]


@functools.lru_cache(maxsize=None)
def registered_by(name):
    """What the library does with a decorated function: a text, "" when it only wraps it, None when the table does not say."""
    library = library_of(name) if name else None
    if library is None:
        return None
    owner, _dot, member = name.rpartition(".")
    full = library.defined_name(owner) if owner else None
    names = [name] + ([item + "." + member for _library, item, _names in library_line(full)[0]] if full is not None else [])
    exact = next((library.decorators[item] for item in names if item in library.decorators), None)
    return exact if exact is not None else next((text for pattern, text in library.open_decorators for item in names if pattern.fullmatch(item)), None)


def task_answer(model, function, node, library):
    """A task of a queue: a worker runs it when it is sent. The project sends it by its name in the code; a schedule or send_task() names it in a text."""
    word = next((item.value for item in getattr(node, "keywords", ()) if item.arg in ("name", "actor_name")), None)
    given = constant_value(word) if word is not None else None
    name = given if isinstance(given, str) and given else function.name
    for file, text in texts_for(model, re.findall(r"\w+", name)[-1], function.file):
        if text.value != name if name != function.name else not is_path_of(model, function, text.value):
            continue
        if text is not word and node_place_in(file, text) != node_place_in(function.file, word) and not is_key_of_routes(model, file, text):
            return CallAnswer(CALLED, "{} names the task".format(file), library)
    if word is not None and not isinstance(given, str):
        return CallAnswer(UNDECIDED, "the name of the task is computed", library)
    if model.files_with("django_celery_beat") or model.files_with("DatabaseScheduler"):
        return CallAnswer(UNDECIDED, "the schedule stands in the database", library)
    return CallAnswer(NOBODY, "no schedule names the task: it runs only when the code sends it", library)


def node_place_in(file, node):
    return (file, node.lineno, node.col_offset) if node is not None else None


def is_key_of_routes(model, file, text):
    """task_routes = {"shop.tasks.clean": {"queue": "slow"}}: says where the task runs, not that it runs."""
    return any(isinstance(item, ast.Dict) and any(key is not None and (key.lineno, key.col_offset) == (text.lineno, text.col_offset) for key in item.keys)
               for item in all_nodes(model.tree(file)))


def is_path_of(model, function, text):
    """shop.tasks.clean, tasks:clean: a text that leads to a function of a module."""
    return function.cls is None and is_path_to(model, function, text)


def is_path_to(model, item, text):
    """item: a function or a class of a module, as the model has it."""
    place, _dot, last = text.replace(":", ".").rpartition(".")
    if last != item.name.rpartition(".")[2] or not place:
        return False
    module = model.module_of(item.file)
    if module == place or module.endswith("." + place) or place.endswith("." + module):
        return True
    found = model.lookup(text.replace(":", "."))
    return found is not None and found.file == item.file and found.line == item.line


def fixture_answer(model, function, node, library):
    """pytest makes a fixture when a test or another fixture has a parameter of its name, or for every test with autouse=True."""
    words = {item.arg: item.value for item in getattr(node, "keywords", ())}
    name = constant_value(words["name"]) if "name" in words else function.name
    if "autouse" in words and constant_value(words["autouse"]) is not False:
        return CallAnswer(CALLED, "autouse: pytest makes it for every test", library)
    if not isinstance(name, str):
        return CallAnswer(UNDECIDED, "the name of the fixture is computed", library)
    file = next((item for item in model.passing(model.files_with(name)) if name in fixtures_asked_in(model, item)), None)
    if file is not None:
        return CallAnswer(CALLED, "a test or a fixture in {} asks for it".format(file), library)
    if any(name in library_named(*section).options.get("fixtures", ()) for section in sections().values()):
        return CallAnswer(CALLED, "it takes the place of a fixture of a library", library)
    if re.search(r"pytest11", "".join(project_descriptions(model.root))):
        return CallAnswer(UNDECIDED, "the project offers its fixtures to others", library)
    return CallAnswer(NOBODY, "no test asks for the fixture", library)


def fixtures_asked_in(model, file):
    """Parameters of the tests and fixtures of the file and the names it gives to usefixtures() and getfixturevalue()."""
    kept = model.__dict__.setdefault("fixtures_asked", {})
    if file not in kept:
        found, tree = set(), model.tree(file)
        for item in all_nodes(tree) if tree is not None else ():
            if isinstance(item, FUNCTIONS) and (item.name.startswith("test") or is_fixture(item)):
                found.update(argument.arg for argument in (*item.args.posonlyargs, *item.args.args, *item.args.kwonlyargs))
            elif isinstance(item, ast.Call) and last_part(dotted_text(item.func) or "") in ("usefixtures", "getfixturevalue", "lazy_fixture", "lf"):
                found.update(constant_value(argument) for argument in item.args if isinstance(argument, ast.Constant))
        kept[file] = frozenset(found)
    return kept[file]


def is_fixture(node):
    return any(re.search(r"\bfixture\b", ast.unparse(item)) for item in node.decorator_list)


SPECIAL_DECORATORS = {"=task": task_answer, "=fixture": fixture_answer}


@functools.lru_cache(maxsize=2)
def project_descriptions(root):
    """The texts of pyproject.toml, setup.cfg and setup.py at the root and one folder below."""
    folders = [root] + [item.path for item in os.scandir(root) if item.is_dir(follow_symlinks=False) and not item.name.startswith(".")]
    found = []
    for folder in folders:
        for name in ("pyproject.toml", "setup.cfg", "setup.py"):
            path = os.path.join(folder, name)
            if os.path.isfile(path) and os.path.getsize(path) < 500_000:
                with open(path, encoding="utf-8", errors="replace") as handle:
                    found.append(handle.read())
    return tuple(found)


def is_own_wrapper(model, node, function, deeper=2):
    """A decorator of the project that gives back a function around the decorated one, or that one itself, and hands it to nobody."""
    is_called = isinstance(node, ast.Call)
    info = model.function_info(model.resolve(node.func if is_called else node, function.file))
    if info is None:
        return False
    kept = model.__dict__.setdefault("own_wrappers", {})
    key = info.file, info.line, is_called
    if key not in kept:
        kept[key] = is_wrapping(model, info, is_called, deeper)
    return kept[key]


def is_wrapping(model, info, is_called, deeper):
    """is_called: @decorator(...), the function itself comes in the second call. deeper: how many wrappers inside each other are followed."""
    if info is None or info.cls is not None or deeper < 0:
        return False
    own = list(own_nodes(info.node))
    # the functions inside that get the decorated one: they are called here, or given back by @decorator(...)
    getting = {getattr(item.func, "id", "") for item in own if isinstance(item, ast.Call)} | {
        getattr(item.value, "id", "") for item in own if is_called and isinstance(item, ast.Return)}
    layers = [info.node] + [item for item in own if isinstance(item, FUNCTIONS) and (item.name in getting or any(isinstance(part, FUNCTIONS) for part in own_nodes(item)))
                            and not any(isinstance(mark, ast.Call) and last_part(dotted_text(mark.func) or "") == "wraps" for mark in item.decorator_list)]
    inner = {item.name for layer in layers for item in own_nodes(layer) if isinstance(item, FUNCTIONS)}
    taken = set()   # names of the decorated function
    for layer in layers:
        given = layer.args.posonlyargs + layer.args.args
        if given and (layer is not info.node or not is_called or len(layer.args.defaults) == len(given) and getattr(layer.args.defaults[0], "value", "") is None):
            taken.add(given[0].arg)

    def is_wrapper(func):
        if isinstance(func, ast.Name) and func.id in inner or last_part(dotted_text(func) or "") in WRAPPING_CALLS:
            return True
        maker, is_made = (func.func, True) if isinstance(func, ast.Call) else (func, False)
        found = model.resolve(maker, info.file)
        return found is not None and (found.name in ONLY_WRAPPING or registered_by(found.name) == "" or is_wrapping(model, model.function_info(found), is_made, deeper - 1))

    def is_given_back(value):
        if isinstance(value, ast.IfExp):
            return is_given_back(value.body) and is_given_back(value.orelse)
        return isinstance(value, ast.Name) and value.id in inner | taken or isinstance(value, ast.Call) and is_wrapper(value.func)

    returned = 0
    for item in (item for layer in layers for item in own_nodes(layer)):
        if isinstance(item, ast.Return) and item.value is not None:
            if not is_given_back(item.value):
                return False
            returned += 1
        elif isinstance(item, ast.Assign) and getattr(item.value, "id", "") in taken and not all(isinstance(target, ast.Name) for target in item.targets):
            return False   # registry[name] = function
        elif isinstance(item, ast.Call) and any(getattr(part, "id", "") in taken for part in [*item.args, *(word.value for word in item.keywords)]) and not is_wrapper(item.func):
            return False   # register(function)
    return returned > 0


FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
WRAPPING_CALLS = {"wraps", "update_wrapper", "iscoroutinefunction", "signature", "callable", "available_attrs", "getattr", "hasattr", "setattr", "isinstance"}


# ---------- texts that name it ----------
def texts_with(model, name):
    """[(file, constant node)] of the texts that have the name as a whole part: "shop.tasks.clean", "-created", "owner__full_name"."""
    return [(file, node) for file in model.passing(model.files_with(name)) if name in words_in_texts(model, file) for node in texts_by_word(model, file).get(name, ())]


def texts_by_word(model, file):
    """{part of a text: [constant node]} of the file."""
    kept = model.__dict__.setdefault("texts_by_word", {})
    if file not in kept:
        found, tree = {}, model.tree(file)
        for node in all_nodes(tree) if tree is not None else ():
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and len(node.value) < 300 and SIMPLE_TEXT.fullmatch(node.value):
                for word in parts_of(node.value):
                    found.setdefault(word, []).append(node)
        kept[file] = found
    return kept[file]


SIMPLE_TEXT = re.compile(r"[\w.:/-]+")
QUOTED_TEXT = re.compile(r"[\"']([\w.:/-]{1,300})(?=[\"'])")


def parts_of(text):
    words = re.split(r"[.:/-]+", text)
    return {*words, *(part for word in words if "__" in word for part in word.split("__"))}


def words_in_texts(model, file):
    kept = model.__dict__.setdefault("words_in_texts", {})
    if file not in kept:
        kept[file] = frozenset().union(*map(parts_of, set(QUOTED_TEXT.findall(model.source(file)))))
    return kept[file]


def texts_for(model, name, own_file):
    """texts_with() that may give the function or class of the file to a library. A test that names product code replaces it, compares it or runs it itself:
    patch("shop.tasks.clean"), monkeypatch.setattr("shop.tasks.clean", ...)."""
    is_test = TEST_PLACE_PATTERN.search(own_file) is not None
    for file, node in texts_with(model, name):
        if not TEST_PLACE_PATTERN.search(file) or is_test and (node.lineno, node.col_offset) not in patched_places(model, file):
            yield file, node


def patched_places(model, file):
    kept = model.__dict__.setdefault("patched_places", {})
    if file not in kept:
        kept[file] = {(item.lineno, item.col_offset) for call in all_nodes(model.tree(file)) if isinstance(call, ast.Call)
                      and PATCHING_CALLS.search(dotted_text(call.func) or "") for item in call.args}
    return kept[file]


PATCHING_CALLS = re.compile(r"(^|\.)(patch(\.\w+)?|patch_object|setattr|delattr|spy|stub)$")


def text_answer(family, name):
    """An option of a class of a library names it: list_display = ["total"], fields = ["is_late"], method="filter_name"."""
    model, found = family.model, None
    own = {item.key for item in family.own_classes()}
    for file, node in texts_for(model, name, family.info.file):
        holder = model.enclosing_class(node, file)
        if holder is None:
            view = named_in_as_view(model, file, node)
            if view is not None and (view.key in own):
                return CallAnswer(CALLED, "as_view() in {} names it".format(file), "django")
            continue
        outer = holder
        while outer is not None and "." in outer.qualname:   # class Meta
            outer = model.class_by_name(file, outer.qualname.rpartition(".")[0])
        outer = outer or holder
        if model.enclosing_function(node, file) is not None:
            continue
        library = next((entry[0] for entry in family_of(model, outer).lines[outer.key] if entry[0].name != "python"), None) if outer.key not in own else (
            family.libraries[0] if family.libraries else None)
        if library is None or node.value.strip("-") != name and outer.key in own and "." not in node.value and "__" not in node.value:
            continue
        if outer.key not in own and not reads_objects(model, outer):
            continue
        about = outer.key in own or is_about(model, outer, family)
        reason = "{} in {} names it".format(outer.short_name, file)
        if about:
            return CallAnswer(CALLED, reason, library.name)
        if about is None or node.value.strip("-") != name:   # "owner__full_name": of an object the model leads to
            found = found or CallAnswer(UNDECIDED, reason, library.name)
    return found


def named_in_as_view(model, file, node):
    """OrderView.as_view({"get": "history"}) -> OrderView."""
    kept = model.__dict__.setdefault("names_in_as_view", {})
    if file not in kept:
        kept[file] = {(value.lineno, value.col_offset): call.func.value for call in all_nodes(model.tree(file))
                      if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == "as_view"
                      for argument in call.args if isinstance(argument, ast.Dict) for value in argument.values}
    view = kept[file].get((node.lineno, node.col_offset))
    return model.class_info(model.resolve(view, file)) if view is not None else None


def is_about(model, info, family):
    """The admin, serializer or filter is made for a model of the family: True or False, None when its model is not to be seen."""
    facts = model.django
    keys = {item.name for item in family.heirs} | {item.name for item in family.own_classes()}
    serializer = facts.serializer(info)
    if serializer is not None and serializer.model:
        return serializer.model in keys
    models = {item.model for item in facts.admin if item.cls is not None and item.cls.name == info.name} - {None, ""}
    if models:
        return not models.isdisjoint(keys)
    meta = next((facts.meta_class(item) for item in info.mro if isinstance(item, ClassInfo) and facts.meta_class(item) is not None), None)
    attribute = meta.attributes.get("model") if meta is not None else info.attributes.get("model")
    found = facts.model_named(attribute.value, attribute.file) if attribute is not None and attribute.value is not None else None
    if found is not None:
        return found.name in keys
    return None


# the options of these classes name methods and properties of the objects they show; a view, a permission or a migration names none
READING_OBJECTS = {"django.contrib.admin.options.BaseModelAdmin", "rest_framework.fields.Field", "import_export.resources.Resource", "haystack.indexes.SearchIndex",
                   "django_tables2.tables.Table", "marshmallow.schema.Schema"}


def reads_objects(model, info):
    return any(full in READING_OBJECTS for _library, full, _names in family_of(model, info).lines[info.key])


def classes_with_attributes(model):
    kept = model.__dict__.get("classes_with_attributes")
    if kept is None:
        kept = model.__dict__["classes_with_attributes"] = {}
        for info in model.classes:
            for name, attribute in info.own_attributes.items():
                if not attribute.in_init:
                    kept.setdefault(name, []).append(info)
    return kept


def shown_answer(family, name):
    """A serializer or a schema with a field of this name reads it from the object it gets: a property, or a method without arguments."""
    model, found = family.model, None
    function = family.info.methods.get(name)
    if function is not None and len(function.node.args.args) - len(function.node.args.defaults) > 1:
        return None
    own = {item.key for item in family.own_classes()}
    for info in classes_with_attributes(model).get(name, ()):
        if info.key in own:
            continue
        for library, full, _names in family_of(model, info).lines[info.key]:
            reason = "{} in {} shows a field of this name".format(info.short_name, info.file)
            if full == "rest_framework.serializers.Serializer":
                field = model.django.declared_fields(info).get(name)
                about = is_about(model, info, family) if field is not None and not field.write_only and (field.source or name) == name \
                    and METHOD_FIELD not in library_names(model, field.class_name) else False
                if about:
                    return CallAnswer(CALLED, reason, library.name)
                found = found or (CallAnswer(UNDECIDED, reason, library.name) if about is None else None)
            elif full in ("pydantic.main.BaseModel", "ninja.schema.Schema") and any(model.files_with(word) for word in ("from_attributes", "orm_mode", "ninja")):
                found = found or CallAnswer(UNDECIDED, reason, library.name)
    return found


# ---------- names a library puts together ----------
def built_answer(family, name):
    """The answer about a name a library puts together out of a field; None when it puts no name of this form together."""
    found = None
    for library, full in family.classes:
        for owner, shape, condition in library.built:
            before, _star, after = shape.partition("*")
            if owner == full and name.startswith(before) and name.endswith(after) and len(name) > len(before) + len(after):
                part = name[len(before):len(name) - len(after)]
                answer = BUILT_CONDITIONS[condition](family, name, part, library)
                if answer.verdict == CALLED:
                    return answer
                found = answer if found is None or answer.verdict == UNDECIDED else found
    return found


def class_texts(family, part):
    """The name stands as a text in the code of one of the classes: self.fields["name"] = ..."""
    return any(constant_value(node) == part for item in family.own_classes() if item.node is not None for node in ast.walk(item.node) if isinstance(node, ast.Constant))


def makes_fields(family):
    """A class of the project fills self.fields in a loop or by a computed name."""
    for item in family.own_classes():
        for method in ("__init__", "get_fields", "get_field_names", "build_field", "get_form", "get_form_class"):
            function = item.own_methods.get(method)
            for node in ast.walk(function.node) if function is not None else ():
                if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store) and not isinstance(node.slice, ast.Constant) \
                        or isinstance(node, ast.Call) and last_part(dotted_text(node.func) or "") in ("update", "setattr", "add_fields") or method != "__init__" and isinstance(node, ast.Return):
                    return True
    return False


def serializers_of_family(family):
    return [found for found in (family.model.django.serializer(heir) for heir in family.heirs) if found is not None]


def method_field(family, name, part, library):
    """get_<field> of a serializer: only a SerializerMethodField without another method_name asks for it."""
    model, whys = family.model, []
    for heir in family.heirs:
        field = model.django.declared_fields(heir).get(part)
        if field is None:
            attribute = heir.attributes.get(part)
            if attribute is not None and not attribute.in_init:
                return CallAnswer(UNDECIDED, "{} of {} is of a class that is not known".format(part, heir.short_name), library.name)
            continue
        shown = model.django.serializer(heir)
        if shown is not None and shown.fields is not None and part not in shown.fields:
            whys.append("Meta.fields of {} leave {} out".format(heir.short_name, part))
            continue
        if any(item == METHOD_FIELD for item in library_names(model, field.class_name)):
            given = next((word.value for word in field.node.keywords if word.arg == "method_name"), field.node.args[0] if field.node.args else None)
            if given is None or constant_value(given) == name:
                return CallAnswer(CALLED, "the SerializerMethodField {} of {} calls it".format(part, heir.short_name), library.name)
            whys.append("the SerializerMethodField {} calls another method".format(part))
        elif not str(field.class_name).startswith("rest_framework."):
            return CallAnswer(UNDECIDED, "{} is a field of its own class {}".format(part, field.class_name), library.name)
        else:
            whys.append("{} is a {}, not a SerializerMethodField".format(part, last_part(field.class_name)))
    if class_texts(family, part) and not whys or makes_fields(family) and not whys:
        return CallAnswer(UNDECIDED, "the fields are made at run time", library.name)
    return CallAnswer(NOBODY, whys[0] if whys else "no SerializerMethodField {} asks for it".format(part), library.name)


METHOD_FIELD = "rest_framework.fields.SerializerMethodField"


def library_names(model, dotted):
    """Names of the classes of the libraries a class stands under, itself included."""
    info = model.class_info(dotted) if dotted else None
    bases = [base.name for item in info.mro if isinstance(item, ClassInfo) for base in item.bases if base is not None and not base.file] if info is not None and hasattr(info, "bases") else [dotted or ""]
    return {full for base in bases for _library, full, _names in library_line(base)[0]}


def written_field(family, name, part, library):
    """validate_<field> of a serializer: DRF asks for it when the field takes input."""
    whys = []
    serializers = serializers_of_family(family)
    for serializer in serializers:
        fields = serializer.fields
        declared = family.model.django.declared_fields(serializer.cls)
        field = declared.get(part) or (fields or {}).get(part)
        if part not in declared and fields is not None and (field is not None or serializer.all_fields and part not in serializer.exclude) \
                and part in names_of_model(family.model, serializer.model) and not is_read_only_by_meta(family.model, serializer, part):
            return CallAnswer(CALLED, "{} of {} takes input".format(part, serializer.cls.short_name), library.name)
        if field is not None and field.read_only:
            whys.append("{} is read only, its check never runs".format(part))
        elif serializer.model is not None and field is not None and not field.declared and field.read_only is None and field.model_field is None:
            return CallAnswer(UNDECIDED, "no class known has the field {} of {}".format(part, serializer.cls.short_name), library.name)
        elif field is not None:
            return CallAnswer(CALLED, "{} of {} takes input".format(part, serializer.cls.short_name), library.name)
        elif part in (serializer.exclude or ()):
            whys.append("Meta.exclude of {} leaves {} out".format(serializer.cls.short_name, part))
        elif fields is None:
            return CallAnswer(UNDECIDED, "the fields of {} are not all known".format(serializer.cls.short_name), library.name)
        else:
            whys.append("{} has no field {}".format(serializer.cls.short_name, part))
    if not serializers or class_texts(family, part) and not any("read only" in why or "leaves" in why for why in whys) or makes_fields(family):
        return CallAnswer(UNDECIDED, "the fields are made at run time", library.name)
    return CallAnswer(NOBODY, whys[0], library.name)


def names_of_model(model, name):
    """What the model takes from a class of a library above it: email and username of AbstractUser are no fields of the project's class."""
    info = model.class_info(name) if name else None
    return frozenset().union(*(names for _library, full, names in family_of(model, info).lines[info.key] if full != "django.db.models.base.Model")) \
        if isinstance(info, ClassInfo) else frozenset()


def is_read_only_by_meta(model, serializer, part):
    options = serializer.meta.attributes if serializer.meta is not None else {}
    listed = model.django.texts(options["read_only_fields"].value, options["read_only_fields"].file) if "read_only_fields" in options else []
    extra = options["extra_kwargs"].value if "extra_kwargs" in options else None
    given = next((value for key, value in zip(extra.keys, extra.values) if key is not None and constant_value(key) == part), None) if isinstance(extra, ast.Dict) else None
    return listed is None or part in listed or isinstance(given, ast.Dict) and any(
        key is not None and constant_value(key) == "read_only" and constant_value(value) is True for key, value in zip(given.keys, given.values))


def form_fields(family, info):
    """(names of the fields of a form, they are all known)."""
    model, names, is_whole = family.model, set(), True
    for item in info.mro:
        if isinstance(item, ClassInfo):
            names.update(name for name, attribute in item.own_attributes.items() if not attribute.in_init and isinstance(attribute.value, (ast.Call, ast.Name, ast.Attribute)))
    meta = next((found for found in (model.django.meta_class(item) for item in info.mro if isinstance(item, ClassInfo)) if found is not None), None)
    options = meta.attributes if meta is not None else {}
    if "model" in options:
        target = model.django.model_named(options["model"].value, options["model"].file) if options["model"].value is not None else None
        listed = model.django.texts(options["fields"].value, options["fields"].file) if "fields" in options and options["fields"].value is not None else None
        if listed and constant_value(options["fields"].value) != "__all__" and "__all__" not in listed:
            names.update(listed)
        elif target is not None and not target.unknown_base:
            names.update([*target.fields, *target.relations, *names_of_model(model, target.name)])
        else:
            is_whole = False
    return names, is_whole


def any_field(family, name, part, library):
    """validate_<field> of WTForms, resolve_<field> of Graphene: a field of the class, of an heir or of a class above."""
    if any(part in heir.attributes or part in heir.methods for heir in family.heirs):
        return CallAnswer(CALLED, "{} is a field of the class".format(part), library.name)
    if makes_fields(family) or class_texts(family, part) or len(family.heirs) == 1 and is_waiting_for_heirs(family.info):
        return CallAnswer(UNDECIDED, "the fields of the class are not all known", library.name)
    return CallAnswer(NOBODY, "the class has no field {}".format(part), library.name)


def resource_field(family, name, part, library):
    """dehydrate_<field> of a resource of django-import-export: a field written in the class, listed in its Meta or of its model."""
    is_whole = not makes_fields(family)
    for heir in family.heirs:
        names, is_known = form_fields(family, heir)
        if part in names:
            return CallAnswer(CALLED, "{} is a field of {}".format(part, heir.short_name), library.name)
        is_whole = is_whole and is_known
    if not is_whole or class_texts(family, part):
        return CallAnswer(UNDECIDED, "the fields of the resource are not all known", library.name)
    return CallAnswer(NOBODY, "the resource has no field {}".format(part), library.name)


def message_type(family, name, part, library):
    """{"type": "chat.message"} runs chat_message of a consumer."""
    if name.startswith("_"):
        return CallAnswer(NOBODY, "a type of a message does not begin with an underscore", library.name)
    types, is_open = message_types(family.model)
    if name in types:
        return CallAnswer(CALLED, "a message in {} has this type".format(types[name]), library.name)
    if is_open:
        return CallAnswer(UNDECIDED, "the type of a message is computed", library.name)
    return CallAnswer(NOBODY, "no message has this type", library.name)


def message_types(model):
    """({name of the handler: file}, a type is computed) of all {"type": ...} of the project."""
    if "message_types" not in model.__dict__:
        found, is_open = {}, False
        for file in model.passing(model.files_with("type")):
            tree = model.tree(file)
            for item in all_nodes(tree) if tree is not None else ():
                pairs = zip(item.keys, item.values) if isinstance(item, ast.Dict) else ()
                values = [value for key, value in pairs if key is not None and constant_value(key) == "type"]
                values += [word.value for word in item.keywords if word.arg == "type"] if isinstance(item, ast.Call) else []
                for value in values:
                    if isinstance(constant_value(value), str):
                        found.setdefault(constant_value(value).replace(".", "_"), file)
                    elif "group_send" in model.source(file):
                        is_open = True
        model.__dict__["message_types"] = found, is_open
    return model.__dict__["message_types"]


def any_name(family, name, part, library):
    """do_GET, visit_Call: the library puts the name together out of what comes in at run time."""
    return CallAnswer(CALLED, "{} puts such a name together at run time".format(library.name), library.name)


def form_field(family, name, part, library):
    """clean_<field> of a form: Django asks for it for every field of the form."""
    is_whole = not makes_fields(family)
    for heir in family.heirs:
        names, is_known = form_fields(family, heir)
        if part in names:
            return CallAnswer(CALLED, "{} is a field of {}".format(part, heir.short_name), library.name)
        is_whole = is_whole and is_known
    if not is_whole or class_texts(family, part) or is_waiting_for_heirs(family.info) and len(family.heirs) == 1:
        return CallAnswer(UNDECIDED, "the fields of the form are not all known", library.name)
    return CallAnswer(NOBODY, "the form has no field {}".format(part), library.name)


def model_field(family, name, part, library):
    """get_<field>_display and get_next_by_<field>: Django makes the method, the one of the project takes its place."""
    is_open = False
    for heir in family.heirs:
        found = family.model.django.model(heir)
        if found is None or found.unknown_base:
            is_open = True
        if found is not None and (part in found.fields or part in found.relations):
            return CallAnswer(CALLED, "it takes the place of the method Django makes for {}".format(part), library.name)
    if is_open or not part:
        return CallAnswer(UNDECIDED, "the fields of the model are not all known", library.name)
    return CallAnswer(NOBODY, "the model has no field {}".format(part), library.name)


def action_permission(family, name, part, library):
    """has_<name>_permission of an admin: only an action with permissions=["<name>"] asks for it."""
    for file, node in texts_with(family.model, part):
        if node.value == part and re.search(r"\bpermissions\b", family.model.source(file)):
            return CallAnswer(CALLED, "an action in {} asks for the permission {}".format(file, part), library.name)
    return CallAnswer(NOBODY, "no action asks for the permission {}".format(part), library.name)


BUILT_CONDITIONS = {"any_name": any_name, "any_field": any_field, "resource_field": resource_field, "message_type": message_type, "method_field": method_field,
                    "written_field": written_field, "form_field": form_field, "model_field": model_field, "action_permission": action_permission}


# ---------- the answers ----------
def call_answer(function):
    """Does a library call the function, a FunctionInfo of the project model?"""
    model = function._model
    answer = decorator_answer(model, function)
    if answer is not None and (answer.verdict != UNDECIDED or answer.library):   # a library is named: the last word on a task or a fixture
        return answer
    if function.outer is not None:
        return answer or CallAnswer(NOBODY, "a function inside a function has no name outside")
    found = name_answer(model, function.cls, function.name) if function.cls is not None else function_answer(model, function)
    return found if answer is None or found.verdict == CALLED else answer


def call_answer_at(file, line, name):
    """call_answer() of the def of that name at the line; UNDECIDED when the model cannot read the file."""
    model = project_model()
    tree = model.tree(file)
    for node in all_nodes(tree) if tree is not None else ():
        if isinstance(node, FUNCTIONS) and node.name == name and min([node.lineno, *(item.lineno for item in node.decorator_list)]) <= line <= node.lineno:
            function = model.function_at(node, file)
            return call_answer(function) if function is not None else CallAnswer(UNDECIDED, "the function is not in the model")
    return CallAnswer(UNDECIDED, "the function is not in the model")


def read_answer(info, name):
    """Does a library read the attribute of the class, a ClassInfo of the project model?"""
    if "." in info.qualname and info.short_name in ("Meta", "Config", "Media"):
        outer = info._model.class_by_name(info.file, info.qualname.rpartition(".")[0])
        return option_answer(info._model, outer, name) if outer is not None else CallAnswer(UNDECIDED, "the class around it is not in the model")
    attribute = info.own_attributes.get(name)
    if attribute is not None and not attribute.in_init:
        forms = {"every", "call" if isinstance(attribute.value, ast.Call) else "", "upper" if name == name.upper() else "",
                 "annotated" if attribute.annotation is not None and "ClassVar" not in ast.unparse(attribute.annotation) else ""}
        for library, full in family_of(info._model, info).classes:
            if not forms.isdisjoint(COLLECTING_CLASSES.get(full, ())):
                return CallAnswer(CALLED, "{} collects its fields".format(last_part(full)), library.name)
    answer = name_answer(info._model, info, name)
    if answer.verdict == NOBODY and name not in info.own_methods:
        partly = next((library for library in family_of(info._model, info).libraries if not library.has_attributes), None)
        if partly is not None:
            return CallAnswer(UNDECIDED, "the table of {} has no attributes".format(partly.name), partly.name)
    return answer


# The class goes through its body and takes every attribute of this form: order = CharField(...), order: str, ORDER = 1, every one.
# A dataclass is none of them: only the methods it makes for the class itself read its fields.
COLLECTING_CLASSES = {
    "django.db.models.base.Model": ["call"], "django.forms.forms.BaseForm": ["call"], "rest_framework.serializers.Serializer": ["call"],
    "django_filters.filterset.BaseFilterSet": ["call"], "import_export.resources.Resource": ["call"], "django_tables2.tables.Table": ["call"],
    "haystack.indexes.SearchIndex": ["call"], "wtforms.form.BaseForm": ["call"], "marshmallow.schema.Schema": ["call"], "scrapy.item.Item": ["call"],
    "graphene.types.objecttype.ObjectType": ["call"], "graphene.types.interface.Interface": ["call"],
    "factory.base.BaseFactory": ["every"], "enum.Enum": ["every"], "pydantic.main.BaseModel": ["annotated"], "configurations.base.Configuration": ["upper"],
    "sqlalchemy.orm.decl_api.DeclarativeBase": ["call", "annotated"], "sqlalchemy.orm.decl_api.DeclarativeBaseNoMeta": ["call", "annotated"]}


# the class of the library that reads class Meta: the names it has itself are the options
OPTION_READERS = {
    "django.db.models.base.Model": "django.db.models.options.Options", "django.forms.models.BaseModelForm": "django.forms.models.ModelFormOptions",
    "django_filters.filterset.BaseFilterSet": "django_filters.filterset.FilterSetOptions", "import_export.resources.Resource": "import_export.options.ResourceOptions",
    "marshmallow.schema.Schema": "marshmallow.schema.SchemaOpts", "wtforms.form.Form": "wtforms.meta.DefaultMeta"}
OLD_OPTIONS = {"index_together"}   # Django before 5.1


def option_answer(model, outer, name):
    family = family_of(model, outer)
    for library, full in family.classes:
        options = library_line(OPTION_READERS[full])[0] if full in OPTION_READERS else ()
        names = frozenset().union(*(found for _library, _full, found in options))
        if full == "rest_framework.serializers.BaseSerializer":   # it asks self.Meta for each of them where it needs it
            names = library.asked | library.read
        if not names:
            continue
        if name in names or name in OLD_OPTIONS:
            return CallAnswer(CALLED, "{} reads the option".format(last_part(full)), library.name)
        between = next((item for item, above in family.classes[:family.classes.index((library, full))] if item is not library), None) or other_library(model, family, name)
        if family.open_reason or between is not None:
            return CallAnswer(UNDECIDED, family.open_reason or "{} may have options of its own".format(between.name), library.name)
        return CallAnswer(NOBODY, "{} has no option of this name".format(last_part(full)), library.name)
    return CallAnswer(UNDECIDED, family.open_reason or "no table has the options of {}".format(outer.short_name))


def name_answer(model, info, name):
    if name.startswith("__") and name.endswith("__"):
        return CallAnswer(CALLED, "a name of the language", "python")
    family = family_of(model, info)
    for heir in family.heirs:
        for library, full, names in family.lines[heir.key]:
            if name in names:
                return CallAnswer(CALLED, "{} has or reads the name".format(full), library.name)
    answer = built_answer(family, name)
    if answer is None or answer.verdict != CALLED:
        named = text_answer(family, name)
        answer = named if named is not None and (named.verdict == CALLED or answer is None) else answer
    if answer is None:
        answer = shown_answer(family, name)
    if answer is not None and (answer.verdict != NOBODY or not family.open_reason):
        return answer
    if family.open_reason:
        if TEST_METHODS.fullmatch(name) and any(TEST_PLACE_PATTERN.search(heir.file) and "Test" in heir.short_name for heir in family.heirs):
            return CallAnswer(CALLED, "a runner of tests calls it", "unittest")
        return CallAnswer(UNDECIDED, family.open_reason)
    # Django reads a name its own class does not have only with getattr, but for the model of the users: it asks any for is_active and has_perm
    is_user = any(library.name == "django" for library in family.libraries) and model.django.user_model in {item.name for item in family.own_classes()}
    for library in family.libraries:
        if name in library.asked or name in library.read and (library.name != "django" or is_user):
            return CallAnswer(UNDECIDED, "{} reads .{} on objects of a class it does not name".format(library.name, name), library.name)
    for library, full in family.classes:
        if library.name not in ("python", "django", "djangorestframework") and full in library.lines_of and name in library.names_below(full):
            return CallAnswer(UNDECIDED, "other classes of {} under {} have it".format(library.name, last_part(full)), library.name)
    other = other_library(model, family, name)
    if other is not None:
        return CallAnswer(UNDECIDED, "{} asks such objects for .{}".format(other.name, name), other.name)
    if not family.classes or all(library.name == "python" for library in family.libraries):
        return plain_answer(model, family, name)
    if len(family.heirs) == 1 and is_waiting_for_heirs(info):
        return CallAnswer(UNDECIDED, "who takes the class {} is not to be seen".format(info.short_name))
    return CallAnswer(NOBODY, "no class above {} calls or reads this name".format(info.short_name), family.libraries[0].name)


TEST_PLACE_PATTERN = re.compile(r"(^|/)(test[^/]*|[^/]*_tests?)\.py$|(^|/)tests?/")
TEST_METHODS = re.compile(r"test(_\w*|[A-Z0-9]\w*)?|setUp(Class|TestData)?|tearDown(Class)?|async(SetUp|TearDown)")
PYTEST_CLASS_NAMES = re.compile(r"test.*|(setup|teardown)(_method|_class)?")


def plain_answer(model, family, name):
    """A class without a library above it: a setting may still hand it to one."""
    if PYTEST_CLASS_NAMES.fullmatch(name) and any(item.short_name.startswith("Test") and TEST_PLACE_PATTERN.search(item.file) for item in family.heirs):
        return CallAnswer(CALLED, "pytest runs the methods of a class of tests", "pytest")
    if model.django.used and name in library_of("django.conf").options.get("by_shape", ()):
        return CallAnswer(CALLED, "Django asks any object for {}".format(name), "django")
    for item in family.heirs:
        for file, node in texts_for(model, item.short_name, item.file):
            if is_path_to(model, item, node.value):
                library = library_of("django.conf")
                if name in library.options.get("by_path", ()) and model.django.used:
                    return CallAnswer(CALLED, "{} names the class {} by its path".format(file, item.short_name), library.name)
                return CallAnswer(UNDECIDED, "{} names the class {} by its path: a library may make it".format(file, item.short_name))
    if len(family.heirs) == 1 and re.search(r"Mixin\d*$", family.info.short_name):
        return CallAnswer(UNDECIDED, "who takes the class {} is not to be seen".format(family.info.short_name))
    return CallAnswer(NOBODY, "no class above {} calls or reads this name".format(family.info.short_name) if family.libraries else
                      "no library stands above {}".format(family.info.short_name))


def function_answer(model, function):
    """A function of a module: named by its path in a text, or a name a tool looks for in such a file."""
    for file, node in texts_for(model, function.name, function.file):
        if is_path_of(model, function, node.value):
            return CallAnswer(CALLED, "{} names it by its path".format(file))
    module = last_part(model.module_of(function.file))
    entry = "{}:{}".format(module, function.name)
    if any(entry in text and re.search(r"\b{}\b".format(re.escape(entry)), text) for text in project_descriptions(model.root)):
        return CallAnswer(CALLED, "the description of the package names it as a program")
    for pattern, names, library in MODULE_HOOKS:
        if pattern.search(function.file) and names.fullmatch(function.name):
            return CallAnswer(CALLED, "{} looks for a function of this name in such a file".format(library), library)
    return CallAnswer(NOBODY, "no decorator and no path in a text gives it to a library")


# (file, names of its functions, who looks for them)
MODULE_HOOKS = [
    (re.compile(r"\.py$"), re.compile(r"__getattr__|__dir__"), "python"),
    (TEST_PLACE_PATTERN, re.compile(r"test.*|setUpModule|tearDownModule|load_tests|(setup|teardown)_(module|function)"), "pytest"),
    (re.compile(r"(^|/)conftest\.py$|(^|/)[^/]*plugins?[^/]*(\.py$|/)"), re.compile(r"pytest_\w+"), "pytest"),
]
