"""Whose signature and text a file keeps: code copied from a library stays as it is there, a name a package gives out belongs to its callers.

    is_copied_code("calibre/7.6/calibre/db/cache.py")            # an unpacked release, a folder pip has filled, a head that says so
    is_given_out("shop/readers/ocr.py", ("normalize",))          # the __init__.py of its package imports the name, or __all__ lists it
"""
import functools
import os
import re

from raccode.core import read_text
from raccode.index import parsed_repository_file
from raccode.outside_callers import tracked_files
from raccode.surely_unused import COPIED_LINES, COPIED_PATTERN
from raccode.syntax import ast

RELEASE_FOLDER = re.compile(r"(?:^|/)(?:[^/]*[-_])?v?\d+(?:\.\d+)+[^/]*/")
SAYS_IT_IS_COPIED = re.compile(r"\b(?:compatible with|backport(?:ed)? (?:of|from)|based on|patched (?:copy|version) of)\b.{0,60}(?:\d+\.\d+|https?://)", re.IGNORECASE)
INSTALLED_BESIDE = re.compile(r"^(.*?)[^/]+\.(?:dist|egg)-info/")
MAXIMUM_PACKAGES = 4   # folders above the file whose __init__.py is read


@functools.lru_cache(maxsize=None)
def filled_by_installer():
    """Folders with a *.dist-info inside: all that stands in them was put there by pip."""
    return frozenset(found.group(1) for found in map(INSTALLED_BESIDE.match, tracked_files(os.getcwd())) if found)


@functools.lru_cache(maxsize=None)
def is_copied_code(path):
    head = "\n".join((read_text(path) or "").split("\n")[:COPIED_LINES])
    return bool(RELEASE_FOLDER.search(path) or COPIED_PATTERN.search(head) or SAYS_IT_IS_COPIED.search(head) or any(folder and path.startswith(folder) for folder in filled_by_installer()))


def listed_names(tree):
    """The texts of __all__."""
    return {item.value for node in tree.body if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "__all__" for target in node.targets)
            and isinstance(node.value, (ast.List, ast.Tuple)) for item in node.value.elts if isinstance(item, ast.Constant)}


def is_given_out(path, names):
    """names: of the function and of its class."""
    names, folder = set(names), os.path.dirname(path)
    own = parsed_repository_file(path)
    if own is not None and names & listed_names(own):
        return True
    for _ in range(MAXIMUM_PACKAGES):
        tree = parsed_repository_file(folder + "/__init__.py") if folder and os.path.isfile(folder + "/__init__.py") else None
        if tree is None:
            return False
        if folder + "/__init__.py" != path and any(isinstance(node, ast.ImportFrom) and any(alias.name in names for alias in node.names) for node in tree.body):
            return True
        folder = os.path.dirname(folder)
    return False
