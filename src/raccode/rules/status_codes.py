"""status_codes.py - DUPLICATE_CONSTANT/same-name: a code of an HTTP answer under a name that says the same (NOT_FOUND = 404).

The standard library and the web framework name these codes already: a second constant of the project's own is no better
than the first, so the advice names what the project has.
"""
import functools
import http
import re

from raccode.core import read_text, run_git

WORDS_OF_ANY_CODE = {"HTTP", "STATUS", "CODE"}
FRAMEWORK_IMPORT = re.compile(r"^\s*(?:from|import)\s+(rest_framework|fastapi|starlette)\b", re.MULTILINE)
STATUS_IMPORT = re.compile(r"^\s*from\s+(rest_framework|fastapi|starlette)\s+import\s+(?:\([^)]*|[^(\n]*)\bstatus\b", re.MULTILINE)


def name_of_status(name, value):
    """HTTP_TOO_MANY_REQUESTS = 429 -> TOO_MANY_REQUESTS; None: the name says something of its own (RETRY_CODE = 429)."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    words = [word for word in name.upper().split("_") if word and word not in WORDS_OF_ANY_CODE and word != str(value)]
    named = [member for member, status in http.HTTPStatus.__members__.items() if status == value]
    if not words:
        return named[0] if named and str(value) in name else None
    return next((member for member in named if member.split("_") == words), None)


def files_naming(text):
    return (run_git(["-c", "core.quotepath=off", "grep", "--untracked", "-lwF", "-e", text, "--", "*.py"]) or "").splitlines()


@functools.lru_cache(maxsize=None)
def used_statuses():
    """What most files of the project take the codes from: "http", a framework with a status module, None when no file does."""
    modules = [found.group(1) for path in files_naming("status") for found in (STATUS_IMPORT.search(read_text(path)),) if found]
    standard = len(files_naming("HTTPStatus"))
    if not modules and not standard:
        return None
    return "http" if standard > len(modules) else max(sorted(set(modules)), key=modules.count)


def status_to_use(paths, name, value):
    """The name the project has for the code: "status.HTTP_404_NOT_FOUND (from fastapi import status)"; None: not a code of an answer."""
    member = name_of_status(name, value)
    if member is None:
        return None
    source = used_statuses()
    if source is None:
        source = next((found.group(1) for path in paths for found in (FRAMEWORK_IMPORT.search(read_text(path)),) if found), "http")
    if source == "http":
        return "HTTPStatus.{} (from http import HTTPStatus)".format(member)
    return "status.HTTP_{}_{} (from {} import status)".format(value, member, source)
