"""A report of these checks that was saved in the project, under any name: it quotes the names of the code, and is no use of them, and no file to check.

find_reports()             called once a run, before a file is read
without_reports(command)   the arguments of git grep or git ls-files that leave the reports out"""
import functools
import json
import os
import re

FOUND = "RACCODE_OWN_REPORTS"   # their paths, for the processes this run starts too
FIRST_LINE = re.compile(r"\s*Review checks: \d+ blocking, \d+ to check\b")
BEGINNING = "Review checks: "
BYTES_OF_FIRST_LINE = 200
LISTING = ("grep", "ls-files")


def find_reports(git, scopes):
    """git: gives the output of a git command; scopes: the options of the searches that together read every file. The report this very run writes comes at its end: the file still holds the one before."""
    os.environ.pop(FOUND, None)
    listed = {path for scope in scopes() for path in (git(["grep", *scope, "-l", "-z", "-I", "-F", "-e", BEGINNING]) or "").split("\0") if path}
    found = sorted(path for path in listed if FIRST_LINE.match(beginning_of(path)))
    if found:
        os.environ[FOUND] = json.dumps(found)


def beginning_of(path):
    try:
        with open(path, "rb") as file:
            return file.read(BYTES_OF_FIRST_LINE).decode("utf-8-sig", "replace")
    except OSError:
        return ""


@functools.lru_cache(maxsize=4)
def paths_of_reports(text):
    return tuple(json.loads(text)) if text else ()


def reports():
    return paths_of_reports(os.environ.get(FOUND, ""))


def asked_of_git(command):
    """grep of ["git", "-c", "core.quotepath=off", "grep", ...]"""
    before = ""
    for word in command:
        if word != "git" and not word.startswith("-") and before not in ("-c", "-C"):
            return word
        before = word
    return ""


def without_reports(command):
    """["git", "grep", ..., "--", "*.py"] and the same with ":(exclude,literal)review.txt"."""
    left_out = reports()
    if not left_out or asked_of_git(command) not in LISTING:
        return command
    return [*command, *([] if "--" in command else ["--"]), *(":(exclude,literal)" + path for path in left_out)]
