"""Who gets into a view: what its decorators, the classes above it and its permission classes demand of the user.

    opened_to_all(model, function)   True: the author wrote that everybody may come here, or only a program with a key does
    staff_only(model, function)      True: only people of the project's staff (administrators) come here
    needs_a_right(model, function)   True: staff, or people who were given a role or a permission by name: no visitor writes his texts here
    handler_permissions(model, info, handler)
                                     dotted names of the permission classes that get_permissions() gives for one handler; None: not known

A name alone is not proof for a rule about access, so names count here for one question only: may a visitor be the author of
the data. "Staff or the owner", "staff or read only" let visitors in: such names do not count."""
import ast
import re

from raccode.model import base

STAFF_NAME = re.compile(r"(?:^|_|is|has)(?:super_?)?(?:admin|administrator|staff|superuser|root)s?(?:_|$|required|only|user|permission|mixin)")
CHOICE_NAME = re.compile(r"_or_|read_?only|owner|not_?(?:admin|staff)|non_?(?:admin|staff)")
STAFF_FOLDER = re.compile(r"(?:^|/)(?:sys|super)?admins?(?:_(?:module|panel|site|area|views?|api))?/")   # shop/admin_module/views/delete.py
METHOD_OF_ACTION = {"list": "GET", "retrieve": "GET", "create": "POST", "update": "PUT", "partial_update": "PATCH", "destroy": "DELETE"}
HTTP_HANDLERS = {"get", "post", "put", "patch", "delete", "head", "options"}
RIGHT_DECORATOR = re.compile(r"(?i)(?:role|perm|permission|group|right)s?_required$|^requires?_(?:role|perm|permission|group|right)s?$")
RIGHT_WORD = re.compile(r"(?i)perm(?:s|ission)?|rights?(?:_|$)|access|management")
NAMED_RIGHT = re.compile(r"^\w+\.\w+$")   # "user.edit", "shop.change_shop"
SERVICE_KEY = re.compile(r"(?i)(?:api|service|internal|shared)_?(?:api_?)?(?:key|secret|token)")
GUARD_STEPS = 2   # get() -> self.preprocess_request() -> self.check_user()
STAFF_FLAGS = {"is_staff", "is_superuser", "is_admin"}


def names_staff(text):
    last = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", (text or "").rsplit(".", 1)[-1]).lower().replace("super_user", "superuser")   # IsSuperUser -> is_superuser
    return bool(STAFF_NAME.search(last)) and not CHOICE_NAME.search(last)


def tests_staff_flag(node):
    """user.is_staff and ... : the test of the flag is a part every way to True goes through."""
    if isinstance(node, ast.BoolOp):
        parts = [tests_staff_flag(value) for value in node.values]
        return any(parts) if isinstance(node.op, ast.And) else all(parts)
    if isinstance(node, ast.Lambda):
        return tests_staff_flag(node.body)
    return isinstance(node, ast.Attribute) and node.attr in STAFF_FLAGS


def decorator_is_staff(node, model, file):
    call = node if isinstance(node, ast.Call) else None
    if names_staff(base.dotted_text(call.func if call else node)):
        return True
    for argument in call.args if call is not None else ():
        if tests_staff_flag(argument) or isinstance(argument, (ast.Name, ast.Attribute, ast.Call)) and decorator_is_staff(argument, model, file):
            return True   # @user_passes_test(lambda user: user.is_staff), @method_decorator(staff_member_required, name="dispatch")
        if isinstance(argument, (ast.List, ast.Tuple)) and argument.elts and all(names_staff(base.dotted_text(item)) for item in argument.elts):
            return True   # @permission_classes([IsAdminUser])
    return False


def needs_a_right(model, function):
    """@role_required("Editor"), @permission_required("shop.change_shop"), permission_required = "..." of the view."""
    if staff_only(model, function):
        return True
    for decorator in function.node.decorator_list:
        for call in [node for node in ast.walk(decorator) if isinstance(node, ast.Call)]:
            if RIGHT_DECORATOR.search(base.last_part(base.dotted_text(call.func) or "")) and any(
                    isinstance(item, ast.Constant) and isinstance(item.value, str) and item.value for item in ast.walk(call)):
                return True
    named = function.cls.attributes.get("permission_required") if function.cls is not None else None
    return named is not None and named.value is not None and any(
        isinstance(item, ast.Constant) and isinstance(item.value, str) and item.value for item in ast.walk(named.value))


def asks_a_right(model, place):
    """The function or the class is for people who manage something: @permission_checker.require_any("add"), @management_access,
    if not request.user.has_perm("group.edit"): raise ..., check_access(request, "user.edit")."""
    around = getattr(place, "cls", None) or (place if isinstance(place.node, ast.ClassDef) else None)
    if isinstance(place.node, ast.ClassDef):
        if class_is_staff(model, place) or "permission_required" in place.attributes:
            return True
    elif needs_a_right(model, place):
        return True
    decorators = list(place.node.decorator_list) + [item for info in getattr(around, "mro", ()) for item in getattr(getattr(info, "node", None), "decorator_list", ())]
    if any(RIGHT_WORD.search(base.dotted_text(part) or "") for item in decorators for part in ast.walk(item) if isinstance(part, (ast.Name, ast.Attribute))):
        return True
    if not isinstance(place.node, ast.ClassDef) and any(isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) and any(
            refuses_without_right(target) for target in model.resolve_call(node.value, place.file)[:1]) for node in base.own_nodes(place.node)):
        return True
    for node in base.own_nodes(place.node) if not isinstance(place.node, ast.ClassDef) else ():
        stops = isinstance(node, ast.If) and node.body and isinstance(node.body[-1], (ast.Raise, ast.Return))
        asked = node.test if stops else node.value if isinstance(node, ast.Expr) else None
        for call in ast.walk(asked) if asked is not None else ():
            if isinstance(call, ast.Call) and RIGHT_WORD.search(base.dotted_text(call.func) or "") and any(
                    isinstance(item, ast.Constant) and isinstance(item.value, str) and NAMED_RIGHT.match(item.value) for item in call.args):
                return True
    return False


def refuses_without_right(function):
    """def perm_check(self, request): if not request.user.has_perm("user.edit"): self.permission_denied(request)"""
    for node in base.own_nodes(function.node):
        refuses = isinstance(node, ast.If) and any(isinstance(item, ast.Raise) or isinstance(item, ast.Expr) and isinstance(item.value, ast.Call) and (
            base.dotted_text(item.value.func) or "").endswith("permission_denied") for item in node.body)
        for call in ast.walk(node.test) if refuses else ():
            if isinstance(call, ast.Call) and (base.dotted_text(call.func) or "").endswith("has_perm") and len(call.args) == 1 and NAMED_RIGHT.match(
                    str(base.constant_value(call.args[0]))):
                return True
    return False


def returned_by(function):
    return [item.value for item in base.own_nodes(function.node) if isinstance(item, ast.Return) and item.value is not None]


def class_is_staff(model, info, with_permissions=True):
    """A mixin, test_func, a permission class or a decorator of the class lets only staff in. with_permissions=False: a method has its own classes."""
    if STAFF_FOLDER.search(info.file):
        return True
    for item in info.mro:
        if names_staff(getattr(item, "name", str(item))) and re.search(r"(?i)required|only|permission|mixin|access", getattr(item, "name", str(item))):
            return True
        if any(decorator_is_staff(decorator, model, item.file) for decorator in getattr(getattr(item, "node", None), "decorator_list", ())):
            return True
    test = info.methods.get("test_func")
    if test is not None and returned_by(test) and all(tests_staff_flag(value) for value in returned_by(test)):
        return True
    view = model.django.view(info) if model.django.used else None
    return view is not None and (
        with_permissions and any(map(is_staff_right, view.permissions or ())) or any(map(names_staff, view.guards or ())))


def is_staff_right(name):
    """The name of a permission class of a view: "a.IsAdminUser | a.IsOwner" lets in who has one of them, "~a.IsAdminUser" everybody else."""
    return all(names_staff(part) and not part.startswith("~") for part in name.split(" | "))


ACTION_DECORATORS = {"rest_framework.decorators." + name for name in ("action", "detail_route", "list_route")}
CHOOSES_RIGHTS = {"get_permissions", "check_permissions", "initial", "dispatch"}


def action_of(function):
    """The action a method belongs to: @stats.mapping.post makes it one more method of the action stats, with the rights of that one."""
    for decorator in function.node.decorator_list if function.cls is not None else ():
        name, _dot, way = (base.dotted_text(decorator) or "").partition(".")
        if way.startswith("mapping.") and hasattr(function.cls.methods.get(name), "node"):
            return function.cls.methods[name]
    return function


def action_permissions(model, function):
    """(names) of @action(permission_classes=[...]): for this method they stand in place of those of its class. None: the method names none, they are
    computed, or the class chooses its rights by code."""
    info = function.cls
    if info is None or CHOOSES_RIGHTS & set(info.methods) or not all(hasattr(item, "node") or getattr(item, "known", False) for item in info.mro):
        return None
    action = action_of(function)
    for call in action.node.decorator_list:
        given = base.keyword_value(call, "permission_classes") if isinstance(call, ast.Call) else None
        if given is not None and model.resolved_name(base.dotted_text(call.func) or "", action.file) in ACTION_DECORATORS:
            return model.django.class_names(given, action.file) if model.django.used else None
    return None


def permissions_of(model, info, function=None):
    """The permission classes that are asked before the function of this view class runs."""
    own = action_permissions(model, function) if function is not None else None
    if own is not None:
        return own
    view = model.django.view(info) if model.django.used else None
    return view.permissions or () if view is not None else ()


def default_permissions(model):
    """What the settings demand of every view that names no permission classes itself."""
    return next((view.permissions for view in model.django.views.values() if view.permissions_source == "default"), None)


def handler_permissions(model, info, handler):
    """get_permissions() that answers [IsAuthenticated()] for a GET and super().get_permissions() for the rest."""
    method = info.methods.get("get_permissions") if model.django.used else None
    if method is None or not hasattr(method, "node"):
        return None
    known, answer = {}, None

    def side(node):   # what the request is while this handler runs
        text = base.dotted_text(node) or ""
        if text in ("self.request.method", "request.method"):
            return METHOD_OF_ACTION.get(handler) or (handler.upper() if handler in HTTP_HANDLERS else None)
        return handler if text == "self.action" and handler not in HTTP_HANDLERS else None

    def holds(test):
        if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
            inner = holds(test.operand)
            return None if inner is None else not inner
        if isinstance(test, ast.BoolOp):
            parts, stops = [holds(value) for value in test.values], isinstance(test.op, ast.Or)
            return stops if stops in parts else None if None in parts else not stops
        if not isinstance(test, ast.Compare) or len(test.ops) != 1 or side(test.left) is None:
            return None
        other = test.comparators[0]
        try:
            value = {"GET", "HEAD", "OPTIONS"} if base.last_part(base.dotted_text(other) or "") == "SAFE_METHODS" else ast.literal_eval(other)
            return (side(test.left) == value) == isinstance(test.ops[0], ast.Eq) if isinstance(test.ops[0], (ast.Eq, ast.NotEq)) else (
                side(test.left) in value) == isinstance(test.ops[0], ast.In) if isinstance(test.ops[0], (ast.In, ast.NotIn)) else None
        except (TypeError, ValueError):   # method in 5
            return None

    def names(node):
        if isinstance(node, ast.Name):
            return known.get(node.id)
        if isinstance(node, ast.ListComp) and isinstance(node.elt, ast.Call) and not node.elt.args:
            return names(node.generators[0].iter)
        if isinstance(node, (ast.List, ast.Tuple)):
            found = [model.resolve(item.func if isinstance(item, ast.Call) else item, method.file) for item in node.elts]
            return [item.name for item in found] if all(item is not None for item in found) else None
        if isinstance(node, ast.Call) and base.dotted_text(node.func) == "super":
            return None
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get_permissions" or \
                base.dotted_text(node) == "self.permission_classes":
            found = info.attributes.get("permission_classes")
            if found is not None and found.value is not None:
                return model.django.class_names(found.value, found.file or info.file)
            return default_permissions(model)
        return None

    def run(statements):   # True: the method has answered, None: the way is not known
        nonlocal answer
        for statement in statements:
            if isinstance(statement, ast.Return):
                answer = names(statement.value) if statement.value is not None else None
                return True
            if isinstance(statement, ast.If):
                taken = holds(statement.test)
                done = run(statement.body if taken else statement.orelse) if taken is not None else None
                if done is not False:
                    return done
            elif isinstance(statement, ast.Assign) and len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Name):
                known[statement.targets[0].id] = names(statement.value)
            elif not isinstance(statement, (ast.Expr, ast.Pass)):
                return None
        return False

    return answer if run(method.node.body) else None


def lets_only_staff_go_on(test):
    """not request.user.is_superuser, or a part of an "or" that is so: who is no staff does not pass this test."""
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.Or):
        return any(lets_only_staff_go_on(value) for value in test.values)
    return isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not) and tests_staff_flag(test.operand)


def refuses_visitors(model, function, depth=0):
    """if not request.user.is_staff: raise PermissionDenied, in the function itself or in a function it calls first."""
    for node in base.own_nodes(function.node):
        if isinstance(node, ast.If) and lets_only_staff_go_on(node.test) and node.body and (
                isinstance(node.body[-1], ast.Raise) or depth == 0 and isinstance(node.body[-1], ast.Return)):
            return True
        if depth < GUARD_STEPS and isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) \
                and any(refuses_visitors(model, target, depth + 1) for target in model.resolve_call(node.value, function.file)[:1]):
            return True
    return False


def opened_to_all(model, function):
    """permission_classes = [AllowAny] in the code of the view, and the addresses below /internal/ where a middleware asks for the key of a service:
    nobody is a stranger there."""
    if not model.django.used:
        return False
    own = action_permissions(model, function)
    if own:
        return all(name.endswith(".AllowAny") for name in own)
    view = model.django.view(function.cls) if function.cls is not None else model.django.views.get(function.dotted)
    if view is not None and view.permissions_source in ("own", "inherited") and view.permissions and all(name.endswith(".AllowAny") for name in view.permissions):
        return True
    prefixes = service_prefixes(model)
    routes = [url.full_route for url in model.django.urls if url.view == (function.cls or function).name or url.view == getattr(function, "dotted", "")] if prefixes else []
    return bool(routes) and all((route or "").lstrip("^/").startswith(prefixes) for route in routes)


def service_prefixes(model):
    """("internal/",): the beginnings of addresses that a middleware of the project gives only to who shows the key from the settings."""
    kept = model.__dict__.setdefault("_facts", {})
    if "service prefixes" not in kept:
        found = set()
        for file in model.files_with("startswith"):
            for node in base.all_nodes(model.tree(file) or ast.Module([], [])) if "path" in model.source(file) and SERVICE_KEY.search(model.source(file)) else ():
                if isinstance(node, ast.ClassDef) and {"process_request", "__call__"} & {getattr(item, "name", "") for item in node.body} and any(
                        SERVICE_KEY.search(str(getattr(item, "value", "")) if isinstance(item, ast.Constant) else item.attr if isinstance(item, ast.Attribute) else "")
                        for item in ast.walk(node)):
                    found |= {text for test in ast.walk(node) if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not) for text in path_beginnings(test.operand)}
        kept["service prefixes"] = tuple(sorted(found))
    return kept["service prefixes"]


def path_beginnings(node):
    """{"internal/"} of request.path.startswith("/internal/")"""
    if not isinstance(node, ast.Call) or not (base.dotted_text(node.func) or "").endswith((".path.startswith", ".path_info.startswith")) or not node.args:
        return set()
    values = node.args[0].elts if isinstance(node.args[0], ast.Tuple) else [node.args[0]]
    return {text.lstrip("/") for text in (base.constant_value(value) for value in values) if isinstance(text, str) and text.strip("/")}


def staff_only(model, function):
    kept = model.__dict__.setdefault("_facts", {}).setdefault("staff only", {})
    if function.key not in kept:
        kept[function.key] = lets_only_staff_in(model, function)
    return kept[function.key]


def lets_only_staff_in(model, function):
    if STAFF_FOLDER.search(function.file) or refuses_visitors(model, function):
        return True
    own = action_permissions(model, function)
    if any(map(is_staff_right, (handler_permissions(model, function.cls, function.name) if own is None and function.cls is not None else own) or ())):
        return True
    if any(decorator_is_staff(decorator, model, function.file) for decorator in function.node.decorator_list):
        return True
    if function.cls is not None and class_is_staff(model, function.cls, with_permissions=own is None):
        return True
    return False
