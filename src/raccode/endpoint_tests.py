"""Does an endpoint need a test of a refused access or of its queries, and is there one anywhere in the repository.

    hands_out_private_row(node, file)      ("Shop (file:line)", "post"): the table and a place that keeps it to its users, when this view or handler finds
                                           one of its rows for a client, and the verb of the handler that does it; ("", "") when it reaches no such
                                           table or only staff may open it
    routed_view(file, line)                (node, file) of the view that the route on this line of a urls module serves; None when it is not known
    route_marks(node, file)                how a test names the endpoint: names of its routes, the last words of their paths
    names_endpoint(test, marks)            True when the test holds one of them
    tests_naming(marks)                    {test file: all its lines} of the test files that may hold one of the marks
    test_doubts(node, file, table)         [text]: why the finding has to be read first: a test file that calls the endpoint and speaks of a refusal or of a second
                                           user somewhere, a request that names no row, rows that other code shows to everybody
"""
import ast
import re

from raccode.access_doubts import hidden_file, unrouted
from raccode.addresses import is_out_of_reach, routes_of
from raccode.core import is_test_file, read_text, run_git, source_lines_of
from raccode.facts import name_uses
from raccode.guards import class_is_staff, staff_only
from raccode.link_checks import leads_to_person
from raccode.model import base
from raccode.row_access import HANDLERS, ID_LOOKUP, MAKING, NOT_A_KEY, NOT_KNOWN, SERVING_VIEWS, SHORTCUTS, Read, owner_of, row_access
from raccode.secret_names import is_log_secret_name
from raccode.syntax import called_name

STAFF_ONLY = "staff only"
ROUTE_STEPS = 2          # view -> service -> query
MINIMUM_MARK = 5           # "id/" is in every test
ONE_ROW = ("retrieve", "update", "partial_update", "destroy", "get_object")
VERBS_OF_VIEW = {"DestroyAPIView": 1, "RetrieveAPIView": 1, "UpdateAPIView": 2, "RetrieveDestroyAPIView": 2, "RetrieveUpdateAPIView": 3, "RetrieveUpdateDestroyAPIView": 4}
ONE_ROW_VIEWS = tuple("rest_framework.mixins.{}ModelMixin".format(name) for name in ("Retrieve", "Update", "Destroy")) + (
    "django.views.generic.detail.SingleObjectMixin",)
OTHER_VIEWS = ("rest_framework.mixins.ListModelMixin", "django.views.generic.detail.BaseDetailView", "django.views.generic.list.BaseListView",
               "django.views.generic.edit.BaseUpdateView", "django.views.generic.edit.BaseDeleteView", "django.views.generic.edit.DeletionMixin")
KNOWN_OF_SELF = {"request", "args", "kwargs", "get_serializer", "serializer_class", "check_object_permissions"}
VERBS = {"get", "post", "put", "patch", "delete"}
VERB_OF_HANDLER = {"list": "get", "retrieve": "get", "create": "post", "update": "put", "partial_update": "patch", "destroy": "delete"}
GENERIC_SEGMENTS = {"api", "rest", "ajax", "list", "detail", "index", "view"}
MARK_IN_TEST = r"(?<![\w-]){0}(?!\w)(?!-(?!(?:list|detail)\b))"   # reverse("orders-list") names "orders"
SHORT_NAME_MARK = "{}'"       # reverse("shop:order:copy"): a short name counts as the end of a quoted text only
INTERNAL_ROUTE = re.compile(r"(?i)(?:^|[/^_-])internal(?:[/_-]|$)")
COMPARING = {"gt", "gte", "lt", "lte", "range", "contains", "icontains", "startswith", "istartswith", "isnull", "date", "year", "search"}   # they choose no row
OWN_KEY = re.compile(r"(?i)(?:^|_)(?:key|hash|nonce|signature|digest)$")
ROW_WORD = re.compile(r"(?:^|_)(?:pk|id|ids|uuid|slug)$")
REFUSAL_WORD = re.compile(r"(?i)\b40[134]\b|HTTP_40[134]|denied|forbidden|not_?found|stranger|intruder|(?:other|another|second|different|wrong|foreign)_?(?:user|owner|member|team|tenant|"
                          r"org|account|customer|person|company|client)|user_?(?:2|b|other|fail\w*|wrong)\b|non_?(?:owner|member|author)|not_(?:owner|member|author)|isolat|cannot|not_allowed|without_perm")
TEST_IMPORT = re.compile(r"(?m)^\s*from\s+([\w.]*test[\w.]*)\s+import\b")
STAFF_WORD = re.compile(r"(?i)(?:^|[/_. ])(?:admin|staff|superuser|backoffice)(?=$|[/_. ])")
ADDRESS_PART = re.compile(r"<[^>]*>|\{[^}]*\}|\(\?P<[^>]*>(?:[^()]|\([^()]*\))*\)|[\^$]|\\[AZ]")


def view_of(node, file):
    return row_access().model.function_at(node, file)


def hands_out_private_row(node, file):
    access = row_access()
    info = view_of(node, file)
    if info is None or serves_programs(info) or is_admin_action(node) or is_out_of_reach(getattr(info, "cls", None) or info):
        return "", ""
    everybody = is_open_to_all(info)   # such a view may still refuse by itself: if not task.public: check_rights(request, task)
    if isinstance(node, ast.ClassDef):
        if class_is_staff(access.model, info) or stands_unused(node, file) or finds_by_secret(access, info.methods.get("get_object")):
            return "", ""
        view = access.model.django.view(info) if access.model.django.used else None
        table = served_table(access, view) if view is not None and not everybody else None
        if table is not None and any(access.model.is_subclass(info, name) for name in SERVING_VIEWS) and not only_makes_rows(access.model, info) and not answers_by_itself(info):
            place = gives_one_row(info) and refuses_strangers(access, info) or access.private(table) or gives_one_row(info) and first_owned(access, table, info)
            if place:
                return "{} ({})".format(table.cls.short_name, place), ""
        functions = [method for method in info.own_methods.values() if hasattr(method, "node")]
    elif info.name.rsplit(".", 1)[-1] not in HANDLERS and not access.answers_requests(info) and any(
            not is_test_file(site.file) for site in access.model.possible_callers(info)):
        return "", ""   # a helper with a request parameter: the tests of its views count
    else:
        functions = [info]
    for function in functions:
        place = "" if staff_only(access.model, function) or asks_for_secret(function) else private_read(access, function, ROUTE_STEPS, set(), everybody)
        if place:
            name = function.name.rsplit(".", 1)[-1]
            return place, VERB_OF_HANDLER.get(name) or (name if name in VERBS else "")
    return "", ""


def only_makes_rows(model, info):
    """A CreateView or CreateAPIView gives nobody a row that exists already."""
    return any(model.is_subclass(info, name) for name in ("django.views.generic.edit.BaseCreateView", "rest_framework.mixins.CreateModelMixin")) and not any(
        model.is_subclass(info, name) for name in (*ONE_ROW_VIEWS[:3], *OTHER_VIEWS))


def answers_by_itself(info):
    """class Remove(DestroyAPIView): def delete(...) finds the row itself: the queryset of the class is never asked. Of self it takes the request
    and its own methods, which do the same; anything else (self.retrieve, a method of a mixin, RetrieveAPIView.get(self, request)) may ask the queryset."""
    methods = {name: method.node for name, method in info.own_methods.items() if hasattr(method, "node")}
    asked = next((VERBS_OF_VIEW[name] for item in info.mro for name in [item.name.rsplit(".", 1)[-1]] if name in VERBS_OF_VIEW), len(VERBS))
    if not {"get_object", "get_queryset", "filter_queryset"}.isdisjoint(methods) or len(VERBS & set(methods)) < asked:
        return False
    nodes = [node for method in methods.values() for node in base.own_nodes(method)]
    known = [node for node in nodes if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "self" and (node.attr in KNOWN_OF_SELF or node.attr in methods)]
    return len(known) == sum(isinstance(node, ast.Name) and node.id in ("self", "super") for node in nodes)


def is_own_by_links(access, read):
    """Bookmark.objects.get(user=request.user, article=pk): the client names the article, and of the bookmarks only his own can be found."""
    if "exclude" in {name for name, _ in access.steps(read)}:
        return False   # the rows of everybody else
    given = [word for _, values in access.steps(read) for word in values]
    words = [word for word in given if isinstance(word, ast.keyword) and word.arg]
    chosen = [word for word in words if access.from_client(word.value, read.file)]
    return len(words) == len(given) and any(access.is_requester(word.value, read.file) or isinstance(word.value, ast.Attribute) and word.value.attr in ("id", "pk") and access.is_requester(
        word.value.value, read.file) for word in words) and bool(chosen) and all(leads_to_a_row(read.model, word.arg) for word in chosen)


def leads_to_a_row(table, name):
    field = table.fields.get(name) or table.fields.get(name.removesuffix("_id"))
    return field is not None and field.type in ("ForeignKey", "OneToOneField")


def is_admin_action(node):
    """@admin.action def publish(modeladmin, request, queryset): the admin site lets only staff come here."""
    return isinstance(node, base.FUNCTION_NODES) and (len(node.args.args) == 3 and [item.arg for item in node.args.args[1:]] == ["request", "queryset"] or any(
        (base.dotted_text(item.func if isinstance(item, ast.Call) else item) or "") == "admin.action" for item in node.decorator_list))


def served_table(access, view):
    """The table of the view, also of one that names it in get_queryset() only."""
    method = view.cls.methods.get("get_queryset") if view.cls is not None else None
    found = {read.model.name: read.model for node in ast.walk(method.node) if isinstance(node, ast.Call) for read in [access.read_at(node, method.file)]
             if read is not None} if hasattr(method, "node") else {}
    return access.table_of(view) or (next(iter(found.values())) if len(found) == 1 else None)


def finds_by_secret(access, method):
    """def get_object(self): return get_object_or_404(Order, pk=pk, key=key)"""
    return hasattr(method, "node") and any(is_secret_word(word) and access.from_client(word, method.file) for node in base.own_nodes(method.node) if isinstance(
        node, ast.Call) for word in node.keywords)


def asks_for_secret(function):
    """def verify(request, code, token): if channel.make_token() == token: ... Who has the token was given it by the server."""
    secrets = {item.name for item in function.parameters if is_log_secret_name(item.name, bare_token=True) or OWN_KEY.search(item.name)}
    return bool(secrets) and any(isinstance(node, ast.Compare) and any(isinstance(item, ast.Name) and item.id in secrets for item in ast.walk(node))
                                 for node in base.own_nodes(function.node))


def is_secret_word(word):
    return isinstance(word, ast.keyword) and bool(word.arg) and (is_log_secret_name(word.arg, bare_token=True) or bool(OWN_KEY.search(word.arg)))


def is_open_to_all(info):
    """permission_classes = [AllowAny]: nobody is refused there."""
    model, owner = row_access().model, info if hasattr(info, "own_methods") else info.cls
    view = model.django.view(owner) if owner is not None and model.django.used else None
    return view is not None and view.permissions_source != "default" and list(view.permissions or ()) == ["rest_framework.permissions.AllowAny"]


def stands_unused(node, file):
    """No other place of the repository names the class, and no decorator like @register_view(Shop, "orders") takes it: no route leads to it. The routes of the model are no proof, it may miss some.
    A project without any routes says nothing: they are written later, or elsewhere."""
    return bool(row_access().model.django.urls) and not node.decorator_list and not any(use[0] != file or use[1] != node.lineno for use in name_uses(node.name) if not is_test_file(use[0]))


def serves_programs(info):
    """path("internal/", include(...)): other services of the project call it with a key of their own, no user does."""
    owner = info if hasattr(info, "own_methods") else info.cls or info
    model = row_access().model
    routes = [url.full_route or url.route or "" for url in model.django.urls if url.view == getattr(owner, "dotted", owner.name)] if model.django.used else []
    return bool(routes) and all(INTERNAL_ROUTE.search(route) for route in routes)


def routed_view(file, line):
    model = row_access().model
    url = next((item for item in model.django.urls if item.file == file and item.line == line and item.view), None) if model.django.used else None
    definition = model.lookup(url.view) if url is not None else None
    info = (model.class_info(definition) if definition.kind == "class" else model.function_info(definition)) if definition is not None else None
    return (info.node, info.file) if info is not None and getattr(info, "node", None) is not None else None


def private_read(access, function, steps, seen, refused=False):
    """The function, or one it calls, finds one row of a private table by a value from outside. refused: only a row that is refused right here."""
    if function in seen:
        return ""
    seen.add(function)
    for node in base.own_nodes(function.node):
        if not isinstance(node, ast.Call):
            continue
        if function.cls is not None and base.dotted_text(node.func) in ("self.get_object", "self.aget_object"):   # in an action or a handler of the view
            view = access.model.django.view(function.cls) if access.model.django.used else None
            table = served_table(access, view) if view is not None else None
            place = (refuses_strangers(access, function.cls) or access.private(table, access.changes_rows(function))) if table is not None and not refused else ""
            if place and not access.is_user_model(table.name):
                return "{} ({})".format(table.cls.short_name, place)
        read = access.read_at(node, function.file)
        if read is not None and not MAKING & {name for name, _ in access.steps(read)} and names_row(access, read) and not access.is_user_model(read.model.name) and not is_own_by_links(access, read):
            place = shown_private(access, read, refused) or not refused and first_owned(access, read.model, read.function)
            if place:
                return "{} ({})".format(read.model.cls.short_name, place)
        if not refused and picks_own_row(access, node, function.file):
            return "a row of who asks ({}:{}, found among the rows of the user)".format(function.file, node.lineno)
        place = own_queryset_read(access, node, function, refused)
        if place:
            return place
        for target in access.model.resolve_call(node, function.file)[:2] if steps else ():
            place = private_read(access, target, steps - 1, seen, refused)
            if place:
                return place
    return ""


def shown_private(access, read, refused):
    return refuses_here(access, read) or not refused and access.private(read.model, access.changes_rows(read.function))


def refuses_here(access, read):
    """This very place refuses a stranger: whose the row is, needs no other place of the project to show it."""
    why = access.guard(read)
    if why in ("", STAFF_ONLY, NOT_KNOWN) or why.startswith("narrowed") and not access.asks_itself(read) and not access.finds_checked_row(read):
        return ""
    return "{}:{}, {}".format(read.file, read.call.lineno, why)


def first_owned(access, table, place):
    """The table has a link to a user, and the place under review is the only code that finds its rows: nothing else can say yet whether they are private."""
    kept, opened, _served, named, _shown = access.practice(table.name)
    return "it has an owner: {}".format(table.cls.file) if leads_to_person(table, 1) and not kept and not named and all(owner_of(item[4]) is owner_of(place) for item in opened) else ""


def own_queryset_read(access, call, function, refused=False):
    """get_object_or_404(self.queryset, pk=pk), self.queryset.annotate(...).get(pk=pk): the table stands in the class."""
    rows = call.args[0] if called_name(call) in SHORTCUTS and call.args else call.func.value if called_name(call) in ("get", "aget") and isinstance(
        call.func, ast.Attribute) else None
    while isinstance(rows, ast.Call) and isinstance(rows.func, ast.Attribute) and rows.func.attr != "get_queryset":
        rows = rows.func.value
    if function.cls is None or base.dotted_text(rows.func if isinstance(rows, ast.Call) else rows) not in ("self.queryset", "self.get_queryset"):
        return ""
    attribute = function.cls.attributes.get("queryset")
    written = next((found for found in (access.read_at(item, attribute.file or function.cls.file) for item in ast.walk(attribute.value)) if found is not None),
                   None) if attribute is not None and attribute.value is not None else None
    if written is None:
        return ""
    read = Read(written.model, call, access.whole_query(call, function.file), function.file, function)
    if not names_row(access, read) or access.is_user_model(read.model.name):
        return ""
    place = refuses_here(access, read) or not refused and (refuses_strangers(access, function.cls) or access.private(read.model, access.changes_rows(read.function)))
    return "{} ({})".format(read.model.cls.short_name, place) if place else ""


def picks_own_row(access, call, file):
    """request.user.order_set.get(pk=request.data["order"])"""
    rows = call.args[0] if called_name(call) in SHORTCUTS and call.args else call.func.value if called_name(call) in ("get", "aget") and isinstance(
        call.func, ast.Attribute) else None
    while isinstance(rows, ast.Call) and isinstance(rows.func, ast.Attribute):
        rows = rows.func.value
    return isinstance(rows, ast.Attribute) and isinstance(rows.value, ast.Attribute) and access.is_requester(rows.value, file) and any(
        word.arg and ID_LOOKUP.search(word.arg) and access.from_client(word, file) for word in call.keywords)


def refuses_strangers(access, info):
    """The view keeps its rows to who asks: its get_queryset(), a filter backend, a permission class that looks at the address or at the row."""
    why = access.narrowed_view(info) or access.class_guard(info)
    if why == NOT_KNOWN:
        return ""
    return "{}:{}, {}".format(info.file, info.line, why) if why else looks_at_the_row(access, info)


def looks_at_the_row(access, info):
    """has_object_permission(self, request, view, obj) of a permission class of the project compares the row with who asks."""
    view = access.model.django.view(info)
    for name in [part for item in (view.permissions or () if view is not None else ()) for part in item.split(" | ")]:
        definition = access.model.lookup(name)
        permission = access.model.class_info(definition) if definition is not None and definition.kind == "class" else None
        method = permission.methods.get("has_object_permission") if permission is not None else None
        if not hasattr(method, "node") or len(method.parameters) < 4:
            continue
        row = method.parameters[3].name
        if any(isinstance(node, (ast.Compare, ast.Call)) and access.is_check(node, {row}, method.file) for node in base.own_nodes(method.node)):
            return "{}:{}, {}".format(method.file, method.node.lineno, permission.short_name)
    return ""


def gives_one_row(info):
    """A client can name one row of the view: a page with a list only refuses nobody, it shows less."""
    return any(name in info.own_methods for name in ONE_ROW) or any(row_access().model.is_subclass(info, name) for name in ONE_ROW_VIEWS)


def names_row(access, read):
    """The client says which row it is, by more than a secret of the row: who has the token of a device is its owner."""
    given = [word for _, values in access.steps(read) for number, word in enumerate(values) if access.from_client(word, read.file) and (
        isinstance(word, ast.Call) or not number or isinstance(word, ast.keyword) and (word.arg or "").rsplit("__", 1)[-1] not in COMPARING)]
    return bool(given) and not any(is_secret_word(word) for word in given)


def route_marks(node, file):
    """[(text, ...)]: a test that holds all texts of one of them names the endpoint: ("order-cancel",), ("orders", "cancel")."""
    access, info = row_access(), view_of(node, file)
    if info is None:
        return []
    owner = info if isinstance(node, ast.ClassDef) else info.cls or info
    own, marks = info.name.rsplit(".", 1)[-1] if owner is not info else "", set()
    action = action_names(info) if own and own not in VERBS | set(VERB_OF_HANDLER) else []   # the test of an action names the action
    verb = (VERB_OF_HANDLER[own],) if own in VERB_OF_HANDLER else ()
    for url in access.model.django.urls if access.model.django.used else ():
        if url.view != getattr(owner, "dotted", owner.name):
            continue
        segments, names = route_segments(url.full_route or url.route or built_route(url)), [url.name] if url.name else []
        base_name = base.keyword_value(url.node, "basename") if isinstance(url.node, ast.Call) and called_name(url.node) == "register" else None
        if base_name is not None and isinstance(base.constant_value(base_name), str):
            names += [base.constant_value(base_name) + ending for ending in ("-list", "-detail")]
        elif isinstance(url.node, ast.Call) and called_name(url.node) == "register" and base_name is None:   # the router takes the name of the model
            table = access.table_of(access.model.django.view(owner)) if hasattr(owner, "own_methods") and access.model.django.view(owner) is not None else None
            names += [table.cls.short_name.lower() + ending for ending in ("-list", "-detail")] if table is not None else []
        if action:
            marks |= {(name.rsplit("-", 1)[0] + "-" + word,) for name in names for word in action} | {(*segments[-1:], word) for word in action}
        else:
            marks |= {(name, *verb) if len(name) >= MINIMUM_MARK else (SHORT_NAME_MARK.format(name), *app_words(info.file), *verb) for name in names}
            marks |= {(*segments[-2:], *verb)} if segments else set()
    for route in access.model.web.routes:
        if route.function is not None and route.function == info:
            marks.add(route_segments(route.full_path or route.path or "")[-2:])
    return sorted(mark for mark in marks if mark and max(map(len, mark)) >= MINIMUM_MARK) or [(word,) for word in action]


def app_words(file):
    """The folder of the application: "copy" alone is a name in many of them, its tests are found by the word of the application."""
    return tuple(part for part in file.split("/")[:-1] if part not in ("views", "api", "src", "apps"))[-1:]


def action_names(info):
    """@action(url_path="history", url_name="log") def show_history: every name a test may call it by."""
    written = [base.constant_value(word.value) for decorator in info.node.decorator_list if isinstance(decorator, ast.Call)
               for word in decorator.keywords if word.arg in ("url_path", "url_name")]
    own = info.name.rsplit(".", 1)[-1]
    return sorted({own, own.replace("_", "-")} | {part for text in written if isinstance(text, str) for part in route_segments(text)})


def built_route(url):
    """rf"^stacks/(?P<pk>{UUID})/delete/?$": the values put into the text are parts of the address."""
    route = url.node.args[0] if isinstance(url.node, ast.Call) and url.node.args else None
    return "".join(item.value if isinstance(item, ast.Constant) else "<value>" for item in route.values) if isinstance(route, ast.JoinedStr) else ""


def route_segments(path):
    """("orders", "items") of "api/v1/orders/<int:pk>/items/": the last ones tell the endpoint from its neighbours."""
    return tuple(part for text in ADDRESS_PART.split(path) for part in re.findall(r"[\w.-]+", text) if len(part) > 2 and part.lower() not in GENERIC_SEGMENTS)


def names_endpoint(test, marks, verb=""):
    """test: (its text, the text its file shares), in lower case. A test that sends a GET only says nothing about the post() of the same address."""
    text = " ".join(test).replace('"', "'")
    sent = {name for name in VERBS if re.search(r"(?<!\w){}(?!\w)".format(name), test[0])} if verb else set()
    if sent and verb not in sent:
        return False
    return any(all(re.search(MARK_IN_TEST.format(re.escape(part.lower())), text) for part in mark) for mark in marks)


def tests_naming(marks):
    files, kept = set(), row_access().model.__dict__.setdefault("_facts", {}).setdefault("files naming", {})
    for mark in {max([part for part in mark if not part.endswith("'")] or mark, key=len) for mark in marks}:
        if mark not in kept:
            kept[mark] = (run_git(["grep", "--untracked", "-l", "-I", "-i", "-F", "-e", mark, "--", "*.py"]) or "").splitlines()
        files.update(kept[mark])
    return whole_files(files)


def whole_files(paths):
    return {path: set(range(1, len(source_lines_of(read_text(path))) + 1)) for path in sorted(paths) if is_test_file(path)}


def test_doubts(node, file, table_name):
    access, info, found = row_access(), view_of(node, file), []
    if info is None:
        return found
    near = refusal_in_sight(node, file, table_name)
    if near:
        found.append("a test file about it or about its rows speaks of a refusal or of another user: {}".format(near))
    owner = info if isinstance(node, ast.ClassDef) else info.cls
    found += hidden_file(file) + (unrouted(owner) if owner is not None and access.model.django.used and access.model.django.view(owner) is not None else [])
    if STAFF_WORD.search(" ".join([file, node.name] + [url.full_route or url.route or "" for url in routes_of(getattr(info, "cls", None) or info)])):
        found.append("the address or the file speaks of staff")
    if not names_any_row(node, info):
        found.append("the request names no row by an id")
    view = access.model.django.view(info) if isinstance(node, ast.ClassDef) and access.model.django.used else None
    table = served_table(access, view) if view is not None else None
    if table is not None and access.practice(table.name).shown and not refuses_strangers(access, info):
        found.append("other code shows rows of {} to everybody".format(table.cls.short_name))
    return found


def refusal_in_sight(node, file, table_name):
    """"file:line" of the first such word in a test file that names a route of the endpoint, its class, its function or the table of its rows."""
    name, kept = node.name, row_access().model.__dict__.setdefault("_facts", {}).setdefault("refusals of test files", {})
    marks = route_marks(node, file) + ([(name,)] if len(name) >= MINIMUM_MARK and name not in VERBS else [])
    owner = row_access().model.enclosing_class(node, file) if not isinstance(node, ast.ClassDef) else None
    marks += [(owner.short_name,)] if owner is not None else []
    marks += [(mark[-1],) for mark in marks if len(mark) > 1 and len(mark[-1]) >= MINIMUM_MARK and mark[-1] not in VERBS | GENERIC_SEGMENTS]   # a helper of the tests writes the rest
    marks += [(table_name,)] if table_name[:1].isupper() else []
    for path in tests_naming(marks) if marks else ():
        text = read_text(path)
        if not names_endpoint((text.lower(), ""), marks):
            continue
        if path not in kept:
            kept[path] = next(("{}:{}".format(place, number) for place in [path, *helpers_of(text)]
                               for number, line in enumerate(source_lines_of(read_text(place) or ""), 1) if REFUSAL_WORD.search(line)), "")
        if kept[path]:
            return kept[path]
    return ""


def helpers_of(text):
    """from shop.tests_helpers import check_private: the refusal may be asked there."""
    model, named = row_access().model, {found.strip(".").replace(".", "/") + ".py" for found in TEST_IMPORT.findall(text)}
    return [file for file in model.files if base.is_test_path(file) and any(file == name or file.endswith("/" + name) for name in named)] if named else []


def names_any_row(node, info):
    """A part of the address, or an id the function takes out of the request."""
    owner = info if isinstance(node, ast.ClassDef) else info.cls or info
    own = info.methods.get("get_object") if isinstance(node, ast.ClassDef) else None
    if isinstance(node, ast.ClassDef) and gives_one_row(info) and not (hasattr(own, "node") and row_access().asks_somewhere(own) and not any(
            isinstance(part, ast.Attribute) and part.attr in ("kwargs", "data", "GET", "POST", "query_params") for part in base.own_nodes(own.node))):   # the profile of the one who asks
        return True
    if any(ADDRESS_PART.search((url.full_route or url.route or built_route(url) or "").strip("^$/")) for url in routes_of(owner)):
        return True
    functions = [method for method in info.own_methods.values() if hasattr(method, "node")] if isinstance(node, ast.ClassDef) else [info]
    if any(isinstance(part, ast.Call) and called_name(part) in ("get_object", "aget_object") or isinstance(part, ast.Attribute) and part.attr == "kwargs"
           for function in functions for part in base.own_nodes(function.node)) or any(
               item.name not in NOT_A_KEY and item.default is None and not item.name.startswith("*") for function in functions if function.cls is None for item in function.parameters[1:]):
        return True
    return any(any(ROW_WORD.search(item.name) for item in function.parameters) or any(
        isinstance(part, ast.Constant) and isinstance(part.value, str) and ROW_WORD.search(part.value) for part in base.own_nodes(function.node)) for function in functions)
