"""ALLOW_ANY/no-default-permission: the settings name no DEFAULT_PERMISSION_CLASSES, and views of Django REST framework name no permission_classes either.

Then AllowAny holds: anybody without signing in reads and writes. The one forgotten line is in the settings, so a project gets one finding, with the views that do
the most harm: those that write, and those that show data about people."""
import os
import re

from raccode.core import CHECK, is_silent_rule, is_skipped_path, is_test_file, is_whole_project, sub_rule_of
from raccode.model import base
from raccode.shared import project_model
from raccode.syntax import ast

ANYBODY = "rest_framework.permissions.AllowAny"
WRITING_METHODS_OF_HTTP = {"post", "put", "patch", "delete"}
ABOUT_PEOPLE = re.compile(r"(?i)(?:^|_)(?:e?mail|phone|mobile|address|passport|password|salary|iban|card_number|birth\w*|dob|national_id|ssn|cpf|diagnos\w+)(?:_|$)")
OF_A_PERSON = re.compile(r"(?i)(?:^|_)(?:passport|password|salary|iban|card_number|birth\w*|dob|national_id|ssn|cpf|diagnos\w+|first_?name|last_?name|surname|full_?name|gender|sex)(?:_|$)")   # a club and a shop have an address and an email too
OPEN_BY_NAME = re.compile(r"(?i)log_?(?:in|out)|sign_?(?:up|in)|regist|authenticat|creat\w*_?(?:user|account)|user_?creat|token|password|otp|verif|activat|health|ping|status|webhook|callback|public|contact|newsletter|subscri|waitlist|waiting_list|feedback|enquir|inquir|schema|docs|swagger|csrf|oauth|anonym|guest|landing")
ASKS_WHO = re.compile(r"is_authenticated|is_staff|is_superuser|is_anonymous|PermissionDenied|NotAuthenticated|AuthenticationFailed|HTTP_40[13]|\b40[13]\b|request\.user|HTTP_AUTHORIZATION|[Bb]earer|\w*check\w*token|api_?key|HMAC|hmac|compare_digest|[Ss]ignature|check_\w*perm|Authorization")
STORES = re.compile(r"\.(?:save|a?create|bulk_create|a?delete|bulk_update|a?update|a?get_or_create|a?update_or_create)\(")   # a POST that only computes an answer changes nothing
SIGNS_IN = ("IsAuthenticated", "DEFAULT_AUTHENTICATION_CLASSES", "IsAuthenticatedOrReadOnly", "IsAdminUser", "login_required", "LoginRequiredMixin")
SHOWN_TO_LEARN = re.compile(r"(?i)(?:^|/)(?:examples?|demos?|demo_?\w*|samples?|tutorials?|playground|sandbox|test\w*)/")
SAYS_OPEN = re.compile(r"(?i)\b(?:public(?:ly)?|anonymous|no auth\w*|without (?:auth\w*|login|signing in)|open to (?:all|any)|regist\w+|\w*Registration\w*|sign\w*[ -]?up|(?:un)?approved?|moderat\w+)\b")
STOPS_STRANGERS = re.compile(r"40[13]\b|[Ll]ogin|PermissionDenied|AuthenticationFailed|NotAuthenticated|Unauthori[sz]ed|Forbidden|redirect\(")
CLOSING_MEMBERS = ("permission_classes", "dispatch", "initial", "check_permissions", "get_permissions", "perform_authentication", "get_authenticators")
MOST_VIEWS = 4


def check_open_api(changed_lines_by_file, base_commit, findings):
    if is_silent_rule("ALLOW_ANY/no-default-permission"):
        return
    model = project_model()
    if not model.django.used or not any(path.endswith(".py") for path in changed_lines_by_file):
        return
    api = OpenApi(model)
    for found in api.open_views(None if is_whole_project(base_commit) else changed_lines_by_file):
        harms = sorted(((api.harm(view), view) for view in found), key=lambda pair: (-pair[0][0], pair[1].file, pair[1].line))
        harms = [(harm, view) for harm, view in harms if harm[0]]
        if harms:
            first = harms[0][1]
            findings.add(CHECK, first.file, first.line, "ALLOW_ANY", "{} no permission_classes, and the settings name no DEFAULT_PERMISSION_CLASSES: Django REST framework lets anybody in without login. The worst: {}".format(
                "{} views name".format(len(found)) if len(found) > 1 else "this view names", "; ".join("{} ({}:{}) {}".format(
                    base.last_part(view.name), view.file, view.line, harm[1]) for harm, view in harms[:MOST_VIEWS])),
                "set REST_FRAMEWORK = {'DEFAULT_PERMISSION_CLASSES': ['rest_framework.permissions.IsAuthenticated']}, and AllowAny only on the views that are open on purpose",
                sub_rule=sub_rule_of("ALLOW_ANY", "no-default-permission"))


class OpenApi:
    def __init__(self, model):
        self.model = model
        self.settings = [file for file in model.files_with("INSTALLED_APPS") if not is_test_file(file) and "INSTALLED_APPS" in model.project.summary(file)["n"]]
        self.defaults = [file for file in model.files_with("DEFAULT_PERMISSION_CLASSES") if not is_test_file(file)]

    def open_views(self, changed_lines_by_file):
        """[[ViewInfo]] of each program of the repository whose settings leave the door open."""
        found = {}
        for view in self.views():
            if changed_lines_by_file is None or view.line in changed_lines_by_file.get(view.file, ()):
                root = self._root_of(view.file)
                if root is not None:
                    found.setdefault(root, []).append(view)
        return [views for root, views in sorted(found.items()) if self._is_open_by_default(root)]

    def _root_of(self, file):
        """The folder that holds the view and the settings nearest to it: a repository may have two programs, one of them closed."""
        folders = [os.path.commonprefix([file.split("/")[:-1], settings.split("/")[:-1]]) for settings in self.settings]
        return "/".join(max(folders, key=len)) if folders else None

    def _is_open_by_default(self, root):
        return self._signs_in(root) and self._stops_nobody(root)

    def _signs_in(self, root):
        """Somewhere the program does ask people to sign in. One that never does (a tool for one person, an exercise) is open as a whole, and its author knows."""
        inside = (root + "/") if root else ""
        return any(file.startswith(inside) and not is_test_file(file) for word in SIGNS_IN for file in self.model.files_with(word))

    def _stops_nobody(self, root):
        """No settings file has the default, not even one of production, and no middleware or authentication class of the project turns strangers away."""
        inside = (root + "/") if root else ""
        if any(file.startswith(inside) for file in self.defaults):
            return False
        for name in ("MIDDLEWARE", "REST_FRAMEWORK"):
            for setting in self.model.django.setting(name):
                for node in ast.walk(setting.node) if setting.file.startswith(inside) else ():
                    text = base.constant_value(node)
                    place = self.model.lookup(text) if isinstance(text, str) and "." in text else None
                    info = self.model.class_info(place) if place is not None else None
                    if getattr(info, "node", None) is not None and STOPS_STRANGERS.search(ast.unparse(info.node)) or isinstance(text, str) and re.search(r"(?i)login_?required", text):
                        return False
        return True

    def views(self):
        """Views that a route leads to and that nothing closes."""
        routes = {url.view: url for url in self.model.django.urls if url.view}
        for view in self.model.django.views.values():
            if view.kind not in ("viewset", "api", "function") or view.permissions_source not in ("default", None) or view.guards or is_test_file(view.file) or is_skipped_path(view.file) or SHOWN_TO_LEARN.search(view.file):
                continue
            name, url = base.last_part(view.name), routes.get(view.name)
            if url is not None and url.guards or OPEN_BY_NAME.search(name + " " + base.last_part(view.serializer if isinstance(view.serializer, str) else "") + " " + ((url.full_route or url.route or "") if url is not None else "")):
                continue
            if (url is not None or self._is_routed(name)) and not self._is_closed(view):
                yield view

    def _is_routed(self, name):
        for file in self.model.files_with(name):
            if re.search(r"\b(?:register|path|url)\(", self.model.source(file)) and self.model.tree(file) is not None:
                for call in ast.walk(self.model.tree(file)):
                    if isinstance(call, ast.Call) and base.last_part(base.dotted_text(call.func) or "") in ("register", "path", "re_path", "url") and any(
                            getattr(part, "id", getattr(part, "attr", None)) == name for value in call.args for part in ast.walk(value)):
                        return True
        return False

    def _written(self, file, node):
        """The code with its comments: a view that is open on purpose says so there."""
        return "\n".join(self.model.source(file).split("\n")[max(node.lineno - 3, 0):node.end_lineno])

    def _is_closed(self, view):
        if view.function is not None:
            nodes = [view.function.node]
            if "permission_classes" in ast.unparse(view.function.node):
                return True
            named = {self.model.decorator_name(node, view.file) or "" for node in view.function.node.decorator_list}
            if any(not name.startswith(("rest_framework.", "django.views.", "drf_", "django.db")) for name in named):   # a decorator of the project may ask who comes
                return True
        else:
            own = [item for item in view.cls.mro if not isinstance(item, base.ExternalClass)]
            if any(hook in item.own_methods or hook in item.own_attributes for item in own for hook in CLOSING_MEMBERS) or any(
                    not item.name.startswith(("rest_framework.", "django.", "builtins.", "django_filters.", "drf_", "abc.", "typing.")) for item in view.cls.mro if isinstance(item, base.ExternalClass)):
                return True
            nodes = [item.node for item in own]
            if any(node.decorator_list for node in nodes):
                return True
        return any(ASKS_WHO.search(ast.unparse(node)) for node in nodes) or any(
            SAYS_OPEN.search(text) for text in map(self._written, [view.file] if view.function is not None else [item.file for item in own], nodes))

    def harm(self, view):
        """(how much, in words)"""
        attribute = view.cls.attributes.get("http_method_names") if view.cls is not None else None
        allowed = ast.unparse(attribute.value).lower() if attribute is not None and attribute.value is not None else None
        writes = [method for method in sorted(WRITING_METHODS_OF_HTTP & set(view.methods or ())) if allowed is None or method in allowed] if self._stores(view) else []
        row = self.model.django.model(view.model) if view.model else None
        people = sorted(name for name in row.fields if ABOUT_PEOPLE.search(name))[:3] if row is not None and any(map(OF_A_PERSON.search, row.fields)) else []
        words = (["writes ({})".format(", ".join(writes))] if writes else []) + (["shows {}".format(", ".join(people))] if people else [])
        return 2 * bool(people) + bool(writes), " and ".join(words)

    @staticmethod
    def _stores(view):
        """The view writes rows by itself, or leaves it to the framework: a generic view without a method of its own for the request."""
        own = [view.function.node] if view.function is not None else [item.node for item in view.cls.mro if not isinstance(item, base.ExternalClass)]
        if any(STORES.search(ast.unparse(node)) for node in own):
            return True
        return view.function is None and view.serializer is not None and not any(
            method in item.own_methods for item in view.cls.mro if not isinstance(item, base.ExternalClass) for method in WRITING_METHODS_OF_HTTP | {"create", "update", "destroy"}) and any(
            method in WRITING_METHODS_OF_HTTP for method in view.methods or ())
