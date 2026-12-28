"""The checked project as its tests see it: the Python they run in, the folder pytest starts in, which test files stand near a file of the code."""
import fnmatch
import functools
import hashlib
import json
import os
import re
import subprocess
import tempfile

from raccode.core import (
    active_virtual_environment, is_skipped_path, is_test_file, project_python, read_git, read_number_setting, read_setting, read_text, skipped_path_reason,
    untracked_files,
)
from raccode.graph.engine import NO_WINDOW
from raccode.prepare import take_lock
from raccode.shared import project_model
from raccode.test_runs.report import names_of

PYTEST_SETTINGS = (("pytest.ini", ""), (".pytest.ini", ""), ("pytest.toml", ""), ("pyproject.toml", r"^\[tool\.pytest"), ("tox.ini", r"^\[pytest\]"),
                   ("setup.cfg", r"^\[tool:pytest\]"))
SETTINGS_MODULE = re.compile(r"""DJANGO_SETTINGS_MODULE['"]\s*,\s*['"]([\w.]+)['"]""")
PROBED = ("pytest", "pytest_cov", "coverage", "xdist", "pytest_django", "greenlet", "django")
PROBE = """
import importlib.util, json, sys
def has(name):
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False
print(json.dumps(dict({name: has(name) for name in sys.argv[1:]}, tracer=has("coverage") and has("coverage.tracer"), version=sys.version_info[:2])))
"""
ADDRESSES = re.compile(r"\b(?:FastAPI|APIRouter|Flask|Blueprint|Starlette)\(")
NEAR_STEPS = 2   # imports between a test file and the changed module
USUAL_NAMES = ("test*.py", "*_test.py")
SUBMODULE = "160000 "   # the mode git gives a folder that is another repository


class NotMeasured(Exception):
    """Nothing can be measured; the text says why and what to do."""


class Settings:
    """The table [tool.raccode]; the environment variable is stronger, as with every setting of the package."""

    def __init__(self):
        self.seconds = max(20, read_number_setting("REVIEW_TESTS_TIME_LIMIT", 480))
        self.workers = read_number_setting("REVIEW_TESTS_WORKERS", 0)
        self.megabytes = read_number_setting("REVIEW_TESTS_MEMORY_LIMIT", 0)
        self.is_disposable = read_setting("REVIEW_TESTS_DISPOSABLE", "off").strip().lower() in ("on", "true", "1")
        self.is_network_allowed = read_setting("REVIEW_TESTS_NETWORK", "off").strip().lower() in ("on", "true", "1")


class Project:
    def __init__(self):
        self.root = os.getcwd()
        self.python = project_python()
        self.settings = Settings()
        self.has = self._probe()
        # the runs of one command use a test database again, so it cannot lie in the folder of one run
        self.database_files = tempfile.TemporaryDirectory(prefix="review-tests-databases-", ignore_cleanup_errors=True)

    @functools.cached_property
    def _folder_of_locks(self):
        folder = os.path.abspath(read_git(["rev-parse", "--git-dir"]).strip() or ".git")
        return folder if os.path.isdir(folder) and os.access(folder, os.W_OK) else tempfile.gettempdir()

    @functools.cached_property
    def lane(self):
        """"" for the only run of this command in the folder, another word for each one beside it: their test databases have two names. The lock
        ends with the process, so what a killed one left is dropped by the next. It lies in the folder of git, which is one for every TMPDIR."""
        name = "review-tests-{}-{{}}.lock".format(hashlib.sha256(self.root.encode("utf-8", "replace")).hexdigest()[:12])
        for number in range(1, 100):
            try:
                self._lock = take_lock(os.path.join(self._folder_of_locks, name.format(number)))
            except OSError:   # of another person
                continue
            if self._lock:
                return "" if number == 1 else "{}x".format(number)
        return "{}x".format(os.getpid())

    def _probe(self):
        named = " (the active environment)" if active_virtual_environment() else ""
        where = "{}{}".format(self.python, named)
        try:
            done = subprocess.run([self.python, "-c", PROBE, *PROBED], capture_output=True, timeout=60, stdin=subprocess.DEVNULL, **NO_WINDOW)
            has = json.loads(done.stdout.decode("utf-8", "replace").strip().splitlines()[-1])
        except (OSError, subprocess.TimeoutExpired, ValueError, IndexError) as error:
            raise NotMeasured("the Python of the project does not answer: {}: {}".format(where, error)) from error
        lacking = [name for name, module in (("pytest", "pytest"), ("pytest-cov", "pytest_cov")) if not has[module]]
        if lacking:
            raise NotMeasured("{} not installed in the Python of the project, {}. Install: \"{}\" -m pip install {}. The environment of the project is another "
                              "one: activate it, or keep it in .venv".format(" and ".join(lacking) + (" are" if len(lacking) > 1 else " is"), where,
                                                                            self.python.replace(os.sep, "/"), " ".join(lacking)))
        return has

    @functools.cached_property
    def test_files(self):
        """The Python test files of the project, without conftest.py and __init__.py: pytest reads those itself. A file the project excludes from the
        checks is one of them: nothing is told of it, but its tests run the code."""
        return [path for path in self._like_tests if not is_skipped_path(path) and self._is_taken_by_pytest(path) and self.may_hold_tests(path)]

    @functools.cached_property
    def _like_tests(self):
        listed = {*read_git(["ls-files", "-z"]).split("\0"), *untracked_files().splitlines()}
        return [path for path in sorted(listed) if path.endswith(".py") and os.path.basename(path) not in ("conftest.py", "__init__.py")
                and is_test_file(path) and os.path.isfile(path)]

    def why_no_test_files(self):
        """For a project without test_files: what stands in the way, with the files."""
        reasons, others = {}, []
        for path in self._like_tests:
            skipped = skipped_path_reason(path)
            if skipped:
                reasons.setdefault("not looked at, {}".format(skipped), []).append(path)
            elif not self.may_hold_tests(path):
                others.append(path)
            elif not self._is_taken_by_pytest(path):
                said, names = self._names_of_test_files(self.folder_of(path))
                reasons.setdefault("{} takes only files named {}".format("python_files in " + said if said else "pytest without python_files in its settings",
                                                                          ", ".join(names)), []).append(path)
        unseen = [path for path in read_git(["ls-files", "--others", "--ignored", "--exclude-standard", "-z", "--", "*test*.py"]).split("\0")
                  if path and is_test_file(path) and not is_skipped_path(path) and self.may_hold_tests(path)]
        if unseen:
            reasons["git ignores them (.gitignore)"] = unseen
        modules = [line.partition("\t")[2] for line in read_git(["ls-files", "--stage"]).splitlines() if line.startswith(SUBMODULE)]
        if modules:
            reasons["another repository inside of this one, run the command there"] = modules
        if others and not reasons:
            reasons["no test in them (def test..., class ...Test)"] = others
        return "; ".join("{}: {}".format(reason, names_of(paths)) for reason, paths in reasons.items()) or "git lists no file here that looks like one"

    @functools.cached_property
    def names_lxml(self):
        """The first Python file of the project with this name in it, or "". lxml writes files from C, where the guard of a run sees nothing, and a
        tree may come to the function that writes it from anywhere: a fault is only put in when lxml came with another library."""
        listed = {*read_git(["ls-files", "-z"]).split("\0"), *untracked_files().splitlines()}
        if not any(listed):
            return "a project whose files git does not list"
        return next((path for path in sorted(listed) if path.endswith(".py") and os.path.isfile(path) and "lxml" in read_text(path)), "")

    def _is_taken_by_pytest(self, path):
        """By the names the settings of pytest give, else by the usual ones, those of unittest and Django (test*.py) too."""
        return any(fnmatch.fnmatch("/" + path, "*/" + mask) if "/" in mask else fnmatch.fnmatch(os.path.basename(path), mask)
                   for mask in self._names_of_test_files(self.folder_of(path))[1])

    @functools.lru_cache(maxsize=None)
    def _names_of_test_files(self, folder):   # noqa: B019
        """(the file that says it, "" for none; the masks)"""
        for name, _pattern in PYTEST_SETTINGS:
            path = os.path.join(folder, name).replace(os.sep, "/")
            found = re.search(r"^python_files\s*=\s*(\[[^\]]*\]|.*(?:\n[ \t]+\S.*)*)", read_text(path), re.MULTILINE)
            if found:
                return path, re.findall(r"[\w*?./-]+", found.group(1))
        return "", list(USUAL_NAMES)

    @staticmethod
    def may_hold_tests(path):
        """A helper beside the tests costs a warning of pytest at most; a module without a test is left out."""
        return re.search(r"^\s*(?:async\s+)?def\s+test|^\s*class\s+\w*Test|\bTestCase\b|\bload_tests\b", read_text(path), re.MULTILINE) is not None

    def folder_of(self, path):
        """The folder pytest runs in for this file: the nearest one above with settings of pytest, else with a manage.py, else the root."""
        above, folder = [], os.path.dirname(path)
        while folder:
            above.append(folder)
            folder = os.path.dirname(folder)
        above.append("")
        return next((folder for folder in above if self._has_pytest_settings(folder)),
                    next((folder for folder in above if os.path.isfile(os.path.join(folder, "manage.py"))), ""))

    @functools.lru_cache(maxsize=None)
    def _has_pytest_settings(self, folder):   # noqa: B019 one project for a run
        return any(os.path.isfile(os.path.join(folder, name)) and (not pattern or re.search(pattern, read_text(os.path.join(folder, name)), re.MULTILINE))
                   for name, pattern in PYTEST_SETTINGS)

    def django_settings(self, folder):
        """(is it a Django project, the settings module manage.py names when pytest is not told one)"""
        text = read_text(os.path.join(folder, "manage.py"))
        named = SETTINGS_MODULE.search(text)
        is_django = "DJANGO_SETTINGS_MODULE" in text and self.has["django"]
        is_told = "DJANGO_SETTINGS_MODULE" in os.environ or self.has["pytest_django"] and any(
            re.search(r"DJANGO_SETTINGS_MODULE|--ds\b", read_text(os.path.join(folder, name))) for name in [*dict(PYTEST_SETTINGS), "conftest.py"])
        if self.has["pytest_django"] and is_told:
            return is_django, ""
        return is_django, named.group(1) if is_django and named else ""

    # ---- which tests first ----
    def near(self, code_files, test_files):
        """The test files that stand in the folder of the code or import it, directly or through one module more."""
        folders = [self._own_folder(path, test_files) for path in code_files]
        reached = self.reached_by_import(code_files)
        return [path for path in test_files if path in reached or any(folder and path.startswith(folder + "/") for folder in folders)]

    def is_behind_an_address(self, file):
        """Whether a request to the application may lead to this file: it stands behind the addresses of Django, FastAPI or Flask."""
        return any(os.path.basename(path) == "urls.py" or ADDRESSES.search(read_text(path))
                   for path in self.reached_by_import([file], steps=len(self.importers)) if not is_test_file(path))

    def reached_by_import(self, code_files, steps=NEAR_STEPS):
        """These files and the ones that import them, directly or through one module more."""
        reached, asked = set(code_files), set(code_files)
        for _step in range(steps):
            if not asked:
                break
            asked = {importer for path in asked for importer in self.importers.get(path, ())} - reached
            reached |= asked
        return reached

    @staticmethod
    def _own_folder(path, test_files):
        """The nearest folder above with tests, up to the top package."""
        folder = os.path.dirname(path)
        while folder and os.path.isfile(os.path.join(folder, "__init__.py")):
            if any(test_file.startswith(folder + "/") for test_file in test_files):
                return folder
            folder = os.path.dirname(folder)
        return ""

    @functools.cached_property
    def importers(self):
        """{file: the files that import it}, a package for each name taken out of it."""
        model, found = project_model(), {}
        for path in model.project.files:
            for module, attribute, level, *_ in model.project.summary(path)["t"]:
                target, folder = model.modules.relative(module, level, path) if level else model.modules.find(module, path)
                inner = model.modules.at(tuple(folder) + (attribute,))[0] if attribute and folder is not None else None
                for imported in (target, inner):
                    if imported is not None and imported != path:
                        found.setdefault(imported, set()).add(path)
        return found
