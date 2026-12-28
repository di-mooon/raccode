"""Which methods of its classes an object runs. Part of the project model (model/api.py).

runs_method(model, cls, function)   does an object of cls, the class of the method or one below it, come to this very method: True, None (on some ways only, or the way is
                                    not understood), False: every way in the class of the method has another method in its place

The ways begin at the methods the framework calls, to_representation() and those of the fields, and at every method that no other method of the classes names. They go on
over self.total_of(row), super().get_total(row) and Base.get_total(self, row), over any number of helpers. Whoever says "it does not run" is right only when all of them end."""
import ast
import re

from raccode.model.base import dotted_text

PARENT_OR_ROOT = re.compile(r"\b(?:parent|root|serializer)\b")   # self.parent.total_of(row) in a field of the serializer
ASKS_ABOUT_SELF = {"super", "isinstance", "issubclass", "type", "id", "repr", "str", "hasattr"}


def runs_method(model, cls, function):
    if function.cls is None:
        return True
    answer = _ways(model, cls).get(function.key, False)
    if answer is not False:
        return answer
    if function.key not in _ways(model, function.cls):
        return None   # two methods that call each other, and nothing else is seen to call them
    if _is_own(cls, function):   # a helper nobody overrides: a class or a field that is not read may call it
        inside = {item.key for item in _classes(cls)}
        if cls.unknown_base or any(PARENT_OR_ROOT.search(ast.unparse(site.node.func)) and (site.function is None or site.function.cls is None or site.function.cls.key not in inside)
                                   for site in model.calls_named(function.name, False)):
            return None
    return False


def _is_own(cls, method):
    """The name stands for this method in the class: no class below has another one."""
    found = cls.methods.get(method.name)
    return found is not None and found.key == method.key


def _classes(cls):
    return [item for item in cls.mro if hasattr(item, "own_methods")]


def _ways(model, cls):
    """{key of a method: True or None (on some ways only)} of every method an object of the class comes to."""
    kept = model.__dict__.setdefault("_facts", {}).setdefault("methods an object runs", {})
    if cls.key not in kept:
        kept[cls.key] = _read_ways(model, cls)
    return kept[cls.key]


def _read_ways(model, cls):
    methods = [method for item in _classes(cls) for method in item.own_methods.values() if getattr(method, "node", None) is not None and method.cls is not None]
    names = {method.name for method in methods}
    steps = {method.key: list(_steps(model, cls, method, names)) for method in methods}
    called = {target.name for method in methods for target, _is_certain in steps[method.key] if target.name != method.name}
    named = _named_in_attributes(cls)
    found, pending = {}, [(method, True) for method in methods if method.name in named or _is_own(cls, method) and (method.name not in called or _is_of_framework(cls, method.name))]
    while pending:
        method, is_certain = pending.pop()
        if found.get(method.key, False) in (True, is_certain or None):
            continue   # known already, and as surely as now
        found[method.key] = is_certain or None
        pending += [(target, is_certain and always) for target, always in steps.get(method.key, ())]
    return found


def _is_of_framework(cls, name):
    """total = SerializerMethodField(), SerializerMethodField("total_of"), or the method the serializer answers with."""
    return name == "to_representation" or name.startswith("get_") and name[len("get_"):] in cls.attributes or name in {
        part.value for item in cls.attributes.values() if isinstance(item.value, ast.Call) for part in [*item.value.args, *(word.value for word in item.value.keywords)] if isinstance(part, ast.Constant)}


def _named_in_attributes(cls):
    """get_total = total_of, get_sum = Base.total_of in the body of a class: which of the methods of that name it is, is not asked."""
    return {node.id if isinstance(node, ast.Name) else node.attr for item in _classes(cls) for attribute in item.own_attributes.values() if attribute.value is not None and not attribute.in_init
            for node in ast.walk(attribute.value) if isinstance(node, (ast.Name, ast.Attribute))}


def _steps(model, cls, method, names):
    """(method, does it always come there) of what the code of a method names."""
    own = method.node.args.posonlyargs + method.node.args.args
    me = own[0].arg if own and not method.is_static else None
    for node in ast.walk(method.node):
        if isinstance(node, ast.Attribute) and node.attr in names:
            target, is_known = _target(model, cls, method, node, me)
            if target is not None:
                yield target, _always_runs(node, method.node)
            elif not is_known:
                yield from _every_one(cls, node.attr)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in names:   # getattr(self, "total_of"), getattr(super(), "total_of")
            yield from _every_one(cls, node.value)
        elif isinstance(node, ast.Call) and _hands_itself_on(model, method, node, me):
            yield from _every_one(cls)


def _every_one(cls, name=None):
    """The methods of this name, or all, of the class and of those above it: which one runs is not seen."""
    return [(method, False) for item in _classes(cls) for method in item.own_methods.values() if name in (None, method.name)]


def _is_super(node):
    return isinstance(node, ast.Call) and dotted_text(node.func) == "super"


def _hands_itself_on(model, method, call, me):
    """rows_of(self, obj), getattr(self, "get_" + name), getattr(super(), "get_" + name): any method may be called there."""
    given = [*call.args, *(word.value for word in call.keywords)]
    if not any(_is_super(part) or isinstance(part, ast.Name) and part.id == me for part in given):
        return False
    if isinstance(call.func, ast.Name):
        return call.func.id not in ASKS_ABOUT_SELF and not (call.func.id == "getattr" and len(call.args) > 1 and isinstance(call.args[1], ast.Constant))
    return not (isinstance(call.func, ast.Attribute) and _class_named(model, method, call.func.value) is not None)   # Base.get_total(self, row)


def _class_named(model, method, node):
    return model.class_info(model.resolve(node, method.file)) if dotted_text(node) and dotted_text(node).rpartition(".")[2][:1].isupper() else None


def _target(model, cls, method, node, me):
    """(the method an attribute stands for in an object of the class or None, is it known which one)"""
    if node.attr.startswith("__") and not node.attr.endswith("__"):
        return method.cls.own_methods.get(node.attr), True   # self.__rows() is the one of the class that writes it
    if _is_super(node.value):
        order = _classes(cls)
        after = _class_named(model, method, node.value.args[0]) if node.value.args else method.cls
        places = [index for index, item in enumerate(order) if after is not None and item.key == after.key]
        return next((item.own_methods[node.attr] for item in order[places[0] + 1:] if node.attr in item.own_methods), None) if places else None, bool(places)
    other = _class_named(model, method, node.value)
    if other is not None:
        return other.methods.get(node.attr), True
    is_me = isinstance(node.value, ast.Name) and node.value.id == me
    return cls.methods.get(node.attr) if is_me else None, is_me   # above = super(); above.total_of(row)


def _always_runs(call, function):
    """No return stands before the statement, and the statement stands in no branch."""
    for statement in function.body:
        if any(item is call for item in ast.walk(statement)):
            return not isinstance(statement, (ast.If, ast.Try, ast.Match, ast.For, ast.AsyncFor, ast.While)) and not any(
                isinstance(item, (ast.IfExp, ast.BoolOp)) and any(part is call for part in ast.walk(item)) for item in ast.walk(statement))
        if any(isinstance(item, ast.Return) for item in ast.walk(statement)):
            return False
    return False
