"""Names, parameters and methods of links, redirects and reverse() against the routes the project registers."""
import ast
import re

from raccode.model.base import all_nodes, constant_value, dotted_text, is_test_path, keyword_value, last_part, parameters_of
from raccode.model.index import run_git
from raccode.names.closed import HAS, MISSING, Answer
from raccode.names.dead_branch import DeadBranches
from raccode.names.queries import Hit, argument_of
from raccode.names.route_table import RouteTable, route_label
from raccode.names.texts import covers_lines

REVERSE_TAKES = {"viewname", "urlconf", "args", "kwargs", "current_app", "query", "fragment"}
REVERSE = {"django.urls.reverse", "django.urls.reverse_lazy", "django.core.urlresolvers.reverse", "django.core.urlresolvers.reverse_lazy",
           "rest_framework.reverse.reverse", "rest_framework.reverse.reverse_lazy", "django.urls.base.reverse", "django.urls.base.reverse_lazy"}
REDIRECT = {"django.shortcuts.redirect", "django.shortcuts.resolve_url"}
VIEW_NAME_FIELDS = {"HyperlinkedIdentityField", "HyperlinkedRelatedField"}
# who reads LOGIN_URL and its sisters: code that asks a visitor to log in, views of Django, applications that log in
READS_LOGIN = re.compile(r"login_required|LoginRequired|permission_required|PermissionRequired|user_passes_test|UserPassesTest|AccessMixin|redirect_to_login|\b(?:LOGIN_URL|LOGIN_REDIRECT_URL|LOGOUT_REDIRECT_URL)\b|"
                         r"auth\.(?:urls|views)|contrib\.auth import[^\n]*(?:\([^)]*)?\bviews\b|rest_framework\.urls|"
                         r"(?:^[ \t]*(?:from|import)[ \t]+|[\"']|\bimport[ \t]*\((?:[^)]*\W)?)[\w.]*(?:allauth|oauth|oidc|saml|social|flatpages|two_factor|registration|hijack|wagtail|\bcms\b|\bsso|_cas\b|_cas_)", re.I | re.M)   # a library, not a word of a comment
OWN_LINE = re.compile(r"^\s*(?:LOGIN_URL|LOGIN_REDIRECT_URL|LOGOUT_REDIRECT_URL)\s*=.*$|#.*$", re.M)
ROUTE_NAME = re.compile(r"[\w.-]+(:[\w.-]+)*$")
URL_TAG = re.compile(r"{%-?\s*url\s+(?P<name>'[^']*'|\"[^\"]*\")(?P<rest>[^%]*?)-?%}")
JINJA_URL = re.compile(r"(?<![\w.])url\(\s*(?P<name>'[^']*'|\"[^\"]*\")")
ARGUMENT = re.compile(r"(?:(\w+)=)?((?:'[^']*'|\"[^\"]*\"|[^\s'\"])+)")
HOST_OPTION = re.compile(r"\s(?:host|scheme|port)\s+(?:'[^']*'|\"[^\"]*\")(?=\s|$)")   # {% url "home" host "www" %} of django_hosts
LITERAL = re.compile(r"{%-?\s*(verbatim|raw)\b.*?{%-?\s*end\1\b.*?%}", re.S)   # {{ name }} in it is for the browser
COMMENT = re.compile(r"{#.*?#}|{%-?\s*comment\b.*?{%-?\s*endcomment\s*-?%}|<!--.*?-->", re.S)
OPENS_IF, ENDS_IF = re.compile(r"{%-?\s*if\b"), re.compile(r"{%-?\s*endif\b")
COPIED_PAGES = re.compile(r"(?:^|/)(?:admin/(?:base|base_site|index|login|app_index|app_list|nav_sidebar|change_form|change_list)\.html$|(?:rest_framework|debug_toolbar|jazzmin|unfold)/)")
NEVER_IN_PATH = re.compile(r"\\[dwbSs.]|\.\*|\.\+|\(\?|\[\^|\+\)|\)\?|\$$|^\^")


class RouteNames:
    def __init__(self, offers, texts, pages=None):
        self.model, self.offers, self.texts, self.table = offers.model, offers, texts, RouteTable(offers.model)
        self._through = self._versions = self._reads_login = None
        self.branches = DeadBranches(offers.model, pages)

    # ---------- Python ----------
    def find(self, file):
        source = self.model.source(file)
        if not self.model.django.used or self.model.tree(file) is None:
            return
        words = ("reverse", "redirect", "resolve_url", "view_name", *self.passes_on)
        if any(word in source for word in words):
            asked = [*self._asked(file), *self._never_caught(file)] if "except" in source or "suppress" in source else ()
            for node in all_nodes(self.model.tree(file)):
                if isinstance(node, ast.Call) and not any(covers_lines(block, node) for block in asked):
                    for hit in self._check_call(node, file):
                        if not self._is_unread_address(node, file):
                            yield hit
        yield from self._check_plain_names(file, source)
        if "path(" in source:
            yield from self._check_route_texts(file)

    def _is_unread_address(self, node, file):
        """success_url = reverse_lazy(...) of a view whose own code decides where to go: get_success_url() without a word of it, or form_valid() that
        sets self.success_url first."""
        around = next((item for item in ast.walk(self.model.tree(file)) if isinstance(item, ast.ClassDef) and any(
            isinstance(part, ast.Assign) and any(getattr(target, "id", None) == "success_url" for target in part.targets) and covers_lines([part], node) for part in item.body)), None)
        if around is None:
            return False
        if any(isinstance(item, ast.Attribute) and item.attr == "success_url" and isinstance(item.ctx, ast.Load) for item in ast.walk(self.model.tree(file))) or re.search(r"getattr\(self", self.model.source(file)):
            return False
        info = self.model.class_info(around, file)
        if info is None or any(isinstance(item, ast.Attribute) and item.attr == "success_url" and isinstance(item.ctx, ast.Load) for owner in info.mro if getattr(owner, "node", None) is not None
                               for item in ast.walk(owner.node)) or run_git(self.model.root, ["grep", "--untracked", "-l", "-I", "-w", "-F", "-e", "view.success_url"]):
            return False
        methods = {item.name: item for item in around.body if isinstance(item, ast.FunctionDef)}
        if "get_success_url" in methods:
            return not re.search(r"\bsuper\(|\.get_success_url\b", ast.unparse(methods["get_success_url"]))
        if "get_success_url" in ast.unparse(around):
            return False
        if "form_valid" in methods:
            return "delete" not in methods and self._sets_before_save(methods["form_valid"])
        return self._has_no_form(around, file)

    def _has_no_form(self, node, file):
        """A FormView without a form: a POST fails before it asks where to go."""
        info = self.model.class_info(node, file)
        if info is None or info.unknown_base or not any(self.model.is_subclass(info, name) for name in ("django.views.generic.edit.FormView", "django.views.generic.FormView")):
            return False
        other = re.compile(r"class \w+\([^)]*\b{0}\b|\b{0}\.as_view\(\s*[^)\s]".format(re.escape(node.name)))   # a view made of this one brings the form
        if any(other.search(self.model.source(path)) for path in self.model.files_with(node.name)):
            return False
        words = {"form_class", "get_form_class", "get_form", "post", "form_valid"}
        return not any(words & (set(getattr(item, "own_attributes", ())) | set(getattr(item, "own_methods", ()))) for item in info.mro if getattr(item, "node", None) is not None)

    @staticmethod
    def _sets_before_save(method):
        """self.success_url = ... stands above each super().form_valid(form), in the same block."""
        saves = found = 0
        for holder in ast.walk(method):
            for block in (getattr(holder, name, None) for name in ("body", "orelse", "finalbody")):
                is_set = False
                for item in block if isinstance(block, list) else ():
                    is_set = is_set or isinstance(item, ast.Assign) and any(ast.unparse(target) == "self.success_url" for target in item.targets)
                    if isinstance(item, (ast.Return, ast.Expr, ast.Assign)) and ".form_valid(" in ast.unparse(item):
                        saves, found = saves + 1, found + is_set
        return 0 < saves == found

    def _asked(self, file):
        """Blocks that try whether the route is there: except NoReverseMatch, with suppress(NoReverseMatch)."""
        found = []
        for node in all_nodes(self.model.tree(file)):
            if isinstance(node, ast.Try) and any(handler.type is None or re.search(r"\b(NoReverseMatch|Exception)\b", ast.unparse(handler.type))
                                                 for handler in node.handlers):
                found.append(node.body)
            elif isinstance(node, ast.With) and any(re.search(r"suppress\(.*(NoReverseMatch|Exception)", ast.unparse(item.context_expr)) for item in node.items):
                found.append(node.body)
        return found

    def _is_taken_by_page(self, path):
        """A page that is no admin page extends or includes this one."""
        page = path.rpartition("templates/")[2]
        listed = run_git(self.model.root, ["grep", "--untracked", "-l", "-I", "-F", "-e", page, "--", "*.html"]) or ""
        return any("templates/admin/" not in file and not is_test_path(file) for file in listed.splitlines())

    def _never_caught(self, file):
        """Bodies of except AccessDenied, where AccessDenied is a class of the project that nobody raises."""
        found = []
        for node in ast.walk(self.model.tree(file)):
            if isinstance(node, ast.ExceptHandler) and isinstance(node.type, (ast.Name, ast.Attribute)):
                definition = self.model.resolve(node.type, file)
                if definition is not None and definition.kind == "class" and definition.file is not None and not self._is_spoken_of(last_part(definition.qualname)):
                    found.append(node.body)
        return found

    def _is_spoken_of(self, name):
        """The class is used anywhere but in except, takes another name at an import, or makes itself."""
        for file in self.model.files_with(name):
            tree = self.model.tree(file)
            if tree is None:
                return True
            nodes = list(ast.walk(tree))
            caught = {id(part) for node in nodes if isinstance(node, ast.ExceptHandler) and node.type is not None for part in ast.walk(node.type)}
            for node in nodes:
                if isinstance(node, (ast.Name, ast.Attribute)) and (node.id if isinstance(node, ast.Name) else node.attr) == name and id(node) not in caught \
                        or isinstance(node, ast.alias) and node.asname and last_part(node.name) == name \
                        or isinstance(node, ast.Constant) and isinstance(node.value, str) and last_part(node.value) == name and not self._is_listed(node, nodes) \
                        or isinstance(node, ast.ClassDef) and node.name == name and any(isinstance(part, ast.FunctionDef) and part.decorator_list for part in node.body):
                    return True
        return False

    @staticmethod
    def _is_listed(text, nodes):
        """__all__ = ["AccessDenied"]"""
        return any(isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "__all__" for target in node.targets) and any(part is text for part in ast.walk(node.value))
                   for node in nodes)

    def _check_plain_names(self, file, source):
        """pattern_name of a RedirectView and LOGIN_URL of the settings: names of routes that no call shows."""
        if "pattern_name" in source:
            for qualname in self.model.project.summary(file)["c"]:
                info = self.model.class_by_name(file, qualname)
                attribute = info.own_attributes.get("pattern_name") if info is not None else None
                if attribute is not None and attribute.value is not None and not attribute.in_init \
                        and self.model.is_subclass(info, "django.views.generic.base.RedirectView"):
                    yield from self._check_name(constant_value(attribute.value), attribute.value, file, None, None)
        for option in ("LOGIN_URL", "LOGIN_REDIRECT_URL", "LOGOUT_REDIRECT_URL"):
            for setting in self.model.django.setting(option) if option in source and self._is_login_read() else ():
                if setting.file == file:
                    yield from self._check_name(constant_value(setting.node), setting.node, file, None, None)

    def _is_login_read(self):
        if self._reads_login is None:
            self._reads_login = any(READS_LOGIN.search(OWN_LINE.sub("", self.model.source(file))) for file in self.model.files if file.endswith(".py") and not is_test_path(file))
        return self._reads_login

    def _check_call(self, node, file):
        short = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
        if short in VIEW_NAME_FIELDS:
            label = keyword_value(node, "view_name")
            if label is not None and not self._names_versions():
                yield from self._check_name(constant_value(label), label, file, None, None)
            return
        if short in self.passes_on:
            yield from self._check_passed(node, short, file)
            return
        if short not in ("reverse", "reverse_lazy", "redirect", "resolve_url") and "reverse" not in short:
            return
        definition = self.model.resolve(node.func, file) if dotted_text(node.func) else None
        if definition is None or definition.name not in REVERSE | REDIRECT:
            return
        first = node.args[0] if node.args else keyword_value(node, "viewname") or keyword_value(node, "to")
        if first is None or keyword_value(node, "urlconf") is not None or definition.name in REVERSE and len(node.args) > 1 \
                and constant_value(node.args[1], "") is not None or definition.name.startswith("rest_framework.") and self._names_versions():
            return
        lost = [item.arg for item in node.keywords if item.arg is not None and item.arg not in REVERSE_TAKES and not (item.arg == "prefix" and "urlresolvers" in definition.name)] if definition.name.startswith("django.") and definition.name in REVERSE else []
        if lost and isinstance(first, ast.Constant) and isinstance(first.value, str):
            yield Hit(sub_rule="route-arguments", file=file, line=node.lineno, name=first.value, answer=Answer(state=MISSING, part=first.value), target="arguments",
                      message="{0}() itself takes no argument `{1}`, this call fails with TypeError: the arguments of the route `{2}` go into kwargs={{\"{1}\": ...}}".format(short, lost[0], first.value))
            return
        arguments, keywords = self._given(node, definition.name in REDIRECT, file)
        plain = isinstance(first, ast.Constant)
        for text, place, where in self.texts.values(first, file):
            yield from self._check_name(text, place if where == file else first, file, arguments if plain else None, keywords if plain else None)

    def _names_versions(self):
        """NamespaceVersioning of DRF puts the namespace of the request before the name."""
        if self._versions is None:
            self._versions = any("NamespaceVersioning" in self.model.source(file) for file in self.model.files)
        return self._versions

    def _given(self, node, direct, file):
        """(number of positional arguments, names of the others) given for the route; None when they are computed."""
        if direct:   # redirect("shop:detail", pk=1)
            if any(isinstance(item, ast.Starred) for item in node.args) or any(item.arg is None for item in node.keywords):
                return None, None
            return max(0, len(node.args) - 1), {item.arg for item in node.keywords if item.arg not in ("to", "viewname", "permanent", "preserve_request")}
        args = keyword_value(node, "args") or (node.args[2] if len(node.args) > 2 else None)
        kwargs = keyword_value(node, "kwargs") or (node.args[3] if len(node.args) > 3 else None)
        if any(item.arg is None for item in node.keywords):
            return None, None
        count, names = 0, set()
        if args is not None and constant_value(args, "") is not None:
            if not isinstance(args, (ast.List, ast.Tuple)) or any(isinstance(item, ast.Starred) for item in args.elts):
                return None, None
            count = len(args.elts)
        if kwargs is not None and constant_value(kwargs, "") is not None:
            if isinstance(kwargs, ast.Dict) and all(isinstance(key, ast.Constant) for key in kwargs.keys):
                names = {key.value for key in kwargs.keys}
            elif isinstance(kwargs, ast.Call) and dotted_text(kwargs.func) == "dict" and not kwargs.args and all(item.arg for item in kwargs.keywords):
                names = {item.arg for item in kwargs.keywords}
            else:
                return None, None
        return count, names

    def _check_name(self, text, place, file, count, names):
        if not isinstance(text, str) or not ROUTE_NAME.match(text) or "." in text and ":" not in text:
            return
        yield from self.check(text, place.lineno, file, count, names)

    def check(self, text, line, file, count, names):
        """Hits of one use of a route name. count, names: the arguments given, None when they are not known."""
        found = self.table.find(text)
        if found.state == MISSING:
            answer = Answer(state=MISSING, part=text, owner="the project", kind="route", known=found.known)
            other = "no route is named so" if found.reason == "name" else "the route is registered as " + ", ".join(
                "`{}`".format(name) for name in found.known[:3])
            near = answer.close_to() if found.reason == "name" else None
            yield Hit(sub_rule="route-name", file=file, line=line, name=text, answer=answer, target=found.reason,
                      message="`{}`: {}{}".format(text, other, ", the closest name is `{}`".format(near) if near else ""))
        elif found.state == HAS and names is not None and not any(self._fits(route, count, names) for route in found.routes) \
                and not self.table.may_have_more(text, found.routes):
            shown = found.routes[0]
            wanted = ", ".join(shown.required) or "{} positional".format(shown.count) if shown.required or shown.count else "no arguments"
            if shown.required and shown.count:
                wanted = "{} positional, {} of its groups without a name".format(len(shown.required) + shown.count, shown.count)
            yield Hit(sub_rule="route-arguments", file=file, line=line, name=text, answer=Answer(state=MISSING, part=text), target="arguments",
                      message="`{}` takes {}, here it gets {}".format(text, wanted, ", ".join(sorted(names)) or (
                          "{} positional".format(count) if count else "nothing")))

    @staticmethod
    def _fits(route, count, names):
        if route.count is None:
            return True
        required, optional = set(route.required), set(route.optional)
        if names:
            return not count and not route.count and required <= names <= required | optional
        return 0 <= count - len(route.required) - route.count <= len(route.optional)

    # ---------- functions of the project that hand a name on ----------
    @property
    def passes_on(self):
        """{function name: [(FunctionInfo, parameter)]} of the project functions whose parameter goes to reverse() or redirect()."""
        if self._through is None:
            self._through = {}
            pending = [(site, 0) for name in ("reverse", "reverse_lazy", "redirect", "resolve_url") for site in self.model.calls_named(name)
                       if (self.model.resolve(site.node.func, site.file) or site).__class__ is not type(site)
                       and self.model.resolve(site.node.func, site.file).name in REVERSE | REDIRECT
                       and not any(word.arg in ("urlconf", "current_app") for word in site.node.keywords)]
            for _round in range(3):
                following = []
                for site, index in pending:
                    name = site.node.args[index] if len(site.node.args) > index else None
                    parameter = self._parameter(name, site)
                    if parameter is None or parameter in self._through.get(site.function.name, []):
                        continue
                    self._through.setdefault(site.function.name, []).append(parameter)
                    position = parameter[1].index
                    for call in self.model.callers(site.function):
                        bound = 1 if site.function.cls is not None and not site.function.is_static else 0
                        if position is not None and position >= bound:
                            following.append((call, position - bound))
                pending = following
        return self._through

    def _parameter(self, node, site):
        """(function, ParameterInfo) when the node is a parameter of the function around the call that nothing else sets."""
        if not isinstance(node, ast.Name) or site.function is None:
            return None
        if any(isinstance(item, ast.Name) and item.id == node.id and isinstance(item.ctx, ast.Store) for item in ast.walk(site.function.node)):
            return None
        found = next((item for item in parameters_of(site.function.node) if item.name == node.id and item.kind != "kwarg"), None)
        return (site.function, found) if found is not None else None

    def _check_passed(self, node, short, file):
        targets = self.model.resolve_call(node, file)
        for function, parameter in self.passes_on[short]:
            if function not in targets:
                continue
            value = argument_of(self.model, node, file, function, parameter)
            text = constant_value(value) if value is not None else None
            if isinstance(text, str):
                yield from self._check_name(text, value, file, None, None)

    # ---------- the text of a route ----------
    def _check_route_texts(self, file):
        """path() takes its text literally: a sign of a regular expression or a bracket without its pair is part of the address."""
        loose = []
        for node in all_nodes(self.model.tree(file)):
            if not (isinstance(node, ast.Call) and node.args and isinstance(constant_value(node.args[0]), str)):
                continue
            definition = self.model.resolve(node.func, file) if dotted_text(node.func) else None
            if definition is None or not definition.name.startswith(("django.urls", "django.conf.urls")):
                continue
            text = node.args[0].value
            if last_part(definition.name) in ("re_path", "url") and text and not re.match(r"\^|\(\?\w+\)\^|(\((\?P<\w+>)?)?\.[*+]|\\A", text):
                if not text.endswith("$"):   # Django compares the whole address with a text that ends with $
                    loose.append(node.args[0])
                continue
            if last_part(definition.name) != "path":
                continue
            bare = re.sub(r"<[^>]*>", "", text)
            if text.startswith("^") or text.endswith("$") or "(?P<" in text:
                continue   # urls.W001 of Django
            sign = next((char for char in "()[]\\+*<>" if char in bare), None)
            if sign is not None:
                yield Hit(sub_rule="route-text", file=file, line=node.args[0].lineno, name=text, answer=Answer(state=MISSING, part=sign), target="path",
                          message="path() takes `{}` in `{}` literally: only an address with this sign in it matches".format(sign, text))

        if loose:
            first = min(loose, key=lambda node: node.lineno)
            more = " ({} more routes of the file too)".format(len(loose) - 1) if len(loose) > 1 else ""
            yield Hit(sub_rule="route-text", file=file, line=first.lineno, name=first.value, answer=Answer(state=MISSING, part="^"), target="re_path",
                      message="`{}` has no `^`: every address with this text anywhere in it goes to this view{}".format(first.value, more))

    # ---------- templates ----------
    def find_in_template(self, path, text):
        """Hits of {% url %} in a template."""
        if not self.model.django.used:
            return
        text = without(text, COMMENT, LITERAL)
        for match in URL_TAG.finditer(text):
            name = match.group("name")[1:-1]
            line = text.count("\n", 0, match.start()) + 1
            if not ROUTE_NAME.match(name) or "." in name and ":" not in name:   # old Django takes the dotted path of a view
                continue
            if match.group("rest").startswith("|"):   # {% url "shop:edit_"|add:kind %}: a part of the name
                continue
            if " as " in match.group("rest"):   # {% url "x" as link %} is empty without the route: the page asks whether it is there
                continue
            if COPIED_PAGES.search(path) and len(OPENS_IF.findall(text, 0, match.start())) > len(ENDS_IF.findall(text, 0, match.start())):
                continue   # a page taken over from a library: {% if "django.contrib.admindocs"|app_is_installed %} decides about the link
            count, names = 0, set()
            for key, value in ARGUMENT.findall(HOST_OPTION.sub("", match.group("rest")).strip()):
                if key:
                    names.add(key)
                elif value:
                    count += 1
            if name.startswith("admin:") and "templates/admin/" in path and not self.table.has_admin() and not self._is_taken_by_page(path):   # shown by the admin site, which the project with this application mounts
                continue
            for hit in self.check(name, line, path, count, names):
                if not self.branches.holds(path, text, match.start()):
                    yield hit


def without(text, *patterns):
    """The template with blanks in place of what the patterns match: every line keeps its number."""
    for pattern in patterns:
        text = pattern.sub(lambda match: re.sub(r"[^\n]", " ", match.group()), text)
    return text


__all__ = ["RouteNames", "route_label"]
