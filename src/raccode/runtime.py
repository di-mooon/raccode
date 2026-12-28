"""What the program that starts the checks may tell them, and what identifies this version of the checks. Imports nothing heavy: that program asks it too.

Without these variables the checks work for a person: the settings are those of the project, exceptions are comments in the code. A file is JSON; a name that
does not begin with / is looked for from the root of the repository."""
import contextlib
import functools
import hashlib
import json
import os
import re
import sys
from pathlib import Path

PACKAGE_FOLDER = os.path.dirname(os.path.abspath(__file__))
SETTINGS_FILE_VARIABLE = "RACCODE_SETTINGS"        # an object: settings of this machine, stronger than those of the project
DEFAULTS_FILE_VARIABLE = "RACCODE_DEFAULTS"        # an object: settings that hold where the project says nothing
DECISIONS_FILE_VARIABLE = "RACCODE_DECISIONS"      # an object: which codes the project turned off, made CHECK or turned on
PROJECT_RULES_VARIABLE = "RACCODE_PROJECT_RULES"   # a list: rules of this project only (standards/project_rules.py)
FALSE_FINDINGS_VARIABLE = "RACCODE_FALSE_FINDINGS"   # a list: findings somebody called wrong (false_findings.py)
# "base": what turns findings off is read from the base commit, not from the files on the disk, and an allow comment on a new line does not count.
# For a review that the author of the change must not be able to quiet, in CI too
EXCEPTIONS_VARIABLE = "RACCODE_EXCEPTIONS"
FROM_THE_BASE = "base"
MARK_COMMAND_VARIABLE = "RACCODE_MARK_COMMAND"     # what to run for a wrong finding, with {code} and {place}
COMMAND_VARIABLE = "RACCODE_COMMAND"               # how the reader of the report starts the checks
# A project without a virtualenv has its Django, ruff and flake8 in the Python of the program that starts the checks, not in the
# environment of this package (the command raccode installed by uv tool or pipx).
PYTHON_VARIABLE = "RACCODE_PYTHON"
OPS_VARIABLE = "RACCODE_OPS"   # "on": the rules of data/ops-rules.json belong to the report too
PASSED_FILES = {SETTINGS_FILE_VARIABLE: dict, DEFAULTS_FILE_VARIABLE: dict, DECISIONS_FILE_VARIABLE: dict, PROJECT_RULES_VARIABLE: list, FALSE_FINDINGS_VARIABLE: list}
KINDS_OF_JSON = {dict: "an object {...}", list: "a list [...]"}
NOT_CHECKED_EXIT_CODE = 4   # nothing was checked: the package cannot start or is too old, git failed
OWN_FILES = ("*.py", "*.json", "*.txt")   # the code and its tables
OWN_IMPORT = re.compile(r"^[ \t]*from raccode((?:\.\w+)*) import (\([^)]*\)|[^#\n]*)", re.MULTILINE)
OWN_TABLE = re.compile(r'PACKAGE_FOLDER, "data", "([\w.-]+)"')
RULE_TEXTS = ("review-rules-catalog.json", "ops-rules.json")


# A partial clone (--filter=blob:none) would fetch each missing object from the server, one after another: the review waits for minutes and may
# ask for a password. A git older than GIT_NO_LAZY_FETCH knows the second one: no protocol is allowed. The checks never need the network of git.
NO_DOWNLOADS = {"GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": "none"}
values_of_the_person = {}
PARTIAL_CLONE = r"^(remote\..*\.promisor|extensions\.partialclone)$"   # git config --get-regexp


def stay_offline():
    """For the start of a command, not for an import: the program that imports the package may fetch."""
    if any(os.environ.get(name) != value for name, value in NO_DOWNLOADS.items()):
        values_of_the_person.update({name: os.environ.get(name) for name in NO_DOWNLOADS})
    os.environ.update(NO_DOWNLOADS)


def environment_for_one_fetch():
    """The variables as they were before stay_offline(). git and ssh ask nobody for a password or a new host: an empty GIT_ASKPASS switches off the
    programs that open a window. In CI they answer without a question, so there they stay."""
    environment = dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never", SSH_ASKPASS_REQUIRE="never")
    if not os.environ.get("CI"):
        environment["GIT_ASKPASS"] = ""
    for name, value in values_of_the_person.items():
        environment.pop(name, None)
        if value is not None:
            environment[name] = value
    return environment


@contextlib.contextmanager
def offline():
    """The same for a command that another program may run in its own process: it may fetch again afterwards."""
    before = {name: os.environ.get(name) for name in NO_DOWNLOADS}
    stay_offline()
    try:
        yield
    finally:
        for name, value in before.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


@functools.lru_cache(maxsize=16)
def json_of(path, _stamp):
    """(value, "") or (None, what is wrong) of a JSON file as it was at this time and of this size."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig")), ""
    except (ValueError, OSError) as error:
        return None, str(error)


def passed_file(variable):
    """(what the JSON file named by the variable says, what is wrong with it); an empty value without the variable or with a broken file."""
    kind, path = PASSED_FILES[variable], os.path.expanduser(os.environ.get(variable, "").strip())
    if not path:
        return kind(), ""
    try:
        state = os.stat(path)
    except OSError as error:
        return kind(), "{} of {}: {}".format(path, variable, error.strerror)
    value, problem = json_of(os.path.abspath(path), (state.st_mtime_ns, state.st_size))
    # what the report calls the place of the decisions stands in the file ("source"); the path is often a temporary one and tells the reader nothing
    place = "the file with the decisions ({})".format(variable) if variable == DECISIONS_FILE_VARIABLE else "{} of {}".format(path, variable)
    if problem:
        return kind(), "{} is not valid JSON: {}".format(place, problem)
    return (value, "") if isinstance(value, kind) else (kind(), "{}: expected {}".format(place, KINDS_OF_JSON[kind]))


def problems_of_passed_files():
    """One text for each file that was named and cannot be used: what it turns off or adds is missing in the report."""
    texts = ["not applied, {}".format(problem) for _value, problem in map(passed_file, PASSED_FILES) if problem]
    named = os.environ.get(EXCEPTIONS_VARIABLE, "").strip()
    return texts if named in ("", FROM_THE_BASE) else [*texts, '{}={} is not known, only "{}" is: exceptions are read from the disk'.format(EXCEPTIONS_VARIABLE, named, FROM_THE_BASE)]


def are_exceptions_of_the_base():
    return os.environ.get(EXCEPTIONS_VARIABLE, "").strip() == FROM_THE_BASE


def ops_areas():
    """Do the rules of data/ops-rules.json belong to the report? Everything that depends on it asks here."""
    return os.environ.get(OPS_VARIABLE, "").strip() == "on"


def passed_python():
    return os.environ.get(PYTHON_VARIABLE) or sys.executable


def checks_command():
    """How the reader of the report calls these checks."""
    return os.environ.get(COMMAND_VARIABLE, "").strip() or "raccode"


def command_for_a_mark(rule, place):
    """What to run for a wrong finding, "" when the program that starts the checks has no such command."""
    return os.environ.get(MARK_COMMAND_VARIABLE, "").strip().replace("{code}", rule).replace("{place}", place)


@functools.lru_cache(maxsize=None)
def source_hash(*modules):
    """Hash of the code and the tables of this package: what was saved by another version of the checks is never
    read, even when nobody raised a version number. With modules ("index", "clones.python"): only of what their results
    are made of, so a cache of them outlives a change of a rule."""
    digest = hashlib.sha1()
    try:
        for own_file in sorted(files_of_modules(modules) if modules else
                               (path for mask in OWN_FILES for path in Path(PACKAGE_FOLDER).rglob(mask))):
            digest.update(own_file.relative_to(PACKAGE_FOLDER).as_posix().encode() + own_file.read_bytes())
    except OSError:
        return ""
    if not modules and ops_areas():   # other findings: results kept without these rules are not for this report
        digest.update(OPS_VARIABLE.encode())
    return digest.hexdigest()


def files_of_modules(modules):
    """The files of the modules, of every module of this package they import, also inside a function, and the tables these
    read. Not the rules catalog: it holds texts of the report and changes with every rule."""
    found, waiting = set(), [module.replace(".", "/") for module in modules]
    while waiting:
        path = Path(PACKAGE_FOLDER, waiting.pop() + ".py")
        if path in found:
            continue
        found.add(path)
        text = path.read_text(encoding="utf-8")
        found.update(Path(PACKAGE_FOLDER, "data", name) for name in OWN_TABLE.findall(text) if name not in RULE_TEXTS)
        for package, names in OWN_IMPORT.findall(text):
            place = package.strip(".").replace(".", "/")
            if Path(PACKAGE_FOLDER, place + ".py").is_file():
                waiting.append(place)
            else:   # from raccode.rules import copies; a name that is no module is in __init__.py
                inner = ["/".join(filter(None, [place, name])) for name in re.findall(r"(\w+)(?: as \w+)?", names)]
                waiting += [name if Path(PACKAGE_FOLDER, name + ".py").is_file() else
                            "/".join(filter(None, [place, "__init__"])) for name in inner]
    return found
