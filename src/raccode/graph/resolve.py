"""Places of one file joined with the report of the type engine: which definition each of them means.

A record is one place: file, line, column, kind, flags, scope, target, receiver. Target: hash of the definition the engine names.
Receiver: hash of the class of the object before the dot. Which method such a class has is looked up when somebody asks
(graph/query.py), so an edit of a class does not touch the records of other files."""
import re
import sys

from raccode.graph.facts import DEFINED, GLOBAL, IMPORTED, LOCAL
from raccode.graph.record import (
    ATTRIBUTE_TEXT, BARE, CALL, DECORATOR, EXACT, IMPLICIT, IMPORT, KEYWORD, OUTSIDE, PARAMETER, PARTIAL, RECORD, STRING, SUPER,
    TEMPLATE, UNKNOWN, VARIABLE, identity, short_name, symbol_of)

CALLABLES = ("call_targets", "init_targets", "new_targets", "property_getters", "property_setters")
MODEL_TYPE = re.compile(r"(?:^|\| )(?:[\w.]+\.)?\w*(?:Manager|QuerySet)\[([\w.]+)")
QUERY_CLASS = re.compile(r"(?:Manager|QuerySet)$")
QUERY_CALLS = {"Q", "FilteredRelation", "get_object_or_404", "aget_object_or_404", "get_list_or_404", "aget_list_or_404"}
QUERY_METHODS = {name for plain in ("filter", "exclude", "get", "create", "update", "get_or_create", "update_or_create") for name in (plain, "a" + plain)}
MODULE_TYPES = {"types.ModuleType", "importlib.ModuleType", "_frozen_importlib.ModuleType"}
# methods of a task object that start the function behind it (Celery, RQ, Dramatiq, Huey, Procrastinate)
SENDERS = {"delay", "apply_async", "s", "si", "signature", "enqueue", "send", "send_with_options", "defer", "call_local", "map", "starmap", "chunks"}


def names_of_module(definitions):
    """{class id: qualified name}, {function id: qualified name} of one module of the report."""
    classes, functions = definitions["class_definitions"], definitions["function_definitions"]
    known, done = {}, {}

    def class_name(number):
        if number not in known:
            item = classes.get(str(number))
            known[number] = "?"   # against a circle
            if item is not None:
                known[number] = inside(item.get("parent"), item["name"])
        return known[number]

    def function_name(key):
        if key not in done:
            item = functions.get(key)
            done[key] = "?"
            if item is not None:
                owner = item.get("defining_class")
                done[key] = class_name(owner["class_id"]) + "." + item["name"] if owner else inside(item.get("parent"), item["name"])
        return done[key]

    def inside(parent, name):
        if isinstance(parent, dict):
            if "Class" in parent:
                return class_name(parent["Class"]["class_id"]) + "." + name
            if "Function" in parent:
                return function_name("F:{}".format(parent["Function"]["func_def_index"])) + "." + name
        return name

    for number in classes:
        class_name(int(number))
    for key in functions:
        function_name(key)
    return known, done


class World:
    """Names of all modules of the project: numbers of the report -> our names."""

    def __init__(self, modules, names, others=None):
        self.modules, self.names = modules, names   # {id: (path or None, dotted)}, {id: (classes, functions)}
        self.dotted = dict(others or {})            # after an edit the report has only what the file imports
        self.dotted.update((dotted, path) for path, dotted in modules.values() if path)
        self.libraries = set(sys.stdlib_module_names)
        self.libraries.update(dotted.split(".")[0] for path, dotted in modules.values() if not path)
        self.tops = {dotted.split(".")[0] for dotted in self.dotted}
        self.by_path = {path: dotted for dotted, path in self.dotted.items()}

    def name_of(self, path):
        return self.by_path.get(path)

    def class_symbol(self, reference):
        path = self.modules.get(reference["module_id"], (None, ""))[0]
        if path is None:
            return reference["module_name"] + "." + reference["class_name"]
        names = self.names.get(reference["module_id"])
        return symbol_of(path, names[0].get(reference["class_id"], reference["class_name"]) if names else reference["class_name"])

    def function(self, reference):
        """(symbol, short name, in the project)."""
        path = self.modules.get(reference["module_id"], (None, ""))[0]
        name = reference.get("function_name") or reference.get("name") or ""
        if path is None:
            return reference["module_name"] + "." + name, name, False
        names = self.names.get(reference["module_id"])
        number = reference.get("function_id")
        return symbol_of(path, names[1].get(number, name) if names and number else name), name, True

    def class_of_dotted(self, dotted):
        """Symbol of a class written as app.models.Order in the text of a type."""
        module, _dot, name = dotted.rpartition(".")
        while module:
            path = self.dotted.get(module)
            if path:
                return symbol_of(path, name)
            module, _dot, outer = module.rpartition(".")
            name = outer + "." + name
        return None

    def absolute(self, path, module, level):
        """from ..models import Order: the module without the dots."""
        if not level:
            return module
        parts = (self.name_of(path) or "").split(".")
        if not path.endswith("/__init__.py"):
            parts = parts[:-1]
        parts = parts[:len(parts) - level + 1]
        return ".".join(parts + ([module] if module else []))

    def of_module(self, dotted, rest):
        """app.views + ["index"]: the module app/views.py and its index."""
        while rest and dotted + "." + rest[0] in self.dotted:
            dotted, rest = dotted + "." + rest[0], rest[1:]
        path = self.dotted.get(dotted)
        return symbol_of(path, ".".join(rest)) if path else None

    def is_library(self, module):
        """Some module of this package was read from outside of the project."""
        return module.split(".")[0] in self.libraries

    def in_project(self, module, level):
        return level > 0 or module.split(".")[0] in self.tops


def merged(functions):
    """One table for the whole file: a place belongs to one function, but the report repeats decorators and defaults."""
    table = {}
    for body in functions.values():
        for place, value in body.items():
            table.setdefault(place, []).append(value)
    return table


class Joiner:
    """Records of one file. out: {name: bytearray of records}; the name of a record is the name of what is meant, or the name in
    the text when that is not known."""

    def __init__(self, path, number, reader, world, calls, types):
        self.path, self.number, self.reader, self.world = path, number, reader, world
        self.calls = merged(calls) if calls else {}
        self.values = {}       # span of a bare name -> its key in the report
        for key in self.calls:
            place, mark, _name = key.partition("|identifier|")
            if mark:
                self.values[place] = key
        self.types = {}
        for body in (types or {}).values():
            table = body["type_table"]
            for place, index in body["locations"].items():
                self.types[place] = table[index]
        self.out = {}
        self.lookups = []      # (text, line, column, scope, symbol of the model, method): keywords and texts of a query
        self.modules_here = {}   # span of a name -> the module it stands for: what is known without the engine
        for place in reader.places:
            if not types and not calls and place[5] is not None and place[5][0] == IMPORTED and place[5][1]:
                module, attribute, level = place[5][1]
                self.modules_here["{0}:{1}-{0}:{2}".format(place[2], place[3] + 1, place[3] + 1 + len(place[0].encode()))] = \
                    world.absolute(path, module, level), [attribute] if attribute else []
        bound = {}
        for module, name, alias, level, _line, _owner in reader.imports:
            if name and name != "*":
                bound.setdefault(alias or name, set()).add((module, level, name))
        self.twice = {local: {name for _module, _level, name in sources} for local, sources in bound.items() if len(sources) > 1}
        self.sent = []         # (method, line, column, scope, symbol of the task)
        self.seen = set()      # keys of the report that belong to a place of the text
        for place in reader.places:
            if place[5] is not None:
                self.bare(place)
            elif place[1] == STRING or place[1] == ATTRIBUTE_TEXT:
                self.text(place)
            elif place[1] == KEYWORD:
                self.keyword(place)
            elif place[1] == TEMPLATE or place[1] == PARAMETER:
                self.add(place[0], place, UNKNOWN | (BARE if place[8] == "tag" else 0))
            else:
                self.attribute(place)
        self.implicit()

    # ---- answers of the engine ----
    def targets(self, key):
        """({(symbol, name, class or None)} in the project, unresolved, some target is outside, answered)."""
        found, unresolved, outside = set(), False, False
        entries = self.calls.get(key, ())
        if entries:
            self.seen.add(key)
        for entry in entries:
            for form, body in entry.items():
                if form == "Call" and body.get("unresolved"):
                    unresolved = True
                for part in (body, body.get("if_called") or {}):
                    for group in CALLABLES:
                        for item in part.get(group) or ():
                            target = item["target"]
                            reference = next(iter(target.values())) if isinstance(target, dict) else {}
                            if "module_id" not in reference:
                                continue
                            receiver = item.get("receiver_class")
                            receiver = self.world.class_symbol(receiver) if receiver else None
                            if group == "init_targets" or group == "new_targets":   # a call of a class means the class
                                if receiver is not None and "::" in receiver:
                                    found.add((receiver, short_name(receiver), None))
                                elif receiver is not None:
                                    outside = True
                                continue
                            symbol, name, inside = self.world.function(reference)
                            if inside:
                                found.add((symbol, name, receiver))
                            else:
                                outside = True
                for item in body.get("global_targets") or ():
                    path = self.world.modules.get(item["module_id"], (None, ""))[0]
                    if path:
                        found.add((symbol_of(path, item["name"]), item["name"], None))
                    else:
                        outside = True
        return found, unresolved, outside, bool(entries)

    def classes(self, key):
        """(classes of the object, all of them are known, it is the class and not its object, text of the type or None)."""
        entry = self.types.get(key)
        if entry is None:
            return (), False, False, None
        names = entry.get("class_names")
        if not names:
            return (), False, False, entry["string"]
        symbols, itself = [], False
        for item in names["classes"]:
            symbols.append(self.world.class_symbol(item["class"]))
            itself = itself or "Type" in item.get("modifiers", ())
        return symbols, bool(names.get("is_exhaustive")), itself, entry["string"]

    # ---- records ----
    def add(self, name, place, flags, target=None, receiver=None):
        blob = self.out.get(name)
        if blob is None:
            blob = self.out[name] = bytearray()
        blob += RECORD.pack(self.number, place[2], min(place[3], 65535), place[1], flags, place[4],
                            identity(target) if target else 0, identity(receiver) if receiver else 0)

    def bare(self, place):
        name, kind, line, column, _owner, (how, data), key, _receiver, note = place
        if kind == IMPORT:
            return   # a link between files: graph/links.py
        end = "{}:{}-{}:{}".format(line, column + 1, line, column + 1 + len(name.encode()))
        flags = BARE | (DECORATOR if note == "decorator" else 0)
        found, unresolved, outside, answered = self.targets(key or end + "|identifier|" + name)
        if note == "decorator" and not found:
            found, unresolved, outside, answered = self.targets(key + "|artificial-call|for-decorated-target")
        if kind == CALL and not found:
            symbols, exhaustive, itself, _text = self.classes(end)
            if itself:   # a class whose __init__ is not in the project
                found = {(symbol, short_name(symbol), None) for symbol in symbols if "::" in symbol}
                outside, unresolved, answered = outside or not found, not exhaustive, True
        for other in self.twice.get(name, ()) if how == IMPORTED else ():   # try: from fast import calc / except ImportError: from slow import calc
            self.add(other, place, flags | UNKNOWN)
        if found:
            flags |= (PARTIAL if unresolved else 0) | (VARIABLE if how == LOCAL else 0)
            for symbol, short, receiver in found:
                self.add(short, place, flags, symbol, receiver)
        elif how == LOCAL:
            return
        elif how == DEFINED and data is not None:
            self.add(name, place, flags, symbol_of(self.path, self.reader.definitions[data][2]))
        elif how == GLOBAL:
            prefix = self.reader.definitions[data][2]
            self.add(name, place, flags, symbol_of(self.path, prefix + "." + name if prefix else name))
        elif outside and not unresolved:
            return
        elif how == IMPORTED and data is not None:
            module, attribute, level = data
            if self.world.in_project(module, level):
                self.add(attribute or module.rpartition(".")[2], place, flags | UNKNOWN)
        elif not answered or unresolved:
            self.add(name, place, flags | UNKNOWN)

    def attribute(self, place):
        name, kind, _line, _column, owner, _how, key, receiver_key, note = place
        flags = DECORATOR if note == "decorator" else 0
        found, unresolved, outside, _answered = self.targets(key)
        if flags and not found:
            found, unresolved, outside, _answered = self.targets(key + "|artificial-call|for-decorated-target")
        around = self.class_around(owner) if note in ("super", "self") else None
        if note == "super" and around is not None:
            self.add(name, place, flags | SUPER, next(iter(found))[0] if len(found) == 1 else None, symbol_of(self.path, around))
            return
        if note == "super of another class":   # super(Base, self).close(): the order goes on after Base
            self.add(name, place, flags | (PARTIAL if found else UNKNOWN), next(iter(found))[0] if len(found) == 1 else None)
            return
        if name == "__class__" and kind == CALL and found:   # self.__class__(): an object of the class or of one below
            for symbol, short, _receiver in found:
                self.add(short, place, flags | BARE | VARIABLE, symbol)
            return
        if note == "type":   # type(order)(...): the engine does not look at a call of what a call returned
            for symbol in self.classes(receiver_key)[0]:
                if "::" in symbol:
                    self.add(short_name(symbol), place, BARE | VARIABLE, symbol)
            return
        if receiver_key in self.modules_here and not found:
            module, rest = self.modules_here[receiver_key]
            symbol = self.world.of_module(module, rest + [name])
            if symbol:
                self.add(name, place, flags | PARTIAL, symbol)
                return
        symbols, exhaustive, itself, text = self.classes(receiver_key)
        if symbols and not found and (all(symbol in MODULE_TYPES for symbol in symbols) or unresolved and all("::" not in symbol for symbol in symbols)):
            self.add(name, place, flags | UNKNOWN)   # a module as an object; a manager made by from_queryset()
            return
        if symbols:
            if not exhaustive:
                flags |= PARTIAL
            written = self.values.get(receiver_key, "").rpartition("|")[2] if itself else None
            if written and any(short_name(symbol) == written for symbol in symbols):
                flags |= EXACT   # Order.close(order). cls.close() may mean a class below
            if outside and not found:
                flags |= OUTSIDE
            by_class = {receiver: symbol for symbol, _short, receiver in found}
            single = next(iter(found))[0] if len(found) == 1 else None
            for symbol in symbols:
                self.add(name, place, flags, by_class.get(symbol) or single, symbol)
            return
        if text is not None and text.startswith("Module["):
            for symbol, short, receiver in found:
                self.add(short, place, flags | EXACT, symbol, receiver)
            if not found and not outside and text[7:-1] in self.world.dotted:
                self.add(name, place, flags | UNKNOWN)
            return
        if kind == CALL and name in SENDERS:
            self.send(place, receiver_key)
        if found:
            for symbol, short, receiver in found:
                self.add(short, place, flags | PARTIAL, symbol, receiver)
        elif around is not None and text in (None, "Unknown"):   # self without a type: the class around
            self.add(name, place, flags, None, symbol_of(self.path, around))
        elif text is None or "Unknown" in text or "Any" in text:
            self.add(name, place, flags | UNKNOWN)

    def class_around(self, index):
        definitions = self.reader.definitions
        while index > 0:
            index = definitions[index][6]
            if index > 0 and definitions[index][0] == "class":
                return definitions[index][2]
        return None

    def model_of(self, key):
        """The model of a manager or a queryset."""
        entry = self.types.get(key)
        match = MODEL_TYPE.search(entry["string"]) if entry else None
        return self.world.class_of_dotted(match.group(1)) if match else None

    def keyword(self, place):
        """Order(amount=1) writes the field. What the keywords of a query mean is told in graph/links.py from the lookups."""
        name, _kind, line, column, owner, _how, key, receiver_key, note = place
        if name == "*":
            for symbol, _short, receiver in self.targets(key)[0]:
                if receiver is None and "::" in symbol:
                    self.add(name, place, 0, None, symbol)
            return
        model = self.model_of(receiver_key) if receiver_key else None
        if model:
            own = (note or "").rpartition(".")[2] not in QUERY_METHODS | QUERY_CALLS and self.targets(key)[0]
            if name == "**":
                self.add(name, place, 0, None, model)
            elif own:   # Order.objects.near(amount=5): a parameter of a method of the project, which may ask for a field
                self.lookups.append((name, line, column, owner, None, note))
            else:
                self.lookups.append((name, line, column, owner, model, note))
            return
        for symbol, _short, receiver in self.targets(key)[0]:
            if receiver is None:
                self.add(name, place, 0, None, symbol)
        method = (note or "").rpartition(".")[2]
        if method in ("override_settings", "settings") and name.isupper():   # with self.settings(PAGE_SIZE=2)
            self.add(name, place, 0, None, "django.conf.LazySettings")
            return
        if method in QUERY_CALLS if receiver_key is None else method in QUERY_METHODS and self.may_be_query(receiver_key):
            if name == "**":
                self.add(name, place, UNKNOWN)
            else:   # Q(paid=True), self.filter(paid=True) inside a manager: of some model
                self.lookups.append((name, line, column, owner, None, note))

    def may_be_query(self, key):
        symbols, _exhaustive, _itself, text = self.classes(key)
        return text is None or "Unknown" in text or "Any" in text or any("::" in symbol or QUERY_CLASS.search(symbol) for symbol in symbols)

    def text(self, place):
        receiver_key = place[7]
        if place[8] == "globals":
            self.add(place[0], place, 0, symbol_of(self.path, place[0]))
            return
        if place[1] == ATTRIBUTE_TEXT:   # getattr(order, "close")
            symbols, exhaustive, _itself, text = self.classes(receiver_key)
            if text and text.startswith("Module[") and text[7:-1] in self.world.dotted:   # getattr(module, "name")
                self.add(place[0], place, 0, symbol_of(self.world.dotted[text[7:-1]], place[0]))
                return
            if all(symbol in MODULE_TYPES for symbol in symbols):   # getattr(import_module(path), "handle")
                symbols = ()
            for symbol in symbols:
                self.add(place[0], place, 0 if exhaustive else PARTIAL, None, symbol)
            if not symbols:
                self.add(place[0], place, UNKNOWN)
            return
        model = self.model_of(receiver_key) if receiver_key else None
        note = place[8]
        if model:
            if note != "__":   # the whole path stands for its parts
                self.lookups.append((note or place[0], place[2], place[3], place[4], model, None))
        else:   # "app.tasks.send_report" names one definition, "name" any of them
            self.add(place[0], place, 0, self.world.class_of_dotted(note) if note and "." in note else None)

    def send(self, place, receiver_key):
        """task.delay(...): the function behind the object before the dot."""
        for symbol, _short, _receiver in self.targets(self.values.get(receiver_key, receiver_key))[0]:
            self.sent.append((place[0], place[2], place[3], place[4], symbol))

    def implicit(self):
        """Calls without a name in the text: with, for, operators, a call of what a call returned."""
        for key in self.calls:
            if key in self.seen or "|identifier|" in key:
                continue
            found = self.targets(key)[0]
            if found:
                line, column = key.split("-", 1)[0].split(":")
                place = (None, IMPLICIT, int(line), int(column) - 1, self.scope_at(int(line)))
                for symbol, short, receiver in found:
                    self.add(short, place, 0, symbol, receiver)

    def scope_at(self, line):
        best = 0
        for index, definition in enumerate(self.reader.definitions):
            if definition[0] in ("function", "method", "class") and definition[3] <= line <= definition[5]:
                best = index
        return best
