"""What speaks against a finding about somebody else's row, although nothing proves it wrong: a condition the model cannot read, a second way to the rows.

    read_doubts(node, file)            [text] for a query; [] when the client names the row directly and everything on the way was understood
    way_doubts(way, serializer) [text] for a request whose body a serializer takes
    view_doubts(info, function)        [text] for a view class or a view function: decorators, permission classes and hooks of the project that look at who comes

A finding with a doubt is still shown, under a name of its own and with the text of the doubt: what is found there has to be read, not believed."""
import ast
import collections
import re

from raccode import guards
from raccode.addresses import routes_of
from raccode.model import base
from raccode.row_access import NOT_A_KEY, NOT_NARROWING, SHORTCUTS, row_access
from raccode.serializer_ways import CALLER_STEPS, CHECKING_METHODS, ROW_LOOKUPS, STORING_METHODS, WRITING_METHODS, serializer_input
from raccode.syntax import called_name

SIGNED_IN = {"is_authenticated", "is_anonymous", "is_active"}
# who comes is not what these ask, or signing in is all they ask
PLAIN_DECORATORS = re.compile(r"(?i)^(?:login_required|api_view|action|require_(?:GET|POST|safe|http_methods)|csrf_\w+|never_cache|cache_\w+|vary_on_\w+|atomic|"
                              r"extend_schema\w*|swagger_auto_schema|method_decorator|authentication_classes|parser_classes|renderer_classes|throttle_\w+|"
                              r"permission_classes|staticmethod|classmethod|property|cached_property|wraps|receiver|shared_task|task|sync_to_async|"
                              r"xframe_\w+|ensure_csrf_cookie|condition|etag|last_modified|gzip_page|override|require_ajax|http_methods?|router|get|post|put|patch|delete|ratelimit|sensitive_\w+)$")
PLAIN_PERMISSIONS = {"IsAuthenticated", "AllowAny", "IsAuthenticatedOrReadOnly"}
VIEW_HOOKS = ("dispatch", "test_func", "has_permission", "get_permissions", "check_permissions", "initial", "setup", "initialize_request")
ANSWERING = {"test_func", "has_permission", "get_permissions"}   # the others may only prepare something
ROUTE_PART = re.compile(r"<(?:\w+:)?(\w+)>|\?P<(\w+)>")
PROVING_CALL = re.compile(r"(?i)^(?:check_password|compare_digest|constant_time_compare|construct_event|verify(?:_\w*(?:sign|token|hmac|secret|webhook)\w*)?|\w*(?:check|valid|verif)\w*_signature|unsign)$")   # who comes is known by a secret
PROGRAM_WORD = re.compile(r"(?i)webhook|(?:^|_)(?:ipn|callback)(?:_|$)|Callback")   # another server calls it, not a person
ADMIN_CLASS = re.compile(r"(?:^|\.)\w*ModelAdmin$")
SIGNING = re.compile(r"(?i)login|auth|permission|sign_?in|require|protect|member")
STORES_ROWS = {"all", "filter", "delete", "create", "bulk_create", "add", "set", "clear", "remove", "save", "refresh_from_db"}
LOGIN_WALL = re.compile(r"(?i)login_?required")   # a middleware that lets nobody pass without signing in
SEARCHES = {"icontains", "contains", "istartswith", "startswith", "search", "iregex", "regex"}
SECRET_FIELD = re.compile(r"(?i)token|secret|api_?key|password|signature|(?:^|_)jti$")
ONE_OF_THEM = re.compile(r"\bget\w*\(|\b(?:pk|\w*id)\s*=")   # request.user.shops.get(pk=pk)
STAMP = re.compile(r"(?:verified|approved|reviewed|checked|updated|modified|edited|deleted|closed)_by$|last_\w+_by$")
PUBLIC_WORD = re.compile(r"(?i)\bpublic(?:ly)?\b")
REFUSING_CALL = re.compile(r"(?i)denied|forbid|refuse|abort|unauthori[sz]ed|redirect")
OWN_PARTS = {"cleaned_data", "fields", "data", "initial_data", "errors", "add_error", "fail", "error_messages"}
MAXIMUM_STEPS = 4


def asks_who(node, file):
    """The code looks at more than whether somebody is signed in: request.user.role, may_open(request.user, shop)."""
    access = row_access()
    for item in ast.walk(node):
        if isinstance(item, ast.Attribute) and item.attr in SIGNED_IN:
            continue
        if isinstance(item, (ast.Name, ast.Attribute)) and access.is_requester(item, file) and not is_stored_row(item, file):
            above = next(iter(access.above(item, file)), None)
            if not (isinstance(above, ast.Attribute) and above.attr in SIGNED_IN):
                return True
    return False


def is_stored_row(node, file):
    """shop_user = super().update(shop_user, data): the row that was written, whatever its name looks like. Only where it is given back, becomes
    the owner of a new row or its own rows are stored: any other place may be the check of what was linked."""
    access, called = row_access(), set()
    while isinstance(node, ast.Attribute):
        node = node.value
    if not isinstance(node, ast.Name):
        return False
    if isinstance(node.ctx, ast.Store):
        return is_super_write(getattr(next(iter(access.above(node, file)), None), "value", None))
    found, last = [item.value for item in access.bindings(node, file)], node
    if not found or not all(map(is_super_write, found)):
        return False
    for above in access.above(node, file):
        if isinstance(above, ast.Call) and last is above.func:
            called.add(called_name(above) if called_name(above) != "save" or not above.args and all(word.arg == "update_fields" for word in above.keywords) else "")
        elif not (isinstance(above, ast.Attribute) and isinstance(last, (ast.Name, ast.Attribute, ast.Call))):
            if isinstance(above, ast.keyword) and last is node:   # Example(owner=shop_user)
                made = next(iter(access.above(above, file)), None)
                return isinstance(made, ast.Call) and access.model_named(made.func, file) is not None
            return isinstance(above, ast.Return) and last is node or isinstance(above, ast.Expr) and bool(called) and called <= STORES_ROWS
        last = above
    return False


def is_super_write(value):
    """super().update(...), super().create(...)"""
    return isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute) and value.func.attr in ("update", "create", "save") \
        and isinstance(value.func.value, ast.Call) and called_name(value.func.value) == "super"


def view_doubts(info, function=None, used=frozenset()):
    """used: the parts of the address the row is found by. A right that looks at one of them may be the check itself."""
    access = row_access()
    model, found = access.model, []
    named = guards.action_permissions(model, function) if function is not None else None   # these are asked, not those of the class
    places = [function] if function is not None else []
    for item in [part for place in places for part in place.node.decorator_list] + [
            part for item in getattr(info, "mro", ()) for part in getattr(getattr(item, "node", None), "decorator_list", ())]:
        inner = item.args[:1] if isinstance(item, ast.Call) and called_name(item) == "method_decorator" else [item]
        for part in [each for part in inner for each in (part.elts if isinstance(part, (ast.List, ast.Tuple)) else [part])]:
            name = base.last_part(base.dotted_text(part.func if isinstance(part, ast.Call) else part) or "")
            if name and not PLAIN_DECORATORS.match(name) and (not names_a_part(part, function) or rights_parts_of(part, function) & used):
                found.append("@" + name)
            own = base.keyword_value(part, "permission_classes") if isinstance(part, ast.Call) and named is None else None
            found += [base.last_part(base.dotted_text(one) or "") for one in (own.elts if isinstance(own, (ast.List, ast.Tuple)) else [])
                      if base.dotted_text(one) and base.last_part(base.dotted_text(one)) not in PLAIN_PERMISSIONS]
    view = model.django.view(info if info is not None else function) if model.django.used else None
    listed = named if named is not None else view.permissions or () if view is not None else ()
    for name in [part for item in listed if not any(base.last_part(part) in PLAIN_PERMISSIONS for part in item.split(" | ")) for part in item.split(" | ")]:
        if base.last_part(name) not in PLAIN_PERMISSIONS and (not class_names_a_part(name, function) or class_parts(name, function) & used):
            found.append(base.last_part(name))
    if info is not None:
        chosen = info.methods.get("get_permissions")
        found += sorted({node.id for node in ast.walk(chosen.node) if isinstance(node, ast.Name) and node.id[:1].isupper() and node.id not in PLAIN_PERMISSIONS} - set(found)
                        ) if hasattr(chosen, "node") else []
    for hook in VIEW_HOOKS if info is not None else ():
        method = info.methods.get(hook)
        if hasattr(method, "node") and method != function and asks_who(method.node, method.file) and (hook in ANSWERING or access.turns_away(method)):
            found.append(hook + "()")
    return found


def only_staff_comes(function):
    """Proven by the code alone, or False: an action whose own list asks for the staff, or a page that only the admin site opens."""
    if function.cls is None or function.cls.methods.get(function.node.name) != function or rights_may_differ(function):
        return False
    wrapped = staff_action(function)
    wrapped = guarded_page(function) if wrapped is None else wrapped
    if wrapped is None:
        return False
    model, name = row_access().model, function.node.name
    for file in model.files_with(name):
        tree = model.tree(file) if not base.is_test_path(file) else None
        for node in ast.walk(tree) if tree is not None else ():   # another address or another method may open it as well
            if isinstance(node, ast.Attribute) and node.attr == name and node not in wrapped or isinstance(node, ast.Constant) and node.value == name:
                return False
    return True


def rights_may_differ(function):
    """A subclass, a decorator of the project or a method called by a name made at run time: the rights written here may not be the ones that hold."""
    if row_access().model.subclasses(function.cls):
        return True
    names = [base.last_part(base.dotted_text(item.func if isinstance(item, ast.Call) else item) or "") for item in function.node.decorator_list]
    return not all(map(PLAIN_DECORATORS.match, names)) or any(
        isinstance(node, ast.Call) and called_name(node) == "getattr" and len(node.args) > 1 and not isinstance(node.args[1], ast.Constant)
        for item in function.cls.mro if getattr(item, "node", None) is not None for node in ast.walk(item.node))


def own_admin_site():
    """An AdminSite of the project asks something else, or the project puts another site or another check in its place: what admin_view() asks is not known."""
    model = row_access().model
    for file in model.files_with("AdminSite"):
        tree = model.tree(file) if not base.is_test_path(file) else None
        for node in ast.walk(tree) if tree is not None else ():
            info = model.class_info(node, file) if isinstance(node, ast.ClassDef) else None
            if info is not None and any(getattr(item, "name", str(item)).endswith("AdminSite") for item in info.mro) and any(map(asks_otherwise, [info, *model.subclasses(info)])):
                return True
    for word in ("has_permission", "admin_view", "admin_site"):
        for file in model.files_with(word):
            tree = model.tree(file) if not base.is_test_path(file) else None
            for node in ast.walk(tree) if tree is not None else ():
                targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, (ast.AnnAssign, ast.AugAssign)) else []
                if any(isinstance(item, ast.Attribute) and item.attr == word or isinstance(item, ast.Name) and item.id == word == "admin_site" for item in targets) or (
                        isinstance(node, base.FUNCTION_NODES) and node.name == word == "admin_site") or (
                        isinstance(node, ast.Call) and called_name(node) == "setattr" and any(isinstance(item, ast.Constant) and item.value == word for item in node.args)):
                    return True
    return False


def asks_otherwise(site):
    """The class decides itself who comes, or stands on a class that cannot be read and is no admin site of a library."""
    return any({"has_permission", "admin_view", "__getattribute__"} & (set(item.own_methods) | set(item.own_attributes)) if hasattr(item, "own_methods")
               else not getattr(item, "known", False) and not getattr(item, "name", str(item)).endswith("AdminSite") for item in site.mro)


def staff_action(function):
    """@action(permission_classes=[IsAdminUser]) of the framework, in a class that does not choose its rights by code. None: it is no such action."""
    model, chosen = row_access().model, {"get_permissions", "check_permissions", "initial", "dispatch"}
    if chosen & set(function.cls.methods) or not all(hasattr(item, "node") or getattr(item, "known", False) for item in function.cls.mro):
        return None   # a library class that cannot be read may choose the rights as well
    for call in guards.action_of(function).node.decorator_list:
        if isinstance(call, ast.Call) and model.resolved_name(base.dotted_text(call.func) or "", function.file) == "rest_framework.decorators.action":
            classes = base.keyword_value(call, "permission_classes")
            if isinstance(classes, (ast.List, ast.Tuple)) and any(
                    model.resolved_name(base.dotted_text(item) or "", function.file) == "rest_framework.permissions.IsAdminUser" for item in classes.elts):
                return []
    return None


def guarded_page(function):
    """[self.page] of path("page/", self.admin_site.admin_view(self.page)) in get_urls() of the admin class itself. None: nothing guards it there."""
    routes = function.cls.own_methods.get("get_urls")
    if not hasattr(routes, "node") or not any(not hasattr(item, "node") and ADMIN_CLASS.search(getattr(item, "name", str(item))) for item in function.cls.mro):
        return None
    found = [item for node in base.own_nodes(routes.node) if isinstance(node, ast.Call) and base.dotted_text(node.func) == "self.admin_site.admin_view"
             for item in node.args if base.dotted_text(item) == "self." + function.node.name]
    return found if found and not own_admin_site() else None


def names_a_part(decorator, function):
    """@may_edit("shop_id") on edit(request, shop_id, pk): what it asks about is written there, and it is not this row, or the read would be checked."""
    return bool(rights_parts_of(decorator, function))


def rights_parts_of(decorator, function):
    if function is None:
        return set()
    given = {item.name for item in function.parameters}
    read = [parts for item, _, parts in row_access().checking_decorators(function) if item is decorator]
    return (set().union(*read) | {node.value for node in ast.walk(decorator) if isinstance(node, ast.Constant) and isinstance(node.value, str)}) & given if read else set()


def class_names_a_part(name, function):
    """has_permission() reads view.kwargs["space_id"]: the row was found by another key."""
    return bool(class_parts(name, function))


def class_parts(name, function):
    access = row_access()
    definition = access.model.lookup(name) if function is not None else None
    info = access.model.class_info(definition) if definition is not None and definition.kind == "class" else None
    method = info.methods.get("has_permission") if info is not None else None
    if not hasattr(method, "node"):
        return set()
    through_view = {node.attr for node in ast.walk(method.node) if isinstance(node, ast.Attribute) and getattr(node.value, "id", "") == "view"}   # view.space_id
    return set(access.address_parts(method.node)) - NOT_A_KEY | through_view & {item.name for item in function.parameters}


def body_doubts(function):
    """if not may_edit(request.user): return ..., check_access(request, shop): a condition on who comes that was not taken for a check."""
    access, found = row_access(), []
    for node in access.body(function):
        if isinstance(node, ast.If) and any(map(stops, node.body + node.orelse)) and (asks_who(node.test, function.file) or gets_request(node.test)):
            found.append("the condition in line {}".format(node.lineno))
        elif isinstance(node, ast.Call) and PROVING_CALL.search(called_name(node) or ""):
            found.append("{}() in line {}".format(called_name(node), node.lineno))
        elif isinstance(node, (ast.Expr, ast.Assign)) and isinstance(node.value, ast.Call) and access.read_at(node.value, function.file) is None and hears_who(
                node.value, function.file) and any(turns_away(target) for target in access.model.resolve_call(node.value, function.file)[:2]):
            found.append("{}() in line {}".format(called_name(node.value), node.lineno))
    return found + answers_with_refusal(function)


def answers_with_refusal(function):
    """denied = only_admins(request); if denied: return denied"""
    asked = {target.id: node.value for node in row_access().body(function) if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)
             and row_access().read_at(node.value, function.file) is None and any(isinstance(item, ast.Name) and item.id == "request" for item in node.value.args)
             for target in node.targets if isinstance(target, ast.Name)}
    return ["{}() in line {}".format(called_name(asked[name]), asked[name].lineno) for node in row_access().body(function) if isinstance(node, ast.If)
            and node.body and isinstance(node.body[-1], (ast.Return, ast.Raise)) for name in sorted({item.id for item in ast.walk(node.test) if isinstance(item, ast.Name)} & set(asked))]


def hears_who(call, file):
    """refuse(request, shop), self.refuse(shop)"""
    return isinstance(call.func, ast.Attribute) and getattr(call.func.value, "id", "") == "self" or any(
        row_access().is_requester(item, file) or isinstance(item, ast.Name) and item.id == "request" for item in call.args)


def stops(statement):
    return isinstance(statement, (ast.Return, ast.Raise)) or isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call) \
        and bool(REFUSING_CALL.search(called_name(statement.value) or ""))


def gets_request(test):
    """if not IsMember().has_permission(request, self): ..."""
    return any(isinstance(node, ast.Call) and any(isinstance(value, ast.Name) and value.id == "request" for value in node.args) for node in ast.walk(test))


def turns_away(function):
    return hasattr(function, "node") and any(isinstance(item, ast.Raise) for item in base.own_nodes(function.node)) and asks_who(function.node, function.file)


def is_direct(value, file, steps=0):
    """The value is what the client sent, not a row, a part of one or what a function made of it."""
    access = row_access()
    value = value.value if isinstance(value, ast.keyword) else value
    if isinstance(value, ast.Name) and steps < MAXIMUM_STEPS:
        found = access.bindings(value, file)
        return any(item.kind == "parameter" and is_part_of_route(value, file) or item.kind != "parameter" and item.value is not None and is_direct(item.value, file, steps + 1)
                   for item in found)
    if any(isinstance(item, ast.Call) and (access.read_at(item, file) is not None or called_name(item) in SHORTCUTS or called_name(item) in ("get_object", "first", "last"))
           for item in ast.walk(value)):
        return False
    if isinstance(value, ast.Attribute) and isinstance(value.value, ast.Name) and value.value.id not in ("self", "request"):
        return value.attr in ("data", "cleaned_data", "validated_data")
    if isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id in ("int", "str", "UUID", "list", "set") and value.args:
        return is_direct(value.args[0], file, steps + 1)
    return bool(access.from_client(value, file))


def is_part_of_route(name, file):
    """def show(request, company): the company comes from a decorator when no route of the view has such a part."""
    function = row_access().model.enclosing_function(name, file)
    if function is None:
        return False
    texts = [url.full_route or url.route for owner in {function, function.cls} - {None} for url in routes_of(owner)]
    texts = [text for text in texts if text]
    if not texts:
        return True
    return name.id in {part for text in texts for found in ROUTE_PART.findall(text) for part in found if part} or name.id in ("pk", "id")


def read_doubts(node, file):
    access = row_access()
    read = access.read_at(access.own_node(node, file), file)
    if read is None or read.function is None:
        return []
    found = []
    keys = [word for name, values in access.steps(read) if name not in NOT_NARROWING for value in values for word in access.conditions(value, file)
            if word.arg and access.from_client(word, file)]
    direct = [word for word in keys if is_direct(word.value, file)]
    if not keys and any(item.name == "request" for item in read.function.parameters):   # a helper gets the value by a parameter
        found.append("it is not seen which value of the client names the row")
    elif keys and not direct:
        found.append("the value of {} comes over another row".format(keys[0].arg))
    elif keys and all(is_link(read.model, word.arg) for word in direct):
        found.append("the client names a row of {}, not this one".format(direct[0].arg.split("__")[0].removesuffix("_id")))
    searched = [word.arg for word in keys if word.arg.rsplit("__", 1)[-1] in SEARCHES]
    if searched and len(searched) == len(keys):
        found.append("the client searches by {}, it names no row".format(searched[0]))
    if not keeps_by_id(read.model.name):
        found.append("other code lists the rows of {} by their owner, but none refuses an id of somebody else".format(read.model.cls.short_name))
    secret = next((word.arg for call in base.own_nodes(read.function.node) if isinstance(call, ast.Call) and called_name(call) in ROW_LOOKUPS for word in call.keywords
                   if word.arg and SECRET_FIELD.search(word.arg)), None)
    if secret:
        found.append("the client shows that he knows a secret: {}".format(secret))
    written = [field for name, field in read.model.fields.items() if field.primary_key or name in {word.arg for word in direct}]
    if any(field.type == "UUIDField" for field in written) and not asks_to_sign_in(read.function):
        found.append("the id is a random UUID and the view asks nobody to sign in: a link for everybody who has it")
    used = frozenset(part for word in direct for part in access.address_parts(word.value)) | {node.id for word in direct for node in ast.walk(word.value) if isinstance(node, ast.Name)}
    for word in [word for _, values in access.steps(read) for value in values for word in access.conditions(value, file)]:
        if isinstance(word.value, ast.Name) and word not in direct:   # the rows are kept to a parent, and a right may ask for that parent
            used |= {part for item in access.bindings(word.value, file) if item.value is not None and access.read_at(item.value, file) is not None
                     for part in access.address_parts(item.value) | {node.id for node in ast.walk(item.value) if isinstance(node, ast.Name)}}
    if read.function.node.name in (*VIEW_HOOKS, "has_object_permission"):
        found.append("the row is read by the check itself, {}()".format(read.function.node.name))
    if guards.opened_to_all(access.model, read.function) or is_for_visitors(read.function):
        found.append("nobody has to sign in for this address: it may be meant for everybody")
    else:
        found += shown_to_visitors(read.model, read.function)
    found += shown_to_all(read.model.name, apart_from=read.function) + unrouted(read.function.cls or read.function)
    if any(PROGRAM_WORD.search(owner.name.rsplit(".", 1)[-1]) for owner in (read.function, read.function.cls) if owner is not None):
        found.append("another server calls the view, not a person")
    if speaks_of_public(read.function):
        found.append("the view calls itself public")
    return found + hidden_file(file) + view_doubts(read.function.cls, read.function, used) + body_doubts(read.function) + caller_doubts(read.function) + only_narrows(access.own_node(node, file), file)


def caller_doubts(function, steps=CALLER_STEPS):
    """fetch(recording) is called by a view that asks before it: the doubts every caller has. One caller without a doubt is enough for none."""
    access = row_access()
    if steps == 0 or access.serves(function):
        return []
    sites = [site for site in access.callers(function) if site.function is not None and not base.is_test_path(site.file)]
    found = [view_doubts(site.function.cls, site.function) + body_doubts(site.function) + caller_doubts(site.function, steps - 1) for site in sites]
    return min(found, key=len, default=[])


def only_narrows(node, file):
    """note = Note.objects.get(pk=pk); Comment.objects.filter(note=note, user=request.user): the row itself goes nowhere."""
    access = row_access()
    around = next(iter(access.above(node, file)), None)
    if not isinstance(around, ast.Assign) or around.value is not node or not isinstance(around.targets[0], ast.Name):
        return []
    name, function = around.targets[0].id, access.model.enclosing_function(node, file)
    body = list(base.own_nodes(function.node)) if function is not None else []
    asked = {id(word.value) for call in body if isinstance(call, ast.Call) and called_name(call) in ROW_LOOKUPS for word in call.keywords}
    uses = [item for item in body if isinstance(item, ast.Name) and item.id == name and isinstance(item.ctx, ast.Load)]
    return ["the row only narrows another query"] if uses and all(id(item) in asked for item in uses) else []


def keeps_by_id(model_name):
    """Shop.objects.get(pk=pk, owner=request.user) somewhere, or a view whose get_queryset() keeps to the owner. A page «my posts» alone does not say that the posts
    are a secret."""
    access, seen = row_access(), {}
    for file, line, why, _, owner in access.practice(model_name).kept:
        if hasattr(owner, "own_methods") or not why.startswith("narrowed"):
            return True
        if "rows of the user" in why and ONE_OF_THEM.search(access.model.source(file).split("\n")[line - 1]):
            return True
        if file not in seen:
            seen[file] = {node.lineno for node, read in access.reads_in(file) if read.model.name == model_name and access.by_client_id(read)}
        if line in seen[file]:
            return True
    return not access.practice(model_name).kept


def asks_to_sign_in(function):
    """Any sign of it: a decorator, a base class, a permission class, a look at request.user."""
    info = function.cls
    view = row_access().model.django.view(info if info is not None else function)
    return bool(function.node.decorator_list or view is not None and (view.permissions or view.guards) or info is not None and len(info.mro) > 2) or any(
        isinstance(node, ast.Attribute) and node.attr == "user" for node in ast.walk(function.node))


def shown_to_visitors(table, apart_from):
    """Another address that asks nobody to sign in reads rows of the table: by an id, or all of them."""
    access, name = row_access(), table.cls.short_name
    kept = access.model.__dict__.setdefault("_facts", {}).setdefault("shown to visitors", {})
    if table.name not in kept:
        places = [(file, node.lineno, read.function) for file in access.model.files_with(name) if not base.is_test_path(file)
                  for node, read in access.reads_in(file) if read.model.name == table.name and read.function is not None and not access.changes_rows(read.function)]
        kept[table.name] = [(file, line, function) for file, line, function in places if access.serves(function) and (
            guards.opened_to_all(access.model, function) or is_for_visitors(function))]
    other = next((item for item in kept[table.name] if item[2] != apart_from), None)
    return ["{}:{} reads {} for people who did not sign in".format(other[0], other[1], name)] if other is not None else []


def asks_somewhere_to_sign_in(model):
    """Only in a project that asks for it at other addresses does a view without it stand out."""
    kept = model.__dict__.setdefault("_facts", {})
    if "asks to sign in" not in kept:
        kept["asks to sign in"] = any(not base.is_test_path(file) for word in ("login_required", "LoginRequiredMixin", "IsAuthenticated") for file in model.files_with(word))
    return kept["asks to sign in"]


def is_for_visitors(function):
    """The view is served, and neither its own code nor the settings ask anybody to sign in, as they do elsewhere."""
    model, info = row_access().model, function.cls
    if not asks_somewhere_to_sign_in(model) or not row_access().serves(function) or any(not PLAIN_DECORATORS.match(name) or SIGNING.search(name) for name in decorator_names(function, info)):
        return False
    if model.files_with("MIDDLEWARE") and any(LOGIN_WALL.search(model.source(file)) for file in model.files_with("MIDDLEWARE")):
        return False
    view = model.django.view(info if info is not None else function)
    if view is None or view.guards or any(
            base.last_part(name) != "AllowAny" for name in (guards.permissions_of(model, info, function) if info is not None else view.permissions or ())) or info is not None and (
            not all(hasattr(item, "node") or getattr(item, "known", False) for item in info.mro) or any(SIGNING.search(getattr(item, "name", "")) for item in info.mro)):
        return False
    return not any(isinstance(node, ast.Attribute) and node.attr == "user" for node in ast.walk(function.node))


def decorator_names(function, info):
    parts = [part for item in [function, *getattr(info, "mro", ())] for part in getattr(getattr(item, "node", None), "decorator_list", ())]
    return [base.last_part(base.dotted_text(node.func if isinstance(node, ast.Call) else node) or "") for node in parts]


def is_link(table, lookup):
    """shop_id=..., shop__pk=...: the key of another table."""
    name = lookup.split("__")[0]
    written, relation = table.fields.get(name), table.relations.get(name.removesuffix("_id"))
    return relation is not None and relation.forward and not (written is not None and (written.primary_key or written.unique))


def way_doubts(way, serializer, names=frozenset()):
    """The same for a request whose body a serializer takes. names: the field in question."""
    if way.view is None or way.view.cls is None:
        return (inner_doubts(way, serializer) + body_of_server(way, names) + view_doubts(way.function.cls, way.function) + body_doubts(way.function)) if way.function is not None else []
    cls, found = way.view.cls, unrouted(way.view.cls)
    method = cls.methods.get("get_serializer_class")
    if (way.function is None or any(isinstance(node, ast.Call) and called_name(node) == "get_serializer" for node in base.own_nodes(way.function.node))) \
            and hasattr(method, "node") and len({ast.unparse(value) for value in guards.returned_by(method)}) > 1:
        found.append("get_serializer_class() may give another class there")
    for name in WRITING_METHODS.get(way.action, (way.action,)):
        method = cls.methods.get(name)
        if hasattr(method, "node"):
            found += [text for text in view_doubts(None, method)] + body_doubts(method)
    for name in CHECKING_METHODS + STORING_METHODS.get(way.action, ()):
        method = serializer.cls.methods.get(name)
        if hasattr(method, "node") and asks_who(method.node, method.file):
            found.append("{}() of {}".format(name, serializer.cls.short_name))
    return found + body_of_server(way, names) + hidden_file(cls.file) + [
        text for text in view_doubts(cls, way.function) if text not in told_by_the_object(way.view, serializer)]


def told_by_the_object(view, serializer):
    """The names of the permissions of a view that look at nothing but the row of the address. None of them when the code may ask them about a linked row."""
    names = collections.defaultdict(list)
    for name in view.permissions or ():
        names[base.last_part(name)].append(name)
    if not all(hasattr(item, "node") or getattr(item, "known", False) for item in view.cls.mro) or any(
            may_ask_a_right(method.node, names) for info in (view.cls, serializer.cls) for item in info.mro for method in getattr(item, "own_methods", {}).values() if hasattr(method, "node")):
        return set()
    return {last for last, same in names.items() if all(map(asks_for_the_object_only, same))}


def may_ask_a_right(method, rights):
    """self.check_object_permissions(request, shop), IsOwner(), ask_about(self, shop), self.context["view"]: the right may be asked about another row."""
    whole = {id(node.value) for node in ast.walk(method) if isinstance(node, ast.Attribute)}
    return any("permission" in (getattr(node, "attr", "") or getattr(node, "id", "")).lower() or isinstance(node, ast.Name) and (
        node.id in rights or node.id == "self" and id(node) not in whole) or isinstance(node, ast.Constant) and node.value == "view" for node in ast.walk(method))


def asks_for_the_object_only(name):
    """has_object_permission() that compares obj.user with request.user and looks at nothing else: the owner may write, and what he links is not asked."""
    model = row_access().model
    definition = model.lookup(name)
    info = model.class_info(definition) if definition is not None and definition.kind == "class" else None
    method = info.methods.get("has_object_permission") if info is not None else None
    if not hasattr(method, "node") or hasattr(info.methods.get("has_permission"), "node") or len(method.node.args.args) != 4 or not all(
            hasattr(item, "node") or getattr(item, "known", False) for item in info.mro):
        return False
    _own, request, view, row = (item.arg for item in method.node.args.args)
    parts = list(ast.walk(method.node))
    names = [node for node in parts if isinstance(node, ast.Name)]
    asked = {node.attr for node in parts if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == request}
    whole = {id(node.value) for node in parts if isinstance(node, ast.Attribute)}
    compared = any(isinstance(node, ast.Compare) and {request, row} <= {item.id for item in ast.walk(node) if isinstance(item, ast.Name)} for node in parts)
    return compared and asked <= {"user", "method"} and not any(node.id == view or node.id == request and id(node) not in whole for node in names)


def body_of_server(way, names):
    """row = {"owner": request.user.pk}; self.get_serializer(data=row): the view seems to write the field itself, or to give the serializer no data at all.
    Later lines may still put something of the client into the row."""
    access, method, body, file = row_access(), way.function, way.data, way.file
    if way.function is None and body is None:
        method = next((way.view.cls.methods[name] for name in WRITING_METHODS.get(way.action, ()) if not name.startswith("perform_")
                       and hasattr(way.view.cls.methods.get(name), "node")), None)
        calls = [node for node in base.own_nodes(method.node) if isinstance(node, ast.Call)] if method is not None else []
        made = [node for node in calls if called_name(node) == "get_serializer"]
        given = [value for value in (base.keyword_value(node, "data") for node in made) if value is not None]
        if made and not given and not any(called_name(node) == "super" for node in calls) and all(len(node.args) == 1 for node in made):
            return ["{}() of {} seems to give the serializer no data".format(method.name.rsplit(".", 1)[-1], way.view.cls.short_name)]
        body, file = (given[0], method.file) if len(given) == 1 else (None, file)
    rows = [item.value for item in access.bindings(body, file)] if isinstance(body, ast.Name) else [body]
    if not names or not rows or not all(isinstance(row, ast.Dict) and all(isinstance(key, ast.Constant) for key in row.keys) for row in rows):
        return []
    sent = any(key.value in names and access.from_client(value, file) for row in rows for key, value in zip(row.keys, row.values))
    return [] if sent else ["the view builds the data itself in line {}".format(rows[0].lineno)]


def inner_doubts(way, serializer):
    """ShopSerializer.create() makes an AddressSerializer(data=...) in itself, and no request gives data to the ShopSerializer."""
    model, inputs = row_access().model, serializer_input()
    outer = model.django.serializer(way.function.cls) if way.function.cls is not None else None
    return ["no way of data into {} is found".format(way.function.cls.short_name)] if outer is not None and outer is not serializer and not inputs.ways(outer) else []


def link_doubts(info, names):
    """The serializer or the form, also a base class of it, looks at the row it was given: validate_shop() that refuses, self.fields["shop"].queryset = ..."""
    found = []
    for method in {method for item in info.mro for method in getattr(item, "own_methods", {}).values() if hasattr(method, "node")}:
        own = method.name.rsplit(".", 1)[-1]
        refuses = any(isinstance(node, ast.Raise) for node in base.own_nodes(method.node))
        if refuses and own in {prefix + name for name in names for prefix in ("validate_", "clean_")} and looks_beyond(method) or refuses and own in ("validate", "clean") and compares_part(method, names) \
                or sets_choices(method, names):
            found.append("{}() of {}".format(own, method.cls.short_name))
    return sorted(found)


def looks_beyond(method):
    """The value is held against something else the form knows: self.instance, self.user. shop.is_closed alone tells nothing about who comes."""
    return any(isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "self" and node.attr not in OWN_PARTS
               for node in base.own_nodes(method.node))


def is_read(info, name):
    """form.cleaned_data["shop"] anywhere, or the form saves the field: Meta.fields has it."""
    model = row_access().model
    meta = next((meta for meta in (model.django.meta_class(item) for item in info.mro if hasattr(item, "own_attributes")) if meta is not None), None)
    listed = meta.attributes.get("fields") if meta is not None else None
    names = base.string_elements(listed.value) if listed is not None and listed.value is not None else None
    if meta is None or names is None or name in names:
        return True
    return any(isinstance(node, ast.Constant) and node.value == name for file in model.files_with(name) if not base.is_test_path(file) and model.tree(file) is not None
               for part in ast.walk(model.tree(file)) if isinstance(part, (ast.Subscript, ast.Call)) for node in ([part.slice] if isinstance(part, ast.Subscript) else part.args)
               if (base.dotted_text(part.value if isinstance(part, ast.Subscript) else getattr(part.func, "value", None)) or "").endswith("cleaned_data"))


def compares_part(method, names):
    """stop.route_id != route.id"""
    return any(isinstance(side, ast.Attribute) and side.attr not in ("id", "pk") and base.last_part(base.dotted_text(side.value) or "") in names
               for node in base.own_nodes(method.node) if isinstance(node, ast.Compare) and not any(
                   isinstance(side, ast.Constant) for side in [node.left, *node.comparators]) for side in [node.left, *node.comparators])


def sets_choices(method, names):
    return any(isinstance(node, ast.Attribute) and node.attr == "queryset" and isinstance(node.ctx, ast.Store) and isinstance(node.value, ast.Subscript)
               and base.constant_value(node.value.slice) in names for node in base.own_nodes(method.node))


def unrouted(info):
    """The project writes its routes where they can be read, and none leads to this view."""
    model, is_class = row_access().model, hasattr(info, "own_methods")
    if not model.django.used or not any(url.view for url in model.django.urls) or routes_of(info):
        return []
    if is_class and any(routes_of(child) for child in model.subclasses(info)) or model.django.view(info) is None and not (
            not is_class and [item.name for item in info.parameters[:1]] == ["request"]):
        return []
    return ["no route of {} is found".format(info.short_name if is_class else info.name.rsplit(".", 1)[-1])]


def hidden_file(file):
    """views.py beside a package views/: Python imports the package, so nobody reaches the module."""
    folder = file.removesuffix(".py")
    return ["the package {}/ stands beside this file, and Python imports the package".format(folder)] if folder + "/__init__.py" in row_access().model.files else []


def speaks_of_public(function):
    texts = [ast.get_docstring(owner.node) or "" for owner in (function, function.cls) if owner is not None]
    return any(PUBLIC_WORD.search(text) for text in texts + [function.name.rsplit(".", 1)[-1].replace("_", " ")])


def shown_to_all(model_name, apart_from=None):
    """The choices of a link are no secret when a list for everybody has them, or a page that shows any of them by its id."""
    access, name = row_access(), model_name.rsplit(".", 1)[-1]
    if not has_people(access.model.django.model(model_name)):
        return ["no field of {} leads to a person".format(name)]
    if access.practice(model_name).shown:
        return ["other code shows rows of {} to everybody".format(name)]
    for info, _ in access.views_of(access.model.django.model(model_name)):
        method = info.methods.get("get_queryset")
        given = guards.returned_by(method) if hasattr(method, "node") else []
        if len(given) > 1 and any(access.asks(value, method.file) for value in given) and any(gives_all(value, method.file) for value in given):
            return ["one way through get_queryset() of {} gives all rows of {}".format(info.short_name, name)]
    opened = next((item for item in access.practice(model_name).open if not item[3] and item[4] != apart_from and item[4] != getattr(apart_from, "cls", None)
                   and getattr(item[4], "cls", None) != (getattr(apart_from, "cls", None) or 0)), None)
    return ["{}:{} gives a row of {} to anybody by its id".format(opened[0], opened[1], name)] if opened else []


def has_people(table):
    """The row, or a row it is a part of, names a person, or people are listed for that one: job.space, Member(space, user). Bookmark(user, article) does not make
    the article somebody's."""
    model = row_access().model
    if table is None or row_access().practice(table.name).named or lists_people(table):
        return True
    seen, level = {table.name}, [table]
    for _ in range(MAXIMUM_STEPS):
        level = [parent for item in level for relation in item.relations.values() if relation.forward and relation.target and relation.target not in seen
                 for parent in [model.django.model(relation.target)] if parent is not None]
        seen |= {parent.name for parent in level}
        if any(lists_people(parent) or any(not relation.forward and relation.target and lists_people(model.django.model(relation.target))
                                           for relation in parent.relations.values()) for parent in level):
            return True
    return False


def lists_people(table):
    """A link to a user, but for the one who only checked or changed the row last."""
    return table is not None and any(relation.forward and not STAMP.match(name) and serializer_input().leads_to_user(table, name) for name, relation in table.relations.items())


def gives_all(value, file):
    """Shop.objects.all(), self.queryset, super().get_queryset()"""
    if isinstance(value, ast.Name):
        found = [item.value for item in row_access().bindings(value, file)]
        return bool(found) and all(item is not None and not isinstance(item, ast.Name) and gives_all(item, file) for item in found)
    text = base.dotted_text(value) or ast.unparse(value)
    return text in ("self.queryset", "super().get_queryset()") or bool(re.fullmatch(r"(?:self\.queryset|\w+\.objects)(?:\.(?:all|select_related|prefetch_related|order_by)\([^()]*\))+", text))
