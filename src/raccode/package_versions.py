"""Which versions of a package the project may run with, by its manifests and lock files.

    lowest_version("Django", "backend/config/settings.py")     (5, 1), or None when nothing near the file says it

The manifests nearest above the file speak: in a repository with several services each has its own. A lock file decides over the ranges beside it."""
import functools
import os
import re

from raccode.core import read_text

VERSION_FILES = re.compile(r"(^|/)(requirements[^/]*\.(txt|in)|requirements/[^/]+\.(txt|in)|pyproject\.toml|setup\.(py|cfg)|Pipfile(\.lock)?|poetry\.lock|uv\.lock)$")
SIDE_FILES = re.compile(r"(?i)(^|[-_.])(docs?|examples?|demo|sphinx|rtd)([-_.]|$)")   # requirements-docs.txt
COMMENT = re.compile(r"(?m)(?:^|(?<=\s))#.*")
SPEC_PART = re.compile(r"([=~><!^]*)\s*(\d+)(?:\.(\d+))?(\.\d+)?(\.\*)?")
RANGE = (r"""(?:\[[^\]\n]*\])?["']?[ \t]*(?:=[ \t]*(?:\{[^}\n]*?version[ \t]*=[ \t]*)?["']|\()?"""
         r"""((?:[ \t]*,?[ \t]*[=~><!^]*[ \t]*\d+(?:\.\d+)*(?:\.\*)?)+(?:[ \t]*\|)?)""")   # Django>=4.2,<6.0; django = "^5.2"


def versions_of(spec):
    """">=4.2,<6.0" -> ((4, 2), (6, 0)): the lowest version and the first one that is not allowed; the same pair twice for an exact version."""
    lowest, below = (0, 0), (99, 0)
    if "|" in spec:   # ^5.2 || ^6.1
        return lowest, below
    for sign, major, minor, patch, star in SPEC_PART.findall(spec):
        version = int(major), int(minor or 0)
        if star and sign in ("==", "=", ""):   # ==6.*
            return version, (version[0], version[1] + 1) if minor else (version[0] + 1, 0)
        if sign in ("==", "===", "="):
            return version, version
        if sign in (">=", ">", "~=", "^", "~", ""):
            lowest = max(lowest, version)
        if sign in ("~", "~=") and (patch or sign == "~" and minor):
            below = min(below, (version[0], version[1] + 1))
        elif sign in ("^", "~=", "~", ""):
            below = min(below, (version[0] + 1, 0))
        elif sign in ("<", "<="):
            below = min(below, version if sign == "<" and not patch else (version[0], version[1] + 1))
    return lowest, below


@functools.lru_cache(maxsize=256)
def _named_in(root, folder, package):
    """[lowest version] the manifests of one folder name for the package: those of the lock files when there are any."""
    written = re.sub(r"[-_.]+", "[-_.]+", package)
    spec = re.compile(r"""(?im)(?:^[ \t"'\[]*|["'])""" + written + RANGE)
    lock = re.compile(r"""(?i)name = "%s"\s+version = "(\d+)\.(\d+)|"%s":\s*\{[^{}]*"version":\s*"==(\d+)\.(\d+)""" % (written, written))
    locked, allowed = [], []
    for place in (folder, os.path.join(folder, "requirements")):
        whole = os.path.join(root, place)
        for name in sorted(os.listdir(whole)) if os.path.isdir(whole) else ():
            path = os.path.join(place, name).replace(os.sep, "/")
            if VERSION_FILES.search(path) and not SIDE_FILES.search(name):
                text = COMMENT.sub("", read_text(path))
                locked += [tuple(int(part) for part in groups if part) for groups in lock.findall(text)]
                allowed += [versions_of(found)[0] for found in spec.findall(text)]
    return tuple(locked or allowed)


def lowest_version(package, file_path):
    """The lowest (major, minor) the manifests nearest above the file allow."""
    folder = os.path.dirname(file_path)
    while True:
        found = _named_in(os.getcwd(), folder, package)
        if found:
            return min(found)
        if not folder:
            return None
        folder = os.path.dirname(folder)
