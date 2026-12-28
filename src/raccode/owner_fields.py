"""Whose is the row: does the project decide by a field who may see or change an object, and can a client write that field.

    owner_fields().state(serializer, name)            OWNER_DECIDES: a client writes the field and the project compares it with the one who asks;
                                                      OWNER_UNKNOWN: a client may write it, but no such place is found, or the server seems to fill it, or only staff seems to send it
    owner_fields().form_state(form class, name)       the same for a form of a view
    owner_fields().decides_by(model_name, field)      (file, line) where the project compares the field with the one who asks

A field nobody asks about only tells who made the row: a wrong name in it opens nothing."""
import ast
import re

from raccode.access_doubts import view_doubts, way_doubts
from raccode.model import base
from raccode.model.reach import named_nodes
from raccode.open_links import form_users
from raccode.row_access import USER_PARAMETER
from raccode.serializer_ways import CALLER_STEPS, ROW_LOOKUPS, WRITING_METHODS, serializer_input
from raccode.shared import call_arguments, project_model
from raccode.syntax import called_name

OWNER_DECIDES, OWNER_UNKNOWN = "proven", "open"
MAXIMUM_CALL_SITES = 40
MEMBERSHIP_FIELDS = 4   # the id, the person, a role and a date
RIGHTS_CALL = re.compile(r"(?i)permission|permitted|(?:^|_)can_|allowed|authori[sz]|access|for_user|visible_|(?:^|_)may_")


def owner_fields():
    kept = project_model().__dict__.setdefault("_facts", {})
    if "owner_fields" not in kept:
        kept["owner_fields"] = OwnerFields(serializer_input())
    return kept["owner_fields"]


def strip_text(node):
    """str(order.owner_id) == str(request.user.id) compares the two ids."""
    return node.args[0] if isinstance(node, ast.Call) and called_name(node) in ("str", "int") and len(node.args) == 1 else node


class OwnerFields:
    def __init__(self, inputs):
        self.inputs, self.access, self.model = inputs, inputs.access, inputs.model
        self.known = {}

    def state(self, serializer, name):
        ways = [way for way in self.inputs.ways(serializer) if not way.staff]
        field = self.inputs.open_fields(serializer).get(name)
        stored = (field.source or name).split(".")[0] if field is not None else name
        names = {name, stored}
        # a sign that the server fills the field proves little: it may do so on one way, or for another table. It makes a question of the finding, never silence
        looked_at = any(hasattr(method, "node") and any(isinstance(node, ast.Raise) for node in base.own_nodes(method.node)) and self.inputs.mentions(method, names, reads=True)
                        for method in (serializer.cls.methods.get("validate"), *(serializer.cls.methods.get("validate_" + item) for item in names)))
        looked_at = looked_at or self.hands_to_refusal([serializer.cls.methods.get("validate"), *(
            way.view.cls.methods.get(item) for way in ways if way.view is not None and way.view.cls is not None for item in WRITING_METHODS.get(way.action, ()))])
        looked_at = looked_at or self.always_sets(serializer, names) or field is not None and not field.declared and self.shows_whole_rows(serializer)
        clear = not looked_at and any(not self.inputs.set_by_server(serializer, way, names) and not way_doubts(way, serializer, names) for way in ways)
        return OWNER_DECIDES if clear and field is not None and serializer.model and self.is_owner(serializer.model, stored) else OWNER_UNKNOWN

    def hands_to_refusal(self, methods):
        """self._require_member(shop), same_company(self, attrs): a function of the project that raises stands on the way."""
        return any(hasattr(target, "node") and any(isinstance(node, ast.Raise) for node in base.own_nodes(target.node))
                   for method in methods if hasattr(method, "node") for call in base.own_nodes(method.node) if isinstance(call, ast.Call)
                   for target in self.model.resolve_call(call, method.file)[:2])

    def shows_whole_rows(self, serializer):
        """depth = 1 in Meta: the links nobody declared are shown as whole rows, and such a field takes no data."""
        depth = serializer.meta.attributes.get("depth") if serializer.meta is not None else None
        value = base.constant_value(depth.value) if depth is not None and depth.value is not None else None
        return isinstance(value, int) and value > 0

    def always_sets(self, serializer, names):
        """super().save(owner=self.context["request"].user) in save(), attrs["owner"] = ... in validate(): on every way, whatever was sent."""
        save, validate = serializer.cls.methods.get("save"), serializer.cls.methods.get("validate")
        stored = [node for node in base.own_nodes(save.node) if isinstance(node, ast.Call) and called_name(node) == "save"] if hasattr(save, "node") else []
        if stored and all(any(word.arg in names and self.access.asks(word.value, save.file) for word in node.keywords) for node in stored):
            return True
        return hasattr(validate, "node") and any(
            isinstance(item, ast.Assign) and self.access.asks(item.value, validate.file) and any(
                isinstance(target, ast.Subscript) and base.constant_value(target.slice) in names for target in item.targets) for item in validate.node.body)

    def is_owner(self, model_name, field):
        """The project decides by the field who may see or change the row. A table «who is in which group» is filled by those who give the places:
        there the person is the content of the row, unless the project puts the one who asks into it."""
        return self.decides_by(model_name, field) is not None and (not self.is_membership(model_name, field) or bool(
            self.inputs.holds_requester(model_name, field) or self.inputs.written_as_author(model_name, field)))

    def is_membership(self, model_name, field):
        """A person, a row of another table and hardly a word of its own."""
        table = self.model.django.model(model_name)
        links = [item for item in table.relations.values() if item.forward and not item.many and item.name != field] if table is not None else []
        return bool(links) and len(table.fields) - len(links) <= MEMBERSHIP_FIELDS

    def form_state(self, info, name):
        """A form that no view of the project fills is not known to take anything."""
        views = form_users(info, set())
        meta = next((meta for meta in (self.model.django.meta_class(item) for item in info.mro if hasattr(item, "own_attributes")) if meta is not None), None)
        named = meta.attributes.get("model") if meta is not None else None
        table = self.model.django.model(self.model.resolved_name(base.dotted_text(named.value) or "", named.file)) if named is not None and named.value is not None else None
        clear = any(not any(self.inputs.mentions(part, {name}) for part in parts) and not (view_doubts(place) if hasattr(place, "own_methods") else view_doubts(place.cls, place))
                    for place, parts, _, _ in views)
        clear = clear and not {"is_valid", "save"} & set(getattr(info, "own_methods", ()))   # they may do without the data
        return OWNER_DECIDES if clear and table is not None and self.is_owner(table.name, name) else OWNER_UNKNOWN

    # ---- does the project decide by the field ----

    def decides_by(self, model_name, field):
        """(file, line) where the project compares this field of the table with the one who asks: filter(owner=request.user), row.owner == user.
        A field nobody asks about only tells who made the row: a wrong name in it opens nothing."""
        key = ("decides", model_name, field)
        if key not in self.known:
            table = self.model.django.model(model_name)
            self.known[key] = self.find_decision(table, field) if table is not None else None
        return self.known[key]

    def find_decision(self, table, field):
        family = {table.cls.name} | {item.name for item in self.model.subclasses(table.cls)}
        for name in (field, field + "_id", field + "__id"):
            for file, call, word in self.inputs.keywords(name):
                if called_name(call) in ROW_LOOKUPS and self.given_requester(word.value, file) and self.inputs.is_about(call, file, table, family):
                    return file, call.lineno
        relation = table.relations.get(field)
        for name in {relation.related_name, table.cls.short_name.lower() + "_set"} - {None} if relation is not None else ():   # request.user.notes.get(pk=pk)
            for file in self.model.files_with(name):
                node = next((node for node in named_nodes(self.model, file).get(name, ()) if isinstance(node, ast.Attribute)
                             and self.access.asks(node.value, file)), None) if not base.is_test_path(file) and self.model.tree(file) is not None else None
                if node is not None:
                    return file, node.lineno
        for file, node, side, value in self.comparisons(field):
            if self.given_requester(value, file):
                kind = self.model.type_of(side.value, file)
                if kind.name in family if kind is not None and kind.kind == "instance" else self.is_checked_object(side.value, node, file, table):
                    return file, node.lineno
        return self.acts_for_author(table, field, family)

    def acts_for_author(self, table, field, family):
        """check_tools(user=workflow.created_by): the project asks what this person may do, so a client who names another one gets his rights."""
        for file in self.model.files_with(field):
            named = named_nodes(self.model, file).get(field, ()) if not base.is_test_path(file) and self.model.tree(file) is not None else ()
            for node in named:
                function = self.model.enclosing_function(node, file) if isinstance(node, ast.Attribute) and self.is_row_of(node.value, file, table, family) else None
                if function is None:
                    continue
                around = next(iter(self.access.above(node, file)), None)
                names = {target.id for target in around.targets if isinstance(target, ast.Name)} if isinstance(around, ast.Assign) and around.value is node else set()
                for call in base.own_nodes(function.node):
                    if isinstance(call, ast.Call) and self.hands_to_rights(call, file, lambda value: value is node or isinstance(value, ast.Name) and value.id in names):
                        return file, node.lineno
        return None

    def is_row_of(self, node, file, table, family):
        """tool.workflow is a Workflow: by its type, or by its name when the type is not known."""
        kind = self.model.type_of(node, file)
        return kind.name in family if kind is not None and kind.kind == "instance" else kind is None and (
            base.last_part(base.dotted_text(node) or "").replace("_", "").lower() == table.cls.short_name.lower())

    def hands_to_rights(self, call, file, is_person, steps=0):
        """The person goes into a question about rights: may_use(person), Tool.objects.for_user(person), or a function that asks one."""
        if RIGHTS_CALL.search(called_name(call)) and isinstance(call.func, ast.Attribute) and is_person(call.func.value):
            return True   # person.has_permission(tool)
        if any(is_person(value) for value in call.args + [word.value for word in call.keywords]):
            if RIGHTS_CALL.search(called_name(call)):
                return True
            for function in self.model.resolve_call(call, file)[:2] if steps < CALLER_STEPS else ():
                given = {name for name, value in call_arguments(function, call).items() if is_person(value) and USER_PARAMETER.match(name)}
                if given and any(isinstance(node, ast.Call) and self.hands_to_rights(
                        node, function.file, lambda value: isinstance(value, ast.Name) and value.id in given, steps + 1) for node in base.own_nodes(function.node)):
                    return True
        return False

    def given_requester(self, value, file):
        """The one who asks, or a parameter that some caller gives him: of(person) called as Diary.objects.of(request.user)."""
        if self.access.asks(value, file):
            return True
        found = self.access.bindings(value, file) if isinstance(value, ast.Name) else []
        function = self.model.enclosing_function(value, file) if any(item.kind == "parameter" for item in found) else None
        return function is not None and any(self.access.asks(call_arguments(function, site.node).get(value.id), site.file)
                                            for site in self.model.possible_callers(function)[:MAXIMUM_CALL_SITES] if not base.is_test_path(site.file))

    def is_checked_object(self, node, compare, file, table):
        """has_object_permission(self, request, view, obj): obj is a row of the views that name this class."""
        function = self.model.enclosing_function(compare, file)
        if function is None or function.cls is None or function.name != "has_object_permission" or not isinstance(node, ast.Name) \
                or node.id != function.parameters[-1].name:
            return False
        return any(view.cls is not None and self.access.table_of(view) is table and function.cls.short_name in " ".join(view.permissions or ())
                   for view in self.model.django.views.values())

    def comparisons(self, field):
        """[(file, compare, attribute, other side)] of the comparisons of an attribute with this name, or of its id."""
        kept = self.model.__dict__["_facts"].setdefault("compared attributes", {})
        if not kept:
            kept[""] = []
            for file in self.model.files:
                tree = self.model.tree(file) if not base.is_test_path(file) else None
                for node in ast.walk(tree) if tree is not None else ():
                    if not isinstance(node, ast.Compare) or len(node.ops) != 1 or not isinstance(node.ops[0], (ast.Eq, ast.NotEq, ast.Is, ast.IsNot)):
                        continue
                    left, right = strip_text(node.left), strip_text(node.comparators[0])
                    for side, other in ((left, right), (right, left)):
                        while isinstance(side, ast.Attribute) and side.attr in ("id", "pk"):
                            side = side.value
                        if isinstance(side, ast.Attribute):
                            kept.setdefault(side.attr.removesuffix("_id"), []).append((file, node, side, other))
        return kept.get(field, ())
