"""Records and AST helpers shared by the parts of the project model (model/api.py)."""
import ast
import itertools
import re

BLOCK_FIELDS = ("body", "orelse", "handlers", "finalbody", "cases")
FUNCTION_NODES = (ast.FunctionDef, ast.AsyncFunctionDef)
SCOPE_NODES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
COMPREHENSION_NODES = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


def dotted_text(node):
    """«a.b.c» of a Name/Attribute chain; None for anything else."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    parts.append(node.id)
    return ".".join(reversed(parts))


def last_part(dotted):
    return dotted.rsplit(".", 1)[-1]


def first_line(node):
    """First line of a definition with its decorators: the lineno of a decorated def is the line of the def itself."""
    decorators = getattr(node, "decorator_list", None)
    return min(node.lineno, decorators[0].lineno) if decorators else node.lineno


def all_nodes(tree):
    """Every node inside a tree, in the order of ast.walk(), without the tree itself, operators and contexts. The list is made once and lives on the tree."""
    found = getattr(tree, "all_nodes", None)
    if found is None:
        found = tree.all_nodes = listed_nodes(tree)
    return found


def listed_nodes(tree):
    """all_nodes() of a tree that is asked once: nothing is kept."""
    found = []
    for node in itertools.chain((tree,), found):   # the list grows while it is read
        kind = type(node)
        fields = _FIELDS.get(kind)
        if fields is None:
            fields = _FIELDS[kind] = () if kind is ast.Constant else tuple(name for name in kind._fields if name not in _WITHOUT_NODES)
        for name in fields:
            value = getattr(node, name, None)
            if isinstance(value, ast.AST):
                found.append(value)
            elif type(value) is list:
                found += [item for item in value if isinstance(item, ast.AST)]
    return found


_FIELDS = {}   # {type of a node: its fields that may hold nodes}
_NEVER_NODES = {"id", "attr", "arg", "kind", "type_comment", "level", "module"}
_WITHOUT_NODES = {"ctx", "op", "ops", *_NEVER_NODES}
_CHILD_FIELDS = {}


def child_nodes(node):
    """[node] of ast.iter_child_nodes() in its order: its two generators ask every field of every node, the names and the values too."""
    kind = type(node)
    fields = _CHILD_FIELDS.get(kind)
    if fields is None:
        fields = _CHILD_FIELDS[kind] = () if kind is ast.Constant else tuple(name for name in kind._fields if name not in _NEVER_NODES)
    found = []
    for name in fields:
        value = getattr(node, name, None)
        if type(value) is list:
            found += [item for item in value if isinstance(item, ast.AST)]
        elif isinstance(value, ast.AST):
            found.append(value)
    return found


def parent_pairs(tree):
    """(child, parent) of all_nodes(), in its order."""
    for parent in itertools.chain((tree,), all_nodes(tree)):
        for name in _FIELDS[type(parent)]:
            value = getattr(parent, name, None)
            if isinstance(value, ast.AST):
                yield value, parent
            elif type(value) is list:
                for item in value:
                    if isinstance(item, ast.AST):
                        yield item, parent


def class_nodes(tree):
    """The classes of a tree, in the order of ast.walk(); kept on it."""
    found = getattr(tree, "class_nodes", None)
    if found is None:
        found = tree.class_nodes = [node for node in all_nodes(tree) if isinstance(node, ast.ClassDef)]
    return found


def child_blocks(statement):
    """[(field, [statement, ...])] of a compound statement; handlers and match cases are entries of their own."""
    blocks = []
    for field in BLOCK_FIELDS:
        block = getattr(statement, field, None)
        if block and isinstance(block, list):
            blocks.append((field, block))
    return blocks


def own_nodes(root):
    """Nodes inside a function, class or module without the bodies of nested functions, classes and lambdas; the nested
    definition itself is included, its decorators and defaults too (they run in the outer scope)."""
    pending = child_nodes(root)
    while pending:
        node = pending.pop()
        yield node
        if isinstance(node, SCOPE_NODES):
            pending.extend(getattr(node, "decorator_list", ()))
            arguments = getattr(node, "args", None)
            if arguments is not None:
                pending.extend(arguments.defaults)
                pending.extend(default for default in arguments.kw_defaults if default is not None)
            if isinstance(node, ast.ClassDef):
                pending.extend(node.bases)
                pending.extend(keyword.value for keyword in node.keywords)
            continue
        pending.extend(child_nodes(node))


def block_statements(statements):
    """Statements of a block with those of nested blocks (if, try, with, loops), without function and class bodies."""
    for statement in statements:
        yield statement
        if isinstance(statement, SCOPE_NODES):
            continue
        for _field, block in child_blocks(statement):
            yield from block_statements(block)


def target_names(target):
    """Names bound by an assignment target."""
    if isinstance(target, ast.Name):
        yield target.id
    elif isinstance(target, (ast.Tuple, ast.List)):
        for element in target.elts:
            yield from target_names(element)
    elif isinstance(target, ast.Starred):
        yield from target_names(target.value)


def keyword_value(call, name):
    for keyword in call.keywords:
        if keyword.arg == name:
            return keyword.value
    return None


TEST_PATH = re.compile(r"(^|/)((?:unit)?tests?|testing|testutils?|e2e|factories|conftest)(/|\.py$)|(^|/)(tests?_[^/]*|[^/]*_tests?|factories|conftest)\.py$")


def is_test_path(file):
    """Code that only tests run, by the names pytest, unittest and factory_boy give it."""
    return bool(TEST_PATH.search(file))


def place_of(node):
    """What tells a node from every other one of its file, whichever parse made it. The parts of an f-string share one position before Python 3.12."""
    detail = getattr(node, "attr", None) or getattr(node, "id", None) or (repr(node.value) if isinstance(node, ast.Constant) else None)
    return node.lineno, node.col_offset, node.end_lineno, node.end_col_offset, type(node), detail


def constant_value(node, default=None):
    return node.value if isinstance(node, ast.Constant) else default


def string_elements(node):
    """Text of the string elements of a tuple, list or set literal; None when the node is not one or has other parts."""
    if not isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return None
    texts = [element.value for element in node.elts
             if isinstance(element, ast.Constant) and isinstance(element.value, str)]
    return texts if len(texts) == len(node.elts) else None


class Record:
    """Small record: fields from __slots__, equality by identity, readable repr."""
    __slots__ = ()

    def __init__(self, **values):
        for name in self.__slots__:
            setattr(self, name, values.pop(name, None))
        if values:
            raise TypeError("{}: unknown fields {}".format(type(self).__name__, sorted(values)))

    def __repr__(self):
        shown = ", ".join("{}={!r}".format(name, getattr(self, name)) for name in self.__slots__
                          if not name.startswith("_") and isinstance(getattr(self, name), (str, int, bool, tuple)))
        return "{}({})".format(type(self).__name__, shown)


class Definition(Record):
    """What a name points to. kind: module, class, function, constant, attribute; unknown for an external object
    nothing is known about. ambiguous: branches of an if/try bind the name to different things."""
    __slots__ = ("kind", "name", "file", "line", "external", "qualname", "folder", "ambiguous", "owner", "_model")

    @property
    def node(self):
        """In the tree that is loaded now; not kept, a kept node would hold a part of the tree."""
        return self._model.definition_node(self) if self.file and self._model is not None else None

    @property
    def key(self):
        return (self.file or self.folder or "", self.qualname or self.name)

    @property
    def short_name(self):
        return last_part(self.name)


class TypeInfo:
    """Type of a value. Two infos are equal when kind, name, params and optional are."""
    __slots__ = ("kind", "name", "params", "optional", "source", "definition", "receiver")

    def __init__(self, kind, name, params=(), optional=False, source=None, definition=None, receiver=None):
        self.kind, self.name, self.params = kind, name, tuple(params)
        self.optional, self.source, self.definition = optional, source, definition
        self.receiver = receiver   # the object a bound method was read from

    def replace(self, **changes):
        values = {name: getattr(self, name) for name in self.__slots__}
        values.update(changes)
        return TypeInfo(**values)

    @property
    def short_name(self):
        return last_part(self.name)

    def same_class(self, other):
        return self.kind == other.kind and self.name == other.name

    def __eq__(self, other):
        return (isinstance(other, TypeInfo) and self.same_class(other) and self.params == other.params
                and self.optional == other.optional)

    def __hash__(self):
        return hash((self.kind, self.name))

    def __str__(self):
        text = self.name if self.kind == "instance" else "{} {}".format(self.kind, self.name)
        if self.kind == "none":
            text = "None"
        if self.params:
            text += "[{}]".format(", ".join("?" if param is None else str(param) for param in self.params))
        return text + (" | None" if self.optional else "")

    def __repr__(self):
        return "TypeInfo({}, source={!r})".format(self, self.source)


class ParameterInfo(Record):
    """kind: positional, vararg, keyword, kwarg."""
    __slots__ = ("name", "annotation", "default", "kind", "index")


class AttributeInfo(Record):
    """An attribute of a class: from the class body (in_init False) or assigned to self in a method. value: the one the class
    has when its body ends; None when branches give different ones or the body changes it (computed is then True)."""
    __slots__ = ("name", "line", "value", "annotation", "owner", "in_init", "function", "file", "assignments", "computed")


class ExternalClass(Record):
    """A class outside the project. known False: only its name is known."""
    __slots__ = ("name", "known", "members")

    @property
    def short_name(self):
        return last_part(self.name)


class ExternalMethod(Record):
    __slots__ = ("name", "cls")


class CallSite(Record):
    __slots__ = ("file", "line", "function", "_node", "_model")

    def __init__(self, node=None, model=None, **values):
        super().__init__(_node=node, _model=model, **values)

    @property
    def node(self):
        return self._node if self._model is None else self._model.at_hand(self._node, self.file)


class SettingValue(Record):
    __slots__ = ("node", "file", "line")


def parameters_of(node):
    """[ParameterInfo] of a def or lambda, in the order of the signature."""
    arguments = node.args
    positional = list(getattr(arguments, "posonlyargs", ())) + list(arguments.args)
    first_default = len(positional) - len(arguments.defaults)
    found = []
    for index, argument in enumerate(positional):
        default = arguments.defaults[index - first_default] if index >= first_default else None
        found.append(ParameterInfo(name=argument.arg, annotation=argument.annotation, default=default,
                                   kind="positional", index=index))
    if arguments.vararg:
        found.append(ParameterInfo(name=arguments.vararg.arg, annotation=arguments.vararg.annotation, kind="vararg"))
    for argument, default in zip(arguments.kwonlyargs, arguments.kw_defaults):
        found.append(ParameterInfo(name=argument.arg, annotation=argument.annotation, default=default, kind="keyword"))
    if arguments.kwarg:
        found.append(ParameterInfo(name=arguments.kwarg.arg, annotation=arguments.kwarg.annotation, kind="kwarg"))
    return found


# ---------- types used by all parts of the type engine ----------
QUERYSET = "django.db.models.QuerySet"
MANAGER = "django.db.models.Manager"
BASE_MANAGER = "django.db.models.manager.BaseManager"
MODEL = "django.db.models.Model"
NUMBERS = ("builtins.int", "builtins.float", "builtins.complex")
SEQUENCES = {"builtins.list", "builtins.set", "builtins.frozenset", "collections.deque", "collections.abc.Sequence",
             "collections.abc.Iterable", "collections.abc.Iterator", "collections.abc.Collection", "collections.abc.Set",
             "collections.abc.MutableSequence", "collections.abc.MutableSet", "collections.abc.KeysView", "collections.abc.ValuesView",
             "collections.abc.Generator", "collections.abc.AsyncIterator", "collections.abc.AsyncIterable",
             "collections.abc.AsyncGenerator", "collections.abc.Reversible", "collections.abc.Container"}
MAPPINGS = {"builtins.dict", "collections.abc.Mapping", "collections.abc.MutableMapping", "collections.defaultdict",
            "collections.OrderedDict"}


def builtin(name, params=(), source="literal"):
    return TypeInfo("instance", "builtins." + name, params, source=source)


def none_type(source="literal"):
    return TypeInfo("none", "builtins.None", source=source)


def coroutine(result, source="call"):
    return TypeInfo("coroutine", "collections.abc.Coroutine", (result,), source=source)


def merge(types):
    """One type for a value that has any of these; None when they differ or one of them is not known."""
    types = list(types)
    if not types or any(item is None for item in types):
        return None
    real = [item for item in types if item.kind != "none"]
    if not real:
        return types[0]
    first = real[0]
    if any(not first.same_class(item) for item in real[1:]):
        return None
    params = first.params
    for item in real[1:]:
        if len(item.params) != len(params):
            params = ()
            break
        params = tuple(left if left == right else None for left, right in zip(params, item.params))
    optional = len(real) != len(types) or any(item.optional for item in real)
    return first.replace(params=params, optional=optional)
