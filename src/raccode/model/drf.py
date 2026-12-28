"""Facts of a Django project around its models: DRF serializers, views with their permissions, urls, signals,
admin classes and background tasks. Part of the project model (model/api.py), reached as model.django.<name>."""
import ast
import re

from raccode.model.base import (
    all_nodes, ExternalClass, Record, block_statements, constant_value, dotted_text, keyword_value, last_part,
    target_names,
)

SERIALIZER = "rest_framework.serializers.BaseSerializer"
MODEL_SERIALIZER = "rest_framework.serializers.ModelSerializer"
SERIALIZER_FIELD = "rest_framework.fields.Field"
API_VIEW, DJANGO_VIEW = "rest_framework.views.APIView", "django.views.View"
VIEW_SET = "rest_framework.viewsets.ViewSetMixin"
LOGIN_MIXINS = {"LoginRequiredMixin", "PermissionRequiredMixin", "UserPassesTestMixin"}
LOGIN_DECORATORS = {
    "django.contrib.auth.decorators.login_required", "django.contrib.auth.decorators.permission_required",
    "django.contrib.auth.decorators.user_passes_test", "django.contrib.admin.views.decorators.staff_member_required"}
DRF_DEFAULTS = {   # what Django REST framework uses when the project sets nothing
    "DEFAULT_PERMISSION_CLASSES": ("rest_framework.permissions.AllowAny",),
    "DEFAULT_AUTHENTICATION_CLASSES": ("rest_framework.authentication.SessionAuthentication",
                                       "rest_framework.authentication.BasicAuthentication")}
MODEL_ACTIONS = {"list": "get", "retrieve": "get", "create": "post", "update": "put", "partial_update": "patch", "destroy": "delete"}
HTTP_METHODS = ("get", "post", "put", "patch", "delete", "head", "options")
PATH_FUNCTIONS = {"django.urls.path": "path", "django.urls.re_path": "re_path", "django.conf.urls.url": "re_path",
                  "django.urls.conf.path": "path", "django.urls.conf.re_path": "re_path"}
INCLUDE = {"django.urls.include", "django.conf.urls.include", "django.urls.conf.include"}
TASK_DECORATORS = {"celery.shared_task": "celery", "celery.task": "celery", "django_rq.job": "rq", "rq.decorators.job": "rq",
                   "dramatiq.actor": "dramatiq", "huey.contrib.djhuey.task": "huey", "huey.contrib.djhuey.db_task": "huey",
                   "huey.contrib.djhuey.periodic_task": "huey", "huey.contrib.djhuey.db_periodic_task": "huey",
                   "django_q.tasks.async_task": "django_q", "procrastinate.contrib.django.app.task": "procrastinate",
                   "django.tasks.task": "django", "background_task.background": "background_task"}
TASK_OWNERS = {"celery.Celery": "celery", "huey.Huey": "huey", "huey.RedisHuey": "huey", "procrastinate.App": "procrastinate",
               "taskiq.AsyncBroker": "taskiq", "arq.Worker": "arq"}
TASK_WORDS = re.compile(r"\.(?:task|periodic_task|db_task|db_periodic_task)\b|shared_task|\bactor\b|\bjob\b|\btask\b|\bbackground\b")


class SerializerField(Record):
    """declared: written in the class body. model_field: FieldInfo or RelationInfo behind the field, None when there is none."""
    __slots__ = ("name", "node", "class_name", "read_only", "write_only", "source", "declared", "model_field", "file")


class SerializerInfo(Record):
    """fields: None when the list is computed. all_fields: fields = "__all__" or only exclude."""
    __slots__ = ("cls", "model", "fields", "read_only", "write_only", "all_fields", "exclude", "meta")

    @property
    def name(self):
        return self.cls.name


ONLY_METHODS = {"require_POST": ["post"], "require_GET": ["get"], "require_safe": ["get", "head"]}


class ViewInfo(Record):
    """kind: viewset, api (APIView), class (Django view), function (api_view), django_function (reached from the urls).
    permissions, authentication: dotted names, «a | b» for a choice; None when they are computed or not known.
    ..._source: own, inherited, default (settings or the framework), method (get_permissions), None.
    guards: login decorators and mixins of Django around the view."""
    __slots__ = ("name", "cls", "function", "kind", "model", "queryset", "serializer", "permissions", "permissions_source", "authentication",
                 "authentication_source", "guards", "methods", "actions", "file", "line")


class UrlInfo(Record):
    """route: as written; full_route: with the prefixes of the includes above it, None when nothing includes the module.
    view: dotted name of the class or function; None when it is computed."""
    __slots__ = ("route", "full_route", "name", "view", "guards", "methods", "file", "line", "node", "regex")


class SignalInfo(Record):
    __slots__ = ("function", "signal", "sender", "file", "line")


class AdminInfo(Record):
    __slots__ = ("cls", "model", "file", "line")


class TaskInfo(Record):
    """function: FunctionInfo; options: {name: node} of the decorator."""
    __slots__ = ("function", "cls", "name", "kind", "options", "file", "line")


class WebFactsOfDjango:
    def __init__(self, facts):
        self.facts, self.project = facts, facts.project
        self._serializers = self._views = self._urls = self._signals = self._admin = self._tasks = None
        self._of_same_name = {}
        self._so_far, self._lists = ([], []), []   # see _again() and _read_patterns()

    # ---------- small helpers ----------
    def texts(self, node, file, depth=0):
        """[text] of a list of strings written as a literal, a name of one, a sum of lists; None when a part is computed."""
        if node is None or depth > 6:
            return None
        if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
            found = []
            for item in node.elts:
                if isinstance(item, ast.Starred):
                    more = self.texts(item.value, file, depth + 1)
                else:
                    text = self.facts.constant(item, file)
                    more = [text] if isinstance(text, str) else None
                if more is None:
                    return None
                found += more
            return found
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left, right = self.texts(node.left, file, depth + 1), self.texts(node.right, file, depth + 1)
            return left + right if left is not None and right is not None else None
        if isinstance(node, ast.Call) and dotted_text(node.func) in ("list", "tuple", "set", "sorted") and len(node.args) == 1:
            return self.texts(node.args[0], file, depth + 1)
        definition = self.project.resolve(node, file) if dotted_text(node) else None
        value = self.project.value_of(definition)
        return self.texts(value, definition.file, depth + 1) if value is not None else None

    def _named(self, node, file):
        """Dotted name of a class or function the node points to, through a called wrapper of a class (OAuthScope(...))."""
        definition = self.project.resolve(node, file) if dotted_text(node) else None
        return definition.name if definition is not None and not definition.ambiguous else None

    def class_names(self, node, file, depth=0):
        """(dotted names) of a list of classes; None when some part is computed."""
        if isinstance(node, (ast.Tuple, ast.List)):
            found = []
            for item in node.elts:
                names = self._choice(item, file)
                if names is None:
                    return None
                found += names
            return tuple(found)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left, right = self.class_names(node.left, file, depth), self.class_names(node.right, file, depth)
            return left + right if left is not None and right is not None else None
        definition = self.project.resolve(node, file) if depth < 4 and node is not None and dotted_text(node) else None
        value = self.project.value_of(definition)
        return self.class_names(value, definition.file, depth + 1) if value is not None else None

    def _choice(self, node, file):
        """IsAdmin & IsOwner -> both; IsAdmin | IsOwner -> one text «a | b»."""
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.BitAnd, ast.BitOr)):
            left, right = self._choice(node.left, file), self._choice(node.right, file)
            if left is None or right is None:
                return None
            return left + right if isinstance(node.op, ast.BitAnd) else [" | ".join(left + right)]
        if isinstance(node, ast.UnaryOp):
            inner = self._choice(node.operand, file)
            return ["~" + name for name in inner] if inner is not None else None
        name = self._named(node.func if isinstance(node, ast.Call) else node, file)
        return [name] if name is not None else None

    def _files_with(self, *words):
        for file in self.project.passing(self.project.files):
            text = self.project.source(file)
            if any(word in text for word in words) and self.project.tree(file) is not None:
                yield file

    def model_named(self, node, file):
        """ModelInfo of a class name or of a text «app.Model»."""
        text = self.facts.constant(node, file) if node is not None else None
        if isinstance(text, str):
            return self.facts.model_by_label(text, file)
        definition = self.project.resolve(node, file) if node is not None and dotted_text(node) else None
        info = self.project.class_info(definition) if definition is not None and definition.file else None
        if info is not None:
            return self.facts.model_of_class(info)
        if isinstance(node, ast.Call):   # get_user_model()
            found = self.project.type_of(node, file)
            return self.facts.model(found) if found is not None and found.kind == "class" else None
        return None

    # ---------- serializers ----------
    @property
    def serializers(self):
        if self._serializers is None:
            self._serializers = {}
            if self.facts.used:
                for info in self.project.subclasses(SERIALIZER):
                    self._serializers[info.name] = self._read_serializer(info)
        return self._serializers

    def serializer(self, target):
        info = target if hasattr(target, "own_attributes") else self.project.class_info(getattr(target, "definition", None) or target)
        found = self.serializers.get(info.name) if info is not None else None
        if found is None or found.cls == info:
            return found
        if info.key not in self._of_same_name:   # two programs in one repository, both with shop/serializers.py: the names of the modules are equal
            self._of_same_name[info.key] = self._read_serializer(info)
        return self._of_same_name[info.key]

    def _meta_attributes(self, info):
        for item in info.mro:
            meta = self.facts.meta_class(item) if not isinstance(item, ExternalClass) else None
            if meta is not None:
                return meta, meta.attributes
        return None, {}

    def _read_serializer(self, info):
        meta, options = self._meta_attributes(info)
        found = SerializerInfo(cls=info, meta=meta, fields=None, read_only=set(), write_only=set(), all_fields=False, exclude=[])
        model = self.model_named(options["model"].value, options["model"].file) if "model" in options else None
        found.model = model.name if model is not None else None
        declared = self._declared_fields(info)
        if not self.project.is_subclass(info, MODEL_SERIALIZER):
            if not info.unknown_base and "get_fields" not in info.methods:
                found.fields = declared
        else:
            names = self._listed_fields(found, options, model, declared)
            computed = info.unknown_base or "get_fields" in info.methods or "get_field_names" in info.methods
            if names is not None and not computed:
                found.fields = {name: declared.get(name) or self._model_field(name, model, info) for name in names}
        read_only = self.texts(options["read_only_fields"].value, options["read_only_fields"].file) if "read_only_fields" in options else []
        extra = self._extra_kwargs(info, options)
        for name, field in (found.fields or declared).items():
            if not field.declared and extra is None:
                field.read_only = None if not field.read_only else True
            elif not field.declared:
                given = extra.get(name, {})
                field.read_only, field.write_only = given.get("read_only", field.read_only), given.get("write_only", field.write_only)
            if not field.declared and read_only is not None and name in read_only:
                field.read_only = True
            elif not field.declared and read_only is None and not field.read_only:
                field.read_only = None
            if field.read_only:
                found.read_only.add(name)
            if field.write_only:
                found.write_only.add(name)
        return found

    def _extra_kwargs(self, info, options):
        """{field: {option: value}} of Meta.extra_kwargs, value None: not known; None when a part of it is computed."""
        if "get_extra_kwargs" in info.methods:
            return None
        attribute = options.get("extra_kwargs")
        if attribute is None:
            return {}
        found = {}
        if not isinstance(attribute.value, ast.Dict):
            return None
        for key, value in zip(attribute.value.keys, attribute.value.values):
            name = constant_value(key) if key is not None else None
            if not isinstance(name, str) or not isinstance(value, ast.Dict) or any(not isinstance(constant_value(part) if part is not None else None, str) for part in value.keys):
                return None
            found[name] = {constant_value(part): self.facts.constant(item, attribute.file) for part, item in zip(value.keys, value.values)}
        return found

    def _listed_fields(self, found, options, model, declared):
        """Names of the fields of a ModelSerializer in order; None when they are not known."""
        every = None
        if model is not None and not model.unknown_base:
            every = [name for name, field in model.fields.items() if field.type is None or not field.type.startswith("Generic")]
        if "fields" in options:
            value = options["fields"].value
            if self.facts.constant(value, options["fields"].file) != "__all__":
                return self.texts(value, options["fields"].file)
        elif "exclude" in options:
            found.exclude = self.texts(options["exclude"].value, options["exclude"].file)
            if found.exclude is None:
                return None
        else:
            return None
        found.all_fields = True
        if every is None:
            return None
        return list(dict.fromkeys([name for name in every if name not in found.exclude] + list(declared)))

    def declared_fields(self, info):
        """{name: SerializerField} written in the body of the class or of its bases."""
        return self._declared_fields(info)

    def _declared_fields(self, info):
        found, removed = {}, set()
        for item in info.mro:
            if isinstance(item, ExternalClass):
                continue
            for name, attribute in item.own_attributes.items():
                if attribute.in_init or name in found or name in removed:
                    continue
                call = attribute.value
                if isinstance(call, ast.Constant) and call.value is None:
                    removed.add(name)   # field = None takes the field of a base class away
                    continue
                definition = self.project.resolve(call.func, item.file) if isinstance(call, ast.Call) and dotted_text(call.func) else None
                if definition is None or not self._is_field_class(definition):
                    continue
                read_only = self.facts.constant(keyword_value(call, "read_only"), item.file) if keyword_value(call, "read_only") else False
                write_only = self.facts.constant(keyword_value(call, "write_only"), item.file) if keyword_value(call, "write_only") else False
                if last_part(definition.name) in ("SerializerMethodField", "ReadOnlyField", "HiddenField", "HyperlinkedIdentityField"):
                    read_only = last_part(definition.name) != "HiddenField"
                source = keyword_value(call, "source")
                found[name] = SerializerField(name=name, node=call, class_name=definition.name, read_only=read_only, write_only=write_only,
                                              source=constant_value(source) if source is not None else None, declared=True, file=item.file)
        return found

    def _is_field_class(self, definition):
        info = self.project.class_info(definition) if definition.file else None
        if info is not None:
            return self.project.is_subclass(info, SERIALIZER_FIELD)
        return bool(definition.external) and SERIALIZER_FIELD in self._library_mro(definition.name)

    @staticmethod
    def _library_mro(name):
        from raccode.model import library as model_library
        return model_library.mro(name)

    def _model_field(self, name, model, info):
        """Field that ModelSerializer makes itself from the model."""
        field = model.fields.get(name) if model is not None else None
        relation = model.relations.get(name) if model is not None and field is None else None
        read_only = None
        if field is not None:
            editable = field.keywords.get("editable") if field.keywords else None
            automatic = field.type in ("AutoField", "BigAutoField", "SmallAutoField") or bool(field.auto)
            read_only = automatic or editable is not None and constant_value(editable) is False
        elif relation is None and model is not None and not model.unknown_base:
            read_only = self._is_only_shown(name, model)
        return SerializerField(name=name, class_name=None, read_only=read_only, write_only=False, declared=False,
                               model_field=field if field is not None else relation, file=info.file)

    @staticmethod
    def _is_only_shown(name, model):
        """A name that is no field of the classes of the project: True for a property or a method, False for a field of a library class above
        (email of AbstractUser), None when nobody known has it."""
        from raccode.model import library as model_library
        for item in model.cls.mro:
            if isinstance(item, ExternalClass):
                answer = model_library.is_read_only_field(item.name, name)
                if answer is not None:
                    return answer
            elif name in item.own_methods:
                return True
            elif name in item.own_attributes and not item.own_attributes[name].in_init:
                value = item.own_attributes[name].value   # tags = TaggableManager(): what a call of another library makes is not known
                return True if not isinstance(value, ast.Call) or last_part(dotted_text(value.func) or "") in ("property", "cached_property") else None
        shown = re.fullmatch(r"get_(\w+)_display", name)
        keys = {"url", *(name + "_id" for name in model.relations), *(parent.short_name.lower() + "_ptr_id" for parent in model.parents)}   # url: the link to the row itself
        return True if name in keys or shown and shown[1] in model.fields else None

    # ---------- views ----------
    @property
    def views(self):
        """{dotted name: ViewInfo} of classes under django.views.View and of functions with @api_view or a url."""
        if self._views is None:
            self._views = {}
            if self.facts.used:
                for info in self.project.subclasses(DJANGO_VIEW):
                    self._views[info.name] = self._class_view(info)
                for file in self._files_with("api_view"):
                    for function in self._functions(file):
                        if "rest_framework.decorators.api_view" in function.decorators:
                            self._views[function.dotted] = self._function_view(function, "function")
                for url in self.urls:
                    function = self.project.function_info(url.view) if url.view and url.view not in self._views else None
                    if function is not None:
                        self._views[url.view] = self._function_view(function, "django_function")
        return self._views

    def view(self, target):
        if isinstance(target, str):
            return self.views.get(target)
        name = getattr(target, "dotted", None) or getattr(target, "name", None)
        return self.views.get(name)

    def _functions(self, file):
        tree = self.project.tree(file)
        for statement in block_statements(tree.body) if tree is not None else ():
            if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)):
                info = self.project.function_at(statement, file)
                if info is not None:
                    yield info

    def _setting_classes(self, key):
        """(names, source) of a REST_FRAMEWORK setting; (None, None) when the settings files disagree or compute it, or are not here."""
        if self.facts.setting_unknown("REST_FRAMEWORK", key):
            return None, None
        values = set()
        for setting in self.facts.setting("REST_FRAMEWORK"):
            if not isinstance(setting.node, ast.Dict) or any(name is None for name in setting.node.keys):
                return None, None
            for name, value in zip(setting.node.keys, setting.node.values):
                if constant_value(name) == key:
                    texts = self.texts(value, setting.file)
                    if texts is None:
                        return None, None
                    values.add(tuple(self._absolute(text) for text in texts))
        if len(values) > 1:
            return None, None
        return (values.pop() if values else DRF_DEFAULTS[key]), "default"

    def _absolute(self, text):
        definition = self.project.lookup(text)
        return definition.name if definition is not None else text

    def _policy(self, info, attribute, method, setting):
        """(class names or None, source) of permission_classes or authentication_classes of a class."""
        own = [item for item in info.mro if not isinstance(item, ExternalClass)]
        if any(method in item.own_methods or attribute in item.own_methods for item in own):   # it wins over every attribute
            return None, "method"
        for name in info.decorators:   # a decorator of the project that sets the attribute
            function = self.project.function_info(self.project.lookup(name)) if name else None
            if function is not None and "." + attribute in ast.unparse(function.node):
                return None, "method"
        for item in info.mro:
            if isinstance(item, ExternalClass):
                if not item.known:
                    return None, None
                continue
            source = "own" if item == info else "inherited"
            found = item.own_attributes.get(attribute)
            if found is not None:
                if any(function is not None for _value, function, _statement in found.assignments):
                    return None, "method"
                return self.class_names(found.value, item.file), source
        return self._setting_classes(setting)

    def _guards(self, info):
        found = [item.short_name for item in info.mro if item.short_name in LOGIN_MIXINS]
        for item in info.mro:
            if isinstance(item, ExternalClass) or item.node is None:
                continue
            nodes = list(item.node.decorator_list)
            nodes += item.own_methods["dispatch"].node.decorator_list if "dispatch" in item.own_methods else []
            for node in nodes:
                found += self._guards_of_decorator(node, item.file)
        return list(dict.fromkeys(found))

    def _guards_of_decorator(self, node, file):
        name = self.project.decorator_name(node, file)
        if name == "django.utils.decorators.method_decorator" and isinstance(node, ast.Call) and node.args:
            inner = node.args[0]
            nodes = inner.elts if isinstance(inner, (ast.List, ast.Tuple)) else [inner]
            if constant_value(node.args[1] if len(node.args) > 1 else keyword_value(node, "name"), "dispatch") != "dispatch":
                return []   # around one method of the view only
            return [guard for item in nodes for guard in self._guards_of_decorator(item, file)]
        return [name] if name in LOGIN_DECORATORS else []

    def _class_view(self, info):
        rest = self.project.is_subclass(info, API_VIEW)
        view = ViewInfo(name=info.name, cls=info, kind="viewset" if self.project.is_subclass(info, VIEW_SET) else "api" if rest else "class",
                        file=info.file, line=info.line, guards=self._guards(info))
        row = self.facts.view_row(info)
        view.model = row.name if row is not None else None
        attribute = info.attributes.get("queryset")
        view.queryset = attribute.value if attribute is not None else None
        attribute = info.attributes.get("serializer_class")
        view.serializer = self._named(attribute.value, attribute.file) if attribute is not None and attribute.value is not None else None
        if rest:
            view.permissions, view.permissions_source = self._policy(info, "permission_classes", "get_permissions", "DEFAULT_PERMISSION_CLASSES")
            view.authentication, view.authentication_source = self._policy(
                info, "authentication_classes", "get_authenticators", "DEFAULT_AUTHENTICATION_CLASSES")
        methods, view.actions = {}, {}
        for item in reversed(info.mro):
            names = item.members if isinstance(item, ExternalClass) else item.own_methods
            for name in names or ():
                if name in HTTP_METHODS and name != "options":
                    methods[name] = True
                elif view.kind == "viewset" and name in MODEL_ACTIONS:
                    methods[MODEL_ACTIONS[name]] = True
                    view.actions[name] = item.own_methods[name] if not isinstance(item, ExternalClass) else None
            for name, method in item.own_methods.items() if not isinstance(item, ExternalClass) else ():
                if "rest_framework.decorators.action" in method.decorators:
                    view.actions[name] = method
        view.methods = sorted(methods)
        return view

    def _function_view(self, function, kind):
        view = ViewInfo(name=function.dotted, function=function, kind=kind, file=function.file, line=function.line, actions={}, guards=[], methods=None)
        for node in function.node.decorator_list:
            name = self.project.decorator_name(node, function.file, function.outer)
            view.guards += self._guards_of_decorator(node, function.file)
            argument = node.args[0] if isinstance(node, ast.Call) and node.args else None
            if name == "rest_framework.decorators.api_view":
                texts = self.texts(argument, function.file) if argument is not None else ["GET"]
                view.methods = sorted(text.lower() for text in texts) if texts is not None else None
            elif name == "rest_framework.decorators.permission_classes" and argument is not None:
                view.permissions, view.permissions_source = self.class_names(argument, function.file), "own"
            elif name == "rest_framework.decorators.authentication_classes" and argument is not None:
                view.authentication, view.authentication_source = self.class_names(argument, function.file), "own"
        if kind == "function":
            if view.permissions_source is None:
                view.permissions, view.permissions_source = self._setting_classes("DEFAULT_PERMISSION_CLASSES")
            if view.authentication_source is None:
                view.authentication, view.authentication_source = self._setting_classes("DEFAULT_AUTHENTICATION_CLASSES")
        return view

    # ---------- urls ----------
    @property
    def urls(self):
        if self._urls is None:
            own, includes = {}, {}
            for file in self._files_with("urlpatterns", ".register("):
                own[file], includes[file] = [], []
                self._read_urls(file, own[file], includes[file])
            prefixes = {}
            root = self.facts.setting_text("ROOT_URLCONF")
            starts = [self.project.path_of(root)] if isinstance(root, str) else []
            self._spread([(file, "") for file in starts if file], includes, prefixes)
            for file, urls in own.items():
                for url in urls:
                    prefix = prefixes.get(file)
                    url.full_route = prefix + url.route if prefix is not None and url.route is not None else None
            self._urls = [url for urls in own.values() for url in urls]
            for url in self._urls:
                url.methods = self._methods_of_url(url)
        return self._urls

    def _methods_of_url(self, url):
        """Lower case HTTP methods the view answers; None when it takes any or it is not known."""
        for name in url.guards:
            if last_part(name) in ONLY_METHODS:
                return ONLY_METHODS[last_part(name)]
        view = self.views.get(url.view)
        if view is None:
            function = self.project.function_info(url.view) if url.view else None
            nodes = [(node, self.project.decorator_name(node, function.file)) for node in function.node.decorator_list] if function is not None else []
        elif view.function is None or view.methods is not None:
            return view.methods
        else:
            nodes = [(node, self.project.decorator_name(node, view.file)) for node in view.function.node.decorator_list]
        for node, name in nodes:
            if last_part(name or "") in ONLY_METHODS:
                return ONLY_METHODS[last_part(name)]
            if last_part(name or "") == "require_http_methods" and isinstance(node, ast.Call) and node.args:
                texts = self.texts(node.args[0], (view or function).file)
                return sorted(text.lower() for text in texts) if texts is not None else None
        return None

    @staticmethod
    def _spread(pending, includes, prefixes):
        """Prefix of each urls file, along the includes from the root one; the first way to a file counts."""
        while pending:
            file, prefix = pending.pop(0)
            if file in prefixes:
                continue
            prefixes[file] = prefix
            pending += [(target, prefix + route) for route, target in includes.get(file, ())]

    def _read_urls(self, file, urls, includes):
        routers = {}   # name of a router -> [(prefix, view name, call)]
        tree = self.project.tree(file)
        for node in all_nodes(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "register" and len(node.args) > 1:
                view, prefix = self._named(node.args[1], file), self.facts.constant(node.args[0], file)
                info = self.project.class_info(view) if view is not None else None
                if info is not None and self.project.is_subclass(info, VIEW_SET):
                    routers.setdefault(dotted_text(node.func.value), []).append((prefix, view, node))
        for statement in block_statements(tree.body):   # if settings.DEBUG: urlpatterns += [...]
            value = getattr(statement, "value", None)
            if isinstance(statement, (ast.Assign, ast.AugAssign, ast.AnnAssign)) and value is not None:
                targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
                if any("urlpatterns" in target_names(target) or "urls" in (dotted_text(target) or "") for target in targets):
                    self._again(value, file, urls, includes, routers)
            elif isinstance(statement, ast.Expr) and isinstance(value, ast.Call) and value.args \
                    and dotted_text(value.func) in ("urlpatterns.append", "urlpatterns.extend", "urlpatterns.insert"):
                self._read_patterns(value.args[-1], file, "", urls, includes, routers)
        for name, items in routers.items():   # router.urls that no pattern of this file includes
            for prefix, view, node in items:
                if not any(url.node is node for url in urls):
                    urls.append(self._url(prefix, view, [], None, file, node, name))

    def _again(self, value, file, urls, includes, routers):
        """urlpatterns = [path("api/", include(urlpatterns))]: the routes read so far move to the place where the list names itself."""
        named = any(isinstance(node, ast.Name) and node.id == "urlpatterns" for node in ast.walk(value))
        self._so_far = (list(urls), list(includes)) if named else ([], [])
        if named:
            urls.clear()
            includes.clear()
        self._read_patterns(value, file, "", urls, includes, routers)
        if named and not any(url.node is old.node for old in self._so_far[0] for url in urls):   # given to a function: routes not known
            self._read_so_far(None, urls, includes)
        self._so_far = ([], [])

    def _read_so_far(self, prefix, urls, includes):
        for url in self._so_far[0]:
            values = {name: getattr(url, name) for name in UrlInfo.__slots__}
            urls.append(UrlInfo(**{**values, "route": self._joined(prefix, url.route)}))
        includes += [(prefix + route, target) for route, target in self._so_far[1] if prefix is not None]

    @staticmethod
    def _url(route, view, guards, name, file, node, _router=None, regex=False):
        return UrlInfo(route=route, view=view, guards=guards, name=name, file=file, line=node.lineno, node=node, regex=regex)

    @staticmethod
    def _joined(prefix, route):
        """None when a part is not known: a route without its beginning would be a wrong one."""
        return prefix + route if isinstance(prefix, str) and isinstance(route, str) else None

    def _read_patterns(self, node, file, prefix, urls, includes, routers):
        if isinstance(node, (ast.List, ast.Tuple)):
            for item in node.elts:
                self._read_patterns(item.value if isinstance(item, ast.Starred) else item, file, prefix, urls, includes, routers)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            self._read_patterns(node.left, file, prefix, urls, includes, routers)
            self._read_patterns(node.right, file, prefix, urls, includes, routers)
        elif isinstance(node, ast.Attribute) and node.attr == "urls" and dotted_text(node.value) in routers:
            for route, view, call in routers[dotted_text(node.value)]:
                urls.append(self._url(self._joined(prefix, route), view, [], None, file, call))
        elif isinstance(node, ast.Name) and node.id == "urlpatterns" and any(self._so_far):
            self._read_so_far(prefix, urls, includes)
        elif isinstance(node, ast.Name):
            definition = self.project.resolve(node, file)
            value = getattr(definition.node, "value", None) if definition is not None and definition.kind == "constant" else None
            if definition is not None and definition.file and definition.file != file and definition.short_name == "urlpatterns":
                if prefix is not None:
                    includes.append((prefix, definition.file))   # from .orders import urlpatterns as orders; [*orders]
            elif isinstance(value, (ast.List, ast.Tuple)) and definition.file == file and value not in self._lists:
                self._lists.append(value)   # a list that names itself is read once
                self._read_patterns(value, file, prefix, urls, includes, routers)
                self._lists.pop()
        elif isinstance(node, ast.Call):
            self._read_path(node, file, prefix, urls, includes, routers)

    def _read_path(self, node, file, prefix, urls, includes, routers):
        called = self._named(node.func, file)
        if called not in PATH_FUNCTIONS or len(node.args) < 2 and keyword_value(node, "view") is None:
            if len(node.args) == 1:   # format_suffix_patterns([...]), i18n_patterns(...)
                self._read_patterns(node.args[0], file, prefix, urls, includes, routers)
            return
        regex = PATH_FUNCTIONS[called] == "re_path"
        first = node.args[0] if node.args else keyword_value(node, "regex" if last_part(called) == "url" else "route")
        route = self.facts.constant(first, file) if first is not None else None
        route = self._joined(prefix, route.lstrip("^") if regex and isinstance(route, str) else route)
        target = node.args[1] if len(node.args) > 1 else keyword_value(node, "view")
        if isinstance(target, ast.Call) and self._named(target.func, file) in INCLUDE and target.args:
            self._read_include(target.args[0], file, route, urls, includes, routers)
            return
        if isinstance(target, (ast.List, ast.Tuple)) or isinstance(target, ast.Attribute) and dotted_text(target.value) in routers:
            self._read_patterns(target, file, route, urls, includes, routers)
            return
        guards = []
        while isinstance(target, ast.Call):   # login_required(View.as_view(...))
            if isinstance(target.func, ast.Attribute) and target.func.attr == "as_view":
                target = target.func.value
                break
            wrapper = self._named(target.func, file)
            if wrapper is None or not target.args:
                break
            guards.append(wrapper)
            target = target.args[0]
        label = keyword_value(node, "name")
        view = self._named(target, file) if not isinstance(target, ast.Call) else None
        urls.append(self._url(route if isinstance(route, str) else None, view, guards, constant_value(label) if label is not None else None,
                              file, node, regex=regex))

    def _read_include(self, target, file, route, urls, includes, routers):
        if isinstance(target, ast.Tuple) and target.elts:   # include((patterns, "app"), namespace="x")
            target = target.elts[0]
        text = self.facts.constant(target, file)
        if isinstance(text, str):
            path = self.project.path_of(text)
            if path is not None and isinstance(route, str):
                includes.append((route, path))
            return
        definition = self.project.resolve(target, file) if dotted_text(target) and not isinstance(target, ast.Call) else None
        if definition is not None and definition.kind == "module" and definition.file and isinstance(route, str):
            includes.append((route, definition.file))
            return
        self._read_patterns(target, file, route, urls, includes, routers)

    # ---------- signals, admin, tasks ----------
    @property
    def signals(self):
        """[SignalInfo] of @receiver(signal, sender=X) and signal.connect(function, sender=X)."""
        if self._signals is None:
            self._signals = []
            for file in self._files_with("receiver", ".connect(") if self.facts.used else ():
                for node in all_nodes(self.project.tree(file)):
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        for item in node.decorator_list:
                            if isinstance(item, ast.Call) and item.args and self.project.decorator_name(item, file) == "django.dispatch.receiver":
                                function = self.project.function_at(node, file)
                                many = item.args[0].elts if isinstance(item.args[0], (ast.List, ast.Tuple)) else [item.args[0]]
                                for signal in many:
                                    self._add_signal(function, signal, keyword_value(item, "sender"), file, node)
                    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "connect" and node.args:
                        self._add_connected(node, file)
        return self._signals

    def _add_connected(self, node, file):
        signal = self.project.type_of(node.func.value, file)
        definition = self.project.resolve(node.func.value, file) if dotted_text(node.func.value) else None
        library = definition is not None and definition.external and definition.name.startswith(("django.db.models.signals.", "django.core.signals."))
        if library or signal is not None and signal.kind == "instance" and signal.name in ("django.dispatch.Signal", "django.db.models.signals.ModelSignal"):
            function = self.project.function_info(self.project.resolve(node.args[0], file)) if dotted_text(node.args[0]) else None
            self._add_signal(function, node.func.value, keyword_value(node, "sender"), file, node)

    def _add_signal(self, function, signal, sender, file, node):
        model = self.model_named(sender, file) if sender is not None else None
        name = model.name if model is not None else self._named(sender, file) if sender is not None else None
        self._signals.append(SignalInfo(function=function, signal=self._named(signal, file), sender=name, file=file, line=node.lineno))

    @property
    def admin(self):
        """[AdminInfo] of @admin.register(Model) and site.register(Model, AdminClass)."""
        if self._admin is None:
            self._admin = []
            for file in self._files_with(".register(", "@register(") if self.facts.used else ():
                for node in all_nodes(self.project.tree(file)):
                    if isinstance(node, ast.ClassDef):
                        for item in node.decorator_list:
                            if isinstance(item, ast.Call) and self.project.decorator_name(item, file) == "django.contrib.admin.register":
                                info = self.project.class_info(node, file)
                                for model in item.args:
                                    self._add_admin(info, model, file, node)
                    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "register" and node.args:
                        self._add_registered(node, file)
            taken = self._unregistered() if self._admin else ()
            self._admin = [item for item in self._admin if not any(name == item.model and (file != item.file or line > item.line) for name, file, line in taken)]
        return self._admin

    def _unregistered(self):
        """(model, file, line) of site.unregister(Model): the classes registered above it, or in another file, may be gone."""
        found = set()
        for file in self._files_with(".unregister("):
            for node in all_nodes(self.project.tree(file)):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "unregister" and node.args:
                    for item in node.args[0].elts if isinstance(node.args[0], (ast.List, ast.Tuple)) else [node.args[0]]:
                        model = self.model_named(item, file) or self._model_by_text(item, file)
                        if model is not None:
                            found.add((model.name, file, node.lineno))
        return found

    def _add_registered(self, node, file):
        named = self._named(node.func.value, file)
        site = self.project.type_of(node.func.value, file)
        known = site is not None and site.kind == "instance" and self.project.is_subclass(site, "django.contrib.admin.AdminSite")
        if named != "django.contrib.admin.site" and not known:
            return
        definition = self.project.resolve(node.args[1], file) if len(node.args) > 1 and dotted_text(node.args[1]) else None
        info = self.project.class_info(definition) if definition is not None and definition.file else None
        for model in node.args[0].elts if isinstance(node.args[0], (ast.List, ast.Tuple)) else [node.args[0]]:
            self._add_admin(info, model, file, node)

    def _model_by_text(self, node, file):
        """Order = get_model("shop", "Order"), apps.get_model("shop.Order"): written in the call or once in the file."""
        definition = self.project.resolve(node, file) if isinstance(node, ast.Name) else None
        call = self.project.value_of(definition) if definition is not None and definition.kind == "constant" else node
        if not isinstance(call, ast.Call) or last_part(dotted_text(call.func) or "") != "get_model":
            return None
        texts = [constant_value(item) for item in call.args[:2] + [keyword_value(call, name) for name in ("app_label", "model_name") if keyword_value(call, name) is not None]]
        label = ".".join(texts) if texts and all(isinstance(text, str) for text in texts) else ""
        return self.facts.model_by_label(label) if label.count(".") == 1 else None

    def _add_admin(self, info, model, file, node):
        found = self.model_named(model, file) or self._model_by_text(model, file)
        self._admin.append(AdminInfo(cls=info, model=found.name if found is not None else self._named(model, file), file=file, line=node.lineno))

    @property
    def tasks(self):
        """[TaskInfo] of functions and classes that a background worker runs."""
        if self._tasks is None:
            self._tasks = []
            for file in self.project.passing(self.project.files):
                if not TASK_WORDS.search(self.project.source(file)) or self.project.tree(file) is None:
                    continue
                for node in all_nodes(self.project.tree(file)):
                    for item in node.decorator_list if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) else ():
                        kind = self._task_kind(item, file)
                        if kind is not None:
                            options = {word.arg: word.value for word in item.keywords if word.arg} if isinstance(item, ast.Call) else {}
                            name = constant_value(options["name"]) if "name" in options else None
                            self._tasks.append(TaskInfo(function=self.project.function_at(node, file), name=name, kind=kind, options=options,
                                                        file=file, line=node.lineno))
                            break
            for info in self.project.subclasses("celery.Task"):
                if "run" in info.methods:
                    attribute = info.attributes.get("name")
                    self._tasks.append(TaskInfo(cls=info, function=info.methods["run"], kind="celery", options={}, file=info.file, line=info.line,
                                                name=constant_value(attribute.value) if attribute is not None else None))
        return self._tasks

    def _task_kind(self, node, file):
        func = node.func if isinstance(node, ast.Call) else node
        name = self.project.decorator_name(node, file)
        if name in TASK_DECORATORS:
            return TASK_DECORATORS[name]
        if not isinstance(func, ast.Attribute) or func.attr not in ("task", "periodic_task", "db_task"):
            return None
        owner = self.project.type_of(func.value, file)   # @app.task of the Celery object of the project
        if owner is None or owner.kind != "instance":
            return None
        return next((kind for base, kind in TASK_OWNERS.items() if owner.name == base or self.project.is_subclass(owner, base)), None)
