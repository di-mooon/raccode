"""What one Python file says by itself: its definitions and every place that names something another file could own.

The text is the only input, so the result can be kept under the hash of the text. What a name means (which class an object has,
where an import leads) is added by graph/resolve.py from the report of the type engine."""
import ast
import builtins
import re

from raccode.graph.record import (
    ANNOTATION, ATTRIBUTE_TEXT, BASE, CALL, DELETE, IMPORT, KEYWORD, PARAMETER, READ, STRING, TEMPLATE, UPDATE, WRITE)
from raccode.graph.templates import SUFFIXES, TemplateReader

FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
BUILTINS = frozenset(dir(builtins))
# how a bare name is bound where it is used
LOCAL, DEFINED, IMPORTED, GLOBAL, FREE = range(5)
DYNAMIC_READERS = {"getattr", "hasattr", "setattr", "delattr", "attrgetter", "methodcaller"}
TEXT_LIMIT = 200
GIVEN_LIMIT = 12   # names kept of what the decorators of one definition get
# calls that tie two definitions together without naming one inside the other; graph/links.py reads what they say
JOINING_METHODS = {"register", "include_router", "register_blueprint", "add_url_rule", "add_api_route", "add_route", "add_websocket_route", "connect", "mount"}
JOINING_DECORATORS = {"get", "post", "put", "patch", "delete", "head", "options", "route", "websocket", "api_route", "receiver", "connect", "register",
                      "tag", "simple_tag", "inclusion_tag", "simple_block_tag", "filter"}
ROUTE_CALLS = {"path", "re_path", "url", "Route", "WebSocketRoute", "Mount"}
CONTAINERS = ("Router", "Blueprint", "FastAPI", "Flask", "Sanic", "Starlette")
FIELD_TEXTS = {name for plain in ("get", "filter", "exclude", "update", "aggregate", "annotate", "latest", "earliest", "in_bulk") for name in (plain, "a" + plain)} | {
    "order_by", "values", "values_list", "only", "defer", "select_related", "prefetch_related", "distinct", "dates", "datetimes", "alias"}
OPEN_ADDRESS = re.compile(r"\{\w*\}/\S*\w")   # the beginning is made at run time
HOLE = re.compile(r"\{\w*\}")
TEXT_NAME = re.compile(r"[-\w./:]+\Z")


class Scope:
    __slots__ = ("kind", "index", "bound", "pending", "parent", "skipped", "first")

    def __init__(self, kind, index, parent):
        self.kind, self.index, self.parent = kind, index, parent   # kind: module | class | function | block (lambda, comprehension)
        self.bound, self.pending, self.skipped, self.first = {}, [], (), None


def span(node):
    return "{}:{}-{}:{}".format(node.lineno, node.col_offset + 1, node.end_lineno, node.end_col_offset + 1)


def dotted(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    parts.append(node.id)
    return ".".join(reversed(parts))


def names_inside(call):
    """What a decorator gets: names of functions, and texts after a quote: @method_decorator(only_staff, name="dispatch")."""
    for argument in call.args + [keyword.value for keyword in call.keywords]:
        for item in argument.elts if argument.__class__ in (ast.List, ast.Tuple) else (argument,):
            name = dotted(item)
            if name:
                yield name
            elif item.__class__ is ast.Constant and item.value.__class__ is str and item.value.isidentifier():
                yield '"' + item.value


class Reader:
    """One walk over the tree.

    definitions: [kind, name, qualified name, line, column, end line, parent index, data]; index 0 is the module
    places: (name, kind, line, column, scope index, binding, own key, receiver key, note); a text has the whole text as its note
        when the name is a part of it, and the object of the call it is given to as the receiver
        binding: None for an attribute, else (LOCAL | DEFINED | IMPORTED | GLOBAL | FREE, data)
        own key: span of the call or of the name, the key of the engine; receiver key: span of the object before the dot
    imports: (module, name or None, alias, level, line, scope index)
    dynamic: (line, column, scope index, function, receiver key, prefix, suffix): attribute names made at run time"""

    def __init__(self, tree):
        self.definitions = [["module", "", "", 1, 0, 0, -1, {}]]
        self.places, self.imports, self.dynamic = [], [], []
        self.composed = []    # (line, scope index): a class made at run time, type(name, bases, {}), class Both(*bases)
        self.stars = False
        self.known = set()     # qualified names that have a definition
        self.decorations = []  # (index of the definition, key of the decorator, it is called: @cached(60))
        self.shapes = []       # (what, scope index, line, name, value of shape()): "value" urlpatterns = [...], "call" router.register(...), "decorator"
        self.addresses = []    # (text, line, column, scope index): paths of requests, {} for the parts made at run time
        self.general = {}      # what an edit can change for the files that import this one without a new name: {name: its text}
        self.scope = Scope("module", 0, None)
        self.owner = 0         # index of the definition the walk is in
        self.role = None       # ANNOTATION or BASE: what a name that is read there is used for
        self.visitors = {
            ast.Name: self.on_name, ast.Attribute: self.on_attribute, ast.Call: self.on_call, ast.Constant: self.on_constant,
            ast.FunctionDef: self.on_function, ast.AsyncFunctionDef: self.on_function, ast.ClassDef: self.on_class, ast.Lambda: self.on_lambda,
            ast.Import: self.on_import, ast.ImportFrom: self.on_import, ast.Assign: self.on_assign, ast.AnnAssign: self.on_annotated,
            ast.AugAssign: self.on_update, ast.Global: self.on_global, ast.Nonlocal: self.on_global, ast.ExceptHandler: self.on_handler,
            ast.JoinedStr: self.on_joined, ast.Expr: self.on_expression, ast.MatchAs: self.on_match, ast.MatchStar: self.on_match,
            ast.Subscript: self.on_subscript, ast.BinOp: self.on_binary, ast.MatchMapping: self.on_match, ast.MatchClass: self.on_match_class, ast.Return: self.on_return}
        for kind in COMPREHENSIONS:
            self.visitors[kind] = self.on_comprehension
        if hasattr(ast, "TypeAlias"):
            self.visitors[ast.TypeAlias] = self.on_alias
        for statement in tree.body:
            self.visit(statement)
        self.close(self.scope)

    # ---- walking ----
    def visit(self, node):
        visitor = self.visitors.get(node.__class__)
        if visitor is not None:
            visitor(node)
        else:
            self.children(node)

    def children(self, node):
        for name in node._fields:
            value = getattr(node, name, None)
            if value.__class__ is list:
                for item in value:
                    if isinstance(item, ast.AST):
                        self.visit(item)
            elif isinstance(value, ast.AST):
                self.visit(value)

    def visit_as(self, role, node):
        if node is not None:
            before, self.role = self.role, role
            self.visit(node)
            self.role = before

    # ---- scopes ----
    def enter(self, kind, index):
        self.scope = Scope(kind, index, self.scope)
        return self.scope

    def leave(self):
        scope = self.scope
        self.close(scope)
        self.scope = scope.parent

    def close(self, scope):
        """Names used in the scope: its own names stop here, the others are looked up in the scope around it."""
        outer = scope.parent
        while outer is not None and outer.kind == "class":
            outer = outer.parent
        bound = scope.bound
        for place in scope.pending:
            name = place[0]
            how = bound.get(name)
            if how is None or name in scope.skipped:
                if outer is not None:
                    outer.pending.append(place)
                    continue
                if name in BUILTINS and not self.stars:
                    continue
                how = (FREE, None)
            if how[0] == LOCAL:
                if scope.kind == "module" or scope.kind == "class":
                    how = (GLOBAL, scope.index)
                elif place[1] != CALL:
                    continue
            self.places.append(place[:5] + (how,) + place[5:])

    def bind(self, name, how, data=None):
        scope = self.scope
        while scope.kind == "block":   # (name := value) in a comprehension belongs to the function around it
            scope = scope.parent
        bound = scope.bound
        before = bound.get(name)
        # a name with two meanings has none that can be told from the text
        bound[name] = (how, data) if before is None or before == (how, data) else (LOCAL, None) if how == LOCAL or before[0] == LOCAL else (before[0], None)

    def use(self, node, name, kind, key, note=None):
        self.scope.pending.append((name, kind, node.lineno, node.col_offset, self.owner, key, None, note))

    # ---- shapes of values ----
    def shape(self, node, depth=0):
        """A value as plain data: ["s", text], ["n", dotted name, span], ["c", dotted name, span of the name, arguments, keywords],
        ["l", values] or None."""
        kind = node.__class__
        if kind is ast.Constant:
            return ["s", node.value] if node.value.__class__ is str and len(node.value) <= TEXT_LIMIT else ["b", node.value] if node.value.__class__ is bool else None
        if kind is ast.Name or kind is ast.Attribute:
            name = dotted(node)
            return ["n", name, span(node)] if name else None
        if depth > 6:
            return None
        if kind is ast.Call:
            name = dotted(node.func)
            if name is None:
                # Order.objects.filter(...): the value speaks of what the chain starts with
                return self.shape(node.func.value, depth + 1) if node.func.__class__ is ast.Attribute else None
            return ["c", name, span(node.func), [self.shape(item, depth + 1) for item in node.args[:40]],
                    {item.arg: self.shape(item.value, depth + 1) for item in node.keywords if item.arg}]
        if kind is ast.List or kind is ast.Tuple or kind is ast.Set:
            return ["l", [self.shape(item, depth + 1) for item in node.elts]]
        if kind is ast.BinOp and node.op.__class__ is ast.Add:
            left, right = self.shape(node.left, depth + 1), self.shape(node.right, depth + 1)
            parts = [part for side in (left, right) if side for part in (side[1] if side[0] == "l" else [side])]
            return ["l", parts] if parts else None
        if kind is ast.JoinedStr:
            return ["s", "".join(value.value if value.__class__ is ast.Constant else "{}" for value in node.values)]
        if kind is ast.Starred or kind is ast.Await:
            return self.shape(node.value, depth + 1)
        return None

    def note_value(self, target, value):
        """A name of a class body, or a name of the module that holds routes."""
        if target.__class__ is not ast.Name or value is None or self.scope.kind not in ("class", "module"):
            return
        if self.scope.kind == "module":
            called = dotted(value.func) if value.__class__ is ast.Call else None
            first = value.elts[0] if value.__class__ is ast.List and value.elts else None
            routes = first.__class__ is ast.Call and (dotted(first.func) or "").rpartition(".")[2] in ROUTE_CALLS
            if not routes and not target.id.endswith("patterns") and not (called and called.endswith(CONTAINERS)):
                return
        shape = self.shape(value)
        if shape and shape[0] != "b" and shape != ["l", []]:
            self.shapes.append(("value", self.owner, target.lineno, target.id, shape))

    # ---- names ----
    def on_name(self, node):
        name = node.id
        context = node.ctx.__class__
        if context is ast.Load:
            self.use(node, name, READ if self.role is None else self.role, None)
        else:
            self.bind(name, LOCAL)
            if self.scope.kind != "function" and self.scope.kind != "block":
                self.define_value(node)
            elif name in self.scope.skipped:   # global name; name = 1
                self.use(node, name, WRITE if context is ast.Store else DELETE, None)

    def define_value(self, node):
        """A name set at the level of the module or of a class body."""
        if self.qualified(node.id) not in self.known:
            self.define("constant" if self.scope.kind == "module" else "attribute", node.id, node, {})

    def qualified(self, name):
        prefix = self.definitions[self.owner][2]
        return prefix + "." + name if prefix else name

    def define(self, kind, name, node, data):
        full = self.qualified(name)
        self.known.add(full)
        self.definitions.append([kind, name, full, node.lineno, node.col_offset, node.end_lineno, self.owner, data])
        return len(self.definitions) - 1

    def on_attribute(self, node):
        context = node.ctx.__class__
        kind = WRITE if context is ast.Store else DELETE if context is ast.Del else READ if self.role is None else self.role
        self.attribute(node, kind, span(node))

    def attribute(self, node, kind, key, note=None):
        value = node.value
        if value.__class__ is ast.Call and value.func.__class__ is ast.Name and value.func.id == "super":
            note = "super" if not value.args or getattr(value.args[0], "id", "") in ("__class__", self.class_name()) else "super of another class"
        elif value.__class__ is ast.Name and value.id == self.scope_self():
            note = "self"
            if kind == WRITE:
                self.define_instance_value(node)
        # the name after the dot stands at the end of the expression
        self.places.append((node.attr, kind, node.end_lineno, max(node.end_col_offset - len(node.attr.encode()), 0), self.owner, None, key, span(value), note))
        self.visit(value)

    def scope_self(self):
        scope = self.scope
        while scope is not None and scope.kind == "block":
            scope = scope.parent
        return scope.first if scope is not None else None

    def define_instance_value(self, node):
        """self.total = 0 in a method: an attribute of the class, defined where it is first set."""
        index = self.owner
        while index > 0 and self.definitions[index][0] == "function":
            index = self.definitions[index][6]
        method = self.definitions[index]
        if method[0] != "method":
            return
        full = self.definitions[method[6]][2] + "." + node.attr
        if full not in self.known:
            self.known.add(full)
            self.definitions.append(["attribute", node.attr, full, node.end_lineno, node.end_col_offset - len(node.attr.encode()), node.end_lineno,
                                     method[6], {"in": method[1]}])

    # ---- calls ----
    def on_call(self, node, decorator=False):
        function = node.func
        key = span(node)
        if function.__class__ is ast.Name:
            self.use(function, function.id, CALL, key, "decorator" if decorator else None)
            if function.id in DYNAMIC_READERS:
                self.on_dynamic(node, function.id)
            elif function.id == "type" and len(node.args) == 3:
                self.composed.append((node.lineno, self.owner))
        elif function.__class__ is ast.Attribute:
            if getattr(function.value, "id", "") == "__all__":   # __all__.extend([...])
                self.note_general("__all__", node)
            self.attribute(function, CALL, key, "decorator" if decorator else None)
            if function.attr in JOINING_METHODS and not decorator:
                self.shapes.append(("call", self.owner, node.lineno, function.attr, self.shape(node)))
            if function.attr in ("attrgetter", "methodcaller"):
                self.on_dynamic(node, function.attr)
        else:
            if function.__class__ is ast.Call and getattr(function.func, "id", None) == "type" and len(function.args) == 1:   # type(self)(...)
                self.places.append(("__class__", CALL, node.lineno, node.col_offset, self.owner, None, key, span(function.args[0]), "type"))
            self.visit(function)
        role, self.role = self.role, None
        before = span(function.value) if function.__class__ is ast.Attribute else None
        asked = before if function.__class__ is ast.Attribute and function.attr in FIELD_TEXTS else None   # near("amount") of a manager of the project: any text
        for argument in node.args:
            if argument.__class__ is ast.Constant:
                self.on_constant(argument, asked)
            else:
                self.visit(argument)
        called = function.attr if function.__class__ is ast.Attribute else getattr(function, "id", "")
        if node.args and (called[:1].isupper() or called == "cls"):   # Order(1, "new"): the fields it fills are not named
            self.places.append(("*", KEYWORD, node.lineno, node.col_offset, self.owner, None, key, before, called))
        for keyword in node.keywords:
            self.places.append((keyword.arg or "**", KEYWORD, keyword.lineno, keyword.col_offset, self.owner, None, key,
                                before, function.attr if function.__class__ is ast.Attribute else dotted(function)))
            self.visit(keyword.value)
        self.role = role

    def on_dynamic(self, node, function):
        """getattr(order, "get_" + name): the part of the name that is known. A whole constant name is a string like any other."""
        position = 0 if function in ("attrgetter", "methodcaller") else 1
        if len(node.args) <= position:
            return
        receiver = span(node.args[0]) if position else None
        for name in node.args if function == "attrgetter" else node.args[position:position + 1]:
            if isinstance(name, ast.Constant):
                for part in name.value.split(".") if isinstance(name.value, str) else ():   # attrgetter("customer.name")
                    if part.isidentifier():
                        self.places.append((part, ATTRIBUTE_TEXT, name.lineno, name.col_offset, self.owner, None, None, receiver, None))
                continue
            prefix, suffix = known_ends(name)
            self.dynamic.append((node.lineno, node.col_offset, self.owner, function, receiver, prefix, suffix))

    def on_subscript(self, node):
        """globals()["make_" + kind]: a name of this module."""
        called, name = node.value.__class__ is ast.Call and getattr(node.value.func, "id", None), node.slice
        if called == "globals":
            if name.__class__ is ast.Constant:
                if name.value.__class__ is str and name.value.isidentifier():
                    self.places.append((name.value, ATTRIBUTE_TEXT, name.lineno, name.col_offset, self.owner, None, None, None, called))
            else:
                self.dynamic.append((node.lineno, node.col_offset, self.owner, called, None) + known_ends(name))
        self.children(node)

    def on_constant(self, node, receiver=None):
        text = node.value
        if text.__class__ is str and text and len(text) <= TEXT_LIMIT:
            if TEXT_NAME.match(text):
                self.string(text, node, receiver)
            elif " " not in text and (text[0] == "/" or OPEN_ADDRESS.match(text)):   # "{}/lines/".format(address)
                self.addresses.append((HOLE.sub("{}", text.partition("?")[0]), node.lineno, node.col_offset, self.owner))
        if text.__class__ is str and "{%" in text:   # a template inside the code: Template("{% money 1 %}")
            for place in TemplateReader("", text).places:
                if place[1] == TEMPLATE:
                    self.places.append((place[0], TEMPLATE, node.lineno + place[2] - 1, place[3], self.owner, None, None, None, place[8]))

    def string(self, text, node, receiver):
        if text.isidentifier():
            if "__" in text.strip("_"):   # a lookup: customer__name
                for part in text.split("__"):
                    if part:
                        self.places.append((part, STRING, node.lineno, node.col_offset, self.owner, None, None, receiver, "__"))
            self.places.append((text, STRING, node.lineno, node.col_offset, self.owner, None, None, receiver, None))
        elif text[0] == "/":
            self.addresses.append((text, node.lineno, node.col_offset, self.owner))
        elif "/" in text or ":" in text or "-" in text[1:] or text.endswith(SUFFIXES):   # a template, the name of a route
            self.places.append((text if "/" in text else text.rpartition(":")[2], STRING, node.lineno, node.col_offset, self.owner, None, None, None, None))
        if not text.isidentifier() and ("." in text or ":" in text or "-" in text):
            parts = text.replace(":", ".").lstrip("-").split(".")
            if all(part.isidentifier() for part in parts):
                self.places.append((parts[-1], STRING, node.lineno, node.col_offset, self.owner, None, None, receiver, text))

    def on_binary(self, node):
        """address + "/lines/": the path of a request whose beginning is not known. A long chain a + b + c... goes without a call for each."""
        rights = []
        while node.left.__class__ is ast.BinOp and not (node.op.__class__ is ast.Add and node.right.__class__ is ast.Constant and node.right.value.__class__ is str):
            rights.append(node.right)
            node = node.left
        self.one_binary(node)
        for right in reversed(rights):
            self.visit(right)

    def one_binary(self, node):
        right = node.right
        if node.op.__class__ is ast.Add and right.__class__ is ast.Constant and right.value.__class__ is str and node.left.__class__ is not ast.Constant:
            text = right.value.partition("?")[0]
            if "/" in text and " " not in text and len(text) <= TEXT_LIMIT and re.search(r"\w", text):
                self.addresses.append(("{}/" + text.lstrip("/"), right.lineno, right.col_offset, self.owner))
                self.visit(node.left)
                return
        self.children(node)

    def on_joined(self, node):
        first = next((value for value in node.values[:2] if value.__class__ is ast.Constant), None)   # f"/orders/{number}/", f"{address}/lines/"
        if first is not None and first.value[:1] == "/":
            text = "".join(value.value if value.__class__ is ast.Constant else "{}" for value in node.values)
            if len(text) <= TEXT_LIMIT and " " not in text and len(text) > 1:
                self.addresses.append((text.partition("?")[0], node.lineno, node.col_offset, self.owner))
        for value in node.values:
            if value.__class__ is not ast.Constant:
                self.visit(value)

    def on_expression(self, node):
        if node.value.__class__ is not ast.Constant:   # a docstring names nothing
            self.visit(node.value)

    def class_name(self):
        """Name of the class around the walk, "" outside of one."""
        index = self.owner
        while index > 0 and self.definitions[index][0] != "class":
            index = self.definitions[index][6]
        return self.definitions[index][1] if index > 0 else ""

    def on_return(self, node):
        value = node.value
        if value.__class__ is ast.Name:   # a function that returns its inner function: a decorator, a factory
            returned = self.definitions[self.owner][7].setdefault("r", [])
            if value.id not in returned:
                returned.append(value.id)
            self.definitions[self.owner][7].setdefault("rl", []).append(value.lineno)
        if value is not None:
            self.visit(value)

    # ---- definitions ----
    def decorate(self, node, index):
        for item in node.decorator_list:
            called = item.__class__ is ast.Call
            name = dotted(item.func if called else item)
            self.decorations.append((index, span(item), called, name))
            if name and name.rpartition(".")[2] in JOINING_DECORATORS:
                self.shapes.append(("decorator", index, item.lineno, name, self.shape(item)))

    def decorators(self, node):
        names = []
        for item in node.decorator_list:
            called = item.__class__ is ast.Call
            names.append(dotted(item.func if called else item))
            if called:
                self.on_call(item, True)
            elif item.__class__ is ast.Name:
                self.use(item, item.id, CALL, span(item), "decorator")
            elif item.__class__ is ast.Attribute:
                self.attribute(item, CALL, span(item), "decorator")
            else:
                self.visit(item)
        data = {}
        if names:
            data["d"] = names
            data["l"] = min(item.lineno for item in node.decorator_list)   # a text in them belongs to the definition
        given = [name for item in node.decorator_list if item.__class__ is ast.Call for name in names_inside(item)]
        if given:
            data["g"] = given[:GIVEN_LIMIT]
        return names, data

    def on_function(self, node):
        names, data = self.decorators(node)
        arguments = node.args
        every = arguments.posonlyargs + arguments.args + arguments.kwonlyargs
        extra = [item for item in (arguments.vararg, arguments.kwarg) if item is not None]
        for value in arguments.defaults + arguments.kw_defaults:
            if value is not None:
                self.visit(value)
        for argument in every + extra:
            self.visit_as(ANNOTATION, argument.annotation)
        self.visit_as(ANNOTATION, node.returns)
        in_class = self.scope.kind == "class"
        if node.__class__ is ast.AsyncFunctionDef:
            data["a"] = 1
        data["p"] = [argument.arg for argument in every] + ["*" + argument.arg for argument in extra]
        index = self.define("method" if in_class else "function", node.name, node, data)
        self.decorate(node, index)
        if node.name.startswith("test") or any(name and name.endswith("fixture") for name in names):   # pytest gives fixtures by the name
            for argument in every:
                if argument.arg not in ("self", "cls", "request"):
                    self.places.append((argument.arg, PARAMETER, argument.lineno, argument.col_offset, index, None, None, None, None))
        self.bind(node.name, DEFINED, index)
        outer, self.owner = self.owner, index
        scope = self.enter("function", index)
        if in_class and every and not any(name == "staticmethod" for name in names):
            scope.first = every[0].arg
        elif not in_class:   # a function inside a method sees its self
            around = scope.parent
            while around is not None and around.kind == "block":
                around = around.parent
            scope.first = around.first if around is not None and around.kind == "function" else None
        for argument in every + extra:
            scope.bound[argument.arg] = (LOCAL, None)
        for statement in node.body:
            self.visit(statement)
        self.leave()
        self.owner = outer

    def on_class(self, node):
        _names, data = self.decorators(node)
        bases = []
        for base in node.bases:
            inner = base.value if base.__class__ is ast.Subscript else base
            bases.append(dotted(inner))
            self.visit_as(BASE, base)
            if base.__class__ is ast.Starred:
                self.composed.append((node.lineno, self.owner))
        for keyword in node.keywords:
            self.visit(keyword.value)
        data["b"] = bases
        if any(base.__class__ is ast.Subscript for base in node.bases) or getattr(node, "type_params", None):   # class Mine(Repo[Order])
            self.general["*<" + self.qualified(node.name)] = " ".join(ast.dump(item) for item in list(node.bases) + list(getattr(node, "type_params", ())))
        meta = next((dotted(keyword.value) or "?" for keyword in node.keywords if keyword.arg == "metaclass"), None)
        if meta:
            data["m"] = meta
        index = self.define("class", node.name, node, data)
        self.decorate(node, index)
        self.bind(node.name, DEFINED, index)
        outer, self.owner = self.owner, index
        self.enter("class", index)
        for statement in node.body:
            self.visit(statement)
        self.leave()
        self.owner = outer

    def on_lambda(self, node):
        arguments = node.args
        for value in arguments.defaults + arguments.kw_defaults:
            if value is not None:
                self.visit(value)
        scope = self.enter("block", self.owner)
        for argument in arguments.posonlyargs + arguments.args + arguments.kwonlyargs + [arguments.vararg, arguments.kwarg]:
            if argument is not None:
                scope.bound[argument.arg] = (LOCAL, None)
        self.visit(node.body)
        self.leave()

    def on_comprehension(self, node):
        self.visit(node.generators[0].iter)
        self.enter("block", self.owner)
        for position, generator in enumerate(node.generators):
            self.bind_targets(generator.target)
            if position:
                self.visit(generator.iter)
            for test in generator.ifs:
                self.visit(test)
        if node.__class__ is ast.DictComp:
            self.visit(node.key)
            self.visit(node.value)
        else:
            self.visit(node.elt)
        self.leave()

    def bind_targets(self, target):
        """Targets of a comprehension are never names of the module."""
        for item in ast.walk(target):
            if item.__class__ is ast.Name:
                self.scope.bound[item.id] = (LOCAL, None)
            elif item.__class__ is ast.Attribute:
                self.visit(item)

    # ---- statements that bind ----
    def on_import(self, node):
        plain = node.__class__ is ast.Import
        for alias in node.names:
            if plain:
                name = alias.asname or alias.name.split(".")[0]
                self.bind(name, IMPORTED, (alias.name if alias.asname else name, None, 0))
                self.imports.append((alias.name, None, alias.asname, 0, node.lineno, self.owner))
            elif alias.name == "*":
                self.stars = True
                self.imports.append((node.module or "", "*", None, node.level, node.lineno, self.owner))
            else:
                self.bind(alias.asname or alias.name, IMPORTED, (node.module or "", alias.name, node.level))
                self.imports.append((node.module or "", alias.name, alias.asname, node.level, node.lineno, self.owner))
                self.places.append((alias.name, IMPORT, alias.lineno, alias.col_offset, self.owner, (IMPORTED, (node.module or "", alias.name, node.level)), None, None, None))

    def note_general(self, name, value):
        """__all__ = [...], T = TypeVar("T", bound=Order)"""
        made = value.__class__ is ast.Call and (dotted(value.func) or "").rpartition(".")[2] in ("TypeVar", "ParamSpec", "TypeVarTuple", "NewType")
        if self.scope.kind == "module" and (name == "__all__" or made):
            self.general["*" + name] = self.general.get("*" + name, "") + ast.dump(value)

    def on_assign(self, node):
        self.visit(node.value)
        self.note_general(getattr(node.targets[0], "id", ""), node.value)
        for target in node.targets:
            before = len(self.definitions)
            self.visit(target)
            for definition in self.definitions[before:]:   # the value belongs to the definition
                definition[5] = node.end_lineno
        self.note_value(node.targets[0], node.value)

    def on_annotated(self, node):
        self.visit_as(ANNOTATION, node.annotation)
        if node.value is not None:
            self.visit(node.value)
        before = len(self.definitions)
        self.visit(node.target)
        for definition in self.definitions[before:]:
            definition[5] = node.end_lineno
        self.note_value(node.target, node.value)

    def on_update(self, node):
        self.visit(node.value)
        self.note_general(getattr(node.target, "id", ""), node.value)
        self.note_value(node.target, node.value)
        target = node.target
        if target.__class__ is ast.Attribute:
            self.attribute(target, UPDATE, span(target))
        elif target.__class__ is ast.Name:
            if target.id in self.scope.skipped or self.scope.kind == "module":
                self.use(target, target.id, UPDATE, None)
            else:
                self.bind(target.id, LOCAL)
        else:
            self.visit(target)

    def on_global(self, node):
        self.scope.skipped = tuple(self.scope.skipped) + tuple(node.names)

    def on_handler(self, node):
        if node.type is not None:
            self.visit_as(ANNOTATION, node.type)
        if node.name:
            self.bind(node.name, LOCAL)
        for statement in node.body:
            self.visit(statement)

    def on_match(self, node):
        name = getattr(node, "name", None) or getattr(node, "rest", None)
        if name:
            self.bind(name, LOCAL)
        self.children(node)

    def on_match_class(self, node):
        self.visit_as(ANNOTATION, node.cls)
        for name in node.kwd_attrs:   # case Point(x=0) reads x
            self.places.append((name, ATTRIBUTE_TEXT, node.lineno, node.col_offset, self.owner, None, None, None, None))
        for item in node.patterns + node.kwd_patterns:
            self.visit(item)

    def on_alias(self, node):
        self.visit_as(ANNOTATION, node.value)
        self.bind(node.name.id, LOCAL)
        if self.scope.kind != "function":
            self.define_value(node.name)


def known_ends(node):
    """Constant beginning and end of a text made at run time: "get_" + name, f"get_{name}_display", "get_%s" % name."""
    if isinstance(node, ast.JoinedStr) and node.values:
        first, last = node.values[0], node.values[-1]
        return (first.value if isinstance(first, ast.Constant) else "", last.value if isinstance(last, ast.Constant) else "")
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = node.left.value if isinstance(node.left, ast.Constant) and isinstance(node.left.value, str) else known_ends(node.left)[0]
        right = node.right.value if isinstance(node.right, ast.Constant) and isinstance(node.right.value, str) else known_ends(node.right)[1]
        return left, right
    text = None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) and isinstance(node.left, ast.Constant):
        text, mark = node.left.value, "%"
    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format" and isinstance(node.func.value, ast.Constant):
        text, mark = node.func.value.value, "{"
    if isinstance(text, str) and mark in text:
        end = text.rsplit("}" if mark == "{" else "%", 1)[-1]
        return text.split(mark, 1)[0], end[1:] if mark == "%" else end
    return "", ""
