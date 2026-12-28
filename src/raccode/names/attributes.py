"""getattr(order, "titel", None), hasattr(order, "titel"): the name is a text no type checker reads. When the class has no such
attribute, the default is given every time and nobody sees the mistake."""
import ast

from raccode.model import library
from raccode.model.base import all_nodes, constant_value, parameters_of
from raccode.names.closed import MISSING, Answer
from raccode.names.queries import Hit

DUCK_NAMES = {"read", "dict", "json", "model_dump", "to_dict", "as_dict", "_asdict", "tolist", "getlist", "all"}


class AttributeNames:
    def __init__(self, offers, texts):
        self.model, self.offers = offers.model, offers

    def find(self, file):
        source = self.model.source(file)
        if "getattr(" not in source and "hasattr(" not in source or self.model.tree(file) is None:
            return
        for node in all_nodes(self.model.tree(file)):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("getattr", "hasattr") and len(node.args) > 1):
                continue
            name = constant_value(node.args[1])
            if not isinstance(name, str) or node.func.id == "getattr" and len(node.args) == 2:   # ruff B009, then the type checker
                continue
            self.offers.budget.check()
            answer = self.answer_for(node, name, file)
            if answer is not None and answer.state == MISSING:
                yield Hit(sub_rule="key-as-attribute" if answer.owner == "dict" else "attribute-text", file=file, line=node.lineno, name=name,
                          answer=answer, target=node.func.id)

    def answer_for(self, call, name, file):
        receiver = call.args[0]
        if isinstance(receiver, ast.Name) and receiver.id in ("self", "cls", "mcs"):
            return None   # a class asks about itself for what a class below it may add
        found = self.model.type_of(receiver, file)
        if found is None or found.kind != "instance" or found.name == "builtins.object":
            return None
        if isinstance(receiver, ast.Name) and self._is_loose(receiver, call, file):
            return None
        info = self.model.class_info(found.definition) if found.definition is not None else None
        if info is not None:
            return self.offers.attribute(info, name)
        if found.name == "builtins.dict" and name not in library.class_entry("builtins.dict")[1] and self._is_key(call, name, file):
            return Answer(state=MISSING, part=name, owner="dict", kind="attribute", known=library.class_entry(found.name)[1])
        return None

    def _is_loose(self, receiver, call, file):
        """A parameter marked Self, or one the function also tests with isinstance(): the annotation is not the whole truth."""
        function = self.model.enclosing_function(call, file)
        if function is None:
            return False
        for item in parameters_of(function.node):
            if item.name == receiver.id and item.annotation is not None and "Self" in ast.unparse(item.annotation):
                return True
        return any(isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "isinstance" and node.args
                   and isinstance(node.args[0], ast.Name) and node.args[0].id == receiver.id for node in ast.walk(function.node))

    def _is_key(self, call, name, file):
        """The names of a dictionary are keys: getattr() with a default never finds one. hasattr(value, "items") asks which kind of
        object it is; it counts only when the function reads the same name as a key."""
        if call.func.id == "getattr":
            return name not in DUCK_NAMES
        function = self.model.enclosing_function(call, file)
        text = ast.unparse(call.args[0])
        for node in ast.walk(function.node) if function is not None else ():
            if isinstance(node, ast.Subscript) and constant_value(node.slice) == name and ast.unparse(node.value) == text:
                return True
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("get", "pop") and node.args \
                    and constant_value(node.args[0]) == name and ast.unparse(node.func.value) == text:
                return True
        return False
