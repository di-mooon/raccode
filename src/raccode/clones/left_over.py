"""A copied method whose name is read, but not for this copy (a module of clones/unused.py): only another class with the same method calls it, on itself."""
import functools
import re

from raccode import outside_callers
from raccode.clones.proven import decorators_of
from raccode.clones.report import CORE
from raccode.syntax import ast

# methods a library calls on the class it is given: that no code here calls them says nothing
HOOK_PATTERN = re.compile(r"(get_(queryset|object|form\w*|context\w*|success_url|template\w*|initial|serializer\w*|permissions|field\w*|url\w*|readonly\w*|inline\w*|list\w*|"
                          r"paginate\w*|absolute_url|ordering|search\w*|prepopulated\w*|actions|prefix|model\w*|slug\w*)|(form|on|do|to|from|perform|process|visit|handle|has|render|"
                          r"save|delete|clean|validate|paginate|filter|compute|before|after|pre|post|setup|teardown|test|run)(_\w+)?|dispatch|default|forward|parse|\w+Event|[A-Z]\w*)$")
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


@functools.lru_cache(maxsize=64)
def parents_of(syntax_tree):
    return {child: node for node in ast.walk(syntax_tree) for child in ast.iter_child_nodes(node)}


def above(node, parents, kinds):
    while node in parents:
        node = parents[node]
        if isinstance(node, kinds):
            return node
    return None


def family(place, hierarchy):
    """The class, those above it and those below it."""
    return {place, *hierarchy.ancestors(*place)} | {other for other in hierarchy.bases if place in hierarchy.ancestors(*other)}


def around_class(place, hierarchy):
    """The family and every other class one below it extends: self is an object of all of them."""
    own = family(place, hierarchy)
    return own | {above_it for below in own if place in hierarchy.ancestors(*below) for above_it in hierarchy.ancestors(*below)}


def is_class_only_made(place):
    """Each use of the name of the class is Shop(...), Shop.of(...), an annotation or a base class: nobody hands the class itself on, and no
    import gives it another name."""
    file_path, name = place
    for path in sorted({use[0] for use in CORE.name_uses(name) if use[0].endswith(".py")}):
        tree = CORE.parsed_repository_file(path)
        if tree is None or any(alias.name == name and alias.asname not in (None, name) for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) for alias in node.names):
            return False
        parents = parents_of(tree)
        for node in CORE.tree_names(tree).references_by_name.get(name, ()):
            user = parents.get(node)
            if not (isinstance(user, ast.Attribute) or isinstance(user, ast.Call) and user.func is node or isinstance(user, (ast.ClassDef, ast.arg, ast.AnnAssign, *FUNCTIONS))
                    or isinstance(user, ast.Call) and getattr(user.func, "id", "") in ("isinstance", "issubclass", "super")) \
                    or isinstance(user, ast.ClassDef) and above(user, parents, FUNCTIONS) is not None:   # a class made in a function is not in the hierarchy
                return False
    return True


def reads_of_method(entry, hierarchy):
    """([(file, node)] of self.name in the classes of its family, how many in other classes), None when a read is of an object nobody can tell."""
    own, others = [], 0
    relatives = around_class((entry.file, entry.owner), hierarchy)
    owners = {(path, name) for path, _line, name in outside_callers.definitions_of(entry.short_name)}
    for path in sorted({use[0] for use in CORE.name_uses(entry.short_name)}):
        if not path.endswith(".py"):
            if CORE.GUIDE_FILE_PATTERN.search(path) and "templates/" not in path:
                continue
            return None
        tree = CORE.parsed_repository_file(path)
        if tree is None or CORE.is_name_in_text(tree, entry.short_name, set()):
            return None
        parents = parents_of(tree)
        for node in CORE.tree_names(tree).references_by_name.get(entry.short_name, ()):
            if isinstance(node, ast.Name):
                user = parents.get(node)
                if isinstance(node.ctx, ast.Load) and (isinstance(user, (*FUNCTIONS, ast.Assign, ast.Dict, ast.List, ast.Tuple))
                                                       or isinstance(above(node, parents, (*FUNCTIONS, ast.Lambda, ast.ClassDef)), ast.ClassDef)):
                    return None   # total_view = property(total) in the body of a class, @total above another method
                continue
            is_on_self = getattr(node.value, "id", "") in ("self", "cls") or isinstance(node.value, ast.Call) and getattr(node.value.func, "id", "") == "super"
            owner = above(node, parents, ast.ClassDef)
            if not is_on_self or owner is None:
                return None
            if (path, owner.name) in relatives:
                own.append((path, node))
            elif isinstance(node.value, ast.Call) or not owners.intersection({(path, owner.name), *hierarchy.ancestors(path, owner.name)}):
                return None   # a mixin: the class it is mixed into has the method
            else:
                others += 1
    return own, others


def is_left_by_its_class(entry, hierarchy):
    """Only other classes call self.total(), each its own one, or nobody calls it; no class above or below this one does. None when that is not so,
    else how sure it is ("base": a class outside of the project is above it and may call it) and what is told."""
    if entry.kind != "method" or "." in entry.owner or HOOK_PATTERN.match(entry.short_name) or decorators_of(entry) or entry.short_name.startswith("__"):
        return None
    reads = reads_of_method(entry, hierarchy)
    if reads is None or reads[0] or not is_class_only_made((entry.file, entry.owner)):
        return None
    class_node = next((item for item in CORE.parsed_repository_file(entry.file).body if isinstance(item, ast.ClassDef) and item.name == entry.owner), None)
    if class_node is None or not entry.short_name.startswith("_") and CORE.is_any_name_asked_of(entry.owner):
        return None
    is_known = CORE.classes_above(entry.file, class_node) is not None
    return ("sure" if is_known else "base", "its class never calls it" if reads[1] else "no code here calls it") if reads[1] or not is_known else None
