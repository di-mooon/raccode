"""Does an address of the project lead to a view, and which parts of it does the view get?

    is_out_of_reach(info)                  True: every route of this view stands in a file of routes that no other file takes in
    never_given(function, names)           True: the row is found by a parameter with a default that no route of the view fills
    rights_read(view)                      [(text, action)]: the keys of the body a permission class of the view reads, with "create" when it reads them
                                           only for a new object; also in the class the view names for it: view.rights_class"""
import ast
import re

from raccode.model import base
from raccode.row_access import HANDLERS, row_access
from raccode.shared import files_with

# include(f"{app}.urls"), include(app + ".urls"), import_module(...): which files are taken in is known only at run time
BUILT_INCLUDE = re.compile(r"""(?:\}|%s|["']\s*\+\s*|\+\s*["'])\.?urls\b|autodiscover|import_module\(""")
NEW_OBJECT, OLD_OBJECT = re.compile(r"(?i)\bcreate|\bpost\b"), re.compile(r"(?i)update|\bput\b|patch")
NAMED_PART = re.compile(r"\(\?P<(\w+)>|<(?:\w+:)?(\w+)>")


def kept(name, build):
    facts = row_access().model.__dict__.setdefault("_facts", {})
    if name not in facts:
        facts[name] = build()
    return facts[name]


def routes_of(info):
    model = row_access().model
    if not model.django.used:
        return []
    table = kept("routes by view", dict)
    if not table:
        for url in model.django.urls:
            table.setdefault(url.view, []).append(url)
    return table.get(getattr(info, "dotted", info.name), [])


def is_out_of_reach(info):
    routes = routes_of(info)
    return bool(routes) and any(url.full_route is not None for url in row_access().model.django.urls) and all(url.full_route is None and not is_taken_in(url.file) for url in routes)


def is_taken_in(file):
    return kept(("taken in", file), lambda: find_taker(file))


def find_taker(file):
    """Another file that names this file of routes: include("shop.urls"), from .orders import urlpatterns, from shop import urls."""
    parts = file.removesuffix(".py").removesuffix("/__init__").split("/")
    if len(parts) < 2 or kept("built includes", built_includes):
        return True
    parent, own = parts[-2:]
    named = re.compile(r"\b{0}\.{1}\b|from\s+[\w.]*\b{0}\s+import\b[^\n]*\b{1}\b".format(re.escape(parent), re.escape(own)))
    beside = re.compile(r"from\s+\.{0}\b|from\s+\.\s+import\b[^\n]*\b{0}\b".format(re.escape(own)))
    model, folder = row_access().model, "/".join(parts[:-1])
    return any(other != file and not base.is_test_path(other) and (
        named.search(model.source(other)) or other.rsplit("/", 1)[0] == folder and beside.search(model.source(other))) for other in files_with(own, "*.py"))


def built_includes():
    model = row_access().model
    return any(BUILT_INCLUDE.search(model.source(file)) for file in files_with("include", "*.py") if "urls" in file and not base.is_test_path(file))


def never_given(function, names):
    """def get(self, request, book_id, reading_id=None) behind a route without reading_id."""
    owner = function.cls or function
    optional = {item.name for item in function.parameters if item.default is not None} & set(names)
    routes = [url.full_route or url.route for url in routes_of(owner)]
    if function.name.rsplit(".", 1)[-1] not in HANDLERS or not optional or not routes or not all(routes) or any("register" in ast.unparse(url.node.func) for url in routes_of(owner) if isinstance(url.node, ast.Call)):
        return False
    return not optional & {part for route in routes for found in NAMED_PART.findall(route) for part in found if part}


def rights_read(view, own=None):
    """The view is a DjangoView. own: the permission classes of an action that stand in place of those of the view."""
    listed = tuple(view.permissions or () if own is None else own) if view is not None else ()
    return kept(("rights read", view.cls.name, listed), lambda: find_rights_read(view, listed)) if view is not None and view.cls is not None else []


def find_rights_read(view, listed):
    model, found, pending = row_access().model, [], []
    for name in [part for item in listed for part in item.split(" | ")]:
        info = model.class_info(name)
        pending += [info] if info is not None else []
    for info in pending:   # grows on the way: a rights class of the view
        bodies = [item.node for item in info.mro if getattr(item, "node", None) is not None]
        for node in [part for body in bodies for part in ast.walk(body)]:
            if isinstance(node, ast.Attribute) and getattr(node.value, "id", "") == "view" and node.attr in view.cls.attributes:   # view.rights_class.check(...)
                value = view.cls.attributes[node.attr]
                definition = model.resolve(value.value, value.file or view.cls.file) if isinstance(value.value, (ast.Name, ast.Attribute)) else None
                other = model.class_info(definition) if definition is not None else None
                if other is not None and other not in pending:
                    pending.append(other)
        for body in bodies:
            found += keys_in(body, "")
    return found


def keys_in(body, action):
    """[(text, "create" or "")] of the keys this class reads from the body; the branch of an if tells for which action.
    for key, table in (("shop", Shop), ("order", Order)): request.data.get(key) reads all the texts around it, of a table in the class body as well."""
    found, any_key = [], False
    for method in body.body:
        if not isinstance(method, base.FUNCTION_NODES):
            continue
        read = list(branches(method, action))
        by_name = any(isinstance(key, ast.Name) for node, _ in read for key in body_keys(node)) or any(   # may(request.user, name, request.data)
            isinstance(node, ast.Call) and any(isinstance(item, ast.Name) for item in node.args) and any((base.dotted_text(item) or "").endswith("request.data")
                                                                                                      for item in node.args) for node, _ in read)
        any_key = any_key or by_name
        found += [(item.value, word) for node, word in read for item in ([node] if by_name else body_keys(node)) if is_word(item)]
    tables = [node for statement in body.body if isinstance(statement, (ast.Assign, ast.AnnAssign)) for node in ast.walk(statement)] if any_key else []
    return found + [(node.value, action) for node in tables if is_word(node)]


def is_word(node):
    return isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.isidentifier()


def body_keys(node):
    """[key] of request.data.get("shop"), request.data["shop"], "shop" in request.data, may_post(request, Shop, "shop")."""
    if isinstance(node, ast.Call) and any((base.dotted_text(item) or "") in ("request", "self.request") for item in node.args):
        return [item for item in node.args if is_word(item)]
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("get", "getlist", "pop") and node.args:
        source, key = node.func.value, node.args[0]
    elif isinstance(node, ast.Subscript):
        source, key = node.value, node.slice
    elif isinstance(node, ast.Compare) and isinstance(node.ops[0], (ast.In, ast.NotIn)):
        source, key = node.comparators[0], node.left
    else:
        return []
    return [key] if (base.dotted_text(source) or "").rsplit(".", 1)[-1] in ("data", "POST", "query_params", "GET", "kwargs") else []


def branches(node, action):
    """(node, action) of everything below the node."""
    yield node, action
    if isinstance(node, ast.If):
        text = ast.unparse(node.test)
        inner = "create" if NEW_OBJECT.search(text) and not OLD_OBJECT.search(text) else action
        parts = [(node.test, action)] + [(item, inner) for item in node.body] + [(item, action) for item in node.orelse]
    else:
        parts = [(item, action) for item in ast.iter_child_nodes(node)]
    for item, word in parts:
        yield from branches(item, word)
