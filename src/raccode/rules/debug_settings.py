"""debug_settings.py - DEBUG_ON: DEBUG = True that a deployed site would never see."""
import functools
import os
import posixpath
import re

from raccode.core import read_text
from raccode.index import parsed_repository_file
from raccode.syntax import ast, called_name, is_literal_text, is_true_constant

BASE_SETTINGS_NAMES = {"base.py", "defaults.py", "__init__.py"}
PRODUCTION_DEBUG_PATTERN = re.compile(
    r"(?m)^\s*DEBUG\s*=\s*(?:False\b|.*\b(?:environ|getenv|env|config)\b)")


@functools.lru_cache(maxsize=None)
def is_base_settings_overridden_in_production(file_path):
    """DEBUG = True in a base settings module (base.py, defaults.py, __init__.py) and a sibling production module
    (prod.py, production_defaults.py, staging.py, live.py) sets DEBUG = False or reads it from the environment, or
    every sibling module sets DEBUG itself: the base value never reaches production. Otherwise it is flagged."""
    folder, name = os.path.split(file_path)
    if name not in BASE_SETTINGS_NAMES or not os.path.isdir(folder or "."):
        return False
    others = [other for other in sorted(os.listdir(folder or ".")) if other.endswith(".py")
              and other not in (name, "__init__.py")]
    if any(re.search(r"(?i)prod|staging|live", other) and PRODUCTION_DEBUG_PATTERN.search(
            read_text(os.path.join(folder, other))) for other in others):
        return True
    # base.py next to docker_compose.py (DEBUG from the environment) and test.py (DEBUG = False) only: every
    # settings module of the folder sets DEBUG itself, the base value is never the one that runs
    return name != "__init__.py" and bool(others) and all(
        re.search(r"(?m)^\s*DEBUG\s*=", read_text(os.path.join(folder, other))) for other in others)


NAMED_SETTINGS_PATTERN = re.compile(r"""DJANGO_SETTINGS_MODULE["']?\s*[,=:\]]\s*=?\s*["']?([\w.]+)""")
DEVELOPMENT_CLASS_PATTERN = re.compile(r"(?i)dev|local|test|debug")
SERVER_FILE_NAMES = ("wsgi.py", "asgi.py")


def is_debug_set_elsewhere(file_path, line_number):
    """DEBUG = True that production does not see: a later statement of the module sets DEBUG again or takes everything of another module
    (from .local import *: what the server puts there wins), wsgi.py and asgi.py name another settings module that sets it, or it
    stands in a class for development that nothing takes as the default."""
    syntax_tree = parsed_repository_file(file_path)
    if syntax_tree is None:
        return False
    around = [node for node in syntax_tree.body if isinstance(node, ast.ClassDef) and node.lineno < line_number <= node.end_lineno]
    if around:
        return bool(DEVELOPMENT_CLASS_PATTERN.search(around[-1].name)) and not is_default_class(around[-1].name, syntax_tree)
    for statement in syntax_tree.body:
        for node in ast.walk(statement) if statement.lineno > line_number and not isinstance(statement, (ast.FunctionDef, ast.ClassDef)) else ():
            if isinstance(node, ast.ImportFrom) and any(alias.name == "*" for alias in node.names) or isinstance(node, ast.Assign) and any(
                    isinstance(target, ast.Name) and target.id == "DEBUG" for target in node.targets) and not is_true_constant(node.value):
                return True
    return is_served_by_other_settings(file_path)


def is_default_class(class_name, syntax_tree):
    """{"default": DevelopmentConfig}, configs.get(name, DevelopmentConfig), or the only class with settings of the module."""
    def is_it(node):
        return isinstance(node, ast.Name) and node.id == class_name
    others = [node for node in syntax_tree.body if isinstance(node, ast.ClassDef) and not DEVELOPMENT_CLASS_PATTERN.search(node.name)]
    return not others or any(
        isinstance(node, ast.Dict) and any(is_literal_text(key) and key.value == "default" and is_it(value) for key, value in zip(node.keys, node.values))
        or isinstance(node, ast.Call) and len(node.args) > 1 and is_it(node.args[-1]) and called_name(node) == "get"
        for node in ast.walk(syntax_tree))


def is_served_by_other_settings(file_path):
    """Every wsgi.py and asgi.py of the project names another settings module, and that module turns DEBUG off or reads it."""
    named = set()
    for folder in (os.path.dirname(file_path), os.path.dirname(os.path.dirname(file_path))):
        for name in SERVER_FILE_NAMES:
            path = posixpath.join(folder, name) if folder else name
            if os.path.isfile(path):
                named.update(NAMED_SETTINGS_PATTERN.findall(read_text(path)))
    own = file_path[:-len(".py")].replace("/", ".")
    others = {name for name in named if own != name and not own.endswith("." + name)}
    if not others or others != named:
        return False
    root = file_path.split(next(iter(others)).split(".")[0] + "/", 1)[0]
    return all(PRODUCTION_DEBUG_PATTERN.search(read_text(root + name.replace(".", "/") + ".py") or "") for name in others)
