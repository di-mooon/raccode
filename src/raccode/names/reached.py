"""Is there a way from the start of a program to this line? A mistake in code that nobody runs stops nothing.

    ways = Ways(model, is_unread_urls, stops)       stops: names/first_stop.py
    answer = ways.to(file, line)       answer.verdict: REACHED, NOT_REACHED or UNDECIDED; answer.steps: the way, the start of the program last

The search goes upwards: from the function around the line to the places that call it, from them to the functions around them, and so on, to a
place that something outside of the code starts: a script, a program a text of the project names, a route, a task, a command, a page. A name
counts as a call only when it means this function; when the object is not known, the way over it is UNDECIDED. A method a library calls needs an
object of its class. Tests start nothing. A place does not run under a condition that no caller makes true (names/conditions.py), and nothing of
a module runs that takes a name another module of the project does not have.

What a library calls by itself is told by model/framework_calls.py, not here."""
import ast
import re
from typing import NamedTuple

from raccode.model.base import FUNCTION_NODES, ExternalClass, all_nodes, dotted_text, is_test_path, last_part, parameters_of, parent_pairs
from raccode.model.framework_calls import CALLED, UNDECIDED as NOT_TOLD, call_answer
from raccode.model.imports import _is_installed, _loads_of
from raccode.model.index import is_type_checking, run_git
from raccode.model.reach import HARMLESS_DECORATORS, named_by_text, named_nodes, taken_by_name
from raccode.names.conditions import Conditions
from raccode.names.imported_names import may_catch
from raccode.names.in_use import FOUND_BY_NAME, HIDDEN_FOLDER

REACHED, NOT_REACHED, UNDECIDED = "reached", "not reached", "undecided"
MOST_PLACES = 400
MOST_QUESTIONS = 4000   # uses of a name looked at for one line: the search ends there on any computer
LEFT_BEHIND = re.compile(r"(?:^|/)(?:legacy|deprecated|archived?|obsolete|attic|old|fixtures?(?:_\w+)?|integration_tests?|test_?data)/", re.I)   # and code that is read by a test, not run
SAMPLES = re.compile(r"(?:^|/)(?:examples?|samples?|demos?|tutorials?|templates?|\w*_templates?|playground|sandbox|experiments?|scratch|notebooks?|docs?|benchmarks?|dev|drafts?|backups?|_archive|unused|wip|to_?delete|tmp|temp|third_party|vendor(?:ed)?|bundled|\w+_bundled|deps|external|contrib)/", re.I)
PROGRAM = re.compile(r"(?:^|/)(?:main|app|run|server|cli|bot|start|launch(?:er)?|worker|service|index)\.py$")
WAITS_FOR_A_CALL = {"shared_task", "task", "actor", "db_task"}   # the worker knows the task, it runs when somebody sends it
OTHER_LANGUAGE = re.compile(r"\b__pragma__\s*\(")   # Transcrypt: the file is no program of Python
STARTS = re.compile(r"(?:^|/)(?:manage|wsgi|asgi|setup|__main__|settings|conf|noxfile|fabfile|gunicorn\.conf|gunicorn_conf|sitecustomize)\.py$|(?:^|/)settings/\w+\.py$|(?:^|/)management/commands/\w+\.py$|(?:^|/)(?:alembic|migrations)/(?:env|versions/\w+)\.py$|(?:^|/)custom_components/\w+/\w+\.py$")
FOUND_BY_DJANGO = re.compile(r"(?:^|/)(?:models|admin|apps|translation|tasks|signals|receivers|handlers|checks|cron|jobs|schema|middleware|context_processors|search_indexes|celery)\.py$|(?:^|/)(?:templatetags|migrations|models|admin)/\w+\.py$")
MAKES_PROGRAM = {"FastAPI", "Flask", "Celery", "Starlette", "Sanic", "Quart", "Dash", "Bottle", "Typer", "Litestar", "Robyn", "FastMCP", "Bot", "App", "DAG", "Huey", "Falcon", "Application"}
PROGRAM_TEXTS = ("*.md", "*.rst", "*.txt", "*.toml", "*.cfg", "*.ini", "*.yml", "*.yaml", "*.json", "*.sh", "*.bash", "*.bat", "*.ps1", "*.service", "*.in", "Dockerfile*", "*.dockerfile", "Makefile", "Procfile", "justfile", "*.mk", "*.conf", "*.plist", "*.ipynb")
DOCS = ("*.md", "*.rst", "*.ipynb")
PAGES = ("*.html", "*.htm", "*.jinja", "*.jinja2", "*.j2", "*.txt", "*.xml")
MAIN_FUNCTION = re.compile(r"_*(?:a|async_)?(?:main|cli|run|app|start|serve|run_server|execute_from_command_line|launch)$|.*(?:\.run|\.launch|\.Fire|\.execute_from_command_line|\.run_forever|\.serve_forever|\.main|\.cli|\.run_until_complete|\.mainloop|\.parse_args|sys\.exit)$")
PLAIN_DECORATORS = {"staticmethod", "classmethod", "property", "cached_property", "abstractmethod", "override", "final", "wraps", "lru_cache", "cache", "atomic", "contextmanager", "asynccontextmanager",
                    "dataclass", "total_ordering", "define", "frozen", "attrs", "s", "runtime_checkable", "unique", "overload", "no_type_check", "getter", "setter", "deleter", "deprecated"}
NAMES_OF_BUILTINS = {name for kind in (str, bytes, list, dict, set, int, float) for name in dir(kind)} | {"run", "start", "stop", "close", "open", "read", "write", "send", "save", "load", "execute", "connect"}
TEST_FILE = re.compile(r"(?:^|/)Tests?[A-Z]\w*\.py$|(?:^|/)\w+Tests?\.py$")
LANGUAGE = {name for kind in (object, int, float, complex, str, bytes, list, dict, set, type, property) for name in dir(kind) if name.startswith("__")} | {
    "__enter__", "__exit__", "__aenter__", "__aexit__", "__aiter__", "__anext__", "__next__", "__await__", "__call__", "__del__", "__bool__", "__index__", "__set_name__", "__set__", "__delete__", "__getattr__",
    "__missing__", "__post_init__", "__copy__", "__deepcopy__", "__fspath__", "__bytes__", "__length_hint__", "__matmul__", "__rmatmul__", "__imatmul__", "__html__", "__array__", "__get_validators__",
    "__get_pydantic_core_schema__", "__get_pydantic_json_schema__", "__pydantic_init_subclass__", "__modify_schema__", "__rich__", "__rich_console__", "__acall__", "__prepare__", "__instancecheck__", "__subclasscheck__",
    "__setstate__", "__getinitargs__", "__getnewargs__", "__cause__", "__iadd__", "__isub__", "__imul__", "__ior__", "__iand__", "__ixor__", "__itruediv__", "__ifloordiv__", "__radd__", "__reversed__", "__trunc__",
    "__exit__", "__table_args__", "__declare_last__", "__json__", "__clause_element__", "__torch_function__", "__array_ufunc__", "__array_function__", "__dataclass_fields__", "__buffer__", "__divmod__", "__rdiv__", "__div__"}
ONLY_IN_PYTHON_2 = {"cPickle", "cStringIO", "StringIO", "ConfigParser", "Queue", "urllib2", "urlparse", "httplib", "cookielib", "Cookie", "HTMLParser", "Tkinter", "tkMessageBox", "tkFileDialog", "ttk",
                    "SocketServer", "BaseHTTPServer", "SimpleHTTPServer", "xmlrpclib", "__builtin__", "exceptions", "anydbm", "UserDict", "sets", "commands", "md5", "sha"}
ASKS_ONLY = {"isinstance", "issubclass", "hasattr", "type", "cast", "TypeVar"}
CLOUD_ENTRY = {"handler", "lambda_handler", "main"}
PYDANTIC = ("pydantic.", "sqlmodel.", "msgspec.", "ninja.")


FROM_ABOVE = "from above"   # the object is known as one of a class above: an object of this class must be made too


class Place(NamedTuple):
    """Something that runs or does not: kind "function" (item: FunctionInfo), "class" (an object of the ClassInfo is made), "module" (item: the
    file, its own lines run) or "main" (if __name__ == "__main__" of the file)."""
    kind: str
    key: object
    item: object

    def __str__(self):
        return self.item if isinstance(self.item, str) else "{}:{} {}".format(self.item.file, self.item.node.lineno, self.item.qualname)


START = Place("start", "start", "")


class WayAnswer(NamedTuple):
    verdict: str
    steps: tuple = ()


class Ways:
    def __init__(self, model, is_unread_urls=lambda file: False, stops=None):
        self.model, self.is_unread_urls, self.conditions, self.stops = model, is_unread_urls, Conditions(model, self), stops
        self._uses, self._texts, self._fails, self._parents, self._importers, self._other_language = {}, {}, {}, {}, {}, {}   # facts: the same whoever asks
        self.forget()
        self._is_strict = False
        self._local = {}   # {key of a function: its parameters and variables}

    # ---------- the search ----------
    def forget(self):
        """What a search leaves behind depends on where it began and where it ended: with it the answer for a line would depend on the files this process had read before."""
        self._before, self._reached, self._closed, self._asked, self._questions, self._counted = {}, {}, set(), set(), 0, set()
        self.conditions.forget()
        if self.stops is not None:
            self.stops.forget()

    def to(self, file, line, is_strict=False):
        """is_strict: would the line run when all imports of the project were repaired? Asked about such an import itself. What may be left from a day long gone
        proves nothing then: a script no text names, a sample, a copied library, a task nobody sends."""
        self.forget()
        self._is_strict = is_strict
        try:
            return self._answer(file, line)
        finally:
            if is_strict:   # is_made() is asked between two questions
                self._is_strict = False
                self.forget()

    def _answer(self, file, line):
        if LEFT_BEHIND.search(file) or HIDDEN_FOLDER.search(file) or self._is_strict and SAMPLES.search(file) or self._is_other_language(file):
            return WayAnswer(NOT_REACHED, (file,))
        place = self.around(file, line)
        if place is None or self._never_runs(file, line):
            return WayAnswer(NOT_REACHED, ("{}:{}".format(file, line),))
        return self._search(place)

    def _is_other_language(self, file):
        """A file beside it speaks to the compiler of another language: they are one program."""
        folder = file.rpartition("/")[0]
        if folder not in self._other_language:
            self._other_language[folder] = any(path.rpartition("/")[0] == folder and OTHER_LANGUAGE.search(self.model.source(path) or "") for path in self.model.files_with("__pragma__"))
        return self._other_language[folder]

    def _search(self, first):
        """Certain steps alone first; then the others too: a way with one of them is no proof."""
        came_from, waiting, open_steps, ends = {first.key: None}, [first], [], []
        for verdict in (REACHED, UNDECIDED):
            while waiting:
                place = waiting.pop(0)
                if place is START or place.key in self._reached:
                    return self._found(verdict, place, came_from)
                if len(came_from) > MOST_PLACES or self._questions > MOST_QUESTIONS:
                    return WayAnswer(UNDECIDED, ("too many places",))
                if not self.before(place):
                    ends.append(str(place))
                for other, is_certain in self.before(place):
                    if other.key in came_from or other.key in self._closed:
                        continue
                    if is_certain or verdict is UNDECIDED:
                        came_from[other.key] = place
                        waiting.append(other)
                    else:
                        open_steps.append((other, place))
            for other, place in open_steps:
                if other.key not in came_from:
                    came_from[other.key] = place
                    waiting.append(other)
        self._closed |= came_from.keys()
        return WayAnswer(NOT_REACHED, ("nobody comes to", *ends[-4:]))

    def _found(self, verdict, place, came_from):
        steps = []
        end = self._reached.get(place.key, ("start",)) if place is not START else ("start",)
        while place is not None:
            if place is not START:
                steps.append(place)
            place = came_from[place.key] if place.key in came_from else None
        steps.reverse()
        if verdict is REACHED:
            for index, item in enumerate(steps):
                self._reached.setdefault(item.key, tuple(str(one) for one in steps[index + 1:]) + end)
        return WayAnswer(verdict, tuple(str(item) for item in steps) + (end if verdict is REACHED else ("start",)))

    def before(self, place):
        """[(Place that runs it, certain)]"""
        if place.key not in self._before:
            found = {}
            for other, is_certain in {"function": self._before_function, "class": self._before_class, "module": self._before_module, "main": self._before_main}[place.kind](place.item):
                if other is not None and other.key != place.key:
                    found[other.key] = other, is_certain or found.get(other.key, (None, False))[1]
            self._before[place.key] = list(found.values())
        return self._before[place.key]

    def is_test(self, file):
        return is_test_path(file) or bool(TEST_FILE.search(file)) and "unittest" in (self.model.source(file) or "")

    # ---------- where a place stands ----------
    def around(self, file, line):
        """The function of the module or of a class around the line: a function inside runs with it. The module where there is none, None where only a type checker reads."""
        block, in_main = self.model.tree(file).body, False
        while block:
            node = next((item for item in block if item.lineno <= line <= item.end_lineno), None)
            if node is None:   # a line of a decorator stands above its def
                break
            if isinstance(node, FUNCTION_NODES):
                return self._place(self.model.function_info(node, file)) or self._module(file)
            if isinstance(node, ast.If):
                if is_type_checking(node.test) and line >= node.body[0].lineno and line <= node.body[-1].end_lineno:
                    return None
                in_main = in_main or "__name__" in ast.unparse(node.test) and line <= node.body[-1].end_lineno
            block = [part for field in ("body", "orelse", "finalbody", "handlers", "cases") for part in getattr(node, field, None) or ()]
            block = [inner for part in block for inner in (part.body if not isinstance(part, (ast.stmt, ast.ExceptHandler)) else [part])]
        return Place("main", ("main", file), file) if in_main else self._module(file)

    @staticmethod
    def _module(file):
        return Place("module", ("module", file), file)

    @staticmethod
    def _place(info):
        return None if info is None else Place("class" if hasattr(info, "mro") else "function", info.key, info)

    def _place_of(self, node, file):
        """Where the name is used; None: nothing runs there, it is an annotation, a question about the class, or a condition nobody makes true."""
        if self.is_only_named(node, file) or self._never_runs(file, node.lineno):
            return None
        parents, outer = self.parents(file), node
        while outer is not None and not isinstance(outer, ast.stmt):
            outer = parents.get(outer)
        if isinstance(outer, FUNCTION_NODES):   # its decorators and defaults run with the code around it
            return self._outer(outer, file)
        return self.around(file, node.lineno)

    def is_only_named(self, node, file):
        """An annotation or a question about the class: nothing is called or made there."""
        parents = self.parents(file)
        inner, outer = node, parents.get(node)
        while outer is not None and not isinstance(outer, ast.stmt):
            if isinstance(outer, ast.arg) or isinstance(outer, ast.Call) and inner is not outer.func and isinstance(outer.func, ast.Name) and outer.func.id in ASKS_ONLY:
                return True
            inner, outer = outer, parents.get(outer)
        return isinstance(outer, FUNCTION_NODES) and inner is outer.returns or isinstance(outer, ast.AnnAssign) and inner is outer.annotation

    def _outer(self, function, file):
        """The place around a def."""
        node = self.parents(file).get(function)
        while node is not None and not isinstance(node, FUNCTION_NODES):
            node = self.parents(file).get(node)
        return self.around(file, node.lineno) if node is not None else self._module(file)

    def parents(self, file):
        tree = self.model.tree(file)
        kept = self._parents.get(file)
        if kept is None or kept[0] is not tree:
            kept = self._parents[file] = tree, dict(parent_pairs(tree))
        return kept[1]

    def _never_runs(self, file, line):
        return self.conditions.never_hold(file, line) or self.stops is not None and self.stops.before(file, line) is not None

    # ---------- functions ----------
    def is_never_called(self, function):
        """No way leads to the function; False while it is asked for on its own way."""
        if function.key in self._asked:
            return False
        self._asked.add(function.key)
        try:
            return self._search(self._place(function)).verdict is NOT_REACHED
        finally:
            self._asked.discard(function.key)

    def uses(self, function):
        """[(file, node, True: it means this function, None: it may)] outside of tests."""
        if function.key not in self._uses:
            name, found, count = function.name, [], 0
            for path in self.model.files_with(name):
                if self.is_test(path) or self.model.tree(path) is None:
                    continue
                names = {name, *self.model.project.summary(path)["r"].get(name, ())}
                for node in [node for word in names for node in named_nodes(self.model, path).get(word, ())]:
                    count += 1
                    is_this = self._means(node, path, function)
                    if is_this is not False:
                        found.append((path, node, is_this))
            self._uses[function.key] = found, count
        found, count = self._uses[function.key]
        if function.key not in self._counted:
            self._counted.add(function.key)
            self._questions += count
        return found

    def _before_function(self, function):
        cls = function.cls
        home = self._place(cls) if cls is not None else self._module(function.file)
        if self.fails_to_load(function.file):
            return
        if function.outer is not None and cls is None:
            yield self._place(function.outer), True
            return
        for path, node, is_this in self.uses(function):
            if is_this is None and cls is not None and self._makes_one_there(node, path, cls):
                is_this = True
            lives = is_this != FROM_ABOVE or self.is_made(cls)
            call = self.parents(path).get(node)
            if self.stops is not None and isinstance(call, ast.Call) and call.func is node and self.stops.is_refused(call, path):
                continue
            if lives is not False:
                yield self._place_of(node, path), bool(is_this and lives)
        answer = call_answer(function)
        if function.name.startswith("__") and function.name.endswith("__") and function.name not in LANGUAGE and (cls is None or not cls.unknown_base):
            pass
        elif answer.verdict == CALLED:
            is_run = self._is_run_by_library(function)
            if is_run is not False:
                yield home, bool(is_run)
        elif answer.verdict == NOT_TOLD:   # a class of a library without a table: the names a framework usually asks for are taken as asked for
            yield home, cls is not None and self._has_strange_base(cls) and bool(FOUND_BY_NAME.match(function.name))
        is_sent = self._is_strict and any(last_part(name or "") in WAITS_FOR_A_CALL for name in function.decorators)
        if any(self._registers(name) for name in function.decorators) and not is_sent:
            yield home, True
        if cls is None and function.name in CLOUD_ENTRY and [item.name for item in parameters_of(function.node)][:2] in (["event", "context"], ["event", "_context"], ["event", "_"], ["request", "context"]):
            yield START, True
        if self._is_shown_in_docs(function):
            yield START, True
        if self._is_in_pages(function.name, function):
            yield START, self._is_only_name(function)
        kind = self._is_in_strings(function)
        if kind is not None:
            yield START, kind or is_sent

    def _makes_one_there(self, node, file, cls):
        """simulator.run() where the same function, or the same script, makes an object of the class. store.delete_expired() where the file names the class and no other
        class of the project has such a method."""
        here, method = self.around(file, node.lineno), cls.own_methods.get(node.attr)
        if method is not None and node.attr not in NAMES_OF_BUILTINS and self._is_only_name(method) and any(item.short_name in (self.model.source(file) or "") for item in [cls, *self.model.subclasses(cls)]):
            return True
        for item in [cls, *self.model.subclasses(cls)]:
            for other in named_nodes(self.model, file).get(item.short_name, ()):
                call = self.parents(file).get(other)
                if isinstance(call, ast.Call) and call.func is other and self.around(file, other.lineno) == here:
                    return True
        return False

    @staticmethod
    def _has_strange_base(info):
        return any(isinstance(item, ExternalClass) and not item.known for item in info.mro)

    def _is_shown_in_docs(self, function):
        """The description of a library shows its users this call: client.create_order( in README.md."""
        if function.name.startswith("_") or function.cls is not None and not self._is_only_name(function) or not self._is_library(function.file):
            return False
        return bool(self._grep(r"(^|[^A-Za-z0-9_])" + (r"\." if function.cls is not None else "") + function.name + r"\(", DOCS))

    def _is_library(self, file):
        """The file stands in a package that setup.py or pyproject.toml describes."""
        parts = file.split("/")
        around = {"/".join(parts[:count]) for count in range(len(parts))}
        if "described" not in self._texts:
            listed = run_git(self.model.root, ["ls-files", "--cached", "--others", "--exclude-standard", "--", "setup.py", "setup.cfg", "pyproject.toml", "*/setup.py", "*/pyproject.toml", "*/setup.cfg"]) or ""
            self._texts["described"] = {path.rpartition("/")[0] for path in listed.splitlines()}
        return bool(around & self._texts["described"])

    def is_made(self, info):
        """True: some code that runs makes an object of the class or of one below it; None: not known; False: none does."""
        if info.key in self._asked:
            return None
        self._asked.add(info.key)
        try:
            return {REACHED: True, UNDECIDED: None, NOT_REACHED: False}[self._search(self._place(info)).verdict]
        finally:
            self._asked.discard(info.key)

    def _registers(self, name):
        """@app.command(), @receiver(...): the decorator of a library keeps the function and calls it later."""
        if name is None:
            return False
        if last_part(name) in PLAIN_DECORATORS or name.startswith(HARMLESS_DECORATORS):
            return False
        definition = self.model.lookup(name)
        return definition is None or bool(definition.external)

    def _is_run_by_library(self, function):
        """What a library calls runs with an object of the class. Model.clean() alone needs full_clean(), which a form of the model or the admin calls, not save(). None: not known."""
        if function.name not in ("clean", "clean_fields", "validate_unique", "validate_constraints") or function.cls is None or not any(
                isinstance(item, ExternalClass) and item.name.startswith("django.db.models.") for item in function.cls.mro):
            return True
        family, is_known = [function.cls, *self.model.subclasses(function.cls)], True
        for path in self.model.files_with("full_clean"):
            for node in named_nodes(self.model, path).get("full_clean", ()) if not self.is_test(path) and self.model.tree(path) is not None else ():
                found = self.model.type_of(node.value, path) if isinstance(node, ast.Attribute) else None
                info = self.model.class_info(found.definition) if found is not None and found.definition is not None else None
                if info in family or any(info in item.mro for item in family) and info is not None:
                    return True
                is_known = is_known and info is not None
        words = "|".join(item.short_name for item in family)
        for item in family:
            for path in self.model.files_with(item.short_name):
                if not self.is_test(path) and re.search(r"\bmodel\s*=\s*(?:\w+\.)*(?:{0})\b|\bregister\([^)]*\b(?:{0})\b|modelform_factory\(\s*(?:\w+\.)*(?:{0})\b".format(words), self.model.source(path) or ""):
                    return True
        return None if not is_known else False

    def _means(self, node, path, function):
        """True: the name means the function; False: something else; None: the object is not known."""
        cls = function.cls
        if isinstance(node, ast.Name):
            if cls is not None:
                return False
            if self._is_local(node, path):
                return False
            definition = self.model.resolve(node, path)
            if definition is None:
                return None if path != function.file else True
            return definition.name == function.dotted
        definition = self.model.resolve(node, path)
        if definition is not None and definition.name == function.dotted:
            return True
        if isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name) and node.value.func.id == "super":
            around = self.model.enclosing_function(node, path)
            if cls is None or around is None or around.cls is None or cls not in around.cls.mro and not self._has_nameless_base(around.cls):
                return False
            call = self.parents(path).get(node)
            targets = self.model.resolve_call(call, path) if isinstance(call, ast.Call) and call.func is node else ()
            return any(item.key == function.key for item in targets) if targets else None
        kind = self.model.type_of(node.value, path)
        if kind is None:
            return None if self._may_be_of(node, path, function) else False
        if kind.kind == "module" or cls is None:
            return False
        info = self.model.class_info(kind.definition) if kind.definition is not None and kind.kind in ("instance", "class") else None
        if info is None:
            return False if kind.kind == "instance" or kind.definition is not None and kind.definition.external else None
        if info == cls or cls in info.mro:   # an object of a class below: does it have a method of its own
            owner, _member = info.find(function.name)
            return owner is None or owner == cls or any(item == cls for item in info.mro) and self._calls_up(owner, function)
        if info in cls.mro:   # an object of a class above may be one of this class
            return FROM_ABOVE
        return None if info.unknown_base else False

    @staticmethod
    def _has_nameless_base(info):
        """A base that is computed or not found: it may be a class of the project. A class of a library that is not known is none."""
        return any(not isinstance(item, ExternalClass) and any(base is None for base in item.bases) for item in info.mro)

    @staticmethod
    def _calls_up(owner, function):
        """The method of the class below calls super()."""
        method = getattr(owner, "own_methods", {}).get(function.name)
        return method is None or "super()" in ast.unparse(method.node)

    def _may_be_of(self, node, path, function):
        """The object is not known. row.items() is a dictionary more often than a class of the project."""
        if function.cls is None:   # helpers.run where helpers is not known
            return isinstance(node.value, ast.Name) and node.value.id == last_part(self.model.module_of(function.file))
        return True

    def _is_local(self, node, path):
        """The name is a parameter or a variable of a function around it."""
        around = self.model.enclosing_function(node, path)
        while around is not None:
            if around.key not in self._local:
                inside = list(ast.walk(around.node))
                stored = {item.id for item in inside if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Store)} - {name for item in inside if isinstance(item, ast.Global) for name in item.names}
                self._local[around.key] = stored | {item.name for item in parameters_of(around.node)}
            if node.id in self._local[around.key]:
                return True
            around = around.outer if hasattr(around.outer, "parameters") else None
        return False

    def _is_in_pages(self, name, function):
        """{{ order.total }}: a page asks for it. Only a method or a property without arguments, or a function given to pages by a decorator."""
        if function.cls is None or function.cls.unknown_base and name in ("get", "items", "keys", "values", "name", "title"):
            return False
        return bool(self._grep(r"\{[{%][^}%]*\." + name + r"([^A-Za-z0-9_]|$)", PAGES))

    def _is_only_name(self, function):
        """No other class of the project has a member of this name."""
        family = {item.name for item in [*function.cls.mro, *self.model.subclasses(function.cls)]}
        for path in self.model.files_with(function.name):
            for qualname, entry in self.model.project.summary(path)["c"].items():
                if function.name in entry[4] and "{}.{}".format(self.model.module_of(path), qualname) not in family:
                    return False
        return True

    def _is_in_strings(self, function):
        """True: getattr(row, "total"); None: no text has the name; False: some text is the name."""
        name, found = function.name, None
        for path in self.model.files_with(name):
            if self.is_test(path) or self.model.tree(path) is None:
                continue
            text = self.model.source(path)
            if not re.search(r"[\"'](?:[\w.]*[.:])?{}[\"']".format(re.escape(name)), text):
                continue
            parents = self.parents(path)
            for node in all_nodes(self.model.tree(path)):
                if not isinstance(node, ast.Constant) or not isinstance(node.value, str) or re.split(r"[.:]", node.value)[-1] != name:
                    continue
                parent = parents.get(node)
                if isinstance(parent, (ast.List, ast.Tuple)) and isinstance(parents.get(parent), ast.Assign) and any(isinstance(item, ast.Name) and item.id == "__all__" for item in parents[parent].targets):
                    continue
                if isinstance(parent, ast.Call) and last_part(dotted_text(parent.func) or "") in ("getattr", "methodcaller", "attrgetter") and function.cls is not None:
                    return True
                found = False
        return found

    def _grep(self, pattern, files, *options):
        key = pattern, files, options
        if key not in self._texts:
            self._texts[key] = run_git(self.model.root, ["grep", "--untracked", "-h", "-I", *(options or ["-E"]), "-e", pattern, "--", *files]) or ""
        return self._texts[key]

    # ---------- classes ----------
    def _before_class(self, info):
        if self.fails_to_load(info.file):
            return
        for item in self.model.subclasses(info):
            yield self._place(item), True
        if self._is_abstract(info):
            return
        home, short = self._module(info.file), info.short_name
        if re.search(r"(?:^|/)management/commands/\w+\.py$", info.file) and short == "Command":
            yield START, True
        if any(self._registers(name) for name in info.decorators) or any(name is not None and name.rpartition(".")[2] == "register" for name in info.decorators):
            yield home, True
        elif any(last_part(name or "?") not in PLAIN_DECORATORS and not (name or "").startswith(HARMLESS_DECORATORS) for name in info.decorators):   # a decorator of the project may keep the class
            yield home, False
        if any(not isinstance(item, ExternalClass) and ("__init_subclass__" in item.own_methods or item.node.keywords) for item in info.mro[1:]):   # a registry
            yield home, False
        if named_by_text(self.model, info.name):
            yield START, True
        if any(isinstance(item, ExternalClass) and item.name.startswith("django.db.models.") for item in info.mro):   # rows are made by queries, forms, the admin
            yield home, True
        elif info.unknown_base or any(isinstance(item, ExternalClass) and not item.known for item in info.mro):
            yield home, False
        is_data = any(isinstance(item, ExternalClass) and item.name.startswith(PYDANTIC) for item in info.mro)
        for path in self.model.files_with(short):
            if self.is_test(path) or self.model.tree(path) is None:
                continue
            tree = self.model.tree(path)
            names = {short, *self.model.project.summary(path)["r"].get(short, ())}
            for node in [node for word in names for node in named_nodes(self.model, path).get(word, ())]:
                if path == info.file and info.node.lineno <= node.lineno <= info.node.end_lineno:
                    continue
                parent = self.parents(path).get(node)
                if isinstance(parent, ast.ClassDef) and node in parent.bases:
                    continue
                definition = self.model.resolve(node, path)
                if definition is not None and definition.name != info.name or definition is None and isinstance(node, ast.Name) and self._is_local(node, path):
                    continue
                place = self._place_of(node, path)
                if place is None and is_data and not self._never_runs(path, node.lineno):   # def create(order: OrderIn): the library makes the object
                    place = self.around(path, node.lineno)
                yield place, definition is not None
            if any(isinstance(node, ast.Constant) and node.value == short and not self._is_in_all(node, path) for node in all_nodes(tree)):
                yield START, False

    def _is_in_all(self, node, path):
        parents = self.parents(path)
        listed = parents.get(parents.get(node))
        return isinstance(listed, (ast.Assign, ast.AugAssign)) and "__all__" in ast.unparse(listed)[:12]

    @staticmethod
    def _is_abstract(info):
        """class Store(Base) without a method Base(ABC) marks with @abstractmethod: Python makes no object of it."""
        if info.unknown_base or not any(isinstance(item, ExternalClass) and item.name in ("abc.ABC", "abc.ABCMeta") for item in info.mro) and not any(
                "ABCMeta" in ast.unparse(keyword.value) for item in info.mro if not isinstance(item, ExternalClass) for keyword in item.node.keywords):
            return False
        nearest = {}
        for item in info.mro:
            if not isinstance(item, ExternalClass):
                for name in {**item.own_attributes, **item.own_methods}:
                    nearest.setdefault(name, item.own_methods.get(name))
        return any(method is not None and any("abstract" in last_part(name or "") for name in method.decorators) for method in nearest.values())

    # ---------- modules ----------
    def _before_main(self, file):
        """if __name__ == "__main__": in a module that others import is a try of its author, unless it starts a main() or a text says how to run it."""
        if self.fails_to_load(file):
            return
        if not any(True for _place in self.importers(file)) or self._is_run_by_text(file):
            is_a_file = file.endswith("__main__.py") or not any(level for _module, _name, level, _maybe in self.model.project.summary(file)["t"])
            yield START, (is_a_file and not self._is_strict) or self._is_program(file)   # from .tools import x: python shop/pack.py stops there, only python -m shop.pack runs it
            return
        if self._is_strict:
            yield START, self._is_program(file)
            return
        for node in self.model.tree(file).body:
            if isinstance(node, ast.If) and "__name__" in ast.unparse(node.test):
                if any(MAIN_FUNCTION.match(dotted_text(item.func) or "") for part in node.body for item in ast.walk(part) if isinstance(item, ast.Call)):
                    yield START, True

    def _before_module(self, file):
        if self.fails_to_load(file):
            return
        model, tree, module = self.model, self.model.tree(file), self.model.module_of(file)
        if tree is None:   # it does not parse: what it does nobody knows
            yield START, False
            return
        if self._is_strict and (SAMPLES.search(file) or file.endswith("__main__.py") and not self._is_at_root(file)):
            return
        if STARTS.search(file) and not self._is_plain_settings(file) or self._makes_program(tree) or named_by_text(model, module) and "." in module:
            yield START, True
            return
        importers = [(path, node) for path, node in self.importers(file) if not self._is_strict or not self._is_failure_expected(node, path)]
        if not importers and not self._is_strict and self._works_at_top(tree):
            yield START, True
            return
        if model.django.used:
            if "urlpatterns" in model.source(file):
                if not self.is_unread_urls(file):
                    yield START, True
            elif FOUND_BY_DJANGO.search(file):
                yield START, bool(_is_installed(model, file))
        if self._is_run_by_text(file):
            yield START, True
            return
        for path, node in importers:
            yield self._place_of(node, path), True
        if file.endswith("/__init__.py"):
            folder = file[:-len("__init__.py")]
            for path in [path for path in model.files if path.startswith(folder) and path != file and path.endswith(".py") and not self.is_test(path)][:60]:
                yield self._module(path), True
        if any(isinstance(node, ast.If) and "__name__" in ast.unparse(node.test) for node in tree.body):
            yield Place("main", ("main", file), file), True
        if taken_by_name(model, file) or self._is_taken_by_folder(file):
            yield START, False

    def _is_program(self, file):
        return self._is_run_by_text(file) or self._is_strict and (file.endswith("__main__.py") or bool(PROGRAM.search(file)))

    def _is_failure_expected(self, node, file):
        """try: import orjson, except ImportError: the import may fail without harm."""
        parents, inner = self.parents(file), node
        while inner is not None and not isinstance(inner, FUNCTION_NODES):
            inner, outer = parents.get(inner), inner
            if isinstance(inner, ast.Try) and outer in inner.body and any(may_catch(handler) for handler in inner.handlers):
                return True
        return False

    def _is_plain_settings(self, file):
        """shop/settings.py that Django does not read: a module like any other."""
        return self._is_strict and bool(re.search(r"(?:^|/)settings(?:/\w+)?\.py$", file)) and file not in self.model.django.settings_files

    def _is_at_root(self, file):
        """python -m shop needs the folder of shop on sys.path: the top of the repository, src/, or the top of a program with a list of its packages."""
        parts = file.split("/")[:-1]
        while parts and "/".join((*parts, "__init__.py")) in self.model.files:
            parts.pop()
        if "tops" not in self._texts:
            listed = run_git(self.model.root, ["ls-files", "--cached", "--others", "--exclude-standard"]) or ""
            self._texts["tops"] = {path.rpartition("/")[0] for path in listed.splitlines() if re.search(r"(?:^|/)(?:setup\.py|setup\.cfg|pyproject\.toml|Pipfile|Dockerfile|requirements[\w.-]*\.txt)$", path)}
        return not parts or parts[-1] in ("src", "lib", "python") or "/".join(parts) in self._texts["tops"]

    def _is_taken_by_folder(self, file):
        """Some code of the package loads modules by a computed name: a folder of plugins."""
        if "loads by name" not in self._texts:
            self._texts["loads by name"] = [path for path in self.model.files if not self.is_test(path) and re.search(
                r"\b(?:iter_modules|walk_packages|spec_from_file_location|autodiscover_modules|SourceFileLoader)\(|\b(?:import_module|__import__)\((?!\s*[\"'][^\"'{]*[\"']\s*[,)])", self.model.source(path) or "")]
        top = file.partition("/")[0]
        return any(path.partition("/")[0] == top for path in self._texts["loads by name"])

    def importers(self, file):
        """[(file, import statement)] outside of tests that load the module."""
        if file not in self._importers:
            found, modules = [], self.model.modules
            parts = file[:-3].split("/")
            word = parts[-2] if parts[-1] == "__init__" and len(parts) > 1 else parts[-1]
            for path in self.model.files_with(word):
                if path == file or self.is_test(path) or self.model.tree(path) is None:
                    continue
                for node in all_nodes(self.model.tree(path)):
                    if isinstance(node, ast.Import):
                        targets = [modules.find(alias.name, path)[0] for alias in node.names if word in alias.name]
                    elif isinstance(node, ast.ImportFrom):
                        target, folder = modules.relative(node.module or "", node.level, path) if node.level else modules.find(node.module or "", path)
                        targets = [target] + [modules.at(tuple(folder) + (alias.name,))[0] for alias in node.names if folder is not None and alias.name == word]
                    else:
                        continue
                    if file in targets:
                        found.append((path, node))
            self._importers[file] = found
        return self._importers[file]

    @staticmethod
    def _makes_program(tree):
        """app = FastAPI(), dag = DAG(...): a server or a worker is given the module."""
        for node in tree.body:
            value = node.value if isinstance(node, (ast.Assign, ast.AnnAssign)) else None
            if isinstance(value, ast.Call) and last_part(dotted_text(value.func) or "") in MAKES_PROGRAM:
                return True
            if isinstance(node, ast.With) and any(isinstance(item.context_expr, ast.Call) and last_part(dotted_text(item.context_expr.func) or "") == "DAG" for item in node.items):
                return True
        return False

    @staticmethod
    def _works_at_top(tree):
        """The module does something by itself: a script. Definitions, constants and registrations alone are none."""
        for node in tree.body:
            if isinstance(node, (ast.For, ast.While, ast.With, ast.AsyncFor, ast.AsyncWith)):
                return True
            if isinstance(node, ast.Expr) and isinstance(node.value, (ast.Call, ast.Await)):
                name = dotted_text(node.value.func) if isinstance(node.value, ast.Call) else ""
                if not re.search(r"(?:^|\.)(?:register\w*|unregister|setdefault|add|append|extend|insert|update|filterwarnings|simplefilter|basicConfig|getLogger|setLevel|load_dotenv|connect|autodiscover\w*)$", name or "?"):
                    return True
        return False

    def _is_run_by_text(self, file):
        """python tools/seed.py, -m shop.worker, uvicorn shop.main:app, a program of pyproject.toml."""
        name, module = file.rpartition("/")[2], self.model.module_of(file)
        if name == "__init__.py":
            return False
        is_only = sum(path.rpartition("/")[2] == name for path in self.model.files) == 1
        for start, told in re.findall(r"(?:^|[\s\"'`=&;(\[])((?:python[\d.]*|run|exec|bash|sh|gunicorn|torchrun|launch|spark-submit|worker)\b[^\n]*?|\./|)(?<![\w-])((?:[\w.-]+/)*{})\b".format(re.escape(name)), self._grep(name, PROGRAM_TEXTS, "-F", "-w"), re.M):
            told = re.sub(r"^(?:\.{1,2}/)+", "", told)
            if self._is_strict and start != "./" and not re.match(r"[\w.-]+[\s\"',]", start):   # [python/health.py](tools/python/health.py) is a link
                continue
            if start and ("/" in told and (file == told or file.endswith("/" + told) or told.endswith("/" + file)) or told == name and is_only):
                return True
        for text in {module, last_part(module)}:
            lines, is_whole = self._grep(text, PROGRAM_TEXTS, "-F", "-w"), text == module or "/" not in file
            if self._is_strict and re.search(r"-m[\s\"',]+{}(?![\w.])".format(re.escape(text)), lines) and is_whole:   # CMD ["python", "-m", "shop.worker"]
                return True
            if not is_whole:
                continue
            if re.search(r"-m\s+{}(?![\w.])".format(re.escape(text)), lines):
                return True
            asked = re.findall(r"(?<![\w.]){}:(\w+)".format(re.escape(text)), lines)
            if asked and (not self._is_strict or set(asked) & set(self.model.project.summary(file)["n"])):
                return True
        return False

    def fails_to_load(self, file):
        """The module, or one it loads for sure, takes a name that another module of the project does not have: nothing of it ever runs."""
        if self._is_strict:
            return False
        if file not in self._fails:
            loads, seen, waiting = _loads_of(self.model), {file}, [file]
            while waiting:
                path = waiting.pop()
                if self._fails.get(path) or path not in self._fails and self.name_not_there(path) is not None:
                    self._fails[path] = self._fails[file] = True
                    return True
                for other, _takes_name, is_certain in loads.of(path)[0] if path not in self._fails else ():
                    if is_certain and other not in seen:
                        seen.add(other)
                        waiting.append(other)
            self._fails.update(dict.fromkeys(seen, False))
        return self._fails[file]

    def name_not_there(self, file):
        """(module, name) of the first import at the top of the file that takes a name its module does not have."""
        loads, modules = _loads_of(self.model), self.model.modules
        for module, name, level, maybe in self.model.project.summary(file)["t"]:
            if not maybe and not level and module in ONLY_IN_PYTHON_2 and modules.find(module, file)[0] is None:
                return module, name
            if maybe or name in (None, "*"):
                continue
            target, folder = modules.relative(module, level, file) if level else modules.find(module, file)
            if target is not None and target != file and folder is not None and modules.at(tuple(folder) + (name,)) == (None, None) and self.model.tree(target) is not None and not loads._has_name(target, name):
                return module, name
        return None
