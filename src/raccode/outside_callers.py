"""Can somebody outside the code of the project call this function or method by its name? Then nobody may call it unused.

    is_called_by_platform(file, name)          a function: a loader asks several modules for the same name, or a settings file names the module
    is_offered_to_others(file, line, name)     a method: an interface, a published package, a set of public methods, a name computed at run time"""
import functools
import os
import posixpath
import re

from raccode.class_loaders import NOT_PRODUCT_PATH_PATTERN
from raccode.core import grep_python_files, read_text, run_git
from raccode.index import parsed_repository_file
from raccode.shared import is_in_branch
from raccode.syntax import ast

CALLABLES = (ast.FunctionDef, ast.AsyncFunctionDef)
PACKAGE_DESCRIPTIONS = ("pyproject.toml", "setup.py", "setup.cfg")
CONTAINER_FILES = ("Dockerfile", "docker-compose.yml", "docker-compose.yaml")
PACKAGE_PATTERN = re.compile(r"classifiers|^\s*keywords|^\s*packages\s*=|\[build-system\]", re.MULTILINE)
UPLOAD_PATTERN = re.compile(r"pypi|twine|flit publish|poetry publish", re.IGNORECASE)
# files that start a service: such a program is run, nobody installs it for its classes
SERVER_FILES = {"manage.py", "Procfile", "wsgi.py", "asgi.py", "settings.py"}
SAMPLE_PATH_PATTERN = re.compile(r"(^|/)(docs?|examples?|samples?|demos?|sandbox|testproject|project_template|templates?)/")
STARTS_SERVER = r"uvicorn\.run\(|web\.run_app\(|WSGIServer\(|gunicorn"
NOT_SHIPPED_PATTERN = re.compile(r"(^|/)(docs?|examples?|samples?|demos?|sandbox|scripts?|tools?|bin|benchmarks?|bench|contrib|ci|dev)/")
VALUE_FILE_PATTERN = re.compile(r"\.(ya?ml|toml|cfg|ini|json)$")
LOCK_FILE_PATTERN = re.compile(r"(^|/)(package-lock|yarn|poetry)|lock")
# the whole value of a line of settings: "  - docs/hooks/redirects.py", "plugin: app.plugins.mail"
SETTINGS_VALUE_PATTERN = re.compile(r"""\s*-?\s*(?:["']?[\w.\- ]+["']?\s*[:=]\s*)?\[?\s*["']?([\w./\-]+)["']?\s*\]?,?\s*(#.*)?""")
MAXIMUM_SETTINGS_SIZE = 400_000
SAME_NAME_MODULES = 2   # other modules with a function of that name: together three, a contract and no copy
OFFERED_NEIGHBOURS = 3   # public methods of the class that nobody names either


MKDOCS_FILE_PATTERN, DBT_FILE_PATTERN = re.compile(r"(^|/)mkdocs\.ya?ml$"), re.compile(r"(^|/)dbt_project\.ya?ml$")
MACROS_PLUGIN_PATTERN = re.compile(r"^plugins:[ \t]*\[[^\]]*\bmacros\b|^plugins:[ \t]*(?:#.*)?\n(?:(?:[ \t-].*|#.*)?\n)*?[ \t]*(?:-[ \t]*)?[\"']?macros[\"']?[ \t]*:?[ \t]*(?:#.*)?$", re.MULTILINE)
MODULE_NAME_PATTERN = re.compile(r"^\s*module_name\s*:\s*[\"']?([\w./-]+)", re.MULTILINE)
MODEL_PATHS_PATTERN = re.compile(r"^model-paths\s*:\s*((?:\[[^\]]*\])|(?:\s*-.*\n?)+)", re.MULTILINE)


def is_called_by_framework(file_path, name):
    """A framework imports the modules of a folder and calls the function by its fixed name. Only where it looks, and only when the project uses it."""
    return name in CALLED_BY_FRAMEWORK and CALLED_BY_FRAMEWORK[name](file_path, os.getcwd())


def is_pipeline_of_kedro(file_path, folder):
    """find_pipelines() asks the package <app>/pipelines/<name>/ for it, so its __init__.py has to have the name, and <app>/pipeline.py."""
    if not grep_python_files(r"^[^#]*\bfind_pipelines\(", "-l"):
        return False
    inside = re.match(r"(.*?(?:^|/)pipelines/[^/]+)/", file_path)
    if inside:
        return re.search(r"\bcreate_pipeline\b|import\s+\*", read_text(inside[1] + "/__init__.py") or "") is not None
    home, _, module_file = file_path.rpartition("/")
    return module_file == "pipeline.py" and any(path.startswith(home + "/pipelines/") or path == home + "/pipeline_registry.py" for path in tracked_files(folder))


def is_macro_module_of_mkdocs(file_path, folder):
    """The macros plugin reads main.py beside mkdocs.yml, or the module its settings name."""
    for path in filter(MKDOCS_FILE_PATTERN.search, tracked_files(folder)):
        text, home = read_text(path) or "", path.rpartition("/")[0]
        if MACROS_PLUGIN_PATTERN.search(text):
            for module in MODULE_NAME_PATTERN.findall(text) or ["main"]:
                place = posixpath.normpath(posixpath.join(home, module.removesuffix(".py")))
                if file_path in (place + ".py", place + "/__init__.py"):
                    return True
    return False


def is_model_of_dbt(file_path, folder):
    for path in filter(DBT_FILE_PATTERN.search, tracked_files(folder)):
        home, named = path.rpartition("/")[0], MODEL_PATHS_PATTERN.search(read_text(path) or "")
        if any(file_path.startswith(posixpath.normpath(posixpath.join(home, place)) + "/") for place in (re.findall(r"[\w./]+(?:-[\w./]+)*", named[1]) if named else ["models"])):
            return True
    return False


CALLED_BY_FRAMEWORK = {"create_pipeline": is_pipeline_of_kedro, "define_env": is_macro_module_of_mkdocs, "model": is_model_of_dbt}


def is_called_by_platform(file_path, name):
    if is_called_by_framework(file_path, name):
        return True
    folder, _, module_file = file_path.rpartition("/")
    around = folder.rpartition("/")[0]
    others = {other for other, _line, class_name in definitions_of(name) if not class_name and other != file_path}
    alike = [other for other in others if other.rpartition("/")[0] == folder or other.rpartition("/")[2] == module_file
             and other.rpartition("/")[0].rpartition("/")[0] == around]
    if len(alike) >= SAME_NAME_MODULES:
        return True
    module = file_path[:-len(".py")].replace("/", ".")
    values = settings_values(os.getcwd())
    return file_path in values or any(module == value or "." in value and module.endswith("." + value) for value in values)


def is_offered_to_others(file_path, line_number, name):
    syntax_tree = parsed_repository_file(file_path)
    class_node, method = method_at(syntax_tree, line_number, name)
    if method is None:
        return False
    if any(class_name and (other, class_name) != (file_path, class_node.name) and not is_in_branch(other, line)
           for other, line, class_name in definitions_of(name)):
        return True   # another class has a method of that name: one interface
    return is_second_name(method) or takes_members_by_name(class_node, syntax_tree) \
        or not name.startswith("_") and has_idle_neighbours(file_path, class_node, name) \
        or not name.startswith("_") and not class_node.name.startswith("_") and is_published_module(file_path)


def method_at(syntax_tree, line_number, name):
    for class_node in ast.walk(syntax_tree) if syntax_tree is not None else ():
        if isinstance(class_node, ast.ClassDef):
            for item in class_node.body:
                if isinstance(item, CALLABLES) and item.name == name and item.lineno <= line_number <= (item.end_lineno or item.lineno):
                    return class_node, item
    return None, None


@functools.lru_cache(maxsize=2)
def files_by_definition(_folder):
    """Name after a "def" -> the Python files with it, from one git grep."""
    files = {}
    for line in grep_python_files(r"def\s+[A-Za-z0-9_]+", "-o", "-z", "--untracked").split("\n"):
        file_path, _, text = line.partition("\0")
        if text:
            files.setdefault(text.split()[-1], {})[file_path] = True
    return files


SEARCHES_BEFORE_MAP = 3
definition_searches = []   # names asked so far: a small review asks for one or two, one grep each is cheaper than the map


def files_with_definition(name):
    definition_searches.append(name)
    if len(definition_searches) > SEARCHES_BEFORE_MAP and re.fullmatch(r"[A-Za-z0-9_]+", name):
        return files_by_definition(os.getcwd()).get(name, ())
    return grep_python_files(r"def\s+{}\b".format(re.escape(name)), "-l", "--untracked").splitlines()


@functools.lru_cache(maxsize=512)
def definitions_of(name):
    """[(file, line, name of the class or "")] of the functions and methods of this name in product code."""
    found = []
    for file_path in files_with_definition(name):
        syntax_tree = None if NOT_PRODUCT_PATH_PATTERN.search(file_path) else parsed_repository_file(file_path)
        pending = [(syntax_tree, "")] if syntax_tree is not None else []
        while pending:
            node, class_name = pending.pop()
            for item in ast.iter_child_nodes(node):
                if isinstance(item, ast.ClassDef):
                    pending.append((item, item.name))
                elif isinstance(item, CALLABLES) and item.name == name:
                    found.append((file_path, item.lineno, class_name))
                elif isinstance(item, (ast.If, ast.Try, ast.With)):
                    pending.append((item, class_name))
    return found


def forget_definitions(clear=definitions_of.cache_clear):
    clear()
    files_by_definition.cache_clear()


definitions_of.cache_clear = forget_definitions   # who writes the files anew asks this function to forget: what it is made of goes too


@functools.lru_cache(maxsize=2)
def tracked_files(_folder):
    return frozenset((run_git(["ls-files"]) or "").splitlines())


def with_short_indent(line):
    """The pattern tries every split of a long indentation. One space of it stays: "  : app/prices.py" is a value without a key."""
    return " " + line.lstrip(" ") if line.startswith(" ") else line


@functools.lru_cache(maxsize=2)
def settings_values(folder):
    """Paths and dotted names that are the whole value of a line in a settings file; a command line that runs a script is none."""
    values = set()
    for file_path in tracked_files(folder):
        if not VALUE_FILE_PATTERN.search(file_path) or LOCK_FILE_PATTERN.search(file_path) or NOT_PRODUCT_PATH_PATTERN.search(file_path):
            continue
        text = read_text(file_path) or ""
        if len(text) <= MAXIMUM_SETTINGS_SIZE:
            matches = (SETTINGS_VALUE_PATTERN.fullmatch(with_short_indent(line)) for line in text.split("\n") if "." in line or "/" in line)
            values.update(match.group(1) for match in matches if match and re.search(r"[./]", match.group(1)))
    return values


@functools.lru_cache(maxsize=2)
def server_files(folder):
    named = {file for file in tracked_files(folder) if file.rpartition("/")[2] in SERVER_FILES and file.endswith(".py")
             and not NOT_PRODUCT_PATH_PATTERN.search(file) and not SAMPLE_PATH_PATTERN.search(file)}
    return named | {file for file in grep_python_files(STARTS_SERVER, "-l").splitlines()
                    if not NOT_PRODUCT_PATH_PATTERN.search(file) and not NOT_SHIPPED_PATTERN.search(file)}


def is_published_module(file_path):
    parts = file_path.split("/")
    return not NOT_SHIPPED_PATTERN.search(file_path) and not any(part.startswith("_") and part != "__init__.py" for part in parts) \
        and is_published_folder("/".join(parts[:-1]), os.getcwd())


@functools.lru_cache(maxsize=None)
def is_published_folder(folder, root):
    """The folder, or one above it, is a package other projects install (classifiers, an upload to PyPI in its CI) and starts no service."""
    files = tracked_files(root)
    while True:
        start = folder + "/" if folder else ""
        text = "\n".join(read_text(start + name) or "" for name in PACKAGE_DESCRIPTIONS if start + name in files)
        if PACKAGE_PATTERN.search(text):
            if any(file.startswith(start) for file in server_files(root)):
                return False
            is_uploaded = any(UPLOAD_PATTERN.search(read_text(file) or "") for file in files
                              if file.startswith(".github/workflows/") or file == ".gitlab-ci.yml")
            return is_uploaded or "classifiers" in text and not any(start + name in files for name in CONTAINER_FILES)
        if not folder:
            return False
        folder = folder.rpartition("/")[0]


def is_exported_name(file_path, name):
    """The package has a page on PyPI (classifiers) and an __init__.py above the module imports the class or function or lists it: its public
    face, also when the package starts a server of its own."""
    files, folder, is_exported = tracked_files(os.getcwd()), file_path.rpartition("/")[0], False
    while folder:
        start = folder + "/"
        is_exported = is_exported or start + "__init__.py" in files and exports(start + "__init__.py", file_path, name)
        folder = folder.rpartition("/")[0]
        above = folder + "/" if folder else ""
        texts = [read_text(above + description) or "" for description in PACKAGE_DESCRIPTIONS if above + description in files] if is_exported else ()
        if any("classifiers" in text and "Private ::" not in text for text in texts):
            return True
    return False


def is_module_listed(file_path):
    """__all__ = ["filters"] in the __init__.py beside filters.py, in a package that others install: its functions are the face of the package."""
    folder, _, module_file = file_path.rpartition("/")
    package_file, files = folder + "/__init__.py", tracked_files(os.getcwd())
    if not folder or package_file == file_path or package_file not in files or module_file[:-len(".py")] not in names_in_all(package_file):
        return False
    above = folder.rpartition("/")[0]
    return any(re.search(r"classifiers|\bsetup\(", read_text(place + description) or "") for place in {"", above + "/" if above else ""}
               for description in PACKAGE_DESCRIPTIONS if place + description in files)


def names_in_all(package_file):
    """The texts of __all__."""
    listed = [node.value for node in ast.walk(parsed_repository_file(package_file) or ast.Module([], [])) if isinstance(node, (ast.Assign, ast.AugAssign))
              and any(getattr(target, "id", "") == "__all__" for target in getattr(node, "targets", [getattr(node, "target", None)]))]
    return {item.value for value in listed for item in ast.walk(value) if isinstance(item, ast.Constant)}


def exports(package_file, file_path, name):
    """from .prices import name, a list __all__ with it, or the function stands in the __init__.py itself."""
    syntax_tree = parsed_repository_file(package_file)
    if syntax_tree is None or package_file == file_path:
        return syntax_tree is not None
    places = set(re.split(r"[/.]", file_path[len(package_file) - len("__init__.py"):]))
    return any(isinstance(node, ast.ImportFrom) and any(alias.name == name for alias in node.names) and (not node.module or node.module.rpartition(".")[2] in places)
               for node in ast.walk(syntax_tree)) or name in names_in_all(package_file)


def is_second_name(method, by_keyword=False):
    """def swap_every(self, old, new): return self.replace_all(old, new): the same member under another name, kept for those who write it so.
    by_keyword: self.replace_all(old=old, new=new) counts too."""
    body = [item for item in method.body if not (isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant))]
    call = body[0].value if len(body) == 1 and isinstance(body[0], (ast.Return, ast.Expr)) else None
    if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute) or ast.unparse(call.func.value) not in ("self", "cls") \
            or call.func.attr.startswith("_"):
        return False   # a call of a private method: this one is its public face, not a second name
    parameters = [argument.arg for argument in method.args.posonlyargs + method.args.args][1:]
    given = [ast.unparse(argument) for argument in call.args]
    if by_keyword:
        parameters += [argument.arg for argument in method.args.kwonlyargs]
        given += [name for name in parameters[len(given):] if any(keyword.arg == name for keyword in call.keywords)]
    return given == parameters and all(keyword.arg and ast.unparse(keyword.value) == keyword.arg for keyword in call.keywords)


def takes_members_by_name(class_node, syntax_tree):
    """The class, or a base of it in the same file, reads its own members by a computed name: getattr(self, event). An
    f-string shows the start and the end of the names: the check of name shapes compares them."""
    classes = {item.name: item for item in ast.walk(syntax_tree) if isinstance(item, ast.ClassDef)}
    pending, seen = [class_node], set()
    while pending:
        item = pending.pop()
        if item.name in seen:
            continue
        seen.add(item.name)
        pending.extend(classes[parent.id] for parent in item.bases if isinstance(parent, ast.Name) and parent.id in classes)
        for call in ast.walk(item):
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "getattr" and len(call.args) > 1 \
                    and not isinstance(call.args[1], (ast.Constant, ast.JoinedStr)) and ast.unparse(call.args[0]) in ("self", "cls", "type(self)"):
                return True
    return False


def has_idle_neighbours(file_path, class_node, name):
    """Several other public methods of the class are named nowhere either: a set offered to others. Those the branch adds prove nothing."""
    names = sorted({item.name for item in class_node.body if isinstance(item, CALLABLES) and not item.name.startswith("_")
                    and not item.decorator_list and item.name != name and not is_in_branch(file_path, item.lineno)})
    if len(names) < OFFERED_NEIGHBOURS:
        return False
    output = run_git(["grep", "-I", "-w", "-o", "-h", "-E", "-e", "({})".format("|".join(names))]) or ""
    counts = dict.fromkeys(names, 0)
    for word in output.splitlines():
        counts[word] = counts.get(word, 0) + 1
    idle = 0
    for neighbour in names:
        if counts[neighbour] <= 1 or counts[neighbour] <= len(definitions_of(neighbour)):
            idle += 1
            if idle == OFFERED_NEIGHBOURS:
                return True
    return False
