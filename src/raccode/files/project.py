"""The files of a repository for the rules of files/api.py: the list of paths, their kinds and the parsed content.
Python 3.10+, needs PyYAML.

    project = ProjectFiles(root)
    project.compose_files()             # paths of a kind
    project.yaml("compose.yml")         # parsed file, None when it cannot be read (the reason is in project.unread)
    project.may_exist("app/main.py")    # False only when nothing can put the file there
"""
import bisect
import os
import posixpath
import re
import subprocess
import weakref

from raccode.files import docker as files_docker
from raccode.files import manifests as files_manifests
from raccode.files import yaml as files_yaml
from raccode.files.kinds import (
    GITLAB_FILE, KINDS, NOT_DOCKERFILE, SHELL_FILE, SKIPPED_PATH, WORKFLOW, is_configuration_file,
)
from raccode.own_report import without_reports
from raccode.runtime import ops_areas

GIT_TIMEOUT_SECONDS = 60
ANY_NAME = "any-file-of-this-folder"   # stands for every file below a folder: no pattern of .gitignore names it by chance
MAXIMUM_FILE_SIZE = 3_000_000
SEARCHED_BLOCK_SIZE = 500_000   # a search holds at most twice as much of a file at a time
NAMES_FOR_GIT_GREP = 60
ANSIBLE_FILE = re.compile(r"(?:^|/)(?:roles|playbooks|tasks|handlers|group_vars|host_vars)/.*\.ya?ml\Z")
PROGRAM_MASKS = ("*.py", "*.js", "*.mjs", "*.cjs", "*.ts", "*.go", "*.rs", "*.rb")
COMPOSE_KEYS = ("services", "include", "volumes", "networks", "secrets", "configs")


class Finding:
    """One problem. related: other places the rule compared, [(path, line)]: a change there can cause it too."""

    __slots__ = ("code", "sub_rule", "path", "line", "message", "fix", "related")

    def __init__(self, code, sub_rule, path, line, message, fix="", related=()):
        self.code = code
        self.sub_rule = sub_rule
        self.path = path
        self.line = line
        self.message = message
        self.fix = fix
        self.related = tuple(related)

    def key(self):
        return (self.path, self.line, self.code, self.sub_rule, self.message)

    def __repr__(self):
        return f"{self.path}:{self.line}: {self.code}/{self.sub_rule}: {self.message}"


def join(*parts):
    """A clean path from the repository root; None for a path that leaves the repository."""
    path = posixpath.normpath(posixpath.join(*[part for part in parts if part] or ["."]))
    if path == ".":
        return ""
    return None if path.startswith(("..", "/")) else path


def text_blocks(path):
    """The text of a file in blocks of whole lines (a data file in one line of megabytes comes in pieces).
    Nothing for a binary file, a link, a folder and a file that is gone."""
    try:
        if os.path.islink(path):   # the text stands under the path of the file itself
            return
        with open(path, "rb") as file:
            if b"\0" in file.read(8000):   # the sign git takes for a binary file
                return
            file.seek(0)
            while block := file.read(SEARCHED_BLOCK_SIZE):
                block += file.readline(SEARCHED_BLOCK_SIZE)
                while block[-1:].isalnum() or block[-1:] == b"_":   # the piece of a long line ends inside a name
                    more = file.read(1)
                    if not more:
                        break
                    block += more
                yield block.decode("utf-8", "replace")
    except OSError:
        return


class IgnoredPaths:
    """git check-ignore as one process that answers path after path. A process per path costs most of the time of a big
    repository, above all on Windows, where a start takes tens of milliseconds."""

    def __init__(self, root, environment=None):
        self.root = root
        self.environment = {**(os.environ if environment is None else environment), "GIT_FLUSH": "1"}   # with 0 both sides wait
        self.stop = None

    def _start(self):
        process = subprocess.Popen(["git", "-c", "core.quotepath=off", "-C", self.root, "check-ignore", "--no-index", "--stdin", "--verbose",
                                    "--non-matching"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   env=self.environment)
        self.process = process
        self.stop = weakref.finalize(self, end_process, process)   # an open process keeps the folder locked on Windows

    def has(self, path):
        """git ignores the path. False also when git refuses it: outside the repository, in a submodule, behind a link."""
        if "\n" in path or path.startswith('"'):   # git reads such a line as a quoted name
            path = '"' + path.replace("\\", r"\\").replace('"', r'\"').replace("\n", r"\n") + '"'
        try:
            if self.stop is None:
                self._start()
            self.process.stdin.write(os.fsencode(path) + b"\n")
            self.process.stdin.flush()
            answer = self.process.stdout.readline()
        except OSError:
            answer = b""
        if not answer:   # git has stopped at this path, the next one gets a new process
            self.close()
            return False
        source = re.match(rb".+?:\d+:(!?)", answer)   # "!pattern" takes the path back
        return not answer.startswith(b"::\t") and source is not None and not source.group(1)

    def close(self):
        if self.stop is not None:
            self.stop()
            self.stop = None


def end_process(process):
    for stream in (process.stdin, process.stdout):
        try:
            stream.close()
        except OSError:
            pass   # git has ended before
    try:
        process.wait(timeout=GIT_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


class ProjectFiles:
    """root: the folder of the repository. files: its paths from the root; without them git gives the tracked files and
    the new ones that are not ignored."""

    def __init__(self, root, files=None):
        self.root = os.path.abspath(root)
        self.files = sorted(files if files is not None else self._git_files())
        self.file_set = frozenset(self.files)
        folders = {""}
        for path in self.files:
            folder = path.rpartition("/")[0]
            while folder not in folders:
                folders.add(folder)
                folder = folder.rpartition("/")[0]
        self.folders = frozenset(folders)
        self.unread = []   # (path, line, reason)
        self._texts = {}
        self._parsed = {}
        self._ignored = {}
        self._ignored_paths = None
        self._kinds = {}
        self._named = {}
        self._not_searched = None
        self.submodules = self._submodules()

    # -- paths ---------------------------------------------------------------------------------------------------------

    def git(self, *arguments, given=None):
        try:
            result = subprocess.run(["git", "-c", "core.quotepath=off", "-C", self.root, *without_reports(arguments)], capture_output=True,
                                    input=given, timeout=GIT_TIMEOUT_SECONDS, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return ""
        return result.stdout.decode("utf-8", "replace")

    def _git_files(self):
        found = set(self.git("ls-files", "-co", "--exclude-standard", "-z").split("\0"))
        found.difference_update(self.git("ls-files", "-d", "-z").split("\0"))
        found.discard("")
        return found

    def _submodules(self):
        text = self.text(".gitmodules") if ".gitmodules" in self.file_set else ""
        return tuple(match.group(1).strip() for match in re.finditer(r"^\s*path\s*=\s*(.+)$", text or "", re.MULTILINE))

    def is_file(self, path):
        return path in self.file_set

    def is_folder(self, path):
        return path in self.folders

    def exists(self, path):
        return path is not None and (path in self.file_set or path in self.folders)

    def may_exist(self, path):
        """The path is in the repository, on the disk, inside a submodule or a link, or git ignores it (something makes
        it later). False: the file is missing and nothing says that it is generated."""
        if path is None or self.exists(path):
            return True
        if any(path == module or path.startswith(module + "/") for module in self.submodules):
            return True
        if os.path.lexists(os.path.join(self.root, path)):
            return True
        parts = path.split("/")
        for count in range(1, len(parts)):
            parent = "/".join(parts[:count])
            if parent in self.file_set:   # a link to a folder
                return True
        return self.is_ignored(path)

    def is_ignored(self, path):
        """git would ignore this path, as a file or as a folder."""
        if path not in self._ignored:
            if self._ignored_paths is None:
                self._ignored_paths = self.ignored_paths()
            self._ignored[path] = self._ignored_paths.has(path) or self._ignored_paths.has(f"{path}/{ANY_NAME}")
        return self._ignored[path]

    def close(self):
        """Ends the git process; a later question starts a new one."""
        if self._ignored_paths is not None:
            self._ignored_paths.close()

    def ignored_paths(self):
        return IgnoredPaths(self.root)

    def text_blocks(self, path):
        return text_blocks(os.path.join(self.root, path))

    def program_lines(self, name):
        """The lines with this name in the programs of the repository (not scripts, documents or configs)."""
        if name not in self._named:
            self._named[name] = self.git("grep", "-hwF", "--untracked", "-e", name, "--", *PROGRAM_MASKS).splitlines()
        return self._named[name]

    def lines_with(self, names):
        """(path, line, the names in it) for each line of a text file that has one of the names as a whole word. git grep
        for a few names; for hundreds of them it needs ten times as long as one pass over the files, which keeps nothing."""
        wanted = frozenset(names)
        words = re.compile(r"\w+")
        if len(wanted) <= NAMES_FOR_GIT_GREP:
            rows = self.git("grep", "-IwF", "--untracked", "--null", *(word for name in sorted(wanted) for word in ("-e", name))) if wanted else ""
            for row in rows.split("\n"):
                path, _separator, line = row.partition("\0")
                inside = wanted.intersection(words.findall(line))
                if inside:
                    yield path, line, inside
        for path in self.files if len(wanted) > NAMES_FOR_GIT_GREP else self.not_searched_by_git() if wanted else ():
            for text in self.text_blocks(path):
                if not wanted.isdisjoint(words.findall(text)):
                    for line in text.split("\n"):
                        inside = wanted.intersection(words.findall(line))
                        if inside:
                            yield path, line, inside

    def not_searched_by_git(self):
        """The text files git grep leaves out: in the repository although .gitignore names them (.env.example next to
        .env*), and those .gitattributes takes out of the diff."""
        if self._not_searched is None:
            found = set(self.git("ls-files", "-ci", "--exclude-standard", "-z").split("\0"))
            fields = self.git("check-attr", "-z", "--stdin", "diff", given=os.fsencode("\0".join(self.files))).split("\0")
            found.update(path for path, value in zip(fields[::3], fields[2::3]) if value == "unset")   # path, attribute, value
            self._not_searched = sorted(self.file_set.intersection(found))
        return self._not_searched

    def under(self, folder):
        """The files below a folder ("" is the root)."""
        if not folder:
            return self.files
        first = bisect.bisect_left(self.files, folder + "/")
        last = bisect.bisect_left(self.files, folder + "0")   # "0" is the character after "/"
        return self.files[first:last]

    def of_kind(self, kind):
        if kind not in self._kinds:
            pattern = KINDS[kind]
            found = [path for path in self.files if pattern.search(path) and not SKIPPED_PATH.search(path)]
            if kind == "dockerfile":
                found = [path for path in found if not NOT_DOCKERFILE.search(path)]
            elif kind == "compose":
                found = [path for path in self.files if not SKIPPED_PATH.search(path) and (
                    self._is_compose(path) if pattern.search(path) else self._has_services(path))]
            elif kind == "action":
                found = [path for path in found if self._has_top_key(path, "runs")]
            self._kinds[kind] = found
        return self._kinds[kind]

    def _is_compose(self, path):
        documents = self.yaml(path)
        return bool(documents) and documents[0].is_mapping and any(
            documents[0].get(key) is not None for key in COMPOSE_KEYS)

    def _has_services(self, path):
        """A compose file with a name of its own: its services: are containers."""
        if not path.endswith((".yml", ".yaml")) or WORKFLOW.search(path) or GITLAB_FILE.search(path):
            return False
        if not re.search(r"^services:[ \t]*(?:#.*)?$", self.text(path) or "", re.MULTILINE):
            return False
        documents = self.yaml(path)
        services = documents[0].get("services") if documents and documents[0].is_mapping else None
        if services is None or not services.is_mapping or documents[0].get("kind") is not None:
            return False
        values = [value for _key, value in services.pairs()]
        return bool(values) and all(value.is_mapping for value in values) and any(
            value.get("image") is not None or value.get("build") is not None for value in values)

    def _has_top_key(self, path, key):
        documents = self.yaml(path)
        return bool(documents) and documents[0].get(key) is not None

    # -- content -------------------------------------------------------------------------------------------------------

    def read(self, path):
        """The text of a file, None for a missing one; OSError or ValueError when it is there and cannot be read."""
        full_path = os.path.join(self.root, path)
        if not os.path.isfile(full_path):
            return None
        if os.path.getsize(full_path) > MAXIMUM_FILE_SIZE:
            raise ValueError(f"larger than {MAXIMUM_FILE_SIZE // 1_000_000} MB")
        with open(full_path, encoding="utf-8", newline="") as source:
            return source.read()

    def text(self, path):
        """The text of a file; None for a binary, a very big or a missing file. A file the rules read by its kind is
        named in unread then: nobody shall take the silence for a check."""
        if path not in self._texts:
            try:
                self._texts[path] = self.read(path)
            except (OSError, ValueError) as error:
                self._texts[path] = None
                if (is_configuration_file(path) or SHELL_FILE.search(path) or ops_areas() and ANSIBLE_FILE.search(path)) and not SKIPPED_PATH.search(path):
                    reason = "not UTF-8 text" if isinstance(error, UnicodeDecodeError) else getattr(error, "strerror", None) or str(error)
                    self.unread.append((path, 0, reason))
        return self._texts[path]

    def lines(self, path):
        return (self.text(path) or "").splitlines()

    def _read(self, kind, path, reader, errors):
        if (kind, path) not in self._parsed:
            text = self.text(path)
            value = None
            if text is not None:
                try:
                    value = reader(text)
                except errors as error:
                    self.unread.append((path, error.line, error.reason))
            self._parsed[(kind, path)] = value
        return self._parsed[(kind, path)]

    def yaml(self, path):
        return self._read("yaml", path, files_yaml.read_yaml, files_yaml.YamlError)

    def yaml_document(self, path):
        """The first document when it is a mapping, else None."""
        documents = self.yaml(path)
        return documents[0] if documents and documents[0].is_mapping else None

    def dockerfile(self, path):
        return self._read("dockerfile", path, files_docker.read_dockerfile, files_docker.DockerfileError)

    def dockerignore(self, path):
        return self._read("dockerignore", path, files_docker.read_dockerignore, ())

    def json(self, path):
        return self._read("json", path, files_manifests.read_json, files_manifests.ManifestError)

    def toml(self, path):
        return self._read("toml", path, files_manifests.read_toml, files_manifests.ManifestError)

    def requirements(self, path):
        return self._read("requirements", path, files_manifests.read_requirements, ())

    def env(self, path):
        return self._read("env", path, files_manifests.read_env, ())

    def makefile(self, path):
        return self._read("makefile", path, files_manifests.read_makefile, ())

    def nginx(self, path):
        return self._read("nginx", path, files_manifests.read_nginx, files_manifests.ManifestError)
