"""Runs raccode on small sets of files, each in a temporary git repository: one loaded process and a fork for each
set; without fork (Windows) a new Python process for each set."""
import contextlib
import hashlib
import io
import json
import multiprocessing
import os
import re
import subprocess
import sys
import tempfile
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
FINDING_LINE = re.compile(r"^\s+(?P<file>\S+?):(?P<line>\d+) \[(?P<code>[A-Z0-9_]+)\] (?P<text>.*)$")
RULE_OF_FINDING = re.compile(r" Rule: ([A-Z0-9_]+(?:/[\w-]+)?)\.")

# base: files of the first commit, branch: files of the second one; whole: review of the whole project
Job = namedtuple("Job", "code base branch whole environment", defaults=(False, ()))
Finding = namedtuple("Finding", "file line code rule text")


def key_of(job):
    return hashlib.sha256(json.dumps([job.code, sorted(dict(job.base).items()), sorted(dict(job.branch).items()), job.whole,
                                      sorted(job.environment)]).encode()).hexdigest()


def write_files(root, files):
    for name, text in dict(files).items():
        full = Path(root) / name
        full.parent.mkdir(parents=True, exist_ok=True)
        if full.is_symlink() or full.exists():
            full.unlink()
        if text.startswith("SYMLINK "):
            os.symlink(text.split()[1], str(full))
        else:
            full.write_text(text, encoding="utf-8")


def prepare(root, job, environment):
    """Two commits; the name of the first one."""
    def git(*arguments):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "-c", "core.fsync=none",
                               "-c", "gc.auto=0", "-c", "core.hooksPath=/dev/null"] + list(arguments),
                              cwd=root, check=True, capture_output=True, text=True, env=environment).stdout.strip()
    git("init", "-q")
    write_files(root, job.base)
    git("add", "-A")
    git("commit", "-q", "--allow-empty", "-m", "base")
    first = git("rev-parse", "HEAD")
    write_files(root, job.branch)
    git("add", "-A")
    git("commit", "-q", "--allow-empty", "-m", "branch")
    return first


def environment_of(job, root):
    environment = {name: value for name, value in os.environ.items() if not name.startswith(("GIT_", "VIRTUAL_ENV"))}
    environment.update(REVIEW_MAX_OUTPUT_LINES="100000", REVIEW_ALL_CODES="on")
    environment.update({name: value.format(root=root) for name, value in job.environment})
    return environment


def arguments_of(job, first):
    return ["--base", EMPTY_TREE if job.whole else first, "--all-lines", "--no-django", "--only", job.code]


def findings_of(code, output, errors):
    """([Finding], "" or what went wrong)."""
    if code != 0 or "Traceback" in errors:
        return [], "code {}: {}".format(code, (errors or output)[-600:])
    found = []
    for match in map(FINDING_LINE.match, output.splitlines()):
        if match:
            rule = RULE_OF_FINDING.search(match.group("text"))
            found.append(Finding(match.group("file"), int(match.group("line")), match.group("code"),
                                 rule.group(1) if rule else match.group("code"), match.group("text")))
    return found, ""


def review(job):
    """In a forked process: the package is loaded, its caches are empty."""
    from raccode import cli
    out, wrong = io.StringIO(), io.StringIO()
    with tempfile.TemporaryDirectory(dir=os.environ.get("RULE_FORMS_TMP")) as root:
        environment = environment_of(job, root)
        try:
            first = prepare(root, job, environment)
            os.environ.clear()
            os.environ.update(environment)
            os.chdir(root)
            cli.use_utf8_output = lambda: None   # it would open the real output again
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(wrong):
                code = cli.main(arguments_of(job, first)) or 0
        except SystemExit as error:
            code = error.code or 0
        except Exception as error:   # one broken set of files must not end the whole run
            return [], "{}: {}".format(type(error).__name__, error)
        finally:
            os.chdir(tempfile.gettempdir())
    return findings_of(code, out.getvalue(), wrong.getvalue())


def review_apart(job):
    """The same in a Python process of its own."""
    start = "import sys; sys.path.insert(0, sys.argv.pop(1)); from raccode import cli; sys.exit(cli.main(sys.argv[1:]))"
    with tempfile.TemporaryDirectory(dir=os.environ.get("RULE_FORMS_TMP")) as root:
        environment = environment_of(job, root)
        try:
            done = subprocess.run([sys.executable, "-c", start, SOURCE[0]] + arguments_of(job, prepare(root, job, environment)), cwd=root,
                                  capture_output=True, text=True, encoding="utf-8", errors="replace", env=environment, timeout=120)
        except (OSError, subprocess.SubprocessError) as error:
            return [], "{}: {}".format(type(error).__name__, error)
    return findings_of(done.returncode, done.stdout, done.stderr)


SOURCE = [""]
HAS_FORK = hasattr(os, "fork") and not os.environ.get("RULE_FORMS_NO_FORK")


def load_package(source):
    """Everything the checks import, before the first fork."""
    SOURCE[0] = str(source)
    sys.path.insert(0, str(source))
    import importlib
    import pkgutil
    package = importlib.import_module("raccode")
    for item in pkgutil.walk_packages(package.__path__, "raccode."):
        if not item.name.endswith("__main__"):
            importlib.import_module(item.name)


def allow_children():
    """In every process of the pool: a review starts processes of its own, and Python forbids that to the daemonic processes of a pool."""
    multiprocessing.current_process()._config["daemon"] = False


def run_jobs(jobs, workers=4, results=None):
    """{key: (findings, error)}; the same set of files runs once. results: answers that are known already."""
    results = {} if results is None else results
    wanted = {}
    for job in jobs:
        key = key_of(job)
        if key not in results and key not in wanted:
            wanted[key] = job
    if wanted and not HAS_FORK:
        with ThreadPoolExecutor(workers) as pool:
            results.update(zip(wanted, pool.map(review_apart, wanted.values())))
    elif wanted:
        with multiprocessing.get_context("fork").Pool(workers, initializer=allow_children, maxtasksperchild=1) as pool:
            for key, answer in zip(wanted, pool.imap(review, wanted.values(), chunksize=1)):
                results[key] = answer
    return results
