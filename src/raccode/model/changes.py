"""Can a list, set or dictionary get other items after it was made? Part of the project model (model/api.py).

Every place that names the container must be one that only reads it. A place this file does not know counts as a change: the
container was given to a function, stored in another object or got a second name."""
import ast
import re

from raccode.model.base import FUNCTION_NODES, ExternalClass, constant_value, dotted_text, is_test_path, place_of

MUTATORS = {"append", "extend", "insert", "add", "update", "setdefault", "remove", "pop", "clear", "discard", "appendleft", "extendleft", "popitem"}
READING_BUILTINS = {"len", "list", "tuple", "set", "frozenset", "dict", "sorted", "enumerate", "zip", "min", "max", "sum", "any", "all", "str", "repr", "print",
                    "isinstance", "bool", "reversed", "range", "map", "filter", "iter", "hash", "type"}
READING_METHODS = {"items", "keys", "values", "get", "index", "count", "copy", "isdisjoint", "issubset", "issuperset", "union", "intersection",
                   "difference", "symmetric_difference", "most_common", "elements"}
TAKING_METHODS = {"join", "filter", "exclude", "get", "in_bulk", "format", "debug", "info", "warning", "error", "execute", "values", "values_list", "only",
                  "defer", "select_related", "prefetch_related", "order_by", "in_", "startswith", "endswith"} | READING_METHODS   # f(rows) that keeps rows as they are
WRITING_METHODS = {"join", "format", "debug", "info", "warning", "error", "execute"}   # they make a text of what they get
ASKING_BUILTINS = {"len", "str", "repr", "print", "isinstance", "bool", "any", "all", "sum", "hash", "type"}   # what they give holds nothing of it
CONTAINERS = (ast.List, ast.Tuple, ast.Set, ast.Dict)


def local_changes(model, place, name, file):
    """A local container of the function (or class body, module) `place`."""
    return bool(uses_of_container(model, place, name, file))


def uses_of_container(model, place, name, file):
    """(node, [nodes around it, nearest first]) of the places in a function that may change a local container."""
    return [(node, parents) for node, parents in _uses(place, name, attributes=False) if not _reads(node, parents, True, model, file)]


def constant_changes(model, definition):
    """A module-level container: in its own file and in every file that names it."""
    name = definition.short_name
    for file in model.passing(model.files_with(name)):
        if model.tree(file) is None:
            continue
        own = file == definition.file
        if own and _declared_global(model.tree(file), name):
            return True
        renamed = model.project.summary(file)["r"].get(name, ())
        for text in (name, *renamed):
            for node, parents in _uses(model.tree(file), text, attributes=not own):
                if own and isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) and not (isinstance(parents[0], ast.Assign) and len(parents[0].targets) > 1):
                    continue   # the assignments are read by value_of()
                if not _reads(node, parents, False, model, file):
                    found = model.resolve(node, file) if not own else definition
                    if found is None or found.name == definition.name:
                        return True
    return False


def attribute_changes(model, family, name):
    """An attribute of the class body: self.items, Shop.items, shop.items anywhere in the project. family: the classes whose objects are
    meant; what a base class of them does with self counts too."""
    whole = {}
    for item in family:
        whole.update((part.key, part) for part in item.mro if not isinstance(part, ExternalClass))
    keys = frozenset(whole)
    kept = model.__dict__.setdefault("_facts", {}).setdefault("attribute changes", {})
    if (keys, name) not in kept:
        kept[keys, name] = _attribute_changes(model, list(whole.values()), name, keys)
    return kept[keys, name]


def replaced(model, info, name):
    """Code gives the attribute or method of the class another value: View.queryset = ..., setattr(View, "queryset", ...), as_view(queryset=...)."""
    family = [part for part in info.mro if not isinstance(part, ExternalClass)]
    keys = {part.key for part in family}
    return any(not is_test_path(file) and _may_be(model, receiver, file, keys) and not _is_form_field(model, receiver, file)
               for receiver, _value, _statement, file in model.stores_of(name, tests=False)) or _set_by_name(model, name, keys) or set_from_outside(model, family, name)


def _is_form_field(model, node, file):
    """self.fields["order"].queryset = ..., also through a local name."""
    values = [node]
    if isinstance(node, ast.Name):
        frames = model.frames(node, file)
        values = [binding.value for binding in model.scope(frames[-1].node).all_bindings(node.id)] if frames else []
    return bool(values) and all(isinstance(value, ast.Subscript) and isinstance(value.value, ast.Attribute) and value.value.attr in ("fields", "base_fields") for value in values)


def _set_on_object(model, name, keys):
    return any(not is_test_path(file) and _may_be(model, receiver, file, keys) for receiver, _value, _statement, file in model.stores_of(name, tests=False))


def _attribute_changes(model, family, name, keys):
    if _set_on_object(model, name, keys):
        return True
    for item in family:
        attribute = item.own_attributes.get(name)
        if attribute is not None and any(function is not None or len(getattr(statement, "targets", ())) > 1 for _value, function, statement in attribute.assignments):
            return True   # set by a method; all = seen = []: two names of one list
        if any(not _reads(node, parents, False, model, item.file) for node, parents in _uses(item.node, name, attributes=False)
               if parents and not isinstance(node.ctx, ast.Store) and model.enclosing_function(node, item.file) is None):
            return True   # items.append(1) in the class body
    if _set_by_name(model, name, keys) or set_from_outside(model, family, name):
        return True
    word = re.compile(r"\." + re.escape(name) + r"\b")
    for file in model.passing(model.files_with(name)):
        if is_test_path(file) or not word.search(model.source(file)) or model.tree(file) is None:
            continue
        for node, parents in _uses(model.tree(file), name, attributes=True):
            if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load) and not _reads(node, parents, False, model, file) \
                    and _may_be(model, node.value, file, keys):
                return True
    return False


def _set_by_name(model, name, keys):
    """setattr(self, key, value), self.__dict__.update(values): a name that is computed counts when the object is one of the family."""
    for site in model.calls_named("setattr", tests=False):
        if len(site.node.args) == 3 and not is_test_path(site.file):
            text = constant_value(site.node.args[1])
            if text == name and _may_be(model, site.node.args[0], site.file, keys) \
                    or not isinstance(text, str) and _is_one_of(model, site.node.args[0], site.file, keys):
                return True
    kept = model.__dict__.setdefault("_facts", {})
    if "changed objects" not in kept:   # they are the same for every name
        kept["changed objects"] = [(node.value, file) for file in model.passing(model.files_with("__dict__")) if not is_test_path(file) and model.tree(file) is not None
                                   for node, parents in _uses(model.tree(file), "__dict__", attributes=True)
                                   if isinstance(node, ast.Attribute) and not _reads(node, parents, False, model, file)]
    return any(_is_one_of(model, receiver, file, keys) for receiver, file in kept["changed objects"])


def set_from_outside(model, family, name):
    """A view class gets the attribute where it is used: View.as_view(items=...), @action(detail=True, pagination_class=...)."""
    keys = {item.key for item in family}
    for site in model.calls_named("as_view", tests=False):
        if {None, name} & {word.arg for word in site.node.keywords} and not is_test_path(site.file) and isinstance(site.node.func, ast.Attribute):
            info = model.class_info(model.resolve(site.node.func.value, site.file)) if dotted_text(site.node.func.value) else None
            if info is None or keys & {part.key for part in info.mro if not isinstance(part, ExternalClass)}:
                return True
    for item in family:
        for method in item.own_methods.values():
            for decorator in method.node.decorator_list:
                if isinstance(decorator, ast.Call) and {None, name} & {word.arg for word in decorator.keywords}:
                    return True
    return False


def _is_one_of(model, receiver, file, keys):
    found = model.type_of(receiver, file)
    info = model.class_info(found.definition) if found is not None and found.definition is not None else None
    return info is not None and info.key in keys


def _may_be(model, receiver, file, keys):
    found = model.type_of(receiver, file)
    info = model.class_info(found.definition) if found is not None and found.definition is not None else None
    return found is None or info is not None and info.key in keys


def _project_method(model, func, file):
    """The method may be one the project writes: loader.get(rows) may fill the list."""
    owner = model.type_of(func.value, file)
    if owner is not None:
        return owner.definition is not None and model.class_info(owner.definition) is not None and owner.kind not in ("queryset", "manager")
    kept = model.__dict__.setdefault("_facts", {})
    if "member names" not in kept:
        kept["member names"] = {name for file in model.files if not is_test_path(file)
                                for data in model.project.summary(file)["c"].values() for name in data[4]}
    return func.attr in kept["member names"]


def _declared_global(tree, name):
    return any(isinstance(node, ast.Global) and name in node.names for node in ast.walk(tree))


def _uses(place, name, attributes):
    """(node, [nodes around it, nearest first]) of name, and of x.name when attributes are asked for."""
    if isinstance(place, ast.Module):   # big, and asked about few of its names
        if not hasattr(place, "places_of_names"):
            place.places_of_names = {}
            for node in ast.walk(place):
                if isinstance(node, (ast.Name, ast.Attribute)):
                    place.places_of_names.setdefault(node.id if isinstance(node, ast.Name) else node.attr, []).append(node)
        return [(node, parents_of(place, node)) for node in place.places_of_names.get(name, ()) if attributes or isinstance(node, ast.Name)]
    if not hasattr(place, "named_nodes"):   # a function is asked about each of its names: read it once
        place.named_nodes = {}
        for node, parents in _named_nodes(place):
            place.named_nodes.setdefault(node.id if isinstance(node, ast.Name) else node.attr, []).append((node, parents))
    return [(node, parents) for node, parents in place.named_nodes.get(name, ()) if attributes or isinstance(node, ast.Name)]


def parents_of(tree, wanted):
    """Nodes around a node, nearest first; also of a node from an earlier parse of the same text."""
    return _around(tree, wanted, lambda node: node is wanted) or _around(tree, wanted, lambda node: hasattr(node, "lineno") and node.lineno == wanted.lineno and place_of(node) == place_of(wanted))


def _around(tree, wanted, is_it):
    place, pending = (wanted.lineno, wanted.col_offset), [(tree, ())]
    while pending:
        node, around = pending.pop()
        if is_it(node):
            return around
        if hasattr(node, "end_lineno") and not (node.end_lineno, node.end_col_offset) > place and (node.lineno, node.col_offset) != place \
                or hasattr(node, "lineno") and (min([node.lineno] + [item.lineno for item in getattr(node, "decorator_list", ())]), 0) > (wanted.lineno, 0):
            continue
        inner = (node,) + around
        pending.extend((child, inner) for child in ast.iter_child_nodes(node))
    return ()


def _named_nodes(place):
    pending = [(place, ())]
    while pending:
        node, parents = pending.pop()
        if isinstance(node, (ast.Name, ast.Attribute)):
            yield node, parents
        inner = (node,) + parents
        pending.extend((child, inner) for child in ast.iter_child_nodes(node))


def _reads(node, parents, local, model, file):
    """The place only reads the container. local: nobody sees a local container after `return rows`."""
    if isinstance(getattr(node, "ctx", None), (ast.Store, ast.Del)):   # a new value is a new binding; good = bad = []: two names of one list
        return not any(isinstance(item, ast.AugAssign) and item.target is node or isinstance(item, ast.Assign) and len(item.targets) > 1 for item in parents[:1])
    inside = False   # the container is an item of another one: [rows], {"rows": rows}
    for position, parent in enumerate(parents):
        if inside and isinstance(parent, (ast.For, ast.AsyncFor, ast.comprehension, ast.Subscript, ast.Attribute, ast.Starred, ast.BinOp)):
            return False   # for item in (first, second): item.append(1)
        if isinstance(parent, (ast.For, ast.AsyncFor)):
            return parent.iter is node
        if isinstance(parent, (ast.comprehension, ast.Compare, ast.UnaryOp, ast.If, ast.While, ast.Assert, ast.BinOp, ast.FormattedValue, ast.Expr)):
            return True
        if isinstance(parent, ast.Subscript):
            return isinstance(parent.ctx, ast.Load)
        if isinstance(parent, ast.Return):   # the end of the function; a function inside gives the container to somebody
            return local and not any(isinstance(item, FUNCTION_NODES) for item in parents[position + 1:-1])
        if isinstance(parent, ast.Yield):   # who gets it may change it before the function goes on
            return False
        if isinstance(parent, ast.Attribute):
            around = parents[position + 1] if position + 1 < len(parents) else None
            return isinstance(around, ast.Call) and around.func is parent and parent.attr in READING_METHODS
        if isinstance(parent, ast.Call):
            if isinstance(parent.func, ast.Attribute):
                return parent.func.attr in (WRITING_METHODS if inside else TAKING_METHODS) and not _project_method(model, parent.func, file)
            named = position > 0 and isinstance(parents[position - 1], ast.keyword)   # dict(rows=rows)
            return dotted_text(parent.func) in (ASKING_BUILTINS if inside or named else READING_BUILTINS)
        if isinstance(parent, ast.Dict) and any(key is None and value is node for key, value in zip(parent.keys, parent.values)):
            return True   # {**rows}
        if isinstance(parent, ast.IfExp) and parent.test is node:
            return True
        if isinstance(parent, ast.Starred):
            return True   # [*rows], f(*rows): the items go on, not the container
        if not isinstance(parent, (ast.BoolOp, ast.IfExp, ast.keyword) + CONTAINERS):
            return False
        inside = inside or isinstance(parent, CONTAINERS)
        node = parent   # rows or [], {"rows": rows}: what is done with the outer value
    return False
