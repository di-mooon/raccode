"""What a place calls its value, for a place whose type is not known: names that say the vocabulary in full (notification_type and
NotificationType, item_type and ITEM_TYPE_SAMPLE), and the other literals written next to the value.
Part of the search for repeated constants (slots/api.py)."""
import ast
import re

from raccode.model.base import FUNCTION_NODES, all_nodes, constant_value, dotted_text, last_part
from raccode.slots.vocabulary import literal_of, value_key

WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")
FORM_WORDS = {"enum", "choice", "choices", "constant", "constants", "const", "consts"}   # how the names are stored, not what they mean
KEY_READERS = {"get", "pop", "setdefault"}
# Words of a public protocol: an enum of the project that holds them is one of many places that write them
STANDARD_TEXTS = {item for method in ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "TRACE", "CONNECT") for item in (method, method.lower())} | {
    "http", "https", "ftp", "ws", "wss", "ipv4", "ipv6", "tcp", "udp", "utf-8", "utf8", "ascii", "true", "false", "yes", "no", "on", "off", "null", "none", "None", "asc", "desc",
    "string", "integer", "number", "boolean", "object", "array", "float", "int", "str", "bool", "dict", "list", "date", "datetime", "time", "text"}
# Names of actions in every framework, not a word of one vocabulary
ACTIONS = {"create", "retrieve", "update", "partial_update", "destroy", "delete", "list", "add", "change", "view", "get", "set"}
# Names of the lists that hold names of fields or columns, not values
FIELD_LISTS = {"fields", "exclude", "ordering", "read_only_fields", "list_display", "list_filter", "search_fields", "update_fields", "required", "columns", "headers", "fieldnames",
               "unique_together", "index_together", "only", "defer", "properties", "__all__", "__slots__", "names", "keys"}
FIELD_CALLS = {"values", "values_list", "order_by", "select_related", "prefetch_related", "only", "defer", "distinct", "latest", "earliest", "F", "Prefetch", "OuterRef", "getattr",
               "hasattr", "setattr", "delattr", "Index", "UniqueConstraint", "attrgetter", "itemgetter"}
FIELD_WORDS = {"field", "fieldset", "column", "attribute", "attr"}   # raw_id_fields = (...), for field_name in (...)


def words_of(name):
    """("notification", "type") of notification_type, NotificationType and NOTIFICATION_TYPES."""
    words = [word.lower() for word in WORD.findall(name)]
    while len(words) > 1 and words[-1] in FORM_WORDS:
        words.pop()
    return tuple(singular(word) for word in words)


def singular(word):
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith(("sses", "uses", "xes")):
        return word[:-2]
    return word[:-1] if word.endswith("s") and not word.endswith(("ss", "us", "is")) and len(word) > 3 else word


def name_of(node):
    """Name of the value an expression reads: x.status, status, x["status"], x.get("status"), getattr(x, "status")."""
    if isinstance(node, ast.Await):
        return name_of(node.value)
    if isinstance(node, ast.Attribute):
        return name_of(node.value) if node.attr in ("value", "name") else node.attr
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Subscript) and isinstance(constant_value(node.slice), str):
        return node.slice.value
    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Attribute) and node.func.attr in KEY_READERS and node.args and isinstance(constant_value(node.args[0]), str):
            return node.args[0].value
        if isinstance(node.func, ast.Attribute) and node.func.attr in ("lower", "upper", "strip") and not node.args:
            return name_of(node.func.value)
        if isinstance(node.func, ast.Name) and node.func.id == "getattr" and len(node.args) >= 2 and isinstance(constant_value(node.args[1]), str):
            return node.args[1].value
        if isinstance(node.func, ast.Name) and node.func.id == "str" and len(node.args) == 1:
            return name_of(node.args[0])
    return None


class PlaceNames:
    def __init__(self, places):
        self.places = places
        self.let_go()

    def let_go(self):
        self._compared, self._beside = {}, {}

    @property
    def model(self):
        return self.places.model

    @staticmethod
    def _whole_value(node, parents):
        """(the value the literal is, or is one choice of, its parent, the other choices, the collection that holds them)."""
        siblings, parent, collection = [], parents.get(node), None
        while True:
            if isinstance(parent, (ast.Tuple, ast.List, ast.Set)) and collection is None:
                collection = parent
                siblings = [item for item in parent.elts if literal_of(item) is not None]
                if len(siblings) != len(parent.elts):
                    siblings = []
            elif not (isinstance(parent, ast.IfExp) and parent.test is not node or isinstance(parent, ast.BoolOp) and collection is None):
                return node, parent, siblings, collection
            node, parent = parent, parents.get(parent)

    def around(self, node, file):
        """(name of the place or None, [literal nodes written for the same value], form)."""
        parents = self.places.parents(file)
        node, parent, siblings, collection = self._whole_value(node, parents)
        if isinstance(parent, ast.Compare) and len(parent.ops) == 1:
            other = parent.comparators[0] if node is parent.left else parent.left
            if collection is not None and node is parent.left or isinstance(parent.ops[0], (ast.In, ast.NotIn)) and node is parent.left:
                return None, siblings, "contains"
            return name_of(other), siblings + self._others(other, file), "compare"
        if isinstance(parent, ast.MatchValue):
            statement = parent
            while statement is not None and not isinstance(statement, ast.Match):
                statement = parents.get(statement)
            if statement is not None:
                return name_of(statement.subject), [item.value for case in statement.cases for item in ast.walk(case.pattern) if isinstance(item, ast.MatchValue)], "case"
        if isinstance(parent, ast.keyword) and parent.arg:
            return parent.arg.split("__")[-2] if parent.arg.endswith("__in") else parent.arg.split("__")[-1], siblings, "keyword"
        if isinstance(parent, (ast.Assign, ast.AnnAssign)) and node is parent.value:
            target = parent.targets[0] if isinstance(parent, ast.Assign) else parent.target
            return name_of(target), siblings, "assign"
        if isinstance(parent, ast.Dict) and node in parent.values and isinstance(constant_value(parent.keys[parent.values.index(node)]), str):
            return parent.keys[parent.values.index(node)].value, siblings, "entry"
        if isinstance(parent, ast.arguments):
            function = parents.get(parent)
            info = self.model.function_info(function, file) if isinstance(function, FUNCTION_NODES) else None
            for parameter in info.parameters if info is not None else ():
                if parameter.default is node:
                    return parameter.name, siblings, "default"
        if isinstance(parent, ast.Call) and node in parent.args:
            index = parent.args.index(node)
            called = last_part(dotted_text(parent.func) or "") or getattr(parent.func, "attr", "")
            if (called in KEY_READERS and index == 1 or called == "getattr" and index == 2) and name_of(parent):
                return name_of(parent), siblings, "default"
            for info in self.model.resolve_call(parent, file)[:1]:
                slot = self.places._parameter_slot(info, parent, index)
                if slot is not None:
                    return slot.key[-1], siblings, "positional"
        return None, siblings, "other"

    def _other_side(self, node, file):
        """The expression the value is compared with or given to; None for an argument and an entry."""
        node, parent, _siblings, _collection = self._whole_value(node, self.places.parents(file))
        if isinstance(parent, ast.Compare) and len(parent.ops) == 1:
            return parent.comparators[0] if node is parent.left else parent.left
        if isinstance(parent, ast.MatchValue):
            parents = self.places.parents(file)
            while parent is not None and not isinstance(parent, ast.Match):
                parent = parents.get(parent)
            return parent.subject if parent is not None else None
        if isinstance(parent, (ast.Assign, ast.AnnAssign)) and node is parent.value:
            return parent.targets[0] if isinstance(parent, ast.Assign) else parent.target
        return None

    def is_name_of_member(self, node, file):
        """The text is what a member is called, not what it holds: status.name == "PAID"; name = status.name; Status[name]."""
        expression = self._other_side(node, file)
        if isinstance(expression, ast.Attribute):
            return expression.attr == "name"
        function = self.model.enclosing_function(node, file) if isinstance(expression, ast.Name) else None
        if function is None:
            return False
        given = [item.value for item in ast.walk(function.node) if isinstance(item, ast.Assign) and any(isinstance(target, ast.Name) and target.id == expression.id for target in item.targets)]
        if any(isinstance(value, ast.Attribute) and value.attr == "name" for value in given):
            return True
        return any(isinstance(item, ast.Subscript) and isinstance(item.slice, ast.Name) and item.slice.id == expression.id and self._is_enum(item.value, file) for item in ast.walk(function.node))

    def _is_enum(self, node, file):
        info = self.model.class_info(self.model.resolve(node, file)) if dotted_text(node) else None
        vocabulary = self.places.vocabularies.of_class(info) if info is not None else None
        return vocabulary is not None and vocabulary.is_enum

    def is_the_attribute_itself(self, node, file, constant):
        """item.TYPE_NAME == "disk" reads the attribute that Disk.TYPE_NAME = "disk" sets: every class says its own word there, Disk.TYPE_NAME is no name for it."""
        return constant.owner is not None and not constant.is_enum and name_of(self._other_side(node, file)) == last_part(constant.name)

    def _others(self, expression, file):
        """Literals the same expression is compared with in the same function."""
        function = self.model.enclosing_function(expression, file)
        key = (file, function.line if function is not None else 0)
        if key not in self._compared:
            found = self._compared[key] = {}
            for node in ast.walk(function.node) if function is not None else ():
                if isinstance(node, ast.Compare) and len(node.ops) == 1:
                    for item in node.comparators[0].elts if isinstance(node.comparators[0], (ast.Tuple, ast.List, ast.Set)) else [node.comparators[0]]:
                        if literal_of(item) is not None:
                            found.setdefault(ast.unparse(node.left), []).append(item)
        return self._compared[key].get(ast.unparse(expression), [])

    # ---- constants written for the same expression ----
    def beside(self, node, file):
        """[Constant] the same expression is compared with elsewhere: `ref.carrier.type == CarrierType.PIGEON` a few lines above `ref.carrier.type == "pigeon"`,
        `action in AUTOMATIC_ACTIONS` where the tuple holds the names. A local name counts in its function only, a dotted one in the whole file."""
        parents = self.places.parents(file)
        while isinstance(parents.get(node), (ast.Tuple, ast.List, ast.Set)):
            node = parents[node]
        compare = parents.get(node)
        if not isinstance(compare, ast.Compare) or len(compare.ops) != 1 or node is compare.left and isinstance(compare.ops[0], (ast.In, ast.NotIn)):
            return []   # "equal" in operator: a part of the text, not one of its values
        other = compare.comparators[0] if node is compare.left else compare.left
        if isinstance(other, (ast.Constant, ast.Tuple, ast.List, ast.Set, ast.Dict)):
            return []
        return [constant for constant, _line in self._written_for(file).get(self._scope_key(other, file), ())]

    def _scope_key(self, expression, file):
        text = ast.unparse(expression)
        if isinstance(expression, ast.Name) or text.startswith(("self.", "cls.")):
            holder = self.model.enclosing_function(expression, file) if isinstance(expression, ast.Name) else self.model.enclosing_class(expression, file)
            return text, getattr(holder, "line", 0)
        return text, None

    def _written_for(self, file):
        if file not in self._beside:
            found = self._beside[file] = {}
            tree = self.model.tree(file)
            for node in all_nodes(tree) if tree is not None else ():
                if not isinstance(node, ast.Compare) or len(node.ops) != 1 or isinstance(node.left, (ast.Constant, ast.Call)) and not name_of(node.left):
                    continue
                for constant in self._constants_in(node.comparators[0], file):
                    found.setdefault(self._scope_key(node.left, file), []).append((constant, node.lineno))
        return self._beside[file]

    def _constants_in(self, node, file, depth=0):
        """Named constants of a value: Status.PAID, (Status.PAID, Status.NEW), FINAL_STATUSES."""
        vocabularies = self.places.vocabularies
        if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
            return [constant for item in node.elts for constant in self._constants_in(item, file, depth + 1)]
        if isinstance(node, ast.Call) and len(node.args) == 1 and last_part(dotted_text(node.func) or "") in ("frozenset", "set", "tuple", "list"):
            return self._constants_in(node.args[0], file, depth + 1)
        if not isinstance(node, (ast.Name, ast.Attribute)) or depth > 4:
            return []
        constant = vocabularies.constant_at(node, file)
        if constant is not None:
            return [constant]
        definition = self.model.resolve(node, file) if dotted_text(node) else None
        if definition is not None and definition.file and definition.kind in ("constant", "attribute"):
            value = self.model.value_of(definition)
            if value is not None and not isinstance(value, (ast.Name, ast.Attribute)):
                return self._constants_in(value, definition.file, depth + 1)
        return []

    # ---- places where a text is no value of a vocabulary ----
    def names_something_else(self, node, file):
        """A name of a field, a part of a type, the definition of a constant."""
        parents, child, parent = self.places.parents(file), node, self.places.parents(file).get(node)
        while parent is not None and not isinstance(parent, ast.stmt):
            if isinstance(parent, ast.Subscript) and child is parent.slice:   # Literal["a", "b"], rows["a"]
                return True
            if isinstance(parent, ast.Call) and last_part(dotted_text(parent.func) or "") in FIELD_CALLS and child in parent.args[:1 if last_part(dotted_text(parent.func) or "") == "getattr" else None]:
                return True
            if isinstance(parent, ast.keyword) and parent.arg in FIELD_LISTS:
                return True
            if isinstance(parent, ast.Dict) and child in parent.values and constant_value(parent.keys[parent.values.index(child)]) in FIELD_LISTS:
                return True
            child, parent = parent, parents.get(parent)
        if isinstance(parents.get(parent), ast.ClassDef) and isinstance(parent, (ast.Assign, ast.AnnAssign)):
            info = self.model.enclosing_class(node, file)
            vocabulary = self.places.vocabularies.of_class(info) if info is not None else None
            if vocabulary is not None and vocabulary.is_enum:   # paid = "paid" gives the name, it does not use one
                return True
        if isinstance(parent, ast.AnnAssign) and child is parent.annotation:
            return True
        if isinstance(parent, (ast.Assign, ast.AnnAssign)):
            for target in parent.targets if isinstance(parent, ast.Assign) else [parent.target]:
                name = last_part(dotted_text(target) or "")
                if name in FIELD_LISTS or name.isupper() and (child is node):   # KIND_DISK = "disk" is a constant itself
                    return True
                if isinstance(parents.get(parent), ast.ClassDef) and words_of(name)[-1:] and words_of(name)[-1] in FIELD_WORDS:
                    return True
        if isinstance(parent, (ast.For, ast.AsyncFor)) and child is parent.iter and isinstance(parent.target, ast.Name) and FIELD_WORDS & set(words_of(parent.target.id)):
            return True
        return False


def says_vocabulary(place_name, constant, vocabulary):
    """Number of words of the place name when it is the name of the vocabulary; 0 when it is not."""
    words = words_of(place_name)
    if not words:
        return 0
    if vocabulary.kind == "class":
        parts = vocabulary.name.split(".")
        for start in range(len(parts)):
            if words == tuple(word for part in parts[start:] for word in words_of(part)):
                return len(words)
        return 0
    if isinstance(constant.value, str):   # item_type and ITEM_TYPE_SAMPLE = "sample"
        name, value = words_of(constant.name), words_of(constant.value)
        if value and name == words + value:
            return len(words)
        if value and vocabulary.kind == "single" and name[:len(value)] == value and name[len(value):][-len(words):] == words:   # type and GEOPOINT_BIND_TYPE = "geopoint"
            return 1
    return 0


def is_specific(text):
    """Several words or a sign that no plain word has: apply_order, $encrypted$, django.db.backends.postgresql."""
    return len(text) >= 6 and (len(words_of(text)) >= 2 or any(not char.isalnum() and not char.isspace() for char in text))


def distinct(nodes):
    return {value_key(literal_of(node)) for node in nodes if literal_of(node) not in (None, "")}


def telling(values):
    """Values that say something about the vocabulary: texts that are no words of a public protocol and no "0" and "1"."""
    return {key for key in values if isinstance(key[1], str) and key[1] not in STANDARD_TEXTS and any(char.isalpha() for char in key[1])}

