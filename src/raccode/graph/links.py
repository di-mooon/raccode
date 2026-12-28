"""Relations that no name in the code tells: which view a route leads to, who listens to a signal, which model a field points at,
which template a view shows.

One file gives rows by itself, in terms of definitions other files may own. Rows are joined when somebody asks (graph/query.py), so
an edit of one file changes the rows of that file only.

Rows of the table link: kind, src, dst, file, line, state, note
  dynamic   scope -> class of the object        an attribute name made at run time; note: known beginning and end. ANY_MODULE: import_module(path)
  wraps     decorator -> definition             note "call": @retry(3)
  import    module -> module                    note "*": with a star
  route     module or router -> view            note: json [pattern, name, method or "viewset" or "path"]
  include   module or router -> module or router  note: json [prefix, namespace]
  relation  attribute -> model (0: the text in the note)  note: json [text of the model, related name, class of the field]
  field     attribute -> 0                      a field without a relation; note: its class
  part      class -> definition                 serializer_class = OrderSerializer; note: the name of the attribute
  signal    signal -> receiver                  note: json [text of the signal, symbol of the sender]
  sent      scope -> task                       note: the method
  address   scope -> 0                          a path of a request, {} for the parts made at run time"""
import json

from raccode.graph.facts import DEFINED, IMPORTED, ROUTE_CALLS
from raccode.graph.record import ANY_MODULE, BARE, IMPORT, identity, symbol_of
from raccode.graph.resolve import MODULE_TYPES

INCLUDES = {"include", "Mount"}
RELATIONS = {"ForeignKey": 0, "OneToOneField": 0, "ManyToManyField": 0, "ParentalKey": 0, "ParentalManyToManyField": 0, "TreeForeignKey": 0,
             "TreeOneToOneField": 0, "TreeManyToManyField": 0, "relationship": 0, "Relationship": 0}
METHODS = {"get", "post", "put", "patch", "delete", "head", "options", "websocket", "route", "api_route"}


class Names:
    """Which definition a dotted name of one file means: from the engine, else from the imports of the file."""

    def __init__(self, path, reader, joiner, world):
        self.path, self.joiner, self.world = path, joiner, world
        self.top = {}
        self.module = world.name_of(path)
        for definition in reader.definitions[1:]:
            if definition[6] == 0:
                self.top[definition[1]] = (DEFINED, definition[2])
        for module, name, alias, level, _line, owner in reader.imports:
            if owner == 0 and name != "*":
                self.top[alias or name or module.split(".")[0]] = (IMPORTED, (module if alias or name else module.split(".")[0], name, level))

    def absolute(self, module, level):
        return self.world.absolute(self.path, module, level)

    def of_module(self, dotted, rest):
        return self.world.of_module(dotted, rest)

    def static(self, name):
        first, *rest = name.split(".")
        how, data = self.top.get(first, (None, None))
        if how == DEFINED:
            return symbol_of(self.path, name)
        if how == IMPORTED:
            module, attribute, level = data
            return self.of_module(self.absolute(module, level), ([attribute] if attribute else []) + rest)
        return None

    def of(self, value):
        """Symbol of ["n", name, span] or of the function or class that ["c", ...] calls."""
        if not value or value[0] not in ("n", "c"):
            return None
        name, key = value[1], value[2]
        if name is None:
            return None
        found = self.joiner.targets(self.joiner.values.get(key, key))[0]
        if len(found) == 1:
            return next(iter(found))[0]
        return self.static(name)

    def of_text(self, text):
        return self.world.class_of_dotted(text)


def last(name):
    return name.rpartition(".")[2] if name else ""


def text_of(value):
    return value[1] if value and value[0] == "s" else None


class Shapes:
    def __init__(self, path, reader, names, joiner):
        self.path, self.reader, self.names, self.joiner, self.rows = path, reader, names, joiner, []
        for what, owner, line, name, value in reader.shapes:
            self.line, self.owner = line, owner
            self.here = symbol_of(path, reader.definitions[owner][2])
            if what == "decorator":
                self.decorator(name, value)
            elif what == "call":
                self.call(name, value)
            elif reader.definitions[owner][0] == "class":
                self.in_class(name, value)
            elif value[0] == "l":
                self.patterns(value[1], symbol_of(path, "" if name == "urlpatterns" else name))
            elif value[0] == "c":
                self.router(symbol_of(path, name), value)

    def add(self, kind, source, target, note, line=None):
        self.rows.append((kind, source, target, line or self.line, note if isinstance(note, str) else json.dumps(note, separators=(",", ":"))))

    # ---- routes ----
    def patterns(self, values, holder):
        for value in values:
            if not value or value[0] != "c":
                continue
            kind, arguments, options = last(value[1]), value[3], value[4]
            self.line = int(value[2].partition(":")[0])
            if kind.endswith("patterns") and arguments:   # i18n_patterns(path(...), ...)
                self.patterns(arguments, holder)
                continue
            pattern = text_of(arguments[0]) if arguments else None
            if kind in INCLUDES and arguments:
                self.include(holder, pattern or "", value)
            elif kind in ROUTE_CALLS and len(arguments) > 1:
                view = arguments[1]
                if view and view[0] == "c" and last(view[1]) in INCLUDES:
                    self.include(holder, pattern or "", view)
                elif view and view[0] == "l":
                    self.patterns(view[1], holder)
                else:
                    name = text_of(options.get("name")) or (text_of(arguments[3]) if len(arguments) > 3 else None)
                    self.view(holder, view, [pattern, name, "path"])

    def view(self, holder, view, note):
        target = self.view_symbol(view)
        if target:
            self.add("route", holder, target, note)

    def view_symbol(self, view, depth=0):
        """views.index, OrderView.as_view(), login_required(OrderView.as_view()), "app.views.index"."""
        if not view or depth > 4:
            return None
        if view[0] == "s":
            return self.names.of_text(view[1])
        if view[0] == "c":
            if last(view[1]) in ("as_view", "as_asgi"):
                holder = view[1].rpartition(".")[0]
                return self.names.of(["n", holder, self.inner_span(view[2], view[1])])
            for argument in view[3]:
                found = self.view_symbol(argument, depth + 1)
                if found:
                    return found
        return self.names.of(view)

    @staticmethod
    def inner_span(span, name):
        """Span of a.b inside the span of a.b.c, on one line."""
        start, end = span.split("-")
        line, column = end.split(":")
        return "{}-{}:{}".format(start, line, int(column) - len(last(name)) - 1)

    def include(self, holder, prefix, value):
        arguments, options = value[3], value[4]
        if not arguments:
            return
        what = arguments[0]
        if what and what[0] == "l" and what[1]:   # ([...], "namespace") or the routes themselves
            inner = what[1][0]
            if inner and inner[0] == "l":
                self.patterns(inner[1], holder)
                return
            if inner and inner[0] == "c":
                self.patterns(what[1], holder)
                return
            what = inner
        target = None
        if what and what[0] == "s":
            path = self.names.world.dotted.get(what[1])
            target = symbol_of(path, "") if path else None
        elif what and what[0] == "n":
            name = what[1]
            if last(name) == "urls" and self.names.static(name.rpartition(".")[0] or name) and "." in name:
                target = self.names.static(name.rpartition(".")[0])   # router.urls
                if target and target.endswith("::"):
                    target = self.names.static(name)
            else:
                target = self.names.static(name)
        if target:
            self.add("include", holder, target, [prefix, text_of(options.get("namespace"))])

    def router(self, symbol, value):
        """api = APIRouter(prefix="/orders"): kept as a route to nothing."""
        prefix = text_of(value[4].get("prefix")) or text_of(value[4].get("url_prefix"))
        routes = value[4].get("routes")
        if routes and routes[0] == "l":
            self.patterns(routes[1], symbol)
        if prefix:
            self.add("prefix", symbol, None, prefix)

    def call(self, name, value):
        if not value or value[0] != "c" or "." not in value[1]:
            return
        holder, arguments, options = value[1].rpartition(".")[0], value[3], value[4]
        source = self.names.static(holder) or (symbol_of(self.path, holder) if name == "connect" else None)
        if name == "connect":
            receiver = arguments[0] if arguments else options.get("receiver")
            target = self.names.of(receiver) if receiver and receiver[0] == "n" else None
            if target:
                self.signal(["n", holder, self.inner_span(value[2], value[1])], target, options.get("sender") or (arguments[1] if len(arguments) > 1 else None))
        elif source is None:
            return
        elif name == "register" and len(arguments) > 1:
            self.view(source, arguments[1], [text_of(arguments[0]), text_of(options.get("basename")) or text_of(arguments[2] if len(arguments) > 2 else None), "viewset"])
        elif name in ("include_router", "register_blueprint", "mount"):
            routed = arguments[1] if name == "mount" and len(arguments) > 1 else arguments[0] if arguments else options.get("router")
            target = self.names.of(routed) if routed and routed[0] == "n" else None
            prefix = text_of(options.get("prefix")) or text_of(options.get("url_prefix")) or (text_of(arguments[0]) if arguments else None)
            if target:
                self.add("include", source, target, [prefix or "", None])
        elif name in ("add_url_rule", "add_api_route", "add_route", "add_websocket_route"):
            view = options.get("view_func") or options.get("endpoint") or arguments[1:2] and arguments[-1]
            self.view(source, view or None, [text_of(arguments[0]) if arguments else None, None, "path"])

    def decorator(self, name, value):
        kind, target = last(name), self.here
        if kind == "receiver" and value and value[0] == "c" and value[3]:
            signals = value[3][0]
            for signal in signals[1] if signals and signals[0] == "l" else [signals]:
                self.signal(signal, target, value[4].get("sender"))
        elif kind == "connect" and "." in name:
            self.signal(["n", name.rpartition(".")[0], ""], target, value[4].get("sender") if value and value[0] == "c" else None)
        elif kind == "register" and value and value[0] == "c" and value[3] and self.reader.definitions[self.owner][0] == "class":
            holder = self.names.static(name.rpartition(".")[0]) if "." in name else None   # @admin.register(Order)
            if holder is None:
                for model in value[3]:
                    symbol = self.names.of(model) if model and model[0] == "n" else None
                    if symbol:
                        self.add("part", target, symbol, "register")
        elif kind in METHODS and value and value[0] == "c" and "." in name and self.reader.definitions[self.owner][0] != "class":
            pattern = text_of(value[3][0]) if value[3] else text_of(value[4].get("path")) or text_of(value[4].get("rule"))
            holder = self.names.static(name.rpartition(".")[0])
            if pattern is not None and holder:
                self.add("route", holder, target, [pattern, text_of(value[4].get("name")), kind.upper()])
        elif kind in ("simple_tag", "filter", "inclusion_tag", "tag", "simple_block_tag"):
            given = text_of(value[4].get("name")) or (text_of(value[3][0]) if value[3] and kind != "inclusion_tag" else None) if value and value[0] == "c" else None
            self.add("tag", target, None, given or self.reader.definitions[self.owner][1])

    def signal(self, signal, receiver, sender):
        if signal and signal[0] == "n":
            source = self.names.static(signal[1])
            self.add("signal", source, receiver, [signal[1], self.names.of(sender) if sender and sender[0] == "n" else text_of(sender)])

    # ---- classes ----
    def in_class(self, name, value):
        owner = self.reader.definitions[self.owner][2]
        attribute = symbol_of(self.path, owner + "." + name)
        if value[0] == "c":
            kind = last(value[1])
            if kind in RELATIONS:
                to = value[3][0] if value[3] else value[4].get("to") or value[4].get("argument")
                symbol = self.names.of(to) if to and to[0] in ("n", "c") else None
                text = text_of(to) or (to[1] if to and to[0] in ("n", "c") else None)
                related = text_of(value[4].get("related_name")) or text_of(value[4].get("back_populates"))
                query = text_of(value[4].get("related_query_name"))
                self.add("relation", attribute, symbol, [text, related, kind, query])
                return
            if kind.endswith(("Field", "Key")):
                self.add("field", attribute, None, kind)
            model = self.joiner.model_of(value[2]) or self.model_before(value[1])
            symbol = model or self.names.of(value)
        else:
            symbol = self.names.of(value) if value[0] == "n" else None
        for part in value[1] if value[0] == "l" else ():
            found = self.names.of(part) if part and part[0] in ("n", "c") else None
            if found:
                self.add("part", self.here, found, name)
        if symbol:
            self.add("part", self.here, symbol, name)

    def model_before(self, name):
        """Order.objects.all: the model before the manager."""
        parts = name.split(".")
        return self.names.static(".".join(parts[:-2])) if len(parts) > 2 else None


def read(path, reader, joiner, world):
    """What one file says, ready to be joined with the other files."""
    dynamic = []
    for line, _column, scope, function, receiver, prefix, suffix in reader.dynamic:
        symbols, _exhaustive, _itself, text = joiner.classes(receiver) if receiver else ((), False, False, None)
        if text and text.startswith("Module[") and text[7:-1] in world.dotted:   # getattr(messages, level)
            symbols = (symbol_of(world.dotted[text[7:-1]], ""),)
        elif symbols and all(symbol in MODULE_TYPES for symbol in symbols):
            symbols = (ANY_MODULE,)
        elif function == "globals":
            symbols = (symbol_of(path, ""),)
        dynamic.append((line, scope, [identity(symbol) for symbol in symbols], prefix, suffix))
    names = Names(path, reader, joiner, world)
    wraps = []
    for index, key, called, name in reader.decorations:
        found = joiner.targets(key)[0] or joiner.targets(key + "|artificial-call|for-decorated-target")[0]
        symbols = {symbol for symbol, _name, _receiver in found}
        if not symbols and name:   # route = partial(add_route, func=re_path): a value of the project
            symbols = {names.static(name)} - {None}
        wraps.extend((identity(symbol), index, called) for symbol in sorted(symbols))
    for place in reader.places:
        if place[1] == IMPORT:
            module, attribute, level = place[5][1]
            symbol = names.of_module(names.absolute(module, level), [attribute])
            if symbol:
                joiner.add(attribute, place, BARE, symbol)
    modules, absent = set(), set()
    for module, name, _alias, level, line, _owner in reader.imports:
        symbol = names.of_module(names.absolute(module, level), [name] if name and name != "*" else [])
        if symbol:
            modules.add((symbol.partition("::")[0], line, "*" if name == "*" else ""))
        elif not world.is_library(names.absolute(module, level)):   # its file may appear later
            absent.add(names.absolute(module, level) + ("." + name if name and name != "*" else ""))
    return {"wraps": wraps, "composed": [line for line, _owner in reader.composed], "modules": sorted(modules), "absent": sorted(absent), "lookups": joiner.lookups, "sent": joiner.sent, "addresses": reader.addresses, "dynamic": dynamic,
            "rows": Shapes(path, reader, names, joiner).rows, "names": [definition[2] for definition in reader.definitions]}


def rows_of(number, path, rest):
    """Rows of the table link."""
    ids = [identity(symbol_of(path, name)) for name in rest["names"]]
    for line, scope, receivers, prefix, suffix in rest["dynamic"]:
        for receiver in receivers or (0,):
            yield "dynamic", ids[scope], receiver, number, line, 0, prefix + "\n" + suffix
    for wrapper, index, called in rest["wraps"]:
        yield "wraps", wrapper, ids[index], number, 0, 0, "call" if called else ""
    for module in rest["absent"]:
        yield "absent", ids[0], 0, number, 0, 0, module
    for line in rest["composed"]:
        yield "composed", ids[0], 0, number, line, 0, ""
    seen = set()
    for module, line, star in rest["modules"]:
        if module != path and (module, star) not in seen:
            seen.add((module, star))
            yield "import", ids[0], identity(symbol_of(module, "")), number, line, 0, star
    for method, line, _column, scope, task in rest["sent"]:
        yield "sent", ids[scope], identity(task), number, line, 0, method
    for text, line, _column, scope in rest["addresses"]:
        yield "address", ids[scope], 0, number, line, 0, text
    for kind, source, target, line, note in rest["rows"]:
        yield kind, identity(source) if source else 0, identity(target) if target else 0, number, line, 0, note


def lookups_of(number, path, rest):
    """Rows of the table look: part of the path, file, line, scope, model, whole path."""
    ids = [identity(symbol_of(path, name)) for name in rest["names"]]
    rows = set()
    for text, line, _column, scope, model, method in rest["lookups"]:
        text = text.lstrip("-")
        for part in text.split("__"):
            if part:
                rows.add((part, number, line, ids[scope], identity(model) if model else 0, text + "\n" + (method or "")))
    return sorted(rows)


def save(connection, everything):
    rows = [row for number, path, rest in everything for row in rows_of(number, path, rest)]
    connection.executemany("INSERT INTO link VALUES(?,?,?,?,?,?,?)", rows)
    connection.executemany("INSERT INTO look VALUES(?,?,?,?,?,?)", [row for number, path, rest in everything for row in lookups_of(number, path, rest)])
