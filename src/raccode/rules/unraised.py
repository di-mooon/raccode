"""Handlers of errors of the project that nothing below the try block raises: the proof of ALREADY_HANDLED/no-raise-reaches-it.

    for one in Unraised(decided).handlers("app/views.py", lines):   # Unreached(path, line, function, error, defined, raisers, answer)
        ...

Every name the block mentions is followed into every function and class of the project with that name, whoever owns it. When no function that raises
the error is met, the handler never runs. A name the project does not define belongs to a library, and a library does not know the errors of the
project - unless it is handed a function (its name is in the block, so it is followed), finds one by itself (send, dispatch, import_string) or runs a method
that the project wrote for it. Such functions are looked for from the other side: when __enter__, a generator or validate_name() of a serializer
leads to the error, nothing is told."""
import re
from collections import namedtuple

from raccode.core import MIGRATION_FILE_PATTERN, is_test_file
from raccode.flow.api import FUNCTIONS as FUNCTION_KINDS, TRY_STATEMENTS
from raccode.flow.ways import Body, end_of, start_of
from raccode.model.index import CONDITIONAL
from raccode.rules.decided import COPY_OF_A_LIBRARY, is_stub, statements_of
from raccode.syntax import ast

# defined: (path, line) of the class of the error; raisers: [(name, path, line)] that raise it elsewhere; answer: the first and last line of the handler
Unreached = namedtuple("Unreached", "path line function error defined raisers answer")

RUNS_ANYTHING = {"getattr", "setattr", "import_module", "import_string", "send", "send_robust", "apply", "dispatch", "run", "call_command", "execute", "eval", "exec", "__import__"}
CATCHING_LINE = re.compile(r"\s*(from .* import |import |except\b)")
MOST_NAMES = 400
MOST_FILES_OF_A_NAME = 20
MOST_LEVELS_UP = 4            # functions between the one that raises and the one that Python or a library runs
MOST_NAMES_UP = 60
# Run by their class, which is followed by its name; by nobody else
MADE_WITH_THE_CLASS = {"__init__", "__new__", "__post_init__"}
# Decorators that give the function to somebody who runs it later
REGISTERING = re.compile(r"receiver|listen|task|job|property|valid|event|hook|register|connect|callback|processor|serializer")
# Methods that only a server or a command line runs, never a call in a try block
RUN_BY_A_SERVER = re.compile(r"View|Command|Admin|Middleware|Endpoint|Consumer|Test")
ANSWERS_A_REQUEST = {"get", "post", "put", "patch", "delete", "head", "options", "dispatch", "handle", "list", "create", "retrieve", "update", "partial_update", "destroy",
                     "process_request", "process_view", "process_response"}
USED_AT_ONCE = {"list", "tuple", "set", "frozenset", "dict", "sum", "any", "all", "min", "max", "sorted", "sort", "join", "next"}
PLUGIN_FILE = re.compile(r"(^|/)(plugins?|plugin_\w+|hookspecs?)(/|\.py$)")
A_PLUGIN = re.compile(r"plugin|driver|backend|provider|extension|addon|hook", re.IGNORECASE)
# Methods of an object that a library runs when it gets the object: json.dump(rows, file), closing(file), map(...)
RUN_BY_PROTOCOL = {"read", "readline", "readlines", "readinto", "write", "writelines", "flush", "close", "seek", "tell", "send", "recv", "get", "put", "items", "keys", "values", "next", "acquire",
                   "release", "append", "add", "emit", "filter", "format", "handle", "default", "encode", "decode", "fileno", "isatty", "run", "start", "stop", "cancel", "submit", "result", "process", "parse"}
PLAIN_BASES = {"BaseException", "Exception", "object"}


class Unraised:
    def __init__(self, decided):
        self.decided, self.model, self.engine = decided, decided.model, decided.engine

    def handlers(self, path, lines=None):
        """[Unreached] for the try statements with one of the lines in the guarded block or in the head of the handler."""
        module = self.engine.module(path)
        if module is None or is_test_file(path) or MIGRATION_FILE_PATTERN.search(path) or COPY_OF_A_LIBRARY.search(path):
            return []
        found = []
        for function in module.functions:
            for statement in module.scope_nodes(function, *TRY_STATEMENTS):
                block = range(statement.lineno, statement.body[-1].end_lineno + 1)
                is_touched = lines is None or any(line in lines for line in block)
                for handler in statement.handlers:
                    if handler.type is None or isinstance(handler.type, ast.Tuple) or not (is_touched or handler.lineno in lines) or has_comment(module, handler):
                        continue
                    if self.decided.steps_left <= 0:
                        self.decided.unread.append((path, function.lineno, function.name))
                        continue
                    error = self._error(handler.type, path)
                    raisers = self._raisers(error) if error is not None else None
                    if raisers is not None and (not raisers or not self._reaches(module, function, statement, {name for name, _path, _line in raisers})) and not self._runs_a_plugin(
                            module, function, statement):
                        found.append(Unreached(path, handler.lineno, function.name, error.name.rsplit(".", 1)[-1], (error.file, error.node.lineno), sorted(raisers), (handler.lineno, handler.end_lineno)))
        return found

    def _error(self, node, path):
        """The class of the project, None for one that a library may raise or that is defined in two ways."""
        definition = self.model.resolve(node, path)
        if definition is None or definition.kind != "class" or definition.external or not definition.file or definition.ambiguous:
            return None
        info = self.model.class_info(definition.name, file=definition.file)
        if info is None or info.unknown_base or info.outer is not None or self.decided.known.is_library():
            return None
        entries = self.model.project.summary(info.file)["n"].get(info.node.name, ())
        if len(entries) != 1 or entries[0][3] & CONDITIONAL:
            return None
        return info if all(getattr(one, "file", None) or one.name.rsplit(".", 1)[-1] in PLAIN_BASES for one in info.mro) else None

    def _raisers(self, error):
        """{(function, path, line)} that raise the class or one below it; None when it is made or handed on in a way that is not followed."""
        def raisers():
            names, queue, found = {error.node.name}, [error.node.name], set()
            while queue:
                name = queue.pop()
                for path in self.model.files_with(name):
                    if is_test_file(path):
                        if self._is_imported_by_the_program(path):
                            return None
                        continue
                    module = self.engine.module(path)
                    if module is None:                       # Python 2 or a newer syntax
                        if any(re.search(r"\b{}\b".format(name), line) and not CATCHING_LINE.match(line) for line in (self.model.source(path) or "").split("\n")):
                            return None
                        continue
                    if self._has_other_name(path, name) or '"{}"'.format(name) in module.source and "__all__" not in module.source:
                        return None                          # a text that names it
                    for node in self._named(module, name):
                        use = self._use(module, node)
                        if use is None:
                            return None
                        if use == "raise":
                            owner = module.function_of(node)
                            if owner is None:
                                return None
                            found.add((owner.name, path, node.lineno))
                        elif use != "caught" and use not in names:      # a class below it
                            names.add(use)
                            queue.append(use)
            return None if any(self.decided.is_handed_on(name) for name, _path, _line in found) or self._runs_by_itself(set(map(self._name_to_call, found))) else found
        return self.decided.kept(raisers, error.file, error.node.lineno)

    def _is_imported_by_the_program(self, path):
        """app/test_results.py that the program itself imports is no test."""
        def imported():
            name = re.sub(r"\.py$", "", path.rsplit("/", 1)[-1])
            text = re.compile(r"^\s*(from|import)\b[^\n(]*(\([^)]*)?\b{}\b".format(re.escape(name)), re.MULTILINE)
            return any(not is_test_file(file) and text.search(self.model.source(file) or "") for file in self.model.files_with(name))
        return self.decided.kept(imported, path)

    def _has_other_name(self, path, name):
        """import Error as E."""
        names = self.model.project.summary(path)["n"].items()
        return any(entry[0] == "i" and entry[2][1] == name and local != name for local, entries in names for entry in entries)

    def _named(self, module, name):
        self.decided.steps_left -= 20
        others = self._other_names(module.path)
        return [node for node in module.nodes_below(module.tree, ast.Name, ast.Attribute) if isinstance(node.ctx, ast.Load) and name == (
            others.get(node.id, node.id) if isinstance(node, ast.Name) else node.attr)]

    def _other_names(self, path):
        """from shop import put as store: {"store": "put"}."""
        def others():
            names = self.model.project.summary(path)["n"].items()
            return {local: entry[2][1] for local, entries in names for entry in entries if entry[0] == "i" and entry[2][1] and entry[2][1] != local}
        return self.decided.kept(others, path)

    @staticmethod
    def _use(module, node):
        """ "caught", "raise", the name of a class below it, None for anything else."""
        above = module.parent.get(id(node))
        if isinstance(above, ast.ExceptHandler) or isinstance(above, ast.Tuple) and isinstance(module.parent.get(id(above)), ast.ExceptHandler):
            return "caught"
        if isinstance(above, ast.ClassDef):
            return above.name
        is_made = isinstance(above, ast.Call) and above.func is node and isinstance(module.parent.get(id(above)), ast.Raise)
        return "raise" if is_made or isinstance(above, ast.Raise) else None

    def _name_to_call(self, raiser):
        """A constructor runs under the name of its class."""
        name, path, line = raiser[:3]
        module = self.engine.module(path)
        owner = next((module.class_of(node) for node in module.functions if node.lineno <= line <= node.end_lineno and node.name == name), None) if name in MADE_WITH_THE_CLASS else None
        return owner.name if owner is not None else name

    def _runs_by_itself(self, raisers):
        """Python or a library runs one of the functions, or one that calls them, without its name in the code."""
        level, seen = set(raisers), set()
        for _turn in range(MOST_LEVELS_UP):
            above = set()
            for name in sorted(level - seen):                # in a fixed order: the steps are limited, and what they reach is told
                seen.add(name)
                if name.startswith("__") and name not in MADE_WITH_THE_CLASS or len(seen) > MOST_NAMES_UP:
                    return True
                if self._is_named_in_a_text(name) or self._is_kept_for_later(name) or self._is_given_as_a_class(name) or self.decided.is_handed_on(name) and self.decided.functions_named(name) and name not in MADE_WITH_THE_CLASS:
                    return True
                if any(self._is_run_without_its_name(body) for body in self.decided.functions_named(name) if name in raisers or self._leads_to(body, seen)):
                    return True
                above |= self._callers_by_name(name) if name not in MADE_WITH_THE_CLASS else set()
            level = above
        return bool(level - seen)                            # the way up is longer than what is read

    def _is_named_in_a_text(self, name):
        """attrgetter("total"), methodcaller("check"), "{0.total}".format(row), {{ cart.total }}, "shop.context.cart" in the settings (or the
        class around the function: "shop.routers.Reader")"""
        def is_named():
            names = {name} | {body.owner.name for body in self.decided.functions_named(name) if body.owner is not None}
            text = re.compile(r"""(attrgetter|methodcaller)\([^)]*["'.]{0}["'.]|\{{\w*\.{0}\b[^\n]*\}}|["'][\w.]+\.({1})["']""".format(re.escape(name), "|".join(map(re.escape, names))))
            shown = re.compile(r"\.{}\b".format(re.escape(name)))
            return any(text.search(self.model.source(path) or "") for each in names for path in self.model.files_with(each) if not is_test_file(path)) or any(
                map(shown.search, self.decided.known._templates()))
        return self.decided.kept(is_named, name)

    def _is_kept_for_later(self, name):
        """self.rows = (check(row) for row in rows), self.turn = lambda: check(row): the lines run where the value is used."""
        def is_kept(module, node):
            while node is not None and not isinstance(node, ast.stmt):
                node, below = module.parent.get(id(node)), node
                if isinstance(below, (ast.GeneratorExp, ast.Lambda)):
                    call = module.parent.get(id(node)) if isinstance(node, ast.keyword) else node
                    if not (isinstance(call, ast.Call) and end_of(call.func) in USED_AT_ONCE):
                        return True
            return False
        return self.decided.kept(lambda: any(is_kept(module, node) for path in self.model.files_with(name) if not is_test_file(path)
                                             for module in [self.engine.module(path)] if module is not None for node in self._named(module, name)), name)

    def _is_given_as_a_class(self, name):
        """parser = Csv: the class is made under another name."""
        def given():
            for path in self.model.files_with(name):
                module = self.engine.module(path) if not is_test_file(path) else None
                for node in self._named(module, name) if module is not None and name[:1].isupper() else ():
                    above = module.parent.get(id(node))
                    if isinstance(above, (ast.Assign, ast.Return, ast.keyword, ast.Dict, ast.List)) or isinstance(above, ast.Call) and above.func is not node and end_of(above.func) not in ("isinstance", "issubclass"):
                        return True
            return False
        return self.decided.kept(given, name)

    @staticmethod
    def _leads_to(body, names):
        return any(end_of(node) in names - {body.name} for node in body.module.nodes_below(body.node, ast.Name, ast.Attribute))

    def _callers_by_name(self, name):
        """The functions that name it."""
        found = set()
        for path in self.model.files_with(name):
            module = self.engine.module(path) if not is_test_file(path) else None
            for node in self._named(module, name) if module is not None else ():
                owner = module.function_of(node)
                if owner is not None:
                    found.add(owner.name)
        return found

    def _is_run_without_its_name(self, body):
        if isinstance(body.node, ast.AsyncFunctionDef) and self._is_awaited_later(body.name) or body.is_generator() or any(map(REGISTERING.search, body.decorators)):
            return True                                      # the lines of a generator run where its rows are used
        if body.owner is None or body.name in MADE_WITH_THE_CLASS:
            return False
        info = self.decided.class_around(body)
        if info is None:
            return True
        family = [info] + self.model.subclasses(info)
        above = [one.name.rsplit(".", 1)[-1] for each in family for one in each.mro if not getattr(one, "file", None)]
        if not any(one.unknown_base for one in family) and set(above) <= PLAIN_BASES:
            return body.name in RUN_BY_PROTOCOL
        if (body.name in ANSWERS_A_REQUEST or "action" in body.decorators) and any(map(RUN_BY_A_SERVER.search, [one.name for one in info.mro] + [ast.unparse(one) for one in body.owner.bases])):
            return False
        return not body.name.startswith("_") or self._goes_on_above(body) or not self._is_called(body.name)     # a public method below a class of a library: the library may call it

    @staticmethod
    def _goes_on_above(body):
        """super()._save(name) in _save(): the method of a library, written anew."""
        return any(isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == body.name and end_of(node.func.value) == "super" for node in ast.walk(body.node))

    def _is_awaited_later(self, name):
        """tasks.append(create_task(put(row))): the lines of the coroutine run where the task is awaited."""
        def awaited_later():
            return any(isinstance(above, ast.Call) and above.func is node and not isinstance(module.parent.get(id(above)), ast.Await)
                       for module in map(self.engine.module, self.model.files_with(name)) if module is not None and not is_test_file(module.path)
                       for node in self._named(module, name) for above in [module.parent.get(id(node))])
        return self.decided.kept(awaited_later, name)

    def _is_called(self, name):
        def called():
            return any(isinstance(module.parent.get(id(node)), ast.Call) for module in map(self.engine.module, self.model.files_with(name)) if module is not None for node in self._named(module, name))
        return self.decided.kept(called, name)

    def _reaches(self, module, function, statement, raisers):
        """A function that raises it may run below the block, or something runs that is not known."""
        local, around = set(), function
        while around is not None:
            if isinstance(around, FUNCTION_KINDS):
                arguments = around.args
                local |= {one.arg for one in arguments.posonlyargs + arguments.args + arguments.kwonlyargs}
                local |= {node.id for node in module.nodes_below(around, ast.Name) if isinstance(node.ctx, ast.Store)}
            around = module.outer.get(id(around))
        if "__post_init__" in raisers:
            raisers = raisers | {"replace", "_replace", "from_dict"}         # they make the object without the name of its class
        ends = {*raisers, *RUNS_ANYTHING, "?"}
        first = self._mentions(module, statement.body + self._made_before(module, function, statement), local)
        if first & ends:
            return True                                      # asked of all the names at once: to follow one of them is dear
        seen, queue = set(), sorted(first)
        while queue:
            name = queue.pop()
            if name in seen:
                continue
            seen.add(name)
            below = self._below(name) if len(seen) <= MOST_NAMES else None
            if below is None or below & ends:
                return True
            queue += sorted(below - seen)
        return False

    def _runs_a_plugin(self, module, function, statement):
        """plugin.update_room(), or a method that is there to be written by somebody else: the error of the project is what they are to raise."""
        if self.decided.kept(self._takes_plugins):
            return True
        for node in (node for one in statement.body for node in ast.walk(one) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            if A_PLUGIN.search(ast.unparse(node.func.value)) and not self.decided.is_imported(Body(module, function), start_of(node.func.value)) or self._is_a_hook(node.func.attr):
                return True
        return False

    def _takes_plugins(self):
        """The project runs code of others, that knows its errors."""
        return any(not is_test_file(file) and (PLUGIN_FILE.search(file) or "entry_points(" in (self.model.source(file) or "")) for file in self.model.files if file.endswith(".py"))

    def _is_a_hook(self, name):
        """A method that does nothing, gives back what it got, or raises NotImplementedError, and that no class of the project writes: somebody else is to do it."""
        def hook():
            for path in dict.fromkeys(self.decided.files_of_definitions(name)):
                module = self.engine.module(path)
                for node in module.functions if module is not None and not is_test_file(path) else ():
                    if node.name != name or module.class_of(node) is None or name.startswith("__"):
                        continue
                    if self._is_written_here(module.class_of(node), name, path):
                        continue
                    body = Body(module, node)
                    left = statements_of(body)
                    if is_stub(body) or len(left) == 1 and isinstance(left[0], ast.Return) and (left[0].value is None or isinstance(left[0].value, ast.Name) and left[0].value.id in body.parameters):
                        return True
            return False
        return self.decided.kept(hook, name)

    def _is_written_here(self, cls, name, path):
        """The project itself has the class that does the work: what it raises is followed by its name."""
        info = self.model.class_info(cls, file=path)
        for item in self.model.subclasses(info) if info is not None else ():
            module = self.engine.module(item.file) if name in item.own_methods and not is_test_file(item.file) else None
            if module is not None and not is_stub(Body(module, item.own_methods[name].node)):
                return True
        return False

    @staticmethod
    def _made_before(module, function, statement):
        """feed = rows() before the block, for row in feed in it: [the values of the names of the block]."""
        body, found = Body(module, function), []
        queue, seen = [node.id for one in statement.body for node in ast.walk(one) if isinstance(node, ast.Name)], set()
        while queue:
            name = queue.pop()
            if name not in seen:
                seen.add(name)
                found += body.given_to.get(name, ())
                queue += [node.id for one in body.given_to.get(name, ()) for node in ast.walk(one) if isinstance(node, ast.Name)]
        return found

    def _below(self, name):
        """Every name that the functions and classes with this name mention; None when there are too many of them."""
        def mentioned():
            files = dict.fromkeys(self.decided.files_of_definitions(name))
            if len(files) > MOST_FILES_OF_A_NAME:
                return None
            found = set()
            for path in files:
                module = self.engine.module(path)
                if module is None:
                    return None
                for function in module.functions:
                    if function.name == name:
                        arguments = function.args
                        local = {one.arg for one in arguments.posonlyargs + arguments.args + arguments.kwonlyargs} | {
                            node.id for node in module.nodes_below(function, ast.Name) if isinstance(node.ctx, ast.Store)}
                        found |= self._mentions(module, function.body, local)
                        found |= self._mentions(module, function.decorator_list, set())
                for node in module.nodes_below(module.tree, ast.ClassDef):
                    if node.name == name:                    # what runs when an object is made
                        plain = [one for one in node.body if not isinstance(one, FUNCTION_KINDS)]
                        found |= self._mentions(module, plain + node.bases + [one for one in node.body if isinstance(one, FUNCTION_KINDS) and one.name in ("__init__", "__new__", "__post_init__", "save")], set())
            return found
        return self.decided.kept(mentioned, name)

    def _mentions(self, module, nodes, local):
        """Names and attributes (a property may raise too); "?" for a call of a value, an import and every raise."""
        found = set()
        for top in nodes:
            for node in ast.walk(top):
                self.decided.steps_left -= 1
                if isinstance(node, ast.Attribute):
                    found.add(node.attr)
                elif isinstance(node, ast.Name):
                    found |= {node.id, self._other_names(module.path).get(node.id, node.id)}
                elif isinstance(node, (ast.Raise, ast.Import, ast.ImportFrom)):
                    found.add("?")
                if isinstance(node, ast.Call) and (end_of(node.func) == "__class__" or isinstance(node.func, (ast.Subscript, ast.Call)) or isinstance(node.func, ast.Name) and node.func.id in local):
                    found.add("?")
        return found


def has_comment(module, handler):
    return any("#" in line for line in module.source.split("\n")[handler.lineno - 1:handler.lineno + 1])
