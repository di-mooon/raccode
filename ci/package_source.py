"""The scripts of ci/ run the checks from the sources of the working copy (src/), not from the version that pip installed:
otherwise something other than the branch is checked."""
import os
import sys
from pathlib import Path

PACKAGE = "raccode"


def source_folder(root):
    return Path(root) / "src"


def package_folder(root):
    return source_folder(root) / PACKAGE


def package_environment(root, environment=None):
    """The environment of a process in which a script finds the package in the sources (python -I does not see it)."""
    environment = dict(os.environ if environment is None else environment)
    environment["PYTHONPATH"] = os.pathsep.join(filter(None, [str(source_folder(root)), environment.get("PYTHONPATH", "")]))
    environment["PYTHONDONTWRITEBYTECODE"] = "1"   # no __pycache__ in the working copy
    return environment


def passed_by_a_program(root):
    """The variables of a program that starts the checks and keeps exceptions out of the code: the base decides, a wrong finding has its command."""
    folder = Path(root) / "ci" / "launch"
    return {"RACCODE_EXCEPTIONS": "base", "RACCODE_DEFAULTS": str(folder / "defaults.json"),
            "RACCODE_COMMAND": "python " + (folder / "review_checks.py").as_posix(),
            "RACCODE_MARK_COMMAND": 'mark-wrong {code} {place} "<why the finding is wrong here>"'}


def use_package_source(root):
    """This process and everything it starts take the package from the sources."""
    sys.path.insert(0, str(source_folder(root)))
    os.environ.update(package_environment(root))
