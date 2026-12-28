"""Conditions that are decided before the code asks them: by the decorator, the base class of the view, its permission
classes, the function it calls first, every caller.

    known = AlreadyThere(model, engine)          # model.api.ProjectModel, flow.api.Engine
    for again in known.checks("app/views.py"):   # Again(path, line, end_line, function, test, answer, facts, proof)
        ...

A fact is a condition with its answer, written with the names of the function that is read: `request.user.is_staff` is True.
It comes from the text of the wrapper, of dispatch() or of the caller, and it counts only while nothing on the way to the
place can change it. proof "full": every way there was read and no other code could change the value; proof "near": the
condition was asked on every way, but code in between was not followed. A rule that advises to delete an access check takes
"full" only."""
import copy
import os
import re
from collections import namedtuple

from raccode.flow import api as flow_module
from raccode.flow.api import FUNCTIONS as FUNCTION_KINDS, FlowTooLarge, key, last_name as end_of_name
from raccode.flow.conditions import as_test, constant_of, verdict
from raccode.flow.project import (
    HARMLESS_DECORATORS, always_after, bind_arguments, has_star_arguments, may_be_locked, own_node, reaches,
)
from raccode.core import MIGRATION_FILE_PATTERN, is_test_file, run_git
from raccode.model.base import CallSite
from raccode.syntax import ast

# setattr() with a name made at run time: name, f"{one}_limit", "lim" + rest; {} is the object. A comment is no code
MADE_NAME = r"""(?m)^[^#\n]*\bsetattr\(\s*(?:{})\s*,\s*(?:[^"'\s]|["'][^"'\n]*["']\s*[+%.])"""
OWN_CLASS, OWN_MODULE = (re.compile(MADE_NAME.format(text)) for text in (r"self|cls|type\(self\)|self\.__class__", r"sys\.modules\[__name__\]"))
OWN_GLOBALS = re.compile(r"""(?m)^[^#\n]*\bglobals\(\)(?:\[\s*(?:[^"'\s\]]|["'][^"'\n]*["']\s*[+%.])[^\]\n]*\]\s*=(?!=)|\.update\()""")
Fact = namedtuple("Fact", "test positive source file line")
# kind: "decided" (the facts answer the condition), "callee" (the called function asks first), "row" (two ifs in a row)
Again = namedtuple("Again", "path line end_line function node test answer facts proof kind", defaults=("decided",))

DEPTH_OF_FACTS = 4
COMMAND_PATTERN = re.compile(r"console_scripts|gui_scripts|^\s*\[(project\.scripts|project\.gui-scripts|tool\.poetry\.scripts)\]|^\s*scripts\s*=", re.MULTILINE)
TEMPLATE_FILES = ("*.html", "*.htm", "*.jinja", "*.jinja2", "*.j2", "*.djhtml", "*.mjml", "*.txt")
TEMPLATE_CODE = re.compile(r"\{\{.*?\}\}|\{%.*?%\}", re.DOTALL)
MAXIMUM_PLACES = 80         # name( in the whole project
CALLERS_READ = 12
GIVEN = "$given"
OF_THE_REQUEST = {"user", "auth", "method", "GET", "POST", "headers", "META", "COOKIES", "is_authenticated", "is_anonymous", "is_active", "is_staff", "is_superuser"}
ANY_VIEW, ACTIONS = "*", "{}"
DECIDES_ACCESS = {"permission_classes", "permission_required", "test_func", "authentication_classes"}
OF_A_CLASS = re.compile(r"^(@|permission|test_func)|\(\) of the view$|Mixin$|\.(dispatch|initial)\(\)$")       # Fact.source of of_class() and of the decorators
RUNS_BEFORE = {"dispatch", "initial", "setup", "initialize_request", "__init__"}        # methods of a view that run before the handler
VIEW_HANDLERS = {"get", "post", "put", "patch", "delete", "head", "options", "trace"}
REST_ACTIONS = {"list", "create", "retrieve", "update", "partial_update", "destroy"}
AFTER_CHECKS = {"perform_create", "perform_update", "perform_destroy"}      # the handler calls them
QUIET_DECORATORS = {"wraps", "staticmethod", "classmethod", "action", "atomic", "csrf_exempt", "never_cache", "extend_schema", "swagger_auto_schema"}
VIEW_BASES = ("django.views.generic.base.View", "django.views.View", "django.views.generic.View", "rest_framework.views.APIView")


def parsed(text):
    return ast.parse(text, mode="eval").body


# What a decorator, a mixin or a permission class of a public library has asked before the function runs, by its documentation
LIBRARY_FACTS = {
    "django.contrib.auth.decorators.login_required": ("request.user.is_authenticated",),
    "django.contrib.admin.views.decorators.staff_member_required": ("request.user.is_active", "request.user.is_staff"),
    "django.contrib.auth.mixins.LoginRequiredMixin": ("request.user.is_authenticated",),
    "django.views.decorators.http.require_POST": ("request.method == 'POST'",),
    "django.views.decorators.http.require_GET": ("request.method == 'GET'",),
    "django.views.decorators.http.require_safe": ("request.method in ('GET', 'HEAD')",),
    "rest_framework.permissions.IsAuthenticated": ("request.user", "request.user.is_authenticated"),
    "rest_framework.permissions.IsAdminUser": ("request.user", "request.user.is_staff"),
    "rest_framework.permissions.IsAuthenticatedOrReadOnly": ("request.method in ('GET', 'HEAD', 'OPTIONS') or request.user.is_authenticated",),
    "rest_framework.permissions.DjangoModelPermissions": ("request.user.is_authenticated",),
    "rest_framework.permissions.DjangoObjectPermissions": ("request.user.is_authenticated",),
}
# Being one of these means being a user that signed in: AnonymousUser answers False to all of them
STRONGER = {"is_staff": "is_authenticated", "is_superuser": "is_authenticated"}
WEAKER_OPPOSITE = {"is_authenticated": "is_anonymous"}


class _Rename(ast.NodeTransformer):
    """The expression in the names of another function; `failed` when it reads something that function does not have."""

    def __init__(self, names, constant):
        self.names, self.constant, self.failed = names, constant, False

    def visit_Name(self, node):
        if node.id in self.names:
            return copy.deepcopy(self.names[node.id])
        told = self.constant(node)
        if told is not None:
            return ast.copy_location(ast.Constant(value=told[0]), node)
        if node.id not in ("True", "False", "None", "isinstance", "len", "str", "int", "bool", "getattr", "hasattr"):
            self.failed = True
        return node

    def visit_Subscript(self, node):        # args[0] of a wrapper(*args, **kwargs)
        if isinstance(node.value, ast.Name) and isinstance(node.slice, ast.Constant):
            place = "{}[{!r}]".format(node.value.id, node.slice.value)
            if place in self.names:
                return copy.deepcopy(self.names[place])
        return self.generic_visit(node)


def same_text(node):
    return ast.dump(node)


def request_of_view(node):
    """self.request and request are one object in a view."""
    class Change(ast.NodeTransformer):
        def visit_Attribute(self, part):
            part = self.generic_visit(part)
            if part.attr == "request" and isinstance(part.value, ast.Name) and part.value.id == "self":
                return ast.copy_location(ast.Name(id="request", ctx=ast.Load()), part)
            return part
    return Change().visit(copy.deepcopy(node))


class AlreadyThere:
    """Answers for the functions of one project; what a wrapper or a class says is read once."""

    def __init__(self, model, engine):
        self.model, self.engine = model, engine
        self._opened, self._handler_calls = None, {}
        self._is_library, self._given_classes, self._given_functions, self._imported = None, {}, {}, {}
        self._common, self._texts, self._template_texts, self._passed, self._documented = {}, {}, None, None, None
        self._leaving, self._true, self._entry, self._for_good = {}, {}, {}, {}
        self._script_texts = None
        self._framework, self._only_opened, self._properties = {}, {}, {}
        self._watched = {}

    # ---- constants and names

    def constant(self, file, function=None):
        """constant_of that also knows the constants of the project: STATUS_PAID, Order.Status.PAID."""
        def told(node):
            value = constant_of(node)
            if value is not None or not isinstance(node, (ast.Name, ast.Attribute)):
                return value
            try:
                found = self.model.resolve(node, file, function=function)
            except (AttributeError, KeyError, ValueError):
                return None
            return self._value_for_good(found) if found is not None and found.kind in ("constant", "attribute") else None
        return told

    def _value_for_good(self, definition):
        """(value,) of a name of a module or a class that no code gives another value: no global statement, no Store.limit = 5, here or in another file."""
        mark = (definition.file, definition.qualname, definition.line)
        if mark not in self._for_good:
            given = self.model.value_of(definition)
            told = constant_of(given) if given is not None else None
            if told is not None and definition.kind == "attribute" and self.model.stores_of(definition.short_name, tests=False):
                told = None
            if told is not None and self._is_set_by_text(definition):
                told = None
            self._for_good[mark] = told
        return self._for_good[mark]

    def _is_set_by_text(self, definition):
        """setattr(Store, "limit", 5) and setattr(conf, "LIMIT", 5) in any file, setattr(Store, name, value) with a name made at run time,
        cls.limit = 5 in a method of the class, globals()["LIMIT"] = 5."""
        name, owner, source = re.escape(definition.short_name), definition.qualname.split(".")[-2:-1], self.model.source(definition.file) or ""
        named = re.compile(r"""(?m)^[^#\n]*(?:\bsetattr\(\s*[^,\n]+,\s*["']{0}["']|\bcls\.{0}\s*(?::[^=\n]+)?=(?!=)|\btype\(self\)\.{0}\s*=(?!=)|\bglobals\(\)\[["']{0}["']\]\s*=(?!=))""".format(name))
        if any(not is_test_file(file) and named.search(self.model.source(file) or "") for file in self.model.files_with(definition.short_name)):
            return True
        if (OWN_CLASS if owner else OWN_MODULE).search(source) or not owner and OWN_GLOBALS.search(source):
            return True
        holder = owner[0] if owner else re.sub(r"(?:/__init__)?\.py$", "", definition.file).rpartition("/")[2]
        return any(not is_test_file(file) and self._sets_made_name(self.model.source(file) or "", holder) for file in self.model.files_with(holder))

    @staticmethod
    def _sets_made_name(source, holder):
        """setattr(Store, name, value), also under the name the file imports it as."""
        if "setattr(" not in source:
            return False
        names = {holder, *re.findall(r"\b{}[ \t]+as[ \t]+(\w+)".format(re.escape(holder)), source)}
        return re.search(MADE_NAME.format(r"(?:\w+\.)*(?:{})".format("|".join(map(re.escape, sorted(names))))), source) is not None

    def flow_of(self, module, function, hidden=True):
        try:
            return module.flow(function, hidden=hidden)
        except FlowTooLarge:
            return None

    # ---- what a function has asked when it returns

    @staticmethod
    def _own_parameters(flow, test):
        """Every name of the condition still is the parameter the caller gave."""
        for name in flow_module.path_names(test):
            every = flow.every_definition(name)
            if every and not (len(every) == 1 and every[0].kind == "param"):
                return False
        return True

    def _unfold(self, flow, node, at=None, depth=0):
        """user = request.user; user.is_staff -> request.user.is_staff: a name with one value is read as the value. at: the place where
        it is read; old = order.status stays a name of its own when order can have changed in between."""
        if depth > 4:
            return node
        owner = self

        class Change(ast.NodeTransformer):
            def visit_Name(self, part):
                every = flow.every_definition(part.id)
                if len(every) != 1 or every[0].kind not in ("assign", "walrus") or every[0].value is None or part.id in flow.open_names():
                    return part
                value = every[0].value
                if flow_module.is_path(value) or isinstance(value, ast.Name) or isinstance(value, ast.Subscript) and isinstance(
                        value.value, ast.Name) and isinstance(value.slice, ast.Constant) or isinstance(value, ast.Call) and flow_module.is_stable(
                            flow_module.Guard("truthy", value, None, True, value)) and (end_of_name(value) in ("getattr", "bool") or is_read_of_request(value)):
                    if at is not None and not isinstance(value, ast.Name) and not is_request(value) and not owner._stays(flow, value, value, at):
                        return part
                    return owner._unfold(flow, copy.deepcopy(value), at, depth + 1)
                return part
        return Change().visit(copy.deepcopy(node))

    def _facts_of_guards(self, flow, guards, source, file, until=None):
        """until: the place the facts are used at. option = args[index]; if option == "--size": index += 1; args[index] is another one there,
        so the fact stays one about the name."""
        found = []
        for guard in guards:
            test = as_test(guard)
            if test is not None:
                test, positive = one_form(test, guard.positive)
                asked = guard.test if hasattr(guard.test, "lineno") else None
                unfolded = self._unfold(flow, test, asked)
                if until is not None and asked is not None and same_text(unfolded) != same_text(test) and not self._keeps_names(flow, unfolded, test, asked, until):
                    unfolded = test
                found.append(Fact(unfolded, positive, source, file, getattr(guard.test, "lineno", 0)))
        return found

    def _keeps_names(self, flow, unfolded, test, first, node):
        """No name the text got by unfolding has another value at the later place."""
        for name in flow_module.path_names(unfolded) - flow_module.path_names(test):
            if any(one.kind != "param" and one.node is not None and reaches(flow, first, one.node) and reaches(flow, one.node, node) for one in flow.every_definition(name)):
                return False
        return self._stays(flow, unfolded, first, node)

    def leaving(self, module, function):
        """Facts about the parameters that hold whenever the function returns: it raises or never comes back otherwise."""
        mark = (module.path, function.lineno, function.col_offset)
        if mark not in self._leaving:
            self._leaving[mark] = []
            flow = self.flow_of(module, function)
            if flow is not None and not self._is_generator(module, function):
                table = flow.strict_table()
                guards = table.pick([flow.exit], table.before)
                facts = self._facts_of_guards(flow, guards, function.name + "()", module.path)
                self._leaving[mark] = [one for one in facts if self._own_parameters(flow, one.test)]
        return self._leaving[mark]

    def true_facts(self, module, function, depth=0):
        """Facts about the parameters that hold when the function gives a true value: has_permission(), test_func()."""
        mark = (module.path, function.lineno, function.col_offset)
        if mark in self._true:
            return self._true[mark]
        self._true[mark] = []
        flow = self.flow_of(module, function)
        if flow is None or self._is_generator(module, function):
            return []
        common = None
        for one in flow.nodes(ast.Return):
            if not flow.reachable(one) or one.value is None:
                continue
            told = constant_of(one.value)
            if told is not None and not told[0]:
                continue
            facts = self._facts_of_guards(flow, flow.guards(one), function.name + "()", module.path)
            if told is None:
                asked = [guard for guard in flow_module.atoms(one.value, True) if flow_module.is_stable(guard) or isinstance(guard.left, ast.Call)]
                facts += self._facts_of_guards(flow, asked, function.name + "()", module.path)
            facts = self._expanded(module, function, facts, depth)
            marks = {(same_text(fact.test), fact.positive): fact for fact in facts}
            common = marks if common is None else {name: fact for name, fact in common.items() if name in marks}
        self._true[mark] = [fact for fact in (common or {}).values() if self._own_parameters(flow, fact.test)]
        return self._true[mark]

    def _expanded(self, module, function, facts, depth):
        """is_admin(user) is true -> what it asks: user.is_active, user.is_staff."""
        found = list(facts)
        for fact in facts:
            if fact.positive and isinstance(fact.test, ast.Call) and depth < DEPTH_OF_FACTS:
                call = next((one for one in module.scope_nodes(function, ast.Call) if key(one) == key(fact.test)), None)
                for owner, target in self.engine.targets(module, call, function) if call is not None else []:
                    names = self._names_for(call, target, module.class_of(function) is not None, owner.class_of(target) is not None)
                    if names is not None and isinstance(target, FUNCTION_KINDS):
                        found += self._renamed(self.true_facts(owner, target, depth + 1), names, owner.path)
        return found

    @staticmethod
    def _is_generator(module, function):
        return bool(module.scope_nodes(function, ast.Yield, ast.YieldFrom))

    @staticmethod
    def _names_for(call, target, _from_method, to_method):
        """{parameter of the target: expression the call gives}; None when the call has stars."""
        if has_star_arguments(call):
            return None
        names = dict(bind_arguments(call, target, to_method))
        first = (target.args.posonlyargs + target.args.args)[:1]
        if to_method and first and isinstance(call.func, ast.Attribute) and first[0].arg not in names:
            names[first[0].arg] = call.func.value
        return {name: value for name, value in names.items() if value is not None}

    def _renamed(self, facts, names, file):
        found = []
        for fact in facts:
            change = _Rename(names, self.constant(file))
            test = change.visit(copy.deepcopy(fact.test))
            if not change.failed:
                found.append(fact._replace(test=test))
        return found

    # ---- decorators

    def of_decorator(self, module, decorator, function, method=False):
        """Facts in the names of the function. method: the wrapped function is a method and the wrapper does not get self."""
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        try:
            found = self.model.resolve(target, module.path)
        except (AttributeError, KeyError, ValueError):
            return []
        if found is None or found.ambiguous or isinstance(target, ast.Name) and self._may_come_from_a_star(module, target.id):
            return []
        parameters = [one.arg for one in function.args.posonlyargs + function.args.args]
        own = parameters[1:] if method or parameters[:1] in (["self"], ["cls"]) else parameters
        if found.external:
            return self._of_library(module, found.name, decorator, own)
        if found.kind == "constant" and isinstance(getattr(found.node, "value", None), ast.Call):       # staff = user_passes_test(...)
            owner = self.engine.module(found.file)
            return self.of_decorator(owner, found.node.value, function, method) if owner is not None else []
        if found.kind != "function" or found.ambiguous or not isinstance(found.node, FUNCTION_KINDS):
            return []
        owner = self.engine.module(found.file)
        definition = self._own_def(owner, found.node)
        if definition is None:
            return []
        given = bind_arguments(decorator, definition) if isinstance(decorator, ast.Call) and not has_star_arguments(decorator) else {}
        constant = self.constant(module.path)
        changed = {one.id for one in owner.nodes_below(definition, ast.Name) if isinstance(one.ctx, ast.Store)}         # size = size or 10
        given = {name: ast.Constant(value=constant(value)[0]) for name, value in given.items() if name not in changed and value is not None and constant(value) is not None}
        place = self.wrapper_of(owner, definition) if isinstance(function, ast.AsyncFunctionDef) else None
        if place is not None and not isinstance(place[0], ast.AsyncFunctionDef):
            return []                       # the wrapper gives a coroutine back: its lines run later
        facts = self._of_wrapper(owner, definition, parameters, method, "@" + end_of_name(target), given)
        if facts is None:                   # def staff_only(view): return login_required(view)
            facts = []
            returns = [one.value for one in owner.scope_nodes(definition, ast.Return)]
            if len(returns) == 1 and isinstance(returns[0], ast.Call) and returns[0].args and isinstance(
                    returns[0].args[0], ast.Name) and returns[0].args[0].id in [one.arg for one in definition.args.args]:
                facts = [one._replace(source="@" + end_of_name(target)) for one in self.of_decorator(owner, returns[0].func, function, method)]
        return facts

    @staticmethod
    def _may_come_from_a_star(module, name):
        """Two star imports: which of them gives the name is not known."""
        stars = [one for one in module.tree.body if isinstance(one, ast.ImportFrom) and one.names[0].name == "*"]
        return len(stars) > 1 and not any(isinstance(one, ast.ImportFrom) and name in [each.asname or each.name for each in one.names] or getattr(one, "name", None) == name
                                          for one in module.tree.body)

    def _passes(self, module, decorator, function, method, fact):
        """What was asked before this decorator still holds after it."""
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        if end_of_name(target) in QUIET_DECORATORS:
            return True
        try:
            found = self.model.resolve(target, module.path)
        except (AttributeError, KeyError, ValueError):
            return False
        if found is None:
            return False
        if found.external:
            return found.name.startswith(("django.", "rest_framework.", "functools.", "drf_spectacular.", "drf_yasg."))
        owner = self.engine.module(found.file) if found.kind == "function" else None
        definition = self._own_def(owner, found.node) if owner is not None else None
        place = self.wrapper_of(owner, definition) if definition is not None else None
        if place is None or place[0] is None:
            return False
        wrapper, wrapped = place
        flow = self.flow_of(owner, wrapper)
        parameters = [one.arg for one in function.args.posonlyargs + function.args.args]
        for call in owner.nodes_below(wrapper, ast.Call):
            if isinstance(call.func, ast.Name) and call.func.id == wrapped:
                names = self._names_of_wrapper(wrapper, call, parameters[1:] if method else parameters)
                back = {value.id: ast.parse(name, mode="eval").body for name, value in names.items() if isinstance(value, ast.Name)}
                change = _Rename(back, lambda node: None)
                test = change.visit(copy.deepcopy(fact.test))
                if change.failed or flow is None or flow.is_deferred(call) or not self._stays(flow, test, None, call):
                    return False
        return True

    @staticmethod
    def _own_def(module, node):
        if module is None:
            return None
        if id(node) in module.nodes:
            return node
        return next((one for one in module.functions if one.lineno == node.lineno and one.name == node.name), None)

    def _of_library(self, module, name, decorator, own):
        """own: the parameters of the function after self."""
        if not own:
            return []
        request = ast.Name(id=own[0], ctx=ast.Load())
        source, line = "@" + end_of_name(decorator), decorator.lineno

        def fact(text):
            change = _Rename({"request": request}, lambda node: None)
            return Fact(change.visit(parsed(text)), True, source, module.path, line)
        given = decorator.args if isinstance(decorator, ast.Call) else []
        if name in LIBRARY_FACTS and not name.startswith("rest_framework."):
            return [fact(text) for text in LIBRARY_FACTS[name]]
        if name in ("django.views.decorators.http.require_http_methods", "rest_framework.decorators.api_view"):
            methods = [constant_of(one) for one in getattr(given[0], "elts", ())] if given else [("GET",)]
            if not methods or any(one is None for one in methods):
                return []
            methods = [one[0] for one in methods]
            if name.endswith("api_view") and "GET" in methods:
                methods += ["HEAD"]
            return [fact("request.method in ({},)".format(", ".join(map(repr, methods))))]
        if name == "django.contrib.auth.decorators.permission_required" and given and constant_of(given[0]) is not None:
            asked = constant_of(given[0])[0]
            return [fact("request.user.has_perm({!r})".format(asked))] if isinstance(asked, str) else []
        if name == "django.contrib.auth.decorators.user_passes_test" and given:
            user = ast.Attribute(value=request, attr="user", ctx=ast.Load())
            return self._of_test(module, given[0], user, source)
        if name == "rest_framework.decorators.permission_classes" and given:
            return self.of_permissions([self._dotted(one, module.path) for one in getattr(given[0], "elts", ())], own[0])
        return []

    def _dotted(self, node, file):
        found = self.model.resolve(node, file)
        return found.name if found is not None else None

    def _of_test(self, module, test, subject, source):
        """user_passes_test(lambda user: ...), user_passes_test(is_manager)"""
        if isinstance(test, ast.Lambda):
            names = {test.args.args[0].arg: subject} if test.args.args else {}
            facts = [Fact(as_test(guard), guard.positive, source, module.path, test.lineno) for guard in flow_module.atoms(test.body, True)
                     if as_test(guard) is not None]
            return self._renamed(facts, names, module.path)
        found = self.model.resolve(test, module.path)
        if found is not None and found.ambiguous:
            return []
        owner = self.engine.module(found.file) if found is not None and found.file else None
        definition = self._own_def(owner, found.node) if owner is not None and isinstance(found.node, FUNCTION_KINDS) else None
        if definition is None or not definition.args.args:
            return []
        facts = self._renamed(self.true_facts(owner, definition), {definition.args.args[0].arg: subject}, owner.path)
        return [one._replace(source=source) for one in facts]

    def _of_wrapper(self, module, decorator, parameters, method, source, given):
        """What the wrapper inside a decorator of the project has asked at its call of the wrapped function; None: there is no
        wrapper in it. Every call of the function counts, a fact has to hold at all of them."""
        place = self.wrapper_of(module, decorator)
        if place is None:
            return None
        wrapper, wrapped = place
        if wrapper is None:
            return []                       # it can give the function back as it is
        flow = self.flow_of(module, wrapper)
        if flow is None or any(isinstance(one, ast.Name) and one.id == wrapped and not isinstance(module.parent.get(id(one)), ast.Call)
                               for one in module.nodes_below(wrapper, ast.Name)):
            return []                       # it gives the function away: thread, executor
        common = None
        for call in module.nodes_below(wrapper, ast.Call):
            if not (isinstance(call.func, ast.Name) and call.func.id == wrapped):
                if any(isinstance(one, ast.Name) and one.id == wrapped for one in call.args):
                    return []
                continue
            if flow.is_deferred(call):
                return []
            if not flow.reachable(call):
                continue
            facts = self._facts_of_guards(flow, flow.guards(call), source, module.path) + self._asked_by_calls(module, wrapper, flow, call)
            names = dict(given, **self._names_of_wrapper(wrapper, call, parameters[1:] if method else parameters))
            facts = self._renamed([one for one in facts if self._parameters_only(flow, one.test)], names, module.path)
            facts += self._of_put_in(module, flow, call, parameters[1:] if method else parameters)
            marks = {(same_text(one.test), one.positive): one._replace(source=source) for one in facts}
            common = marks if common is None else {name: one for name, one in common.items() if name in marks}
        return list((common or {}).values())

    @staticmethod
    def _of_put_in(module, flow, call, parameters):
        """order = find(pk); if order is None: raise ...; return view(request, order): what the wrapper asked about a value of its own."""
        found = []
        for argument, parameter in zip(call.args, parameters):
            if isinstance(argument, ast.Starred):
                break
            if not isinstance(argument, ast.Name) or [one.kind for one in flow.every_definition(argument.id)] != ["assign"]:
                continue
            change = _Rename({argument.id: ast.Name(id=parameter, ctx=ast.Load())}, lambda node: None)
            for guard in flow.guards(call):
                test = as_test(guard)
                if test is not None and flow_module.path_names(test) == {argument.id}:
                    test, positive = one_form(test, guard.positive)
                    found.append(Fact(change.visit(copy.deepcopy(test)), positive, "", module.path, getattr(guard.test, "lineno", 0)))
        return found

    def wrapper_of(self, module, decorator):
        """(inner function that calls the wrapped one, name of the wrapped one); (None, "") when the decorator can give another
        function back; None when there is no such inner function."""
        wrapper, wrapped, places = None, None, set()
        for outer in [decorator] + [one for one in module.functions if self._inside(module, one, decorator)]:
            names = [one.arg for one in outer.args.posonlyargs + outer.args.args]
            for inner in module.functions:
                if module.function_of(inner) is not outer or not names:
                    continue
                for call in module.nodes_below(inner, ast.Call):
                    if isinstance(call.func, ast.Name) and call.func.id in names and module.function_of(call) is inner:
                        wrapper, wrapped = inner, call.func.id
                        places.add(inner.lineno)
        if wrapper is None:
            return None
        if len(places) > 1:                 # if settings.OPEN: def inner ... else: def inner ...
            return None, ""
        chain, outer = [wrapper], module.function_of(wrapper)
        while outer is not None:            # def at_most(limit): def deco(view): def inner(...): each one gives the next one back, always
            names = {one.name for one in chain}
            if any(isinstance(one.ctx, ast.Store) and one.id in names for one in module.scope_nodes(outer, ast.Name)) or any(
                    one.value is not None and not any(self._is_wrapper(one.value, inner) for inner in chain) for one in module.scope_nodes(outer, ast.Return)):
                return None, ""
            chain.append(outer)
            outer = module.function_of(outer) if outer is not decorator else None
        return wrapper, wrapped

    @staticmethod
    def _is_wrapper(value, wrapper):
        if isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id == wrapper.name:
            return True                     # return deco(view)
        while isinstance(value, ast.Call) and value.args:       # wraps(view)(wrapper), update_wrapper(wrapper, view)
            if any(isinstance(one, ast.Name) and one.id == wrapper.name for one in value.args):
                return True
            value = value.func
        return isinstance(value, ast.Name) and value.id == wrapper.name

    @staticmethod
    def _inside(module, function, outer):
        above = module.function_of(function)
        while above is not None:
            if above is outer:
                return True
            above = module.function_of(above)
        return False

    @staticmethod
    def _parameters_only(flow, test):
        """Names of the condition are parameters nobody gave another value, args[0], or names from outside."""
        for name in flow_module.path_names(test):
            every = flow.every_definition(name)
            if every and any(one.kind != "param" for one in every):
                return False
        return True

    @staticmethod
    def _names_of_wrapper(wrapper, call, parameters):
        """{name in the wrapper: expression in the function it wraps}"""
        def name(text):
            return ast.Name(id=text, ctx=ast.Load())
        own = [one.arg for one in wrapper.args.posonlyargs + wrapper.args.args]
        star = wrapper.args.vararg.arg if wrapper.args.vararg else None
        names, place = {}, 0
        for argument in call.args:
            if isinstance(argument, ast.Starred):
                if isinstance(argument.value, ast.Name) and argument.value.id == star:
                    for number, parameter in enumerate(parameters[place:]):
                        names["{}[{}]".format(star, number)] = name(parameter)
                break
            if isinstance(argument, ast.Name) and place < len(parameters) and argument.id in own:
                names[argument.id] = name(parameters[place])
            place += 1
        for word in call.keywords:
            if word.arg and isinstance(word.value, ast.Name) and word.arg in parameters:
                names[word.value.id] = name(word.arg)
        return names

    def _asked_by_calls(self, module, function, flow, node):
        """Facts of functions that surely ran before the node and come back only when their condition holds: check_staff(request)."""
        found = []
        for call in flow.nodes(ast.Call):
            if call is node or flow.is_deferred(call) or not flow.reachable(call) or not reaches(flow, call, node):
                continue
            targets = self.engine.targets(module, call, function)
            if len(targets) != 1 or not always_after(flow, [call], node):
                continue
            owner, target = targets[0]
            if isinstance(target, ast.AsyncFunctionDef) and not isinstance(module.parent.get(id(call)), ast.Await) or target.decorator_list and any(
                    end_of_name(one) not in ("staticmethod", "classmethod") for one in target.decorator_list):
                continue
            names = self._names_for(call, target, False, owner.class_of(target) is not None)
            if names is None:
                continue
            for fact in self._renamed(self.leaving(owner, target), names, owner.path):
                if self._stays(flow, fact.test, call, node):
                    found.append(fact._replace(test=self._unfold(flow, fact.test, call), source=target.name + "()"))
        return found

    def _stays(self, flow, test, first, node):
        """Nothing between the two places can change what the condition reads. first None: from the start of the function."""
        reads = []
        flow_module.reads_of_expression(test, "content", reads)
        memory = flow.memory()
        for event in memory.events:
            if event.node is first or event.node is node or first is not None and not reaches(flow, first, event.node):
                continue
            if event.node is not None and flow_module.inside(event.node, node, flow.parent) or not reaches(flow, event.node, node):
                continue
            if first is not None and flow_module.inside(first, event.node, flow.parent):
                continue
            if any(memory.changes(event, read) for read in reads):
                return False
        return True

    # ---- classes of views

    def of_permissions(self, names, request):
        """Facts of a list of permission classes: all of them have to say yes."""
        found = []
        for name in names or ():
            if name is None or " | " in name:
                continue
            if name in LIBRARY_FACTS:
                for text in LIBRARY_FACTS[name]:
                    change = _Rename({"request": ast.Name(id=request, ctx=ast.Load())}, lambda node: None)
                    found.append(Fact(change.visit(parsed(text)), True, "permission " + name.rsplit(".", 1)[-1], "", 0))
                continue
            info = self.model.class_info(name)
            method = info.methods.get("has_permission") if info is not None else None
            owner = self.engine.module(method.file) if method is not None and getattr(method, "file", None) else None
            definition = self._own_def(owner, method.node) if owner is not None else None
            if definition is None or len(definition.args.args) < 3:
                continue
            _, asked, view = [one.arg for one in definition.args.args[:3]]
            names_there = {asked: ast.Name(id=request, ctx=ast.Load()), view: ast.Name(id="self", ctx=ast.Load())}
            found += [one._replace(source="permission " + info.short_name)
                      for one in self._renamed(self.true_facts(owner, definition), names_there, owner.path)]
        return found

    def _of_found_object(self, module, function, flow, node):
        """order = self.get_object() of a REST view: has_object_permission() of every permission class has said yes to it."""
        owner_class = module.class_of(function)
        info = self.model.class_info(owner_class, file=module.path) if owner_class is not None else None
        if info is None or not self.model.is_subclass(info, "rest_framework.generics.GenericAPIView") or info.unknown_base or self.model.subclasses(info) or any(
                getattr(info.methods.get(name), "file", None) for name in ("get_object", "get_permissions", "check_object_permissions", "permission_denied", "initial")) or (
                    function.name not in VIEW_HANDLERS | REST_ACTIONS) or function.decorator_list or self.is_opened(info, "permission_classes") or self.is_run_by_its_class(info, function):
            return []
        view = self.model.django.view(info)
        found = []
        for made in flow.nodes(ast.Assign):
            name = made.targets[0]
            if not (isinstance(name, ast.Name) and isinstance(made.value, ast.Call) and ast.unparse(made.value) == "self.get_object()" and len(flow.every_definition(name.id)) == 1
                    and always_after(flow, [made.value], node)):
                continue
            for permission in view.permissions or () if view is not None and view.permissions_source in ("own", "inherited", "default") else ():
                asked = self.model.class_info(permission) if permission and " | " not in permission else None
                method = asked.methods.get("has_object_permission") if asked is not None else None
                owner = self.engine.module(method.file) if getattr(method, "file", None) else None
                definition = self._own_def(owner, method.node) if owner is not None else None
                if definition is None or len(definition.args.args) != 4:
                    continue
                _, request, itself, row = [one.arg for one in definition.args.args]
                names = {request: parsed("request"), itself: parsed("self"), row: ast.Name(id=name.id, ctx=ast.Load())}
                facts = self._renamed(self.true_facts(owner, definition), names, owner.path)
                found += [one._replace(source="permission " + asked.short_name) for one in facts if self._stays(flow, one.test, made.value, node)]
        return found

    def of_class(self, module, function, owner_class):
        """Facts about self and the request when the framework calls a method of a view."""
        info = self.model.class_info(owner_class, file=module.path)
        if info is None or not any(self.model.is_subclass(info, base) for base in VIEW_BASES):
            return []
        name, found = function.name, []
        rest = self.model.is_subclass(info, "rest_framework.views.APIView")
        actions = [one for one in function.decorator_list if end_of_name(one) == "action"]
        if actions and self.is_opened(info, ACTIONS):
            return []                       # as_view({"get": "all"}): only the router gives the view the options of @action
        if not (name in VIEW_HANDLERS or rest and (name in REST_ACTIONS or name in AFTER_CHECKS or actions)):
            return []
        below = [one for one in self.model.subclasses(info) if not self._has_own(one, info, name)]
        if any(set(one.own_attributes) & {"permission_classes", "permission_required", "test_func"} or set(one.own_methods) & {
                "get_permissions", "check_permissions", "initial", "dispatch", "test_func", "get_test_func", "has_permission", "handle_no_permission"}
               for one in below) or self.is_opened(info, "permission_classes") or self.is_run_by_its_class(info, function):
            return []
        if rest and all(self._goes_on(info, hook) for hook in ("initial", "check_permissions", "permission_denied")):
            view = self.model.django.view(info)
            permissions = view.permissions if view is not None and view.permissions_source in ("own", "inherited", "default") else None
            if actions and isinstance(actions[0], ast.Call):
                for word in actions[0].keywords:
                    if word.arg == "permission_classes":
                        permissions = [self._dotted(one, module.path) for one in getattr(word.value, "elts", ())]
            if not info.unknown_base:
                for fact in self.of_permissions(permissions, "request"):
                    found.append(fact if fact.file else fact._replace(file=view.file if view is not None else module.path, line=view.line if view is not None else 0))
        if name in VIEW_HANDLERS and name not in ("options", "trace"):
            methods = ("GET", "HEAD") if name == "get" else (name.upper(),)
            if name not in ("post", "delete") and not self._is_called(name) and not self._is_same_method(info, self.model.subclasses(info), name):          # ProcessFormView.put() calls post(), post() may call get() or delete()
                found.append(Fact(parsed("request.method in {!r}".format(methods)), True, name + "() of the view", module.path, function.lineno))
        found += self._of_dispatch(info, rest)
        return found

    @staticmethod
    def _has_own(info, above, name):
        """The class below (or one between the two) has its own method of this name."""
        for one in info.mro:
            if getattr(one, "name", None) == above.name:
                return False
            if name in getattr(one, "own_methods", {}):
                return True
        return False

    def is_opened(self, info, option):
        """V.as_view(permission_classes=...): the url gives the view, or one below it, another value of the option."""
        if self._opened is None:
            self._opened = set()
            for file in self.model.files:
                text = self.model.source(file) or ""
                module = self.engine.module(file) if "as_view(" in text and ("as_view({" in text or "_class" in text or "**" in text or "_required" in text or "test_func" in text) else None
                for call in module.nodes_below(module.tree, ast.Call) if module is not None else ():
                    if end_of_name(call) == "as_view" and isinstance(call.func, ast.Attribute) and (call.keywords or call.args):
                        is_named = isinstance(call.func.value, (ast.Name, ast.Attribute))
                        name = self._dotted(call.func.value, file) if is_named else None
                        name = (name or end_of_name(call.func.value)).rsplit(".", 1)[-1] if is_named else ANY_VIEW
                        words = {"permission_classes" if word.arg in DECIDES_ACCESS else word.arg for word in call.keywords} | ({ACTIONS} if call.args else set())
                        self._opened |= {(name, word) for word in words}
                if re.search(r"^(?!\s*(?:self|cls)\.).*\w\.permission_classes\s*=(?!=)", text, re.MULTILINE) and not is_test_file(file):
                    self._opened.add((ANY_VIEW, "permission_classes"))
        names = [one.short_name for one in [info] + self.model.subclasses(info)] + [ANY_VIEW]
        return any((name, word) in self._opened for name in names for word in (option, None))

    def is_run_by_its_class(self, info, function):
        """self.list(request) in an action with other permissions, super().get(request) of a class below, V.get(self, request): the
        framework is not the only one that calls the method."""
        below = self.model.subclasses(info)
        for one in [above for above in info.mro if getattr(above, "file", None)] + below:
            for method in one.own_methods.values():
                for call in ast.walk(method.node) if getattr(method, "node", None) is not None and method.node.lineno != function.lineno else ():
                    if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == function.name and (
                            isinstance(call.func.value, ast.Name) and call.func.value.id == "self" or one in below and end_of_name(call.func.value) == "super"):
                        return True
        text = re.compile(r"\b{}\.{}\(\s*self\b".format(info.short_name, function.name))
        return any(text.search(self.model.source(file) or "") for file in self.model.files_with(info.short_name))

    def is_run_by_the_framework_only(self, info, function, facts=()):
        """The checks of the class surely ran before the method: the class is only opened by the urls, nothing in its family runs the method
        or gives the request another user, no class below it puts something in front."""
        mark = (info.name, function.name, tuple(sorted({name for fact in facts for name in attributes_of(fact.test)})))
        if mark not in self._framework:
            self._framework[mark] = self._is_run_by_the_framework_only(info, function.name, function.lineno, set(mark[2]))
        return self._framework[mark]

    def _is_run_by_the_framework_only(self, info, name, line, read):
        below = self.model.subclasses(info)
        if any(len(one.bases) > 1 for one in below):
            return False
        family = [one for one in info.mro if getattr(one, "file", None)] + below
        for one in family:
            for method in one.own_methods.values():
                definition = getattr(method, "node", None)
                for node in ast.walk(definition) if definition is not None else ():
                    if isinstance(node, ast.Attribute) and node.attr == name and end_of_name(node.value) in ("self", "super") and (
                            method.name != name or one in below) or isinstance(node, ast.Name) and node.id in ("getattr", "setattr") and method.name in RUNS_BEFORE:
                        return False
                    if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store) and (node.attr in ("permission_classes", "serializer_class") or node.attr in read and is_request(node)):
                        return False
                    if isinstance(node, ast.Call) and method.name in RUNS_BEFORE and self._gives_another_value(method, definition, node, read):
                        return False
        return all(self._is_only_opened(one.short_name) for one in [info] + below)

    def _gives_another_value(self, method, definition, call, read):
        """sign_in(request) puts another user into the request."""
        owner = self.engine.module(method.file)
        call = own_node(owner, call) if owner is not None else None
        definition = self._own_def(owner, definition)
        if call is None or definition is None or not any(map(is_request, call.args)):
            return False
        return any(isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store) and node.attr in read for _module, target in self.engine.targets(owner, call, definition) for node in ast.walk(target))

    def _is_only_opened(self, name):
        """The program names the class only to import it, to put it into the urls (as_view(), register()) and to write a class below it."""
        if name not in self._only_opened:
            self._only_opened[name] = all(self._is_only_opened_in(path, name) for path in self.model.files_with(name) if not is_test_file(path))
        return self._only_opened[name]

    def _is_only_opened_in(self, path, name):
        module = self.engine.module(path)
        if module is None:
            return not path.endswith(".py")
        if re.search(r"\bas +\w+", "".join(line for line in module.source.split("\n") if re.search(r"\bimport\b.*\b{}\b".format(name), line))) and re.search(r"\b{} +as\b".format(name), module.source):
            return False                    # another name of it is not followed
        for node in module.nodes_below(module.tree, ast.Name, ast.Attribute):
            if (node.id if isinstance(node, ast.Name) else node.attr) != name:
                continue
            above = module.parent.get(id(node))
            if isinstance(above, ast.ClassDef):
                if module.function_of(above) is not None:
                    return False
                continue
            if isinstance(above, ast.Attribute) and above.attr == "as_view":
                call = module.parent.get(id(above))
                around = module.parent.get(id(call))
                if isinstance(call, ast.Call) and not (isinstance(around, ast.Call) and around.func is call):
                    continue
            if isinstance(above, ast.Call) and above.func is not node and end_of_name(above) in ("register", "super"):
                continue
            return False
        return True

    @staticmethod
    def _goes_on(info, name):
        """The class has no method of its own with this name, or that one surely calls the method above it."""
        for above in info.mro:
            method = above.own_methods.get(name) if getattr(above, "file", None) else None
            if method is None:
                continue
            calls = [one.lineno for one in method.node.body if isinstance(one, (ast.Expr, ast.Return, ast.Assign)) and isinstance(one.value, ast.Call) and isinstance(
                one.value.func, ast.Attribute) and one.value.func.attr == name and end_of_name(one.value.func.value) == "super"]
            if not calls or any(isinstance(one, ast.Return) and one.lineno < calls[0] for one in ast.walk(method.node)):
                return False
        return True

    @staticmethod
    def _is_same_method(info, below, name):
        """post = get"""
        return any(isinstance(getattr(value, "value", None), ast.Name) and value.value.id == name for one in list(info.mro) + below for value in getattr(one, "own_attributes", {}).values())

    def _is_called(self, name):
        """self.get(request) somewhere: the handler runs for another method too."""
        if name not in self._handler_calls:
            pattern = re.compile(r"\b(?:self|super\(\))\.{}\(\s*(?:self\.)?request\b".format(name))
            self._handler_calls[name] = any(pattern.search(self.model.source(file) or "") for file in self.model.files)
        return self._handler_calls[name]

    def _of_dispatch(self, info, rest):
        """What dispatch() (initial() of a REST view) of the classes above has asked before it goes on to the handler."""
        found = []
        for above in info.mro:
            name = getattr(above, "name", None)
            if name in VIEW_BASES:
                break                       # class V(View, LoginRequiredMixin): the dispatch() of View does not go on to the mixin
            if name in LIBRARY_FACTS and getattr(above, "file", None) is None and not rest:
                found += [Fact(parsed(text), True, name.rsplit(".", 1)[-1], info.file, info.line) for text in LIBRARY_FACTS[name]]
            if name == "django.contrib.auth.mixins.UserPassesTestMixin":
                method = info.methods.get("test_func") if not getattr(info.methods.get("get_test_func"), "file", None) else None
                owner = self.engine.module(method.file) if method is not None and getattr(method, "file", None) else None
                definition = self._own_def(owner, method.node) if owner is not None else None
                if definition is not None:
                    found += [one._replace(source="test_func()", test=request_of_view(one.test)) for one in self.true_facts(owner, definition)]
            if name == "django.contrib.auth.mixins.PermissionRequiredMixin":
                asked = info.attributes.get("permission_required")
                value = constant_of(asked.value) if asked is not None and asked.value is not None else None
                if value is not None and isinstance(value[0], str) and not getattr(info.methods.get("has_permission"), "file", None):
                    found.append(Fact(parsed("request.user.has_perm({!r})".format(value[0])), True, "permission_required", info.file, info.line))
            for hook in ("dispatch", "initial") if rest else ("dispatch",):
                method = getattr(above, "own_methods", {}).get(hook)
                if method is None or above.unknown_base:
                    continue
                owner = self.engine.module(method.file)
                definition = self._own_def(owner, method.node)
                flow = self.flow_of(owner, definition) if definition is not None else None
                if flow is None:
                    continue
                if hook == "initial":
                    facts = [one._replace(test=request_of_view(one.test)) for one in self.leaving(owner, definition)]
                else:
                    facts = self._at_super(owner, definition, flow, hook)
                found += [one._replace(source="{}.{}()".format(above.short_name, hook)) for one in facts if not (rest and hook == "dispatch" and asks_user(one))]
            method = getattr(above, "own_methods", {}).get("dispatch")
            calls = [one for one in ast.walk(method.node) if isinstance(one, ast.Call) and end_of_name(one) == "dispatch"] if method is not None and getattr(above, "file", None) else ()
            if method is not None and getattr(above, "file", None) and (not calls or any(end_of_name(getattr(one.func, "value", None)) != "super" or one.func.value.args and end_of_name(one.func.value.args[0]) != above.short_name for one in calls)):
                break                       # it does not go on to the classes behind it
        return found

    # ---- middleware

    def of_middleware(self, module, function, owner_class):
        """What every request has passed before the view runs. Only for a function or a class the urls open."""
        parameters = [one.arg for one in function.args.posonlyargs + function.args.args]
        if owner_class is not None and function.name not in VIEW_HANDLERS or len(parameters) <= (owner_class is not None) or not self._middleware():
            return []
        decorators = function.decorator_list + (owner_class.decorator_list if owner_class is not None else [])
        if any("login_not_required" in ast.unparse(one) for one in decorators):
            return []
        info = self.model.class_info(owner_class, file=module.path) if owner_class is not None else self.model.function_info(function, module.path)
        name = getattr(info, "name", "") if owner_class is not None else getattr(info, "dotted", "")
        if not name or name not in {url.view for url in self.model.django.urls}:
            return []
        short = name.rsplit(".", 1)[-1]
        opened = re.compile(r"login_not_required\([^\n]*\b{}\b".format(re.escape(short)))       # path("a", login_not_required(views.pay))
        if any(opened.search(self.model.source(file) or "") for file in self.model.files_with(short)):
            return []
        rest = owner_class is not None and self.model.is_subclass(info, "rest_framework.views.APIView")
        change = _Rename({"request": ast.Name(id=parameters[owner_class is not None], ctx=ast.Load())}, lambda node: None)
        return [fact._replace(test=change.visit(copy.deepcopy(fact.test))) for fact in self._middleware() if not (rest and asks_user(fact))]

    def _middleware(self):
        if self._passed is None:
            self._passed, listed = [], []
            django = self.model.django
            for value in django.setting("MIDDLEWARE") if "MIDDLEWARE" in "".join(self.model.source(file) or "" for file in django.settings_files) else ():
                names = [constant_of(one) for one in getattr(value.node, "elts", ())]
                listed.append({one[0]: value for one in names if one is not None})
            if any(re.search(r"\bMIDDLEWARE\.(remove|pop|clear)\b", self.model.source(file) or "") for file in django.settings_files):
                listed = []
            for name in listed[0] if listed else ():
                if not all(name in one for one in listed) or not isinstance(name, str):
                    continue
                self._passed = [fact for fact in self._passed if not self._puts_in_request(name, fact)]
                place = listed[0][name]
                if name == "django.contrib.auth.middleware.LoginRequiredMiddleware":
                    self._passed.append(Fact(parsed("request.user.is_authenticated"), True, "LoginRequiredMiddleware", place.file, place.line))
                    continue
                info = self.model.class_info(name)
                method = info.own_methods.get("__call__") if info is not None else None
                owner = self.engine.module(method.file) if method is not None else None
                definition = self._own_def(owner, method.node) if owner is not None else None
                flow = self.flow_of(owner, definition) if definition is not None else None
                if flow is None or [one.arg for one in definition.args.args][1:2] != ["request"]:
                    continue
                self._passed += [one._replace(source=info.short_name) for one in self._at_super(owner, definition, flow, "get_response", "self")
                                 if flow_module.path_names(one.test) == {"request"}]
        return self._passed

    def _puts_in_request(self, name, fact):
        """A middleware behind the one that asked gives request.user another value."""
        info = self.model.class_info(name)
        if info is None or not getattr(info, "file", None):
            return not name.startswith("django.") and bool(re.search(r"auth|user|login|hijack|imperson|token|jwt|sso|session", name, re.IGNORECASE))
        read = {part.attr for part in ast.walk(fact.test) if isinstance(part, ast.Attribute)}
        text = self.model.source(info.file) or ""
        return "setattr(request" in text or any(re.search(r"\brequest\.{}\s*=(?!=)".format(one), text) for one in read)

    def _at_super(self, module, function, flow, name, of="super"):
        """Facts at every call super().name(...); of="self": at every self.name(...)."""
        common = None
        for call in flow.nodes(ast.Call):
            if isinstance(call.func, ast.Attribute) and call.func.attr == name and (isinstance(call.func.value, ast.Call) or of == "self") and end_of_name(call.func.value) == of \
                    and flow.reachable(call):
                facts = self._facts_of_guards(flow, flow.guards(call), name, module.path) + self._asked_by_calls(module, function, flow, call)
                facts = [one._replace(test=request_of_view(one.test)) for one in facts if self._own_parameters(flow, one.test)]
                marks = {(same_text(one.test), one.positive): one for one in facts
                         if flow_module.path_names(one.test) <= {"request", "self"}}
                common = marks if common is None else {mark: one for mark, one in common.items() if mark in marks}
        return list((common or {}).values())

    # ---- callers

    def of_callers(self, module, function):
        """Facts that hold in every call of the function: what the caller has asked, what it gives. [] unless all callers are proven to
        be known. Tests do not count as callers when other code calls the function too."""
        info = self.model.function_info(function, module.path)
        if info is None or self.is_public(module, function):
            return []
        sites, unknown = self.all_callers(info)
        if unknown or not sites or len(sites) > CALLERS_READ:
            return []
        real = [site for site in sites if not is_test_file(site.file)]
        if not real:
            return []
        defaults = flow_module.parameter_defaults(function.args)
        common, given, where = None, set(), []
        for site in real:
            owner = self.engine.module(site.file)
            call = own_node(owner, site.node) if owner is not None else None
            if call is None:
                return []
            scope = owner.function_of(call)
            flow = self.flow_of(owner, scope if scope is not None else owner.tree)
            names = self._names_for(call, function, False, info.cls is not None)
            if flow is None or names is None or flow.is_deferred(call):
                return []
            where.append("{}()".format(scope.name) if scope is not None else site.file)
            back = [(same_text(self._unfold(flow, value, call)), parameter) for parameter, value in names.items() if not isinstance(value, ast.Constant)]
            asked = self._facts_of_guards(flow, flow.guards(call), "", owner.path, call)
            if scope is not None and scope is not function:
                asked += [one for one in self.on_entry(owner, scope) if self._names_kept(flow, one.test) and self._stays(flow, one.test, None, call)]
            facts = []
            for one in asked:
                change = _Back(dict(back))
                test = change.visit(copy.deepcopy(one.test))
                if not change.failed and flow_module.path_names(test):
                    facts.append(one._replace(test=test))
            for parameter in defaults if len(defaults) else ():
                value = names.get(parameter)
                given |= {parameter} if value is not None else set()
                facts += self._value_facts(owner, flow, parameter, value if value is not None else defaults[parameter], call)
            for parameter, value in names.items():
                if parameter not in defaults:
                    given.add(parameter)
                    facts += self._value_facts(owner, flow, parameter, value, call)
            marks = {(same_text(one.test), one.positive): one for one in facts if not (one.source == GIVEN and _name_of(one) not in names and _name_of(one) not in defaults)}
            common = marks if common is None else {mark: one for mark, one in common.items() if mark in marks}
            if not common:
                return []
        told = "the only caller {}".format(where[0]) if len(real) == 1 else "every caller ({})".format(len(real))
        told += " outside of the tests" if len(real) != len(sites) else ""
        return [one._replace(source=told) for one in common.values() if one.source != GIVEN or _name_of(one) in given]

    def all_callers(self, info):
        """(call sites, "" or why there can be more). A class that is given away as a value can be created anywhere."""
        if self.is_hook(info):
            return [], "{} is called by a library".format(info.name)
        below = self.model.subclasses(info.cls) if info.cls is not None and info.name == "__init__" else []
        names = [info.cls.short_name] + [one.short_name for one in below] if info.cls is not None and info.name == "__init__" else [info.name]
        if any(self._is_common(name) for name in names):
            return [], "{} is called in too many places".format(info.name)      # get(), save(): reading them all takes seconds and proves nothing
        sites = []
        for site in [site for name in dict.fromkeys(names) for site in self.model.calls_named(name)] + self._super_calls(below):
            targets = [info] if _is_call_of_its_own_class(site, info) else self.model.resolve_call(site.node, site.file)
            if info in targets:
                sites.append(site)
            elif not targets and self._is_same_by_path(site, info):
                return sites, "{} is imported under another path".format(info.name)
            elif not targets and self.model.types.callee_unknown(site.node, site.file) and self._can_call(site.node, site.file, info):
                return sites, "not every caller of {} is known".format(info.name)
        if not sites:
            return sites, "no caller of {} is known".format(info.name)
        if any(end_of_name(one) not in HARMLESS_DECORATORS for one in info.node.decorator_list):
            return sites, "a decorator can give {} to other code".format(info.name)
        if self._function_is_given_away(info):
            return sites, "{} is passed on as a value".format(info.name)
        if info.name == "__init__" and info.cls is not None and any(self.is_class_given_away(name) for name in names):
            return sites, "{} is passed on as a value".format(info.cls.short_name)
        if info.name != "__init__" and self._is_named_in_a_text(info):
            return sites, "{} is named in a text".format(info.name)
        if any(re.search(r"\b{}\b".format(re.escape(name)), text) for name in names for text in self._scripts() if name in text):
            return sites, "{} is named in a script without .py".format(info.name)
        return sites, ""

    def _scripts(self):
        """The texts of tools/merge-changelogs, bin/send: Python without the ending .py, that the model does not read."""
        if self._script_texts is None:
            root = self.model.project.root
            listing = run_git(["grep", "--untracked", "-l", "-I", "-E", "-e", "^#!.*python", "--", ".", ":!*.py"], root) or ""
            self._script_texts = [_text(os.path.join(root, path)) for path in listing.split("\n") if path]
        return self._script_texts

    def runs_without_a_call(self, info):
        """What all_callers() says at its end, without a look at the calls: a decorator, a value or a text gives the function to others."""
        return any(end_of_name(one) not in HARMLESS_DECORATORS for one in info.node.decorator_list) or self._function_is_given_away(info) or self._is_named_in_a_text(info)

    def _is_same_by_path(self, site, info):
        """from shop.lib.pay import run, and the folder shop is the project itself: for the model it is a library, the end of the path tells.
        from pay import run, and only the running program knows that lib/ is on sys.path: the same."""
        try:
            found = self.model.resolve(site.node.func, site.file, function=site.function)
        except (AttributeError, KeyError, ValueError):
            return False
        path = re.sub(r"(/__init__)?\.py$", "", info.file).replace("/", ".")
        name, own = getattr(found, "name", "") or "", "{}.{}".format(path, info.cls.short_name if info.name == "__init__" and info.cls is not None else info.name)
        return ".{}".format(name).endswith("." + own) or "." in name and ".{}".format(own).endswith("." + name) and not self.model.modules.is_library_name(name.split("."))

    def is_hook(self, info):
        """A method a library calls by its name. Views, tasks and receivers need no word here: they are decorated or given away as a value."""
        if info.cls is None or info.name == "__init__":
            return False
        return bool(info.cls.bases) and (info.name in VIEW_HANDLERS or info.name in REST_ACTIONS or info.name.startswith(HOOK_PREFIXES)) or info.cls.unknown_base and not info.name.startswith("_") or any(
            not hasattr(one, "file") for one in self.model.overrides(info)) or self._is_method_of_a_field(info)

    def _is_method_of_a_field(self, info):
        """total = SerializerMethodField() and get_total(), price = Column() and render_price(): the library puts the name together from the field."""
        start, _line, field = info.name.partition("_")
        if start not in METHODS_OF_A_FIELD or not field:
            return False
        for place in (info.cls, *self.model.subclasses(info.cls)):
            for item in place.node.body if place.node is not None else ():
                target = item.targets[0] if isinstance(item, ast.Assign) else item.target if isinstance(item, ast.AnnAssign) else None
                if isinstance(target, ast.Name) and target.id == field and isinstance(item.value, ast.Call) and (start != "get" or end_of_name(item.value.func).endswith("MethodField")):
                    return True
        return False

    def _is_named_in_a_text(self, info):
        """getattr(order, "total"), list_display = ["total"], {{ order.total }}: the call is made by the name."""
        if info.name not in self._texts:
            word = re.compile(r"(?<![\w-]){}(?![\w-])".format(re.escape(info.name)))
            quoted = re.compile(r"""["'][\w.: ]*\b{}\b(?!\()[\w.]*["']""".format(re.escape(info.name)))
            told = any(quoted.search(text) for text in (self.model.source(file) or "" for file in self.model.files_with(info.name) if not is_test_file(file)))
            self._texts[info.name] = told, word
        told, word = self._texts[info.name]
        return told or info.cls is not None and any(word.search(text) for text in self._templates() if info.name in text)

    def _templates(self):
        if self._template_texts is None:
            root = self.model.project.root
            listing = run_git(["ls-files", "--cached", "--others", "--exclude-standard", "--", *TEMPLATE_FILES], root) or ""
            self._template_texts = [" ".join(TEMPLATE_CODE.findall(_text(os.path.join(root, path)))) for path in listing.split("\n") if path]
        return self._template_texts

    def _is_common(self, name):
        if name not in self._common:
            pattern, count = re.compile(r"\b{}\s*\(".format(re.escape(name))), 0
            texts = [self.model.source(file) or "" for file in self.model.files_with(name)]
            for text in texts if sum(text.count(name) for text in texts) > MAXIMUM_PLACES else ():      # to count the bare name takes a tenth of the time
                count += len(pattern.findall(text))
                if count > MAXIMUM_PLACES:
                    break
            self._common[name] = count > MAXIMUM_PLACES
        return self._common[name]

    def _super_calls(self, classes):
        """super().__init__() of the classes below: the other classes of the project cannot reach the constructor that way."""
        found = []
        for one in classes:
            method = one.own_methods.get("__init__")
            if method is not None:
                found += [site for site in self._own_calls(method) if end_of_name(site.node) == "__init__"]
        return found

    def _own_calls(self, method):
        return [CallSite(file=method.file, line=node.lineno, node=node, function=method) for node in ast.walk(method.node) if isinstance(node, ast.Call)]

    def _can_call(self, node, file, info):
        """row.save(1) never runs the function save() of a module: row is no module, nothing with this name is imported there."""
        function = node.func if isinstance(node, ast.Call) else node
        if info.cls is not None or not isinstance(function, ast.Attribute):
            return True
        root = function.value
        while isinstance(root, ast.Attribute):
            root = root.value
        if not isinstance(root, ast.Name):
            return not isinstance(root, (ast.Call, ast.Constant, ast.JoinedStr, ast.List, ast.Dict, ast.Set, ast.Tuple)) or end_of_name(root) in ("import_module", "__import__")
        if file not in self._imported:
            module = self.engine.module(file)
            self._imported[file] = None if module is None else {(one.asname or one.name).split(".")[0] for node in ast.walk(module.tree)
                                                                if isinstance(node, (ast.Import, ast.ImportFrom)) for one in node.names}
        return self._imported[file] is None or root.id in self._imported[file] or "*" in self._imported[file]

    def _function_is_given_away(self, info):
        mark = (info.name, info.cls is None)
        if mark not in self._given_functions:
            self._given_functions[mark] = any(self._gives_function(file, info) for file in self.model.passing(self.model.project.files_with(info.name)))
        return self._given_functions[mark]

    def _gives_function(self, file, info):
        """The function is used without a call: connect(name), Thread(target=name), {"key": name}."""
        module = self.engine.module(file)
        if module is None:
            return True
        for node in module.nodes_below(module.tree, ast.Name, ast.Attribute):
            if end_of_name(node) == info.name and isinstance(node.ctx, ast.Load) and (
                    info.cls is None or isinstance(node, ast.Attribute) or module.function_of(node) is None):
                above = module.parent.get(id(node))
                if not (isinstance(above, ast.Call) and above.func is node) and self._can_call(node, file, info):
                    return True
        return False

    def is_class_given_away(self, name):
        if name not in self._given_classes:
            self._given_classes[name] = any(self._gives_class(self.engine.module(file), name) for file in self.model.passing(self.model.project.files_with(name)))
        return self._given_classes[name]

    @staticmethod
    def _gives_class(module, name):
        """Another use of the class than a call, a type, a base, isinstance() and Class.name."""
        if module is None:
            return True
        types = set()
        for node in ast.walk(module.tree):
            for part in (getattr(node, "annotation", None), getattr(node, "returns", None), node.type if isinstance(node, ast.ExceptHandler) else None):
                types |= {id(one) for one in ast.walk(part)} if part is not None else set()
            if isinstance(node, ast.Call) and end_of_name(node) in ("isinstance", "issubclass", "cast") and node.args:
                types |= {id(one) for argument in node.args for one in ast.walk(argument) if isinstance(one, (ast.Name, ast.Attribute, ast.Tuple))}
        for node in module.nodes_below(module.tree, ast.Name, ast.Attribute):
            if end_of_name(node) == name and isinstance(node.ctx, ast.Load) and id(node) not in types:
                above = module.parent.get(id(node))
                if not (isinstance(above, ast.Call) and above.func is node or isinstance(above, ast.Attribute) or isinstance(above, ast.ClassDef) and node in above.bases):
                    return True
        return False

    def is_public(self, module, function):
        """A name other projects may call: the documentation names it, or a library has it and nothing in the path of the name is private."""
        if self.is_documented(function.name):
            return True
        owner = module.class_of(function)
        names = [function.name, owner.name if owner is not None else ""] + module.path[:-len(".py")].split("/")
        return self.is_library() and not any(name.startswith("_") and name != "__init__" for name in names)

    def is_documented(self, name):
        """A text of the project (.md, .rst) names the function as code: get_tree, `load`, load()."""
        if self._documented is None:        # one search for all names
            told = run_git(["grep", "-h", "-o", "-I", "-E", "-e", CODE_IN_TEXT_PATTERN, "--", "*.rst", "*.md"]) or ""
            self._documented = {one.strip("`.(") for one in told.splitlines()}
        return not name.startswith("_") and name in self._documented

    def is_library(self):
        """The project is installed into other projects: their code calls it, their settings count."""
        if self._is_library is None:
            root = self.model.project.root
            self._is_library = tells_library(lambda name: _text(os.path.join(root, name)))
        return self._is_library

    def _value_facts(self, module, flow, parameter, value, call):
        """What the value itself says: scale=2 -> scale == 2; cache={} -> cache is not None."""
        name, file, line = ast.Name(id=parameter, ctx=ast.Load()), module.path, call.lineno
        nothing = ast.Compare(left=name, ops=[ast.Is()], comparators=[ast.Constant(value=None)])
        told = self.constant(file)(value)
        if told is not None:
            if told[0] is None:
                return [Fact(nothing, True, GIVEN, file, line)]
            found = [Fact(nothing, False, GIVEN, file, line)]
            if isinstance(told[0], (bool, int, str)):
                found.append(Fact(ast.Compare(left=name, ops=[ast.Eq()], comparators=[ast.Constant(value=told[0])]), True, GIVEN, file, line))
            return found
        return [Fact(nothing, False, GIVEN, file, line)] if self._never_none(module, flow, value) else []

    def _never_none(self, module, flow, value):
        if flow.nullness(value) == "not_none" or self._is_kept_object(module, flow, value):
            return True
        values = flow.possible_values(value)
        return bool(values) and all(self._is_object(module, flow, one) for one in values)

    def _is_kept_object(self, module, flow, value):
        """self, and self.cache when every assignment of the class gives it an object it creates."""
        root = value.value if isinstance(value, ast.Attribute) else value
        function = flow.node
        if not isinstance(root, ast.Name) or not isinstance(function, FUNCTION_KINDS) or module.class_of(function) is None:
            return False
        first = (function.args.posonlyargs + function.args.args)[:1]
        if not first or first[0].arg != root.id or any(end_of_name(one) == "staticmethod" for one in function.decorator_list) or len(flow.definitions(root)) != 1:
            return False
        if root is value:
            return True
        kind = self.model.type_of(value, module.path, function)
        owner = self.model.class_info(module.class_of(function), file=module.path)
        attribute = owner.attributes.get(value.attr) if owner is not None else None
        return kind is not None and kind.kind == "instance" and not kind.optional and attribute is not None and getattr(attribute, "annotation", None) is None \
            and isinstance(getattr(attribute, "value", None), ast.Call)

    def _is_object(self, module, flow, value):
        if value.nullness() == "not_none":
            return True
        node = value.node
        if value.kind != "expression" or not isinstance(node, ast.Call):
            return False                    # a, b = load(): the pair is an object, its parts can be None
        try:
            found = self.model.resolve(node.func, module.path)
        except (AttributeError, KeyError, ValueError):
            return False
        if found is not None and found.kind == "class":
            return True
        targets = self.engine.targets(module, node, flow.node)
        if not targets or any(target.decorator_list or isinstance(target, ast.AsyncFunctionDef) for _, target in targets):
            return False
        return all(self.engine.never_gives_none(owner, target) for owner, target in targets)

    # ---- all together

    def on_entry(self, module, function):
        mark = (module.path, function.lineno, function.col_offset)
        if mark in self._entry:
            return self._entry[mark]
        self._entry[mark] = []                  # a caller that is called by this function again adds nothing
        self._entry[mark] = with_weaker(self.around(module, function) or self.of_callers(module, function))
        return self._entry[mark]

    def around(self, module, function, of_class=True):
        """What middleware, the class and the decorators have asked before the function runs. of_class=False: only the decorators of the
        function itself, that nobody can go around."""
        owner_class = module.class_of(function) if of_class else None
        if self._is_generator(module, function):
            return []                           # its lines run when the rows are read
        found = self.of_middleware(module, function, owner_class) if of_class else []
        info = self.model.class_info(owner_class, file=module.path) if owner_class is not None and owner_class.decorator_list and function.name in VIEW_HANDLERS else None
        rest = info is not None and self.model.is_subclass(info, "rest_framework.views.APIView")
        is_left_out = info is not None and any("dispatch" in one.own_methods for one in self.model.subclasses(info))
        if owner_class is not None:
            found += self.of_class(module, function, owner_class)
            if function.name in VIEW_HANDLERS and not is_left_out:
                for decorator in owner_class.decorator_list:
                    if end_of_name(decorator) == "method_decorator" and isinstance(decorator, ast.Call) and decorator.args and any(
                            word.arg == "name" and constant_of(word.value) in (("dispatch",), (function.name,)) for word in decorator.keywords):
                        listed = decorator.args[0].elts if isinstance(decorator.args[0], (ast.List, ast.Tuple)) else decorator.args[:1]
                        for one in listed:
                            found = [fact for fact in found if self._passes(module, one, function, True, fact)] if len(listed) > 1 else found
                            found += [fact for fact in self.of_decorator(module, one, function, method=True) if not (rest and asks_user(fact))]
        for decorator in function.decorator_list:           # from the outside to the function: each one can put another value in
            is_method = end_of_name(decorator) == "method_decorator" and isinstance(decorator, ast.Call) and bool(decorator.args)
            inner = decorator.args[0] if is_method else decorator
            if end_of_name(inner) == "api_view":
                found = [fact for fact in found if not asks_user(fact)]
            if found:
                found = [fact for fact in found if self._passes(module, inner, function, is_method, fact)]
            found += self.of_decorator(module, inner, function, method=is_method)
        return found

    # ---- asked twice inside one function, or once more by the called function

    def _is_watched_in_tests(self, name):
        """A test puts its own function in place of the called one (a patch by its name, a stand-in class with a method of this name): it counts the
        calls, and one more call without the if breaks it."""
        if name not in self._watched:
            text = re.compile(r"""["'][\w.]*\b{0}["']|\bdef {0}\(|\.{0} *= """.format(re.escape(name)))
            self._watched[name] = any(is_test_file(file) and text.search(self.model.source(file) or "") for file in self.model.files_with(name))
        return self._watched[name]

    def _asked_again_by_callee(self, module, function, node):
        """if order.queue: push(order) -> push() itself starts with `if not order.queue: return`."""
        if not isinstance(node, ast.If) or node.orelse or len(node.body) != 1 or not isinstance(node.body[0], ast.Expr):
            return []
        call = node.body[0].value.value if isinstance(node.body[0].value, ast.Await) else node.body[0].value
        if not isinstance(call, ast.Call) or not all(_is_plain(one) for one in call.args + [word.value for word in call.keywords]):
            return []
        given = {name for one in call.args + [word.value for word in call.keywords] for name in attributes_of(one)}
        if any(map(self._is_property, given - attributes_of(node.test))):
            return []                           # push(order, self.keys): without the if the property works each time
        targets = self.engine.targets(module, call, function)
        if len(targets) != 1:
            return []
        owner, target = targets[0]
        first = next((one for one in target.body if not (isinstance(one, ast.Expr) and isinstance(one.value, ast.Constant))), None)
        if target.decorator_list or not isinstance(first, ast.If) or first.orelse or len(first.body) != 1 or not isinstance(
                first.body[0], ast.Return) or isinstance(first.body[0].value, ast.Call):
            return []
        names = self._names_for(call, target, False, owner.class_of(target) is not None)
        facts = self._renamed([Fact(first.test, False, target.name + "()", owner.path, first.lineno)], names or {}, owner.path)
        constant = self.constant(module.path)
        leaves = bool(facts) and verdict(facts[0].test, [(node.test, False)], constant) is True          # not asked here: it comes back at once
        if not leaves or verdict(facts[0].test, (), constant) is not None:
            return []
        entry = [(one.test, one.positive) for one in self.on_entry(owner, target)]
        if entry and verdict(first.test, entry, self.constant(owner.path)) is not None:
            return []                       # every caller has asked: that is told at the function, one finding for one defect
        if self._is_watched_in_tests(target.name) or _narrows_for(call, target, node.test, owner.class_of(target) is not None):
            return []
        return [Again(module.path, node.lineno, node.lineno, function, node, node.test, True, facts, "full", "callee")]

    def _asked_in_a_row(self, module, function, flow, node):
        """if number: a() / if number: b(), one right after the other, or with one or two lines in between that have nothing to do
        with the first body."""
        above = module.parent.get(id(node))
        block = next((part for _, part in ast.iter_fields(above) if isinstance(part, list) and node in part), []) if above is not None else []
        place = block.index(node) if node in block else 0
        between = []
        while place and len(between) < 2 and isinstance(block[place - 1], (ast.Assign, ast.AnnAssign)):
            place -= 1
            between.append(block[place])
        first = block[place - 1] if place else None
        if between and isinstance(first, ast.If) and not _are_apart(first.body, between):
            return []
        if not isinstance(node, ast.If) or not isinstance(first, ast.If) or first.orelse or node.orelse or not between and node.lineno != first.end_lineno + 1 or same_text(
                first.test) != same_text(node.test) or any(isinstance(one, (ast.Return, ast.Raise, ast.Continue, ast.Break)) for one in ast.walk(first)):
            return []
        names = {one.id: one for one in ast.walk(node.test) if isinstance(one, ast.Name)}
        if any(flow.definitions(one) != flow.definitions(names[one.id]) for one in ast.walk(first.test) if isinstance(one, ast.Name)) or any(
                isinstance(one, ast.Name) and isinstance(one.ctx, ast.Store) and one.id in names for part in first.body for one in ast.walk(part)):
            return []                       # the first body gives the name another value; in a loop that value reaches both questions
        if not all(flow_module.is_stable(guard) for guard in flow_module.atoms(node.test, True)) or not self._stays(flow, node.test, first.test, node.test):
            return []
        return [Again(module.path, node.lineno, node.lineno, function, node, node.test, True, [Fact(first.test, True, "the if above", module.path, first.lineno)], "full", "row")]

    def _asked_before(self, module, flow, node):
        """Conditions of this function that hold on every way to the node; what a type checker sees is left to it."""
        return [one._replace(source="line {}".format(one.line)) for one in self._facts_of_guards(flow, flow.guards(node.test), "", module.path, node.test)
                if not _is_type_question(one.test)]

    def checks(self, path, lines=None, here_only=False, with_callers=True):
        """[Again] of one file; lines: only conditions on these lines. here_only: the conditions an earlier line of the function decides;
        the callers, decorators and called functions are read only for them, to name the first place that decides. with_callers=False: a condition only
        the callers have decided is not wanted, so they too are read only to name the first place."""
        module = self.engine.module(path)
        if module is None or is_test_file(path) or MIGRATION_FILE_PATTERN.search(path):
            return []
        found = []
        for function in module.functions:
            tests = [node for node in module.scope_nodes(function, ast.If, ast.IfExp) if lines is None or node.lineno in lines]
            if tests and here_only:
                tests = self._decided_here(module, function, tests)
            if tests and not with_callers and not self.around(module, function) and not self._checks_of(module, function, tests, entry=[]):
                continue                        # who calls a function is the dearest question here
            if tests:
                found += self._checks_of(module, function, tests)
        return sorted(found, key=lambda one: one.line)

    def decided_around(self, path, lines=None):
        """[Again] for the conditions that the decorators, the classes of the view and its permission classes have decided; no caller is
        read. What a class asks counts only for a view that nobody but the framework runs. No middleware: which one runs is a matter of the settings."""
        module = self.engine.module(path)
        if module is None or is_test_file(path) or MIGRATION_FILE_PATTERN.search(path):
            return []
        found = []
        for function in module.functions:
            in_view = module.class_of(function) is not None
            tests = [node for node in module.scope_nodes(function, ast.If, ast.IfExp) if lines is None or node.lineno in lines] if in_view or function.decorator_list else []
            own = with_weaker(self.around(module, function, of_class=False)) if tests else []
            info = self.model.class_info(module.class_of(function), file=module.path) if tests and in_view else None
            entry = own + [fact for fact in with_weaker(self.around(module, function)) if "Middleware" not in fact.source] if info is not None else own
            flow = self.flow_of(module, function) if tests and (entry or info is not None) else None
            near = self.flow_of(module, function, hidden=False) if flow is not None else None
            for node in tests if near is not None else ():
                if not flow.reachable(node.test) or self._is_locked(near, node):
                    continue
                facts = [fact for fact in entry if self._names_kept(flow, fact.test) and self._stays(flow, fact.test, None, node.test)]
                facts += with_weaker(self._of_found_object(module, function, flow, node.test)) if info is not None else []
                facts = [fact._replace(test=request_of_view(fact.test)) for fact in facts] if in_view else facts
                again = [one for one in self._answered(module, function, flow, node, facts, in_view) if not self._is_spelled_out(module, one) and not is_in_a_row(module, node)]
                found += [one._replace(proof="full") for one in again if self._is_surely_asked(module, function, info, one)]
        return sorted(found, key=lambda one: one.line)

    def _is_surely_asked(self, module, function, info, again):
        """What the class asks counts when the framework alone runs the method; what a decorator of the method asks counts always."""
        if any(self._is_property(name) for fact in again.facts for name in attributes_of(fact.test) - (OF_THE_REQUEST if is_request(fact.test) else set())):
            return False
        if info is None or self.is_run_by_the_framework_only(info, function, again.facts):
            return True
        own = {same_text(request_of_view(fact.test)) for fact in with_weaker(self.around(module, function, of_class=False))}
        return all(same_text(fact.test) in own for fact in again.facts)

    def _is_property(self, name):
        """self.is_late may read the clock: asked twice, it can give two answers."""
        if name not in self._properties:
            text = re.compile(r"@property\s+def {}\b".format(re.escape(name)))
            self._properties[name] = any(text.search(self.model.source(file) or "") for file in self.model.files_with(name))
        return self._properties[name]

    def _decided_here(self, module, function, tests):
        tests = [node for node in tests if not _is_type_question(node.test)]
        flow = self.flow_of(module, function) if tests else None
        if flow is None:
            return []
        found, in_view = [], module.class_of(function) is not None
        for node in tests:
            facts = self._asked_before(module, flow, node) if flow.reachable(node.test) else []
            if in_view:
                facts = [fact._replace(test=request_of_view(fact.test)) for fact in facts]
            if facts and self._answered(module, function, flow, node, facts, in_view):
                found.append(node)
        return found

    def _checks_of(self, module, function, tests, entry=None):
        flow = self.flow_of(module, function)
        near = self.flow_of(module, function, hidden=False)
        if flow is None or near is None:
            return []
        entry = self.on_entry(module, function) if entry is None else entry
        in_view = module.class_of(function) is not None
        found = []
        for node in tests:
            if not flow.reachable(node.test):
                continue
            twice = self._asked_again_by_callee(module, function, node) or self._asked_in_a_row(module, function, flow, node)
            if twice:
                found += twice                 # both questions stand in one place, under a lock or not
                continue
            if self._is_locked(near, node):
                continue
            for proof, way in (("full", flow), ("near", near)):
                facts = [fact for fact in entry if self._names_kept(way, fact.test) and self._stays(way, fact.test, None, node.test)]
                facts += with_weaker(self._asked_by_calls(module, function, way, node.test) + self._of_found_object(module, function, way, node.test))
                if proof == "full" and not _is_type_question(node.test):
                    facts += self._asked_before(module, way, node)
                if in_view:
                    facts = [fact._replace(test=request_of_view(fact.test)) for fact in facts]
                again = self._answered(module, function, way, node, facts, in_view)
                again = [one for one in again if not self._is_spelled_out(module, one) and not is_in_a_row(module, node) and not (
                    any("caller" in fact.source for fact in one.facts) and (is_wanted_guard(one) or self._is_shared_guard(function, one)))]
                of_class = [one for one in again if in_view and any(OF_A_CLASS.search(fact.source) for fact in one.facts)]
                info = self.model.class_info(module.class_of(function), file=module.path) if of_class else None
                again = [one for one in again if one not in of_class or self._is_surely_asked(module, function, info, one)]
                if again:
                    found += [one._replace(proof="near" if is_access_test(one.test) and any("caller" in fact.source for fact in one.facts) else proof)
                              for one in again]
                    break
        return found

    @staticmethod
    def _names_kept(flow, test):
        for name in flow_module.path_names(test):
            every = flow.every_definition(name)
            if every and any(one.kind != "param" for one in every):
                return False
        return True

    @staticmethod
    def _is_locked(flow, node):
        """Inside of a transaction or a lock the question is asked again on purpose."""
        return may_be_locked(flow, node.test)

    @staticmethod
    def _is_shared_guard(function, again):
        """A public function with several callers asks for itself: the next caller may not have asked."""
        return not function.name.startswith("_") and any(fact.source.startswith("every caller") for fact in again.facts)

    @staticmethod
    def _is_spelled_out(module, again):
        """if on: ... elif not on: ... - the chain itself says so, the author writes the rest out for the reader."""
        above, first = module.parent.get(id(again.node)), None
        while isinstance(above, ast.If) and above.orelse and again.node in ast.walk(above) and above.orelse[0].col_offset == above.col_offset:
            first, above = above, module.parent.get(id(above))
        if first is None or not any(fact.file == module.path and first.lineno <= fact.line < again.line for fact in again.facts):
            return False
        turned, part = again.answer, module.parent.get(id(again.test))
        while part is not None and part is not again.node:
            turned = not turned if isinstance(part, ast.UnaryOp) and isinstance(part.op, ast.Not) else turned
            part = module.parent.get(id(part))
        return turned is True

    def _answered(self, module, function, flow, node, facts, in_view):
        if not facts:
            return []
        constant = self.constant(module.path)

        def ask(test):
            asked = self._unfold(flow, test, node.test)
            asked = request_of_view(asked) if in_view else asked
            if verdict(asked, (), constant) is not None:
                return None, []
            names = flow_module.path_names(asked)
            near = [fact for fact in facts if names & flow_module.path_names(fact.test)]
            for fact in near:
                answer = verdict(asked, [(fact.test, fact.positive)], constant)
                if answer is not None:
                    return answer, [fact]
            if len(near) > 1:
                answer = verdict(asked, [(fact.test, fact.positive) for fact in near[:6]], constant)
                if answer is not None:
                    return answer, near[:6]
            return None, []
        answer, used = ask(node.test)
        if answer is not None:
            end = node.end_lineno if isinstance(node, ast.IfExp) or answer is True or not node.orelse else node.body[-1].end_lineno
            return [Again(module.path, node.lineno, end, function, node, node.test, answer, used, "")]
        found = []
        for leaf in leaf_tests(node.test):
            if leaf is node.test:
                continue
            answer, used = ask(leaf)
            if answer is not None:
                found.append(Again(module.path, leaf.lineno, leaf.end_lineno, function, node, leaf, answer, used, ""))
        return found


def _are_apart(body, others):
    """No name or attribute one of them sets is met in the other: they can change places. A call can do anything."""
    def names(nodes, only_set):
        return {one.id if isinstance(one, ast.Name) else one.attr for node in nodes for one in ast.walk(node) if isinstance(one, (ast.Name, ast.Attribute))
                and (not only_set or isinstance(one.ctx, ast.Store))}
    if any(isinstance(one, (ast.Call, ast.Await)) for node in others for one in ast.walk(node)):
        return False
    return names(body, True).isdisjoint(names(others, False)) and names(others, True).isdisjoint(names(body, False))


def _text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as file:
            return file.read() or " "
    except OSError:
        return ""


def _name_of(fact):
    """The parameter a fact about a given value speaks of."""
    return fact.test.left.id if isinstance(fact.test, ast.Compare) and isinstance(fact.test.left, ast.Name) else ""


def _is_plain(node):
    """Reading it cannot fail or do anything when the condition in front of it is gone."""
    return isinstance(node, (ast.Constant, ast.Name)) or isinstance(node, ast.Attribute) and _is_plain(node.value)


def _is_type_question(test):
    """x is None, isinstance(x, A), a plain name: narrowing of a type checker answers it."""
    test = test.operand if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not) else test
    return isinstance(test, ast.Compare) and any(isinstance(one, (ast.Is, ast.IsNot)) for one in test.ops) or isinstance(test, ast.Call) and end_of_name(
        test) in ("isinstance", "issubclass", "callable", "hasattr")


OPPOSITE = {ast.Lt: ast.GtE, ast.LtE: ast.Gt, ast.Gt: ast.LtE, ast.GtE: ast.Lt}


def one_form(test, positive):
    """not (total <= 0) and total > 0 are written the same way. Not for a fraction: a value that is no number (nan) is neither below nor above it."""
    if not positive and isinstance(test, ast.Compare) and len(test.ops) == 1 and type(test.ops[0]) in OPPOSITE and not any(
            isinstance(part, ast.Constant) and isinstance(part.value, float) and not part.value.is_integer() for part in (test.left, test.comparators[0])):
        return ast.Compare(left=test.left, ops=[OPPOSITE[type(test.ops[0])]()], comparators=test.comparators), True
    return test, positive


class _Back(ast.NodeTransformer):
    """The expression the caller gives becomes the parameter: order.total -> total."""

    def __init__(self, names):
        self.names, self.failed = names, False

    def visit(self, node):
        if isinstance(node, ast.expr):
            name = self.names.get(same_text(node))
            if name is not None:
                return ast.Name(id=name, ctx=ast.Load())
        if isinstance(node, ast.Name) and node.id not in flow_module.PURE_FUNCTIONS:
            self.failed = True              # a name of the caller: the same word can mean another value here
        return self.generic_visit(node)


CODE_IN_TEXT_PATTERN = r"[A-Za-z0-9_]*[A-Za-z0-9]_[A-Za-z0-9_]+|[`.][A-Za-z_][A-Za-z0-9_]*|[A-Za-z_][A-Za-z0-9_]*\("
METHODS_OF_A_FIELD = {"get", "render", "value", "order", "filter", "prepare", "dehydrate", "hydrate"}   # get_total() of the field total: the library puts the name together
HOOK_PREFIXES = ("validate_", "clean_", "resolve_", "visit_", "do_", "handle_")       # name + field, type or command: put together by the library
ACCESS_PATTERN = re.compile(r"\b(user|account|member|auth\w*|perm\w*|is_staff|is_superuser|is_admin\w*|role\w*|owner\w*|token|login\w*|current_user|\w*scopes?|grant\w*)\b|has_perm|can_\w+|_perm")


def is_access_test(test):
    """The condition asks who the user is or what he may do: deleting it by mistake opens something."""
    return bool(ACCESS_PATTERN.search(ast.unparse(test)))


def tells_library(text_of):
    """By the files in the root of a project: it is packed for others and has no command of its own (a program is started, not imported)."""
    texts = {name: text_of(name) for name in ("setup.py", "setup.cfg", "pyproject.toml", "manage.py")}
    told = "".join(texts.values())
    return not texts["manage.py"] and "Private :: Do Not Upload" not in told and not COMMAND_PATTERN.search(told) and bool(
        texts["setup.py"] or "[metadata]" in texts["setup.cfg"] or "[build-system]" in texts["pyproject.toml"])


def attributes_of(test):
    return {node.attr for node in ast.walk(test) if isinstance(node, ast.Attribute)}


def asks_user(fact):
    """request.user of Django and of the REST framework are two users: the second one comes from the token."""
    return any(isinstance(one, ast.Attribute) and one.attr in ("user", "auth") for one in ast.walk(fact.test))


def is_request(value):
    """request.user, self.request.user: one object for the whole request."""
    return any(isinstance(one, ast.Name) and one.id == "request" or isinstance(one, ast.Attribute) and one.attr == "request" for one in ast.walk(value))


def is_read_of_request(value):
    """request.headers.get("X-Token"): what came with the request does not change between the decorator and the view."""
    return isinstance(value.func, ast.Attribute) and value.func.attr == "get" and len(value.args) == 1 and isinstance(value.args[0], ast.Constant) and isinstance(
        value.func.value, ast.Attribute) and value.func.value.attr in ("headers", "META", "GET", "POST", "COOKIES", "args", "form") and isinstance(
            value.func.value.value, ast.Name) and value.func.value.value.id == "request"


def is_in_a_row(module, node):
    """(["video"] if videos else []) + (["images"] if images else []): parts of one shape, each asks for itself."""
    above = module.parent.get(id(node))
    while isinstance(above, ast.BinOp) and isinstance(module.parent.get(id(above)), ast.BinOp):
        above = module.parent.get(id(above))
    return isinstance(node, ast.IfExp) and isinstance(above, (ast.BinOp, ast.List, ast.Tuple, ast.Dict)) and sum(isinstance(one, ast.IfExp) for one in ast.walk(above)) > 1


def is_wanted_guard(again):
    """The callers have asked, and the function keeps the question on purpose: it only raises then (a safety net), or it asks an
    attribute for None, which a type checker needs to read the rest of the function."""
    node, answer = again.node, again.answer
    closed = [] if not isinstance(node, ast.If) else node.orelse if answer else node.body
    if closed and all(isinstance(one, (ast.Raise, ast.Assert)) for one in closed):
        return True
    test = again.test.operand if isinstance(again.test, ast.UnaryOp) else again.test
    return isinstance(test, ast.Compare) and isinstance(test.ops[0], (ast.Is, ast.IsNot)) and not isinstance(test.left, ast.Name)


def leaf_tests(test):
    if isinstance(test, ast.BoolOp):
        return [leaf for value in test.values for leaf in leaf_tests(value)]
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        return leaf_tests(test.operand)
    return [test]


def with_weaker(facts):
    """is_staff also says is_authenticated, and that says not is_anonymous."""
    found = list(facts)
    for fact in found:                      # the list grows while it is read
        test = fact.test
        if not isinstance(test, ast.Attribute):
            continue
        if fact.positive and test.attr in STRONGER:
            found.append(fact._replace(test=ast.Attribute(value=test.value, attr=STRONGER[test.attr], ctx=ast.Load())))
        elif test.attr in WEAKER_OPPOSITE:
            found.append(fact._replace(test=ast.Attribute(value=test.value, attr=WEAKER_OPPOSITE[test.attr], ctx=ast.Load()), positive=not fact.positive))
    return found


def _is_call_of_its_own_class(site, info):
    """self.total() inside the class of total(): no type has to be found for it."""
    called, around = site.node.func, site.function.cls if site.function is not None else None
    return around is not None and info.cls is not None and around.key == info.cls.key and isinstance(called, ast.Attribute) and isinstance(called.value, ast.Name) and called.value.id == "self"


def _narrows_for(call, target, test, is_method):
    """if slug: add(slug) where add() declares slug: str: the type checker wants the if, the value before it may be None."""
    arguments = target.args.posonlyargs + target.args.args
    given = dict(zip([one.arg for one in arguments[1 if is_method and arguments and arguments[0].arg in ("self", "cls") else 0:]], call.args))
    given.update((word.arg, word.value) for word in call.keywords)
    asked = {ast.unparse(one) for one in ast.walk(test) if isinstance(one, (ast.Name, ast.Attribute))}
    return any(one.annotation is not None and one.arg in given and ast.unparse(given[one.arg]) in asked and not re.search(r"Optional|\bNone\b|\bAny\b|\bbool\b", ast.unparse(one.annotation))
               for one in arguments + target.args.kwonlyargs)
