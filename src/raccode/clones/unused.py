"""Which of two copies nobody uses (a module of clones/api.py).

Two copies of which one is dead are not to be merged: the dead one is to be deleted. unused_copy() names the widest thing around a copy that no
code of the repository uses: its file, its class, the function itself. What cannot be told counts as a use, files that git does not know yet too."""
import collections
import fnmatch
import functools
import os
import posixpath
import re

from raccode import outside_callers
from raccode.clones.left_over import around_class, is_left_by_its_class
from raccode.clones.proven import QUIET_DECORATORS, decorators_of, line_of_successor
from raccode.clones.report import CORE, line_of
from raccode.syntax import ast, import_nodes

# modules a framework or a tool loads by their name, and folders whose files are found, not imported
FOUND_BY_NAME = {"__init__", "__main__", "admin", "apps", "asgi", "celery", "cms_apps", "cms_config", "cms_menus", "cms_plugins", "cms_toolbars", "cms_wizards", "components", "conftest", "cron", "documents", "formats", "handlers", "hooks", "jobs", "manage", "models", "plugin", "receivers", "rules",
                 "search_indexes", "settings", "setup", "signals", "tasks", "translation", "urls", "wagtail_hooks", "wsgi"}
FOUND_IN_FOLDER_PATTERN = re.compile(r"(^|/)(commands|migrations|templatetags|settings|plugins?|scripts?|bin|tests?|dags|alembic|locales?|hooks|pages)/|(^|/)(test_[^/]*|[^/]*_test)\.py$")
# a tool reads such a file and calls its functions by their names: gunicorn_conf.py, fabfile.py, noxfile.py
READ_BY_A_TOOL_PATTERN = re.compile(r"(^|/)[^/]*(gunicorn|conf|fabfile|noxfile|dodo|hook|plugin)[^/]*\.py$")
# a loader that is given no plain text: import_module("app.prices") names the module, that is found as text
LOADS_MODULES = r"\b(walk_packages|iter_modules|import_module|__import__|spec_from_file_location|find_modules|autodiscover\w*|import_submodules|import_string|run_module|run_path" \
                r"|load_\w*from_\w+)\s*\((?!\s*[\"'][\w.]+[\"']\s*[,)])|\binclude\(\s*(f[\"']|[\"'][^\"']*[\"']\s*[+%.])|\*\.py[\"']|\bendswith\(\s*[\"']\.py[\"']"
# a name that is known at run time only: getattr(prices, kind), vars(prices), prices.__dict__[kind]
ASKS_FOR_ANY_NAME = r"\bgetattr\(\s*[^,\n]+,(?!\s*[\"'][^\"'\n]*[\"']\s*[,)])|\b(vars|dir)\(\s*\w|\bgetmembers\(|\b__dict__\b"
# the same of an object that is not self, and what comes out is called: getattr(day, kind)(), call = getattr(day, kind) and call() below; dir(day) names all it has
OTHERS_CALL_PATTERN = re.compile(r"\bgetattr\(\s*(?!self\b|cls\b)[^,\n]+,(?!\s*[\"'][^\"'\n]*[\"']\s*[,)])[^\n]*\)\s*\("
                                 r"|\b(\w+)\s*:?=\s*getattr\(\s*(?!self\b|cls\b)[^,\n]+,(?!\s*[\"'][^\"'\n]*[\"']\s*[,)])(?s:.*?)\b\1\("
                                 r"|\b(submit|partial|Thread|Process|call_soon\w*|run_in_executor|to_thread|sync_to_async|apply\w*|map)\([^\n]*\bgetattr\(\s*(?!self\b|cls\b)[^,\n]+,(?!\s*[\"'])"
                                 r"|\bdir\(\s*(?!self\b|cls\b)\w|\bgetmembers\((?![^\n]*\b(isclass|ismodule)\b)")
BUILT_NAME_PATTERN = re.compile(r"\bf[\"'](\w+)\{|(?<!\w)[\"'](\w+)(?:[\"']\s*[+%]|%s|\{)")   # "show_" + kind, in a file that asks for names: getattr(day, name)
REGISTERS_PATTERN = re.compile(r"regist|receiver|hook|plugin|task|command|listen|subscri|expos|event|tool", re.IGNORECASE)
Unused = collections.namedtuple("Unused", "kind name file why")   # why: what shows it, "" for the usual words of the kind
ASKS_ITSELF_PATTERN = re.compile(r"\bsys\.modules\b|\bglobals\(\)|^def __getattr__|\bgetmembers\(|\bvars\(\)", re.MULTILINE)
ASKS_OWN_CLASS_PATTERN = re.compile(r"\bgetattr\(\s*(self|cls|type\(self\)|super\(\))\s*,(?!\s*[\"'][^\"'\n]*[\"']\s*[,)])|\bself\.__dict__\b|\bvars\(self\)|\bdir\(self\)|\bgetmembers\(\s*(self|cls|type\(self\))")
LIST_OF_APPS_PATTERN = re.compile(r"\b\w*APPS\w*\s*\+?=[^\])]*[\])]|^\s+name\s*=\s*[\"'][\w.]+[\"']\s*$", re.MULTILINE)   # Django loads the modules it knows of them
SETTINGS_PATTERN = re.compile(r"(settings|config|conf)[^/]*(/[^/]*)?\.py$")
STARTS_PROGRAMS = ("*.yml", "*.yaml", "*.toml", "*.tf", "*.json", "*.cfg", "*.ini", "*.sh", "*Dockerfile*", "*Makefile", "*Procfile")   # Handler: orders.lambda_handler
MOST_COPIES = 6   # of so many copies it is asked who uses them


class CannotTellError(Exception):
    """The search itself failed: a git without the regular expressions of Perl, no repository."""


# ---- what the repository says ----
PLAIN_WORD_PATTERN = re.compile(r"\w(?:.*\w)?", re.ASCII)
WORDS_PER_SEARCH = 200
MOST_NARROWED = 100   # names of files on one command line
NARROWED = {   # the places a search asks -> is this file one of them
    (): lambda path: True,
    ("*.py",): lambda path: path.endswith(".py"),
    (".", ":!*.py"): lambda path: not path.endswith(".py"),
    STARTS_PROGRAMS: lambda path: any(fnmatch.fnmatchcase(path, place) for place in STARTS_PROGRAMS),
}


def files_found(options, pattern, paths, shown="-l"):
    code, output, _error = CORE.run_process(["git", "-c", "core.quotepath=off", "-c", "grep.column=false", "-c", "grep.lineNumber=false", "grep", "--untracked", "-I", "--no-color",
                                            shown, *options, "-e", pattern, "--", *paths])
    if code not in (0, 1):   # 1: nothing found
        raise CannotTellError
    return tuple(output.splitlines())


@functools.lru_cache(maxsize=2)
def words_of_repository(_root):
    """(words that will be asked for and nobody has searched for yet, {word: the files with it})."""
    return set(), {}


def expect_files(file_paths, words=()):
    """unused_copy() is asked next about code of these files: the names of the modules and their folders are searched for together, and
    the words, about which files_with_word() is asked."""
    expected, found = words_of_repository(os.getcwd())
    names = {part for path in file_paths for part in re.sub(r"\.py$", "", path).split("/")}.union(words)
    expected.update(name for name in names - found.keys() if re.fullmatch(r"\w+", name, re.ASCII))


def files_with_word(word):
    expected, found = words_of_repository(os.getcwd())
    if word not in found:
        words = [word, *sorted(expected - {word})][:WORDS_PER_SEARCH] if word in expected else [word]
        expected.difference_update(words)
        found.update(files_of_words(words))
    return found[word]


def files_of_words(words):
    if len(words) == 1:
        return {words[0]: files_found(["-w", "-F"], words[0], ["."])}
    found = {word: {} for word in words}
    for line in files_found(["-w", "-E", "-o"], "|".join(words), ["."], shown="-H"):
        path, _, word = line.rpartition(":")
        found[word][path] = None
    return {word: tuple(paths) for word, paths in found.items()}


@functools.lru_cache(maxsize=None)
def files_with(pattern, *paths, word=""):
    """The files in which a line has it, those too that nobody has added to git. word: stands in every such line, so one quick search for it
    answers for most of the patterns with it."""
    if PLAIN_WORD_PATTERN.fullmatch(word) and paths in NARROWED:
        kept = [path for path in files_with_word(word) if NARROWED[paths](path)]
        if len(kept) <= MOST_NARROWED and not any(sign in path for path in kept for sign in '"\n'):
            return files_found(["-P"], pattern, [":(literal)" + path for path in kept]) if kept else ()
    return files_found(["-P"], pattern, paths or ["."])


@functools.lru_cache(maxsize=1)
def words_of_new_files():
    """The words of the Python files git does not know yet: the searches of the other checks do not see them."""
    _code, output, _error = CORE.run_process(["git", "-c", "core.quotepath=off", "ls-files", "-z", "--others", "--exclude-standard", "--", "*.py"])
    return {word for path in output.split("\0") if path for word in re.findall(r"\w+", CORE.read_text(path) or "")}


def is_guide(file_path):
    return bool(CORE.GUIDE_FILE_PATTERN.search(file_path))


@functools.lru_cache(maxsize=None)
def importers(file_path):
    word = re.escape(posixpath.basename(file_path)[:-len(".py")])
    return tuple(path for path in files_with(r"\b{}\b".format(word), "*.py", word=posixpath.basename(file_path)[:-len(".py")]) if path != file_path and CORE.imports_file(path, file_path))


def is_named_as_text(file_path, package, module):
    """app.prices or app/prices stands somewhere; a command line names prices.py or -m app.prices, in a guide too."""
    word, place = re.escape(module), re.escape(package)
    known = {file_path, *importers(file_path)}
    return any(path not in known and not is_guide(path) for path in files_with(r"\b{}[./]{}\b(?!\.(html?|txt|css|js|json|svg|png|md|ya?ml)\b)".format(place, word), word=module)) \
        or any(path != file_path for path in files_with(r"(^|[^\w/.-]|\./){0}\.py\b|\b(python\S*|-m)\s[^\n]*\b{0}\b|\b{0}:\w".format(word), ".", ":!*.py", word=module)) \
        or bool(files_with(r"(^|[\s\"'=]){}\.[A-Za-z_]\w*([\s\"',]|$)".format(word), *STARTS_PROGRAMS, word=module)) \
        or any(path not in known for path in files_with(r"[\"']{}\.[A-Za-z_]\w*[\"']".format(word), "*.py", word=module))


def may_be_loaded_at_run_time(file_path, folder, package, module):
    """A loader stands in the folder or above it, says the name of the module, or a text gives the package and leaves the rest open:
    import_module("app.backends." + name), EXPORTS = "app.backends"."""
    loaders = files_with(LOADS_MODULES, "*.py")
    for path in loaders:
        place = posixpath.dirname(path)
        if not place or folder == place or folder.startswith(place + "/") or re.search(r"[\"'][^\"'\n]*\b{}\b".format(re.escape(module)), CORE.read_text(path) or ""):
            return True
    word = re.escape(package)
    begun = re.compile(r"[\"'](?:[^\"'\n]*[.}}])?{0}\.(\w*)(?:\{{|%|[\"']\s*[+%])".format(word))
    whole = re.compile(r"[\"'](?:[^\"'\n]*[.}}])?{}\.?[\"']".format(word))
    for path in files_with(r"[\"'][^\"']*\b{}\b".format(word), "*.py", word=package):
        text = LIST_OF_APPS_PATTERN.sub("", CORE.read_text(path) or "")
        if any(module.startswith(rest) for rest in begun.findall(text)) or loaders and whole.search(text):
            return True
    if any(is_package_in_settings(folder[:end]) for end in (*(place for place, sign in enumerate(folder) if sign == "/"), len(folder))):
        return True
    return bool(loaders) and any(SETTINGS_PATTERN.search(path) for path in files_with(r"[\"']{}[\"']".format(re.escape(module)), "*.py", word=module))


@functools.lru_cache(maxsize=None)
def is_package_in_settings(folder):
    """SPIDER_MODULES = ["app.spiders"]: a library loads all below it. {"app.spiders": {...}} is a logger, the lists of apps are for Django."""
    word = re.escape(posixpath.basename(folder))
    named = re.compile(r"[\"'][\w.]+\.{0}[\"'](?!\s*:)|(MODULE|PACKAGE|IMPORT|INCLUDE|PATH|DIR)\w*\s*=[^=\n]*[\"']{0}[\"']".format(word))
    return any(SETTINGS_PATTERN.search(path) and named.search(LIST_OF_APPS_PATTERN.sub("", CORE.read_text(path) or "")) for path in files_with(r"[\"'][^\"']*\b{}\b".format(word), "*.py", word=posixpath.basename(folder)))


@functools.lru_cache(maxsize=None)
def is_never_loaded(file_path):
    """A module nothing loads, and each file that imports it is one too, all the way up."""
    pending, seen = [file_path], {file_path}
    while pending:
        path = pending.pop()
        if is_loaded_itself(path):
            return False
        above = set(importers(path)) - seen
        seen |= above
        pending.extend(above)
    return True


@functools.lru_cache(maxsize=None)
def is_loaded_itself(file_path):
    """Whoever imports it: a program, a module outside of a package, one that something names by its path or finds in its folder."""
    folder, _, file_name = file_path.rpartition("/")
    module, word = file_name[:-len(".py")], re.escape(file_name[:-len(".py")])
    tracked = outside_callers.tracked_files(os.getcwd())
    if file_path[:-len(".py")] + "/__init__.py" in tracked:   # shop/models.py beside shop/models/: every import takes the package
        return is_named_as_text(file_path, module, module) or any(path != file_path and not is_guide(path) for path in files_with(r"\b{}\.py\b".format(word)))
    if folder.endswith("templatetags") and module != "__init__" and file_path in tracked:   # {% load prices %} names it, or the builtins of the settings
        return any(path != file_path and not is_guide(path) for path in files_with(r"\b{}\b".format(word)))
    if not folder or module in FOUND_BY_NAME or FOUND_IN_FOLDER_PATTERN.search(file_path) or READ_BY_A_TOOL_PATTERN.search(file_path) or CORE.is_program_script(file_path) \
            or folder + "/__init__.py" not in tracked or works_when_loaded(file_path):
        return True
    package = posixpath.basename(folder)
    return any(not is_guide(path) for path in files_with(r"\b(from|import)\b.*\b{}\b".format(word), ".", ":!*.py", word=module)) \
        or takes_all_of(folder, module) or is_named_as_text(file_path, package, module) or may_be_loaded_at_run_time(file_path, folder, package, module)


DECLARES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Import, ast.ImportFrom, ast.Assign, ast.AnnAssign, ast.AugAssign, ast.Pass)


def works_when_loaded(file_path):
    """Something but definitions stands at the left edge, load_day(1) or a loop: a program somebody starts by hand, or a module that registers what it has."""
    tree = CORE.parsed_repository_file(file_path)
    return tree is None or any(not declares_only(item) or is_registered(item, tree) for item in tree.body)


def is_registered(item, tree):
    """@pool.register above a class: whoever keeps the pool loads the file. Not when the pool is of this file: @router.get(...) with its own router."""
    own = {target.id for other in tree.body if isinstance(other, ast.Assign) for target in other.targets if isinstance(target, ast.Name)}
    names = [re.split(r"[(]", ast.unparse(node))[0] for node in getattr(item, "decorator_list", ())]
    return any(REGISTERS_PATTERN.search(name.rpartition(".")[2]) and name.partition(".")[0] not in own for name in names)


def declares_only(item):
    if isinstance(item, ast.If):
        return "TYPE_CHECKING" in ast.unparse(item.test) or "version_info" in ast.unparse(item.test)
    if isinstance(item, ast.Try):
        return all(isinstance(inner, DECLARES) for inner in item.body)
    return isinstance(item, DECLARES) or isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant)


def takes_all_of(folder, module):
    """from . import *, or __all__ = ["views"]: the package hands its modules out by name."""
    text = CORE.read_text(folder + "/__init__.py") or ""
    return bool(re.search(r"\b{}\b|__getattr__|__path__".format(re.escape(module)), text))


@functools.lru_cache(maxsize=None)
def is_any_name_asked_of(file_path):
    """from app import prices as kinds; getattr(kinds, name): somebody asks the module for a name nobody can read here. getattr(row, name) of another
    object says nothing about it, only when the module itself is handed on: for part in (prices, orders)."""
    folder, _, file_name = file_path.rpartition("/")
    module = file_name[:-len(".py")]
    dotted = "{}.{}".format(posixpath.basename(folder), module)
    if ASKS_ITSELF_PATTERN.search(CORE.read_text(file_path) or "") or any(is_module_handed_on(CORE.parsed_repository_file(path), module) for path in importers(file_path)):
        return True
    if files_with(r"^\s*from\s+[\w.]*\b{}\s+import\s+\*".format(re.escape(module)), folder + "/__init__.py" if folder else "__init__.py"):   # the names are the package's too
        package = posixpath.basename(folder)
        if any(is_module_handed_on(CORE.parsed_repository_file(path), package) for path in files_with(ASKS_FOR_ANY_NAME, "*.py") if re.search(r"\bimport\b.*\b{}\b".format(re.escape(package)), CORE.read_text(path) or "")):
            return True
    return any(re.search(r"[\"']([\w.]*\.)?{}\b".format(re.escape(dotted)), CORE.read_text(path) or "") for path in files_with(ASKS_FOR_ANY_NAME, "*.py") if path != file_path)


def is_module_handed_on(tree, module):
    """The name of the module stands for itself and not before a dot: prices in getattr(prices, name), not in prices.total()."""
    if tree is None:
        return True
    names = {alias.asname or alias.name for node in import_nodes(tree) for alias in node.names if alias.name.rpartition(".")[2] == module}
    if not names:
        return False
    before_dot = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Attribute) and node.attr != "__dict__"}
    whole = {name.rpartition(".")[2] for name in names if "." in name}
    return any(isinstance(node, ast.Name) and node.id in names and id(node) not in before_dot
               or isinstance(node, ast.Attribute) and node.attr in whole and id(node) not in before_dot for node in ast.walk(tree))


# ---- the copies ----
def unused_copy(entry, hierarchy):
    """Unused(...) of the widest thing around this copy that nobody uses, None when each may be in use."""
    try:
        return unused_around(entry, hierarchy)
    except CannotTellError:
        return None


def unused_around(entry, hierarchy):
    if not entry.file.endswith(".py"):
        return None
    if is_never_loaded(entry.file):
        return unused_file(entry.file)
    if entry.kind in ("function", "method"):
        successor = line_of_successor(entry.file, entry.short_name, entry.line)
        if successor:
            return Unused("replaced", entry.name, entry.file, "the definition in line {} replaces it".format(successor))
    if READ_BY_A_TOOL_PATTERN.search(entry.file) or is_any_name_asked_of(entry.file):
        return None
    if entry.kind == "method":
        owner = CORE.unnamed_class(entry.file, line_of(entry), entry.short_name) if "." not in entry.owner else ""
        if owner and owner not in words_of_new_files() and CORE.place_of_use(entry.file, line_of(entry), entry.short_name, True) != CORE.IN_MESSAGE:   # a message tells people to use it
            return Unused("class", owner, entry.file, "")
        if is_unused(entry, entry.short_name, line_of(entry), True) and not is_called_by_any_name(entry, hierarchy):
            return Unused("method", entry.name, entry.file, "")
        return left_over(entry, hierarchy)
    top = entry.name.partition(".")[0]
    node = CORE.top_definition(entry.file, top) if entry.kind == "function" else None
    if node is None or top != entry.name and is_handed_over(node):
        return None
    return Unused("function", top, entry.file, "") if is_unused(entry, top, node.lineno, False) else None


def unused_file(file_path):
    above = importers(file_path)
    why = "" if not above else "only {} imports it, which nothing imports".format(above[0]) if len(above) == 1 else "only files that nothing loads import it ({}{})".format(
        above[0], " and {} more".format(len(above) - 1))
    return Unused("file", file_path, file_path, why)


def left_over(entry, hierarchy):
    """A method whose name is read, but not for this copy."""
    if entry.short_name in words_of_new_files():
        return None
    proof = is_left_by_its_class(entry, hierarchy) if not is_called_by_any_name(entry, hierarchy) else None
    return Unused("method" if proof[0] == "sure" else "method of a base", entry.name, entry.file, proof[1]) if proof else None


def surely_unused(entry, hierarchy, or_for_others=False):
    """What unused_copy() says when the rule of unused code proves it too, and nobody outside can use it; None otherwise. A file nobody imports may
    be run by hand: of such a file the function or the class itself has to be unused. or_for_others: also when nothing but this is open, that
    somebody may install the project as a library."""
    if entry.kind == "function" and entry.file.endswith(".py"):   # the quick question first: most functions are called
        node = CORE.top_definition(entry.file, entry.name.partition(".")[0])
        if node is not None and CORE.is_read_by_code(entry.file, node.lineno, node.name, False) and not line_of_successor(entry.file, entry.short_name, entry.line):
            return None
    unused = unused_copy(entry, hierarchy)
    if unused is None or unused.kind == "replaced":
        return unused
    name = entry.name.partition(".")[0]
    if unused.kind == "file":
        node = CORE.top_definition(entry.file, name)
        kind = "class" if isinstance(node, ast.ClassDef) else "function"
        if node is None or CORE.is_read_by_code(entry.file, node.lineno, name, False) or CORE.may_be_called_from_outside(entry.file, node.lineno, name, False):
            return None
        unused = Unused(kind, name, entry.file, "")
    if unused.kind not in ("function", "class", "method") or may_be_used_outside(unused) and not or_for_others:
        return None
    if unused.kind != "method" and CORE.top_definition(entry.file, unused.name.partition(".")[0]) is None:
        return None   # try: from lib import Rows; except ImportError: class Rows: the rule of unused code asks only for definitions of the module itself
    place = entry.file, line_of_unused(entry, unused), unused.name.rpartition(".")[2], unused.kind
    if may_be_used_outside(unused):
        return unused if CORE.open_doubt(*place) == CORE.MAYBE_LIBRARY and not CORE.doubt_about_users(*place) else None
    return unused if not CORE.open_doubt(*place) else None


def line_of_unused(entry, unused):
    """The line of its definition, where the rule of unused code tells it."""
    return line_of(entry) if unused.kind == "method" else CORE.top_definition(entry.file, unused.name.partition(".")[0]).lineno


def unused_method(entry, hierarchy):
    """The same of one method of a copied class: its class is in use."""
    try:
        return left_over(entry, hierarchy) if entry.kind == "method" and entry.file.endswith(".py") and not is_any_name_asked_of(entry.file) else None
    except CannotTellError:
        return None


def is_called_by_any_name(entry, hierarchy):
    """getattr(day, action) somewhere: the object may be of the class. getattr(self, action) asks the classes of one family, and so does every call
    of a private method."""
    files = {entry.file, *(path for path, _name in around_class((entry.file, entry.owner), hierarchy))}
    if any(ASKS_OWN_CLASS_PATTERN.search(CORE.read_text(path) or "") for path in files):
        return True
    begun, is_free = names_asked_for()
    return entry.short_name.startswith(begun) or is_free and not entry.short_name.startswith("_")


@functools.lru_cache(maxsize=1)
def names_asked_for():
    """((the beginnings of names that are put together, "show_" + kind), whether any name at all is asked of some object and called)."""
    texts = [CORE.read_text(path) or "" for path in files_with(r"\bgetattr\(|\bdir\(|\bgetmembers\(", "*.py")]
    begun = tuple({first or second for text in texts for first, second in BUILT_NAME_PATTERN.findall(text)})
    return begun, any(OTHERS_CALL_PATTERN.search(text) for text in texts)


def unused_class(file_path, name):
    """The same of a whole class, by its name."""
    try:
        return unused_file_or_class(file_path, name)
    except CannotTellError:
        return None


def unused_file_or_class(file_path, name):
    if not file_path.endswith(".py"):
        return None
    if is_never_loaded(file_path):
        return unused_file(file_path)
    if READ_BY_A_TOOL_PATTERN.search(file_path) or is_any_name_asked_of(file_path) or name in words_of_new_files():
        return None
    node = CORE.top_definition(file_path, name)
    return Unused("class", name, file_path, "") if node is not None and CORE.is_unnamed_class(file_path, node) else None


def is_unused(entry, name, line, is_method):
    """No code reads the function, no decorator registers it, no library asks for it."""
    if name.startswith(("test", "__")) or not decorators_only_wrap(entry):
        return False
    return name not in words_of_new_files() and not CORE.is_read_by_code(entry.file, line, name, is_method) and not CORE.may_be_called_from_outside(entry.file, line, name, is_method)


def decorators_only_wrap(entry):
    tree = CORE.parsed_repository_file(entry.file)
    node = next((node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == entry.short_name
                 and entry.line <= node.lineno <= entry.end_line), None) if tree is not None else None
    quiet = {re.split(r"[(]", text)[0].rpartition(".")[2] for text in decorators_of(entry)} <= QUIET_DECORATORS
    return quiet or node is not None and all(map(CORE.only_wraps, node.decorator_list))


def is_handed_over(node):
    """@app.command() def move_groups(): somebody gets the function, and with it those inside of it."""
    return not all(CORE.only_wraps(item) or ast.unparse(item).partition("(")[0].rpartition(".")[2] in QUIET_DECORATORS for item in node.decorator_list)


def may_be_used_outside(unused):
    """The repository is a package that others install, or a host program loads it: who uses its public names is not known."""
    kind, name, file_path, _why = unused
    if kind == "replaced":
        return False
    if any(part.startswith("_") and not part.startswith("__") for part in re.split(r"[./]", name)):
        return False
    return CORE.has_host_manifest(file_path) or outside_callers.is_published_module(file_path) \
        or kind != "file" and outside_callers.is_exported_name(file_path, name.partition(".")[0]) \
        or not CORE.is_run_as_service(file_path) and any(CORE.INSTALLED_PATTERN.search(text) for _start, text in CORE.package_descriptions(file_path.rpartition("/")[0], os.getcwd()))


# ---- the text ----
def told(unused):
    kind, name, file_path, why = unused
    if kind == "file":
        return "the file {}, {}".format(name, why or "nothing imports it")
    if kind == "replaced":
        return "the first {} in {}, {}".format(name, file_path, why)
    return "the unused {} {} in {}, {}".format(kind, name, file_path, why or "no code {} it".format("names" if kind == "class" else "calls"))


def shown(unused):
    kind, name, file_path, _why = unused
    return name if kind == "file" else "{} in {}".format(name, file_path)


def advice_for_unused(fix, sides):
    """The advice for copies of which nobody uses some. fix: the one for copies in use; sides: of each copy what unused_copy() says, the two that are told first."""
    unused = [side for side in sides if side is not None]
    by_base = [side for side in unused if side.kind == "method of a base"]
    if by_base:   # its base class is of a library
        return "delete {} when the class it extends does not call it either, {}; otherwise {}".format(shown(by_base[0]), by_base[0].why, fix) if len(unused) == 1 else fix
    outside = list(dict.fromkeys(side for side in unused if may_be_used_outside(side)))
    if len(outside) > 1 or outside and len(unused) > 1:   # public names of a library: that nothing here calls them says nothing
        return fix
    if outside:
        return "delete {} when nobody outside uses it, no code here does; otherwise {}".format(shown(outside[0]), fix)
    if not unused:
        return fix
    dead = " and ".join(map(told, dict.fromkeys(unused)))
    left = len(sides) - len(unused)
    if not left:
        return "nobody uses {} copy: delete {}".format("either" if len(sides) == 2 else "any", dead)
    if left == 1:
        return "delete {}: do not merge the two".format(dead) if len(sides) == 2 else "delete {}: one copy is left, there is nothing to merge".format(dead)
    return "delete {}; {}".format(dead, "for the copies that are left: " + fix if not any(sides[:2]) else "then keep the work of the copies that are left in one place")


def advice_for_methods(fix, sides, names):
    """Some of the equal methods of two classes run for nothing in one of them. sides: of each method what unused_method() says, here and there."""
    for side, name in zip(sides, names):
        dead = [found for found in side if found is not None and found.kind != "method of a base"]
        if dead:
            methods = " and ".join(found.name.rpartition(".")[2] for found in dead)
            why = dict.fromkeys(found.why for found in dead)
            return "delete {} of {}: {}{}".format(methods, name, "; ".join(why), "; for the others: " + fix if len(dead) < len(side) else "")
    return fix
