"""One run of pytest in the Python of the project: starts inside.py, ends it with everything it started, reads what it told."""
import contextlib
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from raccode.core import EXCLUSIONS_COMMIT, end_with_children, is_test_file
from raccode.graph.engine import NO_WINDOW
from raccode.runtime import NO_DOWNLOADS, values_of_the_person
from raccode.own_report import FOUND
from raccode.test_runs import kernel
from raccode.test_runs.databases import FILE_ENDINGS, files_made
from raccode.test_runs.loading import start_file

INSIDE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "inside.py")
MARK = "RACCODE_TEST_RUN"
LOST = 71   # the same in inside.py
SECONDS_BETWEEN_LOOKS = 1
MOST_FILES, MOST_BYTES, LEAST_BYTES = 200_000, 2 << 30, 64 << 20   # what one run may write; the bytes: at most an eighth of the free space
MOST_OUTPUT = 1 << 20   # of what pytest prints the end is enough
GRACE_SECONDS = 20   # between the end in order and the end by force: one long test, the databases, the coverage data
FAILED, PASSED, SKIPPED, NOT_RUN = "failed", "passed", "skipped", "not run"
LEAST_MEMORY, MOST_MEMORY = 1 << 30, 8 << 30   # for one process of the tests, when no setting names a limit


class Item:
    """A test as pytest collected it. test: file::Class::name from the root of the repository, row: "[...]" of parametrize or "" """
    __slots__ = ("node", "test", "row", "signs", "atoms", "fixtures")

    def __init__(self, node, test, row, signs, atoms=(), fixtures=()):
        self.node, self.test, self.row, self.signs, self.atoms, self.fixtures = node, test, row, signs, atoms, fixtures


class Outcome:
    """exit: the exit code, None when the time was over. items: {node id: Item}. states: {node id: FAILED, PASSED, SKIPPED}"""

    def __init__(self, exit_code, output):
        self.exit, self.output = exit_code, output
        self.items, self.states, self.reasons, self.not_loaded, self.seconds_of = {}, {}, {}, {}, {}
        self.loaded = self.is_stopped = False
        self.python_starters, self.network = set(), {}
        self.no_limit, self.pretended = "", {}   # why the kernel does not hold the run (then nothing ran); {test: a call that did nothing under the limit}
        # {what the guard refused: tests}, tests that ran the file without the fault, files a line was added to, compiled libraries
        self.unclear_sql = set()   # signs of SQL the server puts together itself
        self.refused, self.other_way, self.appended, self.libraries = {}, set(), set(), set()
        self.bad_conftest = ()   # (path, why)
        self.has_made = False   # a test database: tests that need none leave the one of an older run as it was
        self.said = set()   # what the person should know about the server of the test databases
        self.servers = []   # [{"server": [vendor, host, port], "others": names of databases or "why": they cannot be listed}]
        self.deselected, self.real_database, self.has_no_guard, self.is_django = set(), "", False, False
        self.too_much = ""   # the run was ended because it wrote so much
        self.is_lost = False   # something was seen in the run and not told: nothing may be judged by it
        self.has_memory_limit, self.seconds, self.startup = None, 0, 0

    def tests(self, state):
        """The tests with a row in this state."""
        return {self.items[node].test for node, found in self.states.items() if found == state and node in self.items}

    @property
    def has_ended(self):
        """All that was asked for has run and was told: 0 passed, 1 a test failed."""
        return self.exit in (0, 1) and not self.is_stopped

    def last_lines(self, count=6):
        return " | ".join(line.strip() for line in self.output.strip().splitlines()[-count:] if line.strip())[-700:]


def environment_of_tests():
    """The variables of the person: what this package set for its own git calls is not for a test that uses git."""
    environment = {name: value for name, value in os.environ.items() if name not in (*NO_DOWNLOADS, "GIT_DIR", "GIT_WORK_TREE", EXCLUSIONS_COMMIT, FOUND)}
    environment.update({name: value for name, value in values_of_the_person.items() if value is not None})
    environment.update(PYTHONDONTWRITEBYTECODE="1")
    return environment


def database_key(root):
    """What the names and marks of the test databases of this folder are made of; two containers, or two
    environments of tox, may have it at the same path and one server."""
    return "\0".join((root, platform.node(), os.environ.get("TOX_PARALLEL_ENV", "")))


def database_suffix(root, slot):
    return "rc{}_{}".format(hashlib.sha256(database_key(root).encode("utf-8", "replace")).hexdigest()[:6], slot)


def common_arguments(project, folder):
    """Every run in the same order, in one process, to the end; nothing is written into the project."""
    return ["-q", "--no-header", "--maxfail=1000000", "-p", "no:randomly", "-o", "cache_dir=" + os.path.join(folder, "cache"), "-o", "log_file=",
            "--basetemp=" + os.path.join(folder, "tmp"),
            *(["-n", "0"] if project.has["xdist"] else [])]


def run_pytest(project, folder, arguments, seconds, slot, mutant=None, memory=0, environment=None, rows=False, may=None):
    """folder: where pytest runs, from the root. mutant: (file, its changed text).
    may: None for a plain run, else what a guarded one may do: {"appended": files, "may_load": libraries, "servers": see Bench.servers,
    "is_limited": the kernel holds it, so any library may be loaded: see kernel.py, "known_sql": see Watch.see_unclear}.
    Gives an Outcome."""
    is_django, settings_module = project.django_settings(folder)
    with contextlib.ExitStack() as held, tempfile.TemporaryDirectory(prefix="review-tests-", ignore_cleanup_errors=True) as place:
        job = {"arguments": [*common_arguments(project, place), *arguments], "results": os.path.join(place, "results.jsonl"), "seconds": seconds,
               "network": project.settings.is_network_allowed, "memory": memory, "database": database_suffix(project.root, project.lane + slot),
               "database_key": database_key(project.root), "database_files": project.database_files.name, "start_folder": os.path.join(place, "start"),
               "is_django": is_django, "django_settings": settings_module, "own_runner": not project.has["pytest_django"], "rows": rows,
               "root": project.root, "guard": may is not None, "servers": (may or {}).get("servers"), **{name: sorted((may or {}).get(name, ())) for name in ("appended", "may_load")},
               "known_sql": (may or {}).get("known_sql")}
        if (may or {}).get("is_limited"):
            victim = held.enter_context(tempfile.TemporaryDirectory(prefix="review-tests-probe-", ignore_cleanup_errors=True))
            for name in kernel.VICTIMS:
                Path(victim, name).write_text("the run tries to change this file and must not be able to", encoding="utf-8")
            job["limit"] = {"folders": [place, project.database_files.name], "victim": victim}
        if mutant is not None:
            source = os.path.join(place, "mutant.txt")
            Path(source).write_text(mutant[1], encoding="utf-8", newline="")
            job["mutant"] = {"target": os.path.join(project.root, mutant[0]), "source": source}
        start_file(job["start_folder"], job["database"], job["database_key"], job["database_files"])
        temporary = {}
        if may is not None:   # a run with a fault may change what lies in the temporary folder: it gets one of its own
            temporary = dict.fromkeys(("TMPDIR", "TEMP", "TMP"), os.path.join(place, "t"))
            os.mkdir(temporary["TMPDIR"])
        variables = {**environment_of_tests(), **(environment or {}), **temporary, MARK: os.path.basename(place)}
        job["python_path"] = variables.pop("PYTHONPATH", None)   # Python itself would import from there before the guard is on
        job_file = os.path.join(place, "job.json")
        Path(job_file).write_text(json.dumps(job), encoding="utf-8")
        started = time.monotonic()
        written = Written([place, project.database_files.name])
        with open(os.path.join(place, "output.txt"), "w+b") as output:   # not a pipe: a child the tests leave behind would keep it open
            code = run_to_the_end([project.python, INSIDE, job_file], os.path.join(project.root, folder), seconds + GRACE_SECONDS, output, variables, written)
            output.seek(0, os.SEEK_END)
            output.seek(max(0, output.tell() - MOST_OUTPUT))
            outcome = Outcome(code, output.read().decode("utf-8", "replace"))
        outcome.too_much = written.why
        outcome.seconds = time.monotonic() - started
        read_results(outcome, job["results"], project.root)
        return outcome


@contextlib.contextmanager
def files_of_databases(project):
    """Until the end of the command. A backend of the project may put its test database elsewhere: those go too, by the notes about them."""
    with project.database_files as folder:
        try:
            yield
        finally:
            for path in files_made(folder):
                for ending in FILE_ENDINGS:
                    with contextlib.suppress(OSError):
                        os.remove(path + ending)


class Written:
    """What a run has put into its folders so far. A test, or a fault, that writes without end would fill the disk, or the memory where /tmp is one."""

    def __init__(self, folders):
        self.folders, self.why = folders, ""
        self.seen, self.looks = self._room(), 0
        self.most = max(LEAST_BYTES, min(MOST_BYTES, self.seen[0] // 8))   # runs beside each other share the disk

    def _room(self):
        """(free bytes, free places for files, None when the system does not tell)."""
        try:
            if hasattr(os, "statvfs"):
                about = os.statvfs(self.folders[0])
                return about.f_bavail * about.f_frsize, about.f_ffree if about.f_files else None
            return shutil.disk_usage(self.folders[0]).free, None
        except OSError:
            return 0, None

    def is_too_much(self):
        """Counts only when the disk has become fuller, or now and then: the folder may hold many files."""
        room, self.looks = self._room(), self.looks + 1
        is_fuller = self.seen[0] - room[0] > self.most // 8 or None not in (room[1], self.seen[1]) and self.seen[1] - room[1] > MOST_FILES // 8
        if not is_fuller and (room[1] is not None or self.looks % 5):
            return False
        self.seen = room
        count = size = 0
        waiting = list(self.folders)
        while waiting:
            try:
                with os.scandir(waiting.pop()) as entries:
                    for entry in entries:
                        count += 1
                        if entry.is_dir(follow_symlinks=False):
                            waiting.append(entry.path)
                        else:
                            about = entry.stat(follow_symlinks=False)
                            size += getattr(about, "st_blocks", about.st_size / 512) * 512   # not the length of a file with holes
                        if count > MOST_FILES or size > self.most:
                            self.why = "the tests wrote {} into their temporary folder and were stopped".format(
                                "more than {} files".format(MOST_FILES) if count > MOST_FILES else "more than {} MB".format(self.most >> 20))
                            return True
            except OSError:   # gone meanwhile
                continue
        return False


def run_to_the_end(command, folder, seconds, output, environment, written=None):
    """The exit code, None after so many seconds. The group is ended in every case: a server that a test left would live on after each run."""
    group = NO_WINDOW if os.name == "nt" else {"start_new_session": True}
    process = subprocess.Popen(command, cwd=folder, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT, env=environment, **group)
    end = time.monotonic() + max(seconds, 1)
    ended = []
    waiter = threading.Thread(target=lambda: ended.append(process.wait()), daemon=True)   # wait(timeout) asks again and again and learns of the end up to 50 ms late
    waiter.start()
    try:
        while waiter.is_alive() and time.monotonic() < end and not (written and written.is_too_much()):
            waiter.join(max(0.01, min(SECONDS_BETWEEN_LOOKS, end - time.monotonic())))
    finally:
        code = ended[0] if ended else None
        if code is None or os.name != "nt":   # Windows: the job object of inside.py has ended the rest
            end_with_children(process)
        end_left_behind(environment.get(MARK, ""))
    return code


def end_left_behind(mark):
    """Linux: a server the tests started in a session of its own is not in the group; it has the mark of this run in its environment."""
    if not mark or not sys.platform.startswith("linux"):
        return
    wanted = "{}={}".format(MARK, mark).encode()
    for folder in Path("/proc").glob("[0-9]*"):
        try:
            if wanted in (folder / "environ").read_bytes().split(b"\0"):
                os.kill(int(folder.name), 9)
        except OSError:   # ended meanwhile, or of another person
            continue


def read_results(outcome, path, root):
    outcome.is_lost = outcome.exit == LOST
    try:
        lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return
    files, last, numbers = {}, None, set()   # last: (the test that started last, when)
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:   # the last line of a process that was ended
            continue
        if row["number"] in numbers:   # written twice: see Results
            continue
        numbers.add(row["number"])
        if "item" in row:
            if row["file"] not in files:
                files[row["file"]] = path_in(root, row["file"])
            outcome.items[row["item"]] = Item(row["item"], "{}::{}".format(files[row["file"]], row["name"]), row["row"], row["signs"],
                                              row.get("atoms", ()), row.get("fixtures", ()))
        elif "failed" in row:
            outcome.states[row["failed"]] = FAILED
            outcome.reasons.setdefault(row["failed"], row["why"])
        elif "skipped" in row:
            outcome.states.setdefault(row["skipped"], SKIPPED)
        elif "ended" in row:
            outcome.states.setdefault(row["ended"], PASSED)
        elif "starts" in row:
            if last is None:
                outcome.startup = row["at"]
            else:
                outcome.seconds_of[last[0]] = row["at"] - last[1]
            last = row["starts"], row["at"]
        elif "not_loaded" in row:
            outcome.not_loaded[path_in(root, row["not_loaded"])] = row["why"]
        elif "bad_conftest" in row:   # the first one is the innermost: others may load it
            outcome.bad_conftest = outcome.bad_conftest or (path_in(root, row["bad_conftest"]), row["why"])
        elif "refused" in row:
            outcome.refused.setdefault(row["refused"], set()).add(row["test"])
        elif "server" in row:
            outcome.servers.append(row)
        elif "made" in row:
            outcome.has_made = True
        elif "said" in row:
            outcome.said.add(row["said"])
        elif "appends" in row:
            outcome.appended.add(row["appends"])
        elif "library" in row:
            outcome.libraries.add(row["library"])
        elif "other_way" in row:
            outcome.other_way.add(row["test"])
        elif "deselected" in row:
            outcome.deselected.add(row["deselected"])
        elif "real_database" in row:
            outcome.real_database = row["real_database"]
        elif "no_limit" in row:
            outcome.no_limit = row["no_limit"]
        elif "pretended" in row:
            outcome.pretended.setdefault(row["test"], row["pretended"])
        elif "no_guard" in row:
            outcome.has_no_guard = True
        elif "unclear_sql" in row:
            outcome.unclear_sql.add(row["unclear_sql"])
        elif "starts_python" in row:
            outcome.python_starters.add(row["test"])
        elif "network" in row:
            outcome.network.setdefault(row["network"], row["test"])
        elif "loaded" in row:
            outcome.loaded = True
        elif "stopped" in row:
            outcome.is_stopped = True
        elif "memory" in row:
            outcome.has_memory_limit = row["memory"]
        elif "exit" in row:
            outcome.is_django = row["is_django"]
            if last is not None:
                outcome.seconds_of[last[0]] = row["seconds"] - last[1]
    outcome.is_lost = outcome.is_lost or len(numbers) != max(numbers, default=0)


def path_in(root, path):
    """The path from the root of the repository, with "/"; another drive or folder: as it is."""
    try:
        relative = os.path.relpath(os.path.realpath(os.path.join(root, path)), os.path.realpath(root))
    except ValueError:
        return path.replace(os.sep, "/")
    return path.replace(os.sep, "/") if relative.startswith("..") else relative.replace(os.sep, "/")


def is_code_of_project(path):
    return not os.path.isabs(path) and not path.startswith("../") and path.endswith(".py") and os.path.basename(path) != "conftest.py" and not is_test_file(path)
