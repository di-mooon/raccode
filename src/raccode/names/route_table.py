"""The routes a project registers: names with their namespaces, parameters and views, and the places the reader cannot see into.

    table = RouteTable(model)
    table.find("shop:detail")   -> Found(state, routes): has, missing or open"""
import ast
import re

from raccode.model.base import (
    all_nodes, ExternalClass, Record, block_statements, constant_value, dotted_text, is_test_path, keyword_value, last_part, target_names,
)
from raccode.model.drf import HTTP_METHODS, INCLUDE, MODEL_ACTIONS, PATH_FUNCTIONS
from raccode.model.index import run_git
from raccode.names.closed import HAS, MISSING, OPEN
from raccode.names.unread import KNOWN_BASES

NO_NAMES = {"static", "staticfiles_urlpatterns", "never_cache"}
KEEPS_LIST = {"i18n_patterns", "format_suffix_patterns", "list", "tuple", "debug_toolbar_urls", "decorator_include"}
PLAIN_ROUTERS = {"rest_framework.routers.SimpleRouter", "rest_framework.routers.DefaultRouter", "rest_framework.routers.BaseRouter"}
LIBRARY_ROUTES = {   # names of the url modules of Django and DRF by their documentation: name -> parameters
    "django.contrib.auth.urls": {"login": (), "logout": (), "password_change": (), "password_change_done": (), "password_reset": (),
                                 "password_reset_done": (), "password_reset_confirm": ("uidb64", "token"), "password_reset_complete": ()},
    "django.conf.urls.i18n": {"set_language": ()},
    "django.contrib.flatpages.urls": {"django.contrib.flatpages.views.flatpage": ("url",)},
}
LIBRARY_NAMESPACES = {"rest_framework.urls": ("rest_framework", {"login": (), "logout": ()})}
ADMIN_NAMES = {"index", "login", "logout", "password_change", "password_change_done", "jsi18n", "app_list", "view_on_site", "autocomplete"}
ADMIN_ACTIONS = {"changelist", "add", "history", "delete", "change"}
MAX_DEPTH = 12
COMPUTED_LABEL = re.compile(r"\bname\s*=\s*(?![\"'][\w:.-]*[\"']\s*[,)])")


class Route(Record):
    """names: aliases of each namespace from the outside in, [{"shop"}]; required, optional: names of its parameters; count: number of
    unnamed ones, None when the route is not known. text: the route as written with those above it."""
    __slots__ = ("name", "names", "required", "optional", "count", "view", "file", "line", "node", "text", "regex", "own_text", "methods")


class Found(Record):
    """state, routes that have the name; reason: name (nobody has it) or namespace (it is registered under other ones: known)."""
    __slots__ = ("state", "routes", "reason", "known")


class RouteTable:
    def __init__(self, model):
        self.model, self.django = model, model.django
        self._routes = None
        self._open = []          # [namespaces] of the places with routes that are not known
        self._names_anywhere = self._patterns_anywhere = self._namespaces = None
        self._router_cache, self._files_read, self._named_files = {}, set(), {}
        self._names_unread = self._second_table = self._computed = None
        self._open_texts, self._addresses, self._methods = [], None, None

    # ---------- questions ----------
    @property
    def routes(self):
        """[Route] reached from ROOT_URLCONF."""
        if self._routes is None:
            self._routes, roots = [], []
            for setting in self.django.setting("ROOT_URLCONF"):
                text = constant_value(setting.node)
                file = self.model.path_of(text) if isinstance(text, str) else None
                if is_test_path(setting.file):
                    continue
                if file is None:
                    self.unknown([])
                elif file not in roots:
                    roots.append(file)
            if not roots:
                self.unknown([])
            for file in roots:
                self._read_file(file, [], "", (), (), 0, ())
        return self._routes

    def find(self, name):
        parts = name.split(":")
        routes = [route for route in self.routes if route.name == parts[-1] and same_path(route.names, parts[:-1])]
        if routes:
            return Found(state=HAS, routes=routes)
        if parts[0] == "admin" and len(parts) == 2 and self._no_such_admin(parts[1]):
            return Found(state=MISSING, routes=[], reason="name", known=sorted(
                route_label(route) for route in self.routes if route.name and route.names and "admin" in route.names[0]))
        if self._is_shown_elsewhere(parts[0]) or self._is_open(parts[:-1]) or self._somewhere(parts[-1]) and not self._elsewhere(parts) or self._unread(parts[-1]):
            return Found(state=OPEN, routes=[])
        others = [route for route in self.routes if route.name == parts[-1]]
        if others:
            return Found(state=MISSING, routes=others, reason="namespace", known=sorted({route_label(route) for route in others}))
        return Found(state=MISSING, routes=[], reason="name", known=sorted({route_label(route) for route in self.routes if route.name}))

    def may_have_more(self, name, routes):
        """Another place of the project gives a route this name, and it stands where the routes are not known: a list that grows under an if."""
        parts = name.split(":")
        if not self._is_open(parts[:-1]):
            return False
        if self._computes_names():
            return True
        label = re.compile(r"\bname\s*=\s*[\"']" + re.escape(parts[-1]) + r"[\"']")
        return sum(len(label.findall(self.model.source(file))) for file in self.model.files if "url" in file and not is_test_path(file)) > len(routes)

    def _computes_names(self):
        """path(kind + "/", view, name=kind) for kind in [...]: the name may be any."""
        if self._computed is None:
            self._computed = any(isinstance(node, ast.Call) and last_part(dotted_text(node.func) or "") in ("path", "re_path", "url")
                                 and any(word.arg == "name" and not isinstance(word.value, ast.Constant) for word in node.keywords)
                                 for file in self.model.files if "url" in file and not is_test_path(file) and COMPUTED_LABEL.search(self.model.source(file)) and self.model.tree(file) is not None
                                 for node in all_nodes(self.model.tree(file)))
        return self._computed

    def _no_such_admin(self, name):
        """admin:<application>_<model>_change of an application of the project that has no such model."""
        app, _bar, rest = name.partition("_")
        model, _bar, action = rest.rpartition("_")
        rows = [row for row in self.django.by_key.values() if not row.abstract]
        labels = {row.app_label for row in rows}
        if action not in ADMIN_ACTIONS or not model or app not in labels or any(label.startswith(app + "_") for label in labels):
            return False
        if any(self._has_unread_base(file, qualname) for file in self.model.files if not is_test_path(file) for qualname in self.model.project.summary(file)["c"]
               if qualname.lower() == model and self.django.app_label(file) == app):
            return False   # class User(AbstractUser of a library): a model by a base nobody read
        return not any(row.app_label == app and row.short_name.lower() == model for row in rows) and not self._somewhere(name)

    def _has_unread_base(self, file, qualname):
        info = self.model.class_by_name(file, qualname)
        return info is not None and (info.unknown_base or any(isinstance(item, ExternalClass) and not item.name.startswith((*KNOWN_BASES, "builtins.", "abc.", "typing."))
                                                              for item in info.mro))

    def _is_shown_elsewhere(self, namespace):
        """An application for the projects of others: it registers rows for the admin site, and only its tests and examples have settings with routes."""
        return namespace == "admin" and bool(self.django.admin) and all(is_test_path(setting.file) or BESIDE_LIBRARY.search(setting.file) and self._is_packed() for setting in self.django.setting("ROOT_URLCONF")) and not any(route.names and "admin" in route.names[0] for route in self.routes)

    def has_admin(self):
        """An admin site stands among the routes, or the project has one of its own under any name."""
        return any(route.names and "admin" in route.names[0] for route in self.routes) or any(not is_test_path(file) for file in self.model.files_with("AdminSite"))

    def _is_packed(self):
        """The project is built into a package: a folder named demo/ of a plain site is the site itself."""
        listed = run_git(self.model.root, ["grep", "--untracked", "-l", "-I", "-E", r"^\[build-system\]|^classifiers|\bsetup\(", "--", ":(glob)**/setup.py", ":(glob)**/pyproject.toml"])
        return bool((listed or "").strip())

    def _elsewhere(self, parts):
        return any(route.name == parts[-1] for route in self.routes)

    def _is_open(self, namespaces):
        """A place with unknown routes may hold the name: one inside these namespaces, or one above them that may open a namespace."""
        self.routes   # reads the files
        for place in self._open:
            if len(place) <= len(namespaces) and all(name in aliases for aliases, name in zip(place, namespaces)):
                if len(place) == len(namespaces):
                    return True
                if not self._known_namespace(namespaces[:len(place) + 1]):
                    return True
        return False

    def _known_namespace(self, namespaces):
        return any(len(route.names) >= len(namespaces) and same_path(route.names[:len(namespaces)], namespaces) for route in self.routes)

    def _unread(self, name):
        """A file with routes that ROOT_URLCONF does not reach has the name: request.urlconf may choose it for another host."""
        self.routes   # reads the files
        self._somewhere(name)
        return name in self._names_unread

    @property
    def second_table(self):
        """The project has another list of routes for some requests: request.urlconf = ..., PUBLIC_SCHEMA_URLCONF = ..."""
        if self._second_table is None:
            self._second_table = any(SECOND_TABLE.search(self.model.source(file)) for file in self.model.files if not is_test_path(file))
        return self._second_table

    def owns(self, address):
        """Some route of the project begins with the first part of the address: the front server, a middleware or a prefix for the
        language answers the others."""
        first = address.strip("/").split("/")[0]
        return bool(first) and any(re.match(r"\^?" + re.escape(re.escape(first)) + r"(/|$)", route.text or "") for route in self.routes)

    def _somewhere(self, name):
        """A route of a file that nothing includes, or a computed name, may be this one."""
        if self._names_anywhere is None:
            self._names_anywhere, self._patterns_anywhere, self._names_unread = set(), [], set()
            for file in self.model.files:
                text = self.model.source(file)
                if "path(" not in text and "url(" not in text or self.model.tree(file) is None:
                    continue
                for node in all_nodes(self.model.tree(file)):
                    if isinstance(node, ast.Call) and last_part(dotted_text(node.func) or "") in ("path", "re_path", "url", "register"):
                        label = keyword_value(node, "name")
                        label = label if label is not None else node.args[3] if len(node.args) > 3 else None
                        if isinstance(label, ast.Constant):
                            self._names_anywhere.add(label.value)
                            if self._files_read and file not in self._files_read and not is_test_path(file):
                                self._names_unread.add(label.value)
                        elif label is not None:
                            self._patterns_anywhere.append(pattern_of(label))
        return name in self._names_anywhere or any(pattern.match(name) for pattern in self._patterns_anywhere)

    # ---------- reading ----------
    def _read_file(self, file, names, text, required, optional, count, seen):
        """Routes of one urls module under a prefix. seen: files on the way, a module that includes itself ends."""
        if file in seen or len(seen) > MAX_DEPTH or self.model.tree(file) is None:
            self.unknown(names, text)
            return
        self._files_read.add(file)
        place = Place(self, file, names, text, required, optional, count, seen + (file,))
        found, made_here = False, False
        for statement in block_statements(self.model.tree(file).body):
            value = getattr(statement, "value", None)
            if isinstance(statement, (ast.Assign, ast.AugAssign, ast.AnnAssign)) and value is not None:
                targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
                if any("urlpatterns" in target_names(target) for target in targets):
                    if isinstance(statement, ast.Assign) and any(isinstance(node, ast.Name) and node.id == "urlpatterns" and value is not node
                                                                 for call in ast.walk(value) if isinstance(call, ast.Call) for node in ast.walk(call)):
                        self.unknown(names, text)   # urlpatterns = [path("app/", include(urlpatterns))]: all of them have moved
                    takes_over = isinstance(statement, ast.AugAssign) or any(isinstance(node, ast.Name) and node.id == "urlpatterns" for node in ast.walk(value))
                    found, made_here = True, made_here or not takes_over
                    place.read(value)
            elif isinstance(statement, ast.Expr) and isinstance(value, ast.Call) and (dotted_text(value.func) or "").startswith("urlpatterns."):
                found = True
                if value.args:
                    place.read(value.args[-1])
        if found and not made_here:   # from .base import * and then urlpatterns += [...], urlpatterns = [...] + urlpatterns
            for other in self._lists_taken_from(file):
                self._read_file(other, names, text, required, optional, count, seen + (file,)) if other else self.unknown(names, text)
        if not found:
            definition = self.model.global_name(file, "urlpatterns")
            if definition is not None and definition.file and definition.file != file:   # from .urls_base import urlpatterns
                self._read_file(definition.file, names, text, required, optional, count, seen + (file,))
            else:
                self.unknown(names, text)

    def _lists_taken_from(self, file):
        """Files whose urlpatterns a module imports, by its name or with *; None for one that is not in the project."""
        found = []
        for statement in block_statements(self.model.tree(file).body):
            if not isinstance(statement, ast.ImportFrom) or not {"*", "urlpatterns"}.intersection(item.name for item in statement.names):
                continue
            folder = file.split("/")[:-statement.level] if statement.level else []
            parts = folder + (statement.module or "").split(".") if statement.module else folder
            if statement.level:
                path = next((path for path in ("/".join(parts) + ".py", "/".join(parts + ["__init__.py"])) if path in self.model.files), None)
            else:
                path = self.model.path_of(statement.module)
            if path is None or "urlpatterns" in self.model.source(path):
                found.append(path)
        return found

    def is_read(self, file):
        """The routes of the module are part of the project's; a urls module nobody includes is not."""
        self.routes   # reads the files
        return file in self._files_read or not self._files_read or any(not names for names in self._open) or self._is_named_in_routes(file)

    def _is_named_in_routes(self, file):
        if file not in self._named_files:
            self._named_files[file] = self._names_the_module(file)
        return self._named_files[file]

    def _names_the_module(self, file):
        """A module that was read names this one in a list whose parts could not be followed: include("shop.urls") in a list that grows."""
        parts = file[:-3].split("/")
        word = parts[-2] if parts[-1] == "__init__" and len(parts) > 1 else parts[-1]
        for other in self._files_read:
            for node in all_nodes(self.model.tree(other)) if word in self.model.source(other) else ():
                if isinstance(node, ast.Constant):
                    if isinstance(node.value, str) and word in node.value and self.model.path_of(node.value) == file:
                        return True
                elif isinstance(node, ast.ImportFrom):
                    named = [self.model.imported(other, node.module or "", item.name, node.level) for item in node.names]
                    if any(item is not None and item.file == file for item in named):   # the module, or the list in it
                        return True
        return False

    def add(self, route):
        self._routes.append(route)

    def unknown(self, names, text=None):
        """text: regular expression of the address the unknown routes begin with, None when it is not known either."""
        self._open.append(names)
        self._open_texts.append(text)

    # ---------- addresses ----------
    def at_address(self, address):
        """(state, first Route) that answers an address of the project ("/shop/1/"); the slash Django adds at the end is tried too."""
        self.routes   # reads the files
        if self._addresses is None:
            self._addresses = [(route, compiled(route.text, route)) for route in self._routes if route.text is not None]
        path = address.lstrip("/")
        for tried in (path, path + "/") if not path.endswith("/") else (path,):
            for route, pattern in self._addresses:
                if pattern is not None and pattern.match(tried):
                    return HAS, route
        if self.second_table or any(pattern is None for _route, pattern in self._addresses):
            return OPEN, None
        if any(text is None or (compiled(text) or ANY).match(path) or compiled(text).match(path + "/") for text in self._open_texts):
            return OPEN, None
        return MISSING, None

    def may_be_at(self, address, value):
        """True when a route has the same plain parts as an address with computed ones: "/shop/{{ kind }}/" may be /shop/orders/."""
        wanted = value.sub("{}", address).strip("/").split("/")
        for route in self.routes:
            parts = (route.text or "").strip("^$/").split("/")
            if len(parts) == len(wanted) and all("{}" in mine or mine == part or not part.replace("-", "").replace("_", "").isalnum()
                                                 for mine, part in zip(wanted, parts)):
                return True
        return False

    def methods_of(self, route):
        """Lower case HTTP methods the view of a route answers; None when it takes any or they are not known."""
        if route.methods is not None or route.node is None:
            return route.methods
        if self._answers_itself(route):
            return None
        if self._methods is None:
            self._methods = {}
            for url in self.django.urls:
                self._methods.setdefault((url.file, url.line), []).append(url.methods)
        found = self._methods.get((route.file, route.line), [])
        return (found[0] or None) if len(found) == 1 else None

    def _answers_itself(self, route):
        """A class based view with post = get, a dispatch() of its own or a method that something sets: every method may be answered."""
        for node in ast.walk(route.view) if route.view is not None else ():
            if isinstance(node, ast.Attribute) and node.attr == "as_view" and dotted_text(node.value):
                definition = self.model.resolve(node.value, route.file)
                info = self.model.class_info(definition) if definition is not None and definition.file else None
                for item in info.mro if info is not None else ():
                    if not isinstance(item, ExternalClass) and ({"dispatch", "setup", "http_method_not_allowed"}.intersection(item.own_methods)
                                                                or HTTP_WORDS.intersection(item.own_attributes)):
                        return True
        return False

    # ---------- routers of Django REST framework ----------
    def router_entries(self, node, file):
        """[(basename, view, prefix, call)] a router got with register(); None when the router is not a plain one."""
        definition = self.model.resolve(node, file) if dotted_text(node) else None
        if definition is None or definition.kind != "constant" or not definition.file:
            return None
        key = (definition.file, definition.short_name)
        if key not in self._router_cache:
            self._router_cache[key] = self._read_router(definition)
        return self._router_cache[key]

    def _is_handed_on(self, definition):
        """register_viewsets(router): a function registers views on it that no register() here shows."""
        for file in self.model.files_with(definition.short_name):
            for node in all_nodes(self.model.tree(file)) if not is_test_path(file) and self.model.tree(file) is not None else ():
                if isinstance(node, ast.Call) and not (dotted_text(node.func) or "").rpartition(".")[2][:1].isupper() and any(   # NestedRouter(router, ...) only reads it
                        isinstance(item, ast.Name) and item.id == definition.short_name
                                                      for item in node.args + [keyword.value for keyword in node.keywords]):
                    target = self.model.resolve(next(item for item in node.args + [keyword.value for keyword in node.keywords]
                                                     if isinstance(item, ast.Name) and item.id == definition.short_name), file)
                    if target is not None and target.key == definition.key:
                        return True
        return False

    def _read_router(self, definition):
        made = self.model.type_of(getattr(definition.node, "value", None), definition.file) if definition.node is not None else None
        if made is None or made.kind != "instance":
            return None
        info = self.model.class_info(made.definition) if made.definition is not None else None
        if info is not None:
            if not self.model.is_subclass(info, "rest_framework.routers.BaseRouter") or info.unknown_base or {
                    "get_urls", "get_routes", "get_default_basename", "routes", "register"}.intersection(
                        name for item in info.mro if not isinstance(item, ExternalClass) for name in {**item.own_methods, **item.own_attributes}):
                return None
        elif made.name not in PLAIN_ROUTERS:
            return None
        if self._is_handed_on(definition):
            return None
        found = []
        for site in self.model.calls_named("register"):
            owner = site.node.func.value if isinstance(site.node.func, ast.Attribute) else None
            target = self.model.resolve(owner, site.file) if owner is not None and dotted_text(owner) else None
            if target is None or target.key != definition.key:
                continue
            if site.function is not None:
                return None
            call = site.node
            view = keyword_value(call, "viewset") or (call.args[1] if len(call.args) > 1 else None)
            label = keyword_value(call, "basename") or keyword_value(call, "base_name") or (call.args[2] if len(call.args) > 2 else None)
            found.append((label, view, keyword_value(call, "prefix") or (call.args[0] if call.args else None), call, site.file))
        for site in self.model.stores_of("registry"):
            return None if site else found
        if any(self.model.source(file).count(definition.short_name + ".registry") for file in self.model.files):
            return None
        return found


class Place:
    """Where in the tree of routes the reader is: file, namespaces, the text and the parameters of the routes above."""

    of_prefix = ()   # parameters a router's register() has in its prefix, for the routes read from it

    def __init__(self, table, file, names, text, required, optional, count, seen):
        self.table, self.model, self.file, self.names, self.text = table, table.model, file, names, text
        self.required, self.optional, self.count, self.seen = tuple(required), tuple(optional), count, seen
        self.depth = 0

    def below(self, text, names=None):
        required, optional, count = parameters_of_route(text[0], text[1])
        total = None if self.count is None or count is None else self.count + count
        address = joined(self.text, text[0], text[1])
        if address is None and self.text is not None:
            self.table.unknown([{""}], self.text)   # the names are known, the address of what is here is not
        place = Place(self.table, self.file, self.names if names is None else names, address,
                      self.required + required, self.optional + optional, total, self.seen)
        place.depth = self.depth
        return place

    def read(self, node):
        self.depth += 1
        if self.depth > 40:
            self.table.unknown(self.names, self.text)
        elif isinstance(node, (ast.List, ast.Tuple)):
            for item in node.elts:
                self.read(item.value if isinstance(item, ast.Starred) else item)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            self.read(node.left)
            self.read(node.right)
        elif isinstance(node, ast.IfExp):
            self.read(node.body)
            self.read(node.orelse)
        elif isinstance(node, ast.Attribute) and node.attr == "urls":
            self._read_urls_attribute(node)
        elif isinstance(node, (ast.Name, ast.Attribute)):
            self._read_name(node)
        elif isinstance(node, ast.Call):
            self._read_call(node)
        else:
            self.table.unknown(self.names, self.text)
        self.depth -= 1

    def _read_name(self, node):
        if isinstance(node, ast.Name) and node.id == "urlpatterns":
            return   # the list of this file itself: its parts are read one by one
        definition = self.model.resolve(node, self.file)
        if definition is not None and definition.kind == "constant" and definition.file:
            value = getattr(definition.node, "value", None)
            if definition.short_name == "urlpatterns" and definition.file != self.file:
                self.table._read_file(definition.file, self.names, self.text, self.required, self.optional, self.count, self.seen)
                return
            changed = definition.short_name in self.model.changed_names(definition.file)
            if value is not None and not changed:
                place = Place(self.table, definition.file, self.names, self.text, self.required, self.optional, self.count, self.seen)
                place.depth = self.depth
                place.read(value)
                return
        self.table.unknown(self.names, self.text)

    def _read_call(self, node):
        definition = self.model.resolve(node.func, self.file) if dotted_text(node.func) else None
        name = definition.name if definition is not None else ""
        if name in PATH_FUNCTIONS:
            self._read_path(node, PATH_FUNCTIONS[name] == "re_path")
        elif last_part(name) in NO_NAMES:
            return
        elif last_part(name) in KEEPS_LIST and definition.external:
            for argument in node.args:
                if not isinstance(argument, ast.Constant):
                    self.read(argument)
        else:
            self.table.unknown(self.names, self.text)

    def _route_text(self, node, regex):
        """(route as text, regex); a part that is computed becomes None."""
        if node is None:
            return None, regex
        if isinstance(node, ast.Call) and last_part(dotted_text(node.func) or "") in ("_", "gettext_lazy", "pgettext_lazy", "ugettext_lazy", "_lazy"):
            return None, regex   # another text for every language
        return self.table.django.constant(node, self.file) if not isinstance(node, ast.JoinedStr) else self._formatted(node), regex

    def _formatted(self, node):
        """rf"{BOOK_PATH}/edit$" with constants of the project."""
        parts = []
        for part in node.values:
            text = part.value if isinstance(part, ast.Constant) else self.table.django.constant(part.value, self.file)
            if text is None and not isinstance(part, ast.Constant):
                definition = self.model.resolve(part.value, self.file) if dotted_text(part.value) else None
                value = self.model.value_of(definition)
                text = self._formatted(value) if isinstance(value, ast.JoinedStr) else None
            if not isinstance(text, str):
                return None
            parts.append(text)
        return "".join(parts)

    def _read_path(self, node, regex):
        first = node.args[0] if node.args else keyword_value(node, "route") or keyword_value(node, "regex")
        text = self._route_text(first, regex)
        target = node.args[1] if len(node.args) > 1 else keyword_value(node, "view")
        if target is None:
            self.table.unknown(self.names, self.text)
            return
        called = self.model.resolve(target.func, self.file) if isinstance(target, ast.Call) and dotted_text(target.func) else None
        if called is not None and called.name in INCLUDE:
            self._read_include(target, text)
            return
        if isinstance(target, ast.Call) and GIVES_ROUTES.search(last_part(dotted_text(target.func) or "") or ""):   # path("sso/", client.get_urls())
            self.table.unknown(self.names, joined(self.text, *text))
            return
        if isinstance(target, ast.Attribute) and target.attr == "urls" or isinstance(target, (ast.List, ast.Tuple)):
            place = self.below(text)
            if isinstance(target, ast.Tuple) and len(target.elts) in (2, 3) and not isinstance(target.elts[0], ast.Call):
                place._read_triple(target)
            else:
                place.read(target)
            return
        label = keyword_value(node, "name") or (node.args[3] if len(node.args) > 3 else None)
        name = constant_value(label) if label is not None else None
        if label is not None and not isinstance(name, str):
            name = self.table.django.constant(label, self.file)
            if not isinstance(name, str):
                self.table.unknown(self.names, NOWHERE)   # only the name is not known
        given = keyword_value(node, "kwargs") or (node.args[2] if len(node.args) > 2 else None)
        extra = tuple(key.value for key in given.keys if isinstance(key, ast.Constant)) if isinstance(given, ast.Dict) else ()
        place = self.below(text)
        self.table.add(Route(name=name, names=self.names, required=place.required, optional=place.optional + extra, count=place.count,
                             view=target, file=self.file, line=node.lineno, node=node, text=place.text, regex=regex, own_text=text[0]))

    def _read_include(self, call, text):
        target = call.args[0] if call.args else keyword_value(call, "arg")
        space = keyword_value(call, "namespace") or (call.args[1] if len(call.args) > 1 else None)
        aliases = set()
        if space is not None:
            name = self.table.django.constant(space, self.file)
            if not isinstance(name, str):
                self.table.unknown(self.names, self.text)
                return
            aliases.add(name)
        if isinstance(target, ast.Tuple) and target.elts:
            app = self.table.django.constant(target.elts[1], self.file) if len(target.elts) > 1 else None
            if isinstance(app, str):
                aliases.add(app)
            self.below(text, self._inside(aliases)).read(target.elts[0])
            return
        module = self.table.django.constant(target, self.file) if target is not None else None
        path = None
        if isinstance(module, str):
            path = self.model.path_of(module)
        elif target is not None and dotted_text(target):
            definition = self.model.resolve(target, self.file)
            if definition is not None and definition.kind == "module":
                path, module = definition.file, definition.name
            elif (definition is None or definition.external or not definition.file) and not (isinstance(target, ast.Attribute)
                                                                                             and target.attr == "urls"):
                self.table.unknown(self._inside(aliases), joined(self.text, *text))
                return
            else:
                self.below(text, self._inside(aliases)).read(target)
                return
        if path is None:
            self._read_library(module, text, aliases)
            return
        app = self.model.global_name(path, "app_name")
        app = self.table.django.constant(getattr(app.node, "value", None), path) if app is not None and app.node is not None else None
        if isinstance(app, str):
            aliases.add(app)
        place = self.below(text)
        self.table._read_file(path, self._inside(aliases), place.text, place.required, place.optional, place.count, self.seen)

    def _inside(self, aliases):
        return self.names + [aliases] if aliases else self.names

    def _read_library(self, module, text, aliases):
        known, space = LIBRARY_ROUTES.get(module), None
        if known is None and module in LIBRARY_NAMESPACES:
            space, known = LIBRARY_NAMESPACES[module]
        if known is None:
            self.table.unknown(self._inside(aliases), joined(self.text, *text))
            return
        if space:
            aliases = aliases | {space}
        place = self.below(text)
        self.table.unknown([{""}], place.text)   # the names are known, the addresses are not
        for name, parameters in known.items():
            self.table.add(Route(name=name, names=self._inside(aliases), required=place.required + parameters, optional=place.optional,
                                 count=place.count, file=self.file, text=None))

    def _read_triple(self, node):
        """path("x/", ([...], "app", "namespace"))"""
        names = {constant_value(item) for item in node.elts[1:]} - {None}
        place = Place(self.table, self.file, self._inside(names), self.text, self.required, self.optional, self.count, self.seen)
        place.depth = self.depth
        place.read(node.elts[0])

    def _read_urls_attribute(self, node):
        """router.urls, admin.site.urls, a list named urls."""
        definition = self.model.resolve(node.value, self.file) if dotted_text(node.value) else None
        if definition is not None and definition.name == "django.contrib.admin.site":
            self._read_admin()
            return
        site = self.model.type_of(node.value, self.file)
        if site is not None and site.kind == "instance" and self.model.is_subclass(site, "django.contrib.admin.AdminSite"):
            self.table.unknown(self.names, self.text)
            return
        entries = self.table.router_entries(node.value, self.file)
        if entries is None:
            if definition is not None and definition.kind == "module":
                self._read_name(node)
            else:
                self.table.unknown(self.names, self.text)
            return
        self.table.add(self._made("api-root", (), node, self.file, None, None))
        for label, view, prefix, call, file in entries:
            text = self.table.django.constant(prefix, file) if prefix is not None else None
            self.table.unknown([{""}], joined(self.text, text, False) if isinstance(text, str) else self.text)
            if not isinstance(text, str):
                self.table.unknown(self.names, self.text)
                continue
            # register(r"books/(?P<book>\d+)/pages", Pages): every route of the viewset takes the parts of the prefix too
            self.of_prefix = tuple(parameters_of_route(text, "(" in text or "<" not in text)[0])
            self._read_registered(label, view, call, file)
            self.of_prefix = ()

    def _made(self, name, parameters, node, file, view, methods):
        return Route(name=name, names=self.names, required=self.required + self.of_prefix + tuple(parameters), optional=self.optional + ("format",),
                     count=self.count, view=view, file=file, line=node.lineno, node=node, text=None, methods=methods)

    def _read_registered(self, label, view, call, file):
        definition = self.model.resolve(view, file) if view is not None and dotted_text(view) else None
        info = self.model.class_info(definition) if definition is not None and definition.file else None
        base = self.table.django.constant(label, file) if label is not None else None
        if label is None and info is not None:
            attribute = info.attributes.get("queryset")
            rows = self.model.type_of(attribute.value, attribute.file) if attribute is not None and attribute.value is not None else None
            base = last_part(rows.params[0].name).lower() if rows is not None and rows.params and rows.params[0] is not None else None
        if not isinstance(base, str) or info is None or not self.table.model.is_subclass(info, "rest_framework.viewsets.ViewSetMixin"):
            self.table.unknown(self.names, self.text)
            return
        lookup = info.attributes.get("lookup_url_kwarg") or info.attributes.get("lookup_field")
        key = self.table.django.constant(lookup.value, lookup.file) if lookup is not None and lookup.value is not None else "pk"
        if not isinstance(key, str) or info.unknown_base:
            self.table.unknown(self.names, self.text)
            return
        if any(self._made_by_call(attribute) for attribute in info.attributes.values()):   # export = export_action()
            self.table.unknown(self.names, NOWHERE)
        members = {name for item in info.mro for name in (item.members if isinstance(item, ExternalClass) else item.own_methods)}
        lists = {MODEL_ACTIONS[name] for name in ("list", "create") if name in members}
        ones = {MODEL_ACTIONS[name] for name in ("retrieve", "update", "partial_update", "destroy") if name in members}
        if lists:
            self.table.add(self._made(base + "-list", (), call, file, view, sorted(lists)))
        if ones:
            self.table.add(self._made(base + "-detail", (key,), call, file, view, sorted(ones)))
        for name, method in info.methods.items():
            for item in method.node.decorator_list:
                if self.model.decorator_name(item, method.file) in ("rest_framework.decorators.action", "rest_framework.decorators.detail_route",
                                                                    "rest_framework.decorators.list_route") and isinstance(item, ast.Call):
                    self._read_action(base, key, name, item, method, call, file, view)

    def _made_by_call(self, attribute):
        call = attribute.value
        definition = self.model.resolve(call.func, attribute.file) if isinstance(call, ast.Call) and not attribute.in_init and dotted_text(call.func) else None
        return definition is not None and definition.kind == "function"

    def _read_action(self, base, key, name, decorator, method, call, file, view):
        kind = last_part(dotted_text(decorator.func) or "")
        detail = constant_value(keyword_value(decorator, "detail"), kind == "detail_route")
        url_name, path = keyword_value(decorator, "url_name"), keyword_value(decorator, "url_path")
        label = self.table.django.constant(url_name, method.file) if url_name is not None else None
        text = self.table.django.constant(path, method.file) if path is not None else ""
        if url_name is not None and not isinstance(label, str) or not isinstance(text, str):
            self.table.unknown(self.names, self.text)
            return
        if label is None:
            label = name.replace("_", "-") if kind == "action" or path is None else text
        more = parameters_of_route(text, "(" in text or "<" not in text)[0]
        self.table.add(self._made("{}-{}".format(base, label), ((key,) if detail else ()) + more, call, file, view, None))

    def _read_admin(self):
        """admin.site.urls: the names of the registered models."""
        names = self.names + [{"admin"}]
        for item in self.table.django.admin:
            row = self.table.django.model(item.model) if item.model else None
            if row is None:
                continue
            for action in ADMIN_ACTIONS:
                key = {"changelist": (), "add": ()}.get(action, ("object_id",))
                self.table.add(Route(name="{}_{}_{}".format(row.app_label, row.short_name.lower(), action), names=names, required=key, optional=(),
                                     count=0, file=item.file, line=item.line, text=None))
        for name in ADMIN_NAMES:
            self.table.add(Route(name=name, names=names, required=(), optional=("app_label", "content_type_id", "object_id"), count=0, text=None))
        self.table.unknown(names, self.text)   # the models of installed applications


ANY, NOWHERE = re.compile(""), "(?!)"
BESIDE_LIBRARY = re.compile(r"(^|/)(benchmarks?|examples?|demos?|demo_?project|example_?project|sandbox|playground|docs|bin)/")
SECOND_TABLE = re.compile(r"\.urlconf\s*=|(?<!ROOT)_URLCONF\s*=|\bset_urlconf\(")
GIVES_ROUTES = re.compile(r"url|include|patterns", re.I)
HTTP_WORDS = {"get", "post", "put", "patch", "delete", "http_method_names"}


def compiled(text, route=None):
    """The pattern of an address, None when it is not valid; a route that ends must cover the whole address."""
    try:
        return re.compile(text + ("$" if route is not None and not route.regex else ""))
    except re.error:
        return None


def same_path(aliases, names):
    return len(aliases) == len(names) and all(name in item for item, name in zip(aliases, names))


def route_label(route):
    return ":".join([sorted(item)[0] for item in route.names] + [route.name])


def pattern_of(node):
    """Regular expression of a computed name: f"{app}_list" -> \\w+_list."""
    if isinstance(node, ast.JoinedStr):
        return re.compile("".join(re.escape(str(part.value)) if isinstance(part, ast.Constant) else r"[\w.:-]*" for part in node.values) + "$")
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return re.compile(pattern_of(node.left).pattern.rstrip("$") + pattern_of(node.right).pattern)
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return re.compile(re.escape(node.value) + "$")
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) and isinstance(constant_value(node.left), str):
        return re.compile(re.sub(r"%\w|%\(\w+\)s", r"[\\w.:-]*", re.escape(node.left.value).replace(r"\%", "%").replace(r"\(", "(").replace(r"\)", ")")) + "$")
    return re.compile(r"[\w.:-]*$")


CONVERTED = {"int": "[0-9]+", "path": ".+", "slug": "[-a-zA-Z0-9_]+", "uuid": "[0-9a-f-]{36}"}
CONVERTER = re.compile(r"<(?:[^>:]+:)?([^>]+)>")


def parameters_of_route(text, regex):
    """(required names, optional names, number of unnamed groups) of the route as written; the number is None when it is not known. reverse() wants a value
    for an unnamed group beside a named one too, though the view does not get it: only values without names can give it."""
    if text is None:
        return (), (), None
    if not regex:
        return tuple(CONVERTER.findall(text)), (), 0
    required, optional, unnamed = [], [], 0
    stack, index, inside = [], 0, False   # an entry per open group: [name or "" or None, names inside]
    groups = []
    while index < len(text):
        char = text[index]
        if char == "\\":
            index += 2
            continue
        if inside:
            inside = char != "]" or text[index - 1] == "["
        elif char == "[":
            inside = True
        elif char == "(":
            named = re.match(r"\(\?P<(\w+)>", text[index:])
            stack.append([named.group(1) if named else None if text.startswith("(?", index) else "", len(groups)])
            groups.append(None)
        elif char == ")" and stack:
            name, start = stack.pop()
            groups[start] = (name, text[index + 1:index + 2] in ("?", "*") or text[index + 1:index + 3] == "{0", start, len(groups))
        index += 1
    spans = [group for group in groups if group is not None]
    for name, loose, start, _end in spans:
        if any(other[0] is not None and other[2] < start < other[3] for other in spans):
            continue   # reverse() fills the outer group only
        around = loose or any(other[1] and other[2] < start < other[3] for other in spans)
        if name:
            (optional if around else required).append(name)
        elif name == "" and around:
            optional.append("_{}".format(start))    # as Django names it, no call can
        elif name == "":
            unnamed += 1
    is_known = any(name for name, *_ in spans) or not any(name == "" and loose for name, loose, *_ in spans)
    return tuple(required), tuple(optional) if is_known else (), unnamed if is_known else None


def joined(before, text, regex):
    """Regular expression of the address: what is above, then this route."""
    if before is None or text is None:
        return None
    text = re.sub(r"^\(\?[a-zA-Z]+\)", "", text) if regex else text
    if regex:
        return before + (text[1:] if text.startswith("^") else ".*" + text)
    return before + "".join(CONVERTED.get(part[1:].split(":")[0], "[^/]+") if part.startswith("<") else re.escape(part)
                            for part in re.split(r"(<[^>]*>)", text))


__all__ = ["HTTP_METHODS", "Found", "Route", "RouteTable", "pattern_of", "route_label"]
