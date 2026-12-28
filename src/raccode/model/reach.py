"""Who runs a function: a request, a task, a signal, or only staff code. Part of the project model (model/api.py).

contexts(model, function, file)   {"request", "task", "signal", "admin", "command", "migration", "test", "unknown"} of all ways to the function;
                                  admin: the admin site and views that only staff may open; unknown: a way the model cannot follow
references(model, info)           every place of the code that names a class; named_by_text(model, dotted): a text names it"""
import ast
import os
import re

from raccode.model.base import (
    all_nodes, FUNCTION_NODES, ExternalClass, constant_value, dotted_text, is_test_path, keyword_value, last_part, own_nodes, target_names,
)
from raccode.model.changes import parents_of, replaced
from raccode.model.drf import MODEL_ACTIONS
from raccode.model.index import text_on_disk

STAFF = {"migration", "fixture", "admin", "command"}
VISITORS = {"request", "task", "signal"}
STAFF_PERMISSIONS = {"rest_framework.permissions.IsAdminUser"}
STAFF_GUARDS = {"django.contrib.admin.views.decorators.staff_member_required", "staff_member_required"}
ENTRY_CLASSES = (   # a method of such a class is run by the framework for a request
    "django.views.View", "graphene.Mutation", "graphene.relay.ClientIDMutation", "graphene.types.mutation.Mutation", "graphene.ObjectType",
    "channels.generic.websocket.WebsocketConsumer", "channels.generic.websocket.AsyncWebsocketConsumer", "rest_framework.serializers.BaseSerializer",
    "starlette.endpoints.HTTPEndpoint", "flask.views.MethodView", "tornado.web.RequestHandler")
HARMLESS_DECORATORS = ("django.db.transaction.", "django.contrib.auth.decorators.", "django.utils.decorators.", "django.views.decorators.", "functools.",
                       "builtins.", "contextlib.", "abc.", "typing.", "rest_framework.decorators.")
DOTTED_TEXT = re.compile(r"[\"']([A-Za-z_]\w*(?:\.\w+)+)[\"']")
ASKS_WHO = re.compile(r"\b(?:is_staff|is_superuser|is_admin|IsAdminUser|has_module_perms|staff_member_required)\b")
ENTRIES = {"dispatch", "initial", "check_permissions", "get_permissions", "test_func", "post", "create", "perform_create", "form_valid"}   # of a view: what runs before a row is made
IMPORTING = ("import_string", "import_attribute", "import_from_string", "load_object", "locate", "resolve_name", "import_module", "__import__")
COMPUTED_NAME = re.compile(r"\b(?:getattr\([\w.\s]+,(?!\s*[\"'])|vars\(|getmembers\()")   # getattr(module, name), not getattr(module, "name")
COMPUTED_ATTRIBUTE = re.compile(r"\bgetattr\((?!(?:[^()]|\((?:[^()]|\([^()]*\))*\))*?,\s*[\"']\w+[\"']\s*[,)])")   # getattr(order, name), not getattr(order, "name")
TEXT_NAME = re.compile(r"\bgetattr\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*?,\s*[\"'](\w+)[\"']\s*[,)]|\b(?:methodcaller|attrgetter)\(\s*[\"']([\w.]+)[\"']"
                       r"|(?:\b__dict__|\bvars\([\w.]+\)|\bglobals\(\)|\blocals\(\))(?:\[|\.get\(|\.pop\()\s*[\"'](\w+)[\"']")
GAP = "\0"   # a part of a text that is not known
MAX_FUNCTIONS = 300
MAX_LEADING = 150


def contexts(model, function, file):
    return reach_of(model).contexts(function, file)


def reach_of(model):
    """One Reach per model: rules ask about many functions."""
    kept = model.__dict__.setdefault("_facts", {})
    if "reach" not in kept:
        kept["reach"] = Reach(model)
    return kept["reach"]


def staff_only(model, view):
    """The view lets only staff in, by its permission classes or a guard around it."""
    listed = view.permissions or ()
    if view.cls is not None and listed and replaced(model, view.cls, "permission_classes"):   # as_view(permission_classes=[])
        listed = ()
    return any(_is_staff_permission(model, name) for name in listed) or any(guard in STAFF_GUARDS for guard in view.guards or ())


def _is_staff_permission(model, name):
    """IsAdminUser, or a class of the project below it that keeps its check."""
    if name in STAFF_PERMISSIONS:
        return True
    info = model.class_info(name)
    return info is not None and "has_permission" not in info.methods and any(model.is_subclass(info, item) for item in STAFF_PERMISSIONS)


def is_limited(model, view=None, function=None):
    """The code around the request asks whether the user belongs to the staff. Who passes is not known then."""
    texts, function = [], function or (view.function if view is not None else None)
    if function is not None:
        texts.append(_text_of(model, function.file, function.node))
        for node in own_nodes(function.node):   # only_admin(request.user)
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
                for called in model.resolve_call(node.value, function.file):
                    text = _text_of(model, called.file, called.node)
                    texts += [text] if "raise " in text else []
    if view is not None and view.cls is not None:
        for item in view.cls.mro:
            if not isinstance(item, ExternalClass):
                texts += [_text_of(model, item.file, method.node) for name, method in item.own_methods.items() if name in ENTRIES]
                texts += [ast.unparse(decorator) for decorator in item.node.decorator_list]
    if view is not None:
        for info in _permissions_named(model, view):
            texts += [_text_of(model, item.file, item.node) for item in info.mro if not isinstance(item, ExternalClass)]
    return any(ASKS_WHO.search(text) for text in texts)


def _permissions_named(model, view):
    """Permission classes of the project that the view lists or its code names: get_permissions(), a dictionary by action."""
    found = [model.class_info(name) for text in view.permissions or () for name in text.split(" | ")]
    for item in view.cls.mro if view.cls is not None else ():
        for node in _names_beside_permissions(item.node) if not isinstance(item, ExternalClass) else ():
            definition = model.resolve(node, item.file)
            if definition is not None and definition.kind == "class" and not definition.external:
                info = model.class_info(definition)
                if info is not None and model.is_subclass(info, "rest_framework.permissions.BasePermission"):
                    found.append(info)
    return [info for info in found if info is not None]


def _names_beside_permissions(class_node):
    """The names a class that speaks of permissions reads and that may be classes, [] for any other class. Kept on the node: each
    action of each view below the class asks."""
    found = getattr(class_node, "names_beside_permissions", None)
    if found is None:
        found = class_node.names_beside_permissions = [
            node for node in ast.walk(class_node) if isinstance(node, ast.Name) and node.id[:1].isupper() and isinstance(node.ctx, ast.Load)
        ] if "ermission" in ast.unparse(class_node) else []
    return found


def _text_of(model, file, node):
    first = min([node.lineno] + [item.lineno for item in getattr(node, "decorator_list", ())])
    return "\n".join(model.source(file).split("\n")[first - 1:node.end_lineno])


def is_named(model, cls):
    """Some code uses the class: a route, a subclass, a decorator, a text. A view that nobody names gets no requests; not asked in a
    project without routes, a library."""
    if not model.django.urls:
        return True
    kept = model.__dict__.setdefault("_facts", {}).setdefault("named classes", {})
    if cls.key not in kept:
        kept[cls.key] = bool(cls.decorators or model.subclasses(cls) or named_by_text(model, cls.name) or found_by_name(model, cls)
                             or any("__init_subclass__" in item.own_methods for item in cls.mro[1:] if not isinstance(item, ExternalClass))
                             or any(not is_test_path(file) for file, _node, _parents in references(model, cls)))
    return kept[cls.key]


def answers(model, view, action):
    """False when no request gets to the action of a view: http_method_names leaves its method out, or every route names other actions."""
    kept = model.__dict__.setdefault("_facts", {}).setdefault("routed actions", {})
    if view.name not in kept:
        kept[view.name] = _routed_actions(model, view) if view.kind == "viewset" else None
    routes, methods = kept[view.name], {MODEL_ACTIONS.get(action)}
    if routes is not None:
        methods = routes.get(action, set()) | routes.get(None, set())
        if not methods:
            return False
    names = view.cls.attributes.get("http_method_names")
    allowed = model.django.texts(names.value, names.file) if names is not None and names.value is not None else None
    return allowed is None or None in methods or bool(methods & {name.lower() for name in allowed})


def _routed_actions(model, view):
    """{action: {HTTP methods}} when as_view({"get": "list"}) names them in every route; the action None: a computed one. None: any action."""
    found, mapped = {}, False
    for site in model.calls_named("as_view", tests=False):
        if is_test_path(site.file) or not isinstance(site.node.func, ast.Attribute):
            continue
        info = model.class_info(model.resolve(site.node.func.value, site.file)) if dotted_text(site.node.func.value) else None
        if info is not None and view.cls.key not in {item.key for item in info.mro if not isinstance(item, ExternalClass)}:
            continue
        actions = site.node.args[0] if site.node.args else keyword_value(site.node, "actions")
        if info is None and actions is None:
            continue   # a plain view under a name that is not known
        if not isinstance(actions, ast.Dict) or None in [constant_value(key) for key in actions.keys]:
            return None
        mapped = mapped or info is not None
        for key, value in zip(actions.keys, actions.values):
            found.setdefault(constant_value(value), set()).add(str(constant_value(key)).lower())
    family = {view.cls.name} | {item.name for item in model.subclasses(view.cls)}
    routed = any(url.view in family and "as_view(" not in ast.unparse(url.node) for url in model.django.urls)   # a router serves every action
    return found if mapped and not routed else None


def names_leading_to(model, names):
    """Names of the functions that call one of these functions, directly or through others. By the text of the calls, so wider than the
    truth; None when there are too many to follow."""
    key = ("leading to", frozenset(names))
    kept = model.__dict__.setdefault("_facts", {})
    if key not in kept:
        found, pending = set(names), list(names)
        while pending and len(found) <= MAX_LEADING:
            for site in model.calls_named(pending.pop(), tests=False):
                if site.function is not None and site.function.name not in found and not is_test_path(site.file):
                    found.add(site.function.name)
                    pending.append(site.function.name)
        kept[key] = found if len(found) <= MAX_LEADING else None
    return kept[key]


def may_lead_to(model, call, file, names):
    """The call may run one of the functions, directly or through others. names: names_leading_to()."""
    called = call.func.attr if isinstance(call.func, ast.Attribute) else getattr(call.func, "id", None)
    if called is not None and names is not None and called in names:
        return True
    functions = model.resolve_call(call, file)
    if functions:
        return names is None or any(function.name in names or function.name == "__init__" and function.cls.short_name in names for function in functions)
    if not isinstance(call.func, ast.Name) or not call.args and not call.keywords:   # a method of another name cannot be one of them
        return False
    definition = model.resolve(call.func, file)
    return definition is None or not definition.external and definition.kind != "class"   # run(rows): a variable holds the function


IMPORT_LINE = re.compile(r"[ \t]*(?:from|import)\b")


def references(model, info):
    """[(file, node, [nodes around it, nearest first])] of the names in the code that mean the class; imports and the code of tests left out."""
    found = []
    for file in model.passing([file for file in model.files_with(info.short_name) if not is_test_path(file)]):
        if model.tree(file) is None:
            continue
        index = named_nodes(model, file)
        for name in {info.short_name, *model.project.summary(file)["r"].get(info.short_name, ())}:
            for node in index.get(name, ()):
                definition = model.resolve(node, file)
                if definition is not None and definition.name == info.name:
                    found.append((file, node, parents_of(model.tree(file), node)))
    return found


def _stands_bare(text, uncalled):
    """The name stands somewhere without a call, a def or an import."""
    for match in uncalled.finditer(text):
        start = match.start()
        if not (text[start - 1:start].isalnum() or text[start - 1:start] == "_" or text[max(start - 4, 0):start] == "def ") \
                and not IMPORT_LINE.match(text, text.rfind("\n", 0, start) + 1, start):
            return True
    return False


def named_nodes(model, file):
    """{name: [Name and Attribute nodes that read it]} of a file."""
    tree = model.tree(file)
    if not hasattr(tree, "read_nodes"):   # the index lives and goes with the tree
        tree.read_nodes = {}
        for node in all_nodes(tree):
            if isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Load):
                tree.read_nodes.setdefault(node.id if isinstance(node, ast.Name) else node.attr, []).append(node)
    return tree.read_nodes


def named_by_text(model, name):
    """A text of the project (settings, import_string(), a registry) names the class or function: "shop.serializers.OrderSerializer"."""
    return name.lower() in dotted_texts(model)


def dotted_texts(model):
    """{text in lower case: [files]} of the texts like "shop.Order" of the code, without tests and migrations."""
    kept = model.__dict__.setdefault("_facts", {})
    if "dotted texts" not in kept:
        found = kept["dotted texts"] = {}
        for file in model.files:
            if not is_test_path(file) and "/migrations/" not in "/" + file:
                for text in set(DOTTED_TEXT.findall(model.source(file))):
                    found.setdefault(text.lower(), []).append(file)
    return kept["dotted texts"]


def taken_by_name(model, file):
    """Some code takes things out of the module by a computed name: getattr(models, name), vars(models), import_string(name)."""
    kept = model.__dict__.setdefault("_facts", {})
    if "by name" not in kept:
        found = kept["by name"] = set()
        for path in model.passing([path for path in model.files if not is_test_path(path) and COMPUTED_NAME.search(model.source(path))]):
            if model.tree(path) is None:
                continue
            for node in all_nodes(model.tree(path)):
                if isinstance(node, ast.Call) and node.args and last_part(dotted_text(node.func) or "") in ("getattr", "vars", "getmembers") and dotted_text(node.args[0]):
                    if len(node.args) > 1 and isinstance(constant_value(node.args[1]), str):
                        continue
                    definition = model.resolve(node.args[0], path)
                    if definition is not None and definition.kind == "module" and definition.file:
                        found.add(definition.file)
    return file in kept["by name"]


def found_by_name(model, cls):
    """Some code may take the class by a name it puts together: getattr(serializers, name), import_string(f"{app}.serializers.{model}Serializer"),
    or from an object that is not known: module = import_module("shop.serializers"); module.OrderSerializer(rows)."""
    kept = model.__dict__.setdefault("_facts", {}).setdefault("found by name", {})
    if cls.key not in kept:
        kept[cls.key] = taken_by_name(model, cls.file) or _is_on_built_path(model, cls.short_name, cls.name, cls.file) or _is_asked_of_unknown(model, cls.short_name)
    return kept[cls.key]


def _is_asked_of_unknown(model, name):
    for file in model.passing([file for file in model.files_with(name) if not is_test_path(file) and "." + name in model.source(file)]):
        for node in named_nodes(model, file).get(name, ()) if model.tree(file) is not None else ():
            if isinstance(node, ast.Attribute) and model.resolve(node, file) is None and model.type_of(node, file) is None and model.type_of(node.value, file) is None:
                return True
    return False


def _is_on_built_path(model, name, dotted, file):
    return any(names.fullmatch(name) and (model.module_of(file) in modules or any(getattr(model.lookup(module + "." + name), "name", None) == dotted for module in modules))
               for modules, names in _built_paths(model))


def _kept_names(model):
    """({name written as a text in getattr(), methodcaller(), vars()[...]}, [({names of the classes} or None: any, pattern of the names)] of getattr(x, computed)
    whose result is called)."""
    kept = model.__dict__.setdefault("_facts", {})
    if "names in texts" not in kept:
        texts, computed = set(), {}
        for file in model.files:
            if not is_test_path(file):
                for groups in TEXT_NAME.findall(model.source(file)):
                    texts.update(part for group in groups for part in group.split("."))
        for file in model.passing([file for file in model.files if not is_test_path(file) and COMPUTED_ATTRIBUTE.search(model.source(file))]):
            for call in model.calls_in(file, "getattr"):
                if len(call.args) > 1 and not isinstance(call.args[1], ast.Constant) and _is_called(model, call, file):
                    text = _text_with_gaps(model, call.args[1], file)
                    owner = model.type_of(call.args[0], file)
                    info = model.class_info(owner.definition) if owner is not None and owner.definition is not None else None
                    family = tuple(sorted({item.name for item in info.mro} | {item.name for item in model.subclasses(info)})) if info is not None else None
                    if family is not None or owner is None and re.search(r"\w", text):
                        computed[family, text] = _pattern(text)
        kept["names in texts"] = texts, [(family, names) for (family, _text), names in computed.items()]
    return kept["names in texts"]


def _is_called(model, call, file):
    """getattr(order, name)(), return getattr(order, name), or a variable that holds it and is called in the same function."""
    parents = parents_of(model.tree(file), call)
    parent = parents[0] if parents else None
    if isinstance(parent, (ast.Assign, ast.AnnAssign, ast.NamedExpr)):
        names = {name for target in getattr(parent, "targets", None) or [parent.target] for name in target_names(target)}
        place = next((item for item in parents if isinstance(item, FUNCTION_NODES)), parents[-1])
        return any(isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in names for node in ast.walk(place))
    return isinstance(parent, ast.Return) or isinstance(parent, ast.Call) and parent.func is call


def _built_paths(model):
    """[({modules}, pattern of the names in them)] of the dotted paths that the code puts together. A path without a readable part comes from the
    settings or from a table: the texts of the project are asked for these, see named_by_text()."""
    kept = model.__dict__.setdefault("_facts", {})
    if "built paths" not in kept:
        found, modules = set(), [model.module_of(file) for file in model.files if not is_test_path(file)]
        for name in IMPORTING:
            for site in model.calls_named(name, tests=False):
                if is_test_path(site.file) or not site.node.args:
                    continue
                path, last = _text_with_gaps(model, site.node.args[0], site.file), GAP
                if name in ("import_module", "__import__"):
                    if "getattr(" not in model.source(site.file):   # it is only loaded
                        continue
                else:
                    path, _dot, last = path.rpartition(".")
                if GAP in path + last and re.search(r"\w\w", path + last):
                    found.add((path, last))
        kept["built paths"] = [({module for module in modules if module and _pattern(path).fullmatch(module)}, _pattern(last)) for path, last in sorted(found)]
    return kept["built paths"]


def _pattern(text):
    return re.compile(".*".join(re.escape(part) for part in text.split(GAP)))


def _text_with_gaps(model, node, file, step=0):
    """The text of an expression, GAP where a part is not known."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(_text_with_gaps(model, item, file, step + 1) for item in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _text_with_gaps(model, node.left, file, step + 1) + _text_with_gaps(model, node.right, file, step + 1)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
        return re.sub(r"%(?:\(\w+\))?[-+ #0-9.]*[a-zA-Z]", GAP, _text_with_gaps(model, node.left, file, step + 1))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format":
        return re.sub(r"\{[^{}]*\}", GAP, _text_with_gaps(model, node.func.value, file, step + 1))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "join" and len(node.args) == 1 and isinstance(node.args[0], (ast.List, ast.Tuple)):
        return _text_with_gaps(model, node.func.value, file, step + 1).join(_text_with_gaps(model, item, file, step + 1) for item in node.args[0].elts)
    if isinstance(node, ast.Name) and step < 5:
        frames = model.frames(node, file)
        for frame in reversed(frames):
            bindings = model.scope(frame.node).all_bindings(node.id)
            if bindings:
                first = bindings[0]
                return _text_with_gaps(model, first.value, file, step + 1) if len(bindings) == 1 and first.kind == "assign" and not first.path else GAP
    return GAP


class Reach:
    def __init__(self, model):
        self.model, self.django = model, model.django
        self._entries, self._known, self._commands, self._open, self._templates = None, {}, None, set(), None

    @property
    def entries(self):
        """{key of a function: context} of the functions a framework calls by itself."""
        if self._entries is None:
            found = self._entries = {}

            def add(function, context):
                if function is not None:
                    found.setdefault(function.key, context)
            for task in self.django.tasks:
                add(task.function, "task")
            for signal in self.django.signals if self.django.used else ():
                add(signal.function, "migration" if last_part(signal.signal or "") in ("pre_migrate", "post_migrate") else "signal")
            for route in self.model.web.routes:
                add(route.function, "request")
            guards = {}   # path("x", staff_member_required(view))
            for url in self.django.urls if self.django.used else ():
                guards.setdefault(url.view, []).append(any(guard in STAFF_GUARDS for guard in url.guards or ()))
            for view in self.django.views.values() if self.django.used else ():
                add(view.function, "admin" if staff_only(self.model, view) or all(guards.get(view.name, [False])) else "request")
        return self._entries

    def direct(self, function):
        """Context the function has by itself; None when only its callers say it."""
        path = "/" + function.file
        if "/migrations/" in path or "/alembic/" in path:
            return "migration"
        if function.key in self.entries:
            return self.entries[function.key]
        if function.cls is not None:
            if self.model.is_subclass(function.cls, "django.contrib.admin.options.BaseModelAdmin"):
                return "admin"
            if any(self.model.is_subclass(function.cls, name) for name in ENTRY_CLASSES):
                view = self.django.view(function.cls.name)
                return "admin" if view is not None and staff_only(self.model, view) and not self._opened(function) else "request"
        return None

    def _opened(self, function):
        """@action(permission_classes=[AllowAny]) inside a view for staff."""
        for node in function.node.decorator_list:
            given = keyword_value(node, "permission_classes") if isinstance(node, ast.Call) else None
            if given is not None:
                names = [self.model.resolve(item, function.file) for item in getattr(given, "elts", ()) if dotted_text(item)]
                return not any(item is not None and item.name in STAFF_PERMISSIONS for item in names)
        return False

    def contexts(self, function, file):
        if function is None:
            path = "/" + file
            return {"command"} if "/management/commands/" in path else {"migration"} if "/migrations/" in path else {"unknown"}
        if function.key not in self._known:
            self._known[function.key] = self._search(function)
        return self._known[function.key]

    def is_open(self, function, file):
        """A request without a check of the user, a task or a signal gets to the function."""
        return bool(self.contexts(function, file) & VISITORS) and function is not None and function.key in self._open

    def _is_open_entry(self, function, context):
        if context in ("task", "signal"):
            return True
        if context != "request":
            return False
        view = None
        if self.django.used:
            view = self.django.view(function.dotted) or (self.django.view(function.cls.name) if function.cls is not None else None)
        return not is_limited(self.model, view, function)

    def _search(self, function):
        found, seen, pending, start = set(), {function.key}, [function], function

        def follow(other):
            if other is None:
                found.add("unknown")
            elif other.key not in seen:
                seen.add(other.key)
                pending.append(other)
        while pending:
            current = pending.pop()
            direct = self.direct(current)
            if direct is not None:
                found.add(direct)
                if start.key not in self._open and self._is_open_entry(current, direct):
                    self._open.add(start.key)
                if direct != "admin":
                    continue
            if len(seen) > MAX_FUNCTIONS:
                found.add("unknown")
                break
            if self._is_command(current):   # call_command("name") runs it from other code
                found.add("command")
                for caller in self._command_callers(current):
                    follow(caller)
            callers = self.model.callers(current, tests=False)
            for site in callers:
                if site.function is None and "/management/commands/" in "/" + site.file:
                    found.add("command")
                else:
                    follow(site.function)
            if direct is not None or self._is_command(current):
                continue
            if not callers and current.outer is not None:   # a function made inside another one runs for it
                follow(current.outer)
                continue
            if not callers and "/management/commands/" in "/" + current.file and not self.other_ways(current, callers):
                found.add("command")
            elif not callers or self.other_ways(current, callers):
                found.add("unknown")
        return found or {"unknown"}

    # ---- ways a call graph does not show ----
    def other_ways(self, function, callers):
        """The function is also given to other code, registered by a decorator, named by a text or run by a library."""
        if function.is_property or function.name.startswith("__") and function.name != "__init__":
            return True
        if any(not (name or "").startswith(HARMLESS_DECORATORS) for name in function.decorators):
            return True
        if function.cls is not None:
            if function.cls.unknown_base:
                return True
            for item in function.cls.mro:
                if isinstance(item, ExternalClass) and item.name != "builtins.object" and self._library_has(item, function.name):
                    return True   # save() of a model: Order.objects.create() runs it
        known = {(site.file, site.node.lineno, site.node.col_offset) for site in callers}
        if any((site.file, site.node.lineno, site.node.col_offset) not in known for site in self.model.possible_callers(function, tests=False)):
            return True
        return self.is_given_away(function) or named_by_text(self.model, function.dotted) or self._in_templates(function)

    def _in_templates(self, function):
        """{{ order.lines_left }}: a template calls a method of a model that needs no arguments."""
        if function.cls is None or not self.django.used or self.django.model_of_class(function.cls) is None \
                or any(parameter.default is None and parameter.kind not in ("vararg", "kwarg") for parameter in function.parameters[1:]):
            return False
        if self._templates is None:
            texts = []
            for folder, folders, names in os.walk(self.model.root):
                folders[:] = [name for name in folders if not name.startswith(".") and name not in ("node_modules", "static", "tests")]
                for name in names:
                    if name.endswith((".html", ".txt", ".jinja", ".jinja2", ".j2", ".xml", ".mjml")) and ("templates" in folder or name.endswith((".html", ".jinja", ".jinja2", ".j2"))):
                        texts.append(text_on_disk(os.path.join(folder, name)))
            self._templates = set(re.findall(r"\.(\w+)", "\n".join(texts)))
        return function.name in self._templates

    @staticmethod
    def _library_has(item, name):
        from raccode.model import library
        return bool(library.member_returns(library.canonical(item.name), name)[0])

    def is_given_away(self, function):
        """Thread(target=make), partial(make, 1), {"make": make}: the name without a call; getattr(order, "close"): a text or a computed name."""
        name = function.name
        if self._is_taken_by_name(function):
            return True
        uncalled = re.compile(re.escape(name) + r"\b(?!\s*\()")
        for file in self.model.passing([file for file in self.model.files_with(name) if not is_test_path(file)]):
            renamed = self.model.project.summary(file)["r"].get(name)
            if not renamed and not _stands_bare(self.model.source(file), uncalled) or self.model.tree(file) is None:
                continue
            index, called = named_nodes(self.model, file), {id(site.node.func) for site in self.model.calls_named(name, tests=False) if site.file == file}
            for node in [item for text in (name, *(renamed or ())) for item in index.get(text, ())]:
                if id(node) in called:
                    continue
                if isinstance(node, ast.Name):
                    definition = self.model.resolve(node, file)
                    if definition is None or definition.name == function.dotted:
                        return True
                elif function.cls is not None or self._names_function(node, file, function):
                    found = self.model.type_of(node, file)
                    if found is None or found.definition is not None and found.definition.name == function.dotted:
                        return True
        return False

    def _is_taken_by_name(self, function):
        """The code takes the function out of its module or its object by a name: getattr(tools, name), vars(tools)["make"], methodcaller("close").
        getattr(x, name) says nothing when neither the object nor a part of the name is known: it would be every method of the project."""
        texts, computed = _kept_names(self.model)
        if function.name in texts:
            return True
        if function.cls is None:
            return function.outer is None and (taken_by_name(self.model, function.file) or _is_on_built_path(self.model, function.name, function.dotted, function.file))
        return any(names.fullmatch(function.name) and (family is None or function.cls.name in family) for family, names in computed)

    def _names_function(self, node, file, function):
        definition = self.model.resolve(node, file)
        return definition is not None and definition.name == function.dotted

    # ---- management commands ----
    def _is_command(self, function):
        return "/management/commands/" in "/" + function.file and function.cls is not None

    def _command_callers(self, command):
        """[FunctionInfo or None] of the code that runs the command of the file: call_command("sync"), Command().execute(), a scheduler."""
        file = command.file
        if self._commands is None:
            self._commands = []
            for path in self.model.files:
                if is_test_path(path) or "call_command" not in self.model.source(path) or self.model.tree(path) is None:
                    continue
                for node in all_nodes(self.model.tree(path)):
                    if isinstance(node, ast.Call) and last_part(dotted_text(node.func) or "") == "call_command" and node.args:
                        self._commands.append((constant_value(node.args[0]), self.model.enclosing_function(node, path), path))
        name = file.rsplit("/", 1)[-1][:-3]
        found = [function for text, function, path in self._commands if (not isinstance(text, str) or text == name) and path != file]
        found += [self.model.enclosing_function(node, path) for path, node, _parents in references(self.model, command.cls) if path != file and not is_test_path(path)]
        return found + [None] if named_by_text(self.model, "django.core.management.call_command") else found
