"""The type a call gives: constructors, builtins, methods, querysets, functions of the project by their
annotation or their return statements; and which functions a call runs.

Part of the type engine (model/types.py)."""
import ast

from raccode.model import library
from raccode.model.base import (
    BASE_MANAGER, FUNCTION_NODES, MANAGER, MAPPINGS, NUMBERS, QUERYSET, SEQUENCES, AttributeInfo, Definition,
    ExternalClass, TypeInfo, builtin, constant_value, coroutine, dotted_text, keyword_value, last_part, merge,
    none_type, own_nodes,
)

MAKES_CLASSES = {"enum.Enum", "enum.IntEnum", "enum.StrEnum", "enum.Flag", "enum.IntFlag", "typing.NamedTuple", "typing.TypedDict",
                 "typing_extensions.TypedDict", "django.db.models.Choices", "django.db.models.TextChoices", "django.db.models.IntegerChoices"}

# methods of a queryset or manager by what they give: a queryset of the same rows, a row, a row or None, (row, created)
SAME_QUERYSET = {"all", "filter", "exclude", "order_by", "reverse", "distinct", "select_related", "prefetch_related", "annotate",
                 "alias", "defer", "only", "using", "select_for_update", "extra", "union", "intersection", "difference", "none",
                 "complex_filter", "get_queryset"}
ROW = {"get", "create", "latest", "earliest"}
OPTIONAL_ROW = {"first", "last"}
ROW_AND_FLAG = {"get_or_create", "update_or_create"}
QUERYSET_PLAIN = {"count": "()int", "exists": "()bool", "update": "()int", "delete": "()tuple[int,dict[str,int]]",
                  "aggregate": "()dict[str,?]", "contains": "()bool", "bulk_update": "()int", "explain": "()str"}
RELATED_CHANGES = {"add", "remove", "set", "clear"}
CONTAINER_CALLS = {"list": "builtins.list", "set": "builtins.set", "frozenset": "builtins.frozenset", "sorted": "builtins.list"}
CONVERSIONS = {"str", "int", "float", "bool", "bytes", "complex", "bytearray"}
NEVER_KNOWN = {"getattr", "pow", "divmod", "eval", "vars", "anext", "aiter", "super", "object"}
DEPENDS_ON_ARGUMENTS = {"subprocess.check_output", "re.findall", "re.split", "functools.partial", "functools.reduce"}
OR_404 = {"django.shortcuts.get_object_or_404", "django.shortcuts.get_list_or_404", "django.shortcuts.aget_object_or_404",
          "rest_framework.generics.get_object_or_404"}
CONTEXT_MANAGERS = {"contextlib.contextmanager": "contextlib._GeneratorContextManager",
                    "contextlib.asynccontextmanager": "contextlib._AsyncGeneratorContextManager"}


def is_super_call(func):
    """func of super().method(...)."""
    return (isinstance(func, ast.Attribute) and isinstance(func.value, ast.Call) and isinstance(func.value.func, ast.Name)
            and func.value.func.id == "super")


def called(found, source="call"):
    return found.replace(source=source) if found is not None else None


class CallTypes:
    """Mixin of TypeEngine."""

    def _call(self, node, file, function):
        special = self._special_call(node, file, function)
        if special is not None:
            return special if special is not False else None
        target = self.type_of(node.func, file, function)
        if target is None:
            return None
        if target.kind == "class":
            return self._construct(target, node, file, function)
        if target.kind == "function":
            return self._function_result(target, node, file, function)
        if target.kind == "instance":
            return self.method_result(target, "__call__")
        text = library.returns(target.name) if target.kind in ("module", "external") else None
        return self.from_text(text, None, "call", lambda index: self._argument(node, index, file, function)) if text else None

    def _argument(self, call, index, file, function):
        if index < len(call.args) and not any(isinstance(item, ast.Starred) for item in call.args[:index + 1]):
            return self.type_of(call.args[index], file, function)
        return None

    # ---------- calls whose result depends on the arguments ----------
    def _special_call(self, node, file, function):
        """False: known to be unknown; None: not one of these calls."""
        if is_super_call(node.func):
            return self._super_call(node, file) or False
        definition = self.model.resolve(node.func, file, function) if dotted_text(node.func) is not None else None
        if definition is None or not definition.external:
            return None
        name = definition.name
        if name.startswith("builtins.") and name.count(".") == 1:
            return self._builtin_call(node, last_part(name), file, function)
        if name == "typing.cast" and len(node.args) == 2:
            return self.annotation_type(node.args[0], file) or False
        if name == "django.contrib.auth.get_user_model":
            info = self.model.class_info(self.model.django.user_model) if self.model.django.user_model else None
            return self.class_type(info) if info is not None else False
        if name in OR_404:
            row = self._row_of(self._argument(node, 0, file, function))
            if row is None:
                return False
            row = row.replace(source="call", optional=False)
            if name.endswith("get_list_or_404"):
                return builtin("list", (row,), source="call")
            return coroutine(row) if name.endswith("aget_object_or_404") else row
        if name in ("copy.copy", "copy.deepcopy"):
            return called(self._argument(node, 0, file, function)) or False
        if name == "collections.defaultdict":
            made = self._argument(node, 0, file, function)
            value = self.instantiate(made, "call") if made is not None and made.kind == "class" else None
            return TypeInfo("instance", name, (None, value), source="call")
        return False if name in DEPENDS_ON_ARGUMENTS else None

    @staticmethod
    def _row_of(found):
        """Model instance behind the first argument of get_object_or_404: a model, a manager or a queryset."""
        if found is None:
            return None
        if found.kind == "class":
            return TypeInfo("instance", found.name, definition=found.definition)
        return found.params[-1] if found.kind in ("queryset", "manager") and found.params else None

    def _builtin_call(self, node, name, file, function):
        def argument(index):
            return self._argument(node, index, file, function)

        first = argument(0) if node.args else None
        if name in CONVERSIONS:
            return builtin(name, source="call")
        if name in CONTAINER_CALLS:
            return TypeInfo("instance", CONTAINER_CALLS[name], (self.element_type(first),), source="call")
        if name == "tuple":
            element = self.element_type(first)
            return builtin("tuple", (element, Ellipsis) if element is not None else (), source="call")
        if name == "dict":
            copied = first is not None and not node.keywords and first.name in MAPPINGS and len(first.params) == 2
            return builtin("dict", first.params if copied else (None, None), source="call")
        if name in ("enumerate", "zip", "reversed", "filter", "iter", "map"):
            return TypeInfo("instance", "collections.abc.Iterator", (self._iterated(node, name, argument, file, function),), source="call")
        if name == "next":
            found = self.element_type(first)
            if len(node.args) > 1:
                found = merge([found, argument(1)])
            return called(found) or False
        if name in ("min", "max"):
            return called(self._extreme(node, first, argument, file, function)) or False
        if name in ("abs", "round"):
            return self._rounded(node, name, first) or False
        if name == "sum":
            element = self.element_type(first)
            whole = element is not None and element.name in ("builtins.int", "builtins.bool") and len(node.args) == 1
            return builtin("int", source="call") if whole else False
        if name == "open":
            return self._opened(node)
        if name == "type":
            known = len(node.args) == 1 and first is not None and first.kind in ("instance", "queryset", "manager") and not first.optional
            return TypeInfo("class", first.name, source="call", definition=first.definition) if known else False
        return False if name in NEVER_KNOWN else None

    def _iterated(self, node, name, argument, file, function):
        """Type of one element of enumerate(), zip(), reversed(), filter(), iter(), map()."""
        if any(isinstance(item, ast.Starred) for item in node.args) or not node.args:
            return None
        if name == "map":
            mapper = argument(0)
            if mapper is None:
                return None
            if mapper.kind == "class":
                return self.instantiate(mapper, "call")
            return self._function_result(mapper, None, file, function) if mapper.kind == "function" else None
        elements = [self.element_type(argument(index)) for index in range(len(node.args))]
        if name == "enumerate":
            return builtin("tuple", (builtin("int"), elements[0]))
        if name == "zip":
            return builtin("tuple", elements)
        if name == "filter":
            return elements[1] if len(elements) > 1 else None
        return elements[0]

    def _extreme(self, node, first, argument, file, function):
        if len(node.args) > 1:
            return merge([argument(index) for index in range(len(node.args))])
        default = keyword_value(node, "default")
        found = self.element_type(first)
        return merge([found, self.type_of(default, file, function)]) if default is not None else found

    @staticmethod
    def _rounded(node, name, first):
        if first is None or first.kind != "instance" or first.name not in NUMBERS + ("decimal.Decimal",):
            return None
        digits = node.args[1] if len(node.args) > 1 else keyword_value(node, "ndigits")
        if name == "abs":
            return builtin("float", source="call") if first.name == "builtins.complex" else called(first)
        return called(first) if digits is not None else builtin("int", source="call")

    @staticmethod
    def _opened(node):
        mode = node.args[1] if len(node.args) > 1 else keyword_value(node, "mode")
        text = constant_value(mode) if mode is not None else "r"
        if not isinstance(text, str) or any(keyword.arg == "buffering" for keyword in node.keywords):
            return False
        if "b" not in text:
            return TypeInfo("instance", "io.TextIOWrapper", source="call")
        kind = "BufferedRandom" if "+" in text else "BufferedReader" if "r" in text else "BufferedWriter"
        return TypeInfo("instance", "io." + kind, source="call")

    # ---------- constructors and super ----------
    def _construct(self, target, node, file, function):
        """Class(...): an instance, unless the class makes something else."""
        name = target.name
        if name in library.FACTORY_FUNCTIONS:
            text = library.returns(name)
            return self.from_text(text, None, "call") if text else None
        info = self._class_of(target)
        if name in MAKES_CLASSES:
            return None   # Enum("Color", "RED BLUE"), NamedTuple("P", [...]): a class
        many = keyword_value(node, "many") if node is not None else None
        if many is not None and not (isinstance(many, ast.Constant) and not many.value) and info is not None \
                and self.model.is_subclass(info, "rest_framework.serializers.BaseSerializer"):
            row = self.instance_of(info, "call") if isinstance(many, ast.Constant) else None
            name = "rest_framework.serializers.ListSerializer"
            definition = Definition(kind="class", name=name, external="rest_framework")
            return TypeInfo("instance", name, (row,), source="call", definition=definition) if row is not None else None
        if info is None:
            params = ()
            if name in MAPPINGS:
                params = (None, None)
            elif name in SEQUENCES:
                params = (self.element_type(self._argument(node, 0, file, function)),)
            return self.instantiate(target, "call", params)
        if self.model.is_subclass(info, "factory.Factory"):   # OrderFactory() gives an Order
            return self._made_by_factory(info, "create")
        owner, _member = info.find("__new__")
        if owner is not None and not isinstance(owner, ExternalClass):
            return None   # __new__ of the project may return anything
        metaclass = next((item.metaclass for item in info.mro if not isinstance(item, ExternalClass) and item.metaclass), None)
        meta = self.model.class_info(metaclass) if metaclass is not None else None
        if meta is not None and "__call__" in meta.methods:
            return None
        return self.instance_of(info, "call")

    def _made_by_factory(self, info, name):
        """Object of Meta.model that a factory_boy factory makes; a list for a batch."""
        if name not in ("create", "build", "create_batch", "build_batch"):
            return None
        made = None
        for item in info.mro:
            meta = self.model.class_by_name(item.file, item.qualname + ".Meta") if not isinstance(item, ExternalClass) else None
            attribute = meta.own_attributes.get("model") if meta is not None else None
            if attribute is not None:
                named = constant_value(attribute.value)
                target = self.model.django.model_by_label(named) if isinstance(named, str) else self.type_of(attribute.value, item.file)
                target = self.class_type(target.cls) if hasattr(target, "cls") else target
                made = self.instantiate(target, "call") if target is not None and target.kind == "class" else None
                break
        if made is None or any(method in info.methods for method in ("_create", "_build", "create", "build")):
            return None   # these methods of the project may return something else
        return builtin("list", (made,), source="call") if name.endswith("_batch") else made

    def _method_around(self, node, file):
        """The method whose body holds the node, through nested functions."""
        method = self.model.enclosing_function(node, file)
        while method is not None and method.cls is None:
            method = method.outer
        return method

    def _super_call(self, node, file):
        """super().method(...): the member of the next class of the mro."""
        method, name = self._method_around(node, file), node.func.attr
        if method is None:
            return None
        receiver = self.class_type(method.cls) if method.is_classmethod else self.instance_of(method.cls, "annotation")
        for item in method.cls.mro[1:]:
            if not isinstance(item, ExternalClass):
                if name in item.own_methods:
                    alone = self._super_owners(method.cls, name) == [item]
                    return self._call_result(item.own_methods[name], receiver) if alone else None
                continue
            if not item.known:
                return None
            if name in item.members:
                if receiver.kind in ("queryset", "manager"):
                    if name == "get_queryset":
                        return TypeInfo("queryset", QUERYSET, receiver.params, source="call")
                    plain = QUERYSET if receiver.kind == "queryset" else MANAGER
                    return self.queryset_call(receiver.replace(name=plain, definition=None), name, node, file, None)
                text = library.returns("{}.{}".format(item.name, name))
                return self.from_text(text, receiver, "call") if text else None
        return None

    def _super_owners(self, cls, name):
        """Classes whose member super().name of cls may be: a subclass with several bases may put another class in between. None in
        the list: an unknown class comes first."""
        found = []
        for item in [cls] + self.model.subclasses(cls):
            order = item.mro
            position = next((index for index, other in enumerate(order) if other == cls), len(order))
            for other in order[position + 1:]:
                external = isinstance(other, ExternalClass)
                if external and not other.known or name in (other.members if external else other.own_methods):
                    other = None if external and not other.known else other
                    if other not in found:
                        found.append(other)
                    break
        return found

    # ---------- functions and methods ----------
    def _function_result(self, target, node, file, function):
        definition, receiver = target.definition, target.receiver
        if definition is None:
            return target.params[0] if target.params else None   # Callable[..., X]
        if definition.external:
            if self.is_queryset_function(target):
                return self.queryset_call(receiver, last_part(definition.name), node, file, function)
            text = library.returns(definition.name)
            maker = self._class_of(receiver) if receiver is not None and receiver.kind == "class" else None
            if maker is not None and self.model.is_subclass(maker, "factory.Factory"):
                return self._made_by_factory(maker, last_part(definition.name))
            if text is None:   # get_object() of a view with a known model
                return self.model.django.library_call(receiver, last_part(definition.name)) if receiver is not None else None
            argument = (lambda index: self._argument(node, index, file, function)) if node is not None else None
            found = self.from_text(text, receiver, "call", argument)
            with_default = last_part(definition.name) in ("get", "getenv") and node is not None and len(node.args) > 1
            return self._or_default(found, node, file, function) if with_default else found
        info = self.model.function_info(definition)
        if info is None:
            return None
        cls = self._class_of(receiver) if receiver is not None and receiver.kind != "class" else None
        return self.overridden_result(info, cls, receiver) if cls is not None else self._call_result(info, receiver)

    def _or_default(self, found, node, file, function):
        """mapping.get(key, default) is None only when the default is."""
        default = self._argument(node, 1, file, function)
        return merge([found.replace(optional=False), default]) if found is not None else None

    def method_result(self, receiver, name):
        """Result of receiver.name() whatever the arguments are."""
        member = self.member_type(receiver, name)
        return self._function_result(member, None, None, None) if member is not None and member.kind == "function" else None

    def overridden_result(self, info, cls, receiver):
        """Result of a method on an object that may be of a subclass: the subclasses that replace it must agree."""
        found = self._call_result(info, receiver)
        if found is None or info.node.returns is not None:
            return found
        results = [found]
        for item in self.model.subclasses(cls):
            if info.name in item.own_attributes:
                return None
            own = item.own_methods.get(info.name)
            if own is not None and own != info:
                results.append(self._call_result(own, receiver))
        return merge(results)

    def _call_result(self, info, receiver):
        """What a call of the function gives; a method that returns self gives the receiver."""
        found = self.return_type(info)
        if found is None or found.name != "@":
            return found
        if receiver is None:
            return None
        if found.kind == "class":
            return receiver if receiver.kind == "class" else TypeInfo("class", receiver.name, source="return", definition=receiver.definition)
        made = self.instantiate(receiver, "return") if receiver.kind == "class" else receiver
        return made.replace(source="return", optional=found.optional)

    # ---------- querysets ----------
    def queryset_call(self, receiver, name, call, file, function):
        """Result of a method that Django gives a queryset or a manager; call None: the arguments are not known."""
        row = receiver.params[-1] if receiver.params else None
        model_row = receiver.params[0] if receiver.params else None
        if name in SAME_QUERYSET:
            return self._as_queryset(receiver)
        if name in ("values", "values_list"):
            kept = self._as_queryset(receiver)
            if kept is None:
                return None
            shaped = call is None or keyword_value(call, "flat") is not None or keyword_value(call, "named") is not None
            if name == "values":
                new_row = builtin("dict", (builtin("str"), None), source="call")
            else:
                new_row = None if shaped else builtin("tuple", source="call")
            return kept.replace(params=(model_row, new_row))
        if name in ROW or name in OPTIONAL_ROW:
            made = model_row if name == "create" else row
            return made.replace(source="call", optional=name in OPTIONAL_ROW) if made is not None else None
        if name in ROW_AND_FLAG:
            return builtin("tuple", (model_row, builtin("bool")), source="call")
        if name == "bulk_create":
            return builtin("list", (model_row,), source="call")
        if name == "in_bulk":
            return builtin("dict", (None, model_row), source="call")
        if name == "iterator":
            return TypeInfo("instance", "collections.abc.Iterator", (row,), source="call")
        if name in RELATED_CHANGES and receiver.kind == "manager":
            return none_type("call")
        if name in QUERYSET_PLAIN:
            return self.from_text(QUERYSET_PLAIN[name], receiver, "call")
        if name.startswith("a") and (name[1:] in ROW | OPTIONAL_ROW | ROW_AND_FLAG or name[1:] in QUERYSET_PLAIN
                                     or name[1:] in ("bulk_create", "in_bulk")):
            inner = self.queryset_call(receiver, name[1:], call, file, function)
            return coroutine(inner) if inner is not None else None
        return None

    def _as_queryset(self, receiver):
        """The queryset a manager method returns: of the class its get_queryset() makes."""
        if receiver.kind == "queryset":
            return called(receiver)
        info = self._class_of(receiver)
        plain = TypeInfo("queryset", QUERYSET, receiver.params, source="call")
        if info is None:
            return plain if receiver.name == MANAGER or library.class_entry(receiver.name) is not None else None
        owner, member = info.find("get_queryset")
        if owner is None or isinstance(owner, ExternalClass):
            for item in info.mro:   # CustomQuerySet.as_manager(), Manager.from_queryset(CustomQuerySet)
                if not isinstance(item, ExternalClass) and self.model.is_subclass(item, QUERYSET) \
                        and not self.model.is_subclass(item, BASE_MANAGER):
                    return plain.replace(name=item.name, definition=item.definition)
            return plain if not info.unknown_base else None
        result = self.return_type(member) if not isinstance(member, AttributeInfo) else None
        if result is None or result.kind != "queryset":
            return None
        return result.replace(params=receiver.params, source="call")

    # ---------- return types ----------
    def return_type(self, info):
        """TypeInfo a call of the function gives; «@» as a name: the object the method is called on."""
        if info is None:
            return None
        key = ("return",) + info.key
        if key in self._returns:
            return self._returns[key]
        return self.settled(key, self._returns, self._return_type, info)

    def _return_type(self, info):
        manager = None
        for name in info.decorators:
            if name in CONTEXT_MANAGERS:
                manager = CONTEXT_MANAGERS[name]
            elif not self.keeps_result(name, info):
                return None
        node, generator = info.node, False
        if node.returns is not None:
            found, source = self.annotation_type(node.returns, info.file, node), "annotation"
            if found is not None and self._says_self(node.returns):
                found = TypeInfo("instance", "@", optional=found.optional)
            generator = any(isinstance(item, (ast.Yield, ast.YieldFrom)) for item in own_nodes(node))
        else:
            found, source = self._inferred_return(info), "return"
            generator = found is not None and found.name.endswith("Generator")
        if manager is not None:
            return TypeInfo("instance", manager, (self.element_type(found),), source=source)
        if found is None:
            return None
        if info.is_async and not generator:
            return coroutine(found, source) if found.name != "@" else None
        return found.replace(source=source)

    @staticmethod
    def _says_self(annotation):
        text = annotation.value if isinstance(annotation, ast.Constant) else dotted_text(annotation)
        return isinstance(text, str) and last_part(text) == "Self"

    def keeps_result(self, name, info):
        """The decorator does not change what a call gives: known from the documentation, or read from its code."""
        if name is None:
            return False
        if name in library.TRANSPARENT_DECORATORS or name in library.PROPERTY_DECORATORS:
            return True
        decorator = self.model.function_info(self.model.lookup(name)) if "." in name else None
        return decorator is not None and self._passes_through(decorator.node, info.is_async)

    def _passes_through(self, node, is_async, depth=0):
        """def deco(f): def wrapper(*a): ...; return f(*a) - every way through the wrapper gives what the wrapped function gave."""
        inner = [item for item in node.body if isinstance(item, FUNCTION_NODES)]
        if len(inner) != 1 or depth > 1:
            return False
        for item in own_nodes(node):
            if isinstance(item, ast.Return) and item.value is not None:
                value = item.value.args[0] if isinstance(item.value, ast.Call) and item.value.args else item.value
                if dotted_text(value) != inner[0].name:
                    return False
        if any(isinstance(item, FUNCTION_NODES) for item in inner[0].body):   # deco(option)(f)
            return self._passes_through(inner[0], is_async, depth + 1)
        if not self.model.scope(inner[0]).leaves(inner[0].body) or isinstance(inner[0], ast.AsyncFunctionDef) and not is_async:
            return False   # it may end without a return; a call of an async wrapper gives a coroutine
        wrapped = {argument.arg for argument in node.args.args}
        returns = [item.value for item in own_nodes(inner[0]) if isinstance(item, ast.Return)]
        for value in returns:
            if isinstance(value, ast.Await) != isinstance(inner[0], ast.AsyncFunctionDef):
                return False
            value = value.value if isinstance(value, ast.Await) else value
            if not (isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id in wrapped):
                return False
        return bool(returns)

    def _inferred_return(self, info):
        """Type of the return statements when they agree; None when one of them is not known."""
        node = info.node
        returns, yields = [], []
        for item in own_nodes(node):
            if isinstance(item, ast.Return):
                returns.append(item)
            elif isinstance(item, ast.Yield):
                yields.append(item)
            elif isinstance(item, ast.YieldFrom):
                return None
        if yields:
            row = merge([self.type_of(item.value, info.file) if item.value is not None else none_type() for item in yields])
            return TypeInfo("instance", "collections.abc.AsyncGenerator" if info.is_async else "collections.abc.Generator", (row,))
        ends_open = not self.model.scope(node).leaves(node.body)
        if info.is_abstract or not returns and (not ends_open or self._is_stub(node)):
            return None   # a subclass gives the real answer
        own = info.parameters[0].name if info.cls is not None and info.parameters and not info.is_static else None
        found = [none_type()] if ends_open else []
        for item in returns:
            kind = none_type()
            if item.value is not None:
                kind = self._own_result(item.value, own, info) or self.type_of(item.value, info.file)
            if kind is None:
                return None
            found.append(kind)
        return merge(found)

    @staticmethod
    def _is_stub(node):
        return all(isinstance(item, (ast.Pass, ast.Raise)) or isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant)
                   for item in node.body)

    def _own_result(self, value, own, info):
        """return self; return cls(...); return self.__class__(...): «@», the class of the receiver."""
        if own is None or own in self.model.scope(info.node).bindings:
            return None
        if isinstance(value, ast.Name) and value.id == own:
            return TypeInfo("class" if info.is_classmethod else "instance", "@")
        makes_own = isinstance(value, ast.Call) and dotted_text(value.func) == (own if info.is_classmethod else own + ".__class__")
        if not makes_own or info.cls.find("__new__")[0] is not None and not isinstance(info.cls.find("__new__")[0], ExternalClass):
            return None
        return TypeInfo("instance", "@")

    # ---------- the functions a call runs ----------
    def resolve_call(self, call, file, function=None):
        if is_super_call(call.func):
            return self._super_target(call, file)
        target = self.type_of(call.func, file, function)
        if target is not None and target.kind == "class":
            info = self._class_of(target)
            owner, member = info.find("__init__") if info is not None else (None, None)
            project = owner is not None and not isinstance(owner, (ExternalClass, AttributeInfo))
            return [member] if project and not isinstance(member, AttributeInfo) else []
        if target is not None and target.kind == "instance":
            target = self.member_type(target, "__call__")
        if target is None or target.kind != "function" or target.definition is None or target.definition.external:
            return []
        info = self.model.function_info(target.definition)
        if info is None:
            return []
        found, receiver = [info], target.receiver
        cls = self._class_of(receiver) if receiver is not None and receiver.kind != "class" else None
        for _item, own in self.model.methods_of(self.model.subclasses(cls), info.name) if cls is not None else ():
            if own not in found:
                found.append(own)
        return found

    def _super_target(self, call, file):
        method, name = self._method_around(call, file), call.func.attr
        owners = self._super_owners(method.cls, name) if method is not None else [None]
        return [item.own_methods[name] for item in owners if not isinstance(item, ExternalClass)] if None not in owners else []

    def callee_unknown(self, call, file):
        """Nothing is known about what the call runs: neither a project function nor a library one."""
        return self.type_of(call.func, file) is None
