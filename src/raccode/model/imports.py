"""May one file of the project import another one at its top. Part of the project model (model/api.py).

import_possible(model, source, target)   ImportCheck: no cycle, one installed package, not before the Django models may be loaded"""
import ast
import keyword
import os
import re
import sys

from raccode.model.base import all_nodes, Record, block_statements, is_test_path, target_names

PACKAGE_FILES = ("setup.py", "setup.cfg")
MODEL_MODULES = re.compile(r"django\.contrib\.(?:auth|contenttypes|sessions|sites|admin|flatpages|redirects)\.(?:models|admin|forms|backends)\b")
EARLY_MODULES = ("django.utils", "django.apps", "django.core.exceptions", "django.core.checks")   # they load without settings and models
FILLING = re.compile(r"\bglobals\(\)|\bexec\(|:=|\bglobal\b")
STOPS = re.compile(r"^(?:raise\b|(?:sys\.)?exit\(|quit\()", re.MULTILINE)
COMPUTED = re.compile(r"^(?:\w+\s*=\s*)?(?:importlib\.)?(?:import_module|__import__)\(", re.MULTILINE)
ASKS_MODELS = re.compile(r"\bget_user_model\(|\bget_models?\(")
ASKS_APPS = re.compile(ASKS_MODELS.pattern + r"|\b[un]?p?gettext\(|\bget_app_configs?\(|\bis_installed\(|\b_\(")   # they need the registry of applications: gettext() reads the languages of each one
SCRIPT = re.compile(r"\b(?:django\.setup|get_wsgi_application|get_asgi_application|execute_from_command_line)\b|^if __name__\b|DJANGO_SETTINGS_MODULE", re.MULTILINE)


class ImportCheck(Record):
    """possible: True (a circle of other files that is there already and works in one order of loading does not count against it),
    False (`from target import name` of a name the target makes fails whichever file is loaded first; the bare `import target` may work) or
    None: not known. reason: itself, test (code of tests), package (another installed package), cycle (None: it depends on the file that is
    loaded first, on a condition or on the name), registry (Django models before the apps are ready), name (no import statement can spell the
    module; None: a folder on the way has such a name, it may be on sys.path itself), unknown. path: files of the cycle, from the target back
    to the source."""
    __slots__ = ("possible", "reason", "path")


def import_possible(model, source, target):
    """ImportCheck for `import target` at the top of source; both are files of the project."""
    def answer(possible, reason=None, path=()):
        return ImportCheck(possible=possible, reason=reason, path=list(path))
    if source == target:
        return answer(False, "itself", [source])
    if source not in model.project.summaries or target not in model.project.summaries:
        return answer(None, "unknown")
    if is_test_path(target) and not is_test_path(source):
        return answer(False, "test")
    spelled = [part.isidentifier() and not keyword.iskeyword(part) for part in model.module_of(target).split(".")]
    if not all(spelled):   # migrations/0001_initial.py, async.py; my-site/helpers.py may be a module «helpers»: the folder itself may be on sys.path
        return answer(None if spelled[-1] else False, "name")
    here, there = _package_of(model, source), _package_of(model, target)
    if here != there and not _depends_on(model, here, there):
        return answer(None if here is None or there is None or _imports_already(model, here, there) or _is_workspace(model) else False, "package", [there or "."])
    loads = _loads_of(model)
    path, sure = loads.way(target, source)
    if path is not None:
        return answer(False if sure else None, "cycle", path)
    before, known = loads.with_import(target, source)
    missing = loads.name_that_is_not_there(before, source, target)
    if missing is not None:
        return answer(False if missing[1] else None, "cycle", [target, *([missing[0]] if missing[0] != target else []), source])
    package = loads.package_that_loads(before, source)
    if package is not None:   # it works when the package is loaded first
        return answer(None, "cycle", [target, *([package] if package != target else []), source])
    if model.django.used:
        possible = _registry(model, loads, source, target, before)
        if possible is not True:
            return answer(possible, "registry")
    if not known or loads.is_fragile(before) or model.tree(target) is None or model.modules.find(model.module_of(target), source)[0] != target:
        return answer(None, "unknown")
    return answer(True)


# ---------- installed packages ----------
def _package_of(model, file):
    """Folder of the nearest file that describes an installed package."""
    kept = model.__dict__.setdefault("_facts", {}).setdefault("packages", {})
    parts = file.split("/")[:-1]
    for count in range(len(parts), -1, -1):
        folder = "/".join(parts[:count])
        if folder not in kept:
            kept[folder] = _describes_package(os.path.join(model.root, folder))
        if kept[folder]:
            return folder
    return None


def _describes_package(folder):
    if any(os.path.isfile(os.path.join(folder, name)) for name in PACKAGE_FILES):
        return True
    text = _read(os.path.join(folder, "pyproject.toml"))
    return bool(re.search(r"^\[(project|tool\.poetry)\]", text, re.MULTILINE))


def _read(path):
    if not os.path.isfile(path):
        return ""
    with open(path, encoding="utf-8", errors="replace") as handle:
        return handle.read()


def _depends_on(model, here, there):
    """The package in the folder here names the other one among its requirements."""
    if here is None or there is None:
        return False
    root = os.path.join(model.root, here)
    names = [name for name in sorted(os.listdir(root)) if name in ("pyproject.toml", "Pipfile") + PACKAGE_FILES or name.endswith((".txt", ".in")) and "requirements" in name]
    for folder in ("requirements", "reqs"):   # requirements/base.txt
        if os.path.isdir(os.path.join(root, folder)):
            names += [folder + "/" + name for name in sorted(os.listdir(os.path.join(root, folder))) if name.endswith((".txt", ".in"))]
    wanted_by = "\n".join(_read(os.path.join(root, name)) for name in names)
    if there and re.search(r"(?m)^\s*(?:-e\s+|--editable[ =])?(?:file:)?\.{1,2}/[\w./-]*\b" + re.escape(there.split("/")[-1]) + r"\b", wanted_by):   # -e ../billing
        return True
    described = "\n".join(_read(os.path.join(model.root, there, name)) for name in ("pyproject.toml",) + PACKAGE_FILES)
    name = re.search(r"^\s*name\s*=\s*[\"']?([\w.-]+)|\bname\s*=\s*[\"']([\w.-]+)", described, re.MULTILINE)
    if name is None:
        return False
    wanted = re.sub(r"[-_.]+", "[-_.]+", re.escape(name.group(1) or name.group(2)).replace("\\-", "-").replace("\\.", "."))
    return bool(re.search(r"(?<![\w.-])" + wanted + r"(?![\w-])", wanted_by.replace(name.group(0), "")))


def _imports_already(model, here, there):
    """Some code of the one package imports the other: they are installed together."""
    kept = model.__dict__.setdefault("_facts", {}).setdefault("packages together", {})
    if (here, there) not in kept:
        kept[(here, there)] = any(
            path is not None and _package_of(model, path) == there
            for file in model.files if _package_of(model, file) == here and not is_test_path(file)
            for path in (model.modules.find(module, file)[0] for module in model.project.summary(file)["m"]))
    return kept[(here, there)]


def _is_workspace(model):
    return bool(re.search(r"^\[tool\.(?:uv\.workspace|uv\.sources|hatch\.envs|pdm\.dev|rye\.workspace)", _read(os.path.join(model.root, "pyproject.toml")), re.MULTILINE))


# ---------- what an import loads ----------
def _loads_of(model):
    kept = model.__dict__.setdefault("_facts", {})
    if "loads" not in kept:
        kept["loads"] = _Loads(model)
    return kept["loads"]


class _Loads:
    """The graph of the imports that run when a module is loaded."""

    def __init__(self, model):
        self.model, self.kept, self._loops, self._early, self._with_models = model, {}, None, None, None
        self._packages_read = {}

    def packages_around(self, file):
        parts = file.split("/")[:-1]
        names = ("/".join(parts[:count] + ["__init__.py"]) for count in range(1, len(parts) + 1))
        return [name for name in names if name in self.model.project.summaries]

    def starts(self, target, source):
        """Files that `import target` in source loads first: the target and the packages around it that source has not loaded."""
        around = set(self.packages_around(source))
        return [name for name in self.packages_around(target) if name not in around and name != target] + [target]

    def of(self, file):
        """([(file, takes a name out of it, runs for sure)], every import is found, [other modules]): what loading a module loads too, the
        imported modules and the packages around them that are not loaded yet."""
        if file not in self.kept:
            modules, found, others, around = self.model.modules, {}, [], set(self.packages_around(file))
            text = self.model.source(file)
            known = not COMPUTED.search(text) and not STOPS.search(text) and file in self.model.project.summaries
            for module, attribute, level, maybe in self.model.project.summary(file)["t"]:
                target, folder = modules.relative(module, level, file) if level else modules.find(module, file)
                if target is None and folder is None:
                    known = known and not level and not self._is_ours(module)
                    others.append(module + ("." + attribute if attribute and attribute != "*" else ""))
                    continue
                inner = modules.at(tuple(folder) + (attribute,))[0] if folder is not None and attribute and attribute != "*" else None
                named = attribute not in (None, "*") and inner is None
                if named and not self._has_name(target, attribute):
                    known = known and target is None and modules.at(tuple(folder) + (attribute,))[1] is not None   # a folder without __init__.py
                for path, takes_name in ((target, named), (inner, False)):
                    if path is not None and path != file:
                        for item in self.packages_around(path):
                            if item not in around and item != file and item != path:
                                self._add(found, item, False, not maybe)
                        self._add(found, path, takes_name, not maybe)
            self.kept[file] = [(path, *flags) for path, flags in found.items()], known, others
        return self.kept[file]

    @staticmethod
    def _add(found, path, takes_name, certain):
        """A name that is taken for sure counts most."""
        old = found.get(path, (False, False))
        found[path] = max(old, (takes_name, certain), key=lambda flags: (flags[0] and flags[1], flags[1], flags[0]))

    def _is_ours(self, module):
        """shop.gone: the first name is a package of the project, the module is not there."""
        return not self.model.modules.in_stdlib(module.split(".")) and self.model.modules.find(module.split(".")[0])[1] is not None

    def _has_name(self, file, name, depth=0):
        if file is None:
            return False
        summary = self.model.project.summary(file)
        if name in summary["n"] or "__getattr__" in summary["n"] or name.startswith("__") or re.search(r"\b(?:globals\(\)|setattr|sys\.modules)", self.model.source(file)):
            return True
        for _file in self.model.passing([file] if name in self.model.source(file) else []):
            if any(isinstance(node, ast.Name) and node.id == name and not isinstance(node.ctx, ast.Load) or isinstance(node, ast.Global) and name in node.names
                   for node in all_nodes(self.model.tree(file) or ast.Module([], []))):
                return True
        for module, level in summary["s"] if depth < 5 else ():
            target, folder = self.model.modules.relative(module, level, file) if level else self.model.modules.find(module, file)
            if target is None and folder is None or target != file and self._has_name(target, name, depth + 1):
                return True
        return bool(summary["s"]) and depth >= 5

    def way(self, target, source):
        """(files from the target to the source along the imports that run at load, True when that fails whichever of them is loaded first: every
        one takes a name that the next one has not made yet). (None, False) when there is no way."""
        around = set(self.packages_around(source))
        if target in around:   # the package is being loaded or loaded already when its own module starts
            path = self._walk([target], {source}, set(), False)
            return path[0], False
        path = self._walk([target], {source}, around, True)[0]
        if path is not None and self._always_fails(path):
            return path, True
        return self._walk(self.starts(target, source), {source}, around, False)[0], False

    def _always_fails(self, path):
        """The names each file of the circle takes stand below the import with which the next file goes on."""
        leaves = [self._line_of_import(file, other) for file, other in zip(path, path[1:])] + [0]   # the new import stands at the top of the source
        if None in leaves:
            return False
        for file, other, line in zip(path, path[1:], leaves[1:]):
            entries = self.model.project.summary(other)["n"]
            if not any(name in entries and not self._may_have(other, name, line) for name in self._names_taken(file, other)):
                return False
        return not self._may_have(path[0], None, leaves[0])   # what the source wants of the target is not known: nothing may be there

    def _names_taken(self, file, other):
        found = set()
        for module, attribute, level, maybe in self.model.project.summary(file)["t"]:
            if not maybe and attribute not in (None, "*") and (self.model.modules.relative(module, level, file) if level else self.model.modules.find(module, file))[0] == other:
                found.add(attribute)
        return found

    def _line_of_import(self, file, other):
        """Line of the first statement of the module that imports the other file, itself or in the body of a class; None: under a condition."""
        tree = self.model.tree(file)
        for statement in tree.body if tree is not None else ():
            pending = [statement]
            while pending:
                inner = pending.pop()
                if other in self._files_of(inner, file):
                    return statement.lineno   # the name of the class is not there yet too
                pending += inner.body if isinstance(inner, ast.ClassDef) else []
        return None

    def _files_of(self, statement, file):
        """Files that an import statement names."""
        modules, files = self.model.modules, set()
        for alias in statement.names if isinstance(statement, (ast.Import, ast.ImportFrom)) else ():
            level, module = getattr(statement, "level", 0), alias.name if isinstance(statement, ast.Import) else statement.module or ""
            target, folder = modules.relative(module, level, file) if level else modules.find(module, file)
            inner = modules.at(tuple(folder) + (alias.name,))[0] if isinstance(statement, ast.ImportFrom) and folder is not None else None
            files |= {path for path in (target, inner) if path is not None and path != file}
        return files

    def _walk(self, starts, ends, loaded, certain):
        """(path or None, the last import takes a name). loaded: packages that run already, they are not run again. certain: only imports that
        run for sure and take a name."""
        before, plain = dict.fromkeys(starts), None
        pending = list(before)
        while pending:
            file = pending.pop(0)
            for other, takes_name, sure in self.of(file)[0]:
                if certain and not (sure and takes_name):
                    continue
                if other in ends:
                    path = [other, file]
                    while before[path[-1]] is not None:
                        path.append(before[path[-1]])
                    if takes_name:
                        return path[::-1], True
                    plain = plain or path[::-1]
                elif other not in before and other not in loaded:
                    before[other] = file
                    pending.append(other)
        return plain, False

    def closure(self, starts, certain=False, loaded=()):
        """Every file that loading the starts loads. loaded: files that run already."""
        found = set(starts)
        pending = list(found)
        while pending:
            for other, _takes_name, sure in self.of(pending.pop())[0]:
                if other not in found and other not in loaded and (sure or not certain):
                    found.add(other)
                    pending.append(other)
        return found

    def with_import(self, target, source):
        """({files} that `import target` loads, all of them are known)."""
        found = self.closure(self.starts(target, source))
        return found, all(self.of(file)[1] for file in found)

    def package_that_loads(self, files, source):
        """A package around the source that loads the source and that one of the files needs too: with that file first, the source runs in its middle."""
        return next((package for package in self.packages_around(source) if package != source and package in files and source in self.closure([package])), None)

    def _may_have(self, file, name, line):
        """The module may have the name when the statement of the line runs. name None: any name that other modules take from it."""
        entries = self.model.project.summary(file)["n"]
        if self.model.project.summary(file)["s"] or "__getattr__" in entries:
            return True
        filled = self._filled(file)
        if None in filled or name in filled or name is None and filled:
            return True
        hands_out = name is not None or file.endswith("__init__.py")   # what a plain module only imports is not taken from it
        return any((hands_out or entry[0] != "i") and entry[1] < line for item in (entries.values() if name is None else [entries.get(name, ())]) for entry in item)

    def _filled(self, file):
        """Names that a module gets in another way than an assignment, a def or an import: with ... as name, name := x, global name; None: globals()."""
        if (file, "filled") not in self.kept:
            found, tree = set(), None
            for _file in self.model.passing([file]):
                tree = self.model.tree(file)
            has_words = FILLING.search(self.model.source(file)) is not None
            for node in ast.walk(tree) if tree is not None and has_words else ():
                if isinstance(node, ast.Global):
                    found |= set(node.names)
                elif isinstance(node, ast.Call) and getattr(node.func, "id", None) in ("globals", "exec"):
                    found.add(None)
            for statement in block_statements(tree.body) if tree is not None else ():
                if isinstance(statement, (ast.With, ast.AsyncWith)):
                    found |= {name for item in statement.items if item.optional_vars is not None for name in target_names(item.optional_vars)}
                if not isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and has_words:
                    found |= {node.target.id for node in ast.walk(statement) if isinstance(node, ast.NamedExpr)}
            self.kept[file, "filled"] = found
        return self.kept[file, "filled"]

    def name_that_is_not_there(self, files, source, target):
        """(package file, for sure: it is the target that does it) when one of the files takes a name out of a package around the source that is still being loaded:
        shop/services/__init__.py says «from .orders import make», orders.py wants to load notify.py, that says «from shop.services import make»."""
        found = None
        for package in self.packages_around(source):
            if package == source or source not in self.closure([package]):
                continue
            line, certain = self._line_that_loads(package, source)
            if line is None:
                continue
            folder = tuple(package.split("/")[:-1])
            for file in files - {package}:
                for attribute, maybe in self._taken_from_packages(file).get(package, ()):
                    if self.model.modules.at(folder + (attribute,)) != (None, None) or self._may_have(package, attribute, line):
                        continue
                    own = self._line_of_import(file, package)   # the target first: its names above the import are there already
                    sure = file == target and certain and not maybe and attribute in self.model.project.summary(package)["n"] and own is not None and not self._may_have(file, None, own)
                    if found is None or sure:
                        found = package, sure
        return found

    def _taken_from_packages(self, file):
        """{package file: [(name the file takes out of it, under a condition)]}: thousands of files are asked for each import."""
        found = self._packages_read.get(file)
        if found is None:
            found = self._packages_read[file] = {}
            for module, attribute, level, maybe in self.model.project.summary(file)["t"]:
                if attribute not in (None, "*"):
                    package = (self.model.modules.relative(module, level, file) if level else self.model.modules.find(module, file))[0]
                    if package is not None and package.endswith("__init__.py"):
                        found.setdefault(package, []).append((attribute, maybe))
        return found

    def _line_that_loads(self, package, source):
        """(line of the first import of the package that loads the file, it runs for sure)."""
        tree = self.model.tree(package)
        for statement in block_statements(tree.body) if tree is not None else ():
            files = self._files_of(statement, package)
            if files and source in self.closure(files, loaded=(package,)):
                return statement.lineno, statement in tree.body and source in self.closure(files, True, (package,))
        return None, False

    def is_fragile(self, files):
        """Some of the files import names of each other in a circle: it works only when the right one is loaded first."""
        if self._loops is None:
            self._loops = self._find_loops()
        return bool(self._loops & files)

    def _find_loops(self):
        """Files of circles in which every import takes a name (Tarjan, without recursion)."""
        index, low, stack, on_stack, found = {}, {}, [], set(), set()
        for start in self.model.project.summaries:
            if start in index:
                continue
            work = [(start, iter([other for other, takes_name, sure in self.of(start)[0] if takes_name and sure]))]
            index[start] = low[start] = len(index)
            stack.append(start)
            on_stack.add(start)
            while work:
                file, others = work[-1]
                other = next(others, None)
                if other is None:
                    work.pop()
                    if work:
                        low[work[-1][0]] = min(low[work[-1][0]], low[file])
                    if low[file] == index[file]:
                        group = []
                        while not group or group[-1] != file:
                            group.append(stack.pop())
                            on_stack.discard(group[-1])
                        found |= set(group) if len(group) > 1 and not self._starts_the_same_way(group) else set()
                elif other not in index:
                    index[other] = low[other] = len(index)
                    stack.append(other)
                    on_stack.add(other)
                    work.append((other, iter([item for item, takes_name, sure in self.of(other)[0] if takes_name and sure])))
                elif other in on_stack:
                    low[file] = min(low[file], index[other])
        return found

    def _starts_the_same_way(self, group):
        """The package around the files loads one of them: whoever imports one, shop/__init__.py runs first, in the same order as today."""
        shared = set.intersection(*({*self.packages_around(file), *([file] if file.endswith("/__init__.py") else [])} for file in group))
        return any(self.closure([package], True) & set(group) for package in shared)

    # ---- Django ----
    def early(self):
        """({files} loaded for sure before the models may be, {files} that may be): the settings, the packages and apps.py of the applications."""
        if self._early is None:
            django, files = self.model.django, self.model.project.summaries
            starts = [file for file in django.settings_files if not is_test_path(file)]
            starts += [file for file in files if file.endswith("/apps.py") and _is_application(self.model, file)]
            starts += [info.file for info in self.model.subclasses("django.apps.AppConfig")]
            for info in django.models.values():   # shop/__init__.py of shop/models.py and shop/models/billing/order.py
                folder = info.cls.file.rpartition("/")[0]
                starts.append(re.sub(r"/models(/.*)?$", "", folder) + "/__init__.py")
            starts = [file for file in starts if file in files and not is_test_path(file)]
            named = [file for file in starts if file in django.settings_files or _is_application(self.model, file)]   # Django loads these for sure
            starts += [item for file in starts for item in self.packages_around(file) if "/models/" not in item]
            named += [item for file in named for item in self.packages_around(file) if "/models/" not in item]
            self._early = self.closure(named, True), self.closure(starts)
        return self._early

    def with_models(self):
        """Files that may be loaded while Django reads the models."""
        if self._with_models is None:
            self._with_models = self.closure({info.cls.file for info in self.model.django.models.values()})
        return self._with_models


# ---------- the registry of Django ----------
def _registry(model, loads, source, target, before):
    """False: the import reads models before the applications are ready; None: it may; True: nothing speaks against it."""
    sure, maybe = loads.early()
    models = {info.cls.file for info in model.django.models.values()}
    others = [name for file in before for name in loads.of(file)[2]]
    reads = bool(before & models) or any(MODEL_MODULES.match(name) for name in others)
    if source in maybe:
        if any(_asks_apps(model, file) for file in before):
            return None
        if reads:
            return False if source in sure and _reads_for_sure(loads, loads.closure([target], True), models) else None
        return True if all(name.split(".")[0] in sys.stdlib_module_names or (name + ".").startswith(tuple(item + "." for item in EARLY_MODULES))
                           for name in others) else None   # what a library reads is not known
    if SCRIPT.search(model.source(source)) and reads:   # it works below django.setup() only
        return None
    if source in loads.with_models() and any(ASKS_MODELS.search(_top_text(model, file)) for file in before):
        return None
    foreign = {name.split(".")[2] for name in others if MODEL_MODULES.match(name)}
    if any(not _is_named(model, "django.contrib." + name) for name in foreign):
        return None
    return True if all(_is_installed(model, file) for file in before & models) else None


def _reads_for_sure(loads, before, models):
    """The target gets to a model without a condition or a try on the way."""
    return any(file in models or any(MODEL_MODULES.match(name) for name in loads.of(file)[2]) for file in before)


def _asks_apps(model, file):
    found = {match.group(0) for match in ASKS_APPS.finditer(_top_text(model, file, ASKS_APPS))}
    return bool(found - {"_("}) or "_(" in found and re.search(r"\bgettext as _\b", model.source(file)) is not None


def _top_text(model, file, asked=ASKS_MODELS):
    """Source of the statements that run when the module is loaded."""
    tree = model.tree(file)
    if tree is None or not asked.search(model.source(file)):
        return ""
    return "\n".join(ast.unparse(item) for item in block_statements(tree.body) if not isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.If, ast.Try)))


def _is_installed(model, file):
    """The settings name the application of a models file, or its models name an application."""
    return _is_named(model, model.module_of(file)) or any(item.cls.file == file and item.meta.get("app_label") is not None for item in model.django.models.values())


def _is_application(model, file):
    """INSTALLED_APPS names the package of this __init__.py or apps.py itself."""
    package = ".".join(file.split("/")[:-1])
    module = model.module_of(file) if file.endswith("/__init__.py") else model.module_of(file).rpartition(".")[0]
    _is_named(model, module)
    return any(text == name or text.startswith(name + ".") and text.rpartition(".")[2][:1].isupper() for text in model.__dict__["_facts"]["named in settings"] for name in (module, package))


def _is_named(model, module):
    """INSTALLED_APPS has the module, a package around it or the class of its application."""
    kept = model.__dict__.setdefault("_facts", {})
    if "named in settings" not in kept:
        texts = set()
        for path in model.django.settings_files:
            tree = model.tree(path)
            texts |= {node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str)} if tree is not None else set()
        kept["named in settings"] = texts
    texts, parts = kept["named in settings"], module.split(".")
    for count in range(1, len(parts) + 1):
        name = ".".join(parts[:count])
        if name in texts or any(text.startswith(name + ".") and text.rpartition(".")[2][:1].isupper() for text in texts):
            return True
    return False
