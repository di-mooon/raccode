"""from shop.prices import total, where the project has no module shop/prices.py, or shop/prices.py has no name total: ImportError as soon as the file is loaded.

Speaks only of what lies below a package of the project: a first name the project does not have is a library. Silent about an import the author expects to
fail (try, a condition, TYPE_CHECKING), and about modules that something else may bring: a build step, a generator, a compiled extension, a submodule of git."""
import ast
import os
import re

from raccode.model.base import FUNCTION_NODES, all_nodes, child_blocks, dotted_text, is_test_path
from raccode.model.index import EMPTY_SUMMARY, is_type_checking, run_git, text_on_disk
from raccode.names.closed import MISSING, Answer
from raccode.names.queries import Hit

AT_LOAD, AS_SCRIPT, IN_FUNCTION = "load", "script", "function"
FAILS_WITH = {"ImportError", "ModuleNotFoundError", "Exception", "BaseException"}
OF_EVERY_MODULE = {"__file__", "__name__", "__doc__", "__path__", "__package__", "__spec__", "__loader__", "__dict__", "__builtins__", "__cached__", "__annotations__"}
FILLED_BY_CODE = re.compile(r"\b(?:globals|locals|vars)\(\)|\bexec\(|\bsys\.modules\b|\bsetattr\(|\b__getattr__\b|\b__path__\b|\blazy_\w+|\bLazy\w*\(")
OPENS_PACKAGE = re.compile(r"\b__path__\b|\bsys\.modules\b|\bextend_path\b|\bmeta_path\b|\b__getattr__\b|\bdeclare_namespace\b")
MADE_NAME = re.compile(r"(?:_pb2(?:_grpc)?|_pb|_grpc|_thrift|_generated|_gen|_version|_ui|_rc|_capnp|_fbs)$|^_?_?(?:version|build_info|about|gitversion|_version_)_?_?$")
TEMPLATE = re.compile(r"\{\{|\{%|\$\{|<%")
LISTS_PACKAGES = re.compile(r"(?:^|/)(?:[\w.-]*requirements?[\w.-]*\.(?:txt|in)|requirements/[\w.-]+\.(?:txt|in)|pyproject\.toml|setup\.(?:py|cfg)|Pipfile|tox\.ini|environment[\w.-]*\.ya?ml|conda[\w.-]*\.ya?ml)$", re.I)
LISTS = re.compile(r"\b(?:[\w-]*dependencies|install_requires|requires|tests_require|setup_requires)\s*=\s*\[((?:[^\[\]]|\[[^\]]*\])*)\]")   # dependencies = ["uvicorn[standard]", "redis"]
INDENTED = re.compile(r"^(?:install_requires|deps|requires|tests_require)[ \t]*=([^\n]*(?:\n[ \t]+[^\n]*)*)", re.M)   # setup.cfg, tox.ini
WITH_VERSION = re.compile(r"""^[ \t]*["']?([A-Za-z][\w.-]*)["']?[ \t]*=[ \t]*(?:["'][\^~<>=*\d]|\{[^}\n]*\b(?:version|git|path|extras|url)\b)|["']([A-Za-z][\w.-]*)(?:\[[^\]"']*\])?[ \t]*(?:[=~!<>]=|[<>@])""", re.M)
AT_START = re.compile(r"^[ \t]*(?:-[ \t]+)?[\"']?([A-Za-z][\w.-]*)", re.M)
QUOTED = re.compile(r"""["']([A-Za-z][\w.-]*)""")
OWN_NAME = re.compile(r"""^[ \t]*name[ \t]*=[ \t]*["']?([\w.-]+)""", re.M)
PINNED = re.compile(r"^[ \t]*([\w.-]+)(?:\[[^\]]*\])?[ \t]*==", re.M)
VERSIONED = re.compile(r"""["']([\w.-]+)(?:\[[^\]]*\])?[ \t]*[=~><]=?[ \t]*\d""")
FROM_FOLDER = re.compile(r"""^[ \t]*["']?([\w.-]+)["']?[ \t]*=[ \t]*\{[^}\n]*\b(?:workspace|path)\b""", re.M)   # shop-core = { workspace = true }
DEEPEST_STARS = 6
COMPILED = {".pyx", ".c", ".cc", ".cpp", ".cxx", ".rs", ".f90", ".f", ".go", ".swift", ".i"}


def imports_of(block, place=AT_LOAD):
    """(statement, when it runs) of the imports that nothing in the code expects to fail."""
    for statement in block:
        if isinstance(statement, (ast.Import, ast.ImportFrom)):
            yield statement, place
        elif isinstance(statement, FUNCTION_NODES):
            yield from imports_of(statement.body, IN_FUNCTION)
        elif isinstance(statement, ast.ClassDef):
            yield from imports_of(statement.body, place)
        elif isinstance(statement, ast.If):
            if is_type_checking(statement.test):
                yield from imports_of(statement.orelse, place)
            elif isinstance(statement.test, ast.Compare) and dotted_text(statement.test.left) == "__name__":
                yield from imports_of(statement.body, AS_SCRIPT)
            elif place == IN_FUNCTION:
                yield from imports_of(statement.body, place)
                yield from imports_of(statement.orelse, place)
        elif isinstance(statement, ast.Try) or type(statement).__name__ == "TryStar":
            if not any(may_catch(handler) for handler in statement.handlers):
                for part in (statement.body, statement.orelse, *(handler.body for handler in statement.handlers)):
                    yield from imports_of(part, place)
            yield from imports_of(statement.finalbody, place)
        elif isinstance(statement, (ast.With, ast.AsyncWith)):
            if not any("suppress" in ast.unparse(item.context_expr) or "raises" in ast.unparse(item.context_expr) for item in statement.items):
                yield from imports_of(statement.body, place)
        elif place == IN_FUNCTION:
            for _field, part in child_blocks(statement):
                yield from imports_of([item for item in part if isinstance(item, ast.stmt)], place)


def normal(name):
    return re.sub(r"[-_.]+", "_", name).lower()


def packages_in(path, text):
    """Names of the packages a list of requirements asks for."""
    if path.endswith((".txt", ".in", ".yml", ".yaml")):
        return AT_START.findall(text)
    found = [name for pair in WITH_VERSION.findall(text) for name in pair if name]
    found += [name for block in LISTS.findall(text) for name in QUOTED.findall(block)]
    return found + [name for block in INDENTED.findall(text) for name in AT_START.findall(block)]


def may_catch(handler):
    """The handler takes an ImportError; a name of the project may stand for one."""
    if handler.type is None:
        return True
    named = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    return any(not isinstance(item, (ast.Name, ast.Attribute)) or (dotted_text(item) or "?").rpartition(".")[2] in FAILS_WITH or not (dotted_text(item) or "?").endswith(("Error", "Exception", "DoesNotExist"))
               for item in named)


def count_of(missing, names):
    """How much of the import is not there; without its module nothing is."""
    return len(names) + 1 if missing and missing[0][0] == "module" else len(missing)


class ImportedNames:
    def __init__(self, model):
        self.model = model
        self._listed = self._wanted = None
        self._released = []
        self._names, self._brought = {}, {}

    def find(self, file):
        source, tree = self.model.source(file) or "", self.model.tree(file)
        if tree is None or is_test_path(file) or "import" not in source or TEMPLATE.search(file):
            return
        for statement, place in imports_of(tree.body):
            for name, missing, owner in self._missing_in(statement, file):
                answer = Answer(state=MISSING, part=missing, owner=owner or "the project", kind="module" if owner is None else "name", known=self._names.get(owner) or set())
                yield Hit(sub_rule="project-import", file=file, line=statement.lineno, name=name, target=place, answer=answer)

    def _missing_in(self, statement, file):
        """(the name as the code says it, what is not there, the file that lacks the name or None for a module)."""
        if isinstance(statement, ast.Import):
            for alias in statement.names:
                yield from self._asked(alias.name, 0, (), file)
        else:
            yield from self._asked(statement.module or "", statement.level, [alias.name for alias in statement.names if alias.name != "*"], file)

    def _asked(self, module, level, names, file):
        parts, here = module.split(".") if module else [], tuple(file.split("/")[:-1])
        if level:
            if level > len(here):   # the folder of the program itself: which package it is nobody can tell
                return
            found = self._fails(here[:len(here) - (level - 1)], parts, names, file)
        else:
            root, found = self._root_of(parts, file), []
            roots = [root, *self._other_roots(root, parts[0], file)] if root is not None else []
            for ask in (False, True):       # what may bring a module costs a search of the whole project: asked last
                missing = [self._fails(one, parts, names, file, ask) for one in roots]
                if not all(missing):        # one of the programs of the repository has it all
                    return
                found = min(missing, key=lambda one: count_of(one, names), default=[])
        said, lacking = "." * level + module, {}
        for state, part, owner in found:
            if state == "module":
                yield said, part, None
            else:
                lacking.setdefault(owner, []).append(part)
        for owner, parts in lacking.items():   # one finding for a line, however many of its names are not there
            yield "{} import {}".format(said, ", ".join(part.rpartition("/")[2].removesuffix(".py") for part in parts)), "`, `".join(parts), owner

    def _fails(self, root, parts, names, file, ask=True):
        """[("module" or "name", what is not there, the file without the name)] when the modules below the folder are asked for. ask: also for what may bring it."""
        modules, place, path = self.model.modules, tuple(root), None
        for count, part in enumerate(parts):
            if path is not None and not path.endswith("__init__.py"):   # shop/prices.py is there, shop.prices.old is asked for
                return [("module", "/".join((*place, part)) + ".py", None)]
            below = modules.at((*place, part))
            if below == (None, None):
                return [] if ask and self._may_come(place, part) else [("module", "/".join((*place, part)) + ".py", None)]
            path, place = below[0], (*place, part)
        if not parts:
            path = modules.at(place)[0]
        is_folder, found = path is None or path.endswith("__init__.py"), []
        for name in names:
            if is_folder and (modules.at((*place, name)) != (None, None) or ask and self._may_come(place, name)) or path is not None and self._has(path, name):
                continue
            found.append(("name", "/".join((*place, name)) + ".py", None) if path is None else ("name", name, path))
        return found

    def _root_of(self, parts, file):
        """The folder an absolute import starts from, None when the first name may be a library or the folder is not on sys.path."""
        path, folder = self.model.modules.find(parts[0], file)
        if folder is None or path is not None and not path.endswith("__init__.py") and len(parts) > 1:
            return None
        root, here = tuple(folder[:-1]), tuple(file.split("/")[:-1])
        if here[:len(root)] != root and root not in self.model.modules.added_folders(file) and not self.model.modules.roots.get(root):
            return None
        return None if self._is_library(parts[0], root, path is None, here[:len(folder)] == tuple(folder)) or self._is_released(parts[0], file) else root

    def _is_library(self, top, root, is_open, is_around):
        """A package of this name is installed too. is_open: a folder without __init__.py, an installed package comes before it wherever it lies. is_around: the file that asks lies in the package."""
        inside, outside = self.model.modules.counts_of(top)
        if inside <= outside and (is_open or not inside and outside and not is_around):
            return True
        word = normal(top)
        if is_open and any(word.startswith(name) and word[len(name):][:1] not in ("", "_") for name in self._required):   # sphinxcontrib: the folder where a library looks for its plugins
            return True
        return any(name == word or name.startswith(word + "_") for name in self._required) or (is_open or root in self.model.modules.packages) and any("_" + word + "_" in "_" + name + "_" for name in self._required)

    def _is_released(self, top, file):
        """The project asks for a version of its own package that is out already (requirements.txt: shop-core==1.0): code beside the package runs with that one."""
        released = self._released if self._required is not None else ()      # the lists are read by _required
        return any("_" + normal(top) + "_" in "_" + name + "_" and not file.startswith(folder) and any("/".join((*root, "")).startswith(folder) for root, _path, _package in self.model.modules.candidates((top,)))
                   for name, folder in released)

    @property
    def _required(self):
        """Names in the lists of requirements of the project, but for its own name."""
        if self._wanted is None:
            self._wanted, own, pinned = set(), {}, set()
            for path in (run_git(self.model.root, ["ls-files", "-z", "--cached", "--others", "--exclude-standard"]) or "").split("\0"):
                if LISTS_PACKAGES.search(path):
                    text = self.model.source(path) if path.endswith(".py") else text_on_disk(os.path.join(self.model.root, path)) or ""
                    self._wanted.update(map(normal, packages_in(path, text)))
                    own.update((normal(name), path.rpartition("/")[0]) for name in OWN_NAME.findall(text))
                    pinned.update(map(normal, PINNED.findall(text) if path.endswith((".txt", ".in")) else set(VERSIONED.findall(text)) - set(FROM_FOLDER.findall(text))))
            self._wanted -= set(own)
            self._released = [(name, folder + "/") for name, folder in own.items() if folder and name in pinned]
        return self._wanted

    def _other_roots(self, root, top, file):
        return [other for other, _path, _package in self.model.modules.candidates((top,)) if other != root]

    # ---------- what may bring a module ----------
    def _may_come(self, folder, name):
        """Something else than a file of Python in git may bring folder/name: a generator, a build, .gitignore, a compiled extension, a submodule."""
        key = (tuple(folder), name)
        if key not in self._brought:
            self._brought[key] = self._comes(tuple(folder), name)
        return self._brought[key]

    def _comes(self, folder, name):
        if MADE_NAME.search(name) or name.startswith("__"):
            return True
        root, place = self.model.root, "/".join((*folder, name))
        if any(os.path.lexists(os.path.join(root, place + ending)) for ending in ("", ".py", ".pyx", ".pyi", ".pyw", ".pyc")):
            return True
        is_compiled = any(not endings.isdisjoint(COMPILED) for endings in self._stems.values())   # many a .gitignore has *.so without any reason
        if run_git(root, ["check-ignore", "--no-index", place + ".py", place + "/__init__.py", *([place + ".so"] if is_compiled else ())]):
            return True
        for count in range(1, len(folder) + 1):
            package = "/".join(folder[:count]) + "/__init__.py"
            if OPENS_PACKAGE.search(self.model.source(package) or "" if package in self.model.files else ""):
                return True
        stem = re.sub(r"_pb2(?:_grpc)?$", "", name)
        if self._stems.get(stem, set()) - {".py", ".md", ".html", ".txt", ".json", ".css", ".js", ".ts", ".svg", ".png", ".yml", ".yaml", ".csv", ".rst"}:
            return True
        return self._is_written_somewhere(folder, name)

    @property
    def _stems(self):
        """{first part of a file name: endings} of all files git knows."""
        if self._listed is None:
            self._listed = {}
            for path in (run_git(self.model.root, ["ls-files", "-z", "--cached", "--others", "--exclude-standard"]) or "").split("\0"):
                stem, dot, ending = path.rpartition("/")[2].partition(".")
                self._listed.setdefault(stem, set()).add(dot + ending)
        return self._listed

    def _is_written_somewhere(self, folder, name):
        """A text names the file: "prices.py" in a script that writes it, a target of a Makefile, an extension in setup.py, a path in .gitmodules."""
        near = (*folder[-1:], name)
        fixed = [name + ending for ending in (".py", ".so", ".pyx", ".pyd")] + ["/".join(near), ".".join(near)]
        exact = re.compile(r"(?<![A-Za-z0-9_])(?:{0}\.(?:py|so|pyx|pyd)|{1}(?![A-Za-z0-9_])|(?<=[\"']){2}[\"'])".format(re.escape(name), re.escape(fixed[-2]), re.escape(fixed[-1])))
        return bool(exact.search(run_git(self.model.root, ["grep", "--untracked", "-I", "-h", "-F", *(part for text in fixed for part in ("-e", text))]) or ""))   # -F: twenty times faster than -E

    # ---------- names of a module ----------
    def _has(self, path, name, depth=0):
        """The module at the path has the name, or nobody can tell."""
        if name in OF_EVERY_MODULE or depth > DEEPEST_STARS:
            return True
        summary = self.model.project.summary(path)
        if name in summary["n"] or summary is EMPTY_SUMMARY:
            return True
        names = self._names_of(path)
        if names is None or name in names:
            return True
        for module, level in summary["s"]:
            target, _folder = self.model.modules.relative(module, level, path) if level else self.model.modules.find(module, path)
            if target is None or target != path and self._has(target, name, depth + 1):
                return True
        return self._is_given_from_outside(path, name)

    def _names_of(self, path):
        if path not in self._names:
            tree, source = self.model.tree(path), self.model.source(path) or ""
            if tree is None or FILLED_BY_CODE.search(source) or TEMPLATE.search(source[:2000]):
                self._names[path] = None
            else:
                found = set(self.model.project.summary(path)["n"])
                for node in all_nodes(tree):   # with ... as name, name := x, for, match, global name: a name of a function is one too many, no harm
                    if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
                        found.add(node.id)
                    elif isinstance(node, ast.Global):
                        found.update(node.names)
                    elif type(node).__name__ in ("MatchAs", "MatchStar") and node.name:
                        found.add(node.name)
                self._names[path] = found
        return self._names[path]

    def _is_given_from_outside(self, path, name):
        """limits.PAGE = 50 in another file."""
        return any(name in self.model.project.summary(file)["o"] for file in self.model.files_with(name))
