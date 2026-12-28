"""Django facts of a project: settings, models with fields, relations and managers, and the types they give.

Part of the project model (model/api.py). Serializers, views, urls, signals and tasks: model/drf.py."""
import ast
import re

from raccode.model import library
from raccode.model.base import (
    BASE_MANAGER, MANAGER, MODEL, QUERYSET, Definition, ExternalClass, Record, SettingValue, TypeInfo, block_statements,
    builtin, constant_value, dotted_text, is_test_path, keyword_value, last_part, parameters_of, string_elements,
    target_names,
)

FIELD = "django.db.models.Field"
FOREIGN_KEY, ONE_TO_ONE = "django.db.models.ForeignKey", "django.db.models.OneToOneField"
MANY_TO_MANY = "django.db.models.ManyToManyField"
GENERIC_KEY = "django.contrib.contenttypes.fields.GenericForeignKey"
GENERIC_RELATION = "django.contrib.contenttypes.fields.GenericRelation"
KIND_BY_BASE = ((ONE_TO_ONE, "o2o"), (FOREIGN_KEY, "fk"), (MANY_TO_MANY, "m2m"), (GENERIC_RELATION, "generic"))
REVERSE_KIND = {"fk": "reverse_fk", "o2o": "reverse_o2o", "m2m": "reverse_m2m"}
VALUE_TYPES = {   # what an attribute of a loaded object holds
    "CharField": "str", "TextField": "str", "SlugField": "str", "EmailField": "str", "URLField": "str", "FilePathField": "str",
    "GenericIPAddressField": "str", "IPAddressField": "str", "AutoField": "int", "BigAutoField": "int", "SmallAutoField": "int",
    "IntegerField": "int", "BigIntegerField": "int", "SmallIntegerField": "int", "PositiveIntegerField": "int",
    "PositiveBigIntegerField": "int", "PositiveSmallIntegerField": "int", "BooleanField": "bool", "NullBooleanField": "bool",
    "FloatField": "float", "DecimalField": "decimal.Decimal", "DateTimeField": "datetime.datetime", "DateField": "datetime.date",
    "TimeField": "datetime.time", "DurationField": "datetime.timedelta", "UUIDField": "uuid.UUID",
    "FileField": "django.db.models.fields.files.FieldFile", "ImageField": "django.db.models.fields.files.ImageFieldFile"}
DEFAULT_LENGTH = {"SlugField": 50, "EmailField": 254, "URLField": 200, "FileField": 100, "ImageField": 100, "FilePathField": 100}
CHANGES_VALUE = {"from_db_value", "to_python", "contribute_to_class", "descriptor_class", "attr_class", "__get__", "value_from_object"}
CLASS_EXCEPTIONS = {"DoesNotExist": "django.core.exceptions.ObjectDoesNotExist",
                    "MultipleObjectsReturned": "django.core.exceptions.MultipleObjectsReturned"}
SETTINGS_MARKS = {"INSTALLED_APPS", "ROOT_URLCONF", "MIDDLEWARE", "DATABASES", "REST_FRAMEWORK", "AUTH_USER_MODEL", "TEMPLATES"}
ONLY_SETTINGS = {"REST_FRAMEWORK", "AUTH_USER_MODEL", "ROOT_URLCONF", "DEFAULT_AUTO_FIELD", "INSTALLED_APPS", "MIDDLEWARE"}   # in any file
SETTINGS_MODULE = re.compile(r"DJANGO_SETTINGS_MODULE[\"']?\s*[,\]=)]+\s*[\"']([\w.]+)[\"']")
DJANGO_MODELS = {"contenttypes.contenttype": "django.contrib.contenttypes.models.ContentType", "auth.group": "django.contrib.auth.models.Group",
                 "auth.permission": "django.contrib.auth.models.Permission", "sites.site": "django.contrib.sites.models.Site",
                 "sessions.session": "django.contrib.sessions.models.Session", "admin.logentry": "django.contrib.admin.models.LogEntry"}
FIELD_LIKE = re.compile(r"(Field|ForeignKey|ParentalKey)$")


class FieldInfo(Record):
    """A model field. type: name of the Django field class it is or inherits from («CharField»), None when it is not known.
    null, blank, unique, db_index: True, False, or None when the class of the field may set it itself."""
    __slots__ = ("name", "type", "class_name", "null", "blank", "has_default", "default", "choices", "unique", "db_index", "max_length",
                 "primary_key", "auto", "file", "line", "node", "model", "cls", "keywords")

    @property
    def is_relation(self):
        return self.type in ("ForeignKey", "OneToOneField", "ManyToManyField")


class RelationInfo(Record):
    """kind: fk, o2o, m2m, generic, reverse_fk, reverse_o2o, reverse_m2m. target: dotted model or None. many: gives a manager."""
    __slots__ = ("name", "kind", "target", "many", "null", "on_delete", "related_name", "related_query_name", "through", "field", "model")

    @property
    def forward(self):
        return not self.kind.startswith("reverse_")


class ModelInfo:
    """A model class of the project."""

    def __init__(self, facts, cls):
        self._facts, self.cls, self.name = facts, cls, cls.name
        self.unknown_base = cls.unknown_base
        self._meta = self._fields = self._own = self._managers = self._relations = self._opened = None

    def __repr__(self):
        return "ModelInfo({})".format(self.name)

    @property
    def short_name(self):
        return self.cls.short_name

    # ---- Meta ----
    @property
    def meta(self):
        """{option: node} of class Meta: own, or of the nearest abstract parent when the class has none."""
        if self._meta is None:
            self._meta = {}
            own = self._facts.meta_class(self.cls)
            if own is not None:
                self._meta = {name: item.value for name, item in own.attributes.items() if not item.in_init}
            else:
                for parent in self.parents:
                    if parent.abstract:
                        self._meta = {name: value for name, value in parent.meta.items() if name != "abstract"}
                        break
        return self._meta

    def _own_flag(self, option):
        own = self._facts.meta_class(self.cls)
        attribute = own.own_attributes.get(option) if own is not None else None
        return attribute is not None and constant_value(attribute.value) is True

    @property
    def db_table(self):
        """Name of the table; None when it is computed."""
        if "db_table" in self.meta:
            name = constant_value(self.meta["db_table"])
            return name if isinstance(name, str) else None
        return "{}_{}".format(self.app_label, self.short_name.lower())

    @property
    def abstract(self):
        return self._own_flag("abstract")

    @property
    def proxy(self):
        return self._own_flag("proxy")

    @property
    def parents(self):
        """[ModelInfo] of the project models above this one, nearest first."""
        return [found for found in (self._facts.model_of_class(item) for item in self.cls.mro[1:]
                                    if not isinstance(item, ExternalClass)) if found is not None]

    @property
    def app_label(self):
        return constant_value(self.meta.get("app_label")) or self._facts.app_label(self.cls.file)

    @property
    def ordering(self):
        return self.meta.get("ordering")

    # ---- fields ----
    @property
    def own_fields(self):
        if self._own is None:
            self._own = self._facts.read_fields(self)
        return self._own

    @property
    def fields(self):
        """{name: FieldInfo}: own fields, those of the parents, the implicit id."""
        if self._fields is None:
            found = {}
            for parent in reversed(self.parents):
                found.update(parent.own_fields)
            found.update(self.own_fields)
            hidden = {name for name, item in self.cls.own_attributes.items() if constant_value(item.value, "") is None}
            found = {name: field for name, field in found.items() if name not in hidden or name in self.own_fields}
            if not any(field.primary_key for field in found.values()) and not self.unknown_base:
                automatic = self._facts.automatic_key(self)
                found = {"id": None, **found}   # Django puts it first
                found["id"] = FieldInfo(name="id", type=automatic, class_name="django.db.models." + automatic, null=False, blank=True,
                                        has_default=False, unique=True, db_index=True, primary_key=True, auto=True, model=self,
                                        file=self.cls.file, line=self.cls.line, keywords={})
            self._fields = found
        return self._fields

    @property
    def primary_key(self):
        return next((field for field in self.fields.values() if field.primary_key), None)

    # ---- relations ----
    @property
    def relations(self):
        """{name: RelationInfo}: forward ones and the accessors other models give this one. Kept as long as the model is; nobody changes it."""
        if self._relations is not None:
            return self._relations
        found = {}
        for item in reversed([self] + self.parents):
            found.update(self._facts.reverse_relations.get(item.cls.key, {}))
        for name, field in self.fields.items():
            relation = self._facts.relation_of(field, self)
            if relation is not None:
                found[name] = relation
        if self._facts.has_all_reverse:   # asked while the accessors are being collected: the answer has only a part of them
            self._relations = found
        return found

    # ---- managers ----
    @property
    def managers(self):
        """{name: TypeInfo of kind manager}, inherited ones too, in the order they are declared; objects when there is none."""
        if self._managers is None:
            row = TypeInfo("instance", self.name, source="field", definition=self.cls.definition)
            found = {}
            for item in [self] + self.parents:
                for name, classes in self._facts.own_managers(item.cls).items():
                    if name not in found:
                        found[name] = self._facts.manager_type(classes, row)
            if not found and not self.unknown_base and not self.unknown_manager:
                found["objects"] = TypeInfo("manager", MANAGER, (row,), source="field")
            self._managers = found
        return self._managers

    @property
    def unknown_manager(self):
        """«objects» of the class body is something the model cannot read: a function call, a manager of an unknown library."""
        return any("objects" in item.cls.own_attributes and "objects" not in self._facts.own_managers(item.cls) for item in [self] + self.parents)

    @property
    def default_manager(self):
        if self.unknown_manager:
            return None
        named = constant_value(self.meta.get("default_manager_name"))
        return self.managers.get(named) if named else next(iter(self.managers.values()), None)

    # ---- constraints ----
    def _items_of(self, option):
        """([(node, file)], True when all of them are known) of a list in class Meta, however it is put together: a constant, a sum, *Base.Meta.constraints."""
        if self._opened is None:
            self._opened = {}
        if option not in self._opened:
            holder = next((item for item in [self] + self.parents if self._facts.meta_class(item.cls) is not None), None)
            attribute = self._facts.meta_class(holder.cls).attributes.get(option) if holder is not None and option in self.meta else None
            if attribute is None:
                self._opened[option] = [], True
            elif attribute.value is None:   # branches or the body of the class change it
                self._opened[option] = [], False
            else:
                self._opened[option] = self._facts.items_of(attribute.value, attribute.file or holder.cls.file)
        return self._opened[option]

    @property
    def constraints(self):
        return [node for node, _file in self._items_of("constraints")[0]]

    @property
    def has_unread_rules(self):
        """A part of the constraints or of unique_together is made by code that cannot be read here: nobody can say that a unique rule is missing."""
        return not (self._items_of("constraints")[1] and self._items_of("unique_together")[1])

    @property
    def unique_together(self):
        """[(field, ...)] of Meta.unique_together, also written as one flat tuple."""
        items, texts = self._items_of("unique_together")[0], []
        for node, file in items:
            text = self._facts.constant(node, file)
            texts.append(text if isinstance(text, str) else None)
        if texts and None not in texts:
            return [tuple(map(self.field_called, texts))]
        return [tuple(map(self.field_called, names)) for names in (self.texts_of(node, file) for node, file in items) if names]

    def texts_of(self, node, file=None):
        """Names of fields in a list, constants of the project too: unique_together = (FIELD_APP, FIELD_USER)."""
        texts = string_elements(node)
        if texts is None and node is not None:
            items, is_known = self._facts.items_of(node, file or self.cls.file)
            found = [self._facts.constant(item, place) for item, place in items] if is_known else [None]
            texts = found if all(isinstance(text, str) for text in found) else None
        return texts

    def field_called(self, name):
        """The field a name in a query, a constraint or a call means: owner, owner_id, owner__id, owner__pk and owner__exact are one, pk is the key. Another
        name stays as it is (owner__email, created__lt ask for something else)."""
        name = name.removesuffix("__exact")
        if name == "pk" and self.primary_key is not None:
            return self.primary_key.name
        for ending in ("_id", "__id", "__pk"):
            field = self.fields.get(name.removesuffix(ending)) if name.endswith(ending) and name not in self.fields else None
            if field is not None and field.is_relation:
                return field.name
        return name

    def names_in_rule(self, node, file=None):
        """Fields of UniqueConstraint(fields=["owner", "name"]) and of UniqueConstraint("owner", F("name")), None when an expression changes a value."""
        fields = keyword_value(node, "fields")
        if fields is not None:
            names = self.texts_of(fields, file)
        else:
            plain = [item.args[0] if isinstance(item, ast.Call) and last_part(dotted_text(item.func) or "") == "F" and len(item.args) == 1 else item for item in node.args]
            names = [constant_value(item) for item in plain]
        return tuple(map(self.field_called, names)) if names and all(isinstance(name, str) for name in names) else None

    @property
    def unique_sets(self):
        """[(field, ...)] that no two rows share, whatever the rows are: conditional constraints are left out."""
        found = [(field.name,) for field in self.fields.values() if field.unique]
        found.extend(self.unique_together)
        for node, file in self._items_of("constraints")[0]:
            if isinstance(node, ast.Call) and last_part(dotted_text(node.func) or "") == "UniqueConstraint" and keyword_value(node, "condition") is None:
                names = self.names_in_rule(node, file)
                if names:
                    found.append(names)
        return found


class DjangoFacts:
    def __init__(self, model):
        self.project = model
        self._models = self._by_label = self._settings_files = self._reverse = self._manager_models = self._rest = None
        self._labels, self._class_managers, self._user, self._used = {}, {}, "?", None
        self._elsewhere, self.has_all_reverse, self._unknown_settings = None, False, {}

    # ---------- settings ----------
    @property
    def used(self):
        if self._used is None:
            self._used = any(module.split(".")[0] in ("django", "rest_framework")
                             for summary in self.project.project.summaries.values() for module in summary["m"])
        return self._used

    @property
    def settings_files(self):
        """Files of the settings: named in DJANGO_SETTINGS_MODULE, or with several names only settings have."""
        if self._settings_files is None:
            found = []
            for file in self.project.files:
                names = self.project.project.summary(file)["n"]
                if len(SETTINGS_MARKS.intersection(names)) >= 2 or "settings" in file and SETTINGS_MARKS.intersection(names):
                    found.append(file)
                if last_part(file[:-3].replace("/", ".")) in ("manage", "wsgi", "asgi", "celery", "conftest"):
                    for module in SETTINGS_MODULE.findall(self.project.source(file)):
                        path = self.project.modules.find(module, file)[0]
                        if path:
                            found.append(path)
            pending = found = list(dict.fromkeys(found))
            while pending:   # production.py: from .base import *
                pending = [file for file in self.project.files if file not in found and not is_test_path(file)
                           and any(self.project.modules.relative(module, level, file)[0] in pending if level
                                   else self.project.modules.find(module, file)[0] in pending
                                   for module, level in self.project.project.summary(file)["s"])]
                found = found + pending
            self._settings_files = found
        return self._settings_files

    @property
    def settings_elsewhere(self):
        """A settings file takes names out of a file that is not in the project: from .local_settings import *."""
        if self._elsewhere is None:
            self._elsewhere = any(self._is_missing(module, level, file) for file in self.settings_files if not is_test_path(file)
                                  for module, level in self.project.project.summary(file)["s"])
        return self._elsewhere

    def _is_missing(self, module, level, file):
        path, folder = self.project.modules.relative(module, level, file) if level else self.project.modules.find(module, file)
        return path is None and folder is None and (bool(level) or not self.project.modules.in_stdlib(module.split(".")))

    def setting(self, name):
        """[SettingValue] of every top-level assignment of the setting."""
        found, files = [], list(self.settings_files)
        if name in ONLY_SETTINGS:   # settings split into parts
            files += [file for file in self.project.files if name in self.project.project.summary(file)["n"] and not is_test_path(file)]
        for file in dict.fromkeys(files):
            if name not in self.project.project.summary(file)["n"]:
                continue
            tree = self.project.tree(file)
            for statement in block_statements(tree.body) if tree is not None else ():
                if isinstance(statement, (ast.Assign, ast.AnnAssign)) and statement.value is not None:
                    targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
                    if any(name in target_names(target) for target in targets):
                        found.append(SettingValue(node=statement.value, file=file, line=statement.lineno))
        return found

    def setting_unknown(self, name, key=None):
        """True when setting(name) may not be all: the settings are not in the project, or code changes the value later.
        key: only changes of this key of a dictionary count."""
        known = self._unknown_settings.get((name, key))
        if known is None:
            known = self._unknown_settings[name, key] = self._is_setting_unknown(name, key)
        return known

    def _is_setting_unknown(self, name, key):
        if not any("INSTALLED_APPS" in self.project.project.summary(file)["n"] for file in self.settings_files if not is_test_path(file)):
            return True
        change = re.compile(r"(?<![\w.])" + name + r"(?:\s*\[\s*([\"']\w+[\"'])?[^\]\n]*\]\s*=(?!=)|\.(?:update|setdefault|pop|clear)\(|\s*[|+]=|\s*=(?!=))")
        for file in self.project.files:
            if is_test_path(file) or name not in self.project.source(file):
                continue
            listed = name in self.project.project.summary(file)["n"]
            for match in change.finditer(self.project.source(file)):
                if match.group(1) and key is not None and match.group(1)[1:-1] != key:
                    continue
                plain = re.match(name + r"\s*=", match.group())
                if not plain or not listed:   # the plain assignments of the module are in setting()
                    return True
        return False

    def setting_text(self, name):
        """Text of a setting when all settings files agree on one literal."""
        values = {constant_value(item.node) for item in self.setting(name)}
        return values.pop() if len(values) == 1 else None

    @property
    def user_model(self):
        """Dotted name of the model of AUTH_USER_MODEL; the one of Django when it is not set; None when it is not known."""
        if self._user == "?":
            self._user = None
            if not self.setting("AUTH_USER_MODEL"):
                self._user = "django.contrib.auth.models.User" if self.used and not self.setting_unknown("AUTH_USER_MODEL") else None
            else:
                text = self.setting_text("AUTH_USER_MODEL")
                found = self.model_by_label(text) if isinstance(text, str) else None
                if found is not None:
                    self._user = found.name
                elif text == "auth.User":
                    self._user = "django.contrib.auth.models.User"
        return self._user

    def automatic_key(self, info):
        """Class of the id Django adds itself: of the application, else of the settings."""
        config = self._config_of(info.cls.file)
        attribute = config.attributes.get("default_auto_field") if config is not None else None
        text = constant_value(attribute.value) if attribute is not None else self.setting_text("DEFAULT_AUTO_FIELD")
        return last_part(text) if isinstance(text, str) and last_part(text) in VALUE_TYPES else "AutoField"

    def _config_of(self, file):
        """AppConfig class of the nearest apps.py above a file."""
        parts = file.split("/")[:-1]
        for count in range(len(parts), 0, -1):
            path = "/".join(parts[:count] + ["apps.py"])
            if path in self.project.project.summaries:
                for qualname in self.project.project.summary(path)["c"]:
                    info = self.project.class_by_name(path, qualname)
                    if self.project.is_subclass(info, "django.apps.AppConfig"):
                        return info
        return None

    def app_label(self, file):
        """Label of the application a file belongs to: of the nearest apps.py, else the folder that holds the models."""
        parts = file.split("/")[:-1]
        key = tuple(parts)
        if key not in self._labels:
            label = None
            for count in range(len(parts), 0, -1):
                path = "/".join(parts[:count] + ["apps.py"])
                if path in self.project.project.summaries:
                    label = self._label_of_config(path)
                    if label:
                        break
            if not label:
                label = parts[parts.index("models") - 1] if "models" in parts[1:] else parts[-1] if parts else ""
            self._labels[key] = label
        return self._labels[key]

    def _label_of_config(self, path):
        for qualname in self.project.project.summary(path)["c"]:
            info = self.project.class_by_name(path, qualname)
            if self.project.is_subclass(info, "django.apps.AppConfig"):
                for option in ("label", "name"):
                    attribute = info.attributes.get(option)
                    text = constant_value(attribute.value) if attribute is not None else None
                    if isinstance(text, str):
                        return last_part(text)
        return None

    # ---------- models ----------
    def _read_models(self):
        self._models = {}
        for file in self.project.files:
            summary = self.project.project.summary(file)
            if "/migrations/" in "/" + file:
                continue
            uses_fields = any(module.startswith(("django.db", "django.contrib.gis.db")) for module in summary["m"])
            for qualname, entry in summary["c"].items():
                info = self.project.class_by_name(file, qualname)
                if self.project.is_subclass(info, MODEL) or uses_fields and entry[1] and info.unknown_base and self._declares_fields(info):
                    self._models[info.key] = ModelInfo(self, info)

    def _declares_fields(self, info):
        """A class with an unknown base whose body holds fields of django.db.models: its base is a model."""
        if any(self.project.is_subclass(info, name) for name in ("django.forms.Form", FIELD, "django.db.migrations.Migration")):
            return False
        for attribute in info.own_attributes.values():
            if not attribute.in_init and isinstance(attribute.value, ast.Call):
                name, cls = self.field_class(attribute.value, info)
                if name is not None and cls is not None and name.startswith("django.db.models."):
                    return True
        return False

    @property
    def by_key(self):
        if self._models is None:
            self._read_models()
        return self._models

    @property
    def models(self):
        """{dotted name: ModelInfo}, abstract ones too."""
        return {info.name: info for info in self.by_key.values()}

    def model_of_class(self, info):
        return self.by_key.get(info.key) if info is not None and not isinstance(info, ExternalClass) else None

    def model(self, target):
        """ModelInfo of a dotted name, ClassInfo, Definition or TypeInfo (instance, class, queryset, manager)."""
        if isinstance(target, ModelInfo):
            return target
        if isinstance(target, TypeInfo) and target.kind in ("queryset", "manager"):
            target = target.params[0] if target.params else None
        info = self.project.class_info(target) if target is not None else None
        return self.model_of_class(info)

    def model_by_label(self, text, file=None):
        """ModelInfo of «app.Model» or, inside an application, «Model»."""
        if self._by_label is None:
            self._by_label = {}
            for info in self.by_key.values():
                self._by_label.setdefault((info.app_label.lower(), info.short_name.lower()), []).append(info)
        label, _dot, name = text.rpartition(".")
        if not label:
            label = self.app_label(file) if file else ""
        found = self._by_label.get((last_part(label).lower(), name.lower()), [])
        return found[0] if len(found) == 1 else None

    def meta_class(self, info):
        return self.project.class_by_name(info.file, info.qualname + ".Meta")

    # ---------- fields ----------
    def field_class(self, call, info):
        """(name of the Django field class, resolved name of the called class) of a field in a class body. The first is None for a
        field class that is not known; (None, None): the call is not a field."""
        definition = self.project.resolve(call.func, info.file) if dotted_text(call.func) else None
        if definition is None or definition.ambiguous:
            return None, None
        project = self.project.class_info(definition) if definition.file else None
        names = [item.name for item in project.mro if isinstance(item, ExternalClass)] if project is not None \
            else library.mro(definition.name) if definition.external else []
        if FIELD in names or GENERIC_KEY in names or GENERIC_RELATION in names or MANY_TO_MANY in names:
            nearest = next(name for name in names if last_part(name) in VALUE_TYPES or FIELD_LIKE.search(name) or name == GENERIC_RELATION
                           or name == FIELD)
            return nearest, definition.name
        unknown = definition.kind == "unknown" or project is not None and project.unknown_base
        if unknown and FIELD_LIKE.search(definition.name) and "forms" not in definition.name and "serializers" not in definition.name:
            return None, definition.name
        return None, None

    def read_fields(self, info):
        """{name: FieldInfo} of the fields in the body of a model class."""
        found = {}
        for name, attribute in info.cls.own_attributes.items():
            if attribute.in_init:
                continue
            calls = [attribute.value] if not attribute.computed else [value for value, function, _statement in attribute.assignments if function is None]
            if not calls or not all(isinstance(call, ast.Call) for call in calls):
                continue
            classes = {self.field_class(call, info.cls) for call in calls}
            base, class_name = classes.pop()
            if class_name is None or classes:
                continue
            said = keyword_value(calls[0], "name")   # created = DateTimeField(name="date"), or name=Names.DATE: the field is "date"
            if said is not None and not isinstance(said, ast.Constant):
                said = self.project.value_of(self.project.resolve(said, info.cls.file)) if dotted_text(said) else None
            given = constant_value(said, None) if said is not None else None
            name = given if isinstance(given, str) and given else name
            found[name] = field = self._field(info, name, calls[0], base, class_name, attribute.line)
            for call in calls[1:]:   # branches of the class body: only what they agree on is known
                other = self._field(info, name, call, base, class_name, attribute.line)
                for option in ("null", "blank", "has_default", "unique", "db_index", "max_length"):
                    if getattr(field, option) != getattr(other, option):
                        setattr(field, option, None)
        return found

    def _field(self, info, name, call, base, class_name, line):
        kind = last_part(base) if base else None
        options = {keyword.arg: keyword.value for keyword in call.keywords if keyword.arg}
        cls = self.project.class_info(class_name)
        forced, uncertain = self._options_of_class(cls) if cls is not None else ({}, set())
        spread = any(keyword.arg is None for keyword in call.keywords)

        def flag(option, default):
            if option in forced:
                return forced[option]
            if option in options:
                value = self.constant(options[option], info.cls.file)
                return value if isinstance(value, bool) else None
            return None if spread or base is None or option in uncertain else default

        if kind == "GenericRelation":   # its constructor sets both itself
            forced = {**forced, "null": True, "blank": True}
        primary, one = flag("primary_key", False), kind == "OneToOneField"
        length = self.constant(options["max_length"], info.cls.file) if "max_length" in options else forced.get(
            "max_length", None if spread or "max_length" in uncertain else DEFAULT_LENGTH.get(kind))
        automatic = any(flag(option, False) for option in ("auto_now", "auto_now_add")) or kind in ("AutoField", "BigAutoField", "SmallAutoField")
        return FieldInfo(
            name=name, type=kind, class_name=class_name, cls=cls, null=flag("null", kind == "NullBooleanField"), blank=flag("blank", automatic),
            has_default="default" in options or "db_default" in options or "default" in forced, default=options.get("default"),
            choices=options.get("choices"), unique=True if primary or one else flag("unique", False),
            db_index=True if primary or one or options.get("unique") is not None and flag("unique", False)
            else flag("db_index", kind in ("ForeignKey", "SlugField")),
            max_length=length if isinstance(length, int) else None, primary_key=bool(primary), auto=automatic, file=info.cls.file, line=line,
            node=call, model=info, keywords=options)

    def _options_of_class(self, cls):
        """({option: constant the class sets itself}, {options it touches in another way}) of a project field class."""
        forced, uncertain = {}, set()
        for item in cls.mro:
            method = item.own_methods.get("__init__") if not isinstance(item, ExternalClass) else None
            if method is None:
                continue
            for parameter in parameters_of(method.node):
                if parameter.default is not None:
                    forced.setdefault(parameter.name, constant_value(parameter.default, "?"))
                elif parameter.kind != "kwarg" and parameter.name != "self":
                    uncertain.add(parameter.name)
            for node in ast.walk(method.node):
                option = value = None
                if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Subscript):
                    option, value = constant_value(node.targets[0].slice), node.value
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    if node.func.attr == "setdefault" and len(node.args) == 2:
                        option, value = constant_value(node.args[0]), node.args[1]
                    elif node.func.attr == "__init__":
                        for keyword in node.keywords:
                            if keyword.arg and not (isinstance(keyword.value, ast.Name) and keyword.value.id == keyword.arg):
                                forced[keyword.arg] = constant_value(keyword.value, "?")
                elif isinstance(node, ast.Call) and dotted_text(node.func) == "dict" or isinstance(node, ast.Dict):
                    keys = [keyword.arg for keyword in node.keywords] if isinstance(node, ast.Call) else map(constant_value, node.keys)
                    uncertain.update(key for key in keys if isinstance(key, str))
                if isinstance(option, str):
                    forced[option] = constant_value(value, "?")
        uncertain |= {option for option, value in forced.items() if value == "?"}
        return {option: value for option, value in forced.items() if value != "?"}, uncertain

    def constant(self, node, file, depth=0):
        """Value of a literal or of the name of one constant; None when it is not known."""
        if isinstance(node, ast.Constant):
            return node.value
        definition = self.project.resolve(node, file) if depth < 4 and dotted_text(node) else None
        value = self.project.value_of(definition)
        return self.constant(value, definition.file, depth + 1) if value is not None else None

    def items_of(self, node, file, depth=0):
        """([(item, file)], True when nothing is left out) of a list, tuple or set that code puts together: a name of a constant, Base.Meta.constraints, a + b,
        [*a, b], list(a). An item that is a name stands for its value."""
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            found, is_known = [], True
            for item in node.elts:
                if isinstance(item, ast.Starred):
                    inner, whole = self.items_of(item.value, file, depth)
                    found += inner
                    is_known = is_known and whole
                    continue
                value, place = self._value_behind(item, file)
                found.append((value, place))
                is_known = is_known and not (isinstance(value, ast.Call) and self._is_made_here(value, place)) and not dotted_text(value)
            return found, is_known
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left, right = self.items_of(node.left, file, depth), self.items_of(node.right, file, depth)
            return left[0] + right[0], left[1] and right[1]
        if isinstance(node, ast.Call) and dotted_text(node.func) in ("list", "tuple", "set") and len(node.args) < 2 and not node.keywords:
            return self.items_of(node.args[0], file, depth) if node.args else ([], True)
        value, place = self._value_behind(node, file)
        return self.items_of(value, place, depth + 1) if value is not node and depth < 4 else ([], False)

    def _value_behind(self, node, file):
        """(value, its file) of the name of a constant or of an attribute of a class, else the node itself."""
        definition = self.project.resolve(node, file) if dotted_text(node) else None
        value = self.project.value_of(definition)
        return (value, definition.file) if value is not None else (node, file)

    def _is_made_here(self, call, file):
        """one_name("owner"): a function of the project gives the item."""
        definition = self.project.resolve(call.func, file) if dotted_text(call.func) else None
        return definition is None or definition.kind == "function"

    # ---------- relations ----------
    def relation_of(self, field, owner=None):
        """RelationInfo of a forward relation field, None for another field. owner: the model that has the field, when it
        inherits it from an abstract one."""
        owner = owner or field.model
        definition = library.mro("django.db.models." + field.type) if field.type else []
        kind = next((kind for base, kind in KIND_BY_BASE if base in definition or last_part(base) == field.type), None)
        if kind is None:
            return None
        call, options = field.node, field.keywords or {}
        first = 1 if kind in ("fk", "o2o") else None
        target = self._target(options.get("to") or (call.args[0] if call.args else None), field, owner)
        deleted = options.get("on_delete") or (call.args[first] if first and len(call.args) > first else None)
        through = options.get("through")
        if target is None and kind == "m2m" and self._is_tags(field):
            between = self.model(self._target(through, field, owner)) if through is not None else None
            tag = between.fields.get("tag") if between is not None else None
            target = self.relation_of(tag, between).target if tag is not None else "taggit.models.Tag" if through is None else None
        return RelationInfo(
            name=field.name, kind=kind, target=target, many=kind in ("m2m", "generic"), null=field.null, field=field, model=owner,
            on_delete=last_part(dotted_text(deleted.func if isinstance(deleted, ast.Call) else deleted) or "") or None if deleted is not None else None,
            related_name=self._related_text(options.get("related_name"), field),
            related_query_name=self._related_text(options.get("related_query_name"), field),
            through=self._target(through, field, owner) if through is not None else None)

    def _is_tags(self, field):
        """TaggableManager of django-taggit: the tag model is the one of the through model."""
        names = [item.name for item in field.cls.mro] if field.cls is not None else library.mro(library.canonical(field.class_name))
        return "taggit.managers.TaggableManager" in names

    def _relative_model(self, text, owner):
        """«Category» means the one of the application of the model that has the field; for an abstract model its children say which."""
        if "." in text or not owner.abstract:
            return self.model_by_label(text, owner.cls.file)
        places = [owner.cls.file] + [item.file for item in self.project.subclasses(owner.cls)]
        found = {self.model_by_label(text, file) for file in places}
        return found.pop() if len(found) == 1 else None

    def _related_text(self, node, field):
        text = self.constant(node, field.file) if node is not None else None
        return text if isinstance(text, str) else None

    def _target(self, node, field, owner):
        """Dotted name of the model a relation points to."""
        file = field.file
        if node is None:
            return None
        if isinstance(node, ast.Call):
            called = self.project.resolve(node.func, file)
            return self.user_model if called is not None and called.name == "django.contrib.auth.get_user_model" else None
        text = constant_value(node)
        if text is None:
            dotted = dotted_text(node) or ""
            if last_part(dotted) == "AUTH_USER_MODEL":
                return self.user_model
            definition = self.project.resolve(node, file)
            if definition is None:
                return None
            if definition.kind in ("class", "unknown"):
                return definition.name
            text = self.constant(node, file)
            if text is None and definition.kind == "constant":
                value = self.project.value_of(definition)
                return self._target(value, field, owner) if value is not None and not isinstance(value, (ast.Name, ast.Attribute)) else None
        if not isinstance(text, str):
            return None
        if text == "self":
            return owner.name if not owner.abstract else None
        found = self._relative_model(text, owner)
        if found is not None:
            return found.name
        if text == "auth.User":
            return self.user_model
        return DJANGO_MODELS.get(text.lower())

    @property
    def reverse_relations(self):
        """{class key: {accessor: RelationInfo}} that the relation fields of all models put on their targets."""
        if self._reverse is None:
            self._reverse = {}
            for info in list(self.by_key.values()):
                if info.abstract or info.proxy:
                    continue
                concrete = [parent for parent in info.parents if not parent.abstract]
                inherited = {name for parent in concrete for name in parent.fields}
                for name, field in info.fields.items():
                    if name in inherited and name not in info.own_fields:
                        continue
                    self._add_reverse(info, field)
            self.has_all_reverse = True
        return self._reverse

    def _add_reverse(self, info, field):
        relation = self.relation_of(field, info)
        if relation is None or relation.kind == "generic":
            return
        target = self.model(relation.target) if relation.target else None
        if target is None or relation.kind == "m2m" and target is info and constant_value(field.keywords.get("symmetrical"), True):
            return
        given = field.keywords.get("related_name")
        name = relation.related_name if given is not None else constant_value(info.meta.get("default_related_name"))
        if given is not None and name is None or name and name.endswith("+"):
            return
        lower = info.short_name.lower()
        name = name or (lower if relation.kind == "o2o" else lower + "_set")
        name = name.replace("%(class)s", lower).replace("%(model_name)s", lower).replace("%(app_label)s", info.app_label.lower())
        self._reverse.setdefault(target.cls.key, {})[name] = RelationInfo(
            name=name, kind=REVERSE_KIND[relation.kind], target=info.name, many=relation.kind != "o2o", null=relation.kind == "o2o",
            on_delete=relation.on_delete, related_name=relation.related_name, through=relation.through, field=field, model=target,
            related_query_name=relation.related_query_name or (name if relation.related_name or info.meta.get("default_related_name") is not None else lower))

    def path(self, target, lookup):
        """[FieldInfo or RelationInfo] along «order__user__email»; None when some part is not known. A lookup at the end
        (__gte, __in) must be cut off before."""
        info, found = self.model(target), []
        for part in lookup.split("__"):
            if info is None:
                return None
            relations = info.relations
            by_query = {item.related_query_name: item for item in relations.values() if not item.forward}
            relation = relations.get(part) if part in relations and relations[part].forward else by_query.get(part)
            if relation is not None:
                found.append(relation)
                info = self.model(relation.target) if relation.target else None
                continue
            field = info.primary_key if part == "pk" else info.fields.get(part) or (
                info.fields.get(part[:-3]) if part.endswith("_id") else None)
            if field is None:
                return None
            found.append(field)
            info = None
        return found

    # ---------- managers ----------
    def own_managers(self, info):
        """{name: [ClassInfo or ExternalClass]} of the managers in a class body: the manager class first, then the queryset class it
        was made from. Read from the code without types: the type engine asks this question itself."""
        if info.key not in self._class_managers:
            found = {}
            for name, attribute in info.own_attributes.items():
                if not attribute.in_init and isinstance(attribute.value, ast.Call):
                    classes = self._manager_classes(attribute.value, info.file)
                    if classes:
                        found[name] = classes
            self._class_managers[info.key] = found
        return self._class_managers[info.key]

    def _manager_classes(self, call, file, depth=0):
        func = call.func
        if isinstance(func, ast.Call):   # Manager.from_queryset(OrderQuerySet)()
            return self._from_queryset(func, file)
        if isinstance(func, ast.Attribute) and func.attr == "as_manager":
            made = self._class_at(func.value, file)
            return [made] if made is not None and self.project.is_subclass(made, QUERYSET) else []
        found = self._class_at(func, file)
        if found is not None:
            return [found] if self.project.is_subclass(found, BASE_MANAGER) else []
        definition = self.project.resolve(func, file) if dotted_text(func) else None
        if definition is not None and definition.kind == "constant" and depth < 2:   # OrderManager = Manager.from_queryset(...)
            value = self.project.value_of(definition)
            return self._from_queryset(value, definition.file) if isinstance(value, ast.Call) else []
        return []

    def _from_queryset(self, call, file):
        if not (isinstance(call.func, ast.Attribute) and call.func.attr == "from_queryset" and call.args):
            return []
        manager, rows = self._class_at(call.func.value, file), self._class_at(call.args[0], file)
        if manager is None or rows is None or not self.project.is_subclass(rows, QUERYSET):
            return []
        return [manager, rows] if not isinstance(manager, ExternalClass) else [rows]

    def _class_at(self, node, file):
        definition = self.project.resolve(node, file) if dotted_text(node) else None
        if definition is None or definition.kind not in ("class", "unknown") or definition.ambiguous:
            return None
        return self.project.class_of_definition(definition)

    @staticmethod
    def manager_type(classes, row):
        first = classes[0]
        if isinstance(first, ExternalClass):
            return TypeInfo("manager", first.name, (row,), source="field",
                            definition=Definition(kind="class", name=first.name, external=first.name.split(".")[0]))
        return TypeInfo("manager", first.name, (row,), source="field", definition=first.definition)

    def models_of_manager(self, info):
        """[ClassInfo] of the models that use a manager or queryset class, itself or a subclass of it."""
        if self._manager_models is None:
            self._manager_models = {}
            for item in self.by_key.values():
                for classes in self.own_managers(item.cls).values():
                    for cls in classes:
                        for above in cls.mro if not isinstance(cls, ExternalClass) else ():
                            if not isinstance(above, ExternalClass):
                                self._manager_models.setdefault(above.key, {})[item.cls.key] = item.cls
        return list(self._manager_models.get(info.key, {}).values())

    # ---------- types ----------
    def member_type(self, receiver, info, name):
        """Type of object.name for a field, a relation or a manager; False: such a member with an unknown type; None: no answer
        here, the class is read as any other."""
        model = self.model_of_class(info)
        if model is None:
            return self._view_member(info, name)
        owner, member = info.find(name)
        if owner is not None and hasattr(member, "is_property"):
            return None   # a method or property of this name
        if name == "pk":
            return self.value_type(model.primary_key) or False
        if name in model.fields:
            return self.value_type(model.fields[name], model) or False
        relation = model.relations.get(name)
        if relation is not None:
            return self._related(relation) or False
        base = model.fields.get(name[:-3]) if name.endswith("_id") else None
        if base is not None and base.type in ("ForeignKey", "OneToOneField"):
            return self._key_type(base, model) or False
        if name.startswith("get_") and name.endswith("_display") and name[4:-8] in model.fields:
            definition = Definition(kind="function", name="django.db.models.Model.get_FIELD_display", external="django")
            return TypeInfo("function", definition.name, source="field", definition=definition, receiver=receiver)
        return False if name == "_meta" or name in model.managers else None

    def value_type(self, field, owner=None):
        """Type of the value of a field on an object; None when it is not known."""
        if field is None or field.type is None:
            return None
        relation = self.relation_of(field, owner)
        if relation is not None:
            return self._related(relation)
        if field.cls is not None:
            for item in field.cls.mro:
                if isinstance(item, ExternalClass) and not item.name.startswith("django.") and "." in item.name and item.name.split(".")[0] != "builtins":
                    return None   # a field class of another library may give any object
                if not isinstance(item, ExternalClass) and CHANGES_VALUE.intersection(list(item.own_methods) + list(item.own_attributes)):
                    return None
        name = VALUE_TYPES.get(field.type)
        if name is None or field.cls is None and not field.class_name.startswith("django."):
            return None
        found = builtin(name, source="field") if "." not in name else TypeInfo(
            "instance", name, source="field", definition=Definition(kind="class", name=name, external=name.split(".")[0]))
        if name.startswith("django.db.models.fields.files."):
            return found   # an empty file is a FieldFile too
        return found.replace(optional=field.null is not False)

    def _key_type(self, field, owner=None):
        relation = self.relation_of(field, owner)
        target = self.model(relation.target) if relation.target else None
        if target is None or field.keywords.get("to_field") is not None or target.primary_key is None:
            return None
        key = target.primary_key
        found = self._key_type(key) if key.is_relation else self.value_type(key)
        return found.replace(optional=field.null is not False) if found is not None else None

    def _related(self, relation):
        """Object or manager behind a relation accessor."""
        if relation.target is None:
            return None
        info = self.project.class_info(relation.target)
        definition = info.definition if info is not None else Definition(
            kind="class", name=relation.target, external=relation.target.split(".")[0])
        row = TypeInfo("instance", relation.target, source="field", definition=definition)
        if not relation.many:
            return row.replace(optional=relation.forward and relation.null is not False)
        target = self.model_of_class(info)
        default = target.default_manager if target is not None else None
        if target is not None and default is None:
            return None
        return default.replace(params=(row,)) if default is not None else TypeInfo("manager", MANAGER, (row,), source="field")

    def class_member_type(self, info, name):
        """Type of Model.name; the values are those of member_type()."""
        model = self.model_of_class(info)
        if model is None:
            return None
        if name in CLASS_EXCEPTIONS:
            return TypeInfo("class", CLASS_EXCEPTIONS[name], source="field",
                            definition=Definition(kind="class", name=CLASS_EXCEPTIONS[name], external="django"))
        if name in ("_default_manager", "_base_manager"):
            found = model.default_manager
            return found.replace(name=MANAGER, definition=None) if found is not None and name == "_base_manager" else found or False
        owner, member = info.find(name)
        if owner is not None and hasattr(member, "is_property"):
            return None
        if name in model.managers:
            return model.managers[name]
        return False if name in model.fields or name in model.relations or name == "_meta" else None

    # ---------- views: what a generic view knows about its model ----------
    def _view_member(self, info, name):
        if name == "object" and any(self.project.is_subclass(info, "django.views.generic." + base)
                                    for base in ("DetailView", "UpdateView", "DeleteView")) and (
                                        info.find(name)[0] is None or isinstance(info.find(name)[0], ExternalClass)):
            row = self.view_row(info)
            return row if row is not None else False
        return None

    def view_row(self, info):
        """Model instance a class based view works with; None when it is not known."""
        attribute = info.attributes.get("model")
        if attribute is not None and attribute.value is not None and dotted_text(attribute.value):
            found = self._class_at(attribute.value, attribute.file)
            if found is not None and not isinstance(found, ExternalClass) and self.model_of_class(found) is not None:
                return TypeInfo("instance", found.name, source="field", definition=found.definition)
        attribute = info.attributes.get("queryset")
        if attribute is not None and attribute.value is not None:
            rows = self.project.types.type_of(attribute.value, attribute.file)
            if rows is not None and rows.kind in ("queryset", "manager") and rows.params:
                return rows.params[0]
        return None

    def library_call(self, receiver, name):
        """Result of get_object() and get_queryset() that a view inherits from Django or DRF."""
        info = self.project.class_info(receiver.definition) if receiver.definition is not None and receiver.kind == "instance" else None
        if info is None or name not in ("get_object", "get_queryset") or not self.project.is_subclass(info, "django.views.View"):
            return None
        owner, member = info.find("get_queryset")
        if owner is not None and not isinstance(owner, ExternalClass) and not hasattr(member, "node"):
            return None   # get_queryset = functools.partialmethod(...): not a function of the project
        rows = self.project.types.return_type(member) if owner is not None and not isinstance(owner, ExternalClass) else None
        if owner is not None and not isinstance(owner, ExternalClass):
            row = rows.params[-1] if rows is not None and rows.kind == "queryset" and rows.params else None
        else:
            row = self.view_row(info)
        if row is None:
            return None
        if name == "get_object":
            return row.replace(source="call", optional=False)
        return TypeInfo("queryset", QUERYSET, (row,), source="call") if rows is None else rows

    # ---------- the rest: serializers, views, urls, signals, admin, tasks ----------
    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        if self._rest is None:
            from raccode.model import drf as model_drf
            self._rest = model_drf.WebFactsOfDjango(self)
        return getattr(self._rest, name)
