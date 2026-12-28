"""UNKNOWN_MEMBER/dotted-path: a text names a module, a function or a class of the project by its path, and nothing stands there.

    CELERY_BEAT_SCHEDULE = {"sync": {"task": "shop.tasks.sync_orders", "schedule": 60}}     # shop/tasks.py has no sync_orders

A wrong import stops the program at once; a wrong text fails when the worker starts, or never says anything: beat sends the task, the worker does not know it.
Only paths whose first part is a package of the project are judged, those of a library cannot be seen from here."""
import re

from raccode.core import CHECK, is_silent_rule, is_skipped_path, is_test_file, is_whole_project, sub_rule_of
from raccode.model import base
from raccode.rules.lost_names import python_files_of_branch
from raccode.shared import project_model
from raccode.syntax import ast

LISTS_OF_PATHS = {"INSTALLED_APPS", "MIDDLEWARE", "AUTHENTICATION_BACKENDS", "CELERY_IMPORTS", "CELERY_INCLUDE", "DEFAULT_AUTHENTICATION_CLASSES", "DEFAULT_PERMISSION_CLASSES",
                  "DEFAULT_RENDERER_CLASSES", "DEFAULT_PARSER_CLASSES", "DEFAULT_THROTTLE_CLASSES", "DEFAULT_FILTER_BACKENDS", "context_processors"}
ONE_PATH = {"ROOT_URLCONF", "WSGI_APPLICATION", "ASGI_APPLICATION", "DEFAULT_PAGINATION_CLASS", "EXCEPTION_HANDLER", "DEFAULT_SCHEMA_CLASS"}
LOAD_BY_TEXT = {"import_string"}   # import_module() is how optional parts are loaded: a compiled module, an extension somebody adds
LISTS_OF_CELERY = {"include", "imports"}
DOTTED = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+")
COMMENT_LINE = re.compile(r"^[ \t]*#.*$", re.MULTILINE)
SETS_PATHS = re.compile("|".join(sorted(LISTS_OF_PATHS | ONE_PATH)) + r"|[Cc]elery|schedule|import_string")
MAKES_NAMES = re.compile(r"\bname\s*=\s*(?:f[\"']|[\"'][^\"']*[\"']\s*(?:%|\+|\.format)|[A-Za-z_])|gen_task_name|__getattr__")
FOLDER_OF_EXAMPLES = re.compile(r"(^|/)(?:\.|(?:examples?|templates?|assets|docs?|skills|tests?[_-][^/]*|[^/]*[_-]tests?)/)")   # a project made for the tests of a library is never served


def check_dotted_paths(changed_lines_by_file, base_commit, findings):
    if is_silent_rule("UNKNOWN_MEMBER/dotted-path"):
        return
    model = project_model()
    paths, whole = DottedPaths(model), is_whole_project(base_commit)
    touched = set() if whole or not base_commit else set(python_files_of_branch(base_commit))
    for file in sorted({file for word in ("schedule", *LOAD_BY_TEXT, "include", "imports", *LISTS_OF_PATHS, *ONE_PATH) for file in model.files_with(word)}):
        if is_test_file(file) or is_skipped_path(file) or FOLDER_OF_EXAMPLES.search(file) or not SETS_PATHS.search(model.source(file)):
            continue
        for line, text, missing, home in paths.wrong_in(file):
            # the branch deleted, moved or changed the module: the text it forgot counts as its own
            if line in changed_lines_by_file.get(file, ()) or home in touched:
                findings.add(CHECK, file, line, "UNKNOWN_MEMBER", "`{}`: {}".format(text, missing), "write the path of the thing that exists, or delete the entry",
                             sub_rule=sub_rule_of("UNKNOWN_MEMBER", "dotted-path"))


class DottedPaths:
    def __init__(self, model):
        self.model = model
        self.ends, self.packages = set(), set()   # a repository of several programs has several roots: any end of a path may be a module
        for file in model.files:
            parts = re.sub(r"(?:/__init__)?\.py\Z", "", file).split("/")
            for last in range(1, len(parts) + 1):
                self.ends.update("/".join(parts[first:last]) for first in range(last))
            self.packages.update(parts[-2:-1])   # a folder with a module right in it
        imported = {tuple(module.split(".")[:2]) for file in model.files for module in model.project.summary(file)["m"] if "." in module}
        self.packages -= {first for first, second in imported if first + "/" + second not in self.ends}   # shop/django/: django is the library all the same

    def wrong_in(self, file):
        """(line, text, what is missing, the file it should stand in)"""
        for node in base.all_nodes(self.model.tree(file)) if self.model.tree(file) is not None else ():
            for kind, item in paths_written_in(node):
                text = base.constant_value(item)
                if isinstance(text, str) and DOTTED.fullmatch(text) and text.split(".")[0] in self.packages:
                    if kind == "loaded" and "Import" in self.model.source(file):   # except ImportError: the module may be missing
                        continue
                    found = self._missing_task(file, text) if kind == "task" else self._missing(text)
                    if found is not None:
                        yield (item.lineno, text, *found)

    def _code(self, file):
        return COMMENT_LINE.sub("", self.model.source(file))   # a task that was commented out is no task

    def _missing(self, text):
        path = text.replace(".", "/")
        folder, _, name = path.rpartition("/")
        if path in self.ends:
            return None
        homes = [file for file in self.model.files if ("/" + file).endswith(("/" + folder + ".py", "/" + folder + "/__init__.py"))]
        if not homes:
            above = folder.rpartition("/")[0]
            return None if above in self.ends and name[:1].isupper() and folder.rpartition("/")[2][:1].isupper() else ("the project has no module `{}`".format(folder.replace("/", ".")), folder + ".py")
        if any(re.search(r"\b{}\b|import \*|__getattr__|globals\(\)".format(re.escape(name)), self._code(home)) for home in homes):
            return None
        return "`{}` has no `{}`".format(homes[0], name), homes[0]

    def _missing_task(self, file, text):
        """A task has a name of its own: @shared_task(name="orders.sync"), or the path of its function."""
        found, name = self._missing(text), text.rpartition(".")[2]
        if found is None:
            return None
        written = re.compile(r"\b(?:def|class)\s+{0}\b|\b{0}\s*=|[\"']{1}[\"']".format(re.escape(name), re.escape(text)))
        for other in self.model.files_with(name):
            source = self._code(other)
            if written.search(source if other != file else re.sub(r"[\"']{}[\"']".format(re.escape(text)), "", source)):
                return None
        if any(MAKES_NAMES.search(call) for other in self.model.files_with("task") for call in re.findall(r"task\(([^)]*)\)|(gen_task_name)", self.model.source(other)) for call in call):
            return None
        return "no task has this name, and " + found[0], found[1]


def paths_written_in(node):
    """(kind, the text) of the places Django and Celery take a path from."""
    pairs = []
    if isinstance(node, ast.Call) and node.args and base.last_part(base.dotted_text(node.func) or "") in LOAD_BY_TEXT:
        yield "loaded", node.args[0]
        return
    if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        pairs = [(base.last_part(base.dotted_text(target) or ""), node.value) for target in targets]
    elif isinstance(node, ast.Dict):
        keys = {base.constant_value(key): value for key, value in zip(node.keys, node.values) if key is not None}
        pairs = [(key, value) for key, value in keys.items() if isinstance(key, str)]
        if "task" in keys and "schedule" in keys:
            yield "task", keys["task"]
    elif isinstance(node, ast.Call) and base.last_part(base.dotted_text(node.func) or "") == "Celery":
        pairs = [(word.arg, word.value) for word in node.keywords if word.arg in LISTS_OF_CELERY]
        for _, value in pairs:
            yield from (("path", item) for item in getattr(value, "elts", ()))
        return
    for name, value in pairs:
        if name in ONE_PATH:
            yield "path", value
        elif name in LISTS_OF_PATHS:
            for part in ast.walk(value) if value is not None else ():
                yield from (("path", item) for item in (part.elts if isinstance(part, (ast.List, ast.Tuple)) else ()))
