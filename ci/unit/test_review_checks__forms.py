"""Unit tests of ci/launch/review_checks.py: the forms of the subrules from ci/unit/review_forms/<code>.py.

Every form is a temporary git repository of its own: the files of the base (SUPPORT_FILES of the module, other_files,
existing, files, code["__base__"], files["BASE:<path>"]) are the first commit, the files of the branch (code at path or
the dict code without "__base__", new) the second one. review_checks.py --all-lines --no-django with
REVIEW_ALL_CODES=on (the forms check what a subrule catches, not the noise budget) runs with --base of the first
commit; a form that checks the whole project (base="tree" or a module of WHOLE_PROJECT_MODULES without "BASE:") runs
with --base of the empty tree. The text "SYMLINK <target>" makes the file a symbolic link.
The mark «# <-» («// <-», «{# <- #}», «<!-- <- -->», «<# <- #>», «# <- text of a comment») is removed before writing.
ENVIRONMENT of a module of forms (a dict, {root} is the folder of the repository) is added to the environment of the check.
FLAGGED: every marked line has a finding with « Rule: <rule_id>.». NOT_FLAGGED: the files of the branch have no finding
with « Rule: <rule_id>.». The forms run in parallel, one test function for a module of forms.

The code of the checks is loaded once (Checks), every form runs in a copy of the process (os.fork): the copy prepares the
repository, runs review_checks.py as the main script and ends, so other forms do not see its variables, folder and
global values. The output of a copy is in files; a copy that fails or hangs spoils only its own form.

Without fork (Windows, macOS) the forms run one after another in several long processes (worker): before every form the
process sets its environment, folder and arguments and executes the modules of the checks again from the compiled code,
so their global values are always new. Every failed form and every CHECKED_FORMS-th one runs once more in a process of
its own: another exit code or another output is an error, the form sees traces of the earlier ones.

To run a part: python ci/unit/test_review_checks__forms.py --forms all_fields [a part of the axis]: prints the
mismatches with the output of review_checks."""
import atexit
import collections
import contextlib
import gc
import importlib.util
import json
import os
import re
import runpy
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from load_modules import REPO, TOOLS, ops_rules

SCRIPT = Path(os.environ.get("RACCODE_SCRIPT", str(TOOLS / "review_checks.py")))
FORMS_DIR = REPO / "ci" / "unit" / "review_forms"
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
TIME_LIMIT_SECONDS = 300
WORKERS = max(2, os.cpu_count() or 2)
NO_PARSER = re.compile(r"^Note: not checked: \d+ script files, not installed: tree_sitter", re.MULTILINE)
SCRIPT_NAME = re.compile(r"\.(js|jsx|ts|tsx|mjs|cjs)$")
WITHOUT_PARSER = "not checked: no tree_sitter"
CHECKED_FORMS = 20   # without fork: every such form is compared with a process of its own
DEFAULT_PATH = "app/form_{n}.py"
BASE_PREFIX = "BASE:"   # files={"BASE:tests/x.py": ...}: the base version of a branch file; the run has that base
# the docstring of a module of forms says «whole-project review»: the files of the base are new too
WHOLE_PROJECT_MODULES = {"duplicate_constant", "use_existing_constant", "test_skipped", "migration_incompatible"}
MARKER = re.compile(r"[ \t]*(?:#|//|\{#|<!--|/\*)[ \t]*<-[ \t]*(?:#\}|-->|\*/)?[ \t]*$")
INLINE_MARKER = re.compile(r"<#[ \t]*<-[ \t]*#>[ \t]?")      # PowerShell: Get-ADUser <# <- #> `
LEADING_MARKER = re.compile(r"^([ \t]*#)[ \t]*<-(?=[ \t])")   # a comment line: # <- text of the comment
FINDING_LINE = re.compile(r"^\s+(?P<file>\S+?):(?P<line>\d+) \[(?P<code>[A-Z0-9_]+)\] (?P<text>.*)$")
OPS_CODES = {rule["code"] for rule in ops_rules()}   # their forms run with RACCODE_OPS=on
COMMIT_HASH = re.compile(r"\b[0-9a-f]{40}\b")


def load_forms_module(name):
    spec = importlib.util.spec_from_file_location("review_forms_" + name, str(FORMS_DIR / (name + ".py")))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def form_names():
    return sorted(path.stem for path in FORMS_DIR.glob("*.py") if not path.name.startswith("_"))


def pairs(value):
    """{path: text} or ((path, text), ...) or (path, text) -> [(path, text)]."""
    if not value:
        return []
    if isinstance(value, dict):
        return list(value.items())
    if len(value) == 2 and all(isinstance(item, str) for item in value):
        return [tuple(value)]
    return [tuple(item) for item in value]


def strip_markers(text):
    """(the text without marks, the numbers of the marked lines)."""
    lines, marked = [], []
    for number, line in enumerate(text.split("\n"), start=1):
        if MARKER.search(line):
            marked.append(number)
            line = MARKER.sub("", line)
        elif INLINE_MARKER.search(line):
            marked.append(number)
            line = INLINE_MARKER.sub("", line)
        elif LEADING_MARKER.search(line):
            marked.append(number)
            line = LEADING_MARKER.sub(r"\1", line)
        lines.append(line)
    return "\n".join(lines), marked


def form_layout(module_name, module, index, form):
    """(files of the base, files of the branch, whether the whole project is checked)."""
    fields = form._asdict()
    path = (fields.get("path") or DEFAULT_PATH).replace("{n}", str(index))
    base = pairs(getattr(module, "SUPPORT_FILES", None))
    files = pairs(fields.get("files"))
    based = [(name[len(BASE_PREFIX):], text) for name, text in files if name.startswith(BASE_PREFIX)]
    base += pairs(fields.get("other_files")) + pairs(fields.get("existing")) + based
    base += [(name, text) for name, text in files if not name.startswith(BASE_PREFIX)]
    code = fields["code"]
    if isinstance(code, dict):
        branch = [(name, text) for name, text in code.items() if name != "__base__"]
        base += pairs(code.get("__base__"))
    else:
        branch = [(path, code)]
    branch += pairs(fields.get("new"))
    whole = fields.get("base") == "tree" or module_name in WHOLE_PROJECT_MODULES and not based
    return base, branch, whole


def write_files(root, files):
    for name, text in files:
        full = root / name
        full.parent.mkdir(parents=True, exist_ok=True)
        if full.is_symlink() or full.exists():
            full.unlink()
        if text.startswith("SYMLINK "):
            os.symlink(text.split()[1], str(full))
        else:
            full.write_text(text, encoding="utf-8")


def common_environment():
    """The environment of the check without the variables of the module of forms."""
    environment = {name: value for name, value in os.environ.items()
                   if not name.startswith(("GIT_", "VIRTUAL_ENV"))}
    # the forms check what a sub-rule catches: codes off by default (the noise budget) are turned on
    environment.update(REVIEW_MAX_OUTPUT_LINES="100000", PATH=os.defpath, REVIEW_ALL_CODES="on")
    return environment


class Job:
    """A form and what its run needs: files, marked lines, the result."""

    def __init__(self, module_name, module, index, form):
        self.module_name, self.module, self.index, self.form = module_name, module, index, form
        self.base_files, branch_files, self.whole = form_layout(module_name, module, index, form)
        self.marked, self.cleaned = {}, []
        for name, text in branch_files:
            text, lines = strip_markers(text)
            self.cleaned.append((name, text))
            if lines:
                self.marked[name] = lines
        self.completed, self.error = None, ""

    def environment(self, folder):
        # settings of a module of forms ({root} is the temporary repository): where the PROJECT_RULE forms have their rules
        settings = {name: value.format(root=folder) for name, value in getattr(self.module, "ENVIRONMENT", {}).items()}
        return {**settings, "RACCODE_OPS": "on"} if self.form.rule_id.partition("/")[0] in OPS_CODES else settings

    def prepare(self, folder, empty_repository, environment):
        """The repository of the form in the empty folder; returns the arguments of review_checks.py."""
        root = Path(folder)

        def git(*arguments):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
                            "-c", "maintenance.auto=false", "-c", "gc.auto=0"] + list(arguments), cwd=folder, check=True,
                           capture_output=True, env=environment)

        shutil.copytree(empty_repository, str(root / ".git"))
        write_files(root, self.base_files)
        git("add", "-A")
        git("commit", "-q", "--allow-empty", "-m", "base")
        branch = (root / ".git" / "HEAD").read_text(encoding="utf-8").split()[-1]
        base_commit = (root / ".git" / branch).read_text(encoding="utf-8").strip()
        write_files(root, self.cleaned)
        git("add", "-A")
        git("commit", "-q", "--allow-empty", "-m", "branch")
        return ["--base", EMPTY_TREE if self.whole else base_commit, "--all-lines", "--no-django"]

    def result(self):
        """(ok, a description of the mismatch)."""
        if self.error:
            return False, "the run failed: {}".format(self.error)
        completed, form = self.completed, self.form
        expected = getattr(form, "expected", None) or getattr(form, "kind")
        output = completed.stdout
        if completed.returncode != 0 or "Traceback" in completed.stderr:
            return False, "review_checks code {}: {}".format(completed.returncode, (completed.stderr or output)[-1500:])
        rule_mark = "Rule: {}.".format(form.rule_id)
        branch_names = {name for name, _ in self.cleaned}
        hits = [(match.group("file"), int(match.group("line"))) for match in map(FINDING_LINE.match, output.splitlines())
                if match and rule_mark in match.group("text")]
        if expected == "FLAGGED":
            if not self.marked:
                return False, "FLAGGED without the mark <-"
            missing = ["{}:{}".format(name, line) for name, lines in sorted(self.marked.items()) for line in lines
                       if (name, line) not in hits]
            if missing and NO_PARSER.search(output) and all(SCRIPT_NAME.search(name) for name in self.marked):
                return True, WITHOUT_PARSER     # JS/TS forms cannot be checked without tree_sitter
            if missing:
                return False, "no {} on {}\n{}".format(form.rule_id, ", ".join(missing), output)
            return True, ""
        own = [hit for hit in hits if hit[0] in branch_names]
        if own:
            return False, "an extra {} on {}\n{}".format(form.rule_id, ", ".join("{}:{}".format(*hit) for hit in own), output)
        return True, ""


@contextlib.contextmanager
def empty_git_folder():
    """The .git folder of a new repository: the forms take a copy of it instead of their own git init."""
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run(["git", "init", "-q"], cwd=folder, check=True, capture_output=True, env=common_environment())
        yield str(Path(folder) / ".git")


def run_alone(job, empty_repository):
    """The form in a Python process of its own: (answer, error)."""
    with tempfile.TemporaryDirectory() as folder:
        environment = {**common_environment(), **job.environment(folder)}
        try:
            arguments = job.prepare(folder, empty_repository, environment)
            return subprocess.run(
                [sys.executable, "-B", str(SCRIPT)] + arguments, cwd=folder, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=TIME_LIMIT_SECONDS, env=environment), ""
        except (subprocess.SubprocessError, OSError) as error:
            return None, str(error)


class Worker:
    """A long process of worker() and its answers."""

    def __init__(self):
        self.process = None

    def run(self, job, empty_repository):
        """The form in a long process; longer than TIME_LIMIT_SECONDS: the process is stopped, the next form needs a new one."""
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as outputs:
            environment = {**common_environment(), **job.environment(folder)}
            try:
                arguments = job.prepare(folder, empty_repository, environment)
            except (subprocess.SubprocessError, OSError) as error:
                job.error = str(error)
                return
            if self.process is None:
                self.process = subprocess.Popen([sys.executable, "-B", __file__, "--worker"], stdin=subprocess.PIPE,
                                                stdout=subprocess.PIPE, env=common_environment())
            stopped = threading.Event()

            def stop():
                stopped.set()
                self.process.kill()
            timer = threading.Timer(TIME_LIMIT_SECONDS, stop)
            timer.start()
            output = os.path.join(outputs, "form")
            try:
                self.process.stdin.write(json.dumps([folder, arguments, environment, output]).encode("ascii") + b"\n")
                self.process.stdin.flush()
                answer = self.process.stdout.readline()
            except OSError:
                answer = b""
            timer.cancel()
            code = int(answer.split()[0]) if answer.strip() else self.end()
            if b"last" in answer:
                self.end()
            if stopped.is_set():
                self.end()
                job.error = "longer than {} s, stopped".format(TIME_LIMIT_SECONDS)
            job.completed = subprocess.CompletedProcess(
                [str(SCRIPT)], code, text_of(output + ".out"), text_of(output + ".err"))

    def end(self):
        """The exit code of the process; it gets nothing more."""
        process, self.process = self.process, None
        if process is None:
            return None
        with contextlib.suppress(OSError):
            process.stdin.close()
        code = process.wait()
        process.stdout.close()
        return code


def differs(job, alone, error):
    """How the form in a process of its own differs from job, "" if it does not. The hash of the base commit depends on the time."""
    if error:
        return "" if job.error else "in a process of its own: " + error
    if job.error:
        return ""

    def view(completed):
        return completed.returncode, COMMIT_HASH.sub("", completed.stdout), "Traceback" in completed.stderr
    if view(job.completed) == view(alone):
        return ""
    return "the form sees traces of earlier forms of the process; on its own code {}:\n{}".format(
        alone.returncode, alone.stdout[-1500:] + alone.stderr[-1500:])


def run_in_workers(jobs):
    """The forms in long processes, one at a time in each: where there is no fork."""
    waiting, lock = collections.deque(enumerate(jobs)), threading.Lock()

    def work(_):
        worker = Worker()
        try:
            while True:
                with lock:
                    if not waiting:
                        return
                    number, job = waiting.popleft()
                worker.run(job, empty_repository)
                if job.completed is not None and (number % CHECKED_FORMS == 0 or not job.result()[0]):
                    if not job.error:
                        job.error = differs(job, *run_alone(job, empty_repository))
        finally:
            worker.end()

    with empty_git_folder() as empty_repository, ThreadPoolExecutor(WORKERS) as pool:
        list(pool.map(work, range(WORKERS)))


def worker():
    """The process of Worker: a line of stdin is a form [folder, arguments, environment, path of the output], a line of stdout
    is the exit code and last, if the process ends."""
    requests, answers = os.fdopen(os.dup(0), "rb"), os.fdopen(os.dup(1), "wb")
    folders = tuple(os.path.join(os.path.realpath(folder), "") for folder in (REPO, SCRIPT.parent))
    codes, load_code = {}, importlib.machinery.SourceFileLoader.get_code

    def is_ours(path):
        return os.path.realpath(path).startswith(folders)

    def get_code(loader, name):
        if loader.path not in codes:
            code = load_code(loader, name)
            if not is_ours(loader.path):
                return code
            codes[loader.path] = code
        return codes[loader.path]

    importlib.machinery.SourceFileLoader.get_code = get_code
    re._MAXCACHE = re._MAXCACHE2 = 100000   # the patterns do not change, and compiling them is almost all the time of the check modules
    set_streams(os.devnull, os.devnull)
    with loaded_checks():
        path, start, limit = list(sys.path), os.getcwd(), sys.getrecursionlimit()
        for request in iter(requests.readline, b""):
            folder, arguments, environment, output = json.loads(request)
            for name, module in list(sys.modules.items()):
                if name != "__main__" and is_ours(getattr(module, "__file__", None) or os.devnull):
                    del sys.modules[name]
            os.environ.clear()
            os.environ.update(environment)
            sys.path[:] = path
            set_streams(output + ".out", output + ".err")
            os.chdir(folder)
            code = run_as_script(arguments, last=False)
            atexit._clear()
            sys.stdout.flush()
            sys.stderr.flush()
            os.chdir(start)   # Windows does not delete the current folder of a process and open files
            set_streams(os.devnull, os.devnull)
            sys.setrecursionlimit(limit)
            gc.enable()
            last = threading.active_count() > 1   # a thread of the form is left: the next form needs a new process
            answers.write(b"%d last\n" % code if last else b"%d\n" % code)
            answers.flush()
            if last:
                os._exit(0)


@contextlib.contextmanager
def loaded_checks():
    """This process before the first form, as python review_checks.py after its imports: environment, sys.path, the code of
    the package. After the forms the environment and sys.path are as before."""
    environment, path = dict(os.environ), list(sys.path)
    wanted = common_environment()
    os.environ.clear()
    os.environ.update(wanted)
    prefixes = tuple({sys.prefix, sys.base_prefix, sys.exec_prefix})
    source = SCRIPT.resolve().parents[2] / "src"   # the clone this script is of: RACCODE_SCRIPT may be of another one
    sys.path[:] = [str(source), str(SCRIPT.parent)] + [part for part in wanted.get("PYTHONPATH", "").split(os.pathsep) if part] + [
        part for part in path if part.startswith(prefixes)]
    try:
        if source.is_dir():   # else the script loads its code in every copy; an ImportError here is not caught: then every copy would load the code, unnoticed
            importlib.import_module("raccode.cli")
        gc.collect()
        gc.freeze()   # the collector would write into the memory the copies share
        yield
    finally:
        gc.unfreeze()
        os.environ.clear()
        os.environ.update(environment)
        sys.path[:] = path


def run_as_script(arguments, last=True):
    """The exit code of review_checks.py run as python review_checks.py <arguments> in this process. last: the process ends
    after it (threading._shutdown forbids new ThreadPoolExecutor)."""
    sys.argv = [str(SCRIPT)] + arguments
    code = 0
    try:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    except SystemExit as stop:
        code = stop.code
        if code is not None and not isinstance(code, int):
            print(code, file=sys.stderr)
            code = 1
    except BaseException:
        traceback.print_exc()
        code = 1
    if last:
        threading._shutdown()   # the end of a Python process: threads, then atexit
    for thread in threading.enumerate():
        if thread is not threading.current_thread() and not thread.daemon:
            thread.join()
    atexit._run_exitfuncs()
    return (code or 0) & 0xFF


def set_streams(output, errors):
    """The descriptors 0, 1, 2 and the streams of sys: an empty input and the output files."""
    for descriptor, name in ((0, os.devnull), (1, output), (2, errors)):
        opened = os.open(name, os.O_RDWR | os.O_CREAT, 0o600)
        os.dup2(opened, descriptor)
        os.close(opened)
    for name, descriptor in (("stdin", 0), ("stdout", 1), ("stderr", 2)):
        stream = open(descriptor, "r" if not descriptor else "w", encoding="utf-8", errors="replace", closefd=False)
        setattr(sys, name, stream)
        setattr(sys, "__{}__".format(name), stream)


def run_copy(job, folder, empty_repository, output):
    """All the work of the copy; does not return. output is the path of its files: .out, .err and .error (the repository was not built)."""
    code = 1
    try:
        os.setsid()   # a copy that hangs is stopped together with its processes
        signal.signal(signal.SIGINT, signal.SIG_DFL)
        atexit._clear()   # the exit queue of the test process is not for the copy
        set_streams(output + ".out", output + ".err")
        os.environ.update(job.environment(folder))
        os.chdir(folder)
        try:
            arguments = job.prepare(folder, empty_repository, dict(os.environ))
        except (subprocess.SubprocessError, OSError) as error:
            Path(output + ".error").write_text(str(error) or type(error).__name__, encoding="utf-8")
        else:
            code = run_as_script(arguments)
        sys.stdout.flush()
        sys.stderr.flush()
    except BaseException:
        with contextlib.suppress(BaseException):
            traceback.print_exc()
            sys.stderr.flush()
    finally:
        os._exit(code)


def text_of(name):
    path = Path(name)
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""


def run_in_copies(jobs):
    """Every form is a copy of this process, at most WORKERS at once; one longer than TIME_LIMIT_SECONDS is stopped."""
    waiting, running = collections.deque(enumerate(jobs)), {}

    def finish(process, status):
        job, folder, output, _ = running.pop(process)
        folder.cleanup()
        job.error = text_of(output + ".error")
        job.completed = subprocess.CompletedProcess([str(SCRIPT)], status, text_of(output + ".out"), text_of(output + ".err"))

    def stop(process):
        for kill in (os.killpg, os.kill):   # the group is not there yet in the first moments of the copy
            with contextlib.suppress(OSError):
                kill(process, signal.SIGKILL)
        os.waitpid(process, 0)

    with empty_git_folder() as empty_repository, tempfile.TemporaryDirectory() as outputs, loaded_checks():
        try:
            while waiting or running:
                while waiting and len(running) < WORKERS:
                    number, job = waiting.popleft()
                    folder, output = tempfile.TemporaryDirectory(), os.path.join(outputs, str(number))
                    sys.stdout.flush()
                    sys.stderr.flush()
                    process = os.fork()
                    if not process:
                        run_copy(job, folder.name, empty_repository, output)
                    running[process] = (job, folder, output, time.monotonic() + TIME_LIMIT_SECONDS)
                before = len(running)
                for process, (job, _, _, deadline) in list(running.items()):
                    ended, status = os.waitpid(process, os.WNOHANG)
                    if ended:
                        finish(process, os.waitstatus_to_exitcode(status))
                    elif time.monotonic() > deadline:
                        stop(process)
                        finish(process, -signal.SIGKILL)
                        job.error = "longer than {} s, stopped".format(TIME_LIMIT_SECONDS)
                if len(running) == before:
                    time.sleep(0.002)
        finally:
            for process in list(running):
                stop(process)
                running.pop(process)[1].cleanup()


def form_title(module_name, index, form):
    axis = getattr(form, "axis_variant", None) or getattr(form, "axis", "")
    expected = getattr(form, "expected", None) or getattr(form, "kind")
    return "{}[{}] {} {} | {}".format(module_name, index, expected, form.rule_id, axis)


def run_all(names, axis_filter=""):
    """{name of the module: [(title, ok, description)]}."""
    jobs = []
    for name in names:
        module = load_forms_module(name)
        for index, form in enumerate(module.FORMS):
            if axis_filter in (getattr(form, "axis_variant", None) or getattr(form, "axis", "")):
                jobs.append(Job(name, module, index, form))
    (run_in_copies if sys.platform.startswith("linux") else run_in_workers)(jobs)
    results = {name: [] for name in names}
    for job in jobs:
        results[job.module_name].append((form_title(job.module_name, job.index, job.form), *job.result()))
    return results


RESULTS = {}


def setUpModule():
    RESULTS.update(run_all(form_names()))


class ReviewFormsTest(unittest.TestCase):
    def check_module(self, name):
        self.assertTrue(RESULTS.get(name), "no forms in {}".format(name))
        for title, ok, detail in RESULTS[name]:
            with self.subTest(form=title):
                if detail == WITHOUT_PARSER:
                    self.skipTest(detail)
                self.assertTrue(ok, "{}: {}".format(title, detail[:4000]))


def add_module_tests():
    for name in form_names():
        setattr(ReviewFormsTest, "test_" + name, lambda self, name=name: self.check_module(name))


class ListedForms(unittest.TestCase):
    def test_silent_forms_that_the_list_of_similar_pairs_names(self):
        """A form with weak= is silent in the report (its own test); --weak names its file, the rule and the reason."""
        module = load_forms_module("duplicate_function")
        silent = [(index, form) for index, form in enumerate(module.FORMS) if form.weak]
        self.assertTrue(silent)
        with empty_git_folder() as empty_repository:
            for index, form in silent:
                with self.subTest(form.axis_variant), tempfile.TemporaryDirectory() as folder:
                    self.assertEqual(form.expected, "NOT_FLAGGED")
                    base = Job("duplicate_function", module, index, form).prepare(folder, empty_repository, common_environment())[1]
                    done = subprocess.run([sys.executable, "-m", "raccode.clones", ".", "--changed", base, "--weak"], cwd=folder,
                                          capture_output=True, text=True, timeout=TIME_LIMIT_SECONDS, env={**common_environment(), "PYTHONPATH": str(REPO / "src")})
                    line = next((line for line in done.stdout.splitlines() if line.strip().startswith(form.path + ":")), done.stdout + done.stderr)
                    self.assertIn("Rule: {}.".format(form.rule_id), line)
                    self.assertIn(form.weak, line)


add_module_tests()


def main():
    names = [sys.argv[sys.argv.index("--forms") + 1]]
    rest = sys.argv[sys.argv.index("--forms") + 2:]
    names = form_names() if names == ["all"] else names
    results = run_all(names, rest[0] if rest else "")
    failed = 0
    for name in names:
        for title, ok, detail in results[name]:
            if not ok:
                failed += 1
                print("FAIL", title, "\n   ", detail[:3000].replace("\n", "\n    ") if os.environ.get("V") else
                      detail.split("\n")[0])
    print("{} forms, {} failed".format(sum(len(items) for items in results.values()), failed))


if __name__ == "__main__":
    if "--worker" in sys.argv:
        worker()
    elif "--forms" in sys.argv:
        main()
    else:
        unittest.main()
