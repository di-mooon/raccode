"""The command raccode and python -m raccode: the checks, and what a program that starts them asks for."""
import importlib
import json
import os
import re
import sys

from raccode import __version__
from raccode.runtime import NOT_CHECKED_EXIT_CODE, offline, source_hash

# A launcher that starts this command cannot look at the version first (one more process after every edit)
REQUIRED_VERSION_VARIABLE = "RACCODE_REQUIRED"
TOOLS = {"script-standard": "raccode.standards.script_standard", "project-rules": "raccode.standards.project_rules",
         "clones": "raccode.clones.api", "graph": "raccode.graph.__main__", "tests": "raccode.test_runs.command"}


def version_numbers(version):
    return tuple(int(number) for number in re.findall(r"\d+", version)[:3])


def is_right_version(required):
    """Not older than the program that starts the checks requires and of the same major version; "" requires nothing."""
    own, wanted = version_numbers(__version__), version_numbers(required)
    return not wanted or own >= wanted and own[0] == wanted[0]


def print_catalog():
    """--catalog: the codes as JSON for other programs, each with "security": true or false."""
    from raccode.core import is_security_code, read_rules_catalog
    print(json.dumps({code: dict(entry, security=is_security_code(code)) for code, entry in read_rules_catalog().items()}))
    return 0


def run(arguments):
    """The exit code of one call: a tool by its name, a question about the package, or the checks themselves."""
    if arguments[:1] == ["--version"]:
        print("raccode " + __version__)
        return 0
    if arguments[:1] == ["--source-hash"]:
        importlib.import_module("raccode.cli")   # checks that cannot start have no results to keep
        print(source_hash())
        return 0
    if arguments[:1] == ["--catalog"]:
        return print_catalog()
    if arguments and arguments[0] in TOOLS:
        return importlib.import_module(TOOLS[arguments[0]]).main(arguments[1:])
    from raccode.cli import main as review_main
    return review_main(arguments)


def main(arguments=None):
    if not is_right_version(os.environ.get(REQUIRED_VERSION_VARIABLE, "")):
        return NOT_CHECKED_EXIT_CODE   # the launcher says it in its own words
    try:
        with offline():
            return run(sys.argv[1:] if arguments is None else arguments)
    except BrokenPipeError:   # the output was piped to head: stop quietly
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0


def start():
    """The console command: a missing dependency is one line and «not checked», not a traceback."""
    try:
        return main()
    except ImportError as error:
        print("raccode cannot start: {}".format(error), file=sys.stderr)
        return NOT_CHECKED_EXIT_CODE


if __name__ == "__main__":
    sys.exit(start())
