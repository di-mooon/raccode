"""Does the place of a name ever run? A misspelled field of a serializer nobody uses, or a dead link of a page no view shows, breaks nothing.

    in_use = InUse(model)
    in_use.has_user(file, line)        the class or function around the line has a user in the project; True when there is none around it
    in_use.is_shown(template)          some code that has a user, or a page that is shown, names the template"""
import ast
import posixpath
import re

from raccode.model.base import all_nodes, FUNCTION_NODES, ExternalClass, is_test_path
from raccode.model.index import run_git
from raccode.model.reach import HARMLESS_DECORATORS, is_named, named_by_text, named_nodes, references

ADMIN = "django.contrib.admin.options.BaseModelAdmin"
STEPS = 3   # a serializer in a serializer in a view that has no route
# pages a library or Django itself asks for by their names
LIBRARY_PAGES = re.compile(r"^(admin|registration(?=/(?:registration_|activat|resend_activation|reset_))|account(?=/(?:login|logout|signup|email|password|reauthenticate|verif|account_inactive|base|confirm|request_|messages|snippets|phone|user_|manage|code))|socialaccount|allauth|mfa|usersessions|rest_framework|django|debug_toolbar|flatpages|wagtail\w*|oauth2_provider|"
                           r"two_factor|jazzmin|unfold|crispy\w*|bootstrap\d*|tailwind|django_\w+|cotton|widgets?|forms?)/|(^|/)(\d{3}|base_site)\.\w+$")
# registration/<page>: which words of the project mean that the view of Django with this page has a route
AUTH_PAGE = re.compile(r"^registration/(login|logged_out|password_change_(?:form|done)|password_reset_(?:form|done|email|subject|confirm|complete))\.\w+$")
AUTH_WORDS = {"login": ("LoginView",), "logged_out": ("LogoutView", "admin.site"), "password_change": ("PasswordChangeView", "PasswordChangeDoneView", "admin.site"),
              "password_reset": ("PasswordResetView", "PasswordResetDoneView", "PasswordResetConfirmView", "PasswordResetCompleteView", "PasswordResetForm", "rest_auth", "djoser")}
COMPONENTS = re.compile(r"(^|/)components?/")   # shown by its name alone, where a library for it is installed
COMPONENT_LIBRARY = {"django_components", "slippers", "django_cotton", "django_viewcomponent", "template_partials", "jinjax", "viewcomponent", "django_web_components"}
DESCRIBES = re.compile(r"(^|\.)(extend_schema\w*|swagger_auto_schema|OpenApi\w+|inline_serializer)$")
ADMIN_OF_MODEL = re.compile(r"^admin/(\w+)/(\w+)/\w+\.html$")
NAMED_BY_MODEL = re.compile(r"(?:^|/)(\w+?)_(form|list|detail|confirm_delete|archive\w*)\.\w+$")   # generic views put the name of the page together
MADE_NAME = r"""[\"'][^\"' ]*(/[\"']|[{%][^\"']*\.(html|htm|txt|jinja2?|j2)[\"'])"""
ADDRESS = re.compile(r"\b(?:re_)?path\(|\burl\(|\bregister\(|\binclude\(|\breverse|\bredirect\(|\b(?:client|requests)\.|http|startswith\(")   # a folder of an address, not of a page
FOUND_BY_NAME = re.compile(r"_?_|(?:get|clean|validate|filter|prepare|resolve|on|handle|visit|do|render|dehydrate|perform|test|save|has|process)(?:_|$)|"
                           r"(?:post|put|patch|delete|head|options|trace|list|create|update|partial_update|destroy|retrieve|dispatch)$")   # hooks a framework puts together
GENERIC_VIEW = re.compile(r"\b(Create|Update|Form|List|Detail|Delete|Filter|Template|Redirect)View\b")
SHOWN_BY = {"form": {"Create", "Update", "Form"}, "list": {"List"}, "detail": {"Detail"}, "confirm": {"Delete"}}
ROWS_OF_VIEW = re.compile(r"\b(?:model|queryset)\s*=\s*\(?\s*(?:[a-z_]\w*\.)*([A-Z]\w*)\b|\breturn \(?\s*(?:[a-z_]\w*\.)*([A-Z]\w*)\.\w+")
PAGE_ENDING = re.compile(r"\btemplate_name_suffix\s*=\s*[\"'](\w+)[\"']")
TEMPLATE_PLACE = re.compile(r"(?:^|/)(?:templates|jinja2)/(.+)$")
HIDDEN_FOLDER = re.compile(r"(?:^|/)\.[A-Za-z]")   # .github/, .vscode/: tools and their examples, no application imports from there
RELATIVE = re.compile(r"[\"'](\.\.?/[^\"']*\.\w+)[\"']")   # {% extends "./base.html" %}
JOINED = re.compile(r"[\"']([^\"']*/)[\"']\s*(?:\|\s*add\b|~)|(?:\|\s*add:|~)\s*[\"']([^\"']*\.(?:html?|txt|jinja2?|j2|xml))[\"']")   # {% include "shop/"|add:part %}, {% include kind|add:"/old.html" %}
PAGES = ("*.html", "*.jinja", "*.jinja2", "*.j2", "*.txt", "*.xml", "*.htm")


class InUse:
    def __init__(self, model, is_unread_urls=lambda file: False):
        """is_unread_urls: a urls module that no other one includes, its views have no route."""
        self.is_unread_urls = is_unread_urls
        self._template_files, self._folders, self._beside, self._told, self._asked_modules, self._ended = None, {}, None, {}, {}, {}
        self.model, self._pages, self._rows, self._computed, self._settings_words, self._endings = model, {}, None, None, None, None

    # ---------- classes and functions ----------
    def has_user(self, file, line):
        if not self.model.django.urls:   # a library: its users are elsewhere
            return True
        if file[:-3] + "/__init__.py" in self.model.files:   # shop/views.py beside shop/views/: Python imports the folder
            return False
        if HIDDEN_FOLDER.search(file) or self._is_after_end(file, line):
            return False
        tree = self.model.tree(file)
        around = next((node for node in tree.body if isinstance(node, FUNCTION_NODES + (ast.ClassDef,)) and first(node) <= line <= node.end_lineno), None) \
            if tree is not None else None
        if isinstance(around, ast.ClassDef) and self._is_unused_method(around, line, file):
            return False
        return around is None or self._is_used(around, file, STEPS)

    def _is_after_end(self, file, line):
        """The line stands after a return or a raise of its own block: it never runs."""
        if file not in self._ended:
            tree, rows = self.model.tree(file), []
            for node in ast.walk(tree) if tree is not None else ():
                for block in (getattr(node, "body", None), getattr(node, "orelse", None), getattr(node, "finalbody", None)):
                    end = next((place for place, item in enumerate(block) if isinstance(item, (ast.Return, ast.Raise, ast.Continue, ast.Break))), None) if isinstance(block, list) else None
                    if end is not None and end + 1 < len(block):
                        rows.append((block[end + 1].lineno, block[-1].end_lineno))
            self._ended[file] = rows
        return any(begin <= line <= end for begin, end in self._ended[file])

    def _is_address_unasked(self, info, file):
        """get_absolute_url() of a model, and nothing asks for it: no call, no page, no redirect(row), no view with a form of the model, no admin page with "view on site"."""
        if not any(isinstance(item, ExternalClass) and item.name.startswith("django.db.models.") for item in info.mro) or info.unknown_base or self.model.subclasses(info):
            return False
        listed = run_git(self.model.root, ["grep", "--untracked", "-n", "-I", "-E", r"absolute_url|\bSitemap\b|\bFeed\b|\b(redirect|resolve_url)\([[:space:]]*([a-z_.]+[[:space:]]*[,)]|$)", "--", "*.py", *PAGES]) or ""
        for path, line, text in (row.split(":", 2) for row in listed.splitlines() if row.count(":") > 1):
            if is_test_path(path) or path.endswith(".py") and re.match(r"\s*(?:async )?def get_absolute_url\b|\s*#", text):
                continue
            tree = self.model.tree(path) if path.endswith(".py") else None
            asked = [node.value for node in ast.walk(tree) if isinstance(node, ast.Attribute) and node.attr == "get_absolute_url" and node.lineno == int(line)] if tree is not None else ()
            rows = [self.model.type_of(value, path) for value in asked]
            if not rows or any(found is None or self.model.django.model(found) is None or self.model.django.model(found).name.rpartition(".")[2] == info.name.rpartition(".")[2] for found in rows):
                return False
        short = info.name.rpartition(".")[2]
        for path in self.model.files_with(short):
            if path == file or is_test_path(path):
                continue
            text = self.model.source(path)
            if re.search(r"\b(?:Create|Update|Form)View\b|\bModelView\b", text) or re.search(r"admin", text) and "view_on_site = False" not in text:
                return False
        return True

    def _is_unused_method(self, node, line, file):
        """A method of the class whose name stands nowhere else in the project, and no base class has it."""
        method = next((item for item in node.body if isinstance(item, FUNCTION_NODES) and first(item) <= line <= item.end_lineno), None)
        if method is None or method.decorator_list:
            return False
        info = self.model.class_info(node, file)
        if method.name == "get_success_url" and info is not None and not info.unknown_base:   # only a view with a form or one that deletes asks for it
            family = [info, *self.model.subclasses(info)]   # a mixin: the views made of it
            asks = re.compile(r"(?:\.|[\"'])get_success_url\b")
            return not any(item.unknown_base for item in family) \
                and not any(method.name in item.members if isinstance(item, ExternalClass) else self._asks_address(item.node, asks) for view in family for item in view.mro if isinstance(item, ExternalClass) or getattr(item, "node", None) is not None) \
                and not any(asks.search(self.model.source(path)) for path in self.model.files_with(method.name) if path != file) \
                and not run_git(self.model.root, ["grep", "--untracked", "-l", "-I", "-w", "-F", "-e", method.name, "--", *PAGES])
        if method.name == "get_absolute_url" and info is not None and self._is_address_unasked(info, file):
            return True
        if FOUND_BY_NAME.match(method.name):
            return False
        if info is None or info.unknown_base or any(method.name in item.members for item in info.mro if isinstance(item, ExternalClass)):
            return False
        listed = run_git(self.model.root, ["grep", "--untracked", "-o", "-h", "-I", "-w", "-F", "-e", method.name]) or ""
        return len(listed.splitlines()) == 1

    @staticmethod
    def _asks_address(node, asks):
        """Some method of the class calls it; its own super().get_success_url() is no call from outside."""
        return any(asks.search(re.sub(r"super\([^)]*\)\.get_success_url", "", ast.unparse(item)) if getattr(item, "name", "") == "get_success_url" else ast.unparse(item)) for item in node.body)

    def _is_used(self, node, file, steps):
        """node: a class or a function of a module. A user that has no user of its own does not count."""
        if isinstance(node, ast.ClassDef):
            info = self.model.class_info(node, file)
            if info is None or self.model.is_subclass(info, ADMIN) or info.unknown_base:
                return True
            if not is_named(self.model, info):
                return False
            if steps == 0 or any(not (name or "").startswith("django.utils.decorators.method_decorator") for name in info.decorators) or named_by_text(self.model, info.name):
                return True
            places = references(self.model, info)
            if not places and info.decorators:   # method_decorator(login_required, name="dispatch") uses nothing, it only keeps is_named() from asking
                return bool(self.model.subclasses(info)) or any(self._says(path, node.name, node) for path in self.model.files_with(node.name) if not is_test_path(path))
        else:
            info = self.model.function_info(node, file)
            if info is None or any(name is None or not name.startswith(HARMLESS_DECORATORS) and not self._only_wraps(name) for name in info.decorators) or named_by_text(self.model, info.dotted):
                return True
            places = [(path, found, ()) for path in self.model.files_with(node.name) if not is_test_path(path) and self.model.tree(path) is not None
                      for found in named_nodes(self.model, path).get(node.name, ()) if not self._is_another(found, path, info)]
            if not places:   # a text in the settings, getattr(views, "order_page"); a comment and the name of a page are no use
                return any(self._says(path, node.name, node if path == file else None) for path in self.model.files_with(node.name) if not is_test_path(path))
        for path, found, parents in places:
            if self._is_after_end(path, found.lineno):
                continue
            if any(isinstance(item, ast.Call) and DESCRIBES.search(ast.unparse(item.func)) for item in parents):   # only the description of the API
                continue
            holder = next((item for item in self.model.tree(path).body if isinstance(item, FUNCTION_NODES + (ast.ClassDef,))
                           and first(item) <= found.lineno <= item.end_lineno), None)
            if holder is None:
                if self._is_kept_unused(path, found) or self.is_unread_urls(path):
                    continue
                return True
            if holder.name == node.name and path == file:   # inside itself
                continue
            if steps == 0 or self._is_used(holder, path, steps - 1):
                return True
        return not places

    def _is_another(self, found, path, info):
        """views.story of the module shop.views, asked for the story of explore.views; the same after from shop.views import story."""
        taken = [node for node in all_nodes(self.model.tree(path)) if isinstance(node, ast.ImportFrom) and any((alias.asname or alias.name) == getattr(found, "id", None) for alias in node.names)
                 or isinstance(node, FUNCTION_NODES) and node.name == getattr(found, "id", None)]
        if len(taken) > 1:   # if settings.NEW: from shop.one import story, else: from shop.two import story
            return False
        definition = self.model.resolve(found, path)
        return definition is not None and definition.kind == "function" and definition.name != info.dotted

    def _only_wraps(self, name):
        """@login_in of the project: it calls the function it is given and hands it to nobody, so it registers no view."""
        module, _, short = name.rpartition(".")
        for file in self.model.files_with(short):
            tree = self.model.tree(file)
            node = next((item for item in tree.body if isinstance(item, ast.FunctionDef) and item.name == short), None) if tree is not None else None
            if node is None or not module or not ("." + file[:-3].replace("/", ".")).endswith("." + module):
                continue
            called = {item.func.id for item in ast.walk(node) if isinstance(item, ast.Call) and isinstance(item.func, ast.Name)}
            views = called & {part.arg for item in ast.walk(node) if isinstance(item, FUNCTION_NODES) for part in item.args.args}
            fine = {id(item.func) for item in ast.walk(node) if isinstance(item, ast.Call)}
            fine |= {id(part) for item in ast.walk(node) if isinstance(item, ast.Call) and re.search(r"(?:^|\.)(?:wraps|update_wrapper|available_attrs)$", ast.unparse(item.func)) for part in item.args}
            inner = {item.name for item in ast.walk(node) if isinstance(item, FUNCTION_NODES) and item is not node}
            returned = {id(item.value) for item in ast.walk(node) if isinstance(item, ast.Return)}   # the function around the view goes back and nowhere else
            return bool(views) and all(id(item) in fine or item.id in inner and id(item) in returned for item in ast.walk(node) if isinstance(item, ast.Name) and item.id in views | inner)
        return False

    def _says(self, path, name, own=None):
        """The file takes the name over under another one, has it as a text or a part of a list in a text, or cannot be read. Under its own name it only hands it on:
        from .orders import order_page  # noqa: F401. own: the function itself, redirect("order_page") in it is a name of a route"""
        tree = self.model.tree(path)
        whole = re.compile(r"(?:[\w.]*[.:])?" + re.escape(name) + r"(?:\(\))?$")
        inside = {id(node) for node in ast.walk(own)} if own is not None else ()
        return tree is None or any(isinstance(node, ast.ImportFrom) and any(alias.name == name and (alias.asname not in (None, name) or self._is_asked_by_names(path)) for alias in node.names)
                                   or isinstance(node, ast.Constant) and isinstance(node.value, str) and name in node.value and id(node) not in inside and any(map(whole.match, re.split(r"[,;\s]+", node.value)))
                                   for node in ast.walk(tree))

    def _is_asked_by_names(self, path):
        """getattr(pages, kind + "_page"), vars(pages), inspect.getmembers(pages): any function the module has may be asked for."""
        short = path[:-3].removesuffix("/__init__").rpartition("/")[2]
        if re.search(r"\b(?:globals|vars|locals)\(\)", self.model.source(path)):
            return True
        if short not in self._asked_modules:
            asks = re.compile(r"\b(?:getmembers|vars|dir)\(\s*(?:\w+\.)*{0}\s*[,)]|\bgetattr\(\s*(?:\w+\.)*{0}\s*,(?!\s*[\"']\w+[\"']\s*[,)])".format(re.escape(short)))
            taken = re.compile(r"\bimport\b[^\n]*(?:\([^)]*)?\b" + re.escape(short) + r"\b")   # the module, not a row called the same
            made = re.compile(r"\b{0}\.__dict__|\b{0}\s+as\s+\w+(?=[\s\S]*\b(?:getattr|vars|getmembers)\()|\b(?:import_\w+|locate)\([^)]*[\"'./]{0}[\"'.]".format(re.escape(short)))
            self._asked_modules[short] = any(made.search(self.model.source(file)) or asks.search(self.model.source(file)) and taken.search(self.model.source(file)) for file in self.model.files_with(short) if not is_test_path(file))
        return self._asked_modules[short]

    def _is_kept_unused(self, file, found):
        """order_view = OrderView.as_view() in a module, and nobody asks for order_view."""
        statement = next((item for item in self.model.tree(file).body if item.lineno <= found.lineno <= item.end_lineno), None)
        if not isinstance(statement, ast.Assign) or len(statement.targets) != 1 or not isinstance(statement.targets[0], ast.Name) \
                or not (isinstance(statement.value, ast.Call) and isinstance(statement.value.func, ast.Attribute) and statement.value.func.attr == "as_view"):
            return False
        name = statement.targets[0].id
        if name.startswith("__") or name.isupper() or named_by_text(self.model, name):
            return False
        return not any(self._reads(path, name) for path in self.model.files_with(name) if not is_test_path(path) and self.model.tree(path) is not None)

    def _reads(self, path, name):
        """The code reads the name, takes it over under another one, or asks for it by a text: getattr(views, "order_view")."""
        return bool(named_nodes(self.model, path).get(name)) or any(
            isinstance(node, ast.ImportFrom) and any(alias.name == name and alias.asname not in (None, name) for alias in node.names) or isinstance(node, ast.Constant) and node.value == name
            for node in all_nodes(self.model.tree(path)))

    # ---------- pages ----------
    def is_shown(self, template):
        """A page that no view, tag, setting or other page names is never shown. Not asked where the name may be put together."""
        place = TEMPLATE_PLACE.search(template)
        if place is None:
            return True
        if HIDDEN_FOLDER.search(template):
            return False
        return not self._is_of_left_out_application(template[:place.start()]) and self._is_shown(place.group(1), STEPS)

    def _is_of_left_out_application(self, folder):
        """toys/templates/... with toys/views.py, and no settings file has the word toys: Django does not look into the folder."""
        files, name = self.model.files, folder.rsplit("/", 1)[-1]
        django = self.model.django
        if not name or not any(folder + end in files for end in ("/views.py", "/models.py", "/apps.py")) or django.settings_elsewhere or django.setting_unknown("INSTALLED_APPS"):
            return False
        if any(file.startswith(folder + "/") for file in django.settings_files):
            return False
        return name not in self._words_of_settings()

    def _words_of_settings(self):
        if self._settings_words is None:
            django = self.model.django
            self._settings_words = {word for file in django.settings_files if self.model.tree(file) is not None for node in all_nodes(self.model.tree(file))
                                    if isinstance(node, ast.Constant) and isinstance(node.value, str) for word in re.split(r"[./]", node.value)}
        return self._settings_words

    def is_named_otherwise(self, name):
        """A library, the model of a generic view or code that puts the name together may show the page."""
        return bool(LIBRARY_PAGES.search(name) or COMPONENTS.search(name)) or self._is_taken_beside(name) or self._is_of_auth(name) or self._is_named_by_model(name) or self._is_put_together(name)

    def _is_taken_beside(self, name):
        """{% extends "./base.html" %}, {% include "shop/"|add:part %} in some page: the name of this one does not stand there."""
        if self._beside is None:
            pages, starts, ends = set(), set(), set()
            for row in (run_git(self.model.root, ["grep", "--untracked", "-I", "-E", r"[\"']\.\.?/|\|[[:space:]]*add:|~", "--", *PAGES]) or "").splitlines():
                file, _, text = row.partition(":")
                place = TEMPLATE_PLACE.search(file)
                for start, end in JOINED.findall(text):
                    (starts if start else ends).add(start or end)
                if place is not None:
                    pages.update(posixpath.normpath(posixpath.join(posixpath.dirname(place.group(1)), found)) for found in RELATIVE.findall(text))
            self._beside = pages, tuple(starts), tuple(ends)
        return name in self._beside[0] or name.startswith(self._beside[1]) or name.endswith(self._beside[2])

    def places_of(self, name):
        """[(file, line)] where code or a page has the name."""
        return self._places(name)

    def files_of(self, name):
        """The files of the page, one for each folder of templates that has it."""
        if self._template_files is None:
            self._template_files = {}
            listed = run_git(self.model.root, ["ls-files", "--cached", "--others", "--exclude-standard", "--", *PAGES]) or ""
            for file in dict.fromkeys(listed.splitlines()):
                place = TEMPLATE_PLACE.search(file)
                if place is not None:
                    self._template_files.setdefault(place.group(1), []).append(file)
        return self._template_files.get(name, [])

    def _is_shown(self, name, steps):
        if name not in self._pages:
            self._pages[name] = True   # a page that includes itself
            self._pages[name] = self._find_shower(name, steps)
        return self._pages[name]

    def _find_shower(self, name, steps):
        if self._is_of_removed_model(name) or name.startswith("rest_framework/docs/") and not any("include_docs_urls(" in self.model.source(file) or "get_docs_view(" in self.model.source(file)
                                                                                                 for word in ("include_docs_urls", "get_docs_view") for file in self.model.files_with(word)):
            return False
        if LIBRARY_PAGES.search(name) or self._is_taken_beside(name) or self._is_of_auth(name) or COMPONENTS.search(name) and (COMPONENT_LIBRARY & self._words_of_settings() or self.model.django.settings_elsewhere) or self._is_named_by_model(name) or self._is_put_together(name):
            return True
        for file, line in self._places(name):
            if is_test_path(file):
                continue
            if file.endswith(".py"):
                if self.has_user(file, line):
                    return True
                continue
            inner = TEMPLATE_PLACE.search(file)
            if inner is None or steps == 0 or inner.group(1) != name and self._is_shown(inner.group(1), steps - 1):
                return True
        return False

    def _is_of_auth(self, name):
        """registration/login.html with a LoginView in the project. With LOGOUT_REDIRECT_URL the page after a logout is never shown."""
        found = AUTH_PAGE.match(name)
        if found is None:
            return False
        page = next(part for part in AUTH_WORDS if found.group(1).startswith(part))
        if page == "logged_out" and any(not isinstance(item.node, ast.Constant) or item.node.value for item in self.model.django.setting("LOGOUT_REDIRECT_URL")):
            return False
        words = re.compile("|".join([*map(re.escape, AUTH_WORDS[page]), r"contrib\.auth\.urls|contrib\.auth\s+import[^\n]*(?:\([^)]*)?\burls\b|\bregistration\.(?:backends|\w*urls)\b|views\." + page + r"\w*\b",
                                     *([r"\bAdminSite\b|contrib\.admin\s+import[^\n]*\bsite\b"] if "admin.site" in AUTH_WORDS[page] else [])]))
        return any(words.search(self.model.source(file)) for file in self.model.files if not is_test_path(file))

    def _is_of_removed_model(self, name):
        """admin/shop/order/change_list.html, and the application shop of the project has no model Order any more."""
        found = ADMIN_OF_MODEL.match(name)
        if found is None:
            return False
        application, row = found.groups()
        folders = [file for file in self.model.files if file.endswith(("/" + application + "/models.py", "/" + application + "/models/__init__.py")) or file == application + "/models.py"]
        return bool(folders) and not any(info.name.rpartition(".")[2].lower() == row.lower() for info in self.model.django.by_key.values())

    def _is_named_by_model(self, name):
        """UpdateView with model = User shows users/user_form.html, when the view itself has a route."""
        if self._endings is None:
            self._endings = tuple(ending for file in self.model.files_with("template_name_suffix") for ending in PAGE_ENDING.findall(self.model.source(file)))
        if name.rpartition(".")[0].endswith(self._endings):   # template_name_suffix = "_update_form"
            return True
        found = NAMED_BY_MODEL.search(name)
        if found is not None and self._rows is None:
            self._rows = {}
            for file, text in ((file, self.model.source(file)) for file in self.model.files):
                if is_test_path(file):
                    continue
                for match in ROWS_OF_VIEW.finditer(text):
                    self._rows.setdefault((match.group(1) or match.group(2)).lower(), []).append((file, text.count("\n", 0, match.start()) + 1))
        return found is not None and any(self._shows(file, line, found.group(2)) and self.has_user(file, line) for file, line in self._rows.get(found.group(1).lower(), ()))

    def _shows(self, file, line, kind):
        """The class around the line is a view of that kind; a base of the project may be any."""
        tree = self.model.tree(file)   # the class around the line
        around = next((node for node in ast.walk(tree) if isinstance(node, ast.ClassDef) and node.lineno <= line <= node.end_lineno), None) if tree is not None else None   # the outer one comes first
        if around is not None and any(isinstance(item, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "template_name" for target in item.targets) for item in around.body):
            return False   # it names its page itself
        if around is None and tree is not None and not any("as_view" in ast.unparse(item) for item in tree.body if item.lineno <= line <= item.end_lineno):   # a function that returns rows
            return False
        if around is not None and any(isinstance(item, ast.ClassDef) and item.lineno <= line <= item.end_lineno for item in around.body):   # class Meta of a form
            return False
        info = self.model.class_info(around, file) if around is not None else None
        if info is not None and not info.unknown_base and not any("View" in item.name for item in info.mro if isinstance(item, ExternalClass)):   # a form, a serializer
            return False
        if around is not None and any("APIView" in ast.unparse(item) or "ViewSet" in ast.unparse(item) for item in around.bases):   # shows no page
            return False
        kinds = {word for item in around.bases for word in GENERIC_VIEW.findall(ast.unparse(item))} if around is not None else set()
        return not kinds or bool(kinds & SHOWN_BY.get(kind.split("_")[0], kinds))

    def _places(self, name):
        """[(file, line)] where the name stands."""
        listed = run_git(self.model.root, ["grep", "--untracked", "-n", "-I", "-F", "-e", name, "--", "*.py", *PAGES]) or ""
        rows = [row.split(":", 2) for row in listed.splitlines()]
        whole = re.compile(r"(?:(?<![\w/-])|(?<=[\"']/)|(?<=\./)|(?<=templates/)|(?<=jinja2/))" + re.escape(name))   # not shop/list.html in "workshop/list.html"
        return [(row[0], int(row[1])) for row in rows if len(row) == 3 and row[1].isdigit() and whole.search(row[2]) and (not row[0].endswith(".py") or self._is_value(name, row))]

    def _is_value(self, name, row):
        """A text the code uses, not a comment and not a docstring."""
        if row[0] not in self._told:
            tree = self.model.tree(row[0])
            told = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr)} if tree is not None else ()
            self._told[row[0]] = None if tree is None else [(node.lineno, node.end_lineno, node.value) for node in ast.walk(tree)
                                                            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in told and "." in node.value]
        texts = self._told[row[0]]
        return texts is None or any(begin <= int(row[1]) <= end and name in text for begin, end, text in texts)

    def _is_put_together(self, name):
        """render(request, f"shop/{kind}.html"), "shop/" + kind: a text of the code with the folder of the page and no name after it."""
        if self._computed is None:
            listed = run_git(self.model.root, ["grep", "--untracked", "-h", "-I", "-E", MADE_NAME, "--", "*.py"]) or ""
            self._computed = {match.group().strip("\"'") for row in listed.splitlines() if not ADDRESS.search(row) for match in re.finditer(MADE_NAME, row)
                              if not match.group(1).startswith("/") or re.search(r"templ|render|html|page", row, re.I)}
        folder = name.rsplit("/", 1)[0] + "/" if "/" in name else ""
        for text in self._computed:
            if text.endswith("/"):
                if folder and text == folder:
                    return True
            else:
                parts = [re.escape(part) for part in re.split(r"\{[^}]*\}?|%\(\w+\)s|%s", text)]
                if re.fullmatch(r"[\w.-]*".join(parts), name) or re.fullmatch(r"[\w./-]*".join(parts), name) and (self._has_text_of_folder(name) or self._is_from_address(text)):
                    return True
        return False

    def _is_from_address(self, text):
        """f"{page}.html" and path("<path:page>", ...)"""
        words = re.findall(r"\{(\w+)\}", text)
        return any("<path:%s>" % word in self.model.source(file) for word in words for file in self.model.files_with(word) if not is_test_path(file))

    def _has_text_of_folder(self, name):
        """f"{page}.html" is shop/orders/list.html only when a text of the code brings the folder: "shop/orders", "shop/orders/list"."""
        folder, _, page = name.rpartition("/")
        if name not in self._folders:
            text = re.compile(r"[\"'](?:[^\"']*/)?" + re.escape(folder) + r"/?(?:" + re.escape(page.rpartition(".")[0]) + r")?[\"']")
            steps = folder.split("/")
            joined = re.compile(r"join\([^)]*" + r"[^)]*".join(r"[\"']%s[\"']" % re.escape(step) for step in steps))   # os.path.join("shop", "parts")
            begun = re.compile("|".join(r"[\"']%s/(?:[\"']\s*\+|\{)" % re.escape("/".join(steps[:count])) for count in range(1, len(steps) + 1)))   # "shop/" + kind
            self._folders[name] = any(text.search(self.model.source(file)) or joined.search(self.model.source(file)) for file in self.model.files_with(steps[-1]) if not is_test_path(file)) \
                or any(begun.search(self.model.source(file)) for file in self.model.files_with(steps[0]) if not is_test_path(file))
        return self._folders[name]


def first(node):
    return min([node.lineno] + [item.lineno for item in node.decorator_list])
