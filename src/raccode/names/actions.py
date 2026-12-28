"""Names of actions of a viewset that no method of it answers to: self.action == "lst", as_view({"get": "lst"})."""
import ast

from raccode.model.base import all_nodes, ExternalClass, constant_value, dotted_text, last_part
from raccode.names.closed import MISSING, Answer
from raccode.names.queries import Hit

VIEWSET = "rest_framework.viewsets.ViewSetMixin"
OTHER_ACTIONS = {"metadata", "options", "head"}   # DRF sets them itself for OPTIONS and HEAD


class ActionNames:
    def __init__(self, offers):
        self.model, self.offers = offers.model, offers
        self._given = None

    def find(self, file):
        source = self.model.source(file)
        if self.model.tree(file) is None:
            return
        if ".action" in source:
            for qualname in self.model.project.summary(file)["c"]:
                info = self.model.class_by_name(file, qualname)
                if info is not None and info.node is not None and self.model.is_subclass(info, VIEWSET):
                    yield from self._check_viewset(info, file)
        if "as_view(" in source:
            for node in all_nodes(self.model.tree(file)):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "as_view" and node.args \
                        and isinstance(node.args[0], ast.Dict):
                    yield from self._check_as_view(node, file)

    def _check_as_view(self, call, file):
        """OrderViewSet.as_view({"get": "list"}): the class must have the methods."""
        definition = self.model.resolve(call.func.value, file) if dotted_text(call.func.value) else None
        info = self.model.class_info(definition) if definition is not None and definition.file else None
        if info is None or not self.model.is_subclass(info, VIEWSET):
            return
        for value in call.args[0].values:
            name = constant_value(value)
            if isinstance(name, str) and self.offers.is_closed(info) and self.offers.attribute(info, name).state == MISSING:
                yield Hit(sub_rule="viewset-action", file=file, line=value.lineno, name=name, target="as_view",
                          answer=Answer(state=MISSING, part=name, owner=info.short_name, kind="method", known=list(info.methods)))

    def _check_viewset(self, info, file):
        family = [info] + self.model.subclasses(info)
        if not all(self.offers.is_closed(item) for item in family) or any(len(item.bases) > 1 for item in family[1:]):
            return
        names = OTHER_ACTIONS.union(*(self._actions(item) for item in family))
        for method in info.own_methods.values():
            for node in ast.walk(method.node):
                for name, place in self._compared(node, info):
                    if name not in names and name not in self._given_by_text():
                        yield Hit(sub_rule="viewset-action", file=file, line=place.lineno, name=name, target="self.action",
                                  answer=Answer(state=MISSING, part=name, owner=info.short_name, kind="action", known=names))

    def _given_by_text(self):
        """Texts the project itself gives to something called an action: view.action = "preview", OrderViewSet(action="preview")."""
        if self._given is None:
            self._given = set()
            for file in self.model.files:
                if "action" in self.model.source(file) and self.model.tree(file) is not None:
                    self._given.update(value for value in map(constant_value, given_actions(self.model.tree(file))) if isinstance(value, str))
        return self._given

    @staticmethod
    def _actions(info):
        """Every method a route may name: the actions of DRF, @action methods, any other public one (as_view names it)."""
        return {name for item in info.mro for name in (item.members if isinstance(item, ExternalClass) else [*item.own_methods, *(
            name for name, attribute in item.own_attributes.items() if isinstance(attribute.value, (ast.Call, ast.Name, ast.Attribute)))])   # export = export_action()
                if not name.startswith("_")}

    def _compared(self, node, info):
        """[(text, node)] of self.action == "list", self.action in ("list", ...), self.classes[self.action]."""
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            left, right = node.left, node.comparators[0]
            if is_action(right):
                left, right = right, left
            if not is_action(left):
                return []
            if isinstance(node.ops[0], (ast.Eq, ast.NotEq)):
                return [(right.value, right)] if isinstance(constant_value(right), str) else []
            return [(item.value, item) for item in getattr(right, "elts", []) if isinstance(constant_value(item), str)]
        if isinstance(node, ast.Dict) or not isinstance(node, (ast.Subscript, ast.Call)):
            return []
        table = None
        if isinstance(node, ast.Subscript) and is_action(node.slice):
            table = node.value
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get" and node.args and is_action(node.args[0]):
            table = node.func.value
        if isinstance(table, ast.Dict):
            return [(key.value, key) for key in table.keys if isinstance(constant_value(key), str)]
        return []


def given_actions(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg and node.arg.endswith("action"):
            yield node.value
        elif isinstance(node, ast.Assign) and any((last_part(dotted_text(target) or "") or "").endswith("action") for target in node.targets):
            yield node.value


def is_action(node):
    return dotted_text(node) == "self.action"
