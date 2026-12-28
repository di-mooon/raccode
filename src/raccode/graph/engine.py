"""The type engine as a source of facts: pyrefly solves the types of the project and writes them down (`check --report-pysa`).
Only its report is read, never its findings.

Here: where the program is, which folders the imports of the project start from, where the installed packages of the project are,
one run, the list of the modules in the report."""
import base64
import bisect
import configparser
import glob
import hashlib
import importlib.metadata
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import time

from raccode.runtime import PACKAGE_FOLDER

ENGINE_VARIABLE = "RACCODE_ENGINE"      # path of the pyrefly program, for a copy outside of this environment
PACKAGE_NAME = "raccode"
PACKAGES_VARIABLE = "RACCODE_PACKAGES"  # folders with the packages of the project, os.pathsep between them
REPORT_FORMAT = 1
OLDEST_FOR_THE_STUBS = "3.11"   # stubs/ takes Self and Never from typing: for an older Python nothing would be known of what a manager gives back
ENVIRONMENT_FOLDERS = (".venv", "venv", "env", ".env", "virtualenv")
NO_WINDOW = {"creationflags": 0x08000000} if os.name == "nt" else {}   # CREATE_NO_WINDOW: a hook has no console, a new one would flash up
FOLDER_PREFIX, LEFT_OVER_AGE = "review-graph-", 3600   # seconds
WHOLE_LIMIT, FILE_LIMIT = 180, 30   # seconds: a hanging engine never hangs the caller
THREADS = max(1, min(4, (os.cpu_count() or 1) // 2))   # the developer works on the same machine: by itself the engine takes all processors


def missing():
    """One line for a person: the engine is not there, and the whole command that brings it. "" when it is there."""
    if program() is not None:
        return ""
    named = os.environ.get(ENGINE_VARIABLE)
    if named:
        return "the type engine pyrefly is not found: {} names {}, there is no such file".format(ENGINE_VARIABLE, named)
    return "the type engine pyrefly is not installed: " + install_command()


def install_command():
    """What made the environment of this package brings the engine too: uv tool, uv pip where the environment has no pip, or pip. A Python of a Linux
    distribution refuses pip (PEP 668): there the package becomes a separate program."""
    source, python = package_source(), sys.executable.replace(os.sep, "/")
    source = source if source == PACKAGE_NAME else '"{}"'.format(source.replace(os.sep, "/"))
    python = '"{}"'.format(python) if " " in python else python
    if os.path.isfile(os.path.join(sys.prefix, "uv-receipt.toml")):
        return "uv tool install --reinstall {}".format(source)
    if sys.prefix == sys.base_prefix and os.path.isfile(os.path.join(sysconfig.get_path("stdlib"), "EXTERNALLY-MANAGED")):
        return "uv tool install --force --python {} {}".format(python, source)
    if importlib.util.find_spec("pip") is None:
        return "uv pip install --python {} --upgrade {}".format(python, source)
    return "{} -m pip install --upgrade {}".format(python, source)


def package_source():
    """The folder or file it was installed from, the name of the package when it came from an index."""
    folder = os.path.dirname(os.path.dirname(PACKAGE_FOLDER))
    if os.path.isfile(os.path.join(folder, "pyproject.toml")):   # it runs from the clone
        return folder
    from urllib.parse import urlsplit
    from urllib.request import url2pathname
    try:
        origin = json.loads(importlib.metadata.distribution(PACKAGE_NAME).read_text("direct_url.json") or "{}").get("url", "")
    except (importlib.metadata.PackageNotFoundError, ValueError):
        origin = ""
    return url2pathname(urlsplit(origin).path) if origin.startswith("file:") else PACKAGE_NAME


def program():
    """Path of the engine or None."""
    named = os.environ.get(ENGINE_VARIABLE)
    if named:
        return named if os.path.isfile(named) else None
    name = "pyrefly.exe" if os.name == "nt" else "pyrefly"
    folders = [sysconfig.get_path("scripts"), os.path.dirname(sys.executable)]
    package = importlib.util.find_spec("pyrefly")
    if package is not None and package.origin:   # pip install --target puts bin/ next to the package
        folders.append(os.path.join(os.path.dirname(os.path.dirname(package.origin)), "bin"))
    for folder in folders:
        path = os.path.join(folder or "", name)
        if os.path.isfile(path):
            return path
    return shutil.which(name)


def mark():
    """Which engine it is, "" for none: a graph made without one is built again when it appears."""
    path = program()
    return "{} {}".format(path, os.path.getsize(path)) if path else ""


# ---------- installed packages of the project ----------

def packages_of(environment):
    """site-packages of a virtual environment."""
    if not os.path.isfile(os.path.join(environment, "pyvenv.cfg")) and not os.path.isdir(os.path.join(environment, "conda-meta")):
        return []
    found = sorted(glob.glob(os.path.join(glob.escape(environment), "lib*", "python3*", "site-packages"))) + [
        os.path.join(environment, "Lib", "site-packages")]
    return [path for path in dict.fromkeys(found) if os.path.isdir(path)]


def main_worktree(root):
    """The folder of the main checkout when the root is a linked worktree: the environment usually lies there only."""
    try:
        with open(os.path.join(root, ".git"), encoding="utf-8") as handle:
            line = handle.read().strip()
    except OSError:
        return None
    if not line.startswith("gitdir:"):
        return None
    folder = os.path.normpath(os.path.join(root, line[7:].strip()))
    marker = os.sep + ".git" + os.sep + "worktrees" + os.sep
    return folder.split(marker)[0] if marker in folder else None


def named_environments(root):
    """Environments that poetry and pipenv keep in the home folder: their names carry a hash of the project path."""
    home = os.path.expanduser("~")
    local = os.environ.get("LOCALAPPDATA") or os.path.join(home, "AppData", "Local")
    for folder in (os.environ.get("WORKON_HOME"), os.path.join(home, ".local", "share", "virtualenvs"), os.path.join(home, ".virtualenvs")):
        for link in sorted(glob.glob(os.path.join(glob.escape(folder), "*", ".project"))) if folder else ():   # pipenv writes the path into it
            try:
                with open(link, encoding="utf-8") as handle:
                    if os.path.realpath(handle.read().strip()) == os.path.realpath(root):
                        yield os.path.dirname(link)
            except OSError:
                continue
    digest = base64.urlsafe_b64encode(hashlib.sha256(os.path.normcase(os.path.realpath(root)).encode()).digest()).decode()[:8]
    for folder in (os.path.join(home, ".cache", "pypoetry", "virtualenvs"), os.path.join(local, "pypoetry", "Cache", "virtualenvs"),
                   os.path.join(home, "Library", "Caches", "pypoetry", "virtualenvs")):
        yield from sorted(glob.glob(os.path.join(glob.escape(folder), "*-" + glob.escape(digest) + "-py3*")))


def own_stubs():
    """The folder with the type stubs of Django, REST framework, Celery and PyYAML that lies in this package. They come first: the source of Django
    says little about types, and solving it costs more than the whole project."""
    folder = os.path.join(PACKAGE_FOLDER, "stubs")
    return [folder] if os.path.isdir(folder) else []


def installed_packages(root, folders=()):
    """(folders with packages for the engine, where those of the project were found). A setting replaces everything."""
    named = [path for path in os.environ.get(PACKAGES_VARIABLE, "").split(os.pathsep) if path and os.path.isdir(path)]
    if named:
        return named, "setting"
    found, source = packages_of_project(root, folders)
    return list(dict.fromkeys(own_stubs() + found)), source


def packages_of_project(root, folders):
    """The first environment that has packages wins; without one the packages of the Python that PYTHON_VARIABLE of runtime.py names are taken: a project that
    lives in a container has nothing else on this machine."""
    candidates = [("active", os.environ.get("VIRTUAL_ENV", "").strip()), ("conda", os.environ.get("CONDA_PREFIX", "").strip())]
    places = [root] + [os.path.join(root, folder) for folder in folders]
    main = main_worktree(root)
    if main:
        places += [main] + [os.path.join(main, folder) for folder in folders]
    candidates += [("project", os.path.join(place, name)) for place in places for name in ENVIRONMENT_FOLDERS]
    candidates += [("tox", path) for place in places for path in sorted(glob.glob(os.path.join(glob.escape(place), ".tox", "*")))
                   + sorted(glob.glob(os.path.join(glob.escape(place), ".nox", "*")))]
    for source, folder in candidates:
        found = packages_of(folder) if folder else []
        if found:
            return found, source
    for place in places:
        for folder in named_environments(place):
            found = packages_of(folder)
            if found:
                return found, "named"
    interpreter = os.environ.get("RACCODE_PYTHON")
    if interpreter:
        found = packages_of(os.path.dirname(os.path.dirname(os.path.abspath(interpreter))))
        if found:
            return found, "program"
    return [], "none"


def python_version(packages):
    """The Python the project is written for: it decides which names the standard library has. Not that of this package, and never an older one than its
    stubs are written for."""
    own = own_stubs()
    version = next(filter(None, (version_of(path) for path in packages if path not in own)), None)
    return version and max(version, OLDEST_FOR_THE_STUBS, key=lambda text: [int(part) for part in text.split(".")])


def version_of(packages):
    """"3.12" of one folder with packages."""
    match = re.search(r"python(3\.\d+)", packages.replace(os.sep, "/"))
    if match:
        return match.group(1)
    settings = configparser.ConfigParser()
    try:
        with open(os.path.join(os.path.dirname(os.path.dirname(packages)), "pyvenv.cfg"), encoding="utf-8") as handle:
            settings.read_string("[all]\n" + handle.read())
    except (OSError, configparser.Error):
        return None
    named = re.match(r"3\.\d+", settings.get("all", "version", fallback="") or settings.get("all", "version_info", fallback=""))
    return named and named.group()


# ---------- one run ----------

def quoted(paths):
    return "[" + ", ".join(json.dumps(path, ensure_ascii=False) for path in paths) + "]"


def as_pattern(path):
    """The engine reads the list of files as patterns: a folder app[1] has to mean itself."""
    return re.sub(r"[\[\]*?]", lambda match: "[" + match.group() + "]", path)


def relative_to(root, path, system=os.path):
    """Path inside the project with / or None. Windows: the engine may print another case of the drive letter, or \\\\?\\ before it."""
    if path.startswith("\\\\?\\"):
        path = path[4:]
    prefix = system.join(root, "")
    return path[len(prefix):].replace(system.sep, "/") if system.normcase(path).startswith(system.normcase(prefix)) else None


def configuration(root, files, starts, packages, version):
    """Our own configuration: that of the project may leave out tests, folders or whole kinds of files."""
    folders = [os.path.join(root, *start.split("/")) if start else root for start in starts]
    lines = ["project-includes = " + quoted(as_pattern(os.path.join(root, *path.split("/"))) for path in files),
             "project-excludes = []", "disable-project-excludes-heuristics = true", "use-ignore-files = false",
             "search-path = " + quoted(folders), "disable-search-path-heuristics = true",
             "site-package-path = " + quoted(packages), "skip-interpreter-query = true"]
    if version:
        lines.append('python-version = "{}"'.format(version))
    return "\n".join(lines) + "\n"


class EngineError(Exception):
    pass


# Errors that say: an object stands where the engine expects another type. It infers a type from the first value it sees, so these are the
# places where its answer about an object is wrong. They are never shown as findings.
MISFITS = ("bad-argument-type", "bad-assignment", "bad-override", "bad-return", "unsupported-operation")
NOT_ASSIGNABLE = re.compile(r"`([^`]*)`[^`]*is not assignable to (?:[^`]*`[^`]*` with type )?[^`]*`([^`]*)`")


def names_that_misfit(message):
    """(names in the type that is given, names in the one that is expected) of the lines of an error, without those in both."""
    found = []
    for line in message.split("\n"):
        match = NOT_ASSIGNABLE.search(line)
        if match:
            given, expected = (set(re.findall(r"\w+", text.rpartition("->")[2])) for text in match.groups())   # of a function what it returns
            if given - expected:
                found.append((given - expected, expected - given))
    return found


class Report:
    """A folder with the report of one run. Its files are opened by the names of the index and never looked for in the folder: they are called
    «module:number.json», and NTFS keeps that as a second stream of the file «module», which the list of a folder does not show. modules: {module id: (path in the project or None, dotted name)};
    files: {path: [(module id, file name)]}, more than one when the project imports a file under two names."""

    def __init__(self, folder, root, known):
        self.folder = folder
        with open(os.path.join(folder, "pyrefly.pysa.json"), encoding="utf-8") as handle:
            index = json.load(handle)
        if index.get("format_version") != REPORT_FORMAT:
            raise EngineError("the report has format {}, expected {}".format(index.get("format_version"), REPORT_FORMAT))
        root = os.path.realpath(root)
        self.modules, self.files = {}, {}
        for item in index["modules"].values():
            where = item["source_path"]
            path = where.get("FileSystem") if isinstance(where, dict) else None
            relative = relative_to(root, path) if path is not None else None
            if relative not in known:   # .venv inside the project is not the project
                relative = None
            self.modules[item["module_id"]] = (relative, item["module_name"])
            if relative and item.get("info_filename"):
                self.files.setdefault(relative, []).append((item["module_id"], item["info_filename"]))
        self.misfits = self.read_misfits(os.path.join(folder, "errors.json"), root)

    def read_misfits(self, name, root):
        """{path: [(line, names of the types given, names of the types expected)]}"""
        found = {}
        with open(name, encoding="utf-8") as handle:
            errors = json.load(handle).get("errors") or ()
        for error in errors:
            where = error.get("module_path")
            path = relative_to(root, where["FileSystem"]) if isinstance(where, dict) and "FileSystem" in where else None
            if path in self.files:
                line = int(error["location"].partition(":")[0])
                found.setdefault(path, []).extend((line, " ".join(sorted(given)), " ".join(sorted(expected)))
                                                  for given, expected in names_that_misfit(error.get("message") or ""))
        return found


def read_part(folder, part, name):
    with open(os.path.join(folder, part, name), encoding="utf-8") as handle:
        return json.load(handle)


def run(root, files, starts, packages, version, only=None):
    """Start the engine on the files (only: just these of them). Returns the running process and its folder; finish() waits for it."""
    engine = program()
    if engine is None:
        raise EngineError(missing())
    folder = tempfile.mkdtemp(prefix=FOLDER_PREFIX)
    settings = os.path.join(folder, "pyrefly.toml")
    with open(settings, "w", encoding="utf-8") as handle:
        handle.write(configuration(os.path.realpath(root), files if only is None else only, starts, packages, version))
    command = [engine, "check", "--threads", str(THREADS), "--config", settings, "--preset", "off", "--summary=none", "--output-format", "omit-errors",
               "--report-pysa", os.path.join(folder, "report"), "--report-pysa-format", "json"] + [part for kind in MISFITS for part in ("--error", kind)]
    process = subprocess.Popen(command, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **NO_WINDOW)
    return process, folder


def start_quick(root, path, starts, packages, version):
    """The engine on one file with a report that names definitions only: the modules it imports are not solved. Like run()."""
    engine = program()
    if engine is None:
        raise EngineError(missing())
    folder = tempfile.mkdtemp(prefix=FOLDER_PREFIX)
    settings = os.path.join(folder, "pyrefly.toml")
    with open(settings, "w", encoding="utf-8") as handle:
        handle.write(configuration(os.path.realpath(root), [path], starts, packages, version))
    command = [engine, "check", "--threads", str(THREADS), "--config", settings, "--preset", "off", "--summary=none", "--output-format", "omit-errors",
               "--report-glean", os.path.join(folder, "glean")]
    return subprocess.Popen(command, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **NO_WINDOW), folder


def references(process, folder, content, limit=FILE_LIMIT):
    """{(line, column): [dotted names of the definitions]} of the quick report. content: the bytes of the file, the report counts them."""
    try:
        process.communicate(timeout=limit)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()
        raise EngineError("no answer in {} seconds".format(limit)) from None
    found = {}
    starts = [0]
    position = content.find(b"\n")
    while position >= 0:
        starts.append(position + 1)
        position = content.find(b"\n", position + 1)
    for name in sorted(glob.glob(os.path.join(glob.escape(folder), "glean", "*.json"))):
        with open(name, encoding="utf-8") as handle:
            report = json.load(handle)
        for part in report:
            if not str(part.get("predicate", "")).startswith("python.XRefsViaNameByFile"):
                continue
            for fact in part["facts"]:
                for reference in fact["key"]["xrefs"]:
                    offset = reference["source"]["start"]
                    line = bisect.bisect_right(starts, offset)
                    target = reference["target"]["key"]
                    names = found.setdefault((line, offset - starts[line - 1]), [])
                    if target not in names:
                        names.append(target)
    return found


def finish(process, folder, root, known, limit=WHOLE_LIMIT):
    try:
        _out, errors = process.communicate(timeout=limit)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()
        raise EngineError("no answer in {} seconds".format(limit)) from None
    report = os.path.join(folder, "report")
    if not os.path.isfile(os.path.join(report, "pyrefly.pysa.json")):
        text = errors.decode("utf-8", "replace").strip().splitlines()
        raise EngineError(text[-1] if text else "exit code {}".format(process.returncode))
    return Report(report, root, known)


def clean_left_over(now=None):
    """A killed process leaves the folder of its run, up to hundreds of megabytes. No run lasts an hour: WHOLE_LIMIT."""
    try:
        with os.scandir(tempfile.gettempdir()) as entries:
            old = [entry.path for entry in entries if entry.name.startswith(FOLDER_PREFIX) and entry.is_dir(follow_symlinks=False)
                   and entry.stat(follow_symlinks=False).st_mtime < (now or time.time()) - LEFT_OVER_AGE]
    except OSError:
        return
    for folder in old:
        clean(folder)


def clean(folder):
    """The folder of one run; made by mkdtemp in run()."""
    shutil.rmtree(folder, ignore_errors=True)
