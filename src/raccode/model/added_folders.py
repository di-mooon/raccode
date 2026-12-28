"""Folders the project puts on sys.path itself: sys.path.insert(0, str(Path(__file__).parent.parent / "lib")), site.addsitedir("lib"), pythonpath of pytest,
PYTHONPATH in tox.ini. A module there is imported by its short name from any folder."""
import ast
import os
import re

from raccode.model.base import dotted_text

IS_THERE = re.compile(r"\.path\s*(?:\.\s*(?:insert|append|extend)\b|\[|\+?=)|\bpath\.(?:insert|append|extend)\b|\baddsitedir\b")
SAME_PATH_CALLS = {"str", "Path", "PurePath", "abspath", "realpath", "normpath", "fspath", "expanduser"}
SAME_PATH_METHODS = {"resolve", "absolute", "as_posix", "expanduser", "__str__"}
MOST_STEPS, MOST_VALUES = 12, 6
FILE, WORK_FOLDER, PAGES, UP = "f", "c", "s", "^"
OF_SPHINX = re.compile(r"^(?:html_theme|master_doc|root_doc)\s*=|\bsphinx", re.M)
SETTINGS_FILES = ("pytest.ini", "tox.ini", "setup.cfg", "pyproject.toml", ".env")
SETTINGS_LINE = re.compile(r"^[ \t]*(?:pythonpath|python_paths|PYTHONPATH)[ \t]*[=:][ \t]*(\[[^\]]*\]|[^\n]*(?:\n[ \t]+[^\s=\[][^=\n]*(?=\n|$))*)", re.M)
SETTINGS_WORD = re.compile(r"[^\s\"',:;\[\]]+")


def steps_of_added_folders(tree, text):
    """[[start, step, ...]] of the folders a file adds. start: f, the file itself, or c, the folder the program starts in, s, the same in
    a conf.py of Sphinx, which is read in its own folder; a step: a name or ^, one up."""
    if not IS_THERE.search(text):
        return []
    systems, paths, values = {"sys"}, set(), {}
    nodes = list(ast.walk(tree))
    for node in nodes:
        if isinstance(node, ast.Import):
            systems.update(alias.asname for alias in node.names if alias.name == "sys" and alias.asname)
        elif isinstance(node, ast.ImportFrom) and node.module == "sys":
            paths.update(alias.asname or alias.name for alias in node.names if alias.name == "path")
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            values.setdefault(node.targets[0].id, []).append(node.value)
        elif isinstance(node, (ast.For, ast.comprehension)) and isinstance(node.target, ast.Name):
            values.setdefault(node.target.id, []).extend(node.iter.elts if isinstance(node.iter, (ast.Tuple, ast.List)) else [node.iter])
    paths.update("{}.path".format(name) for name in systems)

    def is_path(node):
        return dotted_text(node) in paths

    given = []
    for node in nodes:
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if is_path(node.func.value) and node.func.attr in ("insert", "append", "extend") and node.args:
                given.extend(node.args[-1].elts if isinstance(node.args[-1], (ast.List, ast.Tuple)) else node.args[-1:])
            elif node.func.attr == "addsitedir" and node.args:
                given.append(node.args[0])
        elif isinstance(node, (ast.Assign, ast.AugAssign)):
            target = node.targets[0] if isinstance(node, ast.Assign) else node.target
            if is_path(target.value if isinstance(target, ast.Subscript) else target):
                given.extend(item for part in ast.walk(node.value) if isinstance(part, ast.List) for item in part.elts)
    found = [steps for value in given for steps in _all_steps(value, values, MOST_STEPS)]
    if OF_SPHINX.search(text):
        found = [[PAGES, *steps[1:]] if steps[0] == WORK_FOLDER else steps for steps in found]
    return [list(steps) for steps in dict.fromkeys(map(tuple, found))]


def _all_steps(node, values, left):
    """Every folder the value can be: a name with several values, for root in (HERE, HERE / "lib"), gives several."""
    several = next((name.id for name in ast.walk(node) if isinstance(name, ast.Name) and 1 < len(values.get(name.id, ())) <= MOST_VALUES), None)
    if several is None or left <= 0:
        steps = _steps(node, values, left)
        return [steps] if steps is not None else []
    found = []
    for value in values[several]:   # root = root + "/lib": the others stand for the name in its own value
        others = [other for other in values[several] if other is not value]
        for steps in _all_steps(value, {**values, several: others}, left - 1):
            found.extend(_all_steps(node, {**values, several: [steps]}, left - 1))
    return found


def _steps(node, values, left):
    if isinstance(node, list):   # worked out already
        return node
    if left <= 0:
        return None
    if isinstance(node, ast.Name):
        if node.id == "__file__":
            return [FILE]
        found = values.get(node.id, ())
        return _steps(found[0], values, left - 1) if len(found) == 1 else None
    if isinstance(node, ast.Constant):
        if not isinstance(node.value, str) or node.value.startswith(("/", "~")) or re.match(r"[A-Za-z]:", node.value):
            return None
        return _joined([WORK_FOLDER], node.value)
    if isinstance(node, ast.Attribute):
        above = _steps(node.value, values, left - 1) if node.attr == "parent" else None
        return above + [UP] if above is not None else None
    if isinstance(node, ast.Subscript):
        if isinstance(node.value, ast.Attribute) and node.value.attr == "parents" and isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, int) and 0 <= node.slice.value < MOST_STEPS:
            above = _steps(node.value.value, values, left - 1)
            return above + [UP] * (node.slice.value + 1) if above is not None else None
        return None
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.Add)):
        start = _steps(node.left, values, left - 1)
        return _joined(start, node.right.value) if start is not None and isinstance(node.right, ast.Constant) and isinstance(node.right.value, str) else None
    return _steps_of_call(node, values, left) if isinstance(node, ast.Call) else None


def _steps_of_call(node, values, left):
    name = node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id if isinstance(node.func, ast.Name) else ""
    if name in ("getcwd", "cwd") and not node.args:
        return [WORK_FOLDER]
    if isinstance(node.func, ast.Attribute) and name in SAME_PATH_METHODS and not (node.args and name != "resolve"):
        return _steps(node.func.value, values, left - 1)
    if name == "joinpath" and isinstance(node.func, ast.Attribute):
        first, others = node.func.value, node.args
    elif name in SAME_PATH_CALLS | {"join", "dirname"} and node.args:
        first, others = node.args[0], node.args[1:]
    else:
        return None
    steps = _steps(first, values, left - 1)
    for part in others:
        if steps is None:
            break
        if isinstance(part, ast.Constant) and isinstance(part.value, str):
            steps = _joined(steps, part.value)
        else:   # os.path.join(here, os.pardir)
            steps = steps + [UP] if isinstance(part, ast.Attribute) and part.attr == "pardir" else None
    return steps + [UP] if steps is not None and name == "dirname" else steps


def _joined(steps, text):
    if text.startswith("/") and not steps[1:] and steps[0] == WORK_FOLDER:
        return None
    return steps + [UP if part == ".." else part for part in text.replace("\\", "/").split("/") if part not in ("", ".")]


def folder_of_steps(steps, file):
    """The folder as parts from the root of the repository; None: it lies outside."""
    parts = file.split("/") if steps[0] == FILE else file.split("/")[:-1] if steps[0] == PAGES and file.rpartition("/")[2] == "conf.py" else []
    for step in steps[1:]:
        if step != UP:
            parts = parts + [step]
        elif parts:
            parts = parts[:-1]
        else:
            return None
    return tuple(parts)


def folders_of_settings(root, folders):
    """Folders of pythonpath and PYTHONPATH in the settings of the test tools, each from the folder of its file."""
    found = set()
    for folder in folders:
        for name in SETTINGS_FILES:
            try:
                with open(os.path.join(root, *folder, name), encoding="utf-8", errors="replace") as handle:
                    text = handle.read()
            except OSError:
                continue
            for match in SETTINGS_LINE.finditer(text):
                for word in SETTINGS_WORD.findall(match.group(1)):
                    steps = _joined([WORK_FOLDER], re.sub(r"^\{toxinidir\}/?|^\$\{?PWD\}?/?", "", word))
                    place = folder_of_steps(steps, "") if steps is not None and not word.startswith(("$", "/", "#", "~")) else None
                    if place is not None:
                        found.add(folder + place)
    return found
