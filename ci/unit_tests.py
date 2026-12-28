"""Unit tests of the review checks: ci/unit/test_<module>.py (unittest).

Run from the root of the repository:
    python ci/unit_tests.py                  all test files ci/unit/test_*.py
    python ci/unit_tests.py <module> ...     the tests of these modules: check_package, noise_bank.py or a path
    python ci/unit_tests.py --staged         the tests of the modules in git diff --cached (.githooks/pre-commit runs them so)

Module → test file by name: ci/noise_bank.py → ci/unit/test_noise_bank.py; a large module has more parts,
ci/unit/test_<module>__<part>.py. A module of the package (src/) → its test file test_rc_<module>.py, if there
is one, and all test files of review_checks. A changed launcher ci/launch/*.py, a helper ci/unit/*.py (not test_*) or
ci/unit_tests.py itself → all test files. Every test file runs in a process of its own (python -B -m unittest), in an
empty temporary folder, without the GIT_* variables. --staged also takes deleted files (a module is
deleted: its test fails; a helper is deleted: all tests run) and runs the tests of a copy of the index (git
checkout-index into a temporary folder): an unstaged edit of the working copy does not change the result of
pre-commit. Without --staged the tests of a copy of the working files run.
The tests of the `tests` command start pytest in small projects: the Python for them is .venv-tests of the clone or
RACCODE_TEST_PYTHON. The code of the copy is compiled once: otherwise every process that a test starts
compiles it again. Prints the output of the failed test files and the line
"Total: N test files, M tests, K failed."; code 1 if K > 0 or a test file did not start.
"""
import argparse
import compileall
import contextlib
import os
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
UNIT = REPO / "ci" / "unit"
TEST_PYTHON_VARIABLE, TESTS_FOLDER = "RACCODE_TEST_PYTHON", ".venv-tests"
FILE_TIMEOUT_SECONDS = 120
# a test file that runs review_checks.py once per form (1500+ temporary repositories) gets more time, and so do the files
# that need 20-40 s of processor alone: on a busy machine they ran past the common limit without a failed test
SLOW_FILE_TIMEOUT_SECONDS = {"test_review_checks__forms.py": 900, "test_review_checks__noise.py": 400,
                             "test_review_checks__drf.py": 400, "test_review_checks__step.py": 400}
# These run on all processors at once: with fewer than PROCESSORS_OF_THE_LIMITS they need longer
FILES_ON_ALL_PROCESSORS, PROCESSORS_OF_THE_LIMITS = {"test_review_checks__forms.py"}, 8
GIT_TIMEOUT_SECONDS = 60
RAN_PATTERN = re.compile(r"^Ran (\d+) tests? in ", re.MULTILINE)
FAILED_PATTERN = re.compile(r"^FAILED \(([^)]*)\)", re.MULTILINE)
COUNT_PATTERN = re.compile(r"(?<!expected )\b(failures|errors|unexpected successes)=(\d+)")   # not «expected failures=»
ALL_TESTS_PREFIXES = ("ci/launch/",)
PACKAGE_PREFIX = "src/raccode/"
PACKAGE_MODULE_TESTS = {
    "standards/script_standard.py": "script_standard_checks",
    "standards/project_rules.py": "project_rules",
    **{f"standards/ps_{name}.py": "script_standard_checks" for name in ("syntax", "facts", "rules", "calls", "copies", "inner")},
}


def all_test_files(unit=None):
    return sorted((unit or UNIT).glob("test_*.py"))


def test_file_of(name, unit=None):
    """The test file of a module by its name or path: noise_bank, noise_bank.py, ci/noise_bank.py."""
    unit = unit or UNIT
    stem = Path(name.replace("\\", "/")).name
    if stem.endswith(".py"):
        stem = stem[:-3]
    if stem.startswith("test_") and (unit / (stem + ".py")).is_file():
        return unit / (stem + ".py")
    return unit / ("test_" + stem.replace("-", "_") + ".py")


def test_files_of(name, unit=None):
    """All test files of a module: test_<module>.py and the parts of a large module test_<module>__<part>.py (a double _, so
    that the parts of the module files do not take test_files_ports.py). None: [test_<module>.py] (not on the disk)."""
    if name.startswith(PACKAGE_PREFIX):
        return package_test_files(name[len(PACKAGE_PREFIX):], unit)
    main = test_file_of(name, unit)
    parts = sorted(main.parent.glob(main.stem + "__*.py"))
    found = ([main] if main.is_file() else []) + parts
    return found or [main]


def package_test_files(place, unit=None):
    """The test files of a module of the package: model/drf.py → all test_rc_model*.py (modules of one folder call each
    other), data/model_library.txt too, rules/access.py → those of test_rc_access*.py that exist, and all test files of
    review_checks: they run the whole checks. The script standard and the knowledge base have their own."""
    if place in PACKAGE_MODULE_TESTS:
        return test_files_of(PACKAGE_MODULE_TESTS[place], unit)
    words = place.removesuffix(".py").split("/")
    family = words[1].partition("_")[0] if words[0] in ("rules", "data") else words[0]   # data/model_library.txt
    own = [path for path in all_test_files(unit) if re.match("test_rc_{}(_|$)".format(re.escape(family)), path.stem)]
    return own + test_files_of("review_checks", unit)


def needs_all_tests(path):
    """A change of a file that all tests depend on: the start of the checks, the test helpers, this script, the catalog of
    rules (it switches kinds on and off, and tests of many modules take a kind that is off as an example)."""
    if path.startswith(ALL_TESTS_PREFIXES) and path.endswith(".py"):
        return True
    if path in ("ci/unit_tests.py", "ci/package_source.py", PACKAGE_PREFIX + "data/review-rules-catalog.json", PACKAGE_PREFIX + "data/ops-rules.json"):
        return True
    return path.startswith("ci/unit/") and path.endswith(".py") and not Path(path).name.startswith("test_")


def staged_paths():
    completed = subprocess.run(["git", "diff", "--cached", "--name-only", "--diff-filter=ACMRD"], cwd=str(REPO),
                               capture_output=True, text=True, encoding="utf-8", timeout=GIT_TIMEOUT_SECONDS)
    if completed.returncode != 0:
        raise RuntimeError("git diff --cached: " + (completed.stderr.strip() or "code {}".format(completed.returncode)))
    return [line.strip() for line in completed.stdout.splitlines() if line.strip()]


def staged_test_files(paths, unit=None):
    if any(needs_all_tests(path) for path in paths):
        return all_test_files(unit)
    found = []
    for path in paths:
        if not path.endswith(".py") and not path.startswith(PACKAGE_PREFIX + "data/"):
            continue
        for candidate in test_files_of(path, unit):
            if candidate.is_file() and candidate not in found:
                found.append(candidate)
    return sorted(found)


@contextlib.contextmanager
def staged_copy():
    """ci/unit of a copy of the index in a temporary folder (git checkout-index): the tests and modules are those that go
    into the commit. Git takes the index from the environment of the hook (GIT_INDEX_FILE in git commit -a and
    git commit <paths>)."""
    with tempfile.TemporaryDirectory(prefix="unit-staged-") as folder:
        completed = subprocess.run(["git", "checkout-index", "--all", "--prefix=" + Path(folder).as_posix() + "/"],
                                   cwd=str(REPO), capture_output=True, text=True, encoding="utf-8",
                                   timeout=GIT_TIMEOUT_SECONDS)
        if completed.returncode != 0:
            raise RuntimeError("git checkout-index: " + (completed.stderr.strip() or
                                                         "code {}".format(completed.returncode)))
        compile_copy(folder)
        yield Path(folder) / "ci" / "unit"


def working_files():
    """The files of the working copy: those of the index and new ones, without the ignored ones and without new folders
    that start with a dot (one may hold whole copies of the repository)."""
    found = []
    for options in (["--cached"], ["--others", "--exclude-standard", "--", ":(exclude).*"]):
        completed = subprocess.run(["git", "ls-files", "-z", *options], cwd=str(REPO), capture_output=True,
                                   encoding="utf-8", timeout=GIT_TIMEOUT_SECONDS)
        if completed.returncode != 0:
            raise RuntimeError("git ls-files: " + (completed.stderr.strip() or "code {}".format(completed.returncode)))
        found += [name for name in completed.stdout.split("\0") if name]
    return found


@contextlib.contextmanager
def working_copy():
    """ci/unit of a copy of the working files in a temporary folder."""
    with tempfile.TemporaryDirectory(prefix="unit-working-") as folder:
        for name in working_files():
            source, target = REPO / name, Path(folder, name)
            if source.is_file():   # a deleted file is still in the index; a nested repository is a folder
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(str(source), str(target))
        compile_copy(folder)
        yield Path(folder) / "ci" / "unit"


def compile_copy(folder):
    """Bytecode beside the files of the copy. checked-hash: Python compares it with the content of the file, not with the
    time, so a test that rewrites a file gets the new code."""
    compileall.compile_dir(folder, quiet=2, workers=1, invalidation_mode=py_compile.PycInvalidationMode.CHECKED_HASH)


def test_environment():
    """The environment of a test file without GIT_*: git passes GIT_DIR, GIT_INDEX_FILE and GIT_WORK_TREE to a
    hook, and git in the temporary folder of a test would then work with the real repository."""
    environment = {name: value for name, value in os.environ.items()
                   if not name.upper().startswith("GIT_")}
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    environment["PYTHONIOENCODING"] = "utf-8"
    if not environment.get(TEST_PYTHON_VARIABLE):
        found = python_of_the_tests(REPO)
        if found:
            environment[TEST_PYTHON_VARIABLE] = found
    return environment


def python_of_the_tests(root):
    """The Python with which the tests of the `tests` command start small projects (pytest, pytest-cov, pytest-django,
    Django): .venv-tests of this clone, for a worktree also of the main clone. "": there is none, the Python of this run is used."""
    folders = [Path(root)]
    common = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=root, capture_output=True, text=True, check=False)
    if common.returncode == 0:
        folders.append(Path(common.stdout.strip()).parent)
    for folder in folders:
        for place in ("bin/python", "Scripts/python.exe"):
            if (folder / TESTS_FOLDER / place).is_file():
                return str(folder / TESTS_FOLDER / place)   # not resolve(): the link leads to a Python without these packages
    return ""


def time_limit_of(name, processors=None):
    """Seconds a test file may take on a computer with so many processors (by default this one)."""
    limit = SLOW_FILE_TIMEOUT_SECONDS.get(name, FILE_TIMEOUT_SECONDS)
    processors = min(processors or os.cpu_count() or 1, PROCESSORS_OF_THE_LIMITS)
    return limit * PROCESSORS_OF_THE_LIMITS // processors if name in FILES_ON_ALL_PROCESSORS else limit


def run_test_file(path):
    """(tests, failed, output) of one test file; it did not start or hangs: 1 failed."""
    command = [sys.executable, "-B", "-m", "unittest", "discover", "-s", str(path.parent), "-t", str(path.parent),
               "-p", path.name]
    timeout = time_limit_of(path.name)
    try:
        # cwd is an empty temporary folder, not the root of the repository: git without cwd in a test does not find the real one
        with tempfile.TemporaryDirectory(prefix="unit-tests-") as folder:
            completed = subprocess.run(command, cwd=folder, env=test_environment(), capture_output=True, text=True,
                                       encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return 0, 1, "longer than {} s, stopped".format(timeout)
    output = (completed.stdout + completed.stderr).strip()
    ran = RAN_PATTERN.search(output)
    if not ran:
        return 0, 1, output or "code {}, no line Ran".format(completed.returncode)
    failed = 0
    summary = FAILED_PATTERN.search(output)
    if summary:
        failed = sum(int(count) for _, count in COUNT_PATTERN.findall(summary.group(1)))
    if completed.returncode != 0 and failed == 0:
        failed = 1
    if int(ran.group(1)) == 0:
        return 0, 1, output if summary else "there is no test in the file"   # with an error: setUpModule said what is missing
    return int(ran.group(1)), failed, output


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Unit tests of the review checks (ci/unit/).")
    parser.add_argument("modules", nargs="*", help="modules (a name or a path); without them all test files")
    parser.add_argument("--staged", action="store_true", help="the tests of the modules in git diff --cached")
    parser.add_argument("--jobs", type=int, default=min(6, max(2, (os.cpu_count() or 2) // 2)),
                        help="test files at the same time (by default half of the cores, from 2 to 6)")
    arguments = parser.parse_args()
    started = time.monotonic()

    if arguments.staged:
        try:
            paths = staged_paths()
            with staged_copy() as unit:
                files = staged_test_files(paths, unit)
                if not files:
                    print("unit-tests: no unit tests for the changed files")
                    return 0
                return run_files(files, arguments.jobs, started)
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
            print("unit-tests: could not get the changed files: {}".format(error))
            return 1
    if arguments.modules:
        files = [path for name in arguments.modules for path in test_files_of(name)]
        missing = [path for path in files if not path.is_file()]
        if missing:
            print("unit-tests: no test file: " + ", ".join("ci/unit/" + path.name for path in missing))
            return 1
    else:
        files = all_test_files()
        if not files:
            print("unit-tests: no test_*.py files in ci/unit/")
            return 1
    try:
        with working_copy() as unit:
            return run_files([unit / path.name for path in files], arguments.jobs, started)
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        print("unit-tests: could not copy the working files: {}".format(error))
        return 1


def run_files(files, jobs, started):
    """Run the test files, print the failed ones and the total; code 1 if something failed."""
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        results = list(pool.map(run_test_file, files))
    total_tests = total_failed = 0
    for path, (tests, failed, output) in zip(files, results):
        total_tests += tests
        total_failed += failed
        if failed:
            print("=== failed: ci/unit/{} ===".format(path.name))
            print(output)
        else:
            print("ok ci/unit/{} ({} tests)".format(path.name, tests))
    print("Total: {} test files, {} tests, {} failed. {:.1f} s.".format(
        len(files), total_tests, total_failed, time.monotonic() - started))
    return 1 if total_failed else 0


if __name__ == "__main__":
    sys.exit(main())
