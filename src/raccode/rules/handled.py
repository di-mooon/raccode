"""Errors that are handled already, and handlers for errors nothing can raise.

    again = Handled(already_there)               # rules.already_there.AlreadyThere: model, engine, wrappers
    for one in again.handlers("app/views.py"):   # Repeated(path, line, end_line, function, kind, errors, by, file, by_line, proof)

kind "repeated": the handler answers an error the way the decorator, a try around it or every caller answers it anyway.
kind "never": nothing in the try block can raise the error: the project has no `raise` of it, or every call in the block is
known and none of them raises it."""
import copy
import re
from collections import namedtuple

from raccode.core import MIGRATION_FILE_PATTERN, is_test_file
from raccode.flow import api as flow_module
from raccode.flow.api import FUNCTIONS as FUNCTION_KINDS, TRY_STATEMENTS, FlowTooLarge, last_name as end_of_name
from raccode.flow.project import own_node
from raccode.rules.already_there import VIEW_HANDLERS, REST_ACTIONS
from raccode.syntax import ast

Repeated = namedtuple("Repeated", "path line end_line function kind errors by file by_line proof")

LOG_CALLS = {"debug", "info", "warning", "warn", "error", "exception", "critical", "log", "print", "capture_exception", "capture_message"}
DEPTH_OF_CALLS = 3
COMPARE = "compare "   # a proof up to these names
ROW_ERRORS = {"DoesNotExist", "ObjectDoesNotExist", "MultipleObjectsReturned"}
# Methods of rows and querysets that run a query and never say that a row is missing
QUIET_ROW_METHODS = {"filter", "exclude", "first", "last", "exists", "count", "afirst", "alast", "aexists", "acount", "all", "none", "order_by", "values", "values_list", "distinct", "select_related",
                     "prefetch_related", "annotate", "aggregate", "only", "defer", "using", "reverse", "in_bulk", "iterator", "select_for_update", "union", "bulk_create"}
QUIET_FUNCTIONS = flow_module.PURE_FUNCTIONS - {"getattr", "hasattr", "next", "map", "filter"}
QUIET_LIBRARIES = ("json.", "re.", "math.", "datetime.", "logging.", "decimal.", "uuid.", "time.", "random.", "string.", "hashlib.", "base64.", "os.path.",
                   "django.http.", "django.urls.", "django.utils.", "django.shortcuts.redirect", "rest_framework.response.", "rest_framework.status.", "django.contrib.messages.")

MOST_BEFORE_A_CALL = 400         # characters between return and the name of the function it calls


def weaker_proof(one, other):
    """Several callers: what all of them prove."""
    if "near" in (one, other):
        return "near"
    names = {name for proof in (one, other) if proof.startswith(COMPARE) for name in proof.removeprefix(COMPARE).split(", ")}
    return COMPARE + ", ".join(sorted(names)) if names else "full"


def names_of_parameters(function):
    arguments = function.args
    return [one.arg for one in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs, arguments.vararg, arguments.kwarg) if one is not None]


def names_inside(node):
    """Names that a comprehension or a lambda of the node makes for itself."""
    found = set()
    for part in ast.walk(node):
        if isinstance(part, ast.comprehension):
            found.update(one.id for one in ast.walk(part.target) if isinstance(one, ast.Name))
        elif isinstance(part, ast.Lambda):
            found.update(names_of_parameters(part))
    return found


def names_made_by(line):
    """The names that have a value of the line in any case: an if counts with what both of its branches make."""
    if isinstance(line, ast.If):
        first, second = (set().union(*map(names_made_by, body)) for body in (line.body, line.orelse))
        return first & second
    targets = line.targets if isinstance(line, ast.Assign) else [line.target] if isinstance(line, ast.AnnAssign) and line.value is not None else []
    return {part.id for target in targets for part in ast.walk(target) if isinstance(part, ast.Name) and isinstance(part.ctx, ast.Store)}


def names_from_outside(handler):
    """The names of the handler without its log lines and without those it has given a value itself: data = str(error); return data."""
    found, own = [], set()
    for line in handler.body:
        made = names_made_by(line)
        if not is_log(line):
            found += [part for part in ast.walk(line) if isinstance(part, ast.Name) and part.id not in own and not (part.id in made and isinstance(part.ctx, ast.Store))]
        own |= made
    return found


def bindings_in(body, name):
    """How the statements of one body bind the name: "value", "import", "global" or "nonlocal" (a word before it wins); bodies of functions inside are not read."""
    kinds, pending = set(), list(body)
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            if name in node.names:
                return {"global" if isinstance(node, ast.Global) else "nonlocal"}
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            kinds |= {"value"} if node.name == name else set()
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            kinds |= {"import"} if any((alias.asname or alias.name.partition(".")[0]) == name for alias in node.names) else set()
        elif isinstance(node, ast.Name):
            kinds |= {"value"} if node.id == name and isinstance(node.ctx, (ast.Store, ast.Del)) else set()
        elif isinstance(node, ast.comprehension):   # its names are its own
            pending += [node.iter, *node.ifs]
        elif not isinstance(node, ast.Lambda):
            if name in (getattr(node, "name", None), getattr(node, "rest", None)):   # except E as name, case [*name], case {**name}
                kinds.add("value")
            pending.extend(ast.iter_child_nodes(node))
    return kinds


def binding_of(module, function, name):
    """(function that binds the name, "value" or "import") for the function and those around it; (None, ""): a name of the module or of Python."""
    while function is not None:
        kinds = bindings_in(function.body, name)
        if "global" in kinds:
            return None, ""
        if name in names_of_parameters(function) or kinds - {"nonlocal"}:
            return function, "import" if kinds == {"import"} and name not in names_of_parameters(function) else "value"
        function = module.parent.get(id(function))
        while function is not None and not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function = module.parent.get(id(function))
    return None, ""


def object_of(module, function, name):
    """The method whose object the name is (self, cls), for a function inside the method too; else None."""
    owner, _kind = binding_of(module, function, name)
    is_method = owner is not None and module.class_of(owner) is not None and "staticmethod" not in map(end_of_name, owner.decorator_list)
    is_first = is_method and names_of_parameters(owner)[:1] == [name] and not bindings_in(owner.body, name)
    return owner if is_first else None


def shares_a_star_import(module, other, name):
    """Both take the name from the same module that is not read: from lib.consts import *."""
    stars = [{(one.level, one.module) for one in ast.walk(part.tree) if isinstance(one, ast.ImportFrom) and not one.level and one.names[0].name == "*"} for part in (module, other)]
    return bool(stars[0]) and stars[0] == stars[1] and not any(bindings_in(part.tree.body, name) for part in (module, other))


class Handled:
    """files_left: how many files may be read in search of the callers of the functions; None: as many as there are. unread: the functions left out because of it."""

    def __init__(self, known, files_left=None):
        self.known, self.model, self.engine = known, known.model, known.engine
        self.files_left, self.unread = files_left, []
        self._raised = None
        self._returned = {}

    # ---- names of errors

    def errors_of(self, handler, file, function):
        """Dotted names of the errors a handler catches; None when one of them is not known."""
        if handler.type is None:
            return ["builtins.BaseException"]
        found = []
        for node in handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]:
            name = self.name_of(node, file, function)
            if name is None:
                return None
            found.append(name)
        return found

    def name_of(self, node, file, function=None):
        if isinstance(node, ast.Attribute) and node.attr in ("DoesNotExist", "MultipleObjectsReturned"):
            found = self.model.resolve(node.value, file, function=function)
            return "{}.{}".format(found.name, node.attr) if found is not None else None
        try:
            found = self.model.resolve(node, file, function=function)
        except (AttributeError, KeyError, ValueError):
            found = None
        if found is not None:
            return found.name
        return "builtins." + node.id if isinstance(node, ast.Name) and isinstance(getattr(__import__("builtins"), node.id, None), type) else None

    def covers(self, outer, inner):
        """Every error of the inner class is one of the outer class."""
        if outer == inner or outer == "builtins.BaseException":
            return True
        short_outer, short_inner = outer.rsplit(".", 1)[-1], inner.rsplit(".", 1)[-1]
        if short_inner in ("DoesNotExist", "MultipleObjectsReturned") and outer.startswith("django.core.exceptions."):
            return short_outer in ("ObjectDoesNotExist" if short_inner == "DoesNotExist" else short_inner,)
        if outer.startswith("builtins.") and inner.startswith("builtins."):
            one, other = getattr(__import__("builtins"), short_outer, None), getattr(__import__("builtins"), short_inner, None)
            return isinstance(one, type) and isinstance(other, type) and issubclass(other, one)
        if outer == "builtins.Exception":
            return True
        info = self.model.class_info(inner)
        return info is not None and self.model.is_subclass(info, outer)

    # ---- the same answer to the error

    @staticmethod
    def answer(handler, names=None):
        """The handler without its log lines, the caught error as $error: a text that can be compared; None when it goes on
        after the try block, so the lines below it run."""
        names = names or {}

        class Change(ast.NodeTransformer):
            def visit_Name(self, node):
                if node.id == handler.name:
                    return ast.Name(id="$error", ctx=ast.Load())
                return ast.Name(id=names.get(node.id, node.id), ctx=ast.Load())
        body = [one for one in handler.body if not is_log(one)]
        if not body or not isinstance(body[-1], (ast.Return, ast.Raise)):
            return None
        return "\n".join(ast.dump(Change().visit(copy.deepcopy(one))) for one in body)

    def _catching(self, tries, error, file, function):
        """(handler, try) of the first handler that gets the error, innermost try first; None when it is not certain."""
        for one in tries:
            for handler in one.handlers:
                errors = self.errors_of(handler, file, function)
                if errors is None:
                    return None
                if any(self.covers(name, error) for name in errors):
                    return handler, one
                if any(self.covers(error, name) for name in errors):
                    return None             # it catches a part of the class
        return None

    @staticmethod
    def tries_around(module, node):
        """The try statements whose guarded block holds the node, innermost first, inside one function."""
        found, child, above = [], node, module.parent.get(id(node))
        while above is not None and not isinstance(above, FUNCTION_KINDS + (ast.Lambda, ast.ClassDef)):
            if isinstance(above, TRY_STATEMENTS) and any(child is one for one in above.body):
                found.append(above)
            child, above = above, module.parent.get(id(above))
        return found

    def handlers(self, path, lines=None):
        module = self.engine.module(path)
        if module is None or is_test_file(path) or MIGRATION_FILE_PATTERN.search(path):
            return []
        found = []
        for function in module.functions:
            for one in module.scope_nodes(function, *TRY_STATEMENTS):
                for handler in one.handlers:
                    if lines is not None and handler.lineno not in lines:
                        continue
                    errors = self.errors_of(handler, path, function)
                    if errors is None:
                        continue
                    end = handler.end_lineno
                    again = self._handled_outside(module, function, one, handler, errors)
                    if again is not None:
                        by, file, line, proof = again
                        found.append(Repeated(path, handler.lineno, end, function, "repeated", errors, by, file, line, proof))
                        continue
                    never = self._never_raised(module, function, one, errors)
                    if never:
                        found.append(Repeated(path, handler.lineno, end, function, "never", errors, never, "", 0, "full"))
        return found

    # ---- who handles it anyway

    def _handled_outside(self, module, function, statement, handler, errors):
        own = self.answer(handler)
        if own is None or statement.finalbody or "BaseException" in errors[0] and len(errors) == 1 and handler.type is None:
            return None
        if self._is_shield(module, function, statement, handler, errors):
            return None
        around = self.tries_around(module, statement)
        if around:
            if self._leaves_a_with(module, statement, around[-1]):
                return None
            return self._same_answer(module, function, around, errors, own, None, "the try around it", handler, (module, function))
        for decorator in function.decorator_list:
            again = self._by_decorator(module, function, decorator, handler, errors, own)
            if again is not None:
                return again
        return self._by_callers(module, function, handler, errors, own) or self._by_framework(module, function, statement, handler, errors)

    @staticmethod
    def _leaves_a_with(module, node, statement):
        """Between the node and the try around it stands a with: the outer handler answers after the lock, the file or the transaction is let go, the inner one before."""
        above = module.parent.get(id(node))
        while above is not None and above is not statement:
            if isinstance(above, (ast.With, ast.AsyncWith)):
                return True
            above = module.parent.get(id(above))
        return False

    @staticmethod
    def _means_the_same(module, function, handler, call):
        """Each local name the handler reads is a parameter that keeps its value, and the caller gives it a name with the same letters: path of the function is path of its caller."""
        arguments = function.args
        names = [one.arg for one in arguments.posonlyargs + arguments.args]
        if module.class_of(function) is not None and names and names[0] in ("self", "cls"):
            names = names[1:]
        given = {name: value for name, value in zip(names, call.args)}
        given.update((word.arg, word.value) for word in call.keywords if word.arg)
        stored = {one.id for one in ast.walk(function) if isinstance(one, ast.Name) and isinstance(one.ctx, ast.Store)}
        parameters = set(names) | {one.arg for one in arguments.kwonlyargs} | {one.arg for one in (arguments.vararg, arguments.kwarg) if one is not None}
        for one in (part for line in handler.body if not is_log(line) for part in ast.walk(line)):
            if not isinstance(one, ast.Name) or not isinstance(one.ctx, ast.Load) or one.id == handler.name or one.id not in stored | parameters:
                continue
            value = given.get(one.id)
            if one.id in stored or not isinstance(value, ast.Name) or value.id != one.id:
                return False
        return True

    def _is_shield(self, module, function, statement, handler, errors):
        """except HTTPException: raise before except Exception: without it the error goes to the next handler of the same try. The end of a loop
        (StopAsyncIteration) is no error. The parents of a library's class are not known, so a bare raise with a handler after it always counts."""
        if any(error.rsplit(".", 1)[-1] in ("StopIteration", "StopAsyncIteration") for error in errors):
            return True
        if statement.handlers[-1] is not handler and isinstance(handler.body[0], ast.Raise) and handler.body[0].exc is None:
            return True
        for other in statement.handlers[statement.handlers.index(handler) + 1:]:
            names = self.errors_of(other, module.path, function)
            if names is None or any(self.covers(name, error) or self.covers(error, name) for name in names for error in errors):
                return True
        return False

    def _by_framework(self, module, function, statement, handler, errors):
        """REST framework turns Http404, ValidationError and APIException of a view into this very answer. It also rolls the transaction
        of the request back, a returned Response does not: inside of a transaction the two are not the same."""
        body = [one for one in handler.body if not is_log(one)]
        call = body[0].value if len(body) == 1 and isinstance(body[0], ast.Return) else None
        if not isinstance(call, ast.Call) or end_of_name(call) != "Response" or len(errors) != 1 or not self._is_rest_view(module, function):
            return None
        given = {word.arg: word.value for word in call.keywords}
        data, status = call.args[0] if call.args else given.get("data"), call.args[1] if len(call.args) > 1 else given.get("status")
        if data is None or status is None or set(given) - {"data", "status"}:
            return None
        told = " ".join(ast.unparse(data).split()), re.sub(r"^(\w+\.)?HTTP_(\d{3})_\w+$", r"\2", ast.unparse(status))
        short, name = errors[0].rsplit(".", 1)[-1], handler.name
        same = {"Http404": ("{'detail': 'Not found.'}", "404"), "NotFound": ("{'detail': 'Not found.'}", "404"),
                "ValidationError": ("{}.detail".format(name), "400") if errors[0].startswith("rest_framework.") else None,
                "APIException": ("{{'detail': {}.detail}}".format(name), "{}.status_code".format(name)) if errors[0].startswith("rest_framework.") else None}.get(short)
        above = module.parent.get(id(statement))
        while above is not None and above is not function:
            if isinstance(above, (ast.With, ast.AsyncWith)):
                return None
            above = module.parent.get(id(above))
        if told != same or any(end_of_name(one) == "atomic" for one in function.decorator_list):
            return None
        return "the exception handler of REST framework", "", 0, "full" if len(body) == len(handler.body) and told[1] != "404" else "near"

    def _is_rest_view(self, module, function):
        settings = "".join(self.model.source(file) or "" for file in self.model.django.settings_files)
        if "EXCEPTION_HANDLER" in settings or "ATOMIC_REQUESTS" in settings:
            return False
        owner = module.class_of(function)
        if owner is None:
            return any(end_of_name(one) == "api_view" for one in function.decorator_list)
        info = self.model.class_info(owner, file=module.path)
        if info is None or info.unknown_base or not self.model.is_subclass(info, "rest_framework.views.APIView"):
            return False
        if "handle_exception" in info.methods or "get_exception_handler" in info.methods:
            return False
        return function.name in VIEW_HANDLERS or function.name in REST_ACTIONS or any(end_of_name(one) == "action" for one in function.decorator_list)

    def _same_answer(self, module, function, tries, errors, own, names, by, handler, home, call=None):
        first = None
        for error in errors:
            caught = self._catching(tries, error, module.path, function)
            if caught is None or caught[1].finalbody:
                return None
            other = self.answer(caught[0], names)
            if other != own:
                return None
            first = first or caught[0]
        lines = [{ast.dump(one) for one in body if is_log(one) and isinstance(one.value, (ast.Call, ast.Await))} for body in (handler.body, first.body)]
        less = lines[0] != lines[1]         # its own log line would be lost, or it is silent on purpose where the other tells of it
        unread = self._names_mean_the_same(home, (module, function), handler, names, call)
        return by, module.path, first.lineno, "near" if less or unread is None else COMPARE + ", ".join(unread) if unread else "full"

    def _names_mean_the_same(self, own, other, handler, names, call):
        """The same letters in two functions: fail(error) may be another fail in the other file, data another data. own, other: (module, function);
        names: {name there: name here} of what a decorator hands on, None for a caller, whose arguments _means_the_same has compared; call: how the caller calls.
        None: they do not; else the names of values that each of the two modules has for itself, whose texts nobody compared."""
        (module, function), (there, above) = own, other
        if function is above:
            return []
        unread, inner = [], names_inside(handler)
        for one in names_from_outside(handler):
            if not isinstance(one, ast.Name) or one.id == handler.name or one.id in inner:
                continue
            (here_by, here_kind), (there_by, there_kind) = binding_of(module, function, one.id), binding_of(there, above, one.id)
            if here_kind == "value" and here_by is there_by:   # a function inside the other one
                continue
            if here_kind == "value":
                if names is not None:
                    is_given = one.id in names.values() and one.id in names_of_parameters(function) and not bindings_in(function.body, one.id)
                elif object_of(module, function, one.id) is not None:
                    is_given = self._is_on_the_same_object(there, above, call, one.id)
                else:
                    is_given = there_kind == "value"
                if here_by is not function or not is_given:
                    return None
            elif there_kind == "value":
                return None
            elif module is not there or here_kind or there_kind:
                here, other = self.model.resolve(one, module.path, function=function), self.model.resolve(one.id, there.path, function=above)
                if here is not None and other is not None and here.name == other.name:
                    continue
                if module is there or any(found is not None and (found.external or found.kind in ("function", "class", "module")) for found in (here, other)):
                    return None
                if here is not None or other is not None or not shares_a_star_import(module, there, one.id):
                    unread.append(one.id)
        return sorted(set(unread))

    def _is_on_the_same_object(self, module, function, call, name):
        """self.read(url), super().read(url) or Base.read(self, url) of the method, or of a function inside it."""
        if object_of(module, function, name) is None or not isinstance(call.func, ast.Attribute):
            return False
        receiver = call.func.value
        if isinstance(receiver, ast.Name) and receiver.id == name or isinstance(receiver, ast.Call) and end_of_name(receiver) == "super":
            return True
        owner = self.model.resolve(receiver, module.path) if call.args and isinstance(call.args[0], ast.Name) and call.args[0].id == name else None
        return owner is not None and owner.kind == "class"

    def _by_decorator(self, module, function, decorator, handler, errors, own):
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        try:
            found = self.model.resolve(target, module.path)
        except (AttributeError, KeyError, ValueError):
            return None
        if found is None or found.external or found.kind != "function" or not isinstance(found.node, FUNCTION_KINDS):
            return None
        owner = self.engine.module(found.file)
        definition = self.known._own_def(owner, found.node)
        place = self.known.wrapper_of(owner, definition) if definition is not None else None
        if place is None or place[0] is None:
            return None
        wrapper, wrapped = place
        calls = [one for one in owner.nodes_below(wrapper, ast.Call) if isinstance(one.func, ast.Name) and one.func.id == wrapped]
        if len(calls) != 1:
            return None
        above = owner.parent.get(id(calls[0]))
        above = owner.parent.get(id(above)) if isinstance(above, ast.Await) else above
        if not isinstance(above, ast.Return):
            return None                     # what the function gives goes through more code
        parameters = [one.arg for one in function.args.posonlyargs + function.args.args]
        given = self.known._names_of_wrapper(wrapper, calls[0], parameters)
        names = {name: value.id for name, value in given.items() if isinstance(value, ast.Name)}
        return self._same_answer(owner, wrapper, self.tries_around(owner, calls[0]), errors, own, names, "@" + end_of_name(target), handler, (module, function))

    def _by_callers(self, module, function, handler, errors, own):
        info = self.model.function_info(function, module.path)
        if info is None or not self._is_returned_somewhere(function.name):
            return None                     # asked first: to find every caller is the dearest question here
        if self.files_left is not None:
            files = len(self.model.files_with(function.name))
            if files > self.files_left:     # a rarer name may still have its turn
                self.unread.append((module.path, function.lineno, function.name))
                return None
            self.files_left -= files
        sites, unknown = self.known.all_callers(info)
        if unknown or not sites or len(sites) > 6:
            return None
        found = None
        for site in sites:
            owner = self.engine.module(site.file)
            call = own_node(owner, site.node) if owner is not None else None
            if call is None:
                return None
            above = owner.parent.get(id(call))
            above = owner.parent.get(id(above)) if isinstance(above, ast.Await) else above
            if not isinstance(above, ast.Return):
                return None
            tries = self.tries_around(owner, call)
            if tries and (self._leaves_a_with(owner, call, tries[-1]) or not self._means_the_same(module, function, handler, call)):
                return None
            again = self._same_answer(owner, owner.function_of(call), tries, errors, own, None, "every caller" if len(sites) > 1 else "the only caller", handler, (module, function), call) if tries else None
            if again is None:
                return None
            found = (*found[:3], weaker_proof(found[3], again[3])) if found else again
        return found

    def _is_returned_somewhere(self, name):
        """The text `return name(...)` stands in a file of the program with a try. A constructor is called by the name of its class."""
        if name.startswith("__"):
            return True
        if name not in self._returned:
            call = re.compile(r"\b{}\s*\(".format(re.escape(name)))
            sources = (self.model.source(file) or "" for file in self.model.files_with(name) if not is_test_file(file))
            self._returned[name] = any("return" in source[max(0, one.start() - MOST_BEFORE_A_CALL):one.start()] for source in sources if "try:" in source for one in call.finditer(source))
        return self._returned[name]

    # ---- nothing raises it

    def raised_errors(self):
        """Last names of everything a `raise` of the project names, and of every class that is made or handed on."""
        if self._raised is None:
            self._raised = set()
            for file in self.model.files:
                if "raise" not in (self.model.source(file) or "") or is_test_file(file):
                    continue
                tree = self.model.tree(file)
                for node in ast.walk(tree) if tree is not None else ():
                    if isinstance(node, ast.Raise) and node.exc is not None:
                        self._raised.add(end_of_name(node.exc) or "?")
        return self._raised

    def _never_raised(self, module, function, statement, errors):
        """The reason why no error of the handler can come out of the block, "" when that is not proven."""
        if len(errors) != 1:
            return ""
        short = errors[0].rsplit(".", 1)[-1]
        if short in ROW_ERRORS and all(self._is_quiet(module, function, one, 0) for one in statement.body):
            return "no call in the try block can end without a row"
        return ""

    def _is_quiet(self, module, function, node, depth):
        """No row error can come out of the code: every call and every attribute in it is known."""
        try:
            flow = module.flow(function, hidden=False)
        except FlowTooLarge:
            return False
        del flow
        for part in ast.walk(node):
            if isinstance(part, (ast.Yield, ast.YieldFrom, ast.With, ast.AsyncWith, ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef)):
                return False
            if isinstance(part, ast.Raise):
                return False
            if isinstance(part, ast.Call) and not self._is_quiet_call(module, function, part, depth):
                return False
            if isinstance(part, ast.Attribute) and isinstance(part.ctx, ast.Load) and not self._is_quiet_attribute(module, function, part):
                return False
        return True

    def _is_quiet_call(self, module, function, call, depth):
        name, func = end_of_name(call), call.func
        if isinstance(func, ast.Name) and name in QUIET_FUNCTIONS:
            return True
        if isinstance(func, ast.Attribute):
            kind = self.model.type_of(func.value, module.path, function)
            if kind is not None and kind.kind in ("queryset", "manager"):
                return name in QUIET_ROW_METHODS
            if kind is not None and kind.kind == "instance" and (kind.name or "").startswith("builtins."):
                return True
            if is_log(ast.Expr(value=call)):
                return True
        found = None
        try:
            found = self.model.resolve(func, module.path, function=function)
        except (AttributeError, KeyError, ValueError):
            pass
        if found is not None and found.external:
            return found.name.startswith(QUIET_LIBRARIES)
        targets = self.engine.targets(module, call, function)
        if len(targets) != 1 or depth >= DEPTH_OF_CALLS or targets[0][1].decorator_list:
            return False
        owner, target = targets[0]
        return all(self._is_quiet(owner, target, one, depth + 1) for one in target.body)

    def _is_quiet_attribute(self, module, function, node):
        """Not a relation: order.customer runs a query that can miss the row."""
        above = module.parent.get(id(node))
        if isinstance(above, ast.Call) and above.func is node:
            return True                     # told by the call
        if isinstance(node.value, ast.Name) and self.model.resolve(node, module.path, function=function) is not None:
            return True                     # a name of a module or a class
        kind = self.model.type_of(node.value, module.path, function)
        if kind is None:
            return False
        if kind.kind == "instance":
            table = self.model.django.model(kind) if self.model.django is not None else None
            if table is None:
                return (kind.name or "").startswith(("builtins.", "django.http.", "django.core.handlers.", "rest_framework.request."))
            return node.attr in table.fields and node.attr not in table.relations
        return kind.kind in ("module", "class", "queryset", "manager")


def is_log(statement):
    """logger.exception("..."), print(...), messages of an error tracker: they change nothing in the answer."""
    call = statement.value if isinstance(statement, ast.Expr) else None
    if isinstance(call, ast.Await):
        call = call.value
    if isinstance(call, ast.Constant):
        return True
    if not isinstance(call, ast.Call) or end_of_name(call) not in LOG_CALLS:
        return False
    if isinstance(call.func, ast.Name):
        return True
    base = flow_module.dotted(call.func.value).lower()
    return "log" in base or "sentry" in base
