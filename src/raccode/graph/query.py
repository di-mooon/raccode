"""Questions to the graph. Every answer says how sure it is: a place is certain or possible with the reason, and an answer is
complete (nothing else was seen, see Answer) or lists what may hide more.

Imports little: a question runs as a process of its own, most of its time is the start of Python."""
import json
import marshal
import os
import re
import struct
import zlib

from raccode.graph import store
from raccode.graph.record import (
    ANY_MODULE, ATTRIBUTE_TEXT, BARE, CALL, DELETE, EXACT, IMPLICIT, IMPORT, KEYWORD, KIND_NAMES, PARAMETER, PARTIAL, READ, RECORD, STRING, SUPER,
    TEMPLATE, UNKNOWN, UPDATE, VARIABLE, WRITE, identity, symbol_of)

CERTAIN, POSSIBLE = "certain", "possible"
COMPLETE = "no other place seen (a call by a name made at run time stays possible: not a reason to delete by itself)"
WHY_UNKNOWN = "the type of the object is not known"
WHY_PARTIAL = "the type of the object is known in part"
WHY_BELOW = "the object may be of this class below the one that is named"
WHY_BASE = "a base class of the object is not known"
WHY_MISFIT = "an object of its class stands where this type is expected"
WHY_COMPOSED = "super() of another class: the project joins classes at run time, this one may stand behind it"
WHY_GIVEN = "an object of its class is given where a type of a library is expected"
WHY_WAITS = "an edit is not read in full yet, the call may mean something else now"
WHY_TEXT = "a text with its name"
WHY_PROXY = "the class of the object hands on every name it does not have (__getattr__)"
WHY_PROTOCOL = "the type is a protocol, any class with such a method fits"
FUNCTION_KINDS = ("function", "method")
WRITING_METHODS = {"create", "acreate", "update", "aupdate", "get_or_create", "aget_or_create", "update_or_create", "aupdate_or_create"}
TEST_FILES, TEST_FOLDERS = {"test.py", "tests.py", "testing.py", "conftest.py"}, {"test", "tests", "testing"}
TEST_CLASS = re.compile(r"(?:^|\.)Test[A-Z_]|TestCase|Tests?$|TestMixin")
# classes of a table: their library calls no method by the name of a field, get_status() beside status is an ordinary method
MODELS = {identity(name) for name in ("django.db.models.base.Model", "django.db.models.Model", "sqlalchemy.orm.decl_api.DeclarativeBase", "sqlmodel.main.SQLModel")}
TYPE = identity("builtins.type")
SETTINGS = {identity("django.conf." + name) for name in ("LazySettings", "Settings", "UserSettingsHolder")}   # settings.PAGE_SIZE
FILLED_BY_POSITION = {"dataclass", "define", "attrs", "frozen", "mutable", "NamedTuple", "Struct", "BaseModel"}
TASK_DECORATORS = {"task", "shared_task", "periodic_task", "db_task", "job", "actor"}
ENUMS = {"Enum", "IntEnum", "StrEnum", "Flag", "IntFlag", "Choices", "TextChoices", "IntegerChoices"}
VERBS = {"get", "post", "put", "patch", "delete", "head", "options"}
PLAIN_DECORATORS = {"staticmethod", "classmethod", "property", "cached_property", "abstractmethod", "override", "overload", "final", "lru_cache", "cache",
                    "wraps", "contextmanager", "asynccontextmanager", "setter", "getter", "deleter", "singledispatchmethod", "no_type_check"}
WRAPPERS = ("property", "cached_property", "functools.cached_property", "django.utils.functional.cached_property", "hybrid_property")


def is_test(path):
    parts = path.split("/")
    name = parts[-1]
    return name.startswith("test_") or name.endswith("_test.py") or name in TEST_FILES or bool(TEST_FOLDERS.intersection(parts[:-1]))


class Node:
    """A definition: file, module, class, function, method, constant, attribute."""
    __slots__ = ("id", "file", "name", "qual", "kind", "line", "column", "last", "parent", "_data", "path", "row")

    def __init__(self, row, path):
        self.id, self.file, self.name, self.qual, self.kind, self.line, self.column, self.last, self.parent, self._data, self.row = row
        self.path = path

    @property
    def data(self):
        """d decorators, b bases, p parameters, a 1 for async, in: the method that sets the attribute."""
        return json.loads(self._data) if self._data else {}

    @property
    def symbol(self):
        return symbol_of(self.path, self.qual)

    @property
    def is_property(self):
        return any(name in WRAPPERS or name and name.endswith((".setter", ".getter", ".deleter", "cached_property")) for name in self.data.get("d", ()))

    def __repr__(self):
        return "{} {} ({}:{})".format(self.kind, self.qual or self.name, self.path, self.line)


class Place:
    """A place of the code. scope: the definition around it."""
    __slots__ = ("path", "line", "column", "kind", "scope", "state", "reason")

    def __init__(self, path, line, column, kind, scope, state, reason):
        self.path, self.line, self.column, self.kind, self.scope, self.state, self.reason = path, line, column, kind, scope, state, reason

    def __repr__(self):
        return "{}:{} {} in {}{}".format(self.path, self.line, KIND_NAMES[self.kind], self.scope.qual or "the module",
                                         "" if self.state == CERTAIN else " (possible: {})".format(self.reason))


class Answer:
    """places; complete: the graph has seen no other place and no sign of a hidden one. It is not a proof: a call by a name that is made
    at run time, or through a list that other code fills, stays possible. So no advice to delete a definition may stand on it alone;
    hidden: [(reason, [Place or text])] why the answer is not complete;
    outside: [reason] who calls it besides the project (Django, a library, the language).
    limits: [Place] that can reach any attribute of any object, getattr(target, name): no answer about an attribute can exclude them."""
    __slots__ = ("node", "places", "hidden", "outside", "limits")

    def __init__(self, node, places, hidden, outside=(), limits=()):
        self.node, self.places, self.hidden, self.outside, self.limits = node, places, hidden, list(outside), limits

    @property
    def complete(self):
        return not self.hidden

    @property
    def certain(self):
        return [place for place in self.places if place.state == CERTAIN]

    @property
    def possible(self):
        return [place for place in self.places if place.state != CERTAIN]


class Graph:
    NODE = "id, file, name, qual, kind, line, col, last, parent, data, rowid"

    def __init__(self, connection, root):
        self.connection, self.root = connection, root
        self._paths, self._first, self._classes, self._scopes, self._ids, self._live, self._relations, self._dynamic, self._keepers, self._composed = {}, {}, {}, {}, {}, None, None, None, {}, None
        self._parameters = {}
        self.doubtful = frozenset()   # paths of files that an edit may have given another meaning since they were read in full
        self._misfits, self._defining, self._class_places, self._limits, self._settings, self._not_read = None, {}, {}, None, {}, None
        if connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal" and not connection.in_transaction:
            connection.execute("BEGIN")   # every question sees the same state, whatever another process writes meanwhile

    # ---- rows ----
    def path_of(self, number):
        if number not in self._paths:
            row = self.connection.execute("SELECT path FROM file WHERE id=?", (number,)).fetchone()
            self._paths[number] = row[0] if row else None
        return self._paths[number]

    @property
    def dead(self):
        """Numbers of the files whose records are out of date."""
        if self._live is None:
            self._live = {row[0] for row in self.connection.execute("SELECT id FROM file WHERE live=0")}
        return self._live

    def nodes(self, where, values):
        rows = self.connection.execute("SELECT {} FROM node WHERE {}".format(self.NODE, where), values).fetchall()
        return [Node(row, self.path_of(row[1])) for row in rows]

    def by_id(self, number):
        if number not in self._ids:
            found = self.nodes("id=?", (number,))
            self._ids[number] = found[0] if found else None
        return self._ids[number]

    def scope(self, file, index):
        known = self._scopes.get((file, index))
        if known is not None:
            return known
        if file not in self._first:
            self._first[file] = self.connection.execute("SELECT rowid FROM node WHERE file=? ORDER BY rowid LIMIT 1", (file,)).fetchone()[0]
        node = self._scopes[file, index] = self.nodes("rowid=?", (self._first[file] + index,))[0]
        return node

    def records(self, name):
        dead, found = self.dead, []
        for (data,) in self.connection.execute("SELECT data FROM post WHERE name=? ORDER BY seg", (name,)):
            found.extend(RECORD.iter_unpack(data))
        return [record for record in found if record[0] not in dead] if dead else found

    def order(self, number):
        """(numbers of the class and the classes above it, some of them is not known) or None: not a class of the project."""
        if number not in self._classes:
            row = self.connection.execute("SELECT mro, unknown FROM cls WHERE id=?", (number,)).fetchone()
            self._classes[number] = (struct.unpack("<{}q".format(len(row[0]) // 8), row[0]), bool(row[1])) if row else None
        return self._classes[number]

    def is_stand_in(self, number):
        """A class of the tests that is not a group of tests: FakeCurl, MockSocket."""
        order = self.order(number)
        for item in order[0] if order else ():
            owner = self.by_id(item)
            if owner is not None and (TEST_CLASS.search(owner.name) or any(TEST_CLASS.search(base or "") for base in owner.data.get("b", ()))):
                return False
        return order is not None

    def below(self, number):
        return [row[0] for row in self.connection.execute("SELECT cls FROM sub WHERE base=?", (number,))]

    # ---- which definition ----
    def find(self, text, kinds=None):
        """Definitions a text can mean: path::Class.method, Class.method, app.models.Order, a name, path:line."""
        text = text.strip()
        if "::" in text:
            found = self.nodes("id=?", (identity(text),))
        else:
            path, _colon, line = text.rpartition(":")
            if path and line.isascii() and line.isdigit():
                return self.at(path, int(line))
            found = self.nodes("name=? AND kind='template'", (text,))
            found = found or self.nodes("file=(SELECT id FROM file WHERE path=? AND live=1) AND kind IN ('module', 'template')", (text,))
            if found or "/" in text:   # a file: a module or a template
                return [node for node in found if not kinds or node.kind in kinds]
            name = text.rpartition(".")[2]
            found = self.nodes("name=?", (name,))
            if "." in text:
                tail = "." + text
                found = [node for node in found if ("." + node.qual).endswith(tail)
                         or ("." + node.path[:-3].replace("/__init__", "").replace("/", ".") + "." + node.qual).endswith(tail)]
        return [node for node in found if not kinds or node.kind in kinds]

    def at(self, path, line):
        """The innermost definition around a line."""
        found = [node for node in self.nodes("file=(SELECT id FROM file WHERE path=? AND live=1)", (path,)) if node.line <= line <= node.last]
        return found[-1:]

    def file_node(self, path):
        found = self.nodes("file=(SELECT id FROM file WHERE path=? AND live=1) AND kind='module'", (path,))
        return found[0] if found else None

    # ---- what a record means ----
    def matcher(self, node):
        """Function (record) -> None: another definition; "" : this one for sure; text: possibly, for this reason."""
        owner = self.order(node.parent) if node.parent else None
        if owner is None or node.kind not in ("method", "attribute", "class", "function", "constant"):
            return self.match_name(node)
        defining, protocols = self.defining(node.name)

        def first(order, start=0):
            for number in order[start:]:
                if number in defining:
                    return number
            return None

        direct, around, after, maybe = set(), set(), set(), set()
        own = self.order(node.parent)[0]
        for number in self.below(node.parent):
            order, unknown = self.order(number)
            if unknown and first(order) != node.parent:   # if X: from a import Base else: from b import Base
                maybe.add(number)
            if unknown and first(order) == node.parent and any(item in defining and item not in own for item in order):
                maybe.add(number)
            elif first(order) == node.parent:
                direct.add(number)
                around.update(order)
            # super() in a class before the owner reaches the owner when nobody between them defines the name
            position = order.index(node.parent)
            while position > 0:
                position -= 1
                after.add(order[position])
                if order[position] in defining:
                    break
        around -= direct
        loose, protocols = self.expected(node), protocols - set(own)
        is_field = node.kind == "attribute"
        proxies = self.defining("__getattr__")[0] | self.defining("__getattribute__")[0]
        target_id = node.id

        def match(record):
            _file, _line, _column, kind, flags, _scope, target, receiver = record
            if kind == KEYWORD and receiver and is_field:   # Report(total=5) of a class with an __init__ of its own gives a parameter
                given = self.parameters(receiver)
                if given is not None and (node.name in given or not any(name.startswith("*") for name in given)):
                    return None
            if flags & UNKNOWN and not receiver:
                return WHY_UNKNOWN
            if flags & SUPER:
                return ("" if target == target_id else WHY_BELOW) if receiver in after else None
            if target == target_id and not flags & PARTIAL:
                return ""
            if receiver in direct:
                return "" if not flags & PARTIAL else WHY_PARTIAL
            if receiver in maybe:
                return WHY_BASE
            if receiver in around:
                return None if flags & EXACT else WHY_BELOW
            if receiver in loose:
                return WHY_MISFIT
            if receiver in protocols:
                return WHY_PROTOCOL
            if target == target_id or flags & PARTIAL:
                return WHY_PARTIAL
            if receiver:
                order = self.order(receiver)
                if order is not None and first(order[0]) is None:
                    if order[1]:
                        return WHY_BASE
                    if not proxies.isdisjoint(order[0]):
                        return WHY_PROXY
            return None

        return match

    def parameters(self, number):
        """Parameters of the __init__ the project wrote for a class, None when the class has none."""
        if number not in self._parameters:
            order, own = self.order(number), self.defining("__init__")[0]
            owner = next((item for item in order[0] if item in own), None) if order else None
            found = self.nodes("name='__init__' AND parent=?", (owner,)) if owner else ()
            self._parameters[number] = found[0].data.get("p", []) if found else None
        return self._parameters[number]

    def defining(self, name):
        """(classes with a definition of the name in their body, those of them that are protocols)"""
        if name not in self._defining:
            rows = self.connection.execute("SELECT parent FROM node WHERE name=? AND parent<>0", (name,)).fetchall()
            parents = {row[0] for row in rows}
            protocols = {row[0] for row in self.connection.execute(
                "SELECT id FROM node WHERE id IN (SELECT parent FROM node WHERE name=?) AND kind='class' AND data LIKE '%Protocol%'", (name,)).fetchall()}
            self._defining[name] = parents, {number for number in protocols for item in (self.by_id(number),)
                                             if any((base or "").rpartition(".")[2] == "Protocol" for base in item.data.get("b", ()))}
        return self._defining[name]

    @property
    def misfits(self):
        """{class: [(names of the types expected where an object of it is given, file, line)]}: what the engine finds wrong with the
        types. It infers the type of an attribute, a list, a base from the first value, so its answer there is one of several."""
        if self._misfits is None:
            by_name, self._misfits = {}, {}
            for file, line, note in self.connection.execute("SELECT file, line, note FROM link WHERE kind='misfit'").fetchall():
                given, _mark, expected = note.partition("\n")
                for name in given.split() if file not in self.dead else ():
                    by_name.setdefault(name, []).append((expected.split(), file, line))
            for name, rows in by_name.items():
                for item in self.nodes("name=? AND kind='class'", (name,)):
                    self._misfits[item.id] = rows
        return self._misfits

    def misfits_of(self, node):
        """Rows of misfits for the class of a method and the classes below it."""
        if not self.misfits or not node.parent:
            return []
        return [row for number in self.below(node.parent) for row in self.misfits.get(number, ())]

    def expected(self, node):
        """Classes of the project in whose place an object of the class of the method stands somewhere."""
        names = {name for expected, _file, _line in self.misfits_of(node) for name in expected}
        return {item.id for name in names for item in self.nodes("name=? AND kind='class'", (name,))}

    @staticmethod
    def match_name(node):
        target_id = node.id

        def match(record):
            flags, target = record[4], record[6]
            if record[3] == ATTRIBUTE_TEXT and flags & UNKNOWN and not target:   # getattr(import_module(path), "handle")
                return WHY_UNKNOWN
            if target == target_id:
                return "" if not flags & PARTIAL else WHY_PARTIAL
            if flags & UNKNOWN and flags & BARE:
                return "the name could not be resolved"
            return None

        return match

    def places(self, node, kinds=None):
        """Every place that means the definition or may mean it."""
        match, found = self.matcher(node), {}
        records = self.records(node.name)
        given_on = self.given_on(node, records) if kinds is None or IMPORT in kinds else ()
        for record in records:
            if kinds is not None and record[3] not in kinds or record[3] in (STRING, ATTRIBUTE_TEXT, TEMPLATE, PARAMETER):
                continue
            why = match(record) if record[3] != IMPORT else "" if record[6] in given_on else None
            if why is None:
                continue
            key = (record[0], record[1], record[2], record[3])
            if key not in found or why == "":
                found[key] = (why, record[5], record[4])
        result = []
        for (file, line, column, kind), (why, scope, _flags) in sorted(found.items()):
            result.append(Place(self.path_of(file), line, column, kind, self.scope(file, scope), POSSIBLE if why else CERTAIN, why))
        result += [place for place in self.related_places(node, match) if kinds is None or place.kind in kinds]
        result.sort(key=lambda place: (place.path, place.line, place.column))
        for place in result if self.doubtful else ():
            if place.state == CERTAIN and place.path in self.doubtful:
                place.state, place.reason = POSSIBLE, WHY_WAITS
        return result

    def given_on(self, node, records):
        """Numbers of the names under which the modules have the definition: from shop.models import Order makes shop.Order."""
        meant, size = {node.id}, 0
        imported = [(record[0], record[6]) for record in records if record[3] == IMPORT]
        while size != len(meant):
            size = len(meant)
            meant.update(identity(symbol_of(self.path_of(file), node.name)) for file, target in imported if target in meant)
        return meant

    # ---- places without the name of the definition ----
    def related_places(self, node, match):
        found = []
        if node.kind in FUNCTION_KINDS or node.kind == "class":
            for source, _target, file, line, note in self.links("route", "dst", node.id):
                found.append(self.link_place(file, line, IMPLICIT, "route " + self.route_text(source, json.loads(note))))
            for source, _target, file, line, note in self.links("sent", "dst", node.id):
                found.append(Place(self.path_of(file), line, 0, CALL, self.by_id(source), CERTAIN, "task." + note))
            for _source, _target, file, line, note in self.links("signal", "dst", node.id):
                found.append(self.link_place(file, line, IMPLICIT, "signal " + str(json.loads(note)[0])))
        if node.kind == "function":
            for _source, _target, _file, _line, note in self.links("tag", "src", node.id):
                same = self.connection.execute("SELECT count(DISTINCT src) FROM link WHERE kind='tag' AND note=?", (note,)).fetchone()[0]
                why = "another library of tags has the same name" if same > 1 else ""
                for record in self.records(note):
                    if record[3] == TEMPLATE and record[4] & BARE:
                        found.append(self.link_place(record[0], record[1], TEMPLATE, why, record[2], POSSIBLE if why else CERTAIN, record[5]))
        elif node.kind in ("method", "attribute", "constant") and node.parent and self.order(node.parent) is not None:
            for record in self.records(node.name):
                if record[3] == TEMPLATE and not record[4] & BARE:
                    found.append(self.link_place(record[0], record[1], TEMPLATE, "the type of the object in a template is not known", record[2], POSSIBLE, record[5]))
        elif node.kind == "constant" and node.name.isupper():
            sure = self.holds_settings(node.file)
            for record in self.records(node.name):
                if record[7] in SETTINGS and record[3] in (READ, CALL, WRITE, DELETE, KEYWORD, ATTRIBUTE_TEXT):
                    found.append(self.link_place(record[0], record[1], READ if record[3] in (CALL, ATTRIBUTE_TEXT) else record[3], "" if sure else
                                                 "a setting with this name, its module is not surely the settings", record[2], CERTAIN if sure else POSSIBLE, record[5]))
        if node.kind == "attribute" and node.parent:
            found += self.field_places(node, match)
        if node.kind == "template":
            for record in self.records(node.name):
                if record[3] == STRING:
                    found.append(self.link_place(record[0], record[1], STRING, "", record[2], CERTAIN, record[5]))
        return found

    def holds_settings(self, file):
        """A module of the settings of Django: it has the list of applications, or another module of settings takes it with a star."""
        if file not in self._settings:
            path = self.path_of(file) or ""
            self._settings[file] = bool(self.nodes("file=? AND name='INSTALLED_APPS'", (file,))) or "settings" in path.replace(".py", "").split("/")
        return self._settings[file]

    def link_place(self, file, line, kind, reason, column=0, state=CERTAIN, scope=0):
        return Place(self.path_of(file), line, column, kind, self.scope(file, scope), state, reason)

    def field_places(self, node, match):
        """order.customer_id, order.get_status_display(), user.order_set, filter(customer__name=...): what Django makes of a field."""
        field, relation = self.links("field", "src", node.id), self.links("relation", "src", node.id)
        found = []
        if field or relation:
            for name, kind in ((node.name + "_id", None), ("get_{}_display".format(node.name), READ)) if relation else (("get_{}_display".format(node.name), READ),):
                for record in self.records(name):
                    if record[3] in (STRING, ATTRIBUTE_TEXT, TEMPLATE):
                        continue
                    why = match(record)
                    if why is not None:
                        found.append(self.link_place(record[0], record[1], record[3] if kind is None else kind, why, record[2], POSSIBLE if why else CERTAIN, record[5]))
        for _source, target, _file, _line, note in relation:
            target = target or self.model_named(json.loads(note)[0], node)
            for name in self.reverse_names(node, json.loads(note)):
                for record in self.records(name):
                    order = self.order(record[7]) if record[7] else None
                    if record[3] in (READ, CALL) and target and order and target in order[0]:
                        found.append(self.link_place(record[0], record[1], READ, "from the other side of the relation", record[2], CERTAIN, record[5]))
        for number, file, line, scope, model, text in self.lookups(node.name):
            text, _line, method = text.partition("\n")
            state = self.lookup_means(node, model, text)
            if state is not None:
                found.append(Place(self.path_of(file), line, 0, WRITE if method in WRITING_METHODS else READ, self.by_id(scope), state,
                                   "" if state == CERTAIN else "the path {} is not known".format(text)))
        return found

    def lookups(self, name):
        rows = self.connection.execute("SELECT rowid, file, line, scope, model, text FROM look WHERE part=?", (name,)).fetchall()
        return [row for row in rows if row[1] not in self.dead]

    def reverse_names(self, node, note):
        """Names of the relation on the other model: as an attribute and in a query."""
        _text, related, kind, query = note
        if related and related.endswith("+"):
            return []
        owner = self.by_id(node.parent)
        model = owner.name.lower() if owner else ""
        related = related.replace("%(class)s", model) if related else None
        plain = related or (model if "OneToOne" in kind else model + "_set")
        return [plain] + [name for name in (query or related or model,) if name != plain]

    @property
    def relations(self):
        """({model: {field: target model}}, {model: {reverse name: model it leads to}})"""
        if self._relations is None:
            forward, backward = {}, {}
            for source, target, file, _line, note in self.connection.execute("SELECT src, dst, file, line, note FROM link WHERE kind='relation'").fetchall():
                field = self.by_id(source) if file not in self.dead else None
                if field is None:
                    continue
                note = json.loads(note)
                target = target or self.model_named(note[0], field) or 0
                forward.setdefault(field.parent, {})[field.name] = target
                for name in self.reverse_names(field, note):
                    backward.setdefault(target, {})[name] = field.parent
            self._relations = forward, backward
        return self._relations

    def model_named(self, text, field):
        """"shop.Order", "Order", "self": a model by its text."""
        if not text or text == "self":
            return field.parent if text else 0
        label, _dot, name = text.rpartition(".")
        found = [node for node in self.nodes("name=? AND kind='class'", (name,))
                 if (label.rpartition(".")[2] in node.path.split("/")[:-1] if label else node.path.split("/")[:-1] == field.path.split("/")[:-1])]
        if not found and label == "auth" and name == "User":
            return identity("django.contrib.auth.models.User")
        return found[0].id if len(found) == 1 else 0

    def lookup_means(self, node, model, text):
        """Does a part of customer__name__icontains, asked of the model, mean the field? CERTAIN, POSSIBLE (the path breaks before it) or None."""
        if not model:   # Q(paid=True), self.filter(paid=True): of some model
            parts = text.split("__")
            return POSSIBLE if node.name in parts or node.name + "_id" in parts else None
        forward, backward = self.relations
        current = model
        for part in text.split("__"):
            order = self.order(current)
            if order is None:
                return POSSIBLE if part == node.name else None
            if part == node.name or part == node.name + "_id":
                first = next((number for number in order[0] for item in self.nodes("name=? AND parent=?", (node.name, number))), None)
                if first == node.parent:
                    return CERTAIN
            step = next((table[number][part] for number in order[0] for table in (forward, backward) if part in table.get(number, ())), None)
            if step is None:
                return None if part != node.name or not order[1] else POSSIBLE
            if not step:
                return POSSIBLE if node.name in text.split("__")[text.split("__").index(part) + 1:] else None
            current = step
        return None

    # ---- routes ----
    def prefixes(self, holder, seen=()):
        """Beginnings of the addresses of a list of routes: what the lists that include it put before it."""
        if holder in seen or len(seen) > 8:
            return [""]
        own = "".join(row[4] for row in self.links("prefix", "src", holder)[:1])
        rows = self.links("include", "dst", holder)
        found = [before + (json.loads(note)[0] or "") + own for source, _target, _file, _line, note in rows for before in self.prefixes(source, seen + (holder,))]
        return list(dict.fromkeys(found))[:20] or [own]

    def route_text(self, holder, note):
        return " or ".join(prefix + (note[0] or "?") for prefix in self.prefixes(holder)[:3]) + (" ({})".format(note[1]) if note[1] else "")

    def routes(self, node):
        """[(address pattern, name, kind, Place)] that lead to a view."""
        return [(prefix + (json.loads(note)[0] or ""), json.loads(note)[1], json.loads(note)[2], self.link_place(file, line, IMPLICIT, "route"))
                for source, _target, file, line, note in self.links("route", "dst", node.id) for prefix in self.prefixes(source)]

    def texts(self, node):
        """Texts that may name the definition: getattr(order, "close"), "app.tasks.close", "close"."""
        match, result = self.matcher(node), []
        for record in self.records(node.name):
            if record[3] == ATTRIBUTE_TEXT:
                why = match(record)
            elif record[3] == STRING:
                why = "" if record[6] == node.id else None if record[6] else "the text may name anything"
            else:
                continue
            if why is not None:
                result.append(Place(self.path_of(record[0]), record[1], record[2], record[3], self.scope(record[0], record[5]), POSSIBLE if why else CERTAIN, why))
        return result

    # ---- questions ----
    def callers(self, node):
        """Who calls it. A class: who makes its objects. A property: who reads it."""
        kinds = {CALL, IMPLICIT, TEMPLATE} | ({STRING} if node.kind == "template" else set())
        if node.kind == "method" and node.is_property:
            kinds |= {READ, WRITE, UPDATE, DELETE}
        places = self.places(node)
        calls = [place for place in places if place.kind in kinds]
        hidden = []
        inner = node.kind == "method" and node.name.startswith("__") and node.name.endswith("__")
        if inner and node.name in ("__init__", "__new__"):
            made, handed = self.constructions(node)
            calls += made
            if handed:
                hidden.append(("the class is taken as a value, whoever gets it can make an object", handed))
            order = self.order(node.parent)
            if order is not None and TYPE in order[0]:
                hidden.append(("every class with this metaclass calls it", []))
        elif inner:   # str(order) is seen, "%s" % order, a template, a log line, a sort are not
            hidden.append(("the language calls it without its name", []))
        calls += self.wrappers(node)
        keepers = self.keepers(node)
        if keepers:
            hidden.append(("its decorator hands it on, whoever gets it can call it", keepers))
        values = [place for place in places if place.kind == READ and READ not in kinds]
        if values and node.kind == "function":
            given, whole = self.returned(node, values)
            calls += given
            values = [] if whole else values
        if values and node.kind in FUNCTION_KINDS + ("class",):
            hidden.append(("taken as a value, whoever gets it can call it", values))
        hidden.extend(self.hiding(node))
        outside = self.outside(node)
        if not calls and not outside and node.kind == "method":
            reason = self.called_by_name(node)
            if reason:
                outside.append(reason)
        return Answer(node, calls, hidden, outside, self.limits_of(node))

    def limits_of(self, node):
        if self._limits is None:
            self._limits = self.any_attribute()
        return self._limits

    def any_attribute(self):
        return [Place(self.path_of(file), line, 0, ATTRIBUTE_TEXT, self.by_id(source), POSSIBLE, "any attribute of any object")
                for source, receiver, file, line, prefix, suffix in self.dynamic if not receiver and not prefix and not suffix]

    def called_by_name(self, node):
        """Who may call a method that nobody in the project calls."""
        if self.is_below_library(node.parent):   # View.post, handle_ping
            return "nobody in the project calls it, a base class of a library may do it by its name"
        for number in self.below(node.parent):   # MIDDLEWARE = ["shop.middleware.Expiry"]
            owner = self.by_id(number)
            if owner is not None and any(record[3] == STRING and record[6] == number for record in self.records(owner.name)):
                return "nobody in the project calls it, its class is named by a text: who loads it may do it"
        return None

    def is_below_library(self, number):
        order = self.order(number)
        return order is not None and any(self.order(item) is None for item in order[0])

    # ---- decorators ----
    def links(self, kind, column, number):
        rows = self.connection.execute("SELECT src, dst, file, line, note FROM link WHERE {}=? AND kind=?".format(column), (number, kind))
        return [row for row in rows if row[2] not in self.dead]

    def wrappers(self, node):
        """Decorators of the project around the definition: the call of it is inside them."""
        found = []
        for source, _target, _file, _line, _note in self.links("wraps", "dst", node.id):
            wrapper = self.by_id(source)
            if wrapper is not None and wrapper.kind in FUNCTION_KINDS + ("class",):
                found.append(Place(wrapper.path, wrapper.line, wrapper.column, IMPLICIT, wrapper, CERTAIN, "decorator"))
        return found

    def keepers(self, node):
        """Decorators of the project that do not only call the definition but hand it on: a register, a list of hooks."""
        from raccode.graph.wrapping import keeps_what_it_gets   # few questions meet a decorator
        found = []
        for source, _target, _file, _line, note in self.links("wraps", "dst", node.id):
            wrapper = self.by_id(source)
            if wrapper is None:
                continue
            key = wrapper.id, note
            if key not in self._keepers:
                path = os.path.join(self.root, *wrapper.path.split("/"))
                self._keepers[key] = wrapper.kind not in FUNCTION_KINDS or keeps_what_it_gets(path, wrapper.line, note == "call")
            if self._keepers[key]:
                found.append(Place(wrapper.path, wrapper.line, wrapper.column, IMPLICIT, wrapper, POSSIBLE, "decorator"))
        return found

    def returned(self, node, values):
        """(places, these are all) of the calls of an inner function that the function around it returns: @retry(3) calls the first
        inner function, a call of the decorated function calls the one that took its place."""
        chain, inner = [], node
        while True:
            around = next((item for item in self.nodes("file=? AND qual=?", (node.file, inner.qual.rpartition(".")[0]))
                           if item.kind in FUNCTION_KINDS and inner.name in item.data.get("r", ())), None) if "." in inner.qual else None
            if around is None:
                break
            chain.append(around)
            inner = around
        if not chain:
            return [], False
        outer, depth = chain[-1], len(chain)
        lines = chain[0].data.get("rl", ())   # REGISTRY[name] = inner beside «return inner» hands it to somebody else too
        found, whole = [], all(place.scope.id == chain[0].id and place.line in lines for place in values)
        decorated = self.links("wraps", "src", outer.id)
        uses = self.places(outer)
        if len([place for place in uses if place.kind in (CALL, READ)]) > len(decorated):
            whole = False   # called or handed over in another way
        for _source, target, file, _line, note in decorated:
            called = note == "call"
            definition = self.by_id(target)
            if definition is None:
                continue
            if called and depth == 1:
                found += [Place(place.path, place.line, place.column, IMPLICIT, place.scope, CERTAIN, "") for place in uses
                          if place.path == definition.path and place.line <= definition.line and definition.line - place.line < 30]
            elif depth == (2 if called else 1):
                answer = self.places(definition)
                found += [Place(place.path, place.line, place.column, place.kind, place.scope, place.state, place.reason or "calls " + definition.qual)
                          for place in answer if place.kind in (CALL, IMPLICIT)]
                whole = whole and not any(place.kind == READ for place in answer)
        return found, whole

    def constructions(self, node):
        """(calls of the classes whose objects this __init__ or __new__ prepares, places that take such a class as a value)"""
        found, handed, above = [], [], set()
        initial = self.defining(node.name)[0]
        for number in self.below(node.parent):
            order, unknown = self.order(number)
            first = next((item for item in order if item in initial), None) == node.parent
            if not first and not unknown:
                continue
            above.update(order[1:])
            owner = self.by_id(number)
            for place in self.places_of_class(owner) if owner is not None else ():
                if place.kind in (CALL, IMPLICIT):
                    found.append(place if first else Place(place.path, place.line, place.column, place.kind, place.scope, POSSIBLE, WHY_BASE))
                elif place.kind == READ:
                    handed.append(place)
            handed += self.keepers(owner) if owner is not None else []
        for number in above:   # cls() and self.__class__() in a class above
            owner = self.by_id(number)
            for record in self.records(owner.name) if owner is not None else ():
                if record[3] == CALL and record[4] & VARIABLE and record[6] == number:
                    found.append(self.link_place(record[0], record[1], CALL, WHY_BELOW, record[2], POSSIBLE, record[5]))
        return list({(place.path, place.line, place.column, place.kind): place for place in sorted(found, key=lambda place: place.state == CERTAIN)}.values()), handed

    def places_of_class(self, owner):
        if owner.id not in self._class_places:
            self._class_places[owner.id] = self.places(owner)
        return self._class_places[owner.id]

    def given(self, node):
        """Functions of the project that a decorator around the definition gets: @method_decorator(only_staff). For a method also those of
        its class, when they name it."""
        names = list(node.data.get("g", ())) if node.kind in FUNCTION_KINDS else []
        owner = self.by_id(node.parent) if node.kind == "method" else None
        if owner is not None and '"' + node.name in owner.data.get("g", ()):
            names += owner.data["g"]
        found = {}
        for name in names:
            for item in self.nodes("name=? AND kind IN ('function', 'method')", (name.rpartition(".")[2],)) if not name.startswith('"') else ():
                if item.id != node.id:
                    found[item.id] = Place(item.path, item.line, item.column, IMPLICIT, item, POSSIBLE, "decorator")
        return list(found.values())

    @property
    def composed(self):
        """Does the project make classes at run time?"""
        if self._composed is None:
            self._composed = any(row[0] not in self.dead for row in self.connection.execute("SELECT file FROM link WHERE kind='composed'"))
        return self._composed

    @property
    def dynamic(self):
        """getattr(order, "get_" + name): [(definition around it, class of the object or 0, file, line, beginning, end of the name)]"""
        if self._dynamic is None:
            rows = self.connection.execute("SELECT src, dst, file, line, note FROM link WHERE kind='dynamic'").fetchall()
            self._dynamic = [(*row[:4], *row[4].split("\n", 1)) for row in rows if row[2] not in self.dead]
        return self._dynamic

    def hiding(self, node):
        """Places from which the definition can be reached without its name in the text."""
        hidden = []
        if node.kind == "method" and is_test(node.path) and self.is_stand_in(node.parent):
            hidden.append(("defined in tests: its objects may stand in for others (mock)", []))
        texts = self.texts(node)
        named = [place for place in texts if place.kind == ATTRIBUTE_TEXT or place.state == CERTAIN]
        if named:
            hidden.append(("named by a text", named))
        taken = {record[:3] for record in self.records(node.name) if record[3] == ATTRIBUTE_TEXT}   # getattr(order, "total") has said what it means
        named = [self.link_place(*record[:2], STRING, "the text may name anything", record[2], POSSIBLE, record[5]) for record in self.records(node.name)
                 if record[3] == STRING and not record[6] and record[:3] not in taken]
        if named and node.kind != "template":   # list_display = ["total"], source="total", F("total")
            hidden.append((WHY_TEXT, named))
        hidden.extend(self.by_language(node))
        if node.kind in ("function", "class", "constant") and not (node.parent and self.order(node.parent)):
            loose = [self.link_place(record[0], record[1], record[3], WHY_UNKNOWN, record[2], POSSIBLE, record[5]) for record in self.records(node.name)
                     if record[3] in (CALL, READ) and record[4] & UNKNOWN and not record[4] & BARE and not record[7]]
            if loose:
                hidden.append(("its name stands after an object of an unknown type, which may be the module", loose))
        if node.kind == "method":
            loose = [Place(self.path_of(file), line, 0, READ, self.scope(file, 0), POSSIBLE, "expected " + " ".join(expected))
                     for expected, file, line in self.misfits_of(node) if expected and not any(self.nodes("name=? AND kind='class'", (name,)) for name in expected)]
            if loose:
                hidden.append((WHY_GIVEN, loose))
        given = self.given(node)
        if given:
            hidden.append(("its decorator gets a function of the project, which may call it", given))
        in_class = node.parent and self.order(node.parent) is not None
        if in_class and self.composed:
            match = self.matcher(node)
            above = [self.link_place(record[0], record[1], record[3], WHY_COMPOSED, record[2], POSSIBLE, record[5]) for record in self.records(node.name)
                     if record[4] & SUPER and record[7] != node.parent and match(record) is None]
            if above:
                hidden.append((WHY_COMPOSED, above))
        if in_class or node.kind in ("function", "constant", "class"):
            allowed = set() if in_class else {identity(symbol_of(node.path, ""))}
            if node.kind == "constant" and node.name.isupper():
                allowed |= SETTINGS
            if not in_class and "." not in node.qual:
                allowed.add(identity(ANY_MODULE))
            for number in self.below(node.parent) if in_class else ():
                allowed.update(self.order(number)[0])
            made = []
            for source, receiver, file, line, prefix, suffix in self.dynamic:
                if not node.name.startswith(prefix) or not node.name.endswith(suffix):
                    continue
                if receiver in allowed or not receiver and (prefix or suffix):
                    made.append(Place(self.path_of(file), line, 0, ATTRIBUTE_TEXT, self.by_id(source), POSSIBLE, "the name is made at run time"))
            if made:
                hidden.append(("the name of the attribute is made at run time", made))
        return hidden

    def outside(self, node):
        """Code outside of the project that calls the definition."""
        reasons = []
        if node.kind in FUNCTION_KINDS and (node.name.startswith("pytest_") or node.name.startswith("test") and is_test(node.path)):
            reasons.append("the test runner calls it by its name")
        if node.kind == "method" and node.parent:
            reason = self.library_calls(node)
            if reason:
                reasons.append(reason)
        around = [name or "..." for name in node.data.get("d", ()) if not name or name.rpartition(".")[2] not in PLAIN_DECORATORS]
        if around:
            reasons.append("decorated: @" + ", @".join(around))
        return reasons

    def library_calls(self, node):
        """Why a library may call a method: it replaces one of the library, or its name is made of the name of a field (clean_email)."""
        above, seen = node.data.get("o"), set()
        while above and "::" in above and above not in seen:   # replaces one of the project, which may replace one of the library
            seen.add(above)
            base = self.by_id(identity(above))
            above = base.data.get("o") if base is not None else None
        if above == "library":
            return "it replaces a method of a library, which calls it"
        names = [name for name in node.data.get("d", ()) if not name or name.rpartition(".")[2] not in PLAIN_DECORATORS and not name.startswith(node.name + ".")]
        if names and not self.links("wraps", "dst", node.id):
            return "@{} of a library may call it".format(names[0] or "...")
        order = self.order(node.parent)
        if order is None:
            return None
        if order[1]:
            return "a base class is not known, it may call it"
        if above == "unread" and any(self.order(number) is None for number in order[0]):
            return "it is new, whether it replaces a method of a library is not read yet"
        for record in self.records(node.name):   # list_display = ("total",): the library calls it by this text
            if record[3] == STRING and record[7] == 0 and self.scope(record[0], record[5]).id in order[0]:
                return "named by a text in the body of its class"
        strangers = any(self.order(number) is None for number in order[0])
        if not strangers:   # a mixin: the library may stand above the classes that use it
            for number in self.below(node.parent):
                other = self.order(number)
                position = other[0].index(node.parent) if other and node.parent in other[0] else None
                if position is not None and any(self.order(item) is None for item in other[0][position:]):
                    return "a class below has a class of a library above, it may call it"
            return None
        if node.name in VERBS:
            return "a library calls it by the method of the request"
        prefix, _mark, field = node.name.partition("_")
        if field and not MODELS.intersection(order[0]) and (prefix in ("do", "visit", "depart", "on", "handle", "test")
                      or self.connection.execute("SELECT 1 FROM node WHERE name=? AND parent IN ({})".format(",".join("?" * len(order[0]))), (field,) + order[0]).fetchone()):
            return "a library may call it by the name of the field"
        return None

    def returns(self, node):
        """(type a function returns as the engine writes it or None, [classes of the project in it])"""
        found = [self.by_id(target) for _source, target, _file, _line, _note in self.links("returns", "src", node.id)]
        return node.data.get("t"), [item for item in found if item is not None]

    def returned_by(self, node):
        """[functions that return the class, alone or inside a list, a query, a union]"""
        found = [self.by_id(source) for source, _target, _file, _line, _note in self.links("returns", "dst", node.id)]
        return sorted((item for item in found if item is not None), key=lambda item: (item.path, item.line))

    def callees(self, node):
        """[(name, Place, [Node the call can reach])] of the calls inside a definition."""
        row = self.connection.execute("SELECT facts FROM file WHERE id=?", (node.file,)).fetchone()
        if row is None or row[0] is None:
            return []
        posts = marshal.loads(zlib.decompress(row[0]))[0]
        inside = {item.row for item in self.nodes("file=?", (node.file,)) if node.line <= item.line and item.last <= node.last}
        first = self.scope(node.file, 0).row
        found = []
        for name, blob in posts:
            for record in RECORD.iter_unpack(blob):
                if record[3] in (CALL, IMPLICIT, READ) and first + record[5] in inside:
                    targets = self.meaning(name, record)
                    if record[3] == READ and not any(item.kind == "method" and item.is_property for item, _why in targets):
                        continue
                    found.append((name, record, targets))
        found.sort(key=lambda item: (item[1][1], item[1][2]))
        return found

    def meaning(self, name, record):
        """[(Node, "" or reason)] of the definitions a record can mean."""
        return [(item, why) for item in self.nodes("name=?", (name,)) for why in (self.matcher(item)(record),) if why is not None]

    def uses(self, node):
        places = self.places(node)
        return Answer(node, places, self.hiding(node), self.outside(node), self.limits_of(node))

    def readers(self, node):
        return self.fields(node, (READ, UPDATE, TEMPLATE, CALL))

    def writers(self, node):
        return self.fields(node, (WRITE, UPDATE, DELETE, KEYWORD))

    def fields(self, node, kinds):
        places, hidden = self.places(node, kinds), self.hiding(node)
        owner = self.by_id(node.parent) if node.parent else None
        if owner is not None and owner.kind == "class":
            hidden += self.fields_without_name(node, owner, WRITE in kinds)
        return Answer(node, places, hidden, (), self.limits_of(node))

    def fields_without_name(self, node, owner, written):
        """How a field is read or written without its name after a dot."""
        hidden = []
        in_table = self.links("field", "src", node.id) or self.links("relation", "src", node.id)
        takers = [self.link_place(file, line, READ, note, state=POSSIBLE) for _source, _target, file, line, note in self.links("part", "dst", owner.id)
                  if note in ("model", "queryset", "register")] if in_table else ()
        if takers:   # fields = "__all__"
            hidden.append(("a form, a serializer or an admin page of its model may take every field", takers))
        below = self.below(owner.id)
        names = {(name or "").rpartition(".")[2] for number in self.order(owner.id)[0] for item in (self.by_id(number),) if item is not None
                 for name in item.data.get("d", []) + item.data.get("b", [])}
        makers = [place for number in below for item in (self.by_id(number),) if item is not None for place in self.places(item, (CALL,))]
        if written:
            spread = [self.link_place(record[0], record[1], KEYWORD, "**", record[2], POSSIBLE, record[5]) for record in self.records("**")
                      if record[7] in below or record[4] & UNKNOWN and in_table]
            if spread:
                hidden.append(("fields given by ** without their names", spread))
            if names & FILLED_BY_POSITION:
                hidden.append(("such an object is also copied with new values (replace) or filled as a whole", []))
            ordered = [self.link_place(record[0], record[1], KEYWORD, "", record[2], POSSIBLE, record[5]) for record in self.records("*")
                       if record[7] in below] if in_table or names & FILLED_BY_POSITION else ()
            if ordered:
                hidden.append(("an object is made with its values in order", ordered))
        elif "NamedTuple" in names:
            hidden.append(("a tuple is read by position too", makers))
        elif names & FILLED_BY_POSITION:
            hidden.append(("such an object is also read as a whole (asdict, a comparison, match)", []))
        elif names & ENUMS:
            hidden.append(("a member is also taken by its value, by its name in brackets or in a loop", makers))
        if "TypedDict" in names:
            hidden.append(("a key of a dictionary: it is read and written in brackets", []))
        return hidden

    def by_language(self, node):
        """Signs that somebody means the definition in a way that no record shows."""
        hidden = []
        if node.kind == "function" and node.name.startswith("__") and node.name.endswith("__"):
            hidden.append(("the language calls it without its name", []))
        if any((name or "").rpartition(".")[2] in TASK_DECORATORS for name in node.data.get("d", ())):
            hidden.append(("a queue calls a task by the name it is registered under", []))
        if node.parent and node.name.startswith("__") and not node.name.endswith("__"):
            owner = self.by_id(node.parent)
            mangled = [self.link_place(record[0], record[1], record[3], "", record[2], POSSIBLE, record[5])
                       for record in self.records("_{}{}".format(owner.name.lstrip("_"), node.name))] if owner is not None else ()
            if mangled:
                hidden.append(("called by its mangled name", mangled))
        waiting = [self.link_place(record[0], record[1], record[3], "", record[2], POSSIBLE, record[5])
                   for record in (self.records(node.name) if self.doubtful else ()) if self.path_of(record[0]) in self.doubtful]
        if waiting:
            hidden.append((WHY_WAITS, waiting))
        word = re.compile(r"(?<!\w){}(?!\w)".format(re.escape(node.name)))
        for path, text in self.not_read:
            if text is None or word.search(text):
                hidden.append(("a file that could not be read {}: {}".format("may name it" if text is None else "names it", path), []))
        if node.path.endswith(".py") and os.path.exists(os.path.join(self.root, node.path + "i")):
            hidden.append(("the engine reads the stub file beside it instead", []))
        return hidden

    @property
    def not_read(self):
        """[(path, its text now or None)] of the files with a syntax error and of those that cannot be opened."""
        if self._not_read is None:
            row = self.connection.execute("SELECT value FROM meta WHERE key='broken'").fetchone()
            self._not_read = []
            for path in json.loads(row[0] or "[]") if row else ():
                try:
                    with open(os.path.join(self.root, path), "rb") as handle:
                        self._not_read.append((path, handle.read().decode("utf-8", "replace")))
                except FileNotFoundError:
                    if "\ufffd" in path:   # its name is not UTF-8
                        self._not_read.append((path, None))
                except (OSError, ValueError):
                    self._not_read.append((path, None))
        return self._not_read

    def subclasses(self, node):
        found = [self.by_id(number) for number in self.below(node.id) if number != node.id]
        unknown = [row[0] for row in self.connection.execute("SELECT symbol FROM cls WHERE unknown<>0")]
        return [item for item in found if item is not None], unknown


def open_graph(root, path=None):
    """The graph as it lies on disk, or None when there is none."""
    path = path or store.place_of(root)
    if path is None or not os.path.exists(path):
        return None
    connection = store.connect(path)
    return Graph(connection, root) if store.is_ready(connection) else None
