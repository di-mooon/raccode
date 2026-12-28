"""What a client can write through a serializer, and which of these fields say who the object belongs to.

    inputs = serializer_input()                       # one per run
    inputs.ways(serializer)                           [Way]: the requests whose body the serializer takes; [] when it only prints
    inputs.open_fields(serializer)                    {name: SerializerField} the client may set
    inputs.holds_requester(model_name, field)         (file, line) where the project itself puts the one who asks into the field
    inputs.serializer_at(node, file)                  SerializerInfo of a class of the code under review

A field that is only called user or owner is no proof: in a table «who is in which group» the user is the content of the row."""
import ast
import collections
import re

from raccode import guards
from raccode.model import base
from raccode.model.drf import SerializerField
from raccode.model.reach import references
from raccode.model.usage import serializer_uses
from raccode.row_access import row_access
from raccode.shared import call_arguments, project_model
from raccode.syntax import called_name

Way = collections.namedtuple("Way", "view action function file line staff data")
HTTP_OF_ACTION = {"create": "post", "update": "put", "partial_update": "patch"}
# methods of a view that run while it writes, next to the action itself
WRITING_METHODS = {"create": ("create", "post", "perform_create"), "update": ("update", "put", "perform_update"),
                   "partial_update": ("partial_update", "patch", "update", "perform_update")}
# methods of a serializer that see the data on every way, and the ones that store it
CHECKING_METHODS = ("validate", "to_internal_value", "run_validation", "is_valid", "save")
FIELD_METHODS = ("__init__", "get_fields", "get_extra_kwargs", "get_field_names")   # what they do to a field by its name narrows or hides it
STORING_METHODS = {"create": ("create",), "update": ("update",), "partial_update": ("update",)}
REQUEST_METHODS = ("initialize_request", "initial", "get_serializer", "get_serializer_kwargs")
WRITE_ACTIONS = {"create", "update", "partial_update"}
WRITING_MIXINS = {"create": "rest_framework.mixins.CreateModelMixin", "update": "rest_framework.mixins.UpdateModelMixin"}
CALLER_STEPS = 3   # steps up from a function to its callers
# "who made it": the meaning is in the name; "user" may be the content of the row and needs a place that stores the one who asks
AUTHOR_FIELD = re.compile(r"^(?:owner|creator|author|created_by|(?:submitted|uploaded|added|posted|requested|registered)_by)$")
STORING_CALLS = {"create", "get_or_create", "update_or_create", "acreate", "aget_or_create", "aupdate_or_create", "update"}
ROW_LOOKUPS = {"filter", "get", "exclude", "Q", "get_object_or_404", "aget", "get_or_404"}


def serializer_input():
    kept = project_model().__dict__.setdefault("_facts", {})
    if "serializer_input" not in kept:
        kept["serializer_input"] = SerializerInput(row_access())
    return kept["serializer_input"]


class SerializerInput:
    def __init__(self, access):
        self.access, self.model = access, access.model
        self.found_ways, self.requesters = {}, {}

    def serializer_at(self, node, file):
        """The class of the model at the place of a class node of another parse of the same file."""
        info = self.model.function_at(node, file) if self.model.django.used else None
        return self.model.django.serializer(info) if info is not None else None

    # ---- does a client write through it ----

    def ways(self, serializer):
        name = serializer.cls.name
        if name not in self.found_ways:
            self.found_ways[name] = []   # a serializer nested in itself
            self.found_ways[name] = self.find_ways(serializer)
        return self.found_ways[name]

    def find_ways(self, serializer):
        used = serializer_uses(self.model, serializer)
        found = []
        for use in used.uses if used is not None else ():
            if use.how == "view":
                found.extend(Way(use.view, action, None, use.file, use.line, guards.class_is_staff(self.model, use.view.cls), None)
                             for action in self.write_actions(use) if self.routed(use.view, action) and self.reaches_serializer(use.view, action))
            elif use.how == "call" and base.keyword_value(use.node, "data") is not None:
                function = self.model.enclosing_function(use.node, use.file)
                action = use.action or getattr(function, "name", None)
                if use.view is None or action not in HTTP_OF_ACTION or self.routed(use.view, action):
                    found.append(Way(use.view, action, function, use.file, use.line, function is not None and guards.staff_only(self.model, function),
                                     base.keyword_value(use.node, "data")))
        return found

    def write_actions(self, use):
        """An action of a view set, or what a view like CreateAPIView does with post(): it has no table of actions."""
        if use.action is not None:
            return [use.action] if use.action in WRITE_ACTIONS else []
        return [action for action, mixin in WRITING_MIXINS.items() if self.model.is_subclass(use.view.cls, mixin)]

    @staticmethod
    def reaches_serializer(view, action):
        """create() or post() written in the project may read the body by itself: the serializer of the view takes nothing then."""
        return all(not hasattr(method, "node") or any(
            isinstance(node, ast.Call) and called_name(node) in ("super", "get_serializer", "get_serializer_class", "serializer_class", action)
            for node in ast.walk(method.node)) for method in (view.cls.methods.get(action), view.cls.methods.get(HTTP_OF_ACTION[action])))

    def routed(self, view, action):
        """False: no address of the project lets a request reach this action of the view."""
        names = view.cls.attributes.get("http_method_names")
        allowed = base.string_elements(names.value) if names is not None else None
        if allowed is not None and HTTP_OF_ACTION.get(action, action) not in [name.lower() for name in allowed]:
            return False
        actions = set()
        for file, node, around in references(self.model, view.cls):
            if base.is_test_path(file) or len(around) < 2:
                continue
            if isinstance(around[0], ast.Attribute) and around[0].attr == "as_view" and isinstance(around[1], ast.Call):
                given = around[1].args[0] if around[1].args else base.keyword_value(around[1], "actions")
                if not isinstance(given, ast.Dict):
                    return True
                actions |= {base.constant_value(value) for value in given.values}
            elif not isinstance(around[0], ast.Attribute):
                return True   # a router, a subclass, a helper that makes the addresses
        return not actions or action in actions or None in actions

    # ---- which fields ----

    def fields_of(self, serializer):
        """{name: SerializerField}. A mixin of a library or a get_fields() may change the list: then the fields of the model that Meta lists,
        unless the project works the list out from who asks. A field written in the class is left out there, its options are not known."""
        if serializer.fields is not None:
            return serializer.fields
        table = self.model.django.model(serializer.model) if serializer.model else None
        options = serializer.meta.attributes if serializer.meta is not None else {}
        computing = [serializer.cls.methods.get(name) for name in ("get_fields", "get_field_names", "fields")]
        if table is None or table.unknown_base or any(hasattr(item, "node") and self.access.asks_somewhere(item) for item in computing):
            return {}
        listed, left_out, fixed = (self.model.django.texts(options[name].value, options[name].file) if name in options else []
                                   for name in ("fields", "exclude", "read_only_fields"))
        if serializer.all_fields or "fields" in options and self.model.django.constant(options["fields"].value, options["fields"].file) == "__all__":
            listed = list(table.fields)
        if listed is None or left_out is None:
            return {}
        found = {}
        for name in listed:
            field = table.fields.get(name)
            if field is not None and name not in left_out and name not in serializer.cls.attributes:
                editable = (field.keywords or {}).get("editable")
                read_only = bool(field.auto) or (field.type or "").endswith("AutoField") or editable is not None and base.constant_value(editable) is False
                found[name] = SerializerField(name=name, class_name=None, declared=False, write_only=False, model_field=field, file=serializer.cls.file,
                                              read_only=True if read_only or name in (fixed or ()) else None if fixed is None else False)
        return found

    def open_fields(self, serializer):
        kept, table = self.with_option(serializer, "read_only"), self.model.django.model(serializer.model) if serializer.model else None
        # the framework makes a many-to-many field with a table of its own in between read-only
        kept |= {name for name, relation in table.relations.items() if relation.forward and relation.through} if table is not None else set()
        unknown = self.may_hide_any(serializer)
        return {name: field for name, field in self.fields_of(serializer).items()
                if (field.read_only is False or field.read_only is None and field.model_field is not None and not field.declared and not unknown) and name not in serializer.read_only and (field.declared or name not in kept)
                and not (field.class_name or "").endswith("HiddenField")}

    def with_option(self, serializer, option):
        """Meta.extra_kwargs = {"owner": {"read_only": True}}; a name with options that are not written out counts too."""
        meta = serializer.meta
        attribute = meta.attributes.get("extra_kwargs") if meta is not None else None
        found = set()
        value = attribute.value if attribute is not None else None
        for key, options in zip(value.keys, value.values) if isinstance(value, ast.Dict) else ():
            name = self.model.django.constant(key, attribute.file) if key is not None else None
            given = [item for word, item in zip(options.keys, options.values) if word is not None and base.constant_value(word) == option] \
                if isinstance(options, ast.Dict) else [ast.Constant(True)]
            if name and given and base.constant_value(given[0]) is not False:
                found.add(name)
        return found

    def may_hide_any(self, serializer):
        """Meta says of a field that is not known by name that it is read-only. {Keys.TITLE: {"required": False}} hides nothing, whatever the key means."""
        meta = serializer.meta
        if "get_extra_kwargs" in serializer.cls.methods or meta is None:
            return True
        listed, extra = meta.attributes.get("read_only_fields"), meta.attributes.get("extra_kwargs")
        if listed is not None and self.model.django.texts(listed.value, listed.file) is None:
            return True
        if extra is None:
            return False
        if not isinstance(extra.value, ast.Dict):
            return True
        for key, options in zip(extra.value.keys, extra.value.values):
            if key is None or self.model.django.constant(key, extra.file) is None and not (isinstance(options, ast.Dict) and all(
                    isinstance(word, ast.Constant) and (word.value != "read_only" or base.constant_value(item) is False)
                    for word, item in zip(options.keys, options.values))):
                return True
        return False

    # ---- whose is the object ----

    def holds_requester(self, model_name, field):
        """The project's own code that stores the one who asks in this field. A search by it is no proof: the receiver of an invitation
        finds his invitations the same way, and the sender names him."""
        key = (model_name, field)
        if key not in self.requesters:
            self.requesters[key] = self.find_requester(model_name, field)
        return self.requesters[key]

    def written_as_author(self, model_name, field):
        """(file, line) of the field when it is a link to the user model with the name of an author."""
        table = self.model.django.model(model_name)
        written = table.fields.get(field) if table is not None and AUTHOR_FIELD.match(field) and self.leads_to_user(table, field) else None
        return (written.file, written.line) if written is not None and written.file else None

    def is_about(self, call, file, table, family):
        """The query reads this table; also where the table is given: model.objects.filter(owner=user) in a decorator with model=Shop,
        or a query of a base class of the views that serve the table."""
        above = list(self.access.above(call, file))
        for node in [call] + [item for item in above if isinstance(item, ast.Call) and called_name(item) in ROW_LOOKUPS]:   # filter(Q(owner=user))
            read = self.access.read_at(node, file) or self.chained_read(node, file)
            if read is not None:
                return read.model.name in family
        cls = self.model.enclosing_class(call, file)
        if cls is not None and (cls.name in self.managers_of(table) or any(self.serves(info, table) for info in [cls] + list(self.model.subclasses(cls)))):
            return True
        root = (base.dotted_text(call.func) or "").split(".")[0]
        for around in above:   # the parameter may belong to a function further out: a decorator with arguments
            if isinstance(around, (ast.FunctionDef, ast.AsyncFunctionDef)) and root in {item.arg for item in around.args.args + around.args.kwonlyargs}:
                return any(isinstance(node, ast.Call) and called_name(node) == around.name
                           for place, _, near in references(self.model, table.cls) if not base.is_test_path(place) for node in near[:2])
        return False

    def managers_of(self, table):
        """Names of the manager and queryset classes of the table with their bases: objects = NoteQuerySet.as_manager()."""
        found = set()
        for attribute in table.cls.attributes.values():
            value = getattr(attribute, "value", None)
            for node in ast.walk(value) if isinstance(value, ast.Call) else ():
                definition = self.model.resolve(node, attribute.file or table.cls.file) if isinstance(node, (ast.Name, ast.Attribute)) else None
                info = self.model.class_info(definition) if definition is not None and definition.kind == "class" else None
                found |= {item.name for item in info.mro} if info is not None else set()
        return found

    def serves(self, info, table):
        view = self.model.django.view(info)
        return view is not None and self.access.table_of(view) is table

    def leads_to_user(self, table, field):
        relation = table.relations.get(field)
        return relation is not None and relation.forward and not relation.many and self.access.leads_to_person(relation)

    def find_requester(self, model_name, field):
        table = self.model.django.model(model_name)
        if table is None or field not in table.relations or table.relations[field].many or not table.relations[field].forward:
            return None
        family = {table.cls.name} | {item.name for item in self.model.subclasses(table.cls)}
        for receiver, value, statement, file in self.model.stores_of(field):   # order.owner = request.user
            if base.is_test_path(file) or not self.stores_requester(value, file):
                continue
            kind = self.model.type_of(receiver, file)
            if kind.kind == "instance" and kind.name in family if kind is not None else self.is_row_of_view(receiver, file, table):
                return file, statement.lineno
        for file, call, value in self.data_dicts(field):   # self.get_serializer(data={"owner": request.user.pk})
            if self.stores_requester(value, file) and self.filled_model(call, file) in family:
                return file, call.lineno
        for file, call, word in self.keywords(field):
            read = self.access.read_at(call, file) or self.chained_read(call, file)
            name = called_name(call)
            if read is not None and read.model.name in family and name in STORING_CALLS and self.stores_requester(word.value, file):
                return file, call.lineno
            if name == "save" and self.stores_requester(word.value, file) and self.saved_model(call, file) in family:
                return file, call.lineno
            if name == table.cls.short_name and self.stores_requester(word.value, file):   # Order(owner=request.user)
                definition = self.model.resolve(call.func, file)
                if definition is not None and definition.name in family:
                    return file, call.lineno
        return None

    def is_row_of_view(self, node, file, table):
        """def prepare(self, obj, request): obj.owner = request.user, in a view of this table: a base class hands the row over."""
        function = self.model.enclosing_function(node, file) if isinstance(node, ast.Name) else None
        return function is not None and function.cls is not None and node.id in {item.name for item in function.parameters[1:]} and self.serves(function.cls, table)

    def stores_requester(self, value, file, steps=0):
        """The value is the one who asks; for a parameter its callers tell: grant(user_obj) is given the user who gets the right."""
        if not self.access.is_requester(value, file):
            return False
        found = self.access.bindings(value, file) if isinstance(value, ast.Name) else []
        function = self.model.enclosing_function(value, file) if any(item.kind == "parameter" for item in found) else None
        if function is None or steps >= CALLER_STEPS:
            return True
        for site in self.model.possible_callers(function):
            given = call_arguments(function, site.node).get(value.id) if not base.is_test_path(site.file) else None
            if given is not None and not self.stores_requester(given, site.file, steps + 1):
                return False
        return True

    def keywords(self, field):
        """[(file, call, keyword)] of the calls of the project that pass a value under this name."""
        kept = self.model.__dict__["_facts"].setdefault("calls by keyword", {})
        if field not in kept:
            kept[field] = [(file, node, word) for file in self.model.files_with(field) if not base.is_test_path(file)
                           for node in base.all_nodes(self.model.tree(file) or ast.Module([], [])) if isinstance(node, ast.Call) for word in node.keywords if word.arg == field]
        return kept[field]

    def data_dicts(self, field):
        """[(file, call, value)] of the calls that give a dict with this key as data."""
        found = []
        for file, call, word in self.keywords("data"):
            for key, value in zip(word.value.keys, word.value.values) if isinstance(word.value, ast.Dict) else ():
                if key is not None and self.model.django.constant(key, file) == field:
                    found.append((file, call, value))
        return found

    def filled_model(self, call, file):
        """Model of the serializer that a call makes: NoteSerializer(data=...), self.get_serializer(data=...)."""
        definition = self.model.resolve(call.func, file)
        serializer = self.model.django.serializer(definition) if definition is not None and definition.kind == "class" else None
        return serializer.model if serializer is not None else self.saved_model(call, file) if called_name(call) == "get_serializer" else None

    def chained_read(self, call, file):
        """Shop.objects.all().filter(owner=request.user): the read starts further left."""
        node = call.func.value if isinstance(call.func, ast.Attribute) else None
        while isinstance(node, (ast.Call, ast.Attribute)):
            if isinstance(node, ast.Call):
                read = self.access.read_at(node, file)
                if read is not None:
                    return read
                node = node.func
            node = node.value if isinstance(node, ast.Attribute) else None
        return None

    def saved_model(self, call, file):
        """Model of serializer.save(owner=request.user): of the serializer the name holds, or of the one the view declares."""
        kind = self.model.type_of(call.func.value, file) if isinstance(call.func, ast.Attribute) else None
        info = self.model.class_info(kind.name) if kind is not None and kind.kind == "instance" else None
        held = self.model.django.serializer(info) if info is not None else None
        if held is not None and held.model:
            return held.model
        cls = self.model.enclosing_class(call, file)
        view = self.model.django.view(cls) if cls is not None else None
        if view is None:
            return None
        serializer = self.model.django.serializer(view.serializer) if view.serializer else None
        return serializer.model if serializer is not None else view.model

    def set_by_server(self, serializer, way, names):
        """The code that runs with this request puts its own value in place of the client's, or looks at what was sent."""
        if isinstance(way.data, ast.Dict) and all(isinstance(key, ast.Constant) for key in way.data.keys):   # data={"owner": request.user.pk}
            file = way.file
            return not any(key.value in names and self.access.from_client(value, file) for key, value in zip(way.data.keys, way.data.values))
        given = [item.value for item in self.access.bindings(way.data, way.file)] if isinstance(way.data, ast.Name) else [way.data]
        if given and all(picks_others(value, names, way.file) for value in given):
            return True
        if way.action in ("update", "partial_update") and any(keeps_stored(serializer.cls.methods.get("validate_" + name), name) for name in names):
            return True
        checking = CHECKING_METHODS + tuple("validate_" + name for name in names)
        for name, method in serializer.cls.methods.items():
            if hasattr(method, "node") and (name in FIELD_METHODS and self.mentions(method, names, reads=True)
                                            or name in checking and (self.looks_at_sent(method, names) or self.checks_any_field(method))
                                            or name[9:] in names and name.startswith("validate_") and self.access.asks_somewhere(method) or name in STORING_METHODS.get(way.action, ("create", "update"))
                                            and any(self.mentions(item, names) or self.checks_row(item, names) for item in with_helpers(method, serializer.cls))
                                            or name in ("create", "update") and lets_choose(method, names)):
                return True
        cls = way.view.cls if way.view is not None else None
        methods = [cls.methods.get(name) for name in WRITING_METHODS.get(way.action, (way.action,)) + REQUEST_METHODS] if cls is not None else [way.function]
        if any(hasattr(method, "node") and (self.mentions(method, names) or self.checks_row(method, names)) for method in methods):
            return True
        table = self.model.django.model(serializer.model)
        save = table.cls.methods.get("save") if table is not None else None
        return hasattr(save, "node") and any(isinstance(item, ast.Assign) and any(
            isinstance(target, ast.Attribute) and target.attr in names for target in item.targets) for item in save.node.body)

    def looks_at_sent(self, method, names):
        """The method replaces what was sent, refuses it whenever it is there, or reads it next to the one who asks.
        One that reads it for another reason proves nothing: a check that a tree has no loop lets every row of others pass."""
        if self.mentions(method, names, sent=method):
            return True
        context = any(isinstance(node, ast.Call) and any(base.dotted_text(item) == "self.context" for item in node.args + [word.value for word in node.keywords])
                      for node in base.own_nodes(method.node))   # check_shop(data["shop"], self.context)
        return self.mentions(method, names, reads=True) and (context or self.access.asks_somewhere(method) or refuses_key(method, names))

    def is_sent(self, value, method, steps=0):
        """The value is worked out from what the method was given."""
        given = {item.name for item in method.parameters[1:]}
        for node in ast.walk(value) if steps < CALLER_STEPS else ():
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and (node.id in given or any(
                    item.value is not None and item.value is not value and self.is_sent(item.value, method, steps + 1) for item in self.access.bindings(node, method.file))):
                return True
        return False

    def checks_any_field(self, method):
        """for field in LINKS: if not visible(request.user).filter(pk=data[field].pk).exists(): raise. The names stand elsewhere."""
        data = {item.name for item in method.parameters[1:]}
        return any(isinstance(node, ast.Raise) for node in base.own_nodes(method.node)) and self.access.asks_somewhere(method) and any(
            isinstance(node, ast.Subscript) and getattr(node.value, "id", "") in data and isinstance(node.slice, ast.Name)
            or isinstance(node, ast.Call) and called_name(node) == "get" and node.args and isinstance(node.args[0], ast.Name)
            and isinstance(node.func, ast.Attribute) and getattr(node.func.value, "id", "") in data for node in base.own_nodes(method.node))

    def checks_row(self, method, names):
        """shop = validated_data["shop"]; if not may_edit(request.user, shop): raise PermissionDenied."""
        subjects = set()
        for node in base.own_nodes(method.node):
            if isinstance(node, ast.Assign) and any(isinstance(part, ast.Constant) and part.value in names for part in ast.walk(node.value)):
                subjects |= {target.id for target in node.targets if isinstance(target, ast.Name)}
        return bool(subjects) and bool(self.access.checked_in(method, subjects)) or any(self.checks_at_once(node, names, method.file) for node in base.own_nodes(method.node))

    def checks_at_once(self, node, names, file):
        """if validated_data["shop"].owner != request.user: ..., self.check(validated_data["shop"]): the row has no name."""
        def of_row(value):
            return any(isinstance(part, ast.Subscript) and base.constant_value(part.slice) in names or isinstance(part, ast.Call) and called_name(part) == "get"
                       and part.args and base.constant_value(part.args[0]) in names for part in ast.walk(value))
        if isinstance(node, ast.Compare):
            sides = [node.left] + node.comparators
            return any(of_row(side) and any(other is not side and self.access.asks(other, file) for other in sides) for side in sides)
        return isinstance(node, ast.Call) and any(map(of_row, node.args)) and (
            self.access.method_asks(node, file) or any(self.access.asks(item, file) for item in node.args)) and self.access.refuses(node, file)

    def mentions(self, function, names, reads=False, sent=None):
        """serializer.save(owner=...), order.owner = ..., data["owner"] = ..., data.pop("owner"); reads: every text of the name.
        get_object_or_404(Order, owner=request.user) only finds the row: the form may still write another owner into it.
        sent: the method that got the data: Tag(parent=data["parent"]) hands on what was sent and does not replace it, and
        self.instance.parent = before changes the stored row, not the data."""
        def text(node):
            return self.model.django.constant(node, function.file)
        asked = {id(word) for item in ast.walk(function.node) if isinstance(item, ast.Call) and called_name(item) in ROW_LOOKUPS for word in item.keywords}
        for item in ast.walk(function.node):
            if isinstance(item, ast.keyword) and item.arg in names and id(item) not in asked and not (sent is not None and self.is_sent(item.value, sent)):
                return True
            if isinstance(item, ast.Attribute) and item.attr in names and isinstance(item.ctx, ast.Store) and sent is None:
                return True
            if isinstance(item, ast.Constant) and item.value in names and reads:
                return True
            if isinstance(item, ast.Subscript) and isinstance(item.ctx, (ast.Store, ast.Del)) and text(item.slice) in names:
                return True
            if isinstance(item, ast.Call) and called_name(item) in ("pop", "setdefault") and item.args and text(item.args[0]) in names:
                return True
        return False


def refuses_key(method, names):
    """if "owner" in data: raise ..., if data.get("owner"): raise ...: whatever is sent under the name is turned away."""
    for node in base.own_nodes(method.node):
        if isinstance(node, ast.If) and any(isinstance(item, ast.Raise) for item in node.body):
            tests = node.test.values if isinstance(node.test, ast.BoolOp) and isinstance(node.test.op, ast.Or) else [node.test]
            for test in tests:
                if isinstance(test, ast.Compare) and isinstance(test.ops[0], ast.In) and base.constant_value(test.left) in names:
                    return True
                if isinstance(test, ast.Call) and called_name(test) == "get" and test.args and base.constant_value(test.args[0]) in names:
                    return True
    return False


def keeps_stored(method, name):
    """def validate_shop(self, shop): if shop.id != self.instance.shop_id: raise ...: the link of a stored row cannot be changed."""
    return hasattr(method, "node") and len(method.parameters) > 1 and any(
        isinstance(node, ast.If) and any(isinstance(item, ast.Raise) for item in node.body) and any(
            isinstance(part, ast.Compare) and isinstance(part.ops[0], (ast.NotEq, ast.IsNot)) and any(
                isinstance(side, ast.Attribute) and side.attr.removesuffix("_id") == name.removesuffix("_id") for side in [part.left] + part.comparators)
            and any(isinstance(item, ast.Name) and item.id == method.parameters[1].name for item in ast.walk(part)) for part in ast.walk(node.test))
        for node in base.own_nodes(method.node))


def with_helpers(method, cls):
    """The method and the methods of the class it calls: self.set_shop(validated_data)."""
    called = {node.func.attr for node in base.own_nodes(method.node) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
              and getattr(node.func.value, "id", "") == "self"}
    return [method] + [cls.methods[name] for name in sorted(called) if name != method.name and hasattr(cls.methods.get(name), "node")]


def picks_others(value, names, file):
    """{key: request.data[key] for key in ("title", "text") if key in request.data}"""
    if not isinstance(value, ast.DictComp) or len(value.generators) != 1 or base.dotted_text(value.key) != base.dotted_text(value.generators[0].target):
        return False
    keys = project_model().django.texts(value.generators[0].iter, file)
    return keys is not None and not names & set(keys)


def lets_choose(method, names):
    """if "owner" not in validated_data: ... The project fills the field only when the client did not: he may name somebody else."""
    return any(isinstance(node, ast.Compare) and isinstance(node.ops[0], (ast.In, ast.NotIn)) and base.constant_value(node.left) in names
               for node in base.own_nodes(method.node))
