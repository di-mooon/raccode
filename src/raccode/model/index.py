"""Files of a project: list, parsed trees, a short summary of each file with a cache, and which file
a dotted module name means. Part of the project model (model/api.py)."""
import ast
import collections
import contextlib
import functools
import gc
import hashlib
import json
import os
import re
import subprocess
import sys
import sysconfig
import threading
import warnings

from raccode.diffs import plain_names
from raccode.runtime import source_hash
from raccode.model.added_folders import folder_of_steps, folders_of_settings, steps_of_added_folders
from raccode.model.base import FUNCTION_NODES, child_blocks, dotted_text, is_test_path, string_elements, target_names
from raccode.own_report import without_reports
from raccode.processes import Pool, Worker
from raccode.source import files_without_room, is_out_of_memory, parse_source, read_in_room

SUMMARY_VERSION = 8
TEXT_PER_MEGABYTE = 16_000   # characters of code whose tree, with what is noted at its nodes, takes a megabyte
WORD = re.compile(r"\w+")
WORDS_ONE_BY_ONE = 60
BIG_PROJECT_BYTES, LEAST_SHARE = 20 << 20, .25   # beyond that size what a process keeps shrinks: several of them learn the project side by side
SUMMARY_WORKERS = 4
KEPT_TEXT = 3_000_000   # characters: the trees of a middle-sized project stay loaded, about 200 MB
VISITED_TEXT = 2_000_000   # characters: of the files that the last searches went through, about 130 MB more
SKIPPED_FOLDERS = {".git", ".hg", ".venv", "venv", "node_modules", "__pycache__", ".tox", ".nox", ".mypy_cache", "site-packages"}
IMPORT_PATTERN = re.compile(r"^[ \t]*(?:from[ \t]+([A-Za-z_][\w.]*)[ \t]+import\b|import[ \t]+([A-Za-z_][\w., \t]*))", re.M)
STORED_PATTERN = re.compile(r"(?<!\bself)\.([A-Za-z_]\w*)\s*(?::[^=\n]+|[-+*/|&%^@]|//|\*\*)?=(?!=)")
# a.x, a.y = 1, 2; with f() as a.x; for a.x in items. More names than there are only cost a look at the file
ALSO_STORED_PATTERN = re.compile(r"(?<!\bself)\.([A-Za-z_]\w*)[ \t]*(?=[,)\]][^=\n(]{0,200}=(?!=)|in\b)|\bas[ \t]+\(?[\w.]+\.([A-Za-z_]\w*)")
CALLED_PATTERN = re.compile(r"(?<!\bdef )(?<!\bclass )\b([^\W\d]\w*)(?:[\s\\)]|#[^\n]*\n)*\(")
RENAMED_PATTERN = re.compile(r"\b([A-Za-z_]\w*)[ \t]+as[ \t]+([A-Za-z_]\w*)")
FALLBACK, CONDITIONAL = 1, 2   # flags of a top-level name: a second choice (except ImportError), one of several branches
# a project file with the name of a popular library next to the code that imports the library (app/celery.py)
LIBRARY_NAMES = {
    "aiohttp", "alembic", "anthropic", "attr", "attrs", "boto3", "botocore", "bs4", "celery", "channels", "click", "cryptography",
    "django", "django_filters", "django_redis", "docker", "elasticsearch", "factory", "faker", "fastapi", "flask", "geoip2", "google",
    "graphene", "gunicorn", "httpx", "jinja2", "jose", "jsonschema", "jwt", "kombu", "kubernetes", "ldap", "langchain", "loguru",
    "markdown", "marshmallow", "matplotlib", "minio", "mock", "numpy", "oauthlib", "openai", "opentelemetry", "pandas", "passlib",
    "PIL", "prometheus_client", "psutil", "psycopg", "psycopg2", "pydantic", "pymongo", "pytest", "redis", "requests", "rest_framework",
    "rich", "rq", "scipy", "sentry_sdk", "setuptools", "six", "slack_sdk", "social_core", "social_django", "sqlalchemy", "sqlmodel",
    "starlette", "storages", "stripe", "structlog", "tenacity", "toml", "torch", "tqdm", "transformers", "twilio", "typer",
    "typing_extensions", "urllib3", "uvicorn", "websockets", "yaml"}


def run_git(root, arguments):
    try:
        done = subprocess.run(["git", "-c", "core.quotepath=off"] + without_reports(arguments), cwd=root, capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return plain_names(["git", *arguments], done.stdout.decode("utf-8", "replace")) if done.returncode == 0 else None


def list_python_files(root):
    listed = run_git(root, ["ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "*.py"])
    if listed is not None:
        found = [path for path in listed.split("\0") if path]
    else:
        found = []
        for folder, folders, names in os.walk(root):
            folders[:] = [name for name in folders if name not in SKIPPED_FOLDERS]
            found.extend(os.path.relpath(os.path.join(folder, name), root).replace(os.sep, "/")
                         for name in names if name.endswith(".py"))
    return sorted({path for path in found if not SKIPPED_FOLDERS.intersection(path.split("/")[:-1])})


def parse_text(text):
    """Tree of a source text or None: not Python 3, a template, too deep for the parser."""
    collecting = gc.isenabled()
    gc.disable()   # millions of small nodes: the collector would run again and again and free nothing
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return parse_source(text)
    except MemoryError as error:
        if is_out_of_memory(text, error):
            raise
        return None
    except (SyntaxError, ValueError, RecursionError):
        return None
    finally:
        if collecting:
            gc.enable()


# ---------- summary of one file ----------

def has_word(text, word):
    """The word stands in the text as a whole. str.find is ten times as fast here as a pattern with a look behind."""
    start = text.find(word)
    while start >= 0:
        end = start + len(word)
        if not is_word_character(text[start - 1:start]) and not is_word_character(text[end:end + 1]):
            return True
        start = text.find(word, start + 1)
    return False


def is_word_character(character):
    return character.isalnum() or character == "_"


def is_type_checking(test):
    return (dotted_text(test) or "").rsplit(".", 1)[-1] == "TYPE_CHECKING"


def summarize(tree, text):
    """What other files need to know about a file, as plain JSON data:
    n: {name: [[kind, line, data, flags], ...]} top-level names; kind i import [module, attribute, level], c class,
       f function, v value (data: dotted text of the value or None; "None" for the constant None)
    s: [[module, level]] star imports; a: __all__ or None
    c: {qualified name: [line, [base text | None], metaclass, [decorator text], [member names]]}
    m: absolute modules imported anywhere in the file, functions included
    o: names of attributes set on another object than self: order.total = 1
    t: [[module, attribute or None, level, maybe]] of the imports that run when the module is loaded; maybe: under a condition or in a try
    r: {name: [other name]} of `import name as other` anywhere in the file
    k: names that stand before a parenthesis: a file without the name there has no call of it
    p: folders the file puts on sys.path, as steps from the file (model/added_folders.py)"""
    names, stars, classes, loaded = {}, [], {}, []
    exported = [None]

    def add(name, kind, line, data, flags):
        names.setdefault(name, []).append([kind, line, data, flags])

    def load(statement, maybe=False):
        """The import runs when the module is loaded."""
        plain = isinstance(statement, ast.Import)
        loaded.extend([alias.name, None, 0, maybe] if plain else [statement.module or "", alias.name, statement.level, maybe] for alias in statement.names)

    def visit_class(node, prefix):
        members = []

        def collect(block, maybe=False):
            for statement in block:
                if isinstance(statement, FUNCTION_NODES):
                    members.append(statement.name)
                elif isinstance(statement, ast.ClassDef):
                    members.append(statement.name)
                    visit_class(statement, qualified + ".")
                elif isinstance(statement, ast.Assign):
                    for target in statement.targets:
                        members.extend(target_names(target))
                elif isinstance(statement, ast.AnnAssign):
                    members.extend(target_names(statement.target))
                elif isinstance(statement, (ast.Import, ast.ImportFrom)):
                    load(statement, maybe)
                for _field, child in child_blocks(statement) if not isinstance(statement, FUNCTION_NODES + (ast.ClassDef,)) else ():
                    for part in child:
                        collect(part.body if not isinstance(part, ast.stmt) else [part], True)

        qualified = prefix + node.name
        collect(node.body)
        metaclass = next((dotted_text(keyword.value) for keyword in node.keywords if keyword.arg == "metaclass"), None)
        bases = [dotted_text(base.value if isinstance(base, ast.Subscript) else base) for base in node.bases]
        decorators = [dotted_text(item.func if isinstance(item, ast.Call) else item) for item in node.decorator_list]
        classes[qualified] = [node.lineno, bases, metaclass, decorators, members]

    def visit(block, flags, runs=True, maybe=False):
        for statement in block:
            if isinstance(statement, ast.Import):
                if runs:
                    load(statement, maybe)
                for alias in statement.names:
                    module = alias.name if alias.asname else alias.name.split(".")[0]
                    add(alias.asname or module, "i", statement.lineno, [module, None, 0], flags)
            elif isinstance(statement, ast.ImportFrom):
                if runs:
                    load(statement, maybe)
                for alias in statement.names:
                    if alias.name == "*":
                        stars.append([statement.module or "", statement.level])
                    else:
                        add(alias.asname or alias.name, "i", statement.lineno,
                            [statement.module or "", alias.name, statement.level], flags)
            elif isinstance(statement, FUNCTION_NODES):
                add(statement.name, "f", statement.lineno, None, flags)
            elif isinstance(statement, ast.ClassDef):
                add(statement.name, "c", statement.lineno, None, flags)
                visit_class(statement, "")
            elif isinstance(statement, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
                value = statement.value
                data = "None" if isinstance(value, ast.Constant) and value.value is None else dotted_text(value)
                for target in targets:
                    for name in target_names(target):
                        add(name, "v", statement.lineno, data if isinstance(target, ast.Name) else None, flags)
                    if isinstance(target, ast.Name) and target.id == "__all__":
                        listed = string_elements(value) if value is not None else None
                        exported[0] = (exported[0] or []) + listed if listed is not None and exported[0] != "?" else "?"
            elif type(statement).__name__ == "TypeAlias":   # type Row = dict[str, int], Python 3.12
                add(statement.name.id, "v", statement.lineno, dotted_text(statement.value), flags)
            elif isinstance(statement, ast.If):
                if is_type_checking(statement.test):
                    visit(statement.body, flags, False)
                    visit(statement.orelse, flags | FALLBACK, runs, maybe)
                else:
                    main = isinstance(statement.test, ast.Compare) and dotted_text(statement.test.left) == "__name__"
                    never = isinstance(statement.test, ast.Constant) and not statement.test.value
                    visit(statement.body, flags | CONDITIONAL, runs and not main and not never, True)
                    visit(statement.orelse, flags | CONDITIONAL, runs, maybe or not never)
            elif isinstance(statement, ast.Try) or type(statement).__name__ == "TryStar":
                visit(statement.body, flags, runs, maybe or bool(statement.handlers))
                visit(statement.orelse, flags, runs, maybe or bool(statement.handlers))
                for handler in statement.handlers:
                    visit(handler.body, flags | FALLBACK, runs, True)
                visit(statement.finalbody, flags, runs, maybe)
            elif isinstance(statement, (ast.For, ast.While, ast.With)):
                for name in target_names(statement.target) if isinstance(statement, ast.For) else ():
                    add(name, "v", statement.lineno, None, flags)
                visit(statement.body, flags, runs, True)

    visit(tree.body, 0)
    modules = set()
    for match in IMPORT_PATTERN.finditer(text):
        if match.group(1):
            modules.add(match.group(1))
        else:
            modules.update(part.split()[0] for part in match.group(2).split(",") if part.strip())
    renamed = {}
    for name, other in RENAMED_PATTERN.findall(text):
        if name != other:
            renamed.setdefault(name, []).append(other)
    stored = set(STORED_PATTERN.findall(text)) | {name for pair in ALSO_STORED_PATTERN.findall(text) for name in pair if name}
    return {"n": names, "s": stars, "a": exported[0] if exported[0] != "?" else None, "c": classes, "m": sorted(modules),
            "o": sorted(stored), "r": renamed, "t": loaded, "k": sorted(set(CALLED_PATTERN.findall(text))),
            "p": steps_of_added_folders(tree, text)}


EMPTY_SUMMARY = {"n": {}, "s": [], "a": None, "c": {}, "m": [], "o": [], "r": {}, "t": [], "k": [], "p": []}


# ---------- files with a cache ----------

class ProjectFiles:
    """Sources, trees and summaries of the project files. The cache holds summaries only: parsing a file is faster than
    loading its pickled tree."""

    def __init__(self, root, files=None, parse=None, cache_dir=None):
        self.root = os.path.abspath(str(root))
        self._files = sorted(path.replace(os.sep, "/") for path in files) if files is not None else None
        self._parse, self._cache_dir = parse, cache_dir
        self._trees, self._texts, self._summaries = {}, {}, None
        self._same_texts = {}   # a project that holds copies of itself has hundreds of files with one text
        self._with_word, self._all_words = {}, None   # {word: files}: of the words asked for, of every word
        self.touched, self._tree_text = set(), 0   # files asked for since the last relax(); length of the text behind the loaded trees

    @property
    def files(self):
        if self._files is None:
            self._files = list_python_files(self.root)
        return self._files

    def text(self, path):
        if path not in self._texts:
            try:
                with open(os.path.join(self.root, path), "rb") as handle:
                    content = handle.read()
            except OSError:
                content = b""
            text = decode(content)
            self._texts[path] = self._same_texts.setdefault(text, text)
        return self._texts[path]

    def tree(self, path):
        self.touched.add(path)
        if path not in self._trees:
            self._trees[path] = self._read_tree(path)
            self._tree_text += len(self.text(path))
        return self._trees[path]

    def _read_tree(self, path):
        return self._parse(path) if self._parse is not None else read_in_room(path, lambda: parse_text(self.text(path)))

    def files_with(self, word):
        """[path] of the files whose text has the whole word. A few words are looked for one by one, which takes a fortieth of the time and none
        of the memory of the table of all words; that table is made when many have been asked for."""
        found = self._with_word.get(word)
        if found is None and self._all_words is None and len(self._with_word) < WORDS_ONE_BY_ONE:
            found = self._with_word[word] = self._search(word)
        if found is None:
            if self._all_words is None:
                self._read_words()
            found = self._all_words.get(word, ())
        return found

    def _read_words(self):
        self._all_words = {}
        for path in self.files:
            for item in set(WORD.findall(self.text(path))):
                self._all_words.setdefault(item, []).append(path)

    def read_for_forks(self):
        """Texts, summaries and the table of words: in a giant project they are half a gigabyte, which the forks of this process then share."""
        if self.share < 1:
            self.summaries   # noqa: B018
            self._read_words()

    def _search(self, word):
        if not WORD.fullmatch(word):
            return ()
        return [path for path in self.files if has_word(self.text(path), word)]

    @property
    def loaded(self):
        return self._trees

    def forget(self, path):
        """Free the tree of a file. Its text stays: searches by text go through all files, and it is a hundredth of the tree."""
        if path in self._trees:
            self._tree_text -= len(self.text(path))
            del self._trees[path]

    @functools.cached_property
    def share(self):
        """What part of the trees a process may keep of what is allowed in a project of the usual size."""
        size = 0
        for path in self.files:
            with contextlib.suppress(OSError):
                size += os.path.getsize(os.path.join(self.root, path))
        return share_of_trees(size)

    @property
    def is_full(self):
        """More trees than a search through the whole project should leave behind."""
        return self._tree_text >= KEPT_TEXT * self.share

    @property
    def visited_text(self):
        return VISITED_TEXT * self.share

    def is_above(self, megabytes):
        return self._tree_text > megabytes * TEXT_PER_MEGABYTE * self.share

    def too_many(self, megabytes, keep):
        """Files whose trees go so that the others fit; those nobody asked for since the last time first."""
        allowed, left = megabytes * TEXT_PER_MEGABYTE * self.share, self._tree_text
        found = []
        for path in sorted((path for path in self._trees if path not in keep), key=lambda path: path in self.touched) if left > allowed else ():
            if left <= allowed / 2:   # room for the next questions
                break
            found.append(path)
            left -= len(self.text(path))
        self.touched = set()
        return found

    # ---- summaries ----
    def summary(self, path):
        return self.summaries.get(path, EMPTY_SUMMARY)

    @property
    def summaries(self):
        if self._summaries is None:
            self._summaries = self._load_summaries()
        return self._summaries

    def cache_path(self):
        if self._cache_dir is False:
            return None
        if self._cache_dir:
            folder = str(self._cache_dir)
        else:
            git_path = run_git(self.root, ["rev-parse", "--git-path", "rc-model"])
            if not git_path:
                return None
            folder = os.path.join(self.root, git_path.strip())
        # a model of a subfolder or of a file list has its own cache: two models do not overwrite each other
        scope = "" if self._files is None else "\n".join(self._files)
        name = hashlib.sha1("{}\n{}".format(self.root, scope).encode("utf-8", "replace")).hexdigest()[:16]
        return os.path.join(folder, "summaries-{}.json".format(name))

    def _summary_of(self, path):
        known = path in self._trees
        tree = self.tree(path)
        summary = summarize(tree, self.text(path)) if tree is not None else None
        if not known and self.is_full:   # parse, read, let go
            self.forget(path)
        return NO_ROOM if summary is None and path in files_without_room else summary   # a fork has its own list of them

    def _summarized(self, paths):
        """A summary for each path. In a giant project it takes a minute, so forks share it where this process can fork."""
        workers = min(SUMMARY_WORKERS, (os.cpu_count() or 1) - 1)
        if workers > 1 and sum(len(self.text(path)) for path in paths) >= BIG_PROJECT_BYTES and may_fork():
            size = -(-len(paths) // (workers * 8))
            _shared_with_forks[0] = self   # a fork has it already, a task would carry all texts with it
            try:
                pool = Pool(workers, functools.partial(Worker, summaries_in_fork))
                try:
                    tasks = [pool.submit(paths[start:start + size]) for start in range(0, len(paths), size)]
                    return [summary for task in tasks for summary in task.result()]
                finally:
                    pool.close()
            except RuntimeError:   # no processes here, or one was ended: read in this one
                pass
            finally:
                _shared_with_forks[0] = None
        return map(self._summary_of, paths)

    def _load_summaries(self):
        cache_path = self.cache_path()
        key = [SUMMARY_VERSION, sys.version_info[0], sys.version_info[1], source_hash("model.index")]
        cached = {}
        if cache_path:
            try:
                with open(cache_path, encoding="utf-8") as handle:
                    stored = json.load(handle)
                if stored.get("key") == key:
                    cached = stored["files"]
            except (OSError, ValueError, KeyError, AttributeError):
                cached = {}
        entries, changed = {}, False
        read, unread = {}, {}   # by the digest: a summary says nothing but what is in the text, files with one text share it
        for path in self.files:
            try:
                status = os.stat(os.path.join(self.root, path))
            except OSError:
                continue
            stamp = [status.st_size, status.st_mtime_ns]
            entry = cached.get(path)
            if entry is None or entry[0] != stamp:
                changed = True
                text = self.text(path)
                digest = hashlib.sha1(text.encode("utf-8", "surrogatepass")).hexdigest()
                if entry is not None and entry[1] == digest:   # a checkout changed the time, not the text
                    entry = [stamp, digest, entry[2]]
                else:
                    entry = [stamp, digest, None]
                    if digest not in read:
                        unread.setdefault(digest, path)
            if entry[2] is not None:
                entry[2] = read.setdefault(entry[1], entry[2])
            entries[path] = entry
        read.update(zip(unread, self._summarized(list(unread.values()))))
        without_room = {digest for digest, summary in read.items() if summary == NO_ROOM}
        files_without_room.update(unread[digest] for digest in without_room)
        for entry in entries.values():
            if entry[2] is None:
                entry[2] = read.get(entry[1])
        if cache_path and (changed or len(cached) != len(entries)):
            write_json(cache_path, {"key": key, "files": {path: entry for path, entry in entries.items() if entry[1] not in without_room}})
        return {path: entry[2] if entry[1] not in without_room and entry[2] else EMPTY_SUMMARY for path, entry in entries.items()}


_shared_with_forks = [None]
NO_ROOM = "no room"   # in place of a summary: not enough memory for this file


def summaries_in_fork(paths):
    return [_shared_with_forks[0]._summary_of(path) for path in paths]


def share_of_trees(size):
    return min(1, max(LEAST_SHARE, BIG_PROJECT_BYTES / max(1, size)))


def may_fork():
    """A fork of a process with threads can wait for ever, and a worker may not have workers of its own."""
    import multiprocessing

    return sys.platform.startswith("linux") and threading.active_count() == 1 and not multiprocessing.current_process().daemon


def decode(content):
    if content.startswith(b"\xef\xbb\xbf"):
        content = content[3:]
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        text = content.decode("latin-1")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def text_on_disk(path):
    """Text of a file met while walking the project; empty when it cannot be read: a link to nothing, no permission, gone meanwhile."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError:
        return ""


def write_json(path, data):
    """Written next to the target and renamed: a forked worker or a killed run never leaves half a file."""
    temporary = "{}.{}.tmp".format(path, os.getpid())
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(data, handle, separators=(",", ":"))
        os.replace(temporary, path)
    except OSError:
        try:
            os.remove(temporary)
        except OSError:
            pass


# ---------- which file a module name means ----------

class ModuleMap:
    """Dotted module name -> file or folder of the project. The folders the names start from are not declared anywhere
    (src/, a Django project folder on sys.path, several services in one repository), they are read from the imports."""

    def __init__(self, project_files):
        self.files = project_files
        self._entries = collections.defaultdict(list)   # last part -> [(parts, file or None, is package)]
        self._folders, self._packages = {}, set()   # {folder: itself}: folders lie hundreds deep in a project that holds copies of itself, each is kept once
        self._found, self._roots, self._names, self._by_name, self._tops = {}, None, {}, None, None
        self._added = self._asked = None
        words, last, folder_of_last = {}, None, ()
        for path in project_files.files:
            above, _slash, name = path[:-3].rpartition("/")
            if above != last:   # the files of a folder stand together
                last, folder_of_last = above, self._add_folder(tuple(words.setdefault(word, word) for word in above.split("/")) if above else ())
            folder = folder_of_last
            parts = (*folder, name)
            if parts[-1] == "__init__":
                self._packages.add(folder)
                if folder:
                    self._entries[folder[-1]].append((folder, path, True))
            else:
                self._entries[parts[-1]].append((parts, path, False))
        for folder in self._folders:
            if folder in self._packages:
                continue
            self._entries[folder[-1]].append((folder, None, True))
        self._stdlib_folder = sysconfig.get_paths().get("stdlib") or ""

    def _add_folder(self, folder):
        whole = folder
        while folder and folder not in self._folders:
            self._folders[folder] = folder
            folder = folder[:-1]
        return self._folders.get(whole, whole)

    def candidates(self, parts):
        """[(root folder, file, is package)] of the project modules that end with these parts."""
        count, kept = len(parts), self._folders
        return [(kept.get(root := entry[0][:len(entry[0]) - count], root), entry[1], entry[2]) for entry in self._entries.get(parts[-1], ())
                if entry[0][-count:] == parts]

    @property
    def roots(self):
        """{folder: weight}: how many files import a module of two or more parts that starts in the folder."""
        if self._roots is None:
            weights, matched = collections.Counter(), {}
            for path, summary in self.files.summaries.items():
                folder = tuple(path.split("/")[:-1])
                for module in summary["m"]:
                    if "." not in module:
                        continue
                    if module not in matched:
                        parts = tuple(module.split("."))
                        matched[module] = [root for root, _file, _package in self.candidates(parts) if not self.in_stdlib(parts)
                                           and not (root in self._packages and self._is_library(parts[0]))]
                    around = [root for root in matched[module] if folder[:len(root)] == root]
                    if around:   # the nearest folder around the importing file that has the module
                        plain = [root for root in around if root not in self._packages]
                        weights[max(plain or around, key=len)] += 1
                    else:
                        for root in matched[module]:
                            if root not in self._packages:
                                weights[root] += 1
            self._roots = weights
        return self._roots

    def is_library_name(self, parts):
        return parts[0] in LIBRARY_NAMES or self.in_stdlib(tuple(parts[:-1]))

    def in_stdlib(self, parts):
        if parts[0] not in sys.stdlib_module_names:
            return False
        if len(parts) == 1:
            return True
        path = os.path.join(self._stdlib_folder, *parts)
        return os.path.exists(path + ".py") or os.path.isdir(path) or not self.candidates(parts)

    def find(self, module, importing_file=None):
        """(file or None, folder parts or None) of an absolute module name; (None, None) when it is not in the project.
        A folder without __init__.py has no file."""
        own = importing_file is not None and bool(self.files.summaries.get(importing_file, EMPTY_SUMMARY).get("p"))
        asked_from = importing_file if own else importing_file.rpartition("/")[0] if importing_file else None
        kept = self._found.setdefault(asked_from, {})
        found = kept.get(module)
        if found is None:
            folder = tuple(importing_file.split("/")[:-1]) if importing_file else None
            parts = tuple(module.split("."))
            found = self._find(parts, folder)
            if found == (None, None) and parts[0] not in LIBRARY_NAMES and not self.in_stdlib(parts):
                found = self._find_in_added(parts, importing_file)
            kept[module] = found
        return found

    def added_folders(self, file):
        """Folders on sys.path by a line of this file."""
        return {folder_of_steps(steps, file) for steps in self.files.summaries.get(file, EMPTY_SUMMARY).get("p", ())} - {None}

    def _find_in_added(self, parts, importing_file):
        """The only module of this name in a folder that this file, else some file or the settings of the project, put on sys.path.
        A line of another file holds for the program that file starts: it does not turn a library into a folder of a package."""
        here = self.candidates(parts)
        if not here:
            return None, None
        if self._added is None:
            self._added = {folder for file, summary in self.files.summaries.items() if summary.get("p") for folder in self.added_folders(file)}
            root = getattr(self.files, "root", None)
            if root:
                self._added |= folders_of_settings(root, [(), *(folder for folder in self._folders if len(folder) <= 2)])
        own = self.added_folders(importing_file) if importing_file else ()
        folder = tuple(importing_file.split("/")[:-1]) if importing_file else None
        for added in (own, self._added):
            if added is not own and self._is_library(parts[0]):
                break
            found = [(path, root + parts) for root, path, _package in here if root in added and (added is own or not self._is_stranger(root, parts, path, folder))]
            if found:
                return found[0] if len(found) == 1 else (None, None)
        return None, None

    def _find(self, parts, folder):
        if self.in_stdlib(parts):
            return None, None
        single = len(parts) == 1
        ranked = []
        for root, path, _package in self.candidates(parts):
            in_package = root in self._packages
            around = folder is not None and folder[:len(root)] == root
            weight = self.roots.get(root, 0)
            if single and root and parts[0] in LIBRARY_NAMES or self._is_stranger(root, parts, path, folder):
                continue
            if in_package and (single and not weight or not around and not weight):
                continue   # name.py inside a package is «package.name», a bare name is a library
            if single and root and not in_package and not weight and folder != root:
                continue
            if single and not in_package and not weight and path is not None and self._used_as_package(root):
                continue
            shared = 0
            for left, right in zip(root, folder or ()):
                if left != right:
                    break
                shared += 1
            ranked.append(((path is None, not around, in_package, -shared, -weight, len(root)), root, path))
        if not ranked:
            return None, None
        if len(ranked) > 1:   # tests/shop/orders/__init__.py is empty, the names are in shop/orders.py
            hollow = {root for _rank, root, path in ranked if self._is_hollow(root, parts, path, folder)}
            near = any(root not in hollow and folder is not None and folder[:len(root)] == root for _rank, root, _path in ranked)
            ranked = [((root in hollow and (near or is_test_path("/".join((*root, *parts, "")))), *rank), root, path) for rank, root, path in ranked]
        ranked.sort(key=lambda item: item[0])
        if len(ranked) > 1 and ranked[0][0] == ranked[1][0]:
            return None, None
        _rank, root, path = ranked[0]
        return path, self._folders.get(root + parts, root + parts)

    def _is_stranger(self, root, parts, path, folder):
        """The module lies inside a package, and an absolute import of these parts means a library, not it: the library has the name of the folder,
        or a plain `from supabase import create_client` asks for names infra/supabase/ of the project does not have."""
        return root in self._packages and (self._is_library(parts[0]) or len(parts) == 1 and self._lacks_names(root, parts, path, folder)
                                           and self._lacks_names(root, parts, path, None))

    def _is_hollow(self, root, parts, path, folder):
        """A folder with nothing of its own, and what is asked for is not in it: tests/shop/orders/ next to shop/orders.py."""
        given = self.files.summaries.get(path) if path else None
        return (not path or path.endswith("/__init__.py") and given is not None and given is not EMPTY_SUMMARY and not given.get("n", True)) \
            and self._lacks_names(root, parts, path, folder)

    def _lacks_names(self, root, parts, path, folder):
        """Most of the names the files of a folder (None: of the project) import from a module called so are not in this one."""
        given = self.files.summaries.get(path, EMPTY_SUMMARY) if path else dict(EMPTY_SUMMARY)   # a folder without __init__.py has its modules only
        if given is EMPTY_SUMMARY:   # Python 2: nothing of the file is known
            return False
        if "n" not in given or given["s"] or "__getattr__" in given["n"] or "globals" in given["k"]:   # from .client import *: the names are not known here
            return False
        if self._asked is None:
            self._read_asked()
        names = self._asked.get((folder, ".".join(parts)), ())
        is_folder = not path or path.endswith("/__init__.py")
        missing = [name for name in names if name not in given["n"] and not (is_folder and self.at((*root, *parts, name)) != (None, None))]
        return 2 * len(missing) > len(names)

    def _read_asked(self):
        """{(folder or None for the project, module): names} of all `from module import name`."""
        self._asked = {}
        for path, summary in self.files.summaries.items():
            folder = tuple(path.split("/")[:-1])
            imports = [entry[2] for entries in summary.get("n", {}).values() for entry in entries if entry[0] == "i"] + [item[:3] for item in summary.get("t", ())]
            for module, name, level in imports:
                if not level and name not in (None, "*"):
                    self._asked.setdefault((None, module), set()).add(name)
                    self._asked.setdefault((folder, module), set()).add(name)

    def _is_library(self, top):
        """Most modules imported under this first name are not in the project: a package of the project with the name of a library
        (shop/graphql/ next to graphql-core) does not stand for the library."""
        if self._tops is None:
            self._tops = {}
            for module in {module for summary in self.files.summaries.values() for module in summary["m"] if "." in module}:
                counts = self._tops.setdefault(module.split(".")[0], [0, 0])
                counts[0 if self.candidates(tuple(module.split("."))) else 1] += 1
        inside, outside = self._tops.get(top, (0, 0))
        return outside > inside

    def counts_of(self, top):
        """(modules imported under this first name that the project has, those it does not have)."""
        self._is_library(top)
        return tuple(self._tops.get(top, (0, 0)))

    @property
    def packages(self):
        return self._packages

    def _used_as_package(self, folder):
        """Some import names a module inside the folder through the folder itself, so the folder is not on sys.path."""
        for count in range(1, len(folder) + 1):
            if self.roots.get(folder[:-count], 0):
                return True
        return False

    def relative(self, module, level, importing_file):
        """The same for `from ..module import`: by folders."""
        folder = tuple(importing_file.split("/")[:-1])
        if level - 1 > len(folder):
            return None, None
        base = folder[:len(folder) - (level - 1)]
        parts = base + tuple(part for part in module.split(".") if part)
        return self.at(parts)

    def at(self, parts):
        """(file, folder) of the module at this path from the root of the repository."""
        if parts in self._packages:
            return "/".join(parts + ("__init__.py",)), parts
        path = "/".join(parts) + ".py"
        if parts and any(entry[1] == path for entry in self._entries.get(parts[-1], ())):
            return path, parts
        if parts in self._folders or not parts:
            return None, parts
        return None, None

    # ---- names of files ----
    def name_of(self, path):
        """Dotted name of a project file the way the imports of the project spell it."""
        if path not in self._names:
            parts = tuple(path[:-3].split("/"))
            if parts[-1] == "__init__":
                parts = parts[:-1]
            self._names[path] = self.name_of_folder(parts)
        return self._names[path]

    def name_of_folder(self, parts):
        plain = 0   # the first folder with __init__.py starts the name
        while plain < len(parts) - 1 and parts[:plain + 1] not in self._packages:
            plain += 1
        best, weight = plain if any(parts[:count] in self._packages for count in range(1, len(parts) + 1)) else None, 0
        for count in range(len(parts)):
            seen = self.roots.get(parts[:count], 0)
            if seen > weight:
                best, weight = count, seen
        if best is None:
            best = len(parts) - 1 if len(parts) > 1 and parts[0] in ("src", "scripts", "bin") and len(parts) == 2 else 0
        return ".".join(parts[best:]) or ".".join(parts)

    def file_of(self, name):
        """File of a dotted name as name_of() gives it, else as an import from the root of the repository finds it."""
        if self._by_name is None:
            self._by_name = {}
            for path in self.files.files:
                self._by_name.setdefault(self.name_of(path), path)
        return self._by_name.get(name) or self.find(name)[0]
