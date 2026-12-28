"""Whose rows a query reads: does this place keep to the rows of the one who asks, and does the project keep to them elsewhere.

    access = row_access()                  # one per run
    access.asks(node, file)                True: the value says who asks (request.user, the shop put on the request, a parameter user)
    access.from_client(node, file)         True: the client chooses the value; False: it does not; None: not known
    access.guard(read)                     what keeps the row of this query to the one who asks; "" when the function, its view, its decorators and
                                           the callers in its module hold no check; NOT_KNOWN when a check may stand farther away
    access.practice(model_name)            Practice(kept, open, served, named, shown): the other reads of the model that serve requests
    access.first_owner(table, place)       whose the rows of a table are that no other code reads for everybody; "" when nothing says it
    open_read(node, file), open_view(class_node, file)
                                           "file:line" of a place that keeps the table to its users while this one does not; "" without a proof

A table is private when the project itself treats it so: its other reads for clients narrow the rows to the user or his
organization. A field named user is no proof: a public profile has one too."""
import ast
import collections
import re

from raccode.index import AUDIT_OWNER_FIELDS, NOT_OWNER_ROLE_PATTERN, OWNER_FIELD_NAMES
from raccode.guards import action_permissions, asks_a_right, class_is_staff, opened_to_all, permissions_of, staff_only
from raccode.model import base
from raccode.model.reach import named_nodes
from raccode.model.scopes import comprehension_binding
from raccode.secret_names import is_log_secret_name
from raccode.shared import call_arguments, files_with, is_in_branch, node_place, project_model
from raccode.syntax import called_name

NOT_KNOWN = "not known"
Read = collections.namedtuple("Read", "model call top file function")
Practice = collections.namedtuple("Practice", "kept open served named shown")   # named: a lookup compares a field with who asks; shown: a list for everybody, a right to the whole table
MAXIMUM_DEPTH = 5
OWNER_MARK = "owner "
NOT_A_KEY = {"self", "request", "cls"}   # request.POST["shop"]: the name says nothing about the row
MAXIMUM_CLIENT_DEPTH = 12
MINIMUM_KEPT = 2      # one narrowed read is no habit of the project
KEPT_FOR_ONE_OPEN = 3 # a table many places read without a question is not private
MINIMUM_TABLE = 3     # route names that make a dictionary a table of routes
MAXIMUM_READS = 200
MAXIMUM_CALLERS = 30
SHORTCUTS = {"get_object_or_404", "get_list_or_404", "aget_object_or_404", "aget_list_or_404", "get_object_or_none", "get_or_404"}
# current_time, current_value and get_current_timezone() are not the one who asks
PARTY = r"(?:user|member|account|actor|person|profile|owner|shop|organi[sz]ation|org|tenant|team|workspace|space|company|customer|employee|session|group|role)"
USER_PARAMETER = re.compile(r"^(?:user|member|actor|account|requester|viewer|auth|identity|principal|current_" + PARTY + r"(?:_ids?)?|\w+_user|user_?(?:id|obj|profile|context))$")
# get_current_organization(), get_shop(request)
CURRENT_CALL = re.compile(r"(?i)^(?:get_)?(?:current|active|request)_(?:request|" + PARTY + r")(?:_\w+)?$|^get_(?!user_model$)(?:user|shop|organi[sz]ation|tenant|org|account|team|workspace|space)\w*$")
# parts of a request that say nothing about who sent it
PLAIN_REQUEST_PARTS = {"GET", "POST", "FILES", "META", "body", "data", "query_params", "method", "path", "path_info", "scheme", "resolver_match",
                       "content_type", "headers", "COOKIES", "build_absolute_uri", "get_full_path", "args", "form", "json", "values", "url",
                       "kwargs", "parser_context", "accepted_renderer", "encoding", "content_params", "get_host", "is_secure", "LANGUAGE_CODE"}
CLIENT_PARTS = {"GET", "POST", "FILES", "body", "data", "query_params", "args", "form", "json", "values", "kwargs"}
CREDENTIAL_PARTS = {"headers", "META", "COOKIES"}
CHECKED_INPUT = {"cleaned_data", "validated_data", "initial_data"}   # the client's values after the form or the serializer looked at them
ROW_CALLS = {"get_object", "get_queryset", "filter_queryset", "get_current_user"}
NOT_NARROWING = {"exclude", "annotate", "alias", "prefetch_related", "select_related", "order_by", "only", "defer", "extra", "values", "values_list",
                 "aggregate", "update", "create", "bulk_create", "get_or_create", "update_or_create", "using", "count", "exists", "delete"}
ACCESS_CALL = re.compile(r"(?i)permission|permitted|perms?$|access|(?:^|_)can_|allowed|authori[sz]|owner|belongs|member|visible|restrict")
ADDING = {"add", "append", "extend", "update", "insert"}
CREATING = {"post": "create", "perform_create": "create"}
ONLY_YES_OR_NO = {"exists", "aexists"}
ALL_AT_ONCE = {"exists", "aexists", "count", "acount", "aggregate", "aaggregate", "update", "aupdate", "delete", "adelete"}
LISTING_VIEWS = ("rest_framework.mixins.ListModelMixin", "django.views.generic.list.MultipleObjectMixin")
MAKING = {"create", "bulk_create", "acreate", "abulk_create"}
CHANGING_HANDLERS = {"post", "put", "patch", "delete", "create", "update", "partial_update", "destroy", "perform_create", "perform_update", "perform_destroy"}
HANDLERS = CHANGING_HANDLERS | {"get", "head", "options", "list", "retrieve"}
CHANGING_CALLS = {"save", "delete", "create", "bulk_create", "bulk_update", "get_or_create", "update_or_create"}
CHANGING_LINKS = {"update", "add", "remove", "set", "clear"}
SERVING_VIEWS = ("rest_framework.generics.GenericAPIView", "django.views.generic.list.MultipleObjectMixin", "django.views.generic.detail.SingleObjectMixin")
CLASS_HOOKS = {"dispatch", "initial", "setup", "check_permissions", "before_request"}   # they run before every request, whatever they do
WHO_PARTS = {"user", "auth", "session", "user_id", "tenant", "organization", "account"}
CLASS_CHECKS = ("dispatch", "initial", "setup", "check_permissions", "test_func", "has_permission", "check_object_permissions", "before_request")
KEPT_PARENT_MAPS, KEPT_PLACES, KEPT_BODIES, KEPT_CALLERS = 24, 2, 300, 1000
MODEL_RIGHTS = "rest_framework.permissions.DjangoModelPermissions"
SERVICE_PATHS = re.compile(r"(?:^|/)(?:migrations|management|fixtures|scripts|admin\.py|conftest\.py)(?:/|$)")
PROGRAM_KEY = re.compile(r"(?i)api_?key|service|internal|signature|webhook|machine|worker")
PUBLIC_STATE = re.compile(r"(?i)(?:^|_)(?:public|published)$")
SIGNED = re.compile(r"(?:^|\.)(?:unsign|unsign_object|signing\.loads|jwt\.decode)$")   # what the server signed is not what the client chose
INNER_QUERIES = {"Prefetch", "Subquery", "Exists"}
KEY_LOOKUP = re.compile(r"(?i)(?:^|_)(?:key|code|hash|nonce|signature|digest|token|secret)$")   # who knows it is who it belongs to
RANDOM_CALL = re.compile(r"(?i)random|token_(?:urlsafe|hex)|uuid4|(?:gen|generate|make|create)_(?:token|key)")
ID_PART = re.compile(r"(?:^|_)(?:pk|id)$")
ID_LOOKUP = re.compile(r"(?:^|__)(?:pk|id|uuid|slug)(?:__in)?$")


def plain(value):
    return value.value if isinstance(value, ast.keyword) else value


def make_room(kept, most):
    """A table with an entry for every node of a file is several times the file: only those of the last files stay."""
    while len(kept) >= most:
        del kept[next(iter(kept))]


def last_text(node):
    """"order" of request.data["order"] and request.data.get("order")."""
    key = node.slice if isinstance(node, ast.Subscript) else node.args[0] if isinstance(node, ast.Call) and called_name(node) == "get" and node.args else None
    return base.constant_value(key) if key is not None else None


def left_side(node):
    """request.user.shops of request.user.shops.filter(...).order_by(...): what a chain of calls starts with, step by step."""
    while isinstance(node, (ast.Call, ast.Attribute)):
        yield node
        node = node.func if isinstance(node, ast.Call) else node.value


def name_of_rows(table, relation):
    return (relation.related_name or "%(class)s_set").replace("%(class)s", table.cls.short_name.lower())


def is_logger(node):
    return "log" in (base.dotted_text(node) or "").lower()


def targets_of(node):
    """The left side of an assignment: also of document: Document = get_object_or_404(...)."""
    return node.targets if isinstance(node, ast.Assign) else [node.target]


def is_text(value):
    """name = _("Add {n} rows").format(n=len(rows)): a text about the rows is not the rows."""
    return isinstance(value, ast.JoinedStr) or isinstance(value, ast.Call) and called_name(value) in ("format", "len", "join") \
        or isinstance(value, ast.BinOp) and isinstance(value.op, ast.Mod) and isinstance(value.left, ast.Constant) and isinstance(value.left.value, str)


def makes_object(value):
    """form = ShopForm(initial={"shop": shop}): the new object is not the row, a question to it is no question to the row."""
    return isinstance(value, ast.Call) and called_name(value)[:1].isupper()


def row_access():
    kept = project_model().__dict__.setdefault("_facts", {})
    if "row_access" not in kept:
        kept["row_access"] = RowAccess(project_model())
    return kept["row_access"]


def is_of_base(call):
    """super().initial(request, *args, **kwargs)"""
    return isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Call) and called_name(call.func.value) == "super" or called_name(call) == "super"


def wrapper_parts(function):
    """The parts of the address a decorator reads by name: kwargs["shop_id"], kwargs.get("shop_id"), def inner(request, shop_id)."""
    found = set()
    for node in ast.walk(function.node):
        if isinstance(node, base.FUNCTION_NODES) and node is not function.node and any(item.arg == "request" for item in node.args.args):
            found |= {item.arg for item in node.args.posonlyargs + node.args.args + node.args.kwonlyargs} - {"self", "cls", "request", "instance", "view"}
        of = node.value if isinstance(node, ast.Subscript) else node.func.value if isinstance(node, ast.Call) and isinstance(
            node.func, ast.Attribute) and node.func.attr in ("get", "pop") and node.args else None
        if isinstance(of, ast.Name) and of.id == "kwargs":
            key = base.constant_value(node.slice if isinstance(node, ast.Subscript) else node.args[0])
            found |= {key} if isinstance(key, str) else set()
    return found


def open_read(node, file):
    """A query of the code under review: the client names the row and nothing asks whose it is."""
    access, read = row_access(), unguarded_read(node, file)
    return access.private(read.model, access.changes_rows(read.function)) if read is not None and not access.is_user_model(read.model.name) else ""


def unguarded_read(node, file):
    access = row_access()
    read = access.read_at(access.own_node(node, file), file)
    if read is None or read.function is None or (MAKING | ONLY_YES_OR_NO) & {name for name, _ in access.steps(read)} or not access.is_named(read) or access.guard(read):
        return None
    return read


def is_out_of_play(node, file):
    """No request brings a foreign id to this read: no address leads to the view, none fills the parameter, or a permission class has read this key."""
    from raccode.access_doubts import only_staff_comes   # built on this module, as the next one
    from raccode.addresses import is_out_of_reach, never_given, rights_read
    access = row_access()
    read = access.read_at(access.own_node(node, file), file)
    if read is None or read.function is None:
        return False
    owner, names = read.function.cls or read.function, access.subjects(read)
    view = access.model.django.view(read.function.cls) if read.function.cls is not None and access.model.django.used else None
    return is_out_of_reach(owner) or never_given(read.function, names) or only_staff_comes(read.function) or any(
        text in names - {"pk", "id", "name"} and action in ("", CREATING.get(read.function.name, read.function.name)) for text, action in rights_read(view, action_permissions(access.model, read.function)))


def open_helper(node, file):
    """"file:line" of a place that keeps the table to its users, for a read in a helper: a value from outside comes to it through its callers."""
    access = row_access()
    read = access.read_at(access.own_node(node, file), file)
    if read is None or read.function is None or MAKING & {name for name, _ in access.steps(read)}:
        return ""
    return access.private(read.model, access.changes_rows(read.function)) if not access.guard(read) and is_handed_id(read) or handed_read(node, file) else ""


def handed_read(node, file):
    """The read of a function that a view of another module calls with a value of the request, when neither of the two asks whose the row is."""
    access = row_access()
    read = access.read_at(access.own_node(node, file), file)
    if read is None or read.function is None or read.function.cls is not None or (MAKING | ONLY_YES_OR_NO) & {name for name, _ in access.steps(read)} \
            or access.guard(read) != NOT_KNOWN or access.only_tested(read):
        return None
    given = [item.name for item in read.function.parameters if item.name in access.subjects(read)]
    sites = [site for site in access.callers(read.function) if site.function is not None and not base.is_test_path(site.file)] if given else []
    return read if len(sites) <= MAXIMUM_CALLERS and any(access.hands_unchecked(site, read.function, given) for site in sites) else None


def is_handed_id(read):
    """A caller hands over a part of the address, or an id a client wrote into another row."""
    access = row_access()
    given = {item.name for item in read.function.parameters} & access.subjects(read)
    if any(access.is_link_of_client(value, site.file) for site in access.near_callers(read.function) for name, value in call_arguments(
            read.function, site.node).items() if name in given):
        return True
    for site in access.callers(read.function) if given else ():   # change_view(request, pk) of an admin class hands its pk to a helper
        taken = {item.name for item in site.function.parameters} if site.file == read.file and site.function is not None else set()
        arguments = call_arguments(read.function, site.node) if "request" in taken else {}
        if any(isinstance(arguments.get(name), ast.Name) and arguments[name].id in taken for name in given):
            return True
    return False


def first_use(node, file):
    """What shows whose the rows are when the project has no habit yet: a new table with the first views that read it. "" when the project,
    also the code under review, shows the rows of this table or of the row it is a part of to everybody."""
    access, handed = row_access(), handed_read(node, file)
    read = handed or unguarded_read(node, file)
    if read is None or access.is_user_model(read.model.name):
        return ""
    return access.first_owner(read.model, read.function, access.changes_rows(read.function)) if handed or access.serves(read.function) or is_handed_id(read) else ""


def shown_by(place):
    """The sentence of a finding about a place that private() or first_owner() gave."""
    return "No other code shows these rows to anybody else, and they have an owner: {}.".format(place[len(OWNER_MARK):]) if place.startswith(OWNER_MARK) \
        else "Other code keeps these rows to their users: {}.".format(place)


def owner_of(place):
    """The view class of a method: get() and delete() of one view are one place."""
    return getattr(place, "cls", None) or place


def names_its_user(node, file):
    """filter(Q(user=request.user) | Q(pk=pk)): the query itself says whose the rows are, and lets others in beside it."""
    access, read = row_access(), unguarded_read(node, file)
    return read is not None and any(word.arg and access.asks(word.value, file) and access.is_forward(read.model, word.arg)
                                    for _, values in access.steps(read) for value in values for word in access.conditions(value, file))


def beside_the_check(node, file):
    """The check of the address looks at another part of it than the one that finds this row."""
    access = row_access()
    read = access.read_at(access.own_node(node, file), file)
    return read is not None and read.function is not None and access.checks_other_part(read)


class RowAccess:
    def __init__(self, model):
        self.model = model
        self.parent_maps, self.practices, self.checks, self.guards, self.tables = {}, {}, {}, {}, {}
        self.changing, self.chosen, self.asked, self.added, self.reads, self.placed, self.routed = {}, {}, {}, {}, {}, {}, None
        self.random_keys, self.bodies, self.sites = {}, {}, {}
        self.names_of_rows = None
        self.doubts = 0   # guards that were not known so far

    # ---- the tree ----

    def parents(self, file):
        tree, kept = self.model.tree(file), self.parent_maps.get(file)
        if kept is None or kept[0] is not tree:
            make_room(self.parent_maps, KEPT_PARENT_MAPS)
            kept = self.parent_maps[file] = (tree, {id(child): parent for child, parent in base.parent_pairs(tree)}
                                             if tree is not None else {})
        return kept[1]

    def above(self, node, file):
        parents = self.parents(file)
        node = parents.get(id(self.model.current(node, file)))
        while node is not None:
            yield node
            node = parents.get(id(node))

    def body(self, function):
        """[node] of the function without the ones of functions inside it."""
        root = function.node
        kept = self.bodies.get(function)
        if kept is None or kept[0] is not root:   # the file was read again
            make_room(self.bodies, KEPT_BODIES)
            kept = self.bodies[function] = (root, list(base.own_nodes(root)))
        return kept[1]

    def callers(self, function):
        """[CallSite] of the calls that may run the function."""
        if function not in self.sites:
            make_room(self.sites, KEPT_CALLERS)
            self.sites[function] = list(self.model.each_possible_caller(function, False))
        return self.sites[function]

    def near_callers(self, function):
        """callers() of its own module; most helpers of a view have no others that count."""
        key = (function, "near")
        if key not in self.sites:
            make_room(self.sites, KEPT_CALLERS)
            self.sites[key] = list(self.model.each_possible_caller(function, near=True))
        return self.sites[key]

    def is_called_elsewhere(self, function):
        """Some other module of the project calls it; its tests do not count."""
        key = (function, "elsewhere")
        if key not in self.sites:
            make_room(self.sites, KEPT_CALLERS)
            self.sites[key] = next(self.model.each_possible_caller(function, False, near=False), None) is not None
        return self.sites[key]

    def own_node(self, node, file):
        """The node of the model's tree at the place of a node of another parse of the same file."""
        tree, kept = self.model.tree(file), self.placed.get(file)
        if kept is None or kept[0] is not tree:
            make_room(self.placed, KEPT_PLACES)
            kept = self.placed[file] = (tree, {node_place(item): item for item in base.all_nodes(tree) if isinstance(item, (ast.expr, ast.stmt))}
                                        if tree is not None else {})
        return kept[1].get(node_place(node))

    # ---- values ----

    def bindings(self, node, file):
        """What a name may hold at its place: [Binding]."""
        frames = self.model.frames(node, file)
        around = self.model.around(frames, node) if frames else []
        inner = comprehension_binding(around, node.id)
        if inner is not None:
            return [inner]
        for frame in reversed(frames[1:]):
            scope = self.model.scope(frame.node)
            if isinstance(frame.node, ast.ClassDef) and frame is not frames[-1] or not scope.binds(node.id):
                continue
            return [item for item, _ in scope.reaching(node.id, frame.steps, around)] if frame is frames[-1] else scope.all_bindings(node.id)
        return []

    def asks(self, node, file, depth=0):
        """The value is, or is worked out from, the one who sends the request."""
        if node is None or depth > MAXIMUM_DEPTH or isinstance(node, (ast.Constant, ast.UnaryOp)):
            return False
        kept = node.__dict__.setdefault("asked_at", {})   # the answer lives as long as the tree
        if depth not in kept:
            kept[depth] = self.finds_requester(node, file, depth)
        return kept[depth]

    def finds_requester(self, node, file, depth):
        if isinstance(node, ast.keyword):
            return self.asks(node.value, file, depth)
        if isinstance(node, ast.Name):
            if node.id == "request" or USER_PARAMETER.match(node.id) and not self.is_named_by_client(node, file):
                return True
            found = [item for item in self.bindings(node, file) if item.kind != "parameter"]
            return bool(found) and all(item.value is not None and self.asks(item.value, file, depth + 1) for item in found) \
                and not self.is_widened(node, file, depth)
        if isinstance(node, ast.Attribute):
            parts = (base.dotted_text(node) or "").split(".")
            if "request" in parts[:2]:
                rest = parts[parts.index("request") + 1:]
                return not rest or rest[0] not in PLAIN_REQUEST_PARTS
            if parts[0] == "self" and len(parts) > 1 and USER_PARAMETER.match(parts[1]):
                return True
            return self.asks(node.value, file, depth)
        if isinstance(node, ast.Call):
            values = node.args + node.keywords
            if any(item.arg == "_connector" and self.is_or(item.value) for item in node.keywords):
                return False   # Q(user=request.user, pk=pk, _connector=Q.OR)
            if CURRENT_CALL.match(called_name(node)) and all(self.asks(item, file, depth + 1) for item in values):
                return True
            values = values + [node.func.value] if isinstance(node.func, ast.Attribute) else values
            return any(self.asks(item, file, depth + 1) for item in values)
        if isinstance(node, ast.Subscript) and (base.dotted_text(node.value) or "").endswith("context") and base.constant_value(node.slice) in ("request", "user"):
            return True   # self.context["request"]
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            # Q(user=request.user) | Q(pk=pk): the other side gives any row
            left, right = self.asks(node.left, file, depth), self.asks(node.right, file, depth)
            return left and (right or not self.names_id(node.right)) or right and not self.names_id(node.left)
        return any(self.asks(item, file, depth + 1) for item in ast.iter_child_nodes(node) if isinstance(item, (ast.expr, ast.keyword)))

    def is_requester(self, node, file, depth=0):
        """The value is the one who asks himself, his organization or the key of one of them: not a row found with their help."""
        if node is None or depth > MAXIMUM_DEPTH:
            return False
        if isinstance(node, ast.Name):
            if USER_PARAMETER.match(node.id) and not self.is_named_by_client(node, file):
                return True
            found = [item for item in self.bindings(node, file) if item.kind != "parameter"]
            return bool(found) and all(item.value is not None and self.is_requester(item.value, file, depth + 1) for item in found)
        if isinstance(node, ast.Attribute):
            parts = (base.dotted_text(node) or "").split(".")
            if "request" in parts[:2]:
                rest = parts[parts.index("request") + 1:]
                return bool(rest) and rest[0] not in PLAIN_REQUEST_PARTS
            return parts[0] == "self" and len(parts) > 1 and bool(USER_PARAMETER.match(parts[1])) or self.is_requester(node.value, file, depth + 1)
        if isinstance(node, ast.Call):
            return bool(CURRENT_CALL.match(called_name(node))) and all(self.asks(item, file, depth + 1) for item in node.args + node.keywords)
        if isinstance(node, ast.IfExp):   # request.user if request.user.is_authenticated else None
            return any(self.is_requester(item, file, depth + 1) for item in (node.body, node.orelse))
        return False

    @staticmethod
    def names_id(node):
        """A condition any row of any owner fits: Q(pk=pk), Q(user__isnull=False)."""
        return any(isinstance(item, ast.keyword) and item.arg and (ID_LOOKUP.search(item.arg) or item.arg.endswith("__isnull")
                                                                  and getattr(item.value, "value", None) is False) for item in ast.walk(node))

    @staticmethod
    def is_or(node):
        return base.last_part(base.dotted_text(node) or "") == "OR" or getattr(node, "value", None) == "OR"

    def is_widened(self, node, file, depth):
        """scope = Q(user=request.user); scope.add(Q(pk=pk), Q.OR): the added side gives any row."""
        return any(called_name(call) == "add" and len(call.args) == 2 and self.is_or(call.args[1]) and self.names_id(call.args[0])
                   and not self.asks(call.args[0], file, depth + 1) for call in self.additions(node, file))

    def additions(self, node, file):
        """[scope.add(...), names.append(...)]: the calls that put more into the name."""
        function = self.model.enclosing_function(node, file)
        if function is None:
            return []
        if function not in self.added:
            found = self.added[function] = collections.defaultdict(list)
            for call in self.body(function):
                if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr in ADDING and isinstance(call.func.value, ast.Name):
                    found[call.func.value.id].append(call)
        return self.added[function].get(node.id, [])

    def is_named_by_client(self, node, file):
        """def get(self, request, user) with the user from the address, or user = User.objects.get(username=request.POST["user"]).
        One found by a password or a token is the one who asks."""
        found = [item.value for item in self.bindings(node, file) if item.kind != "parameter"]
        if not found:
            return self.is_address_part(node, file)
        for value in found:
            given = [item for call in ast.walk(value) if isinstance(call, ast.Call) for item in call.keywords
                     if item.arg and self.from_client(item.value, file)] if value is not None else []
            if not given or any(is_log_secret_name(item.arg, bare_token=True) or KEY_LOOKUP.search(item.arg) for item in given):
                return False
        return True

    def is_address_part(self, node, file):
        """def get(self, request, user): this user is the text of the address."""
        function = self.model.enclosing_function(node, file)
        return function is not None and node.id not in ("self", "cls", "request") and any(item.name == node.id for item in function.parameters) \
            and self.answers_requests(function)

    def answers_requests(self, function):
        """A route or the framework calls the function with the parts of the address."""
        if self.routed is None:
            self.routed = {item.function.dotted for item in self.model.web.routes if getattr(item.function, "dotted", None)}
        if function.dotted in self.routed:
            return True
        views = self.model.django.views
        view = views.get(function.dotted) or (views.get(function.cls.name) if function.cls is not None else None)
        return view is not None and (view.function is not None or function.name in (view.methods or ()) or function.name in (view.actions or {})
                                     or function.name in CLASS_CHECKS)

    def from_client(self, node, file, depth=0):
        """Followed inside the function, its class, the functions it calls and the callers in its module. The parts of a row are not
        the client's, even when the client named the row."""
        node = plain(node)
        if not hasattr(node, "lineno"):
            return self.chosen_by_client(node, file, depth)
        key = (file, node_place(node))
        for kept in (self.chosen, self.asked):
            if key in kept:
                return kept[key]
        self.asked[key] = None   # a value made from itself
        answer = self.asked[key] = self.chosen_by_client(node, file, depth)
        if answer is not None or depth == 0:
            self.chosen[key] = answer   # one that is not known may have met only the values that are being asked about
        if depth == 0:
            self.asked.clear()
        return answer

    def chosen_by_client(self, node, file, depth):
        if node is None or isinstance(node, (ast.Constant, ast.Lambda, ast.Compare)):
            return False
        if depth > MAXIMUM_CLIENT_DEPTH:
            return None
        if isinstance(node, ast.Name):
            return self.name_from_client(node, file, depth)
        if isinstance(node, ast.Attribute):
            return self.attribute_from_client(node, file, depth)
        if isinstance(node, ast.Call):
            return self.call_from_client(node, file, depth)
        parts = [node.value] if isinstance(node, ast.Subscript) else [
            item for item in ast.iter_child_nodes(node) if isinstance(item, (ast.expr, ast.comprehension, ast.keyword))]
        return self.any_from_client([item.iter if isinstance(item, ast.comprehension) else item for item in parts], file, depth)

    def any_from_client(self, nodes, file, depth):
        answers = {self.from_client(item, file, depth + 1) for item in nodes}
        return True if True in answers else None if None in answers else False

    def name_from_client(self, node, file, depth):
        if node.id in ("self", "cls", "request"):
            return False
        found = self.bindings(node, file)
        values = [item.value for item in found if item.kind != "parameter" and item.kind not in ("import", "function", "class")]
        values += [item for call in self.additions(node, file) for item in call.args] if values else []
        answers = {self.any_from_client(values, file, depth) if None not in values else None} if values else {False}
        if any(item.kind == "parameter" for item in found):
            answers.add(self.parameter_from_client(node, file, depth))
        return True if True in answers else None if None in answers else False

    def parameter_from_client(self, node, file, depth):
        function = self.model.enclosing_function(node, file)
        if function is None:
            return None
        if self.answers_requests(function):
            return True
        values = []
        is_handler = function.cls is not None and function.name in HANDLERS
        callers = [] if is_handler else self.near_callers(function)
        if not callers and any(item.name == "request" for item in function.parameters[:2]) and (is_handler or not self.is_called_elsewhere(function)):
            return True   # a view whose route was not found
        for site in callers[:MAXIMUM_CALLERS]:
            if site.function is not None:
                arguments = call_arguments(function, site.node)
                if node.id in arguments:
                    values.append(arguments[node.id])
        return self.any_from_client(values, file, depth) if values else None

    def attribute_from_client(self, node, file, depth):
        parts = (base.dotted_text(node) or "").split(".")
        if "request" in parts[:2]:
            rest = parts[parts.index("request") + 1:]
            return bool(rest) and rest[0] in CLIENT_PARTS
        if node.attr in CHECKED_INPUT or parts[:2] == ["self", "kwargs"]:
            return True
        if parts[0] == "self" and len(parts) == 2:
            around = self.model.enclosing_class(node, file)
            kept = around.attributes.get(node.attr) if around is not None else None
            values = [value for value, _function, _statement in kept.assignments if value is not None] if kept is not None and kept.file == file else []
            return self.any_from_client(values, file, depth) if values else None if kept is None else False
        return self.from_client(node.value, file, depth + 1)

    def is_link_of_client(self, node, file):
        """workspace.logo_id where a serializer takes logo from the body: the server read the id from its own row, the client wrote it there."""
        if not isinstance(node, ast.Attribute) or not node.attr.endswith("_id"):
            return False
        kind, name = self.model.type_of(node.value, file), node.attr.removesuffix("_id")
        table = self.model.django.model(kind.name) if kind is not None and kind.kind == "instance" and self.model.django.used else None
        relation = table.relations.get(name) if table is not None else None
        if relation is None or not relation.forward:
            return False
        from raccode.serializer_ways import serializer_input   # it is built on this module
        inputs = serializer_input()
        return any({name, node.attr} & set(inputs.open_fields(item)) and any(not way.staff for way in inputs.ways(item))
                   for item in self.model.django.serializers.values() if item.model == table.name)

    def call_from_client(self, node, file, depth):
        inner = node
        while isinstance(inner, (ast.Call, ast.Attribute, ast.Subscript)):
            if isinstance(inner, ast.Call) and (called_name(inner) in ROW_CALLS or self.read_at(inner, file) is not None):
                return False
            inner = inner.func if isinstance(inner, ast.Call) else inner.value
        if SIGNED.search(base.dotted_text(node.func) or ""):
            return False
        targets = self.model.resolve_call(node, file)[:3]
        if targets:
            answers = {self.any_from_client([item.value for item in self.body(target) if isinstance(item, ast.Return)], target.file, depth)
                       for target in targets if hasattr(target, "node")}
            if True in answers or answers == {False}:
                return True in answers
        given = self.any_from_client(node.args + node.keywords + ([node.func.value] if isinstance(node.func, ast.Attribute) else []), file, depth)
        return None if targets and given else given

    # ---- reads ----

    def read_at(self, call, file):
        """The Read of the call that starts a query on a model of the project: Shop.objects.filter(...), get_object_or_404(Shop, ...)."""
        if not isinstance(call, ast.Call) or not self.model.django.used:
            return None
        node = None
        if called_name(call) in SHORTCUTS:
            node = call.args[0] if call.args else None
        elif isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Attribute):
            node = call.func.value.value
        table = self.model_named(node, file)
        return Read(table, call, self.whole_query(call, file), file, self.model.enclosing_function(call, file)) if table is not None else None

    def model_named(self, node, file):
        if isinstance(node, ast.Attribute) and node.attr in ("objects", "_default_manager"):
            node = node.value
        if not isinstance(node, (ast.Name, ast.Attribute)) or not base.dotted_text(node) or base.dotted_text(node).startswith("self."):
            return None
        definition = self.model.resolve(node, file)
        return self.model.django.model(definition) if definition is not None and definition.kind == "class" else None

    def whole_query(self, call, file):
        """The last call of Shop.objects.filter(...).select_related(...).first(), and get_object_or_404(...) around it."""
        parents, node = self.parents(file), self.model.current(call, file)
        while True:
            outer = parents.get(id(node))
            if isinstance(outer, ast.Attribute) and isinstance(parents.get(id(outer)), ast.Call) and parents[id(outer)].func is outer:
                node = parents[id(outer)]
            elif isinstance(outer, ast.Call) and called_name(outer) in SHORTCUTS and outer.args and outer.args[0] is node:
                node = outer
            else:
                return node

    @staticmethod
    def steps(read):
        """[(name of the method, its values)] of the calls of the query, the last one first."""
        found, node = [], read.top
        while isinstance(node, ast.Call):
            name = called_name(node)
            found.append((name, node.args[1 if name in SHORTCUTS else 0:] + node.keywords))
            node = node.args[0] if name in SHORTCUTS and node.args else node.func.value if isinstance(node.func, ast.Attribute) else None
        return found

    # ---- guards ----

    def guard(self, read, depth=0):
        key = (read.file, node_place(read.top))
        if key not in self.guards:
            self.guards[key] = ""   # a function that calls itself
            self.guards[key] = self.find_guard(read, depth)
        return self.guards[key]

    def find_guard(self, read, depth):
        doubts = self.doubts
        return self.known_guard(read, depth) or (NOT_KNOWN if self.doubts > doubts else "")

    def known_guard(self, read, depth):
        for name, values in self.steps(read):
            if name not in NOT_NARROWING and any(self.trusted(plain(value), read.file, depth) for value in values):
                return "narrowed by {}()".format(name)
        if self.manager_narrows(read):
            return "narrowed by its manager"
        if any(isinstance(item, ast.Call) and called_name(item) in INNER_QUERIES for item in self.above(read.top, read.file)):
            return NOT_KNOWN   # a part of another query, whose rows decide
        if self.compared_at_once(read):
            return "checked in line {}".format(read.top.lineno)
        helper = self.handed_on(read)
        if helper or read.function is None:
            return helper
        if staff_only(self.model, read.function):
            return "staff only"
        if self.only_tested(read):
            return NOT_KNOWN
        subjects = self.subjects(read)
        own = self.own_keys(read)
        subjects |= self.tied(self.body(read.function), own | self.row_names(read), read.file)
        return self.checked_in(read.function, subjects) or self.after_own_object(read) or self.checked_around(read.function, subjects, own) \
            or (NOT_KNOWN if opened_to_all(self.model, read.function) else self.checked_by_callers(read.function, subjects, depth))

    def trusted(self, value, file, depth):
        """Rows narrowed by this value belong to who asks: the user, his organization or a row that was checked."""
        if self.asks(value, file):
            return True
        root, part = value, ""
        while isinstance(root, (ast.Attribute, ast.Subscript)):
            part = root.attr if isinstance(root, ast.Attribute) else part
            root = root.value
        if depth > 2:
            return False
        if part and isinstance(root, ast.Name) and root.id == "self":
            return self.part_asks(self.model.enclosing_class(value, file), part)
        if isinstance(root, ast.Name):
            found = self.bindings(root, file)
            return bool(found) and all(item.kind == "assign" and item.value is not None and self.trusted_row(item.value, file, depth) for item in found)
        return isinstance(root, ast.Call) and self.trusted_row(root, file, depth)

    def part_asks(self, info, name, seen=None):
        """self.parent_object of a view: a property that finds its row among the ones of request.user, also through other parts of the view."""
        method = info.methods.get(name) if info is not None and (seen is None or name not in seen) else None
        if not hasattr(method, "node") or seen is None and not method.is_property:
            return False
        seen = {name} if seen is None else seen
        seen.add(name)   # for all branches of the search: a part that does not ask is read once
        for node in self.body(method):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr not in NOT_NARROWING and not is_logger(node.func.value) and any(
                    self.asks(item, method.file) for item in node.args + node.keywords):
                return True
        return any(isinstance(node, ast.Attribute) and getattr(node.value, "id", "") == "self" and self.part_asks(info, node.attr, seen) for node in self.body(method))

    def trusted_row(self, value, file, depth):
        """photo = self.get_object(), photo = Photo.objects.filter(owner=request.user).get(pk=pk), album = self.parent_album"""
        if isinstance(value, ast.Attribute) and getattr(value.value, "id", "") == "self":
            return self.part_asks(self.model.enclosing_class(value, file), value.attr)
        if isinstance(value, ast.Call) and base.dotted_text(value.func) in ("self.get_object", "self.aget_object"):
            return True
        read = next((found for found in (self.read_at(node, file) for node in ast.walk(value)) if found is not None), None)
        why = self.guard(read, depth + 1) if read is not None else ""
        self.doubts += why == NOT_KNOWN
        return bool(why) and why != NOT_KNOWN

    def manager_narrows(self, read):
        node = read.call.func.value if isinstance(read.call.func, ast.Attribute) else None
        return self.manager_asks(read.model, node.attr if isinstance(node, ast.Attribute) else "objects")

    def manager_asks(self, table, name="objects"):
        """objects = OrganizationManager(): its get_queryset reads the organization of the request by itself."""
        attribute = table.cls.attributes.get(name)
        value = attribute.value if attribute is not None else None
        found = self.model.type_of(value, attribute.file or table.cls.file) if value is not None else None
        info = self.model.class_info(found.definition) if found is not None and found.definition is not None else None
        method = info.methods.get("get_queryset") if info is not None else None
        return hasattr(method, "node") and self.narrows_by_itself(method)

    def narrows_by_itself(self, method):
        """The rows this method returns are narrowed by who asks: Shop.objects.filter(owner=request.user), request.user.shops.all()."""
        return any(isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr not in NOT_NARROWING
                   and any(self.asks(item, method.file) for item in node.args + node.keywords) for node in self.body(method)) or any(
                       self.is_own_manager(part, method.file) for node in self.body(method) if isinstance(node, ast.Return) and node.value is not None
                       for part in left_side(node.value))

    def is_own_manager(self, node, file):
        """request.user.shops: the rows that belong to who asks."""
        return isinstance(node, ast.Attribute) and node.attr in self.rows_of_people() and self.asks(node.value, file)

    def rows_of_people(self):
        """{name: names of the tables} a user gives his rows under: user.shops, user.shop_set."""
        if self.names_of_rows is None:
            self.names_of_rows = {}
            for table in self.model.django.models.values() if self.model.django.used else ():
                for relation in table.relations.values():
                    if relation.forward and relation.kind != "generic" and self.leads_to_person(relation):
                        self.names_of_rows.setdefault(name_of_rows(table, relation), set()).add(table.name)
        return self.names_of_rows

    def leads_to_person(self, relation):
        """ForeignKey(settings.AUTH_USER_MODEL): the user model also when no settings of the repository name it."""
        call = relation.field.node if relation.field is not None and isinstance(relation.field.node, ast.Call) else None
        values = call.args[:1] + [word.value for word in call.keywords if word.arg == "to"] if call is not None else []
        return self.is_user_model(relation.target) or any(
            (base.dotted_text(value) or "").endswith("AUTH_USER_MODEL") or isinstance(value, ast.Call) and called_name(value) == "get_user_model" for value in values)

    def handed_on(self, read):
        """keep_visible(Shop.objects.filter(pk=pk), request): the query goes on together with who asks."""
        node = read.top
        for outer in self.above(read.top, read.file):
            if isinstance(outer, ast.stmt):
                return ""
            if isinstance(outer, ast.Call) and node is not outer.func and any(self.asks(item, read.file) for item in outer.args + outer.keywords) \
                    and self.refuses(outer, read.file):
                return "handed to {}()".format(called_name(outer))
            node = outer
        return ""

    def compared_at_once(self, read):
        """return Shop.objects.get(pk=pk).owner == self.request.user: the row has no name."""
        row = read.top
        for node in self.above(read.top, read.file):
            if isinstance(node, ast.Compare):
                return any(side is not row and self.asks(side, read.file) for side in [node.left] + node.comparators)
            if not isinstance(node, ast.Attribute):
                return False
            row = node
        return False

    def subjects(self, read):
        """What a check of this read would name: the row and the values that find it."""
        names = set()
        statement = next((item for item in self.above(read.top, read.file) if isinstance(item, ast.stmt)), None)
        if isinstance(statement, (ast.Assign, ast.AnnAssign)):
            targets = targets_of(statement)
            names |= {base.dotted_text(target) for target in targets if base.dotted_text(target)}
            given = {item.name for item in read.function.parameters} if read.function is not None else set()   # what the callers know about it says nothing here
            names |= {target.value.id for target in targets if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name)
                      and target.value.id not in given}   # view.object = ...
        elif isinstance(statement, (ast.For, ast.AsyncFor)) and isinstance(statement.target, ast.Name):
            names.add(statement.target.id)
        names |= {item.target.id for item in self.above(read.top, read.file) if isinstance(item, ast.NamedExpr)}   # if job := Job.objects.filter(...).first():
        for _, values in self.steps(read):
            names |= {item.id for value in values for item in ast.walk(value) if isinstance(item, ast.Name)}
            names |= {part for value in values for part in self.address_parts(value)}
        return names - NOT_A_KEY - {"Q", "F"}

    @staticmethod
    def address_parts(node):
        """{"pk"} of self.kwargs["pk"] and view.kwargs.get("pk"): the same value as the parameter pk of the handler."""
        found = set()
        for item in ast.walk(node):
            of = item.value if isinstance(item, ast.Subscript) else item.func.value if isinstance(item, ast.Call) and isinstance(
                item.func, ast.Attribute) and item.func.attr == "get" and item.args else None
            key = base.constant_value(item.slice if isinstance(item, ast.Subscript) else item.args[0]) if (
                getattr(of, "attr", "") or getattr(of, "id", "") or isinstance(of, ast.Subscript) and base.constant_value(of.slice)) == "kwargs" else None
            if isinstance(key, str):
                found.add(key)
        return found

    @staticmethod
    def names_subject(node, subjects):
        words = node.__dict__.get("dotted_words")
        if words is None:
            words = node.dotted_words = frozenset(base.dotted_text(item) for item in ast.walk(node) if isinstance(item, (ast.Name, ast.Attribute))) - {None}
        return not words.isdisjoint(subjects)

    def checked_in(self, function, subjects):
        """The function refuses when the row does not belong to who asks."""
        file, subjects, nodes, answers = function.file, set(subjects), self.body(function), set()
        assigned = [node for node in nodes if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None]
        for _ in range(2):   # addon = AddonLog.objects.get(activity_log=activity).addon
            for test in [part for node in nodes if isinstance(node, (ast.If, ast.Assert)) for part in ast.walk(node.test) if isinstance(part, ast.Compare)]:
                sides = [test.left] + test.comparators   # if comment.file_id != file_id: refuse. The check of file_id is a check of the row
                if any(self.names_subject(side, subjects) for side in sides):
                    subjects |= {side.id for side in sides if isinstance(side, ast.Name)}
            for node in nodes:   # for link in links: if link.owner != request.user: continue
                if isinstance(node, (ast.For, ast.AsyncFor)) and isinstance(node.target, ast.Name) and self.names_subject(node.iter, subjects):
                    subjects.add(node.target.id)
            for node in assigned:
                if self.names_subject(node.value, subjects) and not makes_object(node.value) and not is_text(node.value):
                    subjects |= {base.dotted_text(target) for target in targets_of(node) if base.dotted_text(target)}
        for node in assigned:   # allowed = is_reviewer(request.user, addon): the test comes later
            if not makes_object(node.value) and (self.is_check(node.value, subjects, file) or any(
                    isinstance(item, ast.Name) and item.id in answers for item in ast.walk(node.value))):
                answers |= {item.id for target in targets_of(node) for item in ast.walk(target) if isinstance(item, ast.Name)}
        for node in nodes:
            place = "checked in {}() line {}".format(function.name, getattr(node, "lineno", 0))
            if isinstance(node, (ast.If, ast.Assert, ast.IfExp, ast.While)):
                if self.is_check(node.test, subjects, file) or any(isinstance(item, ast.Name) and item.id in answers for item in ast.walk(node.test)):
                    return place
            elif isinstance(node, ast.Return) and isinstance(node.value, (ast.BoolOp, ast.Compare)) and self.is_check(node.value, subjects, file):
                return place
            elif isinstance(node, ast.Call) and self.takes_both(node, subjects, file) and (
                    self.refuses(node, file) or self.finds_own_only(node, file) or self.answers_no(node, subjects, file)):
                return "checked by {}()".format(called_name(node))
            elif isinstance(node, ast.Call) and self.finds_tie_of(node, subjects, file):
                return place
            if isinstance(node, ast.If) and node.body and isinstance(node.body[-1], (ast.Raise, ast.Return)) and self.asks_if_public(node.test, subjects):
                return place
        return ""

    def finds_own_only(self, call, file):
        """user_instances(request.user).get(name=name) stops when the row is not among the ones of who asks;
        get_object_or_404(Invite, group=group, user=request.user) stops when nothing ties the row to who asks."""
        if called_name(call) in SHORTCUTS and self.read_at(call, file) is not None:
            words = [word for word in call.keywords if word.arg and self.is_forward(self.read_at(call, file).model, word.arg)]
            return any(self.asks(word.value, file) for word in words) and any(
                isinstance(word.value, (ast.Name, ast.Attribute)) and not self.asks(word.value, file) for word in words)
        rows = call.args[0] if called_name(call) in SHORTCUTS and call.args else call.func.value if called_name(call) in ("get", "aget") and isinstance(
            call.func, ast.Attribute) else None
        return isinstance(rows, ast.Call) and self.asks(rows, file) and not any(self.read_at(item, file) for item in ast.walk(rows))   # that is a query of its own

    def asks_if_public(self, test, subjects):
        """if wiki.permission != "public": refuse; if not post.is_published: refuse. The rows that pass are for everybody."""
        for node in ast.walk(test):
            if isinstance(node, ast.Attribute) and self.names_subject(node.value, subjects):
                if PUBLIC_STATE.search(node.attr):
                    return True
            elif isinstance(node, ast.Compare) and self.names_subject(node, subjects) and any(
                    isinstance(item, ast.Constant) and isinstance(item.value, str) and PUBLIC_STATE.search(item.value) for item in [node.left] + node.comparators):
                return True
        return False

    def tied(self, nodes, row, file):
        """{"repo_id"} for the row webhook_id after Webhook.objects.filter(id=webhook_id, repo_id=repo_id): a check of the parent is a check of the row.
        One of the words is the key of the row that is found: two parents of the same rows say nothing about each other."""
        found = set()
        for node in nodes:
            read = self.read_at(node, file) if isinstance(node, ast.Call) else None
            words = self.key_words(read) if read is not None else []
            if len(words) > 1 and any(is_key for _, is_key in words) and any(self.names_subject(word, row) for word, _ in words):
                found |= {item.id for word, _ in words for item in ast.walk(word) if isinstance(item, ast.Name)}
        return found - NOT_A_KEY

    def key_words(self, read):
        """[(value, True for a field of the row itself, False for its parent)] of the conditions of the query."""
        return [(word.value, word.arg.split("__")[0].removesuffix("_id") not in read.model.relations) for name, values in self.steps(read) if name not in NOT_NARROWING
                for word in values if isinstance(word, ast.keyword) and word.arg]

    def row_names(self, read):
        """The names that hold the row itself."""
        statement = next((item for item in self.above(read.top, read.file) if isinstance(item, ast.stmt)), None)
        return {target.id for target in targets_of(statement) if isinstance(target, ast.Name)} if isinstance(statement, (ast.Assign, ast.AnnAssign)) else set()

    def answers_no(self, call, subjects, file):
        """return self.show(request, shop), and show() begins with: if not shop.is_open_to(request.user): return Response(status=403)."""
        for function in self.model.resolve_call(call, file)[:2]:
            given = {name for name, value in call_arguments(function, call).items() if self.names_subject(value, subjects) and not self.asks(value, file)}
            if any(isinstance(node, ast.If) and any(isinstance(item, (ast.Return, ast.Raise)) for item in node.body)
                   and self.is_check(node.test, given, function.file) for node in self.body(function) if given):
                return True
        return False

    def finds_tie_of(self, call, subjects, file):
        """shop.members.get(user=request.user), get_object_or_404(shop.members, user=request.user): stops when the two do not belong together."""
        rows = call.args[0] if called_name(call) in SHORTCUTS and call.args else call.func.value if called_name(call) in ("get", "aget") and isinstance(
            call.func, ast.Attribute) else None
        return isinstance(rows, (ast.Attribute, ast.Call)) and self.names_subject(rows, subjects) \
            and any(word.arg and self.asks(word.value, file) for word in call.keywords)

    def is_check(self, test, subjects, file):
        """A comparison or a call that brings together the row and who asks."""
        for node in ast.walk(test):
            if isinstance(node, ast.Compare):
                sides = [node.left] + node.comparators
                if any(self.asks(side, file) for side in sides) and any(self.names_subject(side, subjects) for side in sides):
                    return True
            elif isinstance(node, ast.Call) and self.takes_both(node, subjects, file) and self.may_look_at_user(node, file):
                return True
        return False

    def may_look_at_user(self, call, file, depth=0):
        """self.address_if_missing(request, pk) gets the request to show a message: the result says nothing about who asks."""
        asking = [plain(item) for item in call.args + call.keywords if self.asks(plain(item), file)]
        if not asking or not all((base.dotted_text(item) or "") in ("request", "self.request") for item in asking):
            return True
        functions = self.model.resolve_call(call, file)[:3]
        return not functions or depth > 2 or any(
            isinstance(node, ast.Attribute) and node.attr in WHO_PARTS or isinstance(node, ast.Call) and node is not call and (
                ACCESS_CALL.search(called_name(node)) or any((base.dotted_text(plain(item)) or "") in ("request", "self.request") for item in node.args + node.keywords)
                and self.model.resolve_call(node, function.file) and self.may_look_at_user(node, function.file, depth + 1))
            for function in functions for node in self.body(function))

    def takes_both(self, call, subjects, file):
        values = [plain(item) for item in call.args + call.keywords] + ([call.func.value] if isinstance(call.func, ast.Attribute) else [])
        return any(self.names_subject(value, subjects) for value in values) and (any(
            self.asks(value, file) or self.is_credential(value, file) for value in values) or self.method_asks(call, file))

    def asks_somewhere(self, function):
        """Something in the body depends on the one who sends the request."""
        return any(isinstance(node, (ast.Attribute, ast.Subscript)) and self.asks(node, function.file) for node in self.body(function))

    def method_asks(self, call, file):
        """self.allow(post): the method knows the request of the view."""
        return isinstance(call.func, ast.Attribute) and getattr(call.func.value, "id", "") == "self" and any(
            self.asks_somewhere(method) for method in self.model.resolve_call(call, file)[:3])

    def is_credential(self, value, file):
        """request.headers.get("authorization"): a token the client shows."""
        def reads(node):
            return any(isinstance(item, ast.Attribute) and item.attr in CREDENTIAL_PARTS for item in ast.walk(node))
        return reads(value) or isinstance(value, ast.Name) and any(
            item.kind == "assign" and item.value is not None and reads(item.value) for item in self.bindings(value, file))

    def called(self, call, file):
        """The functions of a call; for shop.check(user) the method of the model whose row stands in the name."""
        found = self.model.resolve_call(call, file)
        if found or not isinstance(call.func, ast.Attribute) or not isinstance(call.func.value, ast.Name):
            return found
        values = [item.value for item in self.bindings(call.func.value, file) if item.kind == "assign" and item.value is not None]
        reads = [next((read for read in (self.read_at(node, file) for node in ast.walk(value)) if read is not None), None) for value in values]
        methods = [read.model.cls.methods.get(call.func.attr) for read in reads if read is not None]
        return [method for method in methods if hasattr(method, "node")]

    def refuses(self, call, file, depth=0):
        """A function of the project that asks about the user and raises, or one whose name says it checks access. It may leave that to another one:
        def check(self, user): super().check(user)."""
        if ACCESS_CALL.search(called_name(call)):
            return True
        functions = self.called(call, file)[:4]
        if depth < 2 and any(isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) and any(self.asks(item, function.file) for item in node.value.args)
                             and self.refuses(node.value, function.file, depth + 1) for function in functions for node in self.body(function)):
            return True
        return any(self.finds_tie(function) or any(isinstance(node, ast.Raise) for node in self.body(function)) and any(
            isinstance(item, ast.If) and any(isinstance(part, ast.expr) and self.asks(part, function.file) for part in ast.walk(item.test))
            for item in self.body(function)) for function in functions)

    def finds_tie(self, function):
        """def enter(user, shop): Membership.objects.get(user=user, shop=shop): stops when the two do not belong together."""
        parameters = {item.name for item in base.parameters_of(function.node)}
        return any(isinstance(node, ast.Call) and called_name(node) in ("get", "aget", "get_object_or_404", "aget_object_or_404")
                   and self.read_at(node, function.file) is not None and any(self.asks(word.value, function.file) for word in node.keywords)
                   and any(isinstance(word.value, ast.Name) and word.value.id in parameters and not self.asks(word.value, function.file) for word in node.keywords)
                   for node in self.body(function))

    def after_own_object(self, read):
        """self.get_object(); Task.objects.select_for_update().get(pk=pk): the view has found the row of this address, with its checks, before."""
        view = self.model.django.view(read.function.cls) if read.function.cls is not None and self.model.django.used else None
        same = view is not None and self.table_of(view) in (None, read.model) and any(
            isinstance(word, ast.Name) and word.id in ("pk", "id") for word, is_key in self.key_words(read) if is_key)
        return "checked by get_object()" if same and any(isinstance(node, ast.Call) and base.dotted_text(node.func) in (
            "self.get_object", "self.aget_object", "self.check_object_permissions") and node.lineno < read.call.lineno for node in self.body(read.function)) else ""

    def only_tested(self, read):
        """userspace = UserSpace.objects.get(pk=pk); if userspace.is_owner: raise ...; return super().destroy(request): the row only says no,
        and the handler of the library finds the row it works on by get_queryset()."""
        statement = next((item for item in self.above(read.top, read.file) if isinstance(item, ast.stmt)), None)
        if read.function.cls is None or not isinstance(statement, ast.Assign) or not all(isinstance(target, ast.Name) for target in statement.targets):
            return False
        names, nodes = {target.id for target in statement.targets}, self.body(read.function)
        tested = {id(item) for node in nodes if isinstance(node, ast.If) and isinstance(node.body[-1], ast.Raise) for item in ast.walk(node.test)}
        return all(id(node) in tested for node in nodes if isinstance(node, ast.Name) and node.id in names and isinstance(node.ctx, ast.Load)) and any(
            isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == read.function.name and is_of_base(node) for node in nodes) \
            and bool(self.narrowed_view(read.function.cls))

    def own_keys(self, read):
        """{"slug"} of Workspace.objects.get(slug=slug): the names of the values that find the row by a field of its own, not by its parent."""
        return {item.id for word, is_key in self.key_words(read) if is_key for item in ast.walk(word) if isinstance(item, ast.Name)} - NOT_A_KEY

    def checked_around(self, function, subjects, own_keys=frozenset()):
        """A decorator, dispatch() or a permission class of the view compares the row of the address with who asks.
        @may_edit(Shop, "shop_id") looks at this part of the address only: a row found by another part stays open."""
        for decorator, name, parts in self.checking_decorators(function):
            if self.is_covered(decorator, function, subjects, parts):
                return "checked by @{}".format(name)
        if any(self.is_covered(entry, function, subjects) for entry in self.access_table(function.cls or function)):
            return NOT_KNOWN
        return self.class_guard(function.cls, function, subjects) or self.checks_view_part(function, subjects, own_keys) if function.cls is not None else ""

    def checks_view_part(self, function, subjects, own_keys):
        """has_permission() asks for a member of view.shop_id, a property of the view that reads shop_id from the address: it speaks for the rows
        that are found inside this shop, not for one that is found by its own id alone."""
        reached = self.leading_to(function, subjects)
        for name in [part for item in permissions_of(self.model, function.cls, function) for part in item.split(" | ")]:
            definition = self.model.lookup(name)
            permission = self.model.class_info(definition) if definition is not None and definition.kind == "class" else None
            method = permission.methods.get("has_permission") if permission is not None else None
            if not hasattr(method, "node") or len(method.parameters) < 3 or not self.asks_somewhere(method):
                continue
            taken = method.parameters[2].name
            properties = [function.cls.methods.get(node.attr) for node in ast.walk(method.node) if isinstance(node, ast.Attribute) and getattr(node.value, "id", "") == taken]
            rows = {part for item in properties if hasattr(item, "node") and item.is_property for part in self.address_parts(item.node)}
            if ({part for part in rows if ID_PART.search(part)} or rows) & reached or rows & own_keys:   # the shop, when both the shop and its company are asked
                return "checked by {}".format(permission.short_name)
        return ""

    def leading_to(self, function, subjects):
        """The names a row is found with, and the ones these come from: shop_id -> shop -> Order.objects.get(pk=pk, shop=shop)."""
        reached, nodes = set(subjects), self.body(function)
        for _ in range(2):
            reached |= self.compared(nodes, reached)
            for node in self.body(function):
                if isinstance(node, ast.Assign) and any((base.dotted_text(target) or "") in reached for target in node.targets):
                    reached |= {item.id for item in ast.walk(node.value) if isinstance(item, ast.Name)} | self.address_parts(node.value)
        return reached

    def compared(self, nodes, subjects):
        """if config.product_id != product_id: raise Http404. The two belong together from here on."""
        found = set()
        for node in nodes:
            if isinstance(node, ast.If) and node.body and isinstance(node.body[-1], (ast.Raise, ast.Return)):
                for test in [part for part in ast.walk(node.test) if isinstance(part, ast.Compare) and isinstance(part.ops[0], ast.NotEq)]:
                    if self.names_subject(test, subjects):
                        found |= {item.id for item in ast.walk(test) if isinstance(item, ast.Name)}
        return found - {"self", "request", "cls", "int", "str"}

    def checking_decorators(self, function):
        """[(decorator, name, parts)] of the decorators of the project that compare a part of the address with who asks; parts: the ones it reads by name."""
        found = []
        for decorator in function.node.decorator_list:
            call = decorator.func if isinstance(decorator, ast.Call) else decorator
            definition = self.model.resolve(call, function.file) if base.dotted_text(call) else None
            info = self.model.function_info(definition) if definition is not None and definition.kind == "function" else None
            if info is not None and self.checks_address(info):
                found.append((decorator, info.name, wrapper_parts(info)))
        return found

    def checks_other_part(self, read):
        """The check of this address names shop_id, the row is found by order_id and nothing ties the two: who may open the shop gets any order."""
        checks = [(item, parts) for item, _, parts in self.checking_decorators(read.function)] + [
            (item, set()) for item in self.access_table(read.function.cls or read.function)]
        return bool(checks) and not any(self.is_covered(check, read.function, self.subjects(read), parts) for check, parts in checks)

    def access_table(self, view):
        """URL_PERMISSIONS = {"delete_shop": [...], ...}: a middleware of the project may ask this table by the name of the route."""
        if view not in self.tables:
            names = {url.name for url in self.model.django.urls if url.view == getattr(view, "dotted", view.name) and url.name} if self.model.django.used else set()
            self.tables[view] = [entry for name in sorted(names) for file in files_with(name, "*.py") for entry in self.entries(file, name)]
        return self.tables[view]

    def is_covered(self, check, function, subjects, parts=frozenset()):
        """The check names no part of the address, or one that leads to the row: shop_id -> shop -> Order.objects.get(pk=pk, shop=shop)."""
        named = ({node.value for node in ast.walk(check) if isinstance(node, ast.Constant)} | set(parts)) & {item.name for item in function.parameters}
        return not named or bool(named & self.leading_to(function, subjects))

    def entries(self, file, name):
        """[value] of this route name in dictionaries about access that have other routes as keys too."""
        if base.is_test_path(file) or not re.search(r"(?i)permission|access|auth|role", file):
            return []
        routes = {url.name for url in self.model.django.urls if url.name}
        return [value for table in base.all_nodes(self.model.tree(file) or ast.Module([], [])) if isinstance(table, ast.Dict)
                and sum(isinstance(key, ast.Constant) and key.value in routes for key in table.keys) >= MINIMUM_TABLE
                for key, value in zip(table.keys, table.values) if isinstance(key, ast.Constant) and key.value == name
                and not (isinstance(value, ast.Constant) and not value.value or isinstance(value, (ast.List, ast.Tuple)) and not value.elts)]

    def asks_table_right(self, info):
        """permission_required = "shop.change_shop" of a view, read by the class that checks it: a right to every row of a table."""
        for name, found in info.attributes.items():
            if "permission" not in name or found.value is None:
                continue
            texts = [item.value for item in ast.walk(found.value) if isinstance(item, ast.Constant) and isinstance(item.value, str)]
            if any(re.search(r"\w\.(?:view|add|change|delete|manage)_\w+$", text) for text in texts) and (
                    name == "permission_required" or any(isinstance(node, ast.Attribute) and node.attr == name and isinstance(node.ctx, ast.Load)
                                                         for item in info.mro if hasattr(item, "node") for node in ast.walk(item.node))):
                return True
        return False

    def class_guard(self, info, function=None, subjects=()):
        """What asks for the whole class who may come. subjects: what names the row in function; a check of shop_id alone says nothing about
        an order that is found by its own key."""
        for name in CLASS_CHECKS:
            method = info.methods.get(name)
            if method is not None and method != function and self.checks_address(method) and (name not in CLASS_HOOKS or self.turns_away(method)) \
                    and self.is_same_part(method, function, subjects):
                return "checked by {}()".format(name)
        for name in [part for item in permissions_of(self.model, info, function) for part in item.split(" | ")]:
            definition = self.model.lookup(name)
            permission = self.model.class_info(definition) if definition is not None and definition.kind == "class" else None
            if permission is not None and self.model.is_subclass(permission, MODEL_RIGHTS):
                return NOT_KNOWN   # the staff gives a user the right to a whole table: its rows belong to nobody
            method = permission.methods.get("has_permission") if permission is not None else None
            if method is not None and self.checks_address(method) and self.is_same_part(method, function, subjects):
                return "checked by {}".format(permission.short_name)
            if PROGRAM_KEY.search(base.last_part(name)):   # another program comes here, not a user with rows of his own
                return NOT_KNOWN
        return NOT_KNOWN if self.asks_table_right(info) else ""   # who has the right sees all rows: it says nothing about whose they are

    def is_same_part(self, check, function, subjects):
        """False when the check names shop_id, the function finds its row by another part of the address, and nothing ties the two."""
        if function is None or not subjects:
            return True
        named = self.address_parts(check.node) | {item.name for item in check.parameters}
        named &= {item.name for item in function.parameters[1:]} | self.address_parts(function.node)
        return not named - NOT_A_KEY or bool(named & self.leading_to(function, subjects))

    def turns_away(self, method):
        """initial() that sets the time zone of the user lets everybody go on: a check raises, answers something else, or finds nothing for a stranger."""
        for node in self.body(method):
            if isinstance(node, ast.Raise) or isinstance(node, ast.If) and any(isinstance(item, ast.Return) for item in node.body + node.orelse):
                return True
            if isinstance(node, ast.Call) and not is_of_base(node) and (self.refuses(node, method.file) or any(
                    self.asks(word, method.file) for word in node.keywords) or any(
                    isinstance(part, ast.Raise) or isinstance(part, ast.Call) and called_name(part).endswith("_or_404")
                    for target in self.model.resolve_call(node, method.file)[:3] for part in self.body(target))):
                return True
        return False

    def checks_address(self, function):
        """The body reads a part of the address and who asks."""
        if function not in self.checks:
            nodes = list(ast.walk(function.node))
            reads = any(isinstance(node, ast.Attribute) and node.attr in CLIENT_PARTS or isinstance(node, ast.Name) and node.id == "kwargs"
                        or isinstance(node, ast.Constant) and node.value == "kwargs"   # request.parser_context["kwargs"]
                        or isinstance(node, ast.Call) and called_name(node) == "get_object" for node in nodes) or self.wrapper_reads(function)
            self.checks[function] = reads and any(isinstance(node, ast.Attribute) and node.attr in ("user", "auth", "session")
                                                  or isinstance(node, ast.Call) and ACCESS_CALL.search(called_name(node))
                                                  or isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load) and self.asks(node, function.file) for node in nodes)
        return self.checks[function]

    @staticmethod
    def wrapper_reads(function):
        """def inner(request, pk) of a decorator works with pk itself, not only hands it on to the view."""
        wrapped = {item.name for item in function.parameters}
        for inner in [node for node in ast.walk(function.node) if isinstance(node, base.FUNCTION_NODES) and node is not function.node]:
            named = {item.arg for item in inner.args.posonlyargs + inner.args.args + inner.args.kwonlyargs} - {"self", "cls", "request"}
            handed = {id(part) for node in ast.walk(inner) if isinstance(node, ast.Call) and getattr(node.func, "id", "") in wrapped for part in ast.walk(node)}
            if any(isinstance(node, ast.Name) and node.id in named and id(node) not in handed for node in ast.walk(inner)):
                return True
        return False

    def checked_by_callers(self, function, subjects, depth):
        """A helper: its callers in this module checked the value they hand over, or took it from a row, not from the client.
        A caller in another module, or one that got the value itself from its callers, leaves the answer open."""
        if function.cls is not None and function.name in HANDLERS:
            return ""   # the framework calls it; the calls of a name like get() are thousands
        given = [item.name for item in function.parameters if item.name in subjects]
        near = [site for site in self.near_callers(function) if site.function is not None] if given and depth <= 2 else []
        farther = False
        for site in near[:MAXIMUM_CALLERS]:
            arguments = call_arguments(function, site.node)
            values = [arguments[name] for name in given if name in arguments]
            links = {base.dotted_text(value) for value in values if self.is_link_of_client(value, site.file)}
            if links and not self.checked_in(site.function, links):
                return ""   # who owns the row that holds the id says nothing about the row it leads to
            names = {item.id for value in values for item in ast.walk(value) if isinstance(item, ast.Name)} - {"self", "request"}
            if any(self.trusted(value, site.file, depth + 1) for value in values) \
                    or values and all(self.from_client(value, site.file) is False for value in values) \
                    or staff_only(self.model, site.function) \
                    or names and (self.checked_in(site.function, names) or self.checked_around(site.function, names)):
                continue
            if any(item.name in names for item in site.function.parameters) and (self.near_callers(site.function) or self.is_called_elsewhere(site.function)):
                farther = True
                continue
            return ""
        farther = farther or len(near) > MAXIMUM_CALLERS or bool(given) and depth <= 2 and self.is_called_elsewhere(function)
        return NOT_KNOWN if farther else "checked by the callers of {}()".format(function.name) if near else ""

    def is_user_model(self, name):
        """The rows are people: signing in, an invitation, the page of a colleague. Nobody owns them."""
        info = self.model.class_info(name) if name else None
        return (name or "").endswith("auth.models.User") or info is not None and self.model.is_subclass(info, "django.contrib.auth.base_user.AbstractBaseUser")

    # ---- what the project does elsewhere ----

    def changes_rows(self, function):
        """The function stores or deletes something: a check in it may guard the change only."""
        if function not in self.changing:
            last = function.name.rsplit(".", 1)[-1]
            self.changing[function] = last in CHANGING_HANDLERS or any(
                isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and self.changes(node, function.file) for node in self.body(function))
        return self.changing[function]

    def changes(self, call, file):
        """order.save(), Order.objects.filter(...).update(...), order.tags.add(...): not context.update(...) and names.add(...)."""
        if call.func.attr in CHANGING_CALLS:
            return True
        if call.func.attr not in CHANGING_LINKS:
            return False
        found = self.model.type_of(call.func.value, file)
        return found is not None and found.kind in ("queryset", "manager") or any(self.read_at(node, file) is not None for node in ast.walk(call))

    def reads_in(self, file):
        """[(call, Read)] of a file."""
        if file not in self.reads:
            tree = self.model.tree(file)
            found = [(node, self.read_at(node, file)) for node in base.all_nodes(tree)] if tree is not None else []
            self.reads[file] = [(node, read) for node, read in found if read is not None]
        return self.reads[file]

    def practice(self, model_name):
        """What the other places do: [(file, line, guard, True for a place that changes rows, the function or the class)]."""
        if model_name not in self.practices:
            table = self.model.django.model(model_name)
            kept, opened, named, shown = [], [], False, False
            for file in files_with(table.cls.short_name, "*.py") if table is not None else ():
                if base.is_test_path(file) or SERVICE_PATHS.search(file):
                    continue
                if len(kept) + len(opened) >= MAXIMUM_READS:
                    break
                for node, read in self.reads_in(file):
                    if len(kept) + len(opened) >= MAXIMUM_READS or read.model is not table or read.function is None or MAKING & {
                            name for name, _ in self.steps(read)}:
                        continue
                    why, changes = self.guard(read), self.changes_rows(read.function)
                    named = named or why.startswith("narrowed") and self.names_requester(read)
                    if why.startswith("narrowed") and read.function.cls is None:   # user_shops(user): each call of it is such a read
                        sites = [site for site in self.callers(read.function) if not base.is_test_path(site.file)]
                        kept.extend([(site.file, site.line, "{}()".format(read.function.name), changes, site.function) for site in sites]
                                    or [(file, node.lineno, why, changes, read.function)])
                    elif why and why not in ("staff only", NOT_KNOWN) and (
                            why.startswith("narrowed") and self.asks_itself(read) or not why.startswith("narrowed") and self.handed_on(read) or self.finds_checked_row(read)):
                        kept.append((file, node.lineno, why, changes, read.function))
                    elif not why and self.by_client_id(read) and not is_in_branch(file, node.lineno):   # what is under review says nothing about itself
                        opened.append((file, node.lineno, "", changes, read.function))
                    shown = shown or not why and self.shows_all(read)
            for name in [name for name, tables in self.rows_of_people().items() if model_name in tables]:   # request.user.shops.get(pk=pk)
                for file, node in self.own_rows(name):
                    function = self.model.enclosing_function(node, file)
                    if function is not None and self.serves(function) and len(kept) < MAXIMUM_READS:
                        kept.append((file, node.lineno, "narrowed by the rows of the user", self.changes_rows(function), function))
                        named = True
            views = self.views_of(table)
            for info, why in views:
                shown = shown or why == NOT_KNOWN or not why and any(self.model.is_subclass(info, name) for name in LISTING_VIEWS) and not hasattr(info.methods.get("get_queryset"), "node")
                if why != NOT_KNOWN and (why or not is_in_branch(info.file, info.line)):
                    (kept if why else opened).append((info.file, info.line, why, False, info))
            self.practices[model_name] = Practice(kept, opened, any(why and why != NOT_KNOWN for _, why in views), named, shown)
        return self.practices[model_name]

    def serves(self, function):
        """A view, also one whose route is in no branch yet."""
        return self.answers_requests(function) or function.cls is not None and self.model.django.used and self.model.django.view(function.cls) is not None \
            or function.cls is None and [item.name for item in function.parameters[:1]] == ["request"]

    def hands_unchecked(self, site, function, given):
        """record(request.user, request.data["goal"]) in a view that does not look at the goal before."""
        arguments = call_arguments(function, site.node)
        values = [arguments[name] for name in given if name in arguments and self.from_client(arguments[name], site.file)]
        names = {item.id for value in values for item in ast.walk(value) if isinstance(item, ast.Name)}.union(*map(self.address_parts, values)) - NOT_A_KEY
        return bool(values) and self.serves(site.function) and not staff_only(self.model, site.function) and not opened_to_all(self.model, site.function) \
            and not self.checked_in(site.function, names) and not self.checked_around(site.function, names) and not self.read_beside(site, values)

    def read_beside(self, site, values):
        """get_object_or_404(Order, pk=request.data["order"], owner=request.user); cancel(request.data["order"]): the view asked with the same words."""
        texts = {ast.unparse(part) for value in values for part in ast.walk(value) if last_text(part)}
        return any(read is not None and self.guard(read) not in ("", NOT_KNOWN) and any(ast.unparse(part) in texts for part in ast.walk(read.top) if isinstance(
            part, (ast.Subscript, ast.Call))) for node in self.body(site.function) for read in [self.read_at(node, site.file)])

    def shows_all(self, read):
        """Post.objects.filter(published=True) in a view: its author shows the rows to everybody. A count of them shows none."""
        steps, function = self.steps(read), read.function
        if ALL_AT_ONCE & {name for name, _ in steps} or not self.serves(function):
            return False
        names = {item.id for _, values in steps for value in values for item in ast.walk(value) if isinstance(item, ast.Name)}
        return not any(self.from_client(value, read.file) for _, values in steps for value in values) and names.isdisjoint(
            {item.name for item in function.parameters} | {item.id for item in self.body(function) if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Store)})

    def first_owner(self, table, place=None, changes=False, steps=3):
        """"file:line" of the only place that keeps the rows of the table to who asks, or the field that names their owner, also of the row they
        are a part of. Only for a table that no code outside of the branch and of this class reads: an older one has a habit, see private().
        A list for everybody or an open read beside the place in question speaks against it."""
        kept, opened, _served, _named, shown = self.practice(table.name)
        if shown or any(owner_of(item[4]) is not owner_of(place) and not is_in_branch(*item[:2]) for item in kept + opened) or self.manager_asks(table):
            return ""
        wholes = [self.model.django.model(relation.target) for relation in table.relations.values() if relation.forward and not relation.many and relation.on_delete == "CASCADE"
                  and relation.null is False and relation.target and not self.leads_to_person(relation)] if steps > 1 else []
        found = [self.private(whole, changes) or self.first_owner(whole, place, changes, steps - 1) for whole in wholes if whole is not None and whole is not table]
        if kept:
            reading = [item for item in kept if changes or not item[3]]
            return "{}:{}".format(*reading[0][:2]) if reading else ""   # only who changes a row is asked: everybody may see it
        field = self.owner_field(table)
        if any(self.is_open(whole) for whole in wholes if whole is not None and whole is not table):   # a comment on a post that everybody reads
            return ""
        return "{}{}:{}, {}.{}".format(OWNER_MARK, field.file or table.cls.file, field.line, table.cls.short_name, field.name) if field is not None else next(filter(None, found), "")

    def is_open(self, table):
        practice = self.practice(table.name)
        return practice.shown or bool(practice.open) and not practice.kept

    def owner_field(self, table):
        """The field that says whose the row is: the only link to a user, or the one called owner. created_by of a base class, or one
        that may be empty, only says who made it."""
        links = [relation for relation in table.relations.values() if relation.forward and not relation.many
                 and (self.leads_to_person(relation) or (relation.target or "").rsplit(".", 1)[-1] == "User")   # also a table of users the project made itself
                 and not NOT_OWNER_ROLE_PATTERN.search(relation.name) and (not relation.name.endswith("_by") or relation.name in OWNER_FIELD_NAMES)]
        named = [relation for relation in links if relation.name.startswith(OWNER_FIELD_NAMES)]
        links = [relation for relation in (named if len(links) > 1 else links) if relation.name not in AUDIT_OWNER_FIELDS
                 or relation.name in table.cls.own_attributes and not relation.null]
        return links[0].field if links else None

    def own_rows(self, name):
        """[(file, node)] of request.user.shops."""
        return [(file, node) for file in files_with("." + name, "*.py") if not base.is_test_path(file) and not SERVICE_PATHS.search(file) and self.model.tree(file) is not None
                for node in named_nodes(self.model, file).get(name, ()) if self.is_own_manager(node, file)]

    @staticmethod
    def is_forward(table, lookup):
        """Role.objects.filter(group__in=user.groups.all()): the groups that use a role do not own it; note.owner does own the note."""
        relation = table.relations.get((lookup or "").split("__")[0].removesuffix("_id"))
        return relation is None or relation.forward

    def names_requester(self, read):
        """filter(members=request.user), also inside of a method of the project: visible_to(user) with filter(members=user).
        restrict(user) that reads a table of rights says who may see a row, not whose it is."""
        for node in ast.walk(read.top):
            if isinstance(node, ast.keyword) and self.asks(node.value, read.file) and self.is_forward(read.model, node.arg):
                return True
            if isinstance(node, ast.Call) and any(self.asks(plain(item), read.file) for item in node.args):
                for target in self.model.resolve_call(node, read.file)[:2]:
                    given = {item.name for item in base.parameters_of(target.node)} - {"self", "cls"}
                    if any(isinstance(call, ast.Call) and called_name(call) in ("filter", "get", "exclude", "Q") and (
                            self.read_at(call, target.file) is None or self.read_at(call, target.file).model is read.model) and any(
                            (base.dotted_text(word.value) or "").split(".")[0] in given and self.is_forward(read.model, word.arg) for word in call.keywords) for call in ast.walk(target.node)):
                        return True
        return False

    def finds_checked_row(self, read):
        """The check of the function is about the row of this query: it was found by an id from outside, or by the parent it belongs to.
        State.objects.get(slug="open") is a row for everybody; Question.objects.filter(survey=survey): a question belongs to many surveys."""
        for _, values in self.steps(read):
            for word in values:
                relation = read.model.relations.get(word.arg.split("__")[0].removesuffix("_id")) if isinstance(word, ast.keyword) and word.arg else None
                if relation is not None and (relation.many or not relation.forward):
                    continue
                if self.from_client(word, read.file):
                    return True
                if relation is None:
                    continue
                value = word.value.value if isinstance(word.value, ast.Attribute) and word.value.attr in ("id", "pk") else word.value
                kind = self.model.type_of(value, read.file)
                if kind is not None and kind.kind == "instance" and relation.target and kind.name == relation.target:
                    return True
        return False

    def asks_itself(self, read):
        """The query names the user, or its manager does; not a row that was found with his help."""
        return self.manager_narrows(read) or any(name not in NOT_NARROWING and any(self.asks(plain(value), read.file) for value in values)
                                                 for name, values in self.steps(read))

    def private(self, table, changes=False):
        """"file:line" of a place that keeps the rows of this table to who asks, when the project does so as a rule.
        changes: the question is about a place that changes rows; for one that only reads, checks of changes prove nothing.
        One kept place is enough when it is the address that serves the table and the place in question is the only open one."""
        kept, opened, served, _named, _shown = self.practice(table.name)
        kept = [item for item in kept if changes or not item[3]]
        enough = len(kept) >= MINIMUM_KEPT or bool(kept) and served and len(opened) <= 1
        return "{}:{}{}".format(*kept[0][:2], " (the first {} reads were looked at)".format(MAXIMUM_READS) if len(kept) + len(opened) >= MAXIMUM_READS else "") \
            if enough and (len(opened) - 1) * KEPT_FOR_ONE_OPEN <= len(kept) else ""

    def limits_managers(self, table):
        """Some place that asks for a right keeps the rows of the table to who asks as well: the right alone does not open them all."""
        return any(item[4] is not None and asks_a_right(self.model, item[4]) for item in self.practice(table).kept)

    def is_named(self, read):
        """The client gives the key of the row or of its parent: pk, a unique field, shop_id. Not a secret key, whose owner is who knows it,
        nor a unique UUID beside the primary key, which is made for links."""
        found = False
        for name, values in self.steps(read):
            for word in [word for value in values for word in self.conditions(value, read.file)] if name not in NOT_NARROWING else ():
                field = word.arg.split("__")[0] if word.arg else None
                if field is None or not self.from_client(word, read.file):
                    continue
                written, relation = read.model.fields.get(field), read.model.relations.get(field.removesuffix("_id"))
                if KEY_LOOKUP.search(ID_LOOKUP.sub("", word.arg)) or written is not None and written.unique and not written.primary_key and self.is_random(read.model, field):
                    return False   # get(pk=pk, key=key): the number alone finds nothing
                if field in ("pk", "id") or relation is not None and relation.forward or written is not None and (
                        written.primary_key or written.unique and written.type != "UUIDField"):
                    found = True
        return found

    def is_random(self, table, field):
        """validated_data["slug"] = get_random_string(50): who knows such a key got it from the owner."""
        key = (table.name, field)
        if key not in self.random_keys:
            self.random_keys[key] = any(
                self.gives_random(node, field) for file in self.model.files_with(field) if not base.is_test_path(file) and table.cls.short_name in self.model.source(file)
                for node in base.all_nodes(self.model.tree(file) or ast.Module([], [])))
        return self.random_keys[key]

    @staticmethod
    def gives_random(node, field):
        named = isinstance(node, ast.keyword) and node.arg == field or isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Attribute) and target.attr == field or isinstance(target, ast.Subscript) and base.constant_value(target.slice) == field
            for target in node.targets)
        return named and any(isinstance(item, ast.Call) and RANDOM_CALL.search(base.dotted_text(item.func) or "") for item in ast.walk(node.value))

    def conditions(self, value, file):
        """[keyword] of an argument of filter(): shop_id=shop_id, Q(user=user) | Q(pk=pk), a name for such a Q and what was added to it."""
        if isinstance(value, ast.keyword):
            return [value]
        places = [value]
        if isinstance(value, ast.Name):
            places = [item.value for item in self.bindings(value, file) if item.value is not None] + list(self.additions(value, file))
        return [word for place in places for call in ast.walk(place) if isinstance(call, ast.Call) and called_name(call) == "Q" for word in call.keywords]

    def by_client_id(self, read):
        """The client names the row this query finds."""
        return any(self.from_client(value, read.file) for _, values in self.steps(read) for value in values)

    def table_of(self, view):
        """The model of the view; also when its manager comes from a library: queryset = Order.objects."""
        if view.model is not None or view.cls is None:
            return self.model.django.model(view.model) if view.model is not None else None
        attribute = view.cls.attributes.get("queryset")
        value = attribute.value if attribute is not None else None
        return next((found for found in (self.model_named(node.value, attribute.file or view.cls.file) for node in ast.walk(value) if isinstance(
            node, ast.Attribute) and node.attr in ("objects", "_default_manager")) if found is not None), None) if value is not None else None

    def views_of(self, table):
        """[(view class, what keeps its rows to who asks)] of the views that serve rows of the model."""
        found = []
        for view in self.model.django.views.values() if table is not None else ():
            if view.cls is None or self.table_of(view) is not table or base.is_test_path(view.file) \
                    or not any(self.model.is_subclass(view.cls, name) for name in SERVING_VIEWS) or class_is_staff(self.model, view.cls):
                continue
            found.append((view.cls, self.narrowed_view(view.cls) or self.class_guard(view.cls)))
        return found

    def narrowed_view(self, info):
        """The view shows who asks his own rows only: by its get_queryset() or by a filter backend."""
        method = info.methods.get("get_queryset")
        return "get_queryset()" if hasattr(method, "node") and self.narrows_by_itself(method) else self.filter_backend(info)

    def filter_backend(self, info):
        """Name of a filter backend of the project that reads who asks."""
        attribute = info.attributes.get("filter_backends")
        for node in ast.walk(attribute.value) if attribute is not None and attribute.value is not None else ():
            definition = self.model.resolve(node, attribute.file or info.file) if isinstance(node, (ast.Name, ast.Attribute)) else None
            backend = self.model.class_info(definition) if definition is not None and definition.kind == "class" else None
            method = backend.methods.get("filter_queryset") if backend is not None else None
            if method is not None and any(isinstance(item, ast.Attribute) and item.attr == "user" for item in ast.walk(method.node)):
                return backend.short_name
        return ""
