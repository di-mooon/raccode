"""Code of a PowerShell change that is not needed: a function that is a copy of one the repository has, and a function nothing calls.

check_unneeded_functions(checker, text) looks at the functions whose first line the change wrote. A copy is the same text without
comments and spaces, told only where the file can load a common one. A function nothing calls is one whose name stands nowhere else in the repository, and only where nobody
outside can call it: in a script that is run (not loaded), or in the private folder of a module.
"""
import collections
import functools
import os
import re

from raccode.standards.ps_facts import ScriptFacts, text_of, tracked_files, TEST_PATH
from raccode.standards.ps_syntax import read_script

CHECK = "CHECK"   # review-check: allow DUPLICATE_CONSTANT the same severities as in core.py, this tool also runs alone
LEAST_LINES = 6        # a shorter function is cheaper to repeat than to share
LEAST_WORDS = 20
NAMING_FILE = re.compile(r"(?i)\.(?:ps1|psm1|psd1|ps1xml|py|ya?ml|cmd|bat|sh|xml|xaml|json|j2|cs|md|rb|erb|epp|pp|tf|tfvars|hcl|toml|psrc|pssc|js|ts|go|rs)$")
PRIVATE_FILE = re.compile(r"(?i)(?:^|/)(?:private|internal)/")
WORD = re.compile(r"[\w-]+")
COMMENT = re.compile(r"<#.*?#>|(?m:(?:^|(?<=\s))#[^\n]*$)", re.S)
COMPUTED_CALL = re.compile(   # & "Install-$name": any name may be called
    r"(?i)&\s*\(?\s*[\"'][a-z]+-\w*(?:\$|\{0|[\"']\s*\+)|&\s*\$\(|Get-Command\s+[^\n]*(?:\*|\.Replace\(|\"[^\"\n]*\$)")
NAME_BEGINNING = re.compile(r"[\"']([A-Za-z]+-[A-Za-z]\w*)\$[({\w]")
LOADS_COMMON_CODE = re.compile(   # the script is not on its own: it takes functions from another file already
    r"(?im)^\s*\.\s+[^\n]*(?:\.ps1|\$)|\b(?:Import-Module|using\s+module)\s[^\n]*(?:[\\/$]|\.psm1|\.psd1)|^\s*#(?:Ansible)?Requires\s[^\n]*Ansible\.")
FOREIGN_CODE = re.compile(r"(?i)(?:^|/)(?:\.[^/]+|vendor|vendored|third[_-]?party|external|packages|\w+_modules)/")   # .tool/ folders are written by the tool
CALLED_BY_NAME = {"get-targetresource", "set-targetresource", "test-targetresource", "prompt", "tabexpansion", "tabexpansion2", "psconsolehostreadline"}


def body_text(script, function):
    """The function without comments and spaces, in small letters: PowerShell does not tell letters apart."""
    return " ".join(COMMENT.sub(" ", script.source(function)).split()).lower()


def is_worth_sharing(text, function):
    return function.last_line - function.line + 1 >= LEAST_LINES and len(WORD.findall(text)) >= LEAST_WORDS


@functools.lru_cache(maxsize=4)
def functions_by_text(root):
    """{text of a function: [(file, line)]} of the PowerShell files of the repository, tests aside."""
    found = collections.defaultdict(list)
    for path in tracked_files(root):
        if path.lower().endswith((".ps1", ".psm1")) and not TEST_PATH.search(path):
            script = read_script(text_of(os.path.join(root, path)))
            for function in script.functions:
                text = body_text(script, function)
                if is_worth_sharing(text, function):
                    found[text].append((path, function.line))
    return found


@functools.lru_cache(maxsize=4)
def word_counts(root):
    counts = collections.Counter()
    for path in tracked_files(root):
        if NAMING_FILE.search(path):
            counts.update(WORD.findall(text_of(os.path.join(root, path)).lower()))
    return counts


@functools.lru_cache(maxsize=64)
def computes_names(root, folder):
    """Some script below the folder puts the name of a command together at run time: any function may be meant."""
    return any(COMPUTED_CALL.search(text_of(os.path.join(root, path))) is not None for path in tracked_files(root)
               if path.lower().endswith((".ps1", ".psm1")) and path.startswith(folder))


@functools.lru_cache(maxsize=4)
def name_beginnings(root):
    """The constant beginnings of command names put together in a text, "Send-$($provider)Message" gives "send-"."""
    found = set()
    for path in tracked_files(root):
        if path.lower().endswith((".ps1", ".psm1")):
            found.update(name.lower() for name in NAME_BEGINNING.findall(text_of(os.path.join(root, path))))
    return tuple(sorted(found))


@functools.lru_cache(maxsize=4)
def module_folders(root):
    return frozenset(os.path.dirname(path) for path in tracked_files(root) if path.lower().endswith((".psm1", ".psd1")))


def module_folder(root, folder):
    """The nearest folder above with a .psm1 or .psd1, "" for the whole repository."""
    while folder and folder not in module_folders(root):
        folder = os.path.dirname(folder)
    return folder + "/" if folder else ""


def is_variant(path, other):
    """x/Module/A.psm1 and y/Module/A.psm1: the same file kept for another version of a system, copied as a whole."""
    return path != other and os.path.basename(path).lower() == os.path.basename(other).lower()


def can_share(facts, places):
    """One function can serve both places: they lie in one file, or the file loads common code already. A script that loads
    nothing may be sent to a machine alone, its copy is what makes it work there."""
    if FOREIGN_CODE.search(facts.relative):
        return False
    return any(path == facts.relative for path, _ in places) or PRIVATE_FILE.search(facts.relative) is not None \
        or LOADS_COMMON_CODE.search(facts.text) is not None


def is_method(function):
    return any(parent.kind == "block" and parent.word == "class" for parent in function.parents())


def check_unneeded_functions(checker, text):
    facts = ScriptFacts(checker.file_path, text)
    if not facts.root or facts.is_test or facts.is_sample:
        return
    for function in facts.script.functions:
        if not checker.is_changed(function.line, function.line) or is_method(function):
            continue
        check_copy(checker, facts, function)
        check_uncalled(checker, facts, function)


def check_copy(checker, facts, function):
    text = body_text(facts.script, function)
    if not is_worth_sharing(text, function):
        return
    places = [(path, line) for path, line in functions_by_text(facts.root).get(text, ()) if (path, line) != (facts.relative, function.line)]
    if places and not any(is_variant(facts.relative, path) for path, _ in places) and can_share(facts, places):
        path, line = min(places)
        checker.add(CHECK, function.line, "PS_UNNEEDED_FUNCTION", f"{function.name} is a copy of the function at {path}:{line}", sub_rule="copied-function")


def is_loaded_by_users(facts):
    """A third of the functions or more have no caller: the file is a set of functions for scripts kept elsewhere."""
    counts = word_counts(facts.root)
    alone = [function for function in facts.script.functions if counts[function.name.lower().split(":")[-1]] <= 1]
    return len(alone) > 1 and len(alone) * 3 >= len(facts.script.functions)


def check_uncalled(checker, facts, function):
    name = function.name.lower().split(":")[-1]
    if "-" not in name or name in CALLED_BY_NAME or FOREIGN_CODE.search(facts.relative) or function.word == "configuration":
        return
    if not PRIVATE_FILE.search(facts.relative) and (facts.is_library or is_loaded_by_users(facts)):
        return
    if word_counts(facts.root)[name] <= 1 and not name.startswith(name_beginnings(facts.root)) and not computes_names(facts.root, module_folder(facts.root, os.path.dirname(facts.relative))):
        checker.add(CHECK, function.line, "PS_UNNEEDED_FUNCTION", f"nothing in the repository calls {function.name}", sub_rule="uncalled-function")
