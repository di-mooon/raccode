"""Where a file finds what lies beside it: Path(__file__).parent / "data", os.path.join(os.path.dirname(__file__), "..", "scripts").

Two files of one text that begin at __file__ may mean two folders: each runs on the code or the data of its own.
"""
import ast
import posixpath

SAME_PLACE = {"Path", "PurePath", "str", "fspath", "abspath", "realpath", "normpath"}   # calls that give back the path they get
SAME_PLACE_METHODS = {"resolve", "absolute", "as_posix"}
MOST_NAMES = 8   # HERE = Path(__file__).parent; DATA = HERE / "data"; a longer chain is a circle


def place_of(node, path, own, left=MOST_NAMES):
    """The path from the root of the project an expression stands for, None: not known. own: name -> its assignment in the file."""
    if isinstance(node, ast.Name):
        if node.id == "__file__":
            return path
        made = own.get(node.id)
        is_plain = isinstance(made, ast.AnnAssign) or isinstance(made, ast.Assign) and len(made.targets) == 1 and isinstance(made.targets[0], ast.Name)
        return place_of(made.value, path, own, left - 1) if is_plain and made.value is not None and left else None
    if isinstance(node, ast.Attribute):
        return upwards(place_of(node.value, path, own, left), 1) if node.attr == "parent" else None
    if isinstance(node, ast.Subscript):
        steps = node.slice.value if isinstance(node.slice, ast.Constant) else None
        is_parent = isinstance(node.value, ast.Attribute) and node.value.attr == "parents" and isinstance(steps, int) and steps >= 0
        return upwards(place_of(node.value.value, path, own, left), steps + 1) if is_parent else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        return joined_place(place_of(node.left, path, own, left), [node.right])
    if isinstance(node, ast.Call) and not node.keywords:
        return place_of_call(node, path, own, left)
    return None


def place_of_call(node, path, own, left):
    is_method = isinstance(node.func, ast.Attribute)
    name = node.func.attr if is_method else getattr(node.func, "id", "")
    if is_method and (name == "joinpath" or name in SAME_PLACE_METHODS and not node.args):
        return joined_place(place_of(node.func.value, path, own, left), node.args)
    if not node.args or name not in SAME_PLACE and name not in ("dirname", "join"):
        return None
    base = place_of(node.args[0], path, own, left)
    return upwards(base, 1) if name == "dirname" else joined_place(base, node.args[1:])


def upwards(place, steps):
    for _ in range(steps):
        if not place or place.startswith(".."):
            return None   # above the project
        place = posixpath.dirname(place)
    return place


def joined_place(base, parts):
    if base is None or not all(isinstance(part, ast.Constant) and isinstance(part.value, str) for part in parts):
        return None
    joined = posixpath.normpath(posixpath.join(base, *(part.value for part in parts)))
    return "" if joined == "." else joined


def places_in(node, path, own):
    """([place], {name}): the largest expressions of the node that stand for a place, and the names that only they use.
    __file__ alone is the test itself and no place. A name of a function counts where it is used, not where it is made."""
    own = {**own, **local_names(node)}
    places, inside, outside, pending = [], set(), set(), [node]
    while pending:
        part = pending.pop()
        is_made = isinstance(part, ast.Assign) and part is not node and own.get(getattr(part.targets[0], "id", "")) is part
        place = place_of(part.value if is_made else part, path, own) if is_made or isinstance(part, ast.expr) else None
        if place is not None and (is_made or place != path):
            places += [] if is_made else [place]
            inside |= {name.id for name in ast.walk(part) if isinstance(name, ast.Name)}
            continue
        if isinstance(part, ast.Name):
            outside.add(part.id)
        pending.extend(ast.iter_child_nodes(part))
    return places, inside - outside


def local_names(node):
    """{name: its one assignment in the function, None: a parameter or made more than once}."""
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return {}
    found = {argument.arg: None for argument in ast.walk(node) if isinstance(argument, ast.arg)}
    plain = {id(part.targets[0]): part for part in ast.walk(node) if isinstance(part, ast.Assign) and len(part.targets) == 1}
    for name in ast.walk(node):
        if isinstance(name, ast.Name) and isinstance(name.ctx, ast.Store):
            found[name.id] = None if name.id in found else plain.get(id(name))
    return found


def added_to_the_path(tree, path, own):
    """The folders the file adds to sys.path while it is loaded."""
    calls = [node.value for node in tree.body if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)]
    folders = [place_of(call.args[-1], path, own) for call in calls if call.args and ast.unparse(call.func) in ("sys.path.insert", "sys.path.append")]
    return [folder for folder in folders if folder is not None]
