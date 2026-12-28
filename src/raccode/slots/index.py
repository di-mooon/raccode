"""What a search over the whole project keeps of every file: which texts it writes, which constants and collections it defines. No trees, only names,
values and lines, so that the trees can go (slots/memory.py). Part of the search for repeated constants (slots/api.py)."""
import ast
import re

from raccode.model.base import all_nodes, dotted_text, last_part
from raccode.slots.names import telling
from raccode.slots.vocabulary import CONSTANT_NAME, is_frozen, literal_of, spelled, value_key

MINIMUM_LIST = 4   # texts of a collection without a name
WORD = re.compile(r"\w+")   # as in the word index of the model
NUMBER = re.compile(r"(?<![\w.])\d[\w.]*")
WRAPPERS = {"frozenset", "set", "tuple", "list"}


def collection_key(node):
    """("set", {...}) of a tuple, list or set of literals, ("dict", {...}) of a dictionary of them; None for other values."""
    if isinstance(node, ast.Call) and len(node.args) == 1 and not node.keywords and last_part(dotted_text(node.func) or "") in WRAPPERS:
        return collection_key(node.args[0])
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        values = [literal_of(item) for item in node.elts]
        if values and all(value is not None for value in values):
            return "set", frozenset(value_key(value) for value in values)
        inner = [collection_key(item) for item in node.elts]
        return ("rows", frozenset(inner)) if inner and all(item is not None for item in inner) else None
    if isinstance(node, ast.Dict) and node.keys and all(item is not None for item in node.keys):
        keys = [literal_of(item) for item in node.keys]
        values = [literal_of(item) if literal_of(item) is not None else collection_key(item) for item in node.values]
        if all(item is not None for item in keys + values):
            return "dict", frozenset((value_key(key), value if isinstance(value, tuple) else value_key(value)) for key, value in zip(keys, values))
    return None


def order_of(node):
    """The elements of a list or tuple in their order; None for a set and for other values."""
    if isinstance(node, ast.Call) and len(node.args) == 1 and last_part(dotted_text(node.func) or "") in ("tuple", "list"):
        node = node.args[0]
    return tuple(literal_of(item) for item in node.elts) if isinstance(node, (ast.Tuple, ast.List)) else None


def leaves(key):
    """The texts and numbers inside a collection key."""
    found, pending = set(), [key]
    while pending:
        item = pending.pop()
        if isinstance(item, frozenset):
            pending.extend(item)
        elif isinstance(item, tuple) and len(item) == 2 and item[0] in ("str", "int", "float") and not isinstance(item[1], (tuple, frozenset)):
            found.add(item)
        elif isinstance(item, tuple):
            pending.extend(part for part in item if isinstance(part, (tuple, frozenset)))
    return found


def kind_and_key(node):
    """What a constant is set to: two equal keys are one value."""
    value = literal_of(node)
    if value is not None:
        return "text" if isinstance(value, str) else "number", value_key(value)
    if isinstance(node, ast.Call) and dotted_text(node.func) == "re.compile" and node.args and isinstance(literal_of(node.args[0]), str):
        return "pattern", ("pattern", ast.dump(node), literal_of(node.args[0]))
    return "collection", collection_key(node)


def texts_of(kind, key):
    """Texts that stand in every file with this value."""
    if kind == "pattern":
        return [key[2]]
    return [item[1] for item in ([key] if kind == "text" else leaves(key)) if item[0] == "str"]


class Definition:
    """A constant or a collection with a name (name None: written out in the code)."""
    __slots__ = ("kind", "key", "name", "file", "line", "order")

    def __init__(self, kind, key, name, file, line, order):
        self.kind, self.key, self.name, self.file, self.line, self.order = kind, key, name, file, line, order


class ProjectIndex:
    def __init__(self, slots):
        self.slots = slots
        self.is_complete = False   # every file was read: a text without an entry stands nowhere
        self._files, self._counts, self._numbers, self._defined, self._written, self._by_key, self._lists = {}, {}, {}, {}, {}, None, None

    @property
    def model(self):
        return self.slots.model

    # ---- texts ----
    def read(self, file):
        """Take everything from one file, for an answer about the whole project."""
        tree = None if is_frozen(self.model, file) else self.model.tree(file)   # most files of some projects are tests: not read for nothing
        if tree is None:
            return
        for node in all_nodes(tree):
            value = literal_of(node)
            if isinstance(value, str) and value:
                places = self._files.setdefault(value, [])
                if not places or places[-1] != file:
                    places.append(file)
                self._counts[value] = self._counts.get(value, 0) + 1
            elif value is not None and value != "":
                self._numbers[value_key(value)] = self._numbers.get(value_key(value), 0) + 1
        self.defined(file)
        self.written(file)

    def used_values(self):
        """Texts and numbers that are written at more places than their definitions."""
        named = {}
        for file in self._defined:
            for item in self._defined[file]:
                if item.kind in ("text", "number"):
                    named[item.key] = named.get(item.key, 0) + 1
        return [value for value, count in self._counts.items() if count > named.get(value_key(value), 0)] + [
            key[1] for key, count in self._numbers.items() if count > named.get(key, 0)]

    def ask(self, values):
        """Find the files of many values at once: a text through the word index of the model, all numbers in one pass."""
        wanted = {value: spelled(value) for value in values if value not in self._files}
        self._files.update((value, []) for value in wanted)
        if self.is_complete:
            return
        numbers = {form: value for value, forms in wanted.items() if not isinstance(value, str) for form in forms}
        for file in self.model.files if numbers else ():
            if not is_frozen(self.model, file):
                self._add_file(file, {numbers[form] for form in numbers.keys() & set(NUMBER.findall(self.model.source(file)))})
        for value, forms in wanted.items():
            for file in self._may_write(value) if isinstance(value, str) else ():
                if not is_frozen(self.model, file) and any(form in self.model.source(file) for form in forms):
                    self._files[value].append(file)

    def _add_file(self, file, values):
        for value in values:
            self._files[value].append(file)

    def _may_write(self, value):
        """Files with the rarest word of the text; all files when it has none or is written with an escape (a\\nb holds the word nb)."""
        words = WORD.findall(value) if repr(value)[1:-1] == value else ()
        return min((self.model.files_with(word) for word in words), key=len) if words else self.model.files

    def files_with(self, value):
        """[file] that write the value, in the order of the project."""
        if value not in self._files:
            self.ask([value])
        return self._files[value]

    def is_repeated(self, value, places, files):
        """The text may stand in so many places: a cheap answer before the types are asked."""
        found = self.files_with(value)
        if len(found) < files:
            return False
        count = self._counts.get(value)
        return (count if count is not None else sum(self.model.source(file).count(form) for file in found for form in spelled(value))) >= places

    # ---- definitions ----
    def defined(self, file):
        """[Definition] of the constants of a module and of its plain classes."""
        if file not in self._defined:
            found, tree = [], self.model.tree(file) if not is_frozen(self.model, file) else None
            pending = [("", tree.body)] if tree is not None else []
            while pending:
                prefix, body = pending.pop()
                for statement in body:   # not inside if and try: there one name gets another value on purpose
                    if isinstance(statement, ast.ClassDef):
                        if statement.name != "Meta":
                            pending.append((prefix + statement.name + ".", statement.body))
                    elif isinstance(statement, (ast.Assign, ast.AnnAssign)) and statement.value is not None:
                        for target in statement.targets if isinstance(statement, ast.Assign) else [statement.target]:
                            if isinstance(target, ast.Name) and CONSTANT_NAME.match(target.id):
                                kind, key = kind_and_key(statement.value)
                                found.append(Definition(kind, key, prefix + target.id, file, statement.lineno, order_of(statement.value)))
            self._defined[file] = found
        return self._defined[file]

    def written(self, file):
        """[Definition] of the lists, tuples and sets of texts the code of a file writes out, the named ones too."""
        if file not in self._written:
            found, tree = [], self.model.tree(file) if not is_frozen(self.model, file) else None
            for node in all_nodes(tree) if tree is not None else ():
                if isinstance(node, (ast.Tuple, ast.List, ast.Set)) and len(node.elts) >= MINIMUM_LIST:
                    key = collection_key(node)
                    if key is not None and key[0] == "set" and len(telling(key[1])) >= MINIMUM_LIST:
                        found.append(Definition("list", key, None, file, node.lineno, None))
            self._written[file] = found
        return self._written[file]

    def _files_like(self, kind, key):
        texts = texts_of(kind, key)
        if not texts:
            return []
        self.ask(texts)
        found = [set(self.files_with(text)) for text in texts]
        return [file for file in self.files_with(texts[0]) if all(file in files for files in found)]

    def with_key(self, kind, key, near=None):
        """[Definition] with the same value. near: a number is asked for in the files next to this one only."""
        if key is None:
            return []
        if self.is_complete:
            return self._everything()[0].get(key, [])
        files = self._files_like(kind, key) or [file for file in self.model.files if near is not None and file.rpartition("/")[0] == near.rpartition("/")[0]]
        return [item for file in files for item in self.defined(file) if item.key == key]

    def _everything(self):
        """({key: [Definition]}, {name: [(file, key)]}) of the whole project."""
        if self._by_key is None:
            by_key, by_name = self._by_key = {}, {}
            for item in (item for found in list(self._defined.values()) for item in found):   # of the files read() got to
                by_key.setdefault(item.key, []).append(item)
                if item.key is not None:
                    by_name.setdefault(item.name, []).append((item.file, item.key))
        return self._by_key

    def lists_like(self, key):
        """[(file, line)] of the lists, tuples and sets with exactly these texts."""
        if self.is_complete:
            if self._lists is None:
                self._lists = {}
                for item in (item for found in list(self._written.values()) for item in found):
                    self._lists.setdefault(item.key, []).append((item.file, item.line))
            return self._lists.get(key, [])
        return [(item.file, item.line) for file in self._files_like("list", key) for item in self.written(file) if item.key == key]
