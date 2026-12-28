"""Who creates rows of a table. Part of the project model (model/api.py).

table_growth(model, target)    staff and migrations only (a reference table) or requests, tasks and signals (it grows), with the
                               places; kind None when that is not proven

«grows» needs one place that is proven. «reference» needs all of them: every place that names the model class, its serializers and
its forms must be one that this file understands, and no code may reach the class in a way that names nothing."""
import ast
import os
import re

from raccode.model.base import (
    all_nodes, FUNCTION_NODES, ExternalClass, Record, constant_value, dotted_text, is_test_path, keyword_value, last_part,
)
from raccode.model.index import text_on_disk
from raccode.model.reach import (
    STAFF, VISITORS, answers, dotted_texts, found_by_name, is_limited, is_named, named_by_text, parents_of, reach_of, references, staff_only,
)
from raccode.model.rows import row_bound
from raccode.model.usage import MODEL_SERIALIZER, serializer_uses

CLASS_GIVERS = {"get_model", "get_models", "model_class", "import_string", "type", "get_user_model"}
CLASS_ATTRIBUTES = {"__class__", "related_model", "model", "concrete_model"}
CREATING_CALLS = CLASS_ATTRIBUTES | {"cls", "copy_from", "copy_records_to_table", "call_command", "get_model", "deserialize", "modelform_factory", "modelformset_factory", "inlineformset_factory"}
BOUND_CREATOR = re.compile(r"\.\s*(?:a?(?:bulk_)?create|a?(?:get|update)_or_create)\b")
CLASS_IN_VARIABLE = re.compile(r"=[^=]*?(?:\b(?:" + "|".join(sorted(CLASS_GIVERS | {"getattr"})) + r")\s*\(|\.\s*(?:" + "|".join(sorted(CLASS_ATTRIBUTES)) + r")\b)")   # model = type(row), the value may take several lines
# (row.pk, row.note) = None, "x" and copy(row).pk, note = None, "x": what the "o" of a summary does not see
KEY_IN_TUPLE = re.compile(r"^[ \t]*[(\[][^=]{0,2000}?\.(?:pk|id|adding)\b[^=]{0,2000}[)\]]\s*=(?!=)|^[^\n=]*\.(?:pk|id|adding)[ \t]*,[^\n=]*=(?!=)|\bself\.(?:pk|id)\b[^\n=]*=(?!=)|\.(?:pk|id|adding)[ \t]*\\\s*=(?!=)", re.M)
CALLED_RESULT = re.compile(r"[)\]](?:[\s\\)]|#[^\n]*\n)*\(")   # type(row)(note="x"), globals()[name](...)
CREATORS = {"create", "get_or_create", "update_or_create", "bulk_create", "acreate", "aget_or_create", "aupdate_or_create", "abulk_create"}
FORM_MIXIN = "django.views.generic.edit.ModelFormMixin"
UPDATE_VIEWS = ("django.views.generic.UpdateView", "django.views.generic.edit.UpdateView")
CREATE_VIEWS = ("django.views.generic.CreateView", "django.views.generic.edit.CreateView")
SAVES = {"save", "asave", "bulk_create", "abulk_create", "add", "add_all", "merge"}
MODEL_FORMS = ("django.forms.ModelForm", "django.forms.models.ModelForm")
# names of a class that no line of the code spells: model(**values), self.model(), apps.get_model(name)(**values)
MODEL_VARIABLE = re.compile(r"^_?(\w+_)?(model|klass)(_?(class|cls))?$", re.IGNORECASE)
MODEL_SOURCES = re.compile(r"\b(get_models?|model_class|related_model|_meta|__class__|__subclasses__|import_string|type|getattr)\b")
HARMLESS_CALLS = {   # library functions that take a model class and make no rows
    "isinstance", "issubclass", "get_object_or_404", "get_list_or_404", "aget_object_or_404", "aget_list_or_404", "select", "query", "register", "unregister",
    "ForeignKey", "OneToOneField", "ManyToManyField", "GenericRelation", "get_for_model", "get_for_models", "delete", "update", "exists", "aliased",
    "relationship", "Relationship", "count", "connect", "disconnect", "receiver", "get", "cast", "join", "outerjoin", "select_from", "hasattr", "print", "str", "repr"}
QUIET_BASES = ("rest_framework.serializers.ModelSerializer", "django.forms.ModelForm", "django.forms.models.ModelForm", "django_filters.FilterSet",
               "django_filters.filterset.FilterSet", "django_filters.rest_framework.FilterSet", "graphene_django.DjangoObjectType",
               "graphene_django.types.DjangoObjectType")   # class Meta: model = Order. The rows of serializers and forms are read by their uses
VIEW_BASES = ("django.views.View", "django.views.generic.View", "django.views.generic.base.View", "django.contrib.admin.options.BaseModelAdmin")
INSERT_TEXT = re.compile(r"\b(?:(?:INSERT|REPLACE|MERGE)\s+(?:OR\s+\w+\s+|IGNORE\s+|LOW_PRIORITY\s+|DELAYED\s+)*INTO\b|COPY\s)\s*[\"'`\[]*([\w.{%]*)", re.IGNORECASE)
FRAME_TEXT = re.compile(r"\bto_sql\(\s*(?:name\s*=\s*)?(?:[\"'](\w+)[\"'])?")   # pandas


class Creation(Record):
    """A place that makes rows. how: create, constructor, serializer, form, admin, fixture, migration, copy, sql; escape: the class goes where
    the model cannot follow it. sure: the row is saved here.
    contexts: who gets here: request, task, signal, admin, command, migration, fixture, unknown. limited: every request on the way has a check
    of the user whose result is not known (is_staff, a permission of the project). words: names of the fields that are set, None: not known.
    bounded: the call makes a few rows however often it runs: get_or_create(code="USD"), Conf.objects.first() or Conf.objects.create()."""
    __slots__ = ("model", "how", "sure", "function", "file", "line", "node", "words", "bounded", "_contexts", "_limited", "_reach")

    @property
    def contexts(self):
        if self._contexts is None:   # the search for the ways to a function is long: only when somebody asks
            self._contexts = self._reach.contexts(self.function, self.file)
            self._limited = not self._reach.is_open(self.function, self.file)
        return self._contexts

    @property
    def limited(self):
        return self._limited if self.contexts else None


class Growth(Record):
    """kind: grows (a request, task or signal makes rows), reference (all places that make rows are for staff: admin, migration,
    fixture, command; or are bounded), None. generic: creations of a model that is not known, they may make rows of this one."""
    __slots__ = ("kind", "generic", "_found", "_more")

    @property
    def places(self):
        """Every place; those of the framework (forms, serializers, the admin site) are looked for when somebody asks, if the kind needs none."""
        if self._more is not None:
            self._found, self._more = self._found + self._more(), None
        return self._found


def table_growth(model, target):
    """Growth of a Django model or a SQLAlchemy table; None when target is neither."""
    info = model.django.model(target) if model.django.used else None
    table = model.web.table(target) if info is None else None
    if info is None and table is None:
        return None
    kept = model.__dict__.setdefault("_facts", {})
    known = kept.setdefault("growth", {})
    name = info.name if info is not None else table.name
    if info is not None and info.abstract:   # no table of its own
        return Growth(kind=None, generic=[], _found=[])
    if name not in known:
        if "creations" not in kept:
            kept["creations"] = _Creations(model)
        creations = kept["creations"]
        circles = creations.circles
        found = creations.growth(info, table)
        if found.kind != "grows" and circles != creations.circles and creations.asked:   # signals in a circle: a part of another answer that is not ready
            return found
        known[name] = found
    return known[name]


def is_there(model, node, file):
    """The object that a form or a serializer changes is a row of the table for sure: not None, not a new object."""
    found = model.type_of(node, file) if node is not None else None
    return found is not None and found.kind == "instance" and not found.optional and model.django.model(found) is not None


def saves_serializer(view, action):
    """The view saves its serializer in the action. True: the method is the one of the library or ends in it, or calls save(); False: its own code
    does something else (what that saves is seen by its calls); None: the serializer goes on to code that is not read here."""
    action = "update" if action == "partial_update" else action
    own, last = view.cls.methods.get(action), view.cls.methods.get("perform_" + action)
    if hasattr(own, "node"):
        text = ast.unparse(own.node)
        if not calls_library(own, action) and "self.perform_" + action + "(" not in text and not re.search(r"\b\w*serializer\w*\.save\(", text):
            others = [method for method in view.cls.methods.values() if hasattr(method, "node") and method is not own]
            return None if any(calls_library(method, action) for method in others) else False
    if hasattr(last, "node"):
        names = [parameter.name for parameter in last.parameters]
        if calls_library(last, "perform_" + action) or len(names) > 1 and re.search(r"\b" + names[1] + r"\.save\(", ast.unparse(last.node)):
            return True
        read = {id(node.value) for node in ast.walk(last.node) if isinstance(node, ast.Attribute)}
        return None if any(isinstance(node, ast.Name) and node.id in names[1:] and id(node) not in read for node in ast.walk(last.node)) else False
    return True


def calls_library(method, name):
    """super().create(...), super(OrderView, self).create(...), CreateModelMixin.create(self, ...) in a method of a view."""
    return re.search(r"\bsuper\([^()]*\)\." + name + r"\(|\b[A-Z]\w*\." + name + r"\(self\b", ast.unparse(method.node)) is not None


class _Creations:
    def __init__(self, model):
        self.model, self.django = model, model.django
        self.places, self.generic, self.inserts, self._runs_files, self.asked, self.circles = {}, [], [], False, [], 0
        for file in model.passing(model.files):
            if not is_test_path(file):
                self._read(file)
        self._read_fixtures()
        if self._runs_files:
            self._read_scripts()

    # ---- the answer ----
    def growth(self, info, table):
        cls = info.cls if info is not None else table.cls
        # a row of a child table is a row of the parent, a proxy is the same table
        family = [cls] + [item for item in self.model.subclasses(cls) if info is None or self.django.model(item) is not None]
        places = [place for item in family for place in self.places.get(item.name, ())]
        for item in family:
            places += self._named_places(item)
        names = self._field_names(info, table)
        generic = [place for place in self.generic if place.words is None or place.words <= names]
        for place in places + generic:
            place._reach = reach_of(self.model)

        def of_framework():
            return [place for item in family for place in self._framework_places(item)] if info is not None else []
        if any(self._is_growing(place) for place in places):   # one place is enough
            return Growth(kind="grows", generic=generic, _found=places, _more=of_framework)
        more, kind = of_framework(), None
        places += more
        if any(self._is_growing(place) for place in more):
            kind = "grows"
        elif places and all(place.bounded or place.contexts <= STAFF for place in places + generic) and self._closed(info, table, family):
            kind = "reference"
        return Growth(kind=kind, generic=generic, _found=places)

    def _is_growing(self, place):
        return place.sure and not place.bounded and bool(place.contexts & VISITORS) and not place.limited and self._runs_often(place)

    def _runs_often(self, place):
        """A receiver of post_save runs as often as rows of the sender are made."""
        if place.contexts & VISITORS != {"signal"} or place.function is None:
            return True
        senders = [signal.sender for signal in self.django.signals if signal.function is not None and signal.function.key == place.function.key and signal.sender]
        infos = [self.django.model(sender) for sender in senders]
        if not infos or None in infos:
            return True
        for info in infos:
            if info.name in self.asked:   # two models whose signals make each other
                self.circles += 1
                continue
            self.asked.append(info.name)
            try:
                if info.name == self.django.user_model or table_growth(self.model, info).kind == "grows":
                    return True
            finally:
                self.asked.pop()
        return False

    def _field_names(self, info, table):
        if table is not None:
            return set(table.columns)
        names = set(info.fields) | {name + "_id" for name in info.fields} | {"pk", "defaults", "create_defaults", "using", "id"}
        return names | {name for name, method in info.cls.methods.items() if getattr(method, "is_property", False)}

    def _closed(self, info, table, family):
        """No library, text or table of names can make rows of the model behind the back of the code."""
        for cls in family:
            if cls.unknown_base or found_by_name(self.model, cls):
                return False
            if any(item.name in self.places or self._makes_itself(item) for item in cls.mro[1:] if hasattr(item, "own_methods")):   # cls() in a base class
                return False
            names = [cls.name]
            found = self.django.model(cls) if info is not None else None
            if found is not None:
                names.append("{}.{}".format(found.app_label, found.short_name))
            if self._in_other_texts(names):
                return False
        if info is None:
            return not self.inserts
        if self.django.user_model in {cls.name for cls in family}:   # createsuperuser, sign up of a library
            return False
        if any(relation.through and self.django.model(relation.through) is info for item in self.django.models.values() for relation in item.relations.values()):
            return False   # order.tags.add(tag) makes rows of the table between them
        return not any(name is None or info.db_table is None or name.lower() == info.db_table.lower() for name in self.inserts)

    @staticmethod
    def _makes_itself(cls):
        return any(isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "cls" for node in ast.walk(cls.node))

    def _in_other_texts(self, names):
        """The label of the model outside of the fields that point to it: a setting, a registry."""
        if named_by_text(self.model, names[0]):
            return True
        for name in names[1:]:
            for file in dotted_texts(self.model).get(name.lower(), ()):
                for node, around in self._texts(self.model.tree(file)):
                    if node.value.lower() == name.lower() and not (around and last_part(dotted_text(around.func) or "") in HARMLESS_CALLS | {"get_model"}):
                        return True
        return False

    @staticmethod
    def _texts(tree):
        """(text node, nearest call around it)."""
        pending = [(tree, None)] if tree is not None else []
        while pending:
            node, call = pending.pop()
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                yield node, call
            pending.extend((child, node if isinstance(node, ast.Call) else call) for child in ast.iter_child_nodes(node))

    # ---- places that name the class ----
    def _named_places(self, cls):
        found = []
        for file, node, parents in references(self.model, cls):
            if is_test_path(file) or "/migrations/" in "/" + file:
                continue
            how = self._kind_of_place(cls, node, parents, file)
            if how is None:
                continue
            function = self.model.enclosing_function(node, file)
            sure = how == "create" or how == "constructor" and self._is_saved(function, parents[0], file, self.model.web.table(cls) is not None)
            found.append(Creation(model=cls.name, how=how, sure=sure, function=function, file=file, line=node.lineno, node=parents[0]))
        return found

    def _kind_of_place(self, cls, node, parents, file):
        """constructor, create, escape; None for a place that makes no rows."""
        parent = parents[0] if parents else None
        if isinstance(parent, ast.Call) and parent.func is node:
            return "constructor"
        if isinstance(parent, (ast.Attribute, ast.Compare, ast.ClassDef, ast.ExceptHandler)):   # Order.objects is read by _read_creator()
            called = len(parents) > 1 and isinstance(parents[1], ast.Call) and parents[1].func is parent
            made = self.model.type_of(parents[1], file) if called and isinstance(parent, ast.Attribute) else None
            return "constructor" if made is not None and made.kind == "instance" and made.name == cls.name else None
        child = node
        for item in parents:
            if getattr(item, "annotation", None) is child or getattr(item, "returns", None) is child:
                return self._kind_of_annotation(cls, item, node, file)
            if isinstance(item, ast.Call):
                return self._kind_of_argument(item, child, file)
            if isinstance(item, (ast.Assign, ast.AnnAssign)):
                target = item.targets[0] if isinstance(item, ast.Assign) else item.target
                around = self.model.enclosing_class(node, file) if self.model.enclosing_function(node, file) is None else None
                quiet = isinstance(target, ast.Name) and target.id == "model" and item.value is node and around is not None and self._quiet(around, file)
                return None if quiet else "escape"
            if isinstance(item, ast.stmt):
                return "escape"
            child = item
        return "escape"

    def _quiet(self, cls, file):
        """The class only tells the framework which model it works with."""
        if cls.short_name == "Meta" and "." in cls.qualname:
            cls = self.model.class_by_name(file, cls.qualname.rpartition(".")[0])
            return cls is not None and any(self.model.is_subclass(cls, name) for name in QUIET_BASES)
        return any(self.model.is_subclass(cls, name) for name in VIEW_BASES)

    def _kind_of_annotation(self, cls, item, node, file):
        """A table of SQLModel as the body of a request is a new row."""
        if self.model.web.table(cls) is None or not isinstance(item, ast.arg):
            return None
        function = self.model.enclosing_function(node, file) or None
        routes = {route.function.key for route in self.model.web.routes if route.function is not None}
        return "constructor" if function is None or function.key in routes else None

    def _kind_of_argument(self, call, child, file):
        definition = self.model.resolve(call.func, file) if dotted_text(call.func) else None
        name = last_part(dotted_text(call.func) or "") or getattr(call.func, "attr", "")
        if definition is not None and definition.name.startswith(("sqlalchemy.", "sqlmodel.")) and name == "insert":
            return "create"
        owner = self.model.type_of(call.func.value, file) if isinstance(call.func, ast.Attribute) else None
        library = definition is not None and definition.external or owner is not None and owner.name.startswith(("sqlalchemy.", "django.", "sqlmodel."))
        if library and name in HARMLESS_CALLS or isinstance(call.func, ast.Attribute) and name in ("register", "unregister") and "site" in (dotted_text(call.func) or ""):
            return None
        return "escape"

    def _is_saved(self, function, node, file, table=False):
        """The new object is saved in the same function: Order(...).save(), order.save(), bulk_create([order]), session.add(order)."""
        place, node = function.node if function is not None else self.model.tree(file), self.model.current(node, file)
        parents = parents_of(place, node)
        if len(parents) > 1 and isinstance(parents[0], ast.Attribute) and parents[0].attr in SAVES and isinstance(parents[1], ast.Call) and parents[1].func is parents[0]:
            return not self._keeps_open(parents[1])
        held = self._names_holding(place, node)
        for item in ast.walk(place):
            if not isinstance(item, ast.Call) or not isinstance(item.func, ast.Attribute):
                continue
            if item.func.attr in ("save", "asave") and isinstance(item.func.value, ast.Name) and item.func.value.id in held and not self._keeps_open(item):
                return True
            session = item.func.attr in ("add", "add_all", "merge") and table
            if (session or item.func.attr in ("bulk_create", "abulk_create")) and any(self._holds(argument, node, held) for argument in item.args + [word.value for word in item.keywords]):
                return True
        return False

    @staticmethod
    def _keeps_open(call):
        """form.save(commit=False) gives the object back unsaved."""
        return constant_value(keyword_value(call, "commit"), True) is not True

    def _names_holding(self, place, node):
        """Local names of the new object and of lists with it."""
        held, count = set(), -1
        while len(held) != count:
            count = len(held)
            for item in ast.walk(place):
                if isinstance(item, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and item.value is not None:
                    value = item.value
                    if isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute) and value.func.attr == "save":   # order = form.save(commit=False)
                        value = value.func.value
                    if self._holds(value, node, held):
                        held |= {target.id for target in (item.targets if isinstance(item, ast.Assign) else [item.target]) if isinstance(target, ast.Name)}
                elif isinstance(item, ast.Call) and isinstance(item.func, ast.Attribute) and item.func.attr in ("append", "extend", "insert", "add") \
                        and isinstance(item.func.value, ast.Name) and any(self._holds(argument, node, held) for argument in item.args):
                    held.add(item.func.value.id)
        return held

    def _holds(self, value, node, held):
        """The value is the new object itself, or a list of such objects."""
        if value is node or isinstance(value, ast.Name) and value.id in held:
            return True
        if isinstance(value, (ast.List, ast.Tuple, ast.Set)):
            return any(self._holds(item, node, held) for item in value.elts)
        if isinstance(value, (ast.ListComp, ast.GeneratorExp, ast.SetComp)):
            return self._holds(value.elt, node, held)
        return isinstance(value, ast.IfExp) and (self._holds(value.body, node, held) or self._holds(value.orelse, node, held))

    def _is_there(self, node, file):
        return is_there(self.model, node, file)

    def _gets_a_row(self, cls):
        """get_object() of a view gives a row or ends the request: the one of the library, or one of the project that never returns None."""
        owner, method = cls.find("get_object")
        if owner is None or isinstance(owner, ExternalClass):
            return owner is not None
        found = self.model.return_type(method) if hasattr(method, "parameters") else None
        return found is not None and found.kind == "instance" and not found.optional

    # ---- rows that a framework makes ----
    def _framework_places(self, cls):
        places = []

        def add(how, sure, file, line, found, function=None, node=None, limited=False):
            places.append(Creation(model=cls.name, how=how, sure=sure, _contexts=found, _limited=limited, _reach=reach_of(self.model), function=function, file=file, line=line, node=node))
        for item in self.django.admin:
            if item.model == cls.name and not is_test_path(item.file):
                add("admin", True, item.file, item.line, {"unknown"} if self._open_sites() else {"admin"})
        for serializer in self.django.serializers.values():
            if serializer.model == cls.name and not is_test_path(serializer.cls.file) and self.model.is_subclass(serializer.cls, MODEL_SERIALIZER):
                self._serializer_places(serializer, add)
        for base in MODEL_FORMS:
            for form in self.model.subclasses(base):
                if not is_test_path(form.file) and self._form_model(form) == cls.name:
                    self._form_places(form, add)
        for view in self.django.views.values():   # CreateView with model = Order
            if view.cls is None or view.model != cls.name or is_test_path(view.file) or not self.model.is_subclass(view.cls, FORM_MIXIN):
                continue
            if not any(self.model.is_subclass(view.cls, name) for name in CREATE_VIEWS):
                if not (any(self.model.is_subclass(view.cls, name) for name in UPDATE_VIEWS) and self._gets_a_row(view.cls)):
                    add("form", False, view.file, view.line, {"unknown"})
            else:
                own = view.cls.methods.get("form_valid")
                saved = own is None or not hasattr(own, "node") or "super()" in ast.unparse(own.node) or ".save(" in ast.unparse(own.node)
                add("form", saved and is_named(self.model, view.cls), view.file, view.line, {"admin" if staff_only(self.model, view) else "request"}, limited=is_limited(self.model, view))
        return places

    def _open_sites(self):
        """An admin site of the project that decides by itself who may enter."""
        kept = self.model.__dict__.setdefault("_facts", {})
        if "open sites" not in kept:
            sites = {item.key: item for base in ("django.contrib.admin.AdminSite", "django.contrib.admin.sites.AdminSite") for item in self.model.subclasses(base)}
            kept["open sites"] = any("has_permission" in item.methods and hasattr(item.methods["has_permission"], "node") for item in sites.values())
        return kept["open sites"]

    def _serializer_places(self, serializer, add):
        found = serializer_uses(self.model, serializer)
        if not found.complete:
            add("serializer", False, serializer.cls.file, serializer.cls.line, {"unknown"})
        creates = self._saves_a_row(serializer.cls, "create")
        for use in found.uses:
            if use.how == "nested":
                if use.parent is not None and self._writes_nested(use.parent):   # a library or save() of the parent runs create() of its fields
                    add("serializer", False, use.file, use.line, {"unknown"})
                continue
            if use.how == "view" and use.action in ("list", "retrieve"):
                continue
            if use.how == "view" and use.action in ("update", "partial_update"):
                if not self._gets_a_row(use.view.cls) and answers(self.model, use.view, use.action):
                    add("serializer", False, use.file, use.line, {"unknown"})
                continue
            if use.how == "view":
                if answers(self.model, use.view, "create"):
                    saved = use.action == "create" or use.action is None and self.model.is_subclass(use.view.cls, "rest_framework.mixins.CreateModelMixin")
                    if saved or use.action is not None:
                        saved = saved and is_named(self.model, use.view.cls)
                        staff = staff_only(self.model, use.view) and not (use.function is not None and use.action not in ("create", None))
                        add("serializer", bool(saved and creates and saves_serializer(use.view, "create")), use.file, use.line, {"admin" if staff else "request"},
                            limited=is_limited(self.model, use.view, use.function))
                continue
            call = use.node
            data = keyword_value(call, "data") or (call.args[1] if len(call.args) > 1 else None)
            if any(word.arg is None for word in call.keywords) or data is not None and not self._is_there(use.rows, use.file):
                saved = data is not None and (use.rows is None or constant_value(use.rows, "") is None) and creates and self._is_saved(use.function, call, use.file)
                add("serializer", saved, use.file, use.line, None, use.function, call)

    @staticmethod
    def _saves_a_row(cls, name):
        """create() of a serializer or save() of a form is the one of the library, or ends in it. Rows that its own code makes are places of their own."""
        own = cls.methods.get(name)
        return own is None or not hasattr(own, "node") or "super()." + name + "(" in ast.unparse(own.node)

    def _writes_nested(self, parent):
        """The parent serializer may save its fields: it is not a plain one of the library."""
        return parent.unknown_base or any(isinstance(item, ExternalClass) and not item.name.startswith(("rest_framework.", "builtins.")) for item in parent.mro)

    def _form_model(self, form):
        meta = self.django.meta_class(form)
        attribute = meta.attributes.get("model") if meta is not None else None
        found = self.django.model_named(attribute.value, attribute.file) if attribute is not None else None
        return found.name if found is not None else None

    def _form_places(self, form, add):
        for file, node, parents in references(self.model, form):
            if is_test_path(file):
                continue
            parent = parents[0] if parents else None
            function = self.model.enclosing_function(node, file)
            around = self.model.enclosing_class(node, file)
            if isinstance(parent, ast.Call) and parent.func is node:
                changed = keyword_value(parent, "instance")
                if not self._is_there(changed, file) or any(word.arg is None for word in parent.keywords):
                    given = (bool(parent.args) or keyword_value(parent, "data") is not None) and (changed is None or constant_value(changed, "") is None)
                    if given or changed is not None or any(word.arg is None for word in parent.keywords):
                        add("form", given and self._saves_a_row(form, "save") and self._is_saved(function, parent, file), file, node.lineno, None, function, parent)
            elif isinstance(parent, (ast.ClassDef, ast.Attribute)):
                continue
            elif isinstance(parent, ast.Assign) and function is None and around is not None and any(dotted_text(item) == "form_class" for item in parent.targets):
                view = self.django.view(around.name)
                if any(self.model.is_subclass(around, name) for name in UPDATE_VIEWS) and self._gets_a_row(around):
                    continue
                creates = any(self.model.is_subclass(around, name) for name in CREATE_VIEWS)
                add("form", creates and self._saves_a_row(form, "save"), file, node.lineno, {"admin" if view is not None and staff_only(self.model, view) else "request"}, None, parent,
                    limited=is_limited(self.model, view))
            elif around is not None and self.model.is_subclass(around, "django.contrib.admin.options.BaseModelAdmin"):
                add("form", False, file, node.lineno, {"admin"}, function, parent)
            else:
                add("form", False, file, node.lineno, None, function, parent)

    # ---- the whole code once: rows of querysets, and creations that name no class ----
    def _read(self, file):
        text = self.model.source(file)
        if "/migrations/" in "/" + file:
            if ("create" in text or ".save(" in text) and self.model.tree(file) is not None:
                self._read_migration(file)
            if re.search(r"\bCREATE\s+(?:OR\s+REPLACE\s+)?(?:\w+\s+)*TRIGGER\b", text, re.IGNORECASE):   # the database makes rows itself
                self.inserts += [None if not name or "{" in name or "%" in name else name.split(".")[-1] for name in INSERT_TEXT.findall(text)]
            return
        for match in INSERT_TEXT.finditer(text):
            name = match.group(1).split(".")[-1]
            if match.group(0)[:4].upper() != "COPY" or "copy_" in text or "cursor" in text and name:
                self.inserts.append(None if not name or "{" in name or "%" in name else name)
        self.inserts += [match.group(1) for match in FRAME_TEXT.finditer(text)]
        self._runs_files = self._runs_files or ".sql" in text
        if not self._may_create(file, text) or self.model.tree(file) is None:
            return
        called = set()
        for node in all_nodes(self.model.tree(file)):
            if isinstance(node, ast.Assign):
                self._read_copy(node, file)
            if isinstance(node, ast.Attribute) and node.attr in CREATORS and id(node) not in called and isinstance(node.ctx, ast.Load):
                self._read_bound(node, file)
            if not isinstance(node, ast.Call):
                continue
            called.add(id(node.func))   # a call comes before its parts
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if isinstance(node.func, ast.Attribute) and name in CREATORS:
                self._read_creator(node, file)
            elif name in ("copy_from", "copy_records_to_table"):   # psycopg2, asyncpg
                tables = [constant_value(item) for item in node.args[:2] + [word.value for word in node.keywords if word.arg in ("table", "table_name")]]
                self.inserts.append(next((text.split(".")[-1].strip('"') for text in tables if isinstance(text, str)), None))
            elif name == "call_command" and node.args and constant_value(node.args[0]) == "loaddata" and self.django.used:
                self._unknown_model("fixture", node, file)
            elif name == "get_model" or name in ("deserialize", "modelform_factory", "modelformset_factory", "inlineformset_factory"):
                self._read_dynamic(node, name, file)
            elif name == "cls" and self.model.type_of(node.func, file) is not None or node.keywords and self._is_dynamic_class(node.func, name, file, text):   # fields are given by name
                self._read_variable_class(node, file)

    def _may_create(self, file, text):
        """The text has one of the words that the search below looks for; a file without them is not parsed."""
        called = self.model.called_names(file)
        if BOUND_CREATOR.search(text) or not called.isdisjoint(CREATING_CALLS) or not {"pk", "id", "adding"}.isdisjoint(self.model.project.summary(file)["o"]):
            return True
        if (".save(" in text or "bulk_create" in text or ".add(" in text) and any(MODEL_VARIABLE.match(name) for name in called):
            return True
        return bool(CLASS_IN_VARIABLE.search(text) or KEY_IN_TUPLE.search(text) or CALLED_RESULT.search(text) and not called.isdisjoint(CLASS_GIVERS | {"getattr", "globals", "locals", "vars"}))

    def _read_bound(self, node, file):
        """sync_to_async(Tag.objects.create), make = Tag.objects.create: somebody else calls it."""
        owner = self.model.type_of(node.value, file)
        info = self.django.model(owner) if owner is not None and owner.kind in ("queryset", "manager") and self.django.used else None
        if info is not None:
            self._add(info.name, "escape", False, node, file, {"unknown"})
        elif owner is None and "objects" in (dotted_text(node.value) or "") or owner is not None and owner.kind in ("queryset", "manager"):
            self.generic.append(Creation(how="escape", sure=False, _contexts={"unknown"}, function=self._around(node, file), file=file, line=node.lineno, node=node))

    def _is_bounded(self, node, file):
        """The key of get_or_create() is fixed by the code, or the row is made only when the table is empty."""
        node = self.model.current(node, file)
        name = node.func.attr
        if name.endswith(("get_or_create", "update_or_create")):
            keys = [word for word in node.keywords if word.arg not in ("defaults", "create_defaults")]
            return bool(keys) and not node.args and all(word.arg is not None and self._is_fixed(word.value, file) for word in keys)
        around = parents_of(self.model.tree(file), node)[:2]
        test = around[0] if around and isinstance(around[0], ast.BoolOp) else None
        if test is None or not isinstance(test.op, ast.Or) or len(test.values) != 2 or test.values[1] is not node:
            return False
        first, rows = test.values[0], self.model.type_of(node.func.value, file)
        plain = isinstance(first, ast.Call) and isinstance(first.func, ast.Attribute) and first.func.attr in ("first", "last") and ast.unparse(first.func.value) == ast.unparse(node.func.value)
        return plain and rows is not None and rows.kind == "manager" and (dotted_text(node.func.value) or "").endswith("objects")

    def _is_fixed(self, node, file):
        """A constant, a member of an enum, a name that goes over constants of the code."""
        if constant_value(node, node) is not node or isinstance(node, ast.Attribute) and self.django.constant(node, file) is not None:
            return True
        frames = self.model.frames(node, file) if isinstance(node, ast.Name) else []
        if not frames:
            return False
        bindings = self.model.scope(frames[-1].node).reaching(node.id, frames[-1].steps, self.model.around(frames, node)) if len(frames) > 1 else []
        if not bindings:
            return self.django.constant(node, file) is not None
        for binding, _flag in bindings:
            if binding.kind == "for" and binding.path is not None:
                bound = row_bound(self.model, binding.value, file)
                if bound is None or bound.kind not in ("literal", "choices"):
                    return False
            elif binding.kind != "assign" or binding.path != () or not isinstance(binding.value, ast.Constant):
                return False
        return True

    def _around(self, node, file):
        return self.model.enclosing_function(node, file)

    def _add(self, name, how, sure, node, file, found_contexts=None, bounded=False):
        self.places.setdefault(name, []).append(
            Creation(model=name, how=how, sure=sure, function=self._around(node, file), file=file, line=node.lineno, node=node, _contexts=found_contexts, bounded=bounded))

    def _unknown_model(self, how, node, file, words=None):
        self.generic.append(Creation(how=how, sure=True, function=self._around(node, file), file=file, line=node.lineno, node=node, words=words))

    @staticmethod
    def _words(node):
        """Names of the fields the call sets; None when they are not known."""
        words = [word.arg for word in node.keywords]
        return None if None in words else {word.split("__")[0] for word in words}   # get_or_create(name__iexact="a", defaults={...})

    def _read_creator(self, node, file):
        owner = self.model.type_of(node.func.value, file)
        if owner is not None:
            info = self.django.model(owner) if owner.kind in ("queryset", "manager") and self.django.used else None
            if info is not None:
                self._add(info.name, "create", True, node, file, bounded=self._is_bounded(node, file))
            elif owner.kind in ("queryset", "manager"):
                self._unknown_model("create", node, file, self._words(node))
            serializer = self.django.serializer(owner) if owner.kind == "instance" and self.django.used and node.func.attr == "create" else None
            if serializer is not None and serializer.model:   # TagSerializer().create(data)
                self._add(serializer.model, "serializer", self._saves_a_row(serializer.cls, "create"), node, file)
            return
        definition = self.model.resolve(node.func, file) if dotted_text(node.func) else None
        if definition is not None and definition.external or not self.django.used:
            return
        if node.func.attr in ("create", "acreate") and node.args:   # create() of a manager takes names only, this is one of a serializer
            own = isinstance(node.func.value, ast.Call) and dotted_text(node.func.value.func) == "super"   # the serializer itself, see _serializer_places()
            if len(node.args) == 1 and not node.keywords and not own and self._is_field_of_serializer(node, file):
                self._unknown_model("serializer", node, file)
            return
        words = self._words(node)
        self._unknown_model("create", node, file, None if "bulk" in node.func.attr or node.args else words)

    def _is_field_of_serializer(self, node, file):
        """self.fields["tags"].create(rows), field.child.create(rows) in the code of a serializer."""
        around = self.model.enclosing_class(node, file)
        return around is not None and self.model.may_be_subclass(around, "rest_framework.serializers.BaseSerializer")

    def _read_dynamic(self, node, name, file):
        """apps.get_model("shop", "Tag"), modelform_factory(model): a class by a text or by a variable."""
        if name == "deserialize":
            definition = self.model.resolve(node.func, file) if dotted_text(node.func) else None
            if definition is not None and definition.name.startswith("django."):
                self._unknown_model("fixture", node, file)
            return
        if name == "get_model":
            texts = [constant_value(item) for item in node.args[:2]] + [constant_value(word.value) for word in node.keywords if word.arg in ("app_label", "model_name")]
            label = ".".join(text for text in texts if isinstance(text, str))
            info = self.django.model_by_label(label) if label.count(".") == 1 and self.django.used else None
            if info is not None:
                self._add(info.name, "escape", False, node, file)
            return   # a name that is computed: the call of the class is read by _read_variable_class()
        for item in node.args[:2]:
            if self.model.type_of(item, file) is None and self.model.resolve(item, file) is None:
                self._unknown_model("form", node, file)

    def _is_dynamic_class(self, func, name, file, text):
        """model(...), self.model(...), apps.get_model(name)(...), type(row)(...), a local name of one of these."""
        if name and MODEL_VARIABLE.match(name):
            return ".save(" in text or "bulk_create" in text or ".add(" in text
        if isinstance(func, (ast.Call, ast.Attribute)) and self._gives_class(func, file):
            return True
        if isinstance(func, ast.Subscript) and isinstance(func.value, ast.Call) and dotted_text(func.value.func) in ("globals", "locals", "vars"):
            return True
        if isinstance(func, ast.Name) and MODEL_SOURCES.search(text):
            frames = self.model.frames(func, file)
            if len(frames) > 1 and isinstance(frames[-1].node, FUNCTION_NODES):
                values = [binding.value for binding in self.model.scope(frames[-1].node).all_bindings(func.id) if binding.kind == "assign" and binding.value is not None]
                return any(isinstance(value, (ast.Call, ast.Attribute)) and self._gives_class(value, file) for value in values)
        return False

    def _gives_class(self, node, file):
        """apps.get_model(name), type(row), field.related_model, getattr(models, name): any class of the project."""
        if isinstance(node, ast.Attribute):
            return node.attr in CLASS_ATTRIBUTES
        name = last_part(dotted_text(node.func) or "") or getattr(node.func, "attr", "")
        if name == "getattr" and node.args:
            owner = self.model.type_of(node.args[0], file)
            return owner is None and dotted_text(node.args[0]) != "self" or owner is not None and owner.kind == "module"
        return name in CLASS_GIVERS

    def _read_variable_class(self, node, file):
        """model(**values): rows of a class that a variable holds."""
        kind = self.model.type_of(node.func, file)
        info = self.django.model(kind.definition) if kind is not None and kind.kind == "class" and kind.definition is not None and self.django.used else None
        if info is not None and not info.abstract:
            self._add(info.name, "constructor", self._is_saved(self.model.enclosing_function(node, file), node, file), node, file)
        elif kind is None or info is not None:
            self._unknown_model("constructor", node, file, self._words(node) if not node.args else None)

    def _read_copy(self, node, file):
        """order.pk = None or a new uuid, order._state.adding = True before order.save(): the row is written once more."""
        pairs = [(target, node.value) for target in node.targets]
        for target, value in list(pairs):   # order.pk, order._state.adding = None, True
            if isinstance(target, ast.Tuple):
                pairs += zip(target.elts, value.elts if isinstance(value, ast.Tuple) and len(value.elts) == len(target.elts) else [node.value] * len(target.elts))
        for target, value in pairs:
            if not isinstance(target, ast.Attribute) or not self.django.used:
                continue
            adding = target.attr == "adding" and isinstance(target.value, ast.Attribute) and target.value.attr == "_state"
            if not adding and target.attr not in ("pk", "id"):
                continue
            row = target.value.value if adding else target.value
            owner = self.model.type_of(row, file)
            info = self.django.model(owner) if owner is not None and owner.kind == "instance" else None
            if info is not None:
                function = self.model.enclosing_function(node, file)
                if not (function is not None and function.cls is not None and function.name in ("save", "__init__", "clean", "full_clean")):   # the key of a new row
                    self._add(info.name, "copy", False, node, file)
            elif owner is None and (adding or target.attr == "pk" or constant_value(value, "") is None):
                self._unknown_model("copy", node, file)

    def _read_scripts(self):
        """Tables that .sql files of the project fill, when some code reads such files."""
        for folder, folders, names in os.walk(self.model.root):
            folders[:] = [name for name in folders if not name.startswith(".") and name not in ("node_modules", "tests")]
            for name in names:
                if name.endswith(".sql"):
                    for match in INSERT_TEXT.finditer(text_on_disk(os.path.join(folder, name))):
                        table = match.group(1).split(".")[-1]
                        self.inserts.append(None if not table or "{" in table or "%" in table else table)

    def _read_migration(self, file):
        """apps.get_model("shop", "Tag") in a migration that creates rows."""
        for node in all_nodes(self.model.tree(file)):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get_model" and self.django.used:
                texts = [constant_value(item) for item in node.args]
                label = ".".join(text for text in texts if isinstance(text, str))
                info = self.django.model_by_label(label) if label.count(".") == 1 else None
                if info is not None:
                    self._add(info.name, "migration", True, node, file, {"migration"})

    def _read_fixtures(self):
        pattern = re.compile(r"[\"']?model[\"']?\s*:\s*[\"']?([\w.]+)")
        for folder in sorted({os.path.dirname(file) for file in self.model.files}) if self.django.used else ():
            place = os.path.join(self.model.root, folder, "fixtures")
            if is_test_path(folder + "/") or not os.path.isdir(place):
                continue
            for name in sorted(os.listdir(place)):
                if name.endswith((".json", ".yaml", ".yml")):
                    labels = set(pattern.findall(text_on_disk(os.path.join(place, name))))
                    for label in labels:
                        info = self.django.model_by_label(label) if label.count(".") == 1 else None
                        if info is not None:
                            self.places.setdefault(info.name, []).append(
                                Creation(model=info.name, how="fixture", sure=True, _contexts={"fixture"}, file="/".join(filter(None, (folder, "fixtures", name))), line=1))
