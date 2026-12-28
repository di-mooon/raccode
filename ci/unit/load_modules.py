"""Imports the modules of this repository by path for the unit tests of ci/unit/.

An example in a test:
    from load_modules import load, REPO
    check_package = load("ci/check_package.py")         # the module repo_ci_check_package
    review_checks = load("ci/launch/review_checks.py")     # all modules of the checks as one
    model = load("src/raccode/model/api.py")   # a module of the package under its own name
"""
import contextlib
import importlib
import importlib.util
import json
import os
import pkgutil
import re
import sys
import tempfile
import types
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent.parent
TOOLS = REPO / "ci" / "launch"   # in place of the program that starts the checks: their launchers and the settings they read
# The tests take the sources of this clone, not the version that pip installed. PYTHONPATH is for the scripts that a
# test starts as a process of its own.
sys.path.insert(0, str(REPO / "ci"))
import package_source  # noqa: E402
PACKAGE = package_source.PACKAGE
PACKAGE_SCRIPTS = {   # a launcher in ci/launch/ -> the module of the package that it runs
    "ci/launch/script_standard_checks.py": PACKAGE + ".standards.script_standard",
    "ci/launch/project_rules.py": PACKAGE + ".standards.project_rules",
}
PACKAGE_PREFIX = "src/"
REVIEW_CHECKS = "ci/launch/review_checks.py"
package_source.use_package_source(REPO)
PASSED = package_source.passed_by_a_program(REPO)   # the tests run as under a program that starts the checks
ON_ITS_OWN = dict.fromkeys(PASSED, "")   # mock.patch.dict(os.environ, ON_ITS_OWN): as a person starts them
os.environ.update(PASSED)


def ops_rules():
    """The rules of data/ops-rules.json, which belong to the report only when RACCODE_OPS is on."""
    text = (REPO / "src" / PACKAGE / "data" / "ops-rules.json").read_text(encoding="utf-8")
    return [rule for group in json.loads(text)["rules"].values() for rule in group]


@contextlib.contextmanager
def with_ops_areas():
    """With the rules of data/ops-rules.json; also @with_ops_areas(). What the checks remember of the catalogue is forgotten before and after."""
    remembered = [value for value in vars(importlib.import_module(PACKAGE + ".core")).values() if hasattr(value, "cache_clear")]
    with mock.patch.dict(os.environ, RACCODE_OPS="on"):
        for function in remembered:
            function.cache_clear()
        try:
            yield
        finally:
            for function in remembered:
                function.cache_clear()


@contextlib.contextmanager
def passed_file(variable, value):
    """The program that starts the checks passes a JSON file with this value; a text goes into the file as it is. Gives the path."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder, "passed.json")
        path.write_text(value if isinstance(value, str) else json.dumps(value), encoding="utf-8")
        with mock.patch.dict(os.environ, {variable: str(path)}):
            yield str(path)


def module_name(relative_path):
    """The name of the module in sys.modules: repo_<path> (ci/noise_bank.py → repo_ci_noise_bank): two files with one name in
    different folders do not mix."""
    return "repo_" + re.sub(r"\W", "_", Path(relative_path.replace("\\", "/")).with_suffix("").as_posix())


class AllChecks(types.ModuleType):
    """The modules of the checks as one module: a test need not know which of them has a rule. A name replaced here
    (mock.patch.object) is replaced in every module that has it: for the whole code, not for one file."""

    def __init__(self, name, modules):
        super().__init__(name)
        found = {}
        for module in modules:
            for own_name, value in vars(module).items():
                if own_name.startswith("__") or own_name == "main":
                    continue
                if own_name in found and found[own_name] is not value and not isinstance(value, types.ModuleType):
                    raise ImportError("load_modules: {} is in two modules of the checks, the second is {}".format(
                        own_name, module.__name__))
                found.setdefault(own_name, value)
        vars(self).update(found, main=modules[-1].main, modules=tuple(modules))

    def __setattr__(self, name, value):
        super().__setattr__(name, value)
        for module in self.modules:
            if hasattr(module, name):
                setattr(module, name, value)


def check_modules():
    """The modules of the checks: the top modules of the package and rules/, cli last. A test loads other subpackages itself."""
    package = importlib.import_module(PACKAGE)
    rules = importlib.import_module(PACKAGE + ".rules")
    names = ["{}.{}".format(PACKAGE, item.name) for item in pkgutil.iter_modules(package.__path__)
             if not item.ispkg and item.name not in ("__main__", "cli")]
    names += ["{}.{}".format(rules.__name__, item.name) for item in pkgutil.iter_modules(rules.__path__)]
    return [importlib.import_module(name) for name in [*names, PACKAGE + ".cli"]]


def load(relative_path):
    """Load a script from the root of the repository (a path from the root, with /) and return the module.

    A second call returns the same module."""
    sys.dont_write_bytecode = True
    if relative_path in PACKAGE_SCRIPTS:
        return importlib.import_module(PACKAGE_SCRIPTS[relative_path])
    if relative_path.startswith(PACKAGE_PREFIX):
        return importlib.import_module(relative_path[len(PACKAGE_PREFIX):].removesuffix(".py").replace("/", "."))
    name = module_name(relative_path)
    if name in sys.modules:
        return sys.modules[name]
    if relative_path == REVIEW_CHECKS:
        sys.modules[name] = AllChecks(name, check_modules())
        return sys.modules[name]
    path = REPO / relative_path
    if not path.is_file():
        raise FileNotFoundError("load_modules: no file {}".format(path))
    spec = importlib.util.spec_from_file_location(name, str(path))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return module
