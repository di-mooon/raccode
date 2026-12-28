"""Literals that repeat an existing constant."""
import codecs
import collections
import functools
import os
import re
import sys

from raccode.core import (
    CHECK, allow_comment_codes, finding_rule_id, is_needed, is_silent_rule, is_test_file, read_text, run_git,
    source_lines_of, sub_rule_of,
)
from raccode.syntax import (
    CONSTANT_NAME_PATTERN, ast, attribute_chain, build_parent_map, called_name, constant_value, is_literal_text,
    iterate_constant_assignments, literal_value, node_source, parse_python, subscript_key, value_kind, walk_nodes,
)
from raccode.js import JS_OBJECT_START_PATTERN, script_tokens, script_type_declaration_indexes
from raccode.shapes import COMPOUND_STATEMENT_TYPES
from raccode.index import is_meaningful_constant_value, parsed_repository_file
from raccode.rules.kept_apart import are_versions, is_module_of_others, is_written_outside, says_why_twice
from raccode.rules.status_codes import status_to_use
from raccode.shared import project_model
from raccode.slots.api import ConstantSlots
from raccode.slots.habit import Habit
from raccode.slots.memory import Allowance, collected_by_budget
from raccode.slots.one_fact import OneFact
from raccode.slots.rules import BY_NAME, ConstantFinding, ConstantRules
from raccode.slots.vocabulary import literal_of
from raccode.facts import (
    MAXIMUM_CONSTANTS_IN_MESSAGE, imported_module_files, is_frozen_constant_file, is_rehearsal_script, is_test_module,
    name_words,
)

# Calls whose text arguments are field or attribute names, not values that need a constant
FIELD_NAME_CALLS = {
    "values", "values_list", "order_by", "select_related", "prefetch_related", "only", "defer", "distinct",
    "latest", "earliest", "F", "Prefetch", "Count", "Sum", "Avg", "Max", "Min", "OuterRef", "getattr", "hasattr",
    "setattr", "delattr",
}
# Keyword arguments where a text is a name or a label, not a value that needs a constant
ALLOWED_TEXT_KEYWORDS = {
    "related_name", "related_query_name", "verbose_name", "verbose_name_plural", "help_text", "db_table",
    "db_column", "name", "app_label", "to_field", "source", "lookup_field", "lookup_url_kwarg", "template_name",
    "prefix", "url_path", "url_name", "basename", "update_fields", "fields", "ordering", "label", "default",
}


def named_and_nested_constant_lines(syntax_tree):
    """(lines of assignments at module level and in class bodies: a literal there already has a name; lines of
    UPPER_CASE assignments inside a module-level if/try/with: definitions of constants like the module-level ones)."""
    line_numbers, nested_constant_lines = set(), set()

    def visit(body, constants_only):
        for statement in body:
            if isinstance(statement, ast.ClassDef):
                visit(statement.body, False)
            elif isinstance(statement, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
                if not constants_only or all(isinstance(target, ast.Name) and CONSTANT_NAME_PATTERN.match(target.id)
                                             for target in targets):
                    statement_lines = range(statement.lineno, getattr(statement, "end_lineno", statement.lineno) + 1)
                    line_numbers.update(statement_lines)
                    if constants_only:
                        nested_constant_lines.update(statement_lines)
            elif isinstance(statement, COMPOUND_STATEMENT_TYPES) and not isinstance(statement, (ast.For, ast.AsyncFor, ast.While)):
                # module level: if VALUE == '': VALUE = 30 / try: ... except: VALUE = 30 names the value too
                for inner_body in [getattr(statement, field, None) or [] for field in ("body", "orelse", "finalbody")] + [
                        handler.body for handler in getattr(statement, "handlers", [])]:
                    visit(inner_body, True)
    visit(syntax_tree.body, False)
    return line_numbers, nested_constant_lines


SCRIPT_IMPORT_CLAUSE_PATTERN = re.compile(
    r"""\bimport\s+(?:type\s+)?([^'";]*?)\s+from\s+['"]([^'"]+)['"]"""
    r"""|\b(?:const|let|var)\s+(\{[^}]*\}|[A-Za-z_$][\w$]*)\s*=\s*(?:await\s+)?(?:require|import)\s*\(\s*['"]([^'"]+)['"]""")


def script_import_specifiers(source_text):
    """{local name: (module specifier, imported name)} of a JavaScript or TypeScript file, every way of writing:
    import X from 'm' (default), import { A, B as C } from 'm', import * as NS from 'm', import type { T },
    const { A } = require('m'), const X = require('m'), const { A: B } = await import('m'). A namespace or a whole
    module binds the name '*'."""
    bindings = {}
    for match in SCRIPT_IMPORT_CLAUSE_PATTERN.finditer(source_text):
        clause, specifier = (match.group(1), match.group(2)) if match.group(2) else (match.group(3), match.group(4))
        clause = clause or ""
        braces = re.search(r"\{([^}]*)\}", clause)
        for item in (braces.group(1).split(",") if braces else []):
            item = re.sub(r"^\s*type\s+", "", item).strip()
            if not item:
                continue
            parts = re.split(r"\s+as\s+|\s*:\s*", item)
            bindings[parts[-1].strip()] = (specifier, parts[0].strip())
        rest = re.sub(r"\{[^}]*\}", "", clause).strip(" ,")
        namespace = re.search(r"\*\s*as\s+([A-Za-z_$][\w$]*)", rest)
        if namespace:
            bindings[namespace.group(1)] = (specifier, "*")
        elif re.match(r"^[A-Za-z_$][\w$]*$", rest):
            bindings[rest] = (specifier, "default" if match.group(2) else "*")
    return bindings


# Linters report every number without a name (ruff PLR2004, wemake WPS432). These checks report only what needs the
# repository: the value already has a name, and the place clearly means the same thing as that name.

def outer_context(node, parent_by_node):
    """The first parent that is not a list, tuple, set, starred value, conditional or boolean expression or
    (Python 3.8) Index, and the child under it."""
    parent = parent_by_node.get(node)
    current_node = node
    while parent is not None and (isinstance(parent, (ast.List, ast.Tuple, ast.Set, ast.Starred, ast.IfExp, ast.BoolOp))
                                  or type(parent).__name__ == "Index"):
        current_node = parent
        parent = parent_by_node.get(parent)
    return current_node, parent


def is_named_by_context(node, parent_by_node, allowed_keywords):
    """A literal whose meaning is given by where it stands: an index, a field name argument, a known keyword,
    a dictionary key, a default value of a parameter, a docstring or a part of an f-string."""
    child, parent = outer_context(node, parent_by_node)
    if parent is None:
        return False
    if isinstance(parent, (ast.Subscript, ast.Slice, ast.JoinedStr, ast.arguments, ast.Expr)):
        return True
    if isinstance(parent, ast.keyword):
        return parent.arg in allowed_keywords
    if isinstance(parent, ast.Call) and child in parent.args:
        return called_name(parent) in FIELD_NAME_CALLS
    if isinstance(parent, ast.Dict) and child in parent.keys:
        return True
    return False


def is_inside_meta_class(node, parent_by_node):
    current_node = parent_by_node.get(node)
    while current_node is not None:
        if isinstance(current_node, ast.ClassDef) and current_node.name == "Meta":
            return True
        current_node = parent_by_node.get(current_node)
    return False


def describe_places(places, most=MAXIMUM_CONSTANTS_IN_MESSAGE):
    return ", ".join("{} ({}:{})".format(name, file_path, line_number)
                     for name, file_path, line_number in places[:most])


# Words of constant names that say how much, how long or what kind of value, not what it is about: two constants
# sharing only these (CACHE_TIMEOUT and LOCK_TIMEOUT, MAX_RETRIES of two tasks) mean different things.
GENERIC_NAME_WORDS = {
    "max", "min", "maximum", "minimum", "limit", "count", "size", "length", "len", "num", "number", "total",
    "default", "def", "timeout", "second", "sec", "secs", "s", "ms", "minute", "hour", "day", "time", "ttl",
    "interval", "delay", "backoff", "retry", "retries", "attempt", "batch", "chunk", "page", "per", "item", "byte",
    "kb", "mb", "value", "key", "name", "url", "path", "dir", "file", "version", "api", "request", "entry", "task",
    "job", "prefix", "suffix", "cache", "lifetime", "enabled", "threshold", "window", "rate", "level", "id", "type", "mode", "format", "base", "the",
    "of", "in", "for", "to", "is", "at", "on", "by", "and", "or", "a", "an", "str", "string", "text", "label", "tag",
    "after", "before", "until", "since", "from", "with",
}
# Words of the place of a literal that name nothing: self.data.get(...), kwargs, objects
CONTEXT_WORD_STOPLIST = {"value", "field", "validator", "serializer", "model", "form", "get", "set", "self", "cls",
                         "object", "kwargs", "args", "default", "data", "request", "obj", "item", "str",
                         "dict", "list", "append", "add", "update", "pop", "this", "props", "result", "x", "e", "raw",
                         "new", "old", "current", "prev", "next", "my"}
# Words of what a place sets: a member named as the text and of two words fits the place by them alone
# (type: 'project-notification' and TriggerEventSource.ProjectNotification)
KIND_WORDS = {"type", "kind", "state", "role", "mode", "code", "source", "category", "event", "action", "stage"}
# Of these, a word a place and a class share means the same set (role = 'webhook' and Roles): every model has a
# status and a type, so 'state' and 'type' alone join unrelated enums (migration.status and InstanceState)
SHARED_KIND_WORDS = KIND_WORDS - {"type", "state"}
ANSIBLE_DOCUMENTATION_NAMES = {"DOCUMENTATION", "EXAMPLES", "RETURN"}   # every Ansible module has its own, by the API
SETTINGS_PATH_PATTERN = re.compile(r"(?:^|/)settings/|settings[^/]*\.py$|(?:^|/)defaults\.py$")


def normal_word(word):
    """roles -> role, types -> type, status -> state: words of two names compared as one."""
    word = word.lower()
    if word in ("status", "statuses", "states"):
        return "state"
    if len(word) > 3 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us")):
        return word[:-1]
    return word


def normal_words(name):
    return {normal_word(word) for word in name_words(name)}


def is_unrelated_constant_file(file_path, constant_file):
    """A constant of a test, a migration, or of another settings file than the code: a value that is equal by
    chance or on purpose."""
    if is_test_file(constant_file) or is_frozen_constant_file(constant_file):
        return True
    return constant_file != file_path and bool(SETTINGS_PATH_PATTERN.search(file_path)) \
        and bool(SETTINGS_PATH_PATTERN.search(constant_file))


MINIMUM_SHARED_SUBJECT_WORDS = 2
MONOREPO_FOLDERS = {"apps", "packages", "libs", "services", "plugins", "modules", "projects", "src"}


def code_root(file_path):
    """The top folder of a file (apps/web for a monorepo): analyzer/ shipped to a guest machine and lib/ of the host,
    cvat-sdk/ and cvat/ are separate programs that cannot import each other."""
    parts = file_path.split("/")
    return "/".join(parts[:2] if parts[0] in MONOREPO_FOLDERS else parts[:1]) if len(parts) > 1 else ""


def is_same_meaning_name(name, value, other_name):
    """NVIDIA_SMI_TIMEOUT of two modules, ANALYTICS_GATHER_INTERVAL and AUTOMATION_ANALYTICS_GATHER_INTERVAL,
    OPENROUTER_URL and OPENROUTER_MODELS_URL of one address: one name holds all words of the other, and they share
    a word about the subject (the same name), two of them, or one for a specific text. Words like MAX, TIMEOUT,
    BATCH or REQUEST alone say nothing (REQUEST_TIMEOUT_SECONDS = 10 of two clients, MAX_ENTRIES and
    MAX_LISTING_ENTRIES)."""
    own_words, other_words = normal_words(name), normal_words(other_name)
    subject_words = (own_words & other_words) - GENERIC_NAME_WORDS
    if not subject_words or not (own_words <= other_words or other_words <= own_words):
        return False
    is_specific_text = isinstance(value, str) and is_specific_value(value)
    return own_words == other_words or len(subject_words) >= MINIMUM_SHARED_SUBJECT_WORDS or is_specific_text


def is_self_named_text(name, value):
    """FAILED = 'failed', OFF = 'off': a name that only spells its text; two modules each have their own."""
    return isinstance(value, str) and letters_of(name) == letters_of(value)


# A program of the system ('/usr/bin/open', '/dev/null'): a fact of the platform, each module may name it.
SYSTEM_PATH_PATTERN = re.compile(r"^/(?:usr/(?:local/)?)?s?bin/|^/(?:dev|proc|sys)/")
# A registered media type without parameters ('application/json'): the standard names it, like a system path.
STANDARD_MEDIA_TYPE_PATTERN = re.compile(r"^(?:application|text|image|audio|video|multipart|font)/[\w.+-]+$")
# How much one step reads or fetches (BUFSIZE, SCROLL_PAGE_SIZE, BATCH_SIZE): each module tunes its own.
STEP_SIZE_NAME_PATTERN = re.compile(r"(?:^|_)(?:BUF(?:FER)?_?SIZE|(?:PAGE|BATCH|CHUNK|BLOCK|READ)(?:_SIZE)?)$")


def is_standard_text(value):
    return bool(SYSTEM_PATH_PATTERN.match(value) or STANDARD_MEDIA_TYPE_PATTERN.match(value))


def is_independent_constant(file_path, name, value):
    """A value that every place may write on its own: in a smoke or rehearsal script, a system program path, or the
    step size of one reader (BUFSIZE = 512 of a log reader and of a guest module)."""
    if is_rehearsal_script(file_path):
        return True
    if isinstance(value, str):
        return is_standard_text(value)
    return bool(STEP_SIZE_NAME_PATTERN.search(name.rsplit(".", 1)[-1].upper()))


# ---- whether a constant can be imported where a value is written (USE_EXISTING_CONSTANT, DUPLICATE_CONSTANT) ----

PROGRAM_GUARD_PATTERN = re.compile(r"^if\s+__name__\s*==\s*['\"]__main__['\"]\s*:", re.M)

ANSIBLE_MODULE_PATTERN = re.compile(r"^DOCUMENTATION\s*=", re.M)   # with AnsibleModule: shipped alone to the host


SAMPLE_MODULE_PATTERN = re.compile(r"(?i)(?:^|[/_.-])(?:example|sample|template|dist)\.py$")   # config.example.py: whoever installs it copies it to config.py
MINIMUM_VARIANT_NAMES = 8


@functools.lru_cache(maxsize=None)
def constant_names_of(file_path):
    syntax_tree = parsed_repository_file(file_path)
    return frozenset(name for name, _, _ in iterate_constant_assignments(syntax_tree) if "." not in name) if syntax_tree is not None else frozenset()


def are_variants_of_one_module(file_path, constant_file):
    """strings_en.py and strings_base.py, a solver for each library: most names of both modules are the same. Each is the whole module
    of its variant; a single constant taken from the other one ties the two together."""
    own, other = constant_names_of(file_path), constant_names_of(constant_file)
    return len(own & other) >= MINIMUM_VARIANT_NAMES and 2 * len(own & other) > max(len(own), len(other)) and not imports_file(file_path, constant_file) \
        and not imports_file(constant_file, file_path)


WORK_AT_IMPORT_CALLS = {"parse_args", "open", "print", "input", "run", "main", "exit"}


@functools.lru_cache(maxsize=None)
def works_at_import(file_path):
    """The module reads a file, its arguments or prints outside of functions and of the __main__ guard: whoever imports a constant from
    it starts the program."""
    syntax_tree = parsed_repository_file(file_path) if file_path.endswith(".py") else None
    waiting = [node for node in (syntax_tree.body if syntax_tree is not None else [])]
    while waiting:
        node = waiting.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)) or isinstance(node, ast.If) and any(
                isinstance(item, ast.Name) and item.id == "__name__" for item in ast.walk(node.test)):
            continue
        if isinstance(node, ast.Call) and called_name(node) in WORK_AT_IMPORT_CALLS:
            return True
        waiting.extend(ast.iter_child_nodes(node))
    return False


@functools.lru_cache(maxsize=None)
def is_program_script(file_path):
    """A file that runs as a program: `if __name__ == "__main__":` at module level, an Ansible module (copied alone
    to the managed host), or a Python file whose name is no module name (suds-to-pyvmomi.py cannot be imported)."""
    if not file_path.endswith(".py"):
        return False
    if not os.path.splitext(os.path.basename(file_path))[0].isidentifier():
        return True
    text = read_text(file_path)
    return bool(PROGRAM_GUARD_PATTERN.search(text)) or (
        bool(ANSIBLE_MODULE_PATTERN.search(text)) and "AnsibleModule" in text)


@functools.lru_cache(maxsize=None)
def module_file_stems(file_path):
    """Path stems of the modules a file imports (see imported_module_files and script_imported_stems)."""
    if file_path.endswith(".py"):
        syntax_tree = parsed_repository_file(file_path)
        return imported_module_files(syntax_tree, file_path) if syntax_tree is not None else frozenset()
    return script_imported_stems(read_text(file_path), file_path)


@functools.lru_cache(maxsize=None)
def file_stem(file_path):
    """a/b/models for a/b/models.py, a/b for a/b/__init__.py or a/b/index.ts."""
    stem = SCRIPT_EXTENSION_PATTERN.sub("", file_path) if not file_path.endswith(".py") else file_path[:-3]
    for package_file in ("/__init__", "/index"):
        if stem.endswith(package_file):
            return stem[:-len(package_file)]
    return stem


def imports_file(importer, imported, at_load=False):
    """The file importer imports the module of the file imported (directly): absolute imports match the end of the
    path, relative ones are resolved. at_load: only imports that run when the module loads (not inside a function or
    a class)."""
    stem = file_stem(imported)
    stems = load_module_file_stems(importer) if at_load else module_file_stems(importer)
    return any(stem == other or stem.endswith("/" + other) for other in stems)


def load_time_nodes(syntax_tree):
    """The nodes of a module that run when it loads: its body and the blocks of its if, try and with, not the bodies
    of functions and classes."""
    pending = list(getattr(syntax_tree, "body", []))
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        yield node
        pending.extend(ast.iter_child_nodes(node))


@functools.lru_cache(maxsize=None)
def load_module_file_stems(file_path):
    """Path stems of the modules a Python file imports when it loads (see module_file_stems)."""
    syntax_tree = parsed_repository_file(file_path) if file_path.endswith(".py") else None
    if syntax_tree is None:
        return module_file_stems(file_path)
    module = ast.Module(body=[node for node in load_time_nodes(syntax_tree)
                              if isinstance(node, (ast.Import, ast.ImportFrom))], type_ignores=[])
    return imported_module_files(module, file_path)


def imports_folder_module(file_path, folder):
    """The file imports a module of the folder: scripts of .github/release that import relmgr and backport share
    their folder as modules."""
    stems = module_file_stems(file_path)
    return any(file_stem(other).rsplit("/", 1)[0] == folder and any(
        file_stem(other) == stem or file_stem(other).endswith("/" + stem) for stem in stems)
        for other in folder_python_files(folder))


@functools.lru_cache(maxsize=None)
def folder_python_files(folder):
    try:
        return tuple(os.path.join(folder, name).replace("\\", "/") if folder else name
                     for name in sorted(os.listdir(folder or ".")) if name.endswith(".py"))
    except OSError:
        return ()


def is_unimportable_constant(file_path, place, value=None):
    """The constant cannot be imported where the value is written: a private name (_NAME) of another module (not
    for a path or an address: '/etc/app/settings.yaml' is that file wherever it is written), a
    constant of a program script the file does not import (each script is its own program), or a constant of a
    module that imports the file (importing it back makes a cycle). A file that imports the module of the constant
    only inside a function while that module imports the file when it loads keeps the cycle open on purpose: the
    module-level import the constant needs would close it."""
    name, constant_file = place[0], place[1]
    if not file_path or constant_file == file_path:
        return False
    if (name.split(".")[0].startswith("_") or name.rsplit(".", 1)[-1].startswith("_")) and not (
            isinstance(value, str) and "/" in value):
        return True
    if is_program_script(constant_file) and not imports_file(file_path, constant_file) \
            and not imports_folder_module(file_path, os.path.dirname(constant_file)):
        return True   # a script of a folder whose modules the file does not import is its own program
    if not imports_file(constant_file, file_path):
        return False
    return not imports_file(file_path, constant_file) or (
        imports_file(constant_file, file_path, at_load=True) and not imports_file(file_path, constant_file, at_load=True))


@functools.lru_cache(maxsize=None)
def top_level_class_names(file_path):
    """Names of the top-level classes and functions of a module: the interface a plugin module implements."""
    syntax_tree = parsed_repository_file(file_path) if file_path.endswith(".py") else None
    return frozenset(node.name for node in getattr(syntax_tree, "body", [])
                     if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)))


def are_sibling_plugins(file_path, constant_file):
    """Two modules of one folder that each define a class or a function of the same name and do not import each
    other: one plugin per module (cloudinit/distros/gentoo.py and debian.py each have class Distro, each
    DataSource*.py has get_datasource_list, each cobbler authorization module has register, each Ansible module has
    main). Each plugin sets its own values; a constant of the other plugin is equal by chance or by the platform,
    not a shared definition."""
    return constant_file != file_path and os.path.dirname(constant_file) == os.path.dirname(file_path) \
        and bool(top_level_class_names(file_path) & top_level_class_names(constant_file)) \
        and not imports_file(file_path, constant_file) and not imports_file(constant_file, file_path)


SCRIPT_EXPORT_PATTERN = (r"^\s*export\s+(?:default\s+)?(?:declare\s+)?"
                         r"(?:const\s+|let\s+|var\s+|enum\s+|const\s+enum\s+){}\b")


@functools.lru_cache(maxsize=None)
def is_exported_script_name(constant_file, name):
    """The JavaScript or TypeScript file exports the name: export const NAME, export enum NAME, export { NAME },
    module.exports = { NAME }, exports.NAME = ."""
    text, escaped = read_text(constant_file), re.escape(name)
    return bool(re.search(SCRIPT_EXPORT_PATTERN.format(escaped), text, re.M)
                or re.search(r"\bexport\s*\{{[^}}]*\b{}\b".format(escaped), text)
                or re.search(r"\bmodule\.exports\s*=\s*\{{[^}}]*\b{}\b".format(escaped), text)
                or re.search(r"\b(?:module\.)?exports\.{}\s*=".format(escaped), text))


# export const glossaryDirectory = 'x': the other module, whose own copy is not exported, can import this one
EXPORTED_DEFINITION_PATTERN = re.compile(r"^\s*export\s+(?:const|let|var)\s")


SCRIPT_ANY_EXPORT_PATTERN = re.compile(r"^\s*export\b|\bmodule\.exports\b|\bexports\.\w+\s*=", re.M)


@functools.lru_cache(maxsize=None)
def is_script_program(constant_file):
    """A JavaScript or TypeScript file that exports nothing: a program run on its own (a seed script, a bundle entry),
    not a module another file imports."""
    return not SCRIPT_ANY_EXPORT_PATTERN.search(read_text(constant_file))


def is_unimportable_script_constant(file_path, place):
    """A script constant the place cannot take: of a file that exports nothing (const ADMIN_EMAIL of a seed script),
    or of a module that imports this file (a cycle). A constant the module does not export is left out before
    (is_exported_script_name)."""
    constant_file = place[1]
    if constant_file == file_path:
        return False
    if is_script_program(constant_file):
        return True
    return imports_file(constant_file, file_path) and not imports_file(file_path, constant_file)


# Words of a comment that say a value is kept apart on purpose: "needs its own ceiling. Matches the budget X uses"
OWN_VALUE_COMMENT_PATTERN = re.compile(r"\b(?:own|separate(?:ly)?|independent(?:ly)?|deliberately|on purpose|"
                                       r"intentionally)\b", re.IGNORECASE)
INDEPENDENT_SETTING_SUBJECT_WORDS = 2   # a name with fewer words about its subject is a setting each module has


@functools.lru_cache(maxsize=None)
def names_of_many_values(repository_index, language):
    """Short names that module constants of the repository (Python or script) have with different values."""
    first, found = {}, set()
    for (item_language, _, value), places in repository_index.constants_by_value.items():
        if item_language == language:
            found.update(name for name, _, _ in places if "." not in name and first.setdefault(name, value) != value)
    return found


def is_specific_text(value):
    """A text only one meaning has: an address, a dotted or path name, a marker (__owner_id__), an identifier with
    dashes, a sentence."""
    return is_specific_value(value) or ("-" in value and len(value) >= MINIMUM_SPECIFIC_TEXT_LENGTH) \
        or bool(re.match(r"^__\w+__$", value)) or len(value.split()) >= 3


def are_private_copies(file_path, name, place):
    """Both constants are private (_ATLASSIAN_ACCOUNT_TYPE of a connector and of its enterprise twin) and neither
    module imports the other: each keeps its own detail; a public one or an import makes it a shared value."""
    constant_file = place[1]
    return constant_file != file_path and name.startswith("_") and place[0].startswith("_") \
        and not imports_file(file_path, constant_file) and not imports_file(constant_file, file_path)


def is_independent_setting(file_path, name, value, place, repository_index):
    """Two modules that do not import each other (two datasources, two notification backends, two UI pages) each
    set a value of their own: a number or a common text under a name of at most one subject word (MD_RETRIES = 30,
    WEBSOCKET_TIMEOUT = 30, ICON_RUNNING = 'state_running'), or a name other modules give another value (MD_RETRIES = 60
    of a third datasource). A specific text ('wallet.payments.watch') or a name of several subject words
    (PUBLIC_APPEND_DEFAULT_MAX_ROWS_PER_SOURCE) is one meaning written twice."""
    constant_file = place[1]
    if constant_file == file_path or imports_file(file_path, constant_file) or imports_file(constant_file, file_path):
        return False
    if isinstance(value, str) and is_specific_text(value):
        return False
    language = "python" if file_path.endswith(".py") else "script"
    if name in names_of_many_values(repository_index, language):
        return True
    subject_words = normal_words(name) - GENERIC_NAME_WORDS - KIND_WORDS - CONTEXT_WORD_STOPLIST - {"icon", "color"}
    module_words = normal_words(os.path.splitext(os.path.basename(file_path))[0]) | normal_words(
        os.path.splitext(os.path.basename(constant_file))[0])
    if subject_words & module_words:
        return False   # MAX_REPLICAS of capacity.py and of replicas.py: the subject of a module, written twice
    return len(subject_words) < INDEPENDENT_SETTING_SUBJECT_WORDS


def comment_names_constant(source_lines, line_number, place):
    """The comment on the line or on the lines just above names the other constant or its module:
    '# Matches the budget `openid_provider` uses'."""
    other_name, other_file, _ = place
    module_name = os.path.splitext(os.path.basename(other_file))[0]
    patterns = [r"(?<![\w]){}(?![\w])".format(re.escape(other_name.rsplit(".", 1)[-1]))]
    if module_name not in ("__init__", "index") and len(module_name) >= MINIMUM_UNNAMED_TEXT_LENGTH:
        # the module written as code: `openid_provider`, taxonomy.py, taxonomy.NAME, or a name with _; a plain word
        # ('the shared model server', 'the sandbox pool') names no module
        escaped = re.escape(module_name)
        patterns.append(r"`{0}`|(?<![\w]){0}\.\w".format(escaped))
        if "_" in module_name:
            patterns.append(r"(?<![\w]){}(?![\w])".format(escaped))
    first_line = line_number
    while first_line > 1 and source_lines[first_line - 2].lstrip().startswith("#"):
        first_line -= 1
    comment_lines = source_lines[first_line - 1:line_number - 1]
    own_line = source_lines[line_number - 1] if line_number <= len(source_lines) else ""
    if "#" in own_line:
        comment_lines.append(own_line.split("#", 1)[1])
    text = " ".join(comment_lines)
    if OWN_VALUE_COMMENT_PATTERN.search(text):
        return False   # "needs its own ceiling. Matches the budget `openid_provider` uses": equal, kept apart
    return any(re.search(pattern, text) for pattern in patterns)


COMMENT_WORD_PATTERN = re.compile(r"[a-z][a-z']{3,}")
MINIMUM_MEANING_COMMENT_WORDS = 8    # a comment of a sentence or more says what the value is for
MAXIMUM_SHARED_MEANING_SHARE = 0.25  # of the words of both comments: below it they describe different things


def comment_words_above(source_lines, line_number):
    """Words (4+ letters, lower case) of the comment lines just above a line."""
    first_line = line_number
    while first_line > 1 and first_line - 2 < len(source_lines) and source_lines[first_line - 2].lstrip().startswith("#"):
        first_line -= 1
    return set(COMMENT_WORD_PATTERN.findall(" ".join(source_lines[first_line - 1:line_number - 1]).lower()))


def comments_state_other_meaning(source_lines, line_number, place):
    """Both constants carry a comment of their own and the comments share few words: '# ffmpeg printing its option
    list' and '# ffprobe reads a container's headers' are two timeouts that only happen to be equal."""
    if place[1] == "" or len(place) < 3 or not isinstance(place[2], int):
        return False
    own = comment_words_above(source_lines, line_number)
    other = comment_words_above(source_lines_of(read_text(place[1])), place[2])
    if len(own) < MINIMUM_MEANING_COMMENT_WORDS or len(other) < MINIMUM_MEANING_COMMENT_WORDS:
        return False
    return len(own & other) < MAXIMUM_SHARED_MEANING_SHARE * len(own | other)


LOCALE_FOLDER_PATTERN = re.compile(r"^[a-z]{2}(?:[_-][A-Za-z]{2,4})?$")   # en, en_CA, pt-BR, zh_Hans
MINIMUM_PARALLEL_TAIL_PARTS = 3   # lib/common/constants.py: the same module of two trees, not two schemas.py


def are_parallel_modules(file_path, name, place):
    """The same name in the same module of two parallel trees that do not import each other: a module per platform
    (analyzer/linux/lib/common/constants.py and analyzer/windows/...), a generator template and the module generated
    from it (sdk/generator/template/polar/x/telemetry.py and sdk/python/polar/x/telemetry.py), or a module per locale
    (formats/en/formats.py and formats/en_CA/formats.py). Each copy is the whole module of its variant."""
    constant_file = place[1]
    if constant_file == file_path or place[0] != name or imports_file(file_path, constant_file) \
            or imports_file(constant_file, file_path):
        return False
    own, other = file_path.split("/"), constant_file.split("/")
    tail = 0
    while tail < min(len(own), len(other)) and own[-1 - tail] == other[-1 - tail]:
        tail += 1
    if MINIMUM_PARALLEL_TAIL_PARTS <= tail < min(len(own), len(other)):
        return True
    return tail == 1 and len(own) == len(other) and len(own) > 1 and own[:-2] == other[:-2] \
        and bool(LOCALE_FOLDER_PATTERN.match(own[-2])) and bool(LOCALE_FOLDER_PATTERN.match(other[-2])) \
        and is_locale_tree("/".join(own[:-2]))


def configure_own_component(file_path, name, place, module_constant_values):
    """RETRY_SECONDS = 30 in two client modules that also both set CLIENT_NAME, each to its own value: the two
    modules set the same knobs for two separate components (a lock, a data source, a backend), and each knob is
    tuned on its own; equal values of one knob are a chance, importing one would tie the components together."""
    constant_file = place[1]
    if constant_file == file_path or place[0] != name:
        return False
    syntax_tree = parsed_repository_file(constant_file)
    if syntax_tree is None:
        return False
    other_values = {other_name: constant_value(value_node) for other_name, value_node, _
                    in iterate_constant_assignments(syntax_tree) if "." not in other_name}
    return any(other_name != name and other_name in other_values and value is not None
               and other_values[other_name] is not None and other_values[other_name] != value
               for other_name, value in module_constant_values.items())


MINIMUM_LOCALE_FOLDERS = 3   # en, en_CA, de: a folder per locale, not ui/ and db/ of one program


@functools.lru_cache(maxsize=None)
def is_locale_tree(folder):
    try:
        names = os.listdir(folder or ".")
    except OSError:
        return False
    return sum(1 for item in names if LOCALE_FOLDER_PATTERN.match(item)
               and os.path.isdir(os.path.join(folder or ".", item))) >= MINIMUM_LOCALE_FOLDERS


MINIMUM_FACT_DIGITS = 3


def is_fact_number(value):
    """9.80665, 22050, 18080, 0.221: a measure or an address nobody writes twice by chance; 20, 1000, 0.05 and 256 are limits."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    digits = re.sub(r"e.*$|[^0-9]", "", repr(abs(value))).strip("0") if isinstance(value, float) else str(abs(value)).rstrip("0")
    is_power_of_two = (isinstance(value, int) or value.is_integer()) and value > 0 and int(value) & (int(value) - 1) == 0
    return len(digits) >= MINIMUM_FACT_DIGITS and not is_power_of_two


def states_the_same_fact(file_path, name, value, place):
    """One name in both modules, and either a number nobody picks twice, or a text of two modules of which one imports the other already: they are
    one program, and the import the advice asks for is there."""
    if place[0].strip("_") != name.strip("_") or os.path.dirname(place[1]) != os.path.dirname(file_path):
        return False
    if imports_file(place[1], file_path) or imports_file(file_path, place[1], at_load=True):
        return isinstance(value, str) or is_fact_number(value)
    return (is_fact_number(value) or isinstance(value, str) and imports_file(file_path, place[1])) and not acts_when_loaded(place[1])


def is_loaded_late(first, second):
    """first imports second only inside a function, and second brings an outside package that first does without."""
    return imports_file(first, second) and not imports_file(first, second, at_load=True) and bool(outside_packages(second) - outside_packages(first))


def nobody_would_join(file_path, line, name, value, place):
    return is_written_outside(value) or is_module_of_others(file_path) or is_module_of_others(place[1]) or are_versions(file_path, place[1]) \
        or says_why_twice(file_path, line) or isinstance(place[2], int) and says_why_twice(place[1], place[2])


def acts_when_loaded(file_path):
    """The module calls something for its effect while it loads (sets the terminal, starts a client): who imports a constant from it gets that too."""
    syntax_tree = parsed_repository_file(file_path)
    return syntax_tree is not None and any(isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) for node in load_time_nodes(syntax_tree))


KEPT_HERE = "keep the constant here"


def is_same_name_nearby(file_path, name, place):
    return place[0].strip("_") == name.strip("_") and os.path.dirname(place[1]) == os.path.dirname(file_path)


@functools.lru_cache(maxsize=None)
def files_loaded_by(file_path):
    """The project files whose code runs when this one loads, through every module between them."""
    found, waiting = set(), [file_path]
    while waiting:
        importer = waiting.pop()
        folders = [os.path.dirname(importer)]
        while folders[-1]:
            folders.append(os.path.dirname(folders[-1]))
        for stem in load_module_file_stems(importer):   # a dotted name starts at one of the folders above: the project may keep its code in src/
            path = next((path for folder in reversed(folders) for path in (os.path.join(folder, stem) + ".py", os.path.join(folder, stem, "__init__.py"))
                         if os.path.isfile(path)), None)
            if path is not None and path not in found:
                found.add(path)
                waiting.append(path)
    return found


def is_hard_to_import(keeper, others):
    """An import of the keeper would close a circle, load heavy packages the other module does without, or run what the keeper does while it loads."""
    return any(path in files_loaded_by(keeper) or imports_file(keeper, path) and not is_loaded_late(keeper, path) or is_loaded_late(path, keeper)
               or not imports_file(path, keeper, at_load=True) and acts_when_loaded(keeper) for path in others)


def module_to_keep(members):
    """The module of {file: name} that keeps the constant, the same one from whichever copy it is asked: one the others can import, then
    the one most of them import already, then the one with most readers, then the first by path. None: each of them would close a circle."""
    def rank(path):
        others = [other for other in members if other != path]
        return -sum(imports_file(other, path) for other in others), -count_readers(path, members[path]), path
    possible = [path for path in members if not is_hard_to_import(path, [other for other in members if other != path])]
    return min(possible, key=rank) if possible else None


def where_to_keep(file_path, name, value, copies):
    """The advice for one name in several modules: which of them keeps the constant, and every place that takes it from there."""
    lines = {place[1]: "{}:{}".format(place[1], place[2]) for place in copies}
    others = ", ".join(lines[path] for path in sorted(lines))
    status = status_to_use(sorted({file_path, *lines}), name, value)
    if status is not None:
        return "use {} here and in {}, not a constant of your own".format(status, others)
    keeper = module_to_keep({file_path: name, **{place[1]: place[0] for place in copies}})
    if keeper is None:
        return "the modules import each other: move it to a module all of them can import, if it means the same thing"
    if keeper == file_path:
        return "{} and import it in {}, if it means the same thing".format(KEPT_HERE, others)
    rest = ", ".join(lines[path] for path in sorted(lines) if path != keeper)
    return "keep the constant of {} and import it here{}, if it means the same thing".format(lines[keeper], " and in " + rest if rest else "")


ALLOW_TOKENS = frozenset(("DUPLICATE_CONSTANT", "DUPLICATE_CONSTANT/same-name"))


def is_kept_on_purpose(file_path, name, place):
    """The copy in the other module has an allow comment: it stays, and the others are joined without it."""
    if place[1] == file_path or not is_same_name_nearby(file_path, name, place):
        return False
    return not ALLOW_TOKENS.isdisjoint(allow_comment_codes(source_lines_of(read_text(place[1])), place[2]))


def copies_of_one_fact(file_path, name, value, same_value, places):
    """Every copy of the name in the folder: a copy next to this one may be tied to it only through a third module that both import."""
    copies = [place for place in same_value if is_same_name_nearby(file_path, name, place)]
    rest = [place for place in places if place not in copies and place[1] != file_path and is_same_name_nearby(file_path, name, place) and "." not in place[0]
            and not is_frozen_constant_file(place[1]) and is_read_anywhere(place[1], place[0]) and not is_kept_on_purpose(file_path, name, place)]
    for tied in copies:   # grows while it is read
        more = [place for place in rest if place not in copies and states_the_same_fact(tied[1], tied[0], value, place)
                and not nobody_would_join(tied[1], tied[2], tied[0], value, place)]
        copies.extend(more)
    return sorted(copies, key=lambda place: (place[1], place[2]))


SAME_NAME_TEXT = "new constant {} = {!r}; the same value is already in {}."
SAME_NAME_PARTS = re.compile(r"constant (\S+) = (.*); the same value is already in ", re.DOTALL)


def fact_of(finding):
    """The folder, the name and the value of a DUPLICATE_CONSTANT/same-name finding: 96485 and 96485.0 are one value."""
    name, value = SAME_NAME_PARTS.search(finding[4]).groups()
    try:
        value = ast.literal_eval(value)
    except (ValueError, SyntaxError):   # the text itself holds the words of the message
        pass
    return os.path.dirname(finding[1]), name.strip("_"), value


def join_same_names(findings):
    """One finding for all copies of a constant: each copy names the others, the reader has one thing to change. It stands at a copy that
    goes away, or at the kept one when only that is new."""
    groups = collections.defaultdict(list)
    for finding in findings.findings:
        if finding_rule_id(finding) == "DUPLICATE_CONSTANT/same-name":
            groups[fact_of(finding)].append(finding)
    shown = {id(min(group, key=lambda finding: (finding[5].startswith(KEPT_HERE), finding[1], finding[2]))) for group in groups.values()}
    findings.findings = [finding for finding in findings.findings if finding_rule_id(finding) != "DUPLICATE_CONSTANT/same-name" or id(finding) in shown]


DECLARED_PART = re.compile(r"^(.*?) is (\S+) \((\S+):\d+\)", re.DOTALL)
CONSTANTS_IN_LINES = 10    # more constants written as texts are one decision about the project, not a list of places
PLACES_IN_LINE = 8


def join_declared_texts(findings):
    """One finding for all places of a constant that are written as its text, and one for the project when there are many constants."""
    groups = collections.defaultdict(list)
    for finding in findings.findings:
        if finding_rule_id(finding) == "USE_EXISTING_CONSTANT/declared-field":
            part = DECLARED_PART.search(finding[4])
            groups[part.groups()[1:] if part is not None else finding[:3]].append(finding)
    if not groups:
        return
    said = {}   # id of the finding that stays: its text
    for group in groups.values():
        first, *others = sorted(group, key=lambda finding: (finding[1], finding[2]))
        said[id(first)] = first[4] + (" The same constant is written as a text at {} too.".format(listed_places(others)) if others else "")
    if len(groups) > CONSTANTS_IN_LINES and len({finding[1] for group in groups.values() for finding in group}) > 1:   # of one file each constant has its line
        ordered = sorted(groups.items(), key=lambda item: (-len(item[1]), item[0]))
        first = min(ordered[0][1], key=lambda finding: (finding[1], finding[2]))
        said = {id(first): "{} {} constants are written as texts in {} places: {}{}.".format(
            first[4], len(groups), sum(map(len, groups.values())),
            ", ".join("{} ({} at {}:{})".format(key[0], len(group), *min(finding[1:3] for finding in group)) for key, group in ordered[:PLACES_IN_LINE]),
            " and {} more in {} (--path <file> lists all of a file)".format(
                len(ordered) - PLACES_IN_LINE, ", ".join(sorted({finding[1] for _, group in ordered[PLACES_IN_LINE:] for finding in group}))) if len(ordered) > PLACES_IN_LINE else "")}
    findings.findings = [finding.replaced(message=said[id(finding)]) if id(finding) in said else finding for finding in findings.findings
                         if id(finding) in said or finding_rule_id(finding) != "USE_EXISTING_CONSTANT/declared-field"]


def listed_places(found):
    places = ", ".join("{}:{}".format(*finding[1:3]) for finding in found[:PLACES_IN_LINE])
    return "{} and {} more".format(places, len(found) - PLACES_IN_LINE) if len(found) > PLACES_IN_LINE else places


def is_read_in_module(syntax_tree, name):
    return any(isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Load) for node in ast.walk(syntax_tree))


def is_knob_of_each_module(file_path, name, value, repository_index):
    """A third module of the folder gives this name another value: DEFAULT_QUERY of ten sources is set for each source, two of them are equal by chance."""
    folder, plain = os.path.dirname(file_path), name.strip("_")
    return any(kind == value_kind(value) and other != value and os.path.dirname(place[1]) == folder and place[0].strip("_") == plain and "." not in place[0]
               for (language, kind, other), places in repository_index.constants_by_value.items() if language == "python" for place in places)


def files_that_import(file_path, name):
    """The other files that take the constant from this module (a module of constants reads none of them itself)."""
    module = os.path.basename(file_stem(file_path))
    pattern = re.compile(r"\bimport\b[^#]*\b{0}\b|\b{1}\.{0}\b".format(re.escape(name), re.escape(module)))
    for path in (run_git(["-c", "core.quotepath=off", "grep", "--untracked", "-lwF", "-e", name, "--", "*.py"]) or "").splitlines():
        text = read_text(path) if path != file_path else ""
        if module in text and pattern.search(text):
            yield path


def is_read_anywhere(file_path, name):
    syntax_tree = parsed_repository_file(file_path)
    return syntax_tree is None or is_read_in_module(syntax_tree, name) or next(files_that_import(file_path, name), None) is not None


def count_readers(file_path, name):
    syntax_tree = parsed_repository_file(file_path)
    return sum(1 for _ in files_that_import(file_path, name)) + (syntax_tree is not None and is_read_in_module(syntax_tree, name))


def constant_place_form(file_path, places, name=None, value=None):
    """The form of DUPLICATE_CONSTANT by the nearest constant of the same value: same-file, same-name or same-folder; None
    for another folder: equal values of two far modules are mostly two knobs."""
    if any(place[1] == file_path for place in places):
        return "same-file"
    if any(states_the_same_fact(file_path, name, value, place) for place in places if name):
        return "same-name"
    if any(os.path.dirname(place[1]) == os.path.dirname(file_path) for place in places):
        return "same-folder"
    return None


def check_new_constants(file_path, syntax_tree, changed_lines, repository_index, findings):
    """A new module constant whose value is already in a module constant of the same meaning (one name holds the
    other, or the comment names it). Members of classes and enums
    repeat values of other classes on purpose (RepoArchs.I386 and Archs.I386, keys of two payloads)."""
    source_lines = None
    module_constant_values = {name: constant_value(value_node) for name, value_node, _
                              in iterate_constant_assignments(syntax_tree) if "." not in name}
    for qualified_name, value_node, statement in iterate_constant_assignments(syntax_tree):
        value = constant_value(value_node)
        if statement.lineno not in changed_lines or value is None or not is_meaningful_constant_value(value) \
                or "." in qualified_name or qualified_name in ANSIBLE_DOCUMENTATION_NAMES \
                or (isinstance(value, str) and VERSION_TEXT_PATTERN.match(value)) \
                or is_test_file(file_path) or is_frozen_constant_file(file_path):
            continue
        if source_lines is None:
            source_lines = source_lines_of(read_text(file_path))
        if is_independent_constant(file_path, qualified_name, value):
            continue
        places = repository_index.constants_with_value("python", value, file_path, statement.lineno)
        same_value = [place for place in places
                      if "." not in place[0] and not is_unrelated_constant_file(file_path, place[1])
                      and not is_rehearsal_script(place[1])
                      and not is_frozen_constant_file(place[1])
                      and not (place[1] != file_path and (SAMPLE_MODULE_PATTERN.search(place[1]) or SAMPLE_MODULE_PATTERN.search(file_path)
                                                          or are_variants_of_one_module(file_path, place[1])))
                      and not (place[1] != file_path and works_at_import(place[1]) and not imports_file(file_path, place[1], at_load=True))
                      and not (place[1] != file_path and is_program_script(place[1]) and is_program_script(file_path)
                               and not imports_file(file_path, place[1]))
                      and not is_independent_setting(file_path, qualified_name, value, place, repository_index)
                      and not are_private_copies(file_path, qualified_name, place)
                      and not are_parallel_modules(file_path, qualified_name, place)
                      and not configure_own_component(file_path, qualified_name, place, module_constant_values)
                      # two names side by side in one module are two settings kept apart on purpose (two
                      # timeouts, DATE_FORMAT and SHORT_DATE_FORMAT a framework requires); the copy in one module
                      # is the same name assigned again (labels: other name 22 noise of 22, same 10 real)
                      and not (place[1] == file_path and place[0] != qualified_name)
                      and not (place[1] != file_path and SETTINGS_PATH_PATTERN.search(file_path)
                               and not SETTINGS_PATH_PATTERN.search(place[1]))   # the setting a deployer overrides:
                      # the code constant of the same value is the copy, reported on its own line
                      and code_root(place[1]) == code_root(file_path)
                      and not (place[1] != file_path and is_self_named_text(qualified_name, value))
                      and (is_same_meaning_name(qualified_name, value, place[0])
                           and not comments_state_other_meaning(source_lines, statement.lineno, place)
                           or comment_names_constant(source_lines, statement.lineno, place))]
        same_value = [place for place in same_value if not is_kept_on_purpose(file_path, qualified_name, place)]
        form = constant_place_form(file_path, same_value, qualified_name, value)
        if form == "same-name" and (is_knob_of_each_module(file_path, qualified_name, value, repository_index) or not is_read_anywhere(file_path, qualified_name)
                                    or not any(is_read_anywhere(place[1], place[0]) for place in same_value
                                               if states_the_same_fact(file_path, qualified_name, value, place))
                                    or all(nobody_would_join(file_path, statement.lineno, qualified_name, value, place) for place in same_value
                                           if states_the_same_fact(file_path, qualified_name, value, place))):
            continue   # a copy nobody reads is unused, there is nothing to share
        if form is None:
            continue
        copies = copies_of_one_fact(file_path, qualified_name, value, same_value, places) if form == "same-name" else []
        named = copies + [place for place in same_value if place not in copies]   # every copy is named, of the others the first few
        findings.add(CHECK, file_path, statement.lineno, "DUPLICATE_CONSTANT",
                     SAME_NAME_TEXT.format(
                         qualified_name, value, describe_places(named, max(len(copies), MAXIMUM_CONSTANTS_IN_MESSAGE))),
                     "both are in this file: keep one definition and use its name if they mean the same thing" if form == "same-file"
                     else where_to_keep(file_path, qualified_name, value, copies) if form == "same-name"
                     else "import and reuse the existing constant if it means the same thing",
                     sub_rule=sub_rule_of("DUPLICATE_CONSTANT", form))


# A text shorter than this equals a module constant by chance ('table', 'info'); a member whose name is the text
# (Statuses.PAID = 'paid') still counts. A member with another name (BADGE_VARIANTS.completed = 'success') is a
# value of a map, not the same thing.
MINIMUM_UNNAMED_TEXT_LENGTH = 6
DOCUMENTATION_EXAMPLE_CALLS = {"OpenApiExample", "extend_schema", "extend_schema_view", "OpenApiParameter",
                               "OpenApiResponse", "OpenApiRequest", "inline_serializer"}   # sample values in API docs
CSS_CLASS_LINE_PATTERN = re.compile(r"\bclass(Name)?\s*=|\b(cn|clsx|classNames|twMerge|cva|tv)\(")
# A text only a named constant explains: an address, a path, a dotted name, a marker ('$encrypted$'), a color
SPECIFIC_VALUE_PATTERN = re.compile(r"[/.:@$#;=]")
VERSION_TEXT_PATTERN = re.compile(r"^v?[\d.]+$")   # '1.0', '2.38': a version of anything
MINIMUM_SPECIFIC_TEXT_LENGTH = 8   # a text joined with - this long is an identifier ('mail-router-'), not a word
TEXT_CALL_WORDS = {"getattr", "startswith", "endswith", "get", "in"}   # calls that read a text, not a subject


def letters_of(text):
    return re.sub(r"[^0-9a-z]", "", text.lower())


def plausible_text_constants(value, places):
    """Constants a text really repeats: a member whose own name is the text, or a plain constant of a text of at least
    MINIMUM_UNNAMED_TEXT_LENGTH characters."""
    found = []
    for place in places:
        if "." in place[0]:
            if letters_of(place[0].rsplit(".", 1)[-1]) == letters_of(value):
                found.append(place)
        elif len(value) >= MINIMUM_UNNAMED_TEXT_LENGTH:
            found.append(place)
    return found


def is_specific_value(value):
    return bool(SPECIFIC_VALUE_PATTERN.search(value)) and not VERSION_TEXT_PATTERN.match(value)


def is_inside_call(node, parent_by_node, call_names):
    current = parent_by_node.get(node)
    while current is not None and not isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        if isinstance(current, ast.Call) and called_name(current) in call_names:
            return True
        current = parent_by_node.get(current)
    return False


def expression_words(node):
    """Words of the names in an expression: task.status -> {task, state}; form.cleaned_data['role'] -> {form,
    cleaned, role}."""
    words = set()
    for inner in ast.walk(node):
        if isinstance(inner, ast.Name):
            words |= normal_words(inner.id)
        elif isinstance(inner, ast.Attribute):
            words |= normal_words(inner.attr)
        elif isinstance(inner, ast.Subscript):
            key = inner.slice.value if type(inner.slice).__name__ == "Index" else inner.slice   # Python 3.8 Index
            words |= normal_words(key.value) if is_literal_text(key) else set()
    return words - CONTEXT_WORD_STOPLIST


KEY_READ_METHODS = {"get", "pop", "setdefault"}   # d.get('key'): the literal is a key of the receiver


def is_inside_match_pattern(node, parent_by_node):
    """case {'type': 'x'} or case 'x': a bare constant name in a pattern would capture, only a dotted name (Kind.X)
    can stand for the text there."""
    current = parent_by_node.get(node)
    while current is not None and not isinstance(current, ast.stmt):
        if type(current).__name__ == "match_case":
            return True
        current = parent_by_node.get(current)
    return False


def key_receiver_words(node, parent_by_node):
    """Words of the mapping a literal is a key of: meta.get('physical_network') -> {meta}; row['status'] is not a
    literal key read (the literal is the key there, read by is_named_by_context)."""
    parent = parent_by_node.get(node)
    if isinstance(parent, ast.Call) and isinstance(parent.func, ast.Attribute) and parent.func.attr in KEY_READ_METHODS \
            and parent.args and parent.args[0] is node:
        return expression_words(parent.func.value)
    return set()


MINIMUM_ABBREVIATION_LENGTH = 3   # opt and option, cfg is no prefix of config: only prefixes this long


def is_other_mapping_key(value, place, receiver_words):
    """A key read of a mapping the constant does not name: self['network']['meta'].get('physical_network') and
    VIF_DETAILS_PHYSICAL_NETWORK, a key of the VIF details."""
    if "." in place[0] or not receiver_words:
        return False
    own_subject = normal_words(place[0]) - normal_words(value) - KIND_WORDS - CONTEXT_WORD_STOPLIST - GENERIC_NAME_WORDS
    return bool(own_subject) and not any(  # OPT_KERNEL_ANALYSIS and self.options: opt is short for option
        own.startswith(other) or other.startswith(own) for own in own_subject for other in receiver_words
        if min(len(own), len(other)) >= MINIMUM_ABBREVIATION_LENGTH)


def literal_context(node, parent_by_node):
    """(words of what the literal is compared with, passed to or assigned to; True when it is compared):
    task.status == 'pending' -> ({task, state}, True); AppError(code='x') -> ({app, error, code}, False)."""
    child, parent = outer_context(node, parent_by_node)
    if isinstance(parent, ast.Compare):
        operands = [parent.left] + list(parent.comparators)
        words = set()
        for operand in operands:
            if operand is not child:
                words |= expression_words(operand)
        return words, True
    if type(parent).__name__ == "MatchValue":
        current = parent
        while current is not None and type(current).__name__ != "Match":
            current = parent_by_node.get(current)
        return (expression_words(current.subject) if current is not None else set()), True
    words = set()
    if isinstance(parent, ast.keyword):
        words = normal_words(parent.arg or "")
        call = parent_by_node.get(parent)
        if isinstance(call, ast.Call):
            words |= normal_words(called_name(call) or "")
    elif isinstance(parent, ast.Call) and child in parent.args:
        words = normal_words(called_name(parent) or "")
    elif isinstance(parent, ast.Dict):
        key = next((key for key, value in zip(parent.keys, parent.values) if value is child), None)
        words = normal_words(key.value) if is_literal_text(key) else set()
    elif isinstance(parent, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
        targets = parent.targets if isinstance(parent, ast.Assign) else [parent.target]
        for target in targets:
            words |= expression_words(target)
    elif isinstance(parent, ast.Return):
        function = parent_by_node.get(parent)
        while function is not None and not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function = parent_by_node.get(function)
        words = normal_words(function.name) if function is not None else set()
    return words - CONTEXT_WORD_STOPLIST, False


def names_constant_on_line(line, place):
    """The line already writes the constant: [AppErrorCode.FORBIDDEN]: {code: 'FORBIDDEN'} maps it to a text of
    another vocabulary on purpose."""
    parts = place[0].split(".")
    name = parts[-2] + "." if len(parts) > 1 else parts[-1]   # the class of a member: [AppErrorCode.X]: 'FORBIDDEN'
    return bool(re.search(r"(?<![\w.]){}".format(re.escape(name)) + ("" if len(parts) > 1 else r"(?!\w)"), line))


@functools.lru_cache(maxsize=None)
def is_lookup_table_member(constant_file, line_number):
    """A member of an object typed as a map (const VARIANT_TYPES: Record<ToastVariant, string> = {...}): it says what
    a key turns into, the keys are values of a type. variant: 'warning' is a ToastVariant, not that map."""
    lines = source_lines_of(read_text(constant_file))
    for index in range(min(line_number, len(lines)) - 1, -1, -1):
        if JS_OBJECT_START_PATTERN.match(lines[index]):
            return bool(re.search(r":\s*(?:Record|Map|Partial<Record)<|:\s*\{\s*\[", lines[index]))
    return False


def is_meant_text_constant(value, place, context_words, is_compared):
    """The text means what the constant names. An address, a path or a marker ('$encrypted$', 'text/html') is one
    value whatever the place. A member named as the text (VirtType.OPENVZ = 'openvz') counts where the place shares a
    word with its class (ref.virt.type == 'openvz'; role = 'webhook' and Roles); a plain constant (TASK_PENDING =
    'pending') where its name holds the words of the text and the text is compared, or names two words of it
    ('control-size' and CONTROL_SIZE_RULE)."""
    name = place[0]
    text_words = normal_words(value)
    if "." not in name and (is_specific_value(value) or ("-" in value and len(value) >= MINIMUM_SPECIFIC_TEXT_LENGTH)):
        return True   # 'mail-router-' and _MAIL_CODE_ALIAS_PREFIX
    if "." in name:
        class_words = normal_words(name.rsplit(".", 1)[0]) - CONTEXT_WORD_STOPLIST
        # a word of the subject: 'type' or 'status' alone matches every enum of types or statuses
        return bool(context_words & class_words - (KIND_WORDS - SHARED_KIND_WORDS) - GENERIC_NAME_WORDS) or (
            len(text_words) >= 2 and bool(context_words & KIND_WORDS - {"state"}))
    constant_words = normal_words(name)
    if not text_words or not text_words <= constant_words:
        return False
    own_subject = constant_words - text_words - KIND_WORDS - CONTEXT_WORD_STOPLIST
    place_subject = context_words - KIND_WORDS - TEXT_CALL_WORDS
    if own_subject and place_subject and not own_subject & place_subject:
        return False   # machine.status != 'running' and TASK_RUNNING: the status of another thing
    return is_compared or len(text_words) >= 2 or bool(
        context_words & (constant_words - text_words - GENERIC_NAME_WORDS))


PATH_BUILD_CALLS = {"join", "Path", "PurePath", "joinpath", "exists", "isdir", "isfile"}
PATH_NAME_WORDS = "file_path_dir_directory_folder_root_prefix_name_suffix_extension"   # normal_words of it at use
PATH_COMPOUND_ENDINGS = ("file", "name", "dir", "path")   # filename, basename, dirname, pathname


def is_path_segment(node, parent_by_node):
    """The text is a part of a path: os.path.join("event_filter", name + ".py"), Path("conf"). It means a constant
    named for a path (EDA_RUNTIME_FILE, CONFIG_DIR), not one of the same word for another thing
    (EVENT_SOURCE_FILTER_OBJ_TYPE = "event_filter")."""
    child, parent = outer_context(node, parent_by_node)
    return isinstance(parent, ast.Call) and child in parent.args \
        and (attribute_chain(parent.func)[-1:] or [""])[0] in PATH_BUILD_CALLS


DUNDER_TEXT_PATTERN = re.compile(r"^__[a-z][a-z0-9_]*__$")
CODEC_NAME_WORDS = {"encoding", "charset", "codec", "default"}


@functools.lru_cache(maxsize=256)
def is_codec_name(value):
    """'iso-8859-1', 'utf-8': a codec name, one standard value with many meanings (headers, query strings, files)."""
    try:
        codecs.lookup(value)
    except (LookupError, ValueError):
        return False
    return not value.isalpha() or value.lower() in {"ascii", "latin1"}


def codec_constant_subject(name):
    """Words of what the encoding constant is for: HTTP_HEADER_ENCODING -> {http, header}. An encoding literal means
    that constant only where those words are (unicode_http_header), not in a query string decode of a test client."""
    return normal_words(name.rsplit(".", 1)[-1]) - normal_words("_".join(CODEC_NAME_WORDS)) - CONTEXT_WORD_STOPLIST


def enclosing_function_words(node, parent_by_node):
    current = parent_by_node.get(node)
    while current is not None and not isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
        current = parent_by_node.get(current)
    return normal_words(current.name) - CONTEXT_WORD_STOPLIST if current is not None else set()


STRING_RESULT_METHODS = {"lower", "upper", "casefold", "strip", "lstrip", "rstrip", "decode", "read", "getvalue",
                         "format", "join", "replace", "title", "readline", "get_text", "text"}


def is_substring_test(node, parent_by_node):
    """'ironic' in CONF.compute_driver.lower(): a search in a text, not a value compared with a member."""
    parent = parent_by_node.get(node)
    if not (isinstance(parent, ast.Compare) and parent.left is node and len(parent.ops) == 1
            and isinstance(parent.ops[0], (ast.In, ast.NotIn))):
        return False
    other = parent.comparators[0]
    if isinstance(other, (ast.JoinedStr, ast.BinOp)) or is_literal_text(other):
        return True
    return isinstance(other, ast.Call) and (
        (isinstance(other.func, ast.Attribute) and other.func.attr in STRING_RESULT_METHODS)
        or (isinstance(other.func, ast.Name) and other.func.id in ("str", "repr")))


MODEL_LABEL_CALLS = {"get_model", "get_registered_model", "swappable_dependency"}   # apps.get_model('app.Model')
# Where a value is a sample shown in the API documentation: Field(examples=[...]), schema_extra = {'examples': [...]}
EXAMPLE_NAMES = {"example", "examples", "schema_extra", "json_schema_extra", "openapi_examples", "openapi_extra"}


def is_model_label_argument(node, parent_by_node):
    """apps.get_model('bookwyrm.User'): the label of the model the code wants, like every get_model call next to it;
    AUTH_USER_MODEL of the settings names the swappable user model, another meaning."""
    parent = parent_by_node.get(node)
    return isinstance(parent, ast.Call) and bool(parent.args) and parent.args[0] is node \
        and called_name(parent) in MODEL_LABEL_CALLS


def is_inside_example(node, parent_by_node):
    """The literal is part of a documentation sample: a keyword examples=/example=, a key 'examples' or 'example' of a
    dict, or an assignment to schema_extra / json_schema_extra / examples, at any depth of the expression."""
    child, current = node, parent_by_node.get(node)
    while current is not None and not isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef,
                                                           ast.Module)):
        if isinstance(current, ast.keyword) and current.arg in EXAMPLE_NAMES:
            return True
        if isinstance(current, ast.Dict) and any(
                value is child and is_literal_text(key) and key.value in EXAMPLE_NAMES
                for key, value in zip(current.keys, current.values)):
            return True
        if isinstance(current, (ast.Assign, ast.AnnAssign)):
            targets = current.targets if isinstance(current, ast.Assign) else [current.target]
            return any((target.id if isinstance(target, ast.Name) else getattr(target, "attr", "")) in EXAMPLE_NAMES
                       for target in targets)
        child, current = current, parent_by_node.get(current)
    return False


def translated_members(node, parent_by_node):
    """Dotted names (StorePaymentMethodEnum.ON_SESSION) a literal is the translation of: the member compared in the
    if, elif or conditional expression whose branch gives the literal, the pattern of its match case, or the key of
    its dict item. {Kind.X: 'x'} and `if v == Kind.X: return 'x'` turn a member of one vocabulary into a text of
    another."""
    members, child, current = [], node, parent_by_node.get(node)
    while current is not None and not isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef,
                                                           ast.Module)):
        tests = []
        if isinstance(current, (ast.If, ast.IfExp)) and child is not current.test:
            tests.append(current.test)
        elif type(current).__name__ == "match_case" and child is not current.pattern:
            tests.append(current.pattern)
        elif isinstance(current, ast.Dict):
            tests.extend(key for key, value in zip(current.keys, current.values) if value is child and key is not None)
        for test in tests:
            members.extend(".".join(chain) for chain in (attribute_chain(inner) for inner in ast.walk(test)
                                                          if isinstance(inner, ast.Attribute)) if chain and len(chain) > 1)
        child, current = current, parent_by_node.get(current)
    return members


def is_translation_of_member(value, place, parent_by_node, node):
    """The literal is what a member of another class turns into: `if method == StorePaymentMethodEnum.ON_SESSION:
    return 'on_session'` next to StorePaymentMethod.ON_SESSION maps the GraphQL enum to the text of Stripe's API.
    The member of the constant's own class there (`if s == Status.PAID: return 'paid'`) keeps the finding."""
    own_class = constant_class_name(place[0])
    for member in translated_members(node, parent_by_node):
        member_class, member_name = constant_class_name(member), member.rsplit(".", 1)[-1]
        if letters_of(member_name) == letters_of(value) and member_class != own_class:
            return True
    return False


QUOTED_TEXT_PATTERN = re.compile(r"""['"]([^'"\n]+)['"]""")
MINIMUM_LITERAL_TYPE_TEXTS = 2   # Literal['wasm'] alone is a tag of one model; the enum of tags still names it


def literal_type_texts(annotation, aliases):
    """Texts of a Literal[...] annotation, also inside Optional[...] or X | None, or of a Literal alias by name."""
    texts = set()
    for node in ast.walk(annotation):
        if isinstance(node, ast.Subscript) and (attribute_chain(node.value) or [""])[-1] == "Literal":
            key = subscript_key(node)
            items = key.elts if isinstance(key, ast.Tuple) else [key]
            texts |= {item.value for item in items if is_literal_text(item)}
        elif isinstance(node, ast.Name) and node.id in aliases:
            texts |= aliases[node.id]
    return texts


# The names a file gives to its classes, functions and aliases, by its text: a file that defines none of the asked ones is not parsed
DEFINED_NAME_PATTERN = re.compile(r"\b(?:class|def|type)[\s\\]+(\w+)|(?:^|;)[ \t]*(\w+)[ \t]*(?::[^=\n]*)?=", re.MULTILINE)


QUOTE = re.compile("[\"']")
JOINED_LITERAL = re.compile(r"""Literal\[[^\]]*(?:\\|["']\s*["'])""")   # Literal['asc' 'ending'], an escape: the text does not stand between two quotes


def files_with_typed_literals(repository_index):
    """({name: files with a Literal[...] that define it}, {each of these files: what stands between two quotes in it, of one line;
    None when a text can stand there in parts})."""
    cached = getattr(repository_index, "_files_with_typed_literals", None)
    if cached is None:
        files_by_name, texts = {}, {}
        for other_file in repository_index.entries_by_file:
            text = read_text(other_file) if other_file.endswith(".py") else ""
            if "Literal[" in text:
                texts[other_file] = None if JOINED_LITERAL.search(text) else {part for part in QUOTE.split(text) if "\n" not in part}
                for name in {first or second for first, second in DEFINED_NAME_PATTERN.findall(text)}:
                    files_by_name.setdefault(name, []).append(other_file)
        repository_index._typed_literal_words = {}
        cached = repository_index._files_with_typed_literals = files_by_name, texts
    return cached


def learn_constants(repository_index):
    """Before the workers fork: each of them would read the whole project for these tables."""
    files_with_typed_literals(repository_index)
    names_of_many_values(repository_index, "python")


def typed_literal_words(repository_index, file_path):
    """{text: [(words of the name typed with it, owner)]} of one file: sort: Literal['asc', 'desc'] of a function, status:
    Literal['complete', 'failed'] of a model (owner: the class), an alias CaseTriggerStatus = Literal[...] and the
    fields typed with it. The type checker checks a literal there, a constant adds nothing."""
    words_by_file = repository_index._typed_literal_words
    if file_path not in words_by_file:
        syntax_tree = parse_python(read_text(file_path))   # not kept: it is asked for once
        words_by_file[file_path] = read_typed_literals(syntax_tree) if syntax_tree is not None else {}
    return words_by_file[file_path]


def read_typed_literals(syntax_tree):
    words_by_text, aliases = {}, {}
    for statement in syntax_tree.body:
        target = statement.targets[0] if isinstance(statement, ast.Assign) and len(statement.targets) == 1 else (
            statement.target if isinstance(statement, ast.AnnAssign) else getattr(statement, "name", None))
        value = getattr(statement, "value", None)
        if isinstance(target, ast.Name) and value is not None:
            texts = literal_type_texts(value, {})
            if len(texts) >= MINIMUM_LITERAL_TYPE_TEXTS:
                aliases[target.id] = texts
                for text in texts:
                    words_by_text.setdefault(text, []).append((frozenset(normal_words(target.id)), target.id))
    for owner in ast.walk(syntax_tree):
        if isinstance(owner, ast.ClassDef):
            typed = [(item.target.id, item.annotation) for item in owner.body
                     if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name)]
        elif isinstance(owner, (ast.FunctionDef, ast.AsyncFunctionDef)):
            arguments = owner.args.posonlyargs + owner.args.args + owner.args.kwonlyargs
            typed = [(argument.arg, argument.annotation) for argument in arguments if argument.annotation]
        else:
            continue
        for name, annotation in typed:
            texts = literal_type_texts(annotation, aliases)
            if len(texts) < MINIMUM_LITERAL_TYPE_TEXTS:
                continue
            words = frozenset(normal_words(name) | normal_words(owner.name))
            for text in texts:
                words_by_text.setdefault(text, []).append((words, owner.name))
    return words_by_text


def is_literal_type_default(node, parent_by_node):
    """role: Literal['user'] = 'user': the default of a field typed with that very literal, a tag of the model."""
    parent = parent_by_node.get(node)
    return isinstance(parent, ast.AnnAssign) and parent.value is node and \
        node.value in literal_type_texts(parent.annotation, {})


def is_typed_literal_place(value, context_words, repository_index, file_path="", file_names=frozenset()):
    """The literal stands where a name typed with Literal[...] of that text is, declared in this file or by a class,
    function or alias the file names: sort == 'asc' where sort: Literal['asc', 'desc'];
    MarketplacePreviewResponse(status='failed') whose status: Literal['complete', 'failed']. The words shared with
    the place are about the subject (sort, marketplace), not only 'status' or 'type'."""
    files_by_name, texts = files_with_typed_literals(repository_index)
    kept = getattr(repository_index, "_typed_literal_files", None)   # of the file that is checked now
    if kept is None or kept[0] is not file_names or kept[1] != file_path:
        named = {other_file for name in files_by_name.keys() & file_names for other_file in files_by_name[name]}
        kept = repository_index._typed_literal_files = file_names, file_path, sorted(named | {file_path} if file_path in texts else named)
    is_written_plainly = repr(value)[1:-1] == value and not QUOTE.search(value)   # no escapes: the file has it as it is between two quotes
    for declaring_file in kept[2]:
        if is_written_plainly and value not in (read_text(declaring_file) if texts[declaring_file] is None else texts[declaring_file]):
            continue
        for words, owner in typed_literal_words(repository_index, declaring_file).get(value, ()):
            if (declaring_file == file_path or owner in file_names) and \
                    context_words & (words - KIND_WORDS - CONTEXT_WORD_STOPLIST):
                return True
    return False


def constant_class_name(name):
    """The class of a member (Roles.ADMIN -> Roles, Outer.Inner.X -> Inner), '' for a module constant."""
    parts = name.split(".")
    return parts[-2] if len(parts) > 1 else ""


# Words of where a named text is used: a cookie, a header, an environment variable, a column. A place that reads
# none of them (data.get('refreshToken')) uses another text than JWT_REFRESH_TOKEN_COOKIE_NAME.
CONTAINER_WORDS = {"cookie", "header", "env", "environ", "environment", "column", "param", "parameter", "querystring"}
KEY_NAME_WORDS = {"name", "key", "var", "variable", "field"}


def names_container_key(name):
    """The constant names a key of a container: JWT_REFRESH_TOKEN_COOKIE_NAME, SERVICE_API_KEY_HEADER,
    TOKEN_ENV_VAR (not HTTP_HEADER_ENCODING: an encoding of headers)."""
    words = [normal_word(word) for word in re.findall(r"[A-Z]?[a-z0-9]+|[A-Z0-9]+(?![a-z])", name.rsplit(".", 1)[-1])]
    while words and words[-1] in KEY_NAME_WORDS:
        words.pop()
    return bool(words) and words[-1] in CONTAINER_WORDS


MINIMUM_SHARED_VALUE_CLASSES = 3   # a text this many enums have is a generic code: the place must pick one


def is_best_class_for_place(class_name, classes, context_words):
    """The class shares more words with the place than any other class of the same value."""
    def score(name):
        return len(context_words & (normal_words(name) - GENERIC_NAME_WORDS - KIND_WORDS - {"error", "code"}))
    own = score(class_name)
    return own > 0 and all(score(other) < own for other in classes if other != class_name)


def is_vocabulary_of_place(value, place, places, file_names, context_words, file_path):
    """The place uses the vocabulary of the constant. A member of a common word ('running', 'disk', 'mac') counts
    where the file names its class (imports or uses it); a text that members of several classes have
    ('graphql_error' of three error enums) where the file names one of them; a module constant that only spells its
    text (ACTIVE = 'active' of build_results) where the place shares a word with its module."""
    name, constant_file = place[0], place[1]
    if constant_file == file_path:
        return True
    class_name = constant_class_name(name)
    if class_name:
        others = [other for other in places if other[1] != file_path and constant_class_name(other[0])]
        classes = {constant_class_name(other[0]) for other in others}
        if len(classes) > 1 and not any(
                constant_class_name(other[0]) in file_names or imports_file(file_path, other[1]) for other in others):
            return False
        if len(classes) >= MINIMUM_SHARED_VALUE_CLASSES and not is_best_class_for_place(class_name, classes,
                                                                                       context_words):
            return False   # code='graphql_error' of ShopErrorCode, MetadataErrorCode and TranslationErrorCode
        return class_name in file_names or imports_file(file_path, constant_file) or not is_plain_word(value)
    if names_container_key(name) and not context_words & CONTAINER_WORDS:
        return False   # data.get('refreshToken') and JWT_REFRESH_TOKEN_COOKIE_NAME: a key of data, not a cookie
    if is_self_named_text(name, value) and is_plain_word(value):
        module_words = normal_words(os.path.splitext(os.path.basename(constant_file))[0]) - {"init", "index"}
        return bool(context_words & module_words)
    return True


def compared_texts(operand, scope):
    """Texts the expression is compared with in the scope (==, !=, in a tuple, list or set of texts, match case):
    template_type not in ('default', 'jinja') and template_type == 'default' give {'default', 'jinja'}."""
    source, texts = node_source(operand), set()
    for compare in walk_nodes(scope):
        if not isinstance(compare, ast.Compare):
            continue
        operands = [compare.left] + list(compare.comparators)
        if not any(node_source(item) == source for item in operands):
            continue
        for item in operands:
            if is_literal_text(item):
                texts.add(item.value)
            elif isinstance(item, (ast.Tuple, ast.List, ast.Set)):
                texts.update(element.value for element in item.elts if is_literal_text(element))
    return texts


# Calls that take any text (a key, a message, a format): their other texts are no vocabulary of one parameter
GENERIC_CALL_NAMES = {"getattr", "hasattr", "setattr", "print", "format", "join", "split", "startswith", "endswith",
                      "append", "add", "update", "info", "debug", "warning", "error", "exception", "log", "_", "gettext",
                      "str", "replace", "strip", "encode", "decode", "index", "count", "find", "write"}


def same_call_texts(call, position, parent_by_node):
    """Texts the module passes at the same position to calls of the same name: apps.get_model('bookwyrm.User')
    next to apps.get_model('bookwyrm.Status') takes model names."""
    module = call
    while parent_by_node.get(module) is not None:
        module = parent_by_node[module]
    name, texts = called_name(call), set()
    for other in walk_nodes(module):
        if isinstance(other, ast.Call) and other is not call and len(other.args) > position \
                and is_literal_text(other.args[position]) and called_name(other) == name:
            texts.add(other.args[position].value)
    return texts


def keyword_siblings(node, parent_by_node, repository_index):
    """Texts the repository passes with the same keyword to calls of the same name: @audit_log(resource_type='workflow')
    next to audit_log(resource_type='case_trigger') and ('table') takes audit resource names."""
    parent = parent_by_node.get(node)
    call = parent_by_node.get(parent) if isinstance(parent, ast.keyword) and parent.arg else None
    if not isinstance(call, ast.Call) or not called_name(call) or called_name(call) in GENERIC_CALL_NAMES:
        return set()
    key = (called_name(call), parent.arg)
    cache = getattr(repository_index, "_keyword_texts", None)
    if cache is None:
        cache = repository_index._keyword_texts = {}
    if key not in cache:
        pattern = re.compile(r"\b{}\([^()]*?\b{}\s*=\s*['\"]([^'\"\n]+)['\"]".format(re.escape(key[0]),
                                                                                re.escape(key[1])))
        texts = set()
        for other_file in repository_index.entries_by_file:
            if other_file.endswith(".py"):
                text = read_text(other_file)
                if key[0] + "(" in text:
                    texts.update(pattern.findall(text))
        cache[key] = texts
    return cache[key] - {node.value}


def call_siblings(node, parent_by_node):
    """Texts the module passes at the position of the literal to calls of the same name (not to calls that take any
    text: get, startswith, log calls)."""
    parent = parent_by_node.get(node)
    if isinstance(parent, ast.Call) and node in parent.args and called_name(parent) \
            and called_name(parent) not in KEY_READ_METHODS | GENERIC_CALL_NAMES:
        return same_call_texts(parent, parent.args.index(node), parent_by_node) - {node.value}
    return set()


def literal_siblings(node, parent_by_node):
    """The other texts of the vocabulary the literal is taken from: the items of its tuple, list or set, or the
    texts the same expression is compared with in the function."""
    parent = parent_by_node.get(node)
    if isinstance(parent, (ast.Tuple, ast.List, ast.Set)):
        siblings = {element.value for element in parent.elts if is_literal_text(element)}
        container, parent = parent, parent_by_node.get(parent)
    else:
        siblings, container = set(), node
    if type(parent).__name__ == "MatchValue":   # case 'cup': the texts of the other cases of the match
        match = parent
        while match is not None and type(match).__name__ != "Match":
            match = parent_by_node.get(match)
        if match is not None:
            siblings |= {inner.value.value for case in match.cases for inner in ast.walk(case.pattern)
                         if type(inner).__name__ == "MatchValue" and is_literal_text(inner.value)}
    siblings |= call_siblings(node, parent_by_node)
    if isinstance(parent, ast.Compare):
        operands = [parent.left] + list(parent.comparators)
        scope = parent
        while scope is not None and not isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Module)):
            scope = parent_by_node.get(scope)
        for operand in operands:
            if operand is not container and not is_literal_text(operand) and scope is not None:
                operand_scope = scope
                if node_source(operand).startswith("self."):   # self.action: every method of the class compares it
                    while operand_scope is not None and not isinstance(operand_scope, (ast.ClassDef, ast.Module)):
                        operand_scope = parent_by_node.get(operand_scope)
                siblings |= compared_texts(operand, operand_scope or scope)
    return siblings - {node.value}


MINIMUM_VOCABULARY_SIBLINGS = 2   # one other text ('none' next to 'i386') says too little about the vocabulary


def is_other_vocabulary_list(node, parent_by_node, place, repository_index):
    """The literal is one of a vocabulary most of whose texts are no values of the constant's class:
    self.action in ('create', 'retrieve', 'update') are DRF actions, not RequestAction.CREATE; template_type == 'default'
    next to template_type not in ('default', 'jinja', 'cheetah') is a template engine, not TemplateTag.DEFAULT."""
    class_name = constant_class_name(place[0])
    if not class_name:   # module constants are no closed vocabulary: role_field == 'read_role' next to ROLE_*,
        return False     # sub.add_parser('finish-update') next to add_parser('serve') and FINISH_COMMAND
    siblings = literal_siblings(node, parent_by_node) | keyword_siblings(node, parent_by_node, repository_index)
    if len(siblings) < MINIMUM_VOCABULARY_SIBLINGS:
        return False

    def is_value_of_vocabulary(text):
        return any(other[1] == place[1] and constant_class_name(other[0]) == class_name
                   for other in repository_index.constants_with_value("python", text))
    known = sum(1 for text in siblings if is_value_of_vocabulary(text))
    return known * 2 < len(siblings)


def collect_literals(syntax_tree, changed_lines, skipped_lines, repository_index, file_path=""):
    """{line: [(text, constants)]}: texts on changed lines that mean an existing constant (is_meant_text_constant)."""
    parent_by_node = build_parent_map(syntax_tree)
    texts_by_line = {}
    source_lines = source_lines_of(read_text(file_path)) if file_path else []
    imported_files = imported_module_files(syntax_tree, file_path)
    self_contained = bool(file_path) and file_path.endswith(".py") and not imports_project_module(syntax_tree, file_path)
    file_names = {node.id if isinstance(node, ast.Name) else node.attr for node in ast.walk(syntax_tree)
                  if isinstance(node, (ast.Name, ast.Attribute))} | {
        (alias.asname or alias.name).split(".")[0] for node in ast.walk(syntax_tree)
        if isinstance(node, (ast.Import, ast.ImportFrom)) for alias in node.names}
    for node in ast.walk(syntax_tree):
        value = literal_value(node)
        line_number = getattr(node, "lineno", None)
        if not isinstance(value, str) or line_number not in changed_lines or not is_meaningful_constant_value(value) \
                or is_inside_meta_class(node, parent_by_node):
            continue
        if DUNDER_TEXT_PATTERN.match(value):
            continue   # '__all__', '__main__': a word of the Python or Django protocol, not a value of the project
        if is_own_module_path(value, file_path):
            continue   # name = "shop.payments" in shop/payments/apps.py: the import path of this very package
        if is_standard_text(value) or is_rehearsal_script(file_path):
            continue   # '/usr/bin/open' is the program itself; a smoke script writes the release's values on purpose
        if line_number in skipped_lines or is_named_by_context(node, parent_by_node, ALLOWED_TEXT_KEYWORDS) \
                or is_inside_call(node, parent_by_node, DOCUMENTATION_EXAMPLE_CALLS) \
                or value in repository_index.relation_kinds \
                or value.split("__")[0] in repository_index.relation_kinds:   # 'user' in a lookup is a field
            continue
        context_words, is_compared = literal_context(node, parent_by_node)
        places = [place for place in repository_index.constants_with_value("python", value)
                  if not (place[1] == file_path and place[2] == line_number)
                  and not is_unrelated_constant_file(file_path, place[1])
                  and not (self_contained and place[1] != file_path
                           and outside_packages(place[1]) - outside_packages(file_path))]
        # a self-contained module (stdlib only) would pull PIL or pefile in with the module of the constant
        if is_substring_test(node, parent_by_node) or is_literal_type_default(node, parent_by_node) \
                or is_typed_literal_place(value, context_words, repository_index, file_path, file_names) \
                or is_model_label_argument(node, parent_by_node) or is_inside_example(node, parent_by_node):
            continue   # 'ironic' in driver.lower(); sort == 'asc' where sort: Literal['asc', 'desc']
        line = source_lines[line_number - 1] if line_number <= len(source_lines) else ""
        places = [place for place in places if not names_constant_on_line(line, place)
                  and not is_unimportable_constant(file_path, place, value)
                  and not are_sibling_plugins(file_path, place[1])]
        same_value = [place for place in plausible_text_constants(value, places)
                      if is_reachable_constant(file_path, place[1], imported_files, is_plain_word(value))
                      and is_meant_text_constant(value, place, context_words, is_compared)]
        if is_inside_match_pattern(node, parent_by_node):
            same_value = [place for place in same_value if "." in place[0]]   # a bare name there captures
        if same_value and is_path_segment(node, parent_by_node):
            same_value = [place for place in same_value if any(
                word in normal_words(PATH_NAME_WORDS) or word.endswith(PATH_COMPOUND_ENDINGS)
                for word in normal_words(place[0].rsplit(".", 1)[-1]))]   # WORKFLOW_DEFINITION_FILENAME
        if same_value and is_codec_name(value):
            near_words = context_words | enclosing_function_words(node, parent_by_node)
            same_value = [place for place in same_value if codec_constant_subject(place[0]) & near_words]
        receiver_words = key_receiver_words(node, parent_by_node)
        same_value = [place for place in same_value
                      if is_vocabulary_of_place(value, place, same_value, file_names, context_words, file_path)
                      and not is_other_mapping_key(value, place, receiver_words)
                      and not is_translation_of_member(value, place, parent_by_node, node)
                      and not is_other_vocabulary_list(node, parent_by_node, place, repository_index)]
        if same_value:
            texts_by_line.setdefault(line_number, []).append((value, same_value))
    return texts_by_line


def is_own_module_path(value, file_path):
    """The text is the dotted import path of the file's own package or module (AppConfig.name = "shop.payments" in
    shop/payments/apps.py, a logger named after its module): the code names itself, the framework needs it written
    out, and a constant of another module with that text has another meaning."""
    if "." not in value or not file_path.endswith(".py"):
        return False
    parts = file_path[:-len(".py")].split("/")
    candidates = [parts[:-1], parts if parts[-1] != "__init__" else parts[:-1]]
    return any(len(item) >= 2 and ".".join(item[-len(value.split(".")):]) == value
               for item in candidates if len(value.split(".")) <= len(item))


@functools.lru_cache(maxsize=256)
def is_project_package(folder, name):
    return os.path.isdir(os.path.join(folder, name)) or os.path.isfile(os.path.join(folder, name + ".py"))


def imports_project_module(syntax_tree, file_path):
    """The file imports a module of its own repository (a relative import, or a top package found in its folder or a
    folder above it). A file that imports only the standard library and outside packages is self-contained: a script
    or a module kept free of the project's imports (and their dependencies) by design."""
    folders, folder = [], os.path.dirname(file_path)
    while True:
        folders.append(folder or ".")
        if not folder:
            break
        folder = os.path.dirname(folder)
    for node in ast.walk(syntax_tree):
        if isinstance(node, ast.ImportFrom) and node.level:
            return True
        names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else (
            [node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
        if any(is_project_package(item, name.split(".")[0]) for name in names for item in folders):
            return True
    return False


@functools.lru_cache(maxsize=256)
def outside_packages(file_path):
    """Top packages a module imports when it loads (module level, outside try): not the standard library, not a
    package of its own repository."""
    syntax_tree = parsed_repository_file(file_path)
    if syntax_tree is None:
        return frozenset()
    folders, folder = [], os.path.dirname(file_path)
    while True:
        folders.append(folder or ".")
        if not folder:
            break
        folder = os.path.dirname(folder)
    names = set()
    for node in syntax_tree.body:
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            names.add(node.module.split(".")[0])
    return frozenset(name for name in names if name not in sys.stdlib_module_names and name != "__future__"
                     and not any(is_project_package(item, name) for item in folders))


SHARED_DEFINITIONS_FILE_PATTERN = re.compile(
    r"(?:^|/)(?:constants?|consts|enums?|choices|models|types|statuses|settings|config)\.\w+$")


def is_plain_word(value):
    """'absent', 'present', 'status': a common word, not a specific text such as 'auth-token' or '/api/v2'."""
    return not SPECIFIC_TEXT_PATTERN.search(value)


def is_reachable_constant(file_path, constant_file, imported_files, plain_word=False):
    """The constant is one the code can mean: in the same file, in a module the file imports (absolute imports match
    the end of the path: from ara.api import models is ara/api/models.py), or in the same folder for a specific
    text. A common word matches a sibling file only when that file holds the shared definitions (constants.py,
    enums.py, models.py): 'present' and AlternativeState.PRESENT of alternatives.py next to every Ansible module
    is a chance match."""
    if not file_path or constant_file == file_path:
        return True
    if os.path.dirname(constant_file) == os.path.dirname(file_path) and (
            not plain_word or SHARED_DEFINITIONS_FILE_PATTERN.search(constant_file)):
        return True
    stem = os.path.splitext(constant_file)[0]
    stem = stem[:-len("/__init__")] if stem.endswith("/__init__") else stem
    return any(stem == imported or stem.endswith("/" + imported) for imported in imported_files)


def check_python_constants(file_path, syntax_tree, changed_lines, repository_index, findings):
    check_new_constants(file_path, syntax_tree, changed_lines, repository_index, findings)


# Characters the search of repeated constants may read, by its steps (slots/memory.py: Allowance): a changed file is compared at about a million in a second, a file
# that may only use a name is read at ten to twenty millions. Then the seconds after which it stops in any case
BRANCH_SEARCH = {"files": 20_000_000, "places": 40_000_000, "uses": 400_000_000}, 180
PROJECT_SEARCH = {"files": 200_000_000, "constants": 400_000_000, "places": 200_000_000, "uses": 800_000_000}, 1200


# {what the report calls it: its sub-rules}: searches of this file that do not run when all of these are off
PARTS_OF_CONSTANTS = {
    "UNNAMED_VALUE": ("UNNAMED_VALUE/field", "UNNAMED_VALUE/list", "UNNAMED_VALUE/field-set-and-asked", "UNNAMED_VALUE/list-in-order", "UNNAMED_VALUE/list-asked"),
    "a part of DUPLICATE_CONSTANT": ("DUPLICATE_CONSTANT/one-fact",),
    "a part of USE_EXISTING_CONSTANT": ("USE_EXISTING_CONSTANT/written-by-name", "USE_EXISTING_CONSTANT/near-collection"),
}
REPEATED_RULES = {rule[2]: rule for rule in (
    (CHECK, "USE_EXISTING_CONSTANT", "USE_EXISTING_CONSTANT/declared-field"),
    (CHECK, "USE_EXISTING_CONSTANT", "USE_EXISTING_CONSTANT/passed-value"),
    (CHECK, "USE_EXISTING_CONSTANT", "USE_EXISTING_CONSTANT/written-by-name"),
    (CHECK, "USE_EXISTING_CONSTANT", "USE_EXISTING_CONSTANT/near-collection"),
    (CHECK, "DUPLICATE_CONSTANT", "DUPLICATE_CONSTANT/one-fact"),
    (CHECK, "UNNAMED_VALUE", "UNNAMED_VALUE/field"),
    (CHECK, "UNNAMED_VALUE", "UNNAMED_VALUE/field-set-and-asked"),
    (CHECK, "UNNAMED_VALUE", "UNNAMED_VALUE/list-asked"),
    (CHECK, "UNNAMED_VALUE", "UNNAMED_VALUE/list-in-order"),
    (CHECK, "UNNAMED_VALUE", "UNNAMED_VALUE/list"),
)}


def add_repeated(findings, code, sub_rule, file_path, line, message, fix):
    level = REPEATED_RULES["{}/{}".format(code, sub_rule)][0]
    findings.add(level, file_path, line, code, message, fix, sub_rule=sub_rule)


def check_repeated_constants(python_files, changed_lines_by_file, repository_index, findings, notes):
    """Values of the changed lines that have a name by the place they stand in, constants made a second time, values of a field nobody named (slots/).
    The DUPLICATE_CONSTANT of check_python_constants stays, this search adds the lines it is silent on."""
    report_repeated_constants(find_repeated_constants(python_files, changed_lines_by_file, repository_index), findings, notes)


def constant_slots(python_files, changed_lines_by_file, repository_index):
    characters, seconds = PROJECT_SEARCH if repository_index.whole_project else BRANCH_SEARCH
    change = {} if repository_index.whole_project else {path: changed_lines_by_file[path] for path in python_files}
    return ConstantSlots(project_model(), allowance=Allowance(characters, change, seconds))


def files_with_constants(python_files):
    return [path for path in python_files if not is_test_module(path) and not is_frozen_constant_file(path)]


def find_repeated_constants(python_files, changed_lines_by_file, repository_index):
    """The search alone, (findings, what was too much for it) as plain data for report_repeated_constants(): it may run in another process."""
    asked = {path: changed_lines_by_file[path] for path in files_with_constants(python_files)}
    with collected_by_budget():
        slots = constant_slots(python_files, changed_lines_by_file, repository_index)
        rules = ConstantRules(slots, is_silent=is_silent_rule)
        rules.survey(None if repository_index.whole_project else asked)
        found = [item for _, items in rules.of_files(asked) for item in items]
        missed = rules.missed()
        if is_needed("USE_EXISTING_CONSTANT") and not is_silent_rule("USE_EXISTING_CONSTANT/written-by-name"):
            found = texts_written_by_name(asked, rules.named_lines, slots, repository_index) + found   # the first finding of a line stays
        return found, missed


def report_repeated_constants(result, findings, notes):
    found, missed = result
    said = {(finding[1], finding[2]) for finding in findings.findings if finding[3] == "DUPLICATE_CONSTANT"}
    by_text = {(item.file, item.line) for item in found if item.sub_rule == "written-by-name"}
    for item in found:
        if not (item.code == "DUPLICATE_CONSTANT" and (item.file, item.line) in said or item.code == "UNNAMED_VALUE" and (item.file, item.line) in by_text):
            add_repeated(findings, item.code, item.sub_rule, item.file, item.line, item.message, item.fix)
    if missed:
        notes.append(missed)


def habit_of(slots, habit, file_path, line, value, place):
    """(places with the name, with the text) when the project writes the constant by its name as a rule and this literal stands for it, else None."""
    constant = next((item for item in slots.vocabularies.with_value(value) if (item.name, item.file) == tuple(place[:2])), None)
    vocabulary = slots.vocabularies.of_constant(constant) if constant is not None else None
    tree = slots.model.tree(file_path)
    node = next((node for node in ast.walk(tree) if getattr(node, "lineno", None) == line and literal_of(node) == value), None) if tree is not None else None
    return habit.count(vocabulary, value, constant, file_path, node) if vocabulary is not None and node is not None else None


def is_open_text(slots, file_path, line, value):
    """The text stands on the line somewhere else than in a place typed with Literal[...]: there the type names its values."""
    tree = slots.model.tree(file_path)
    return tree is not None and any(getattr(node, "lineno", None) == line and literal_of(node) == value and not slots.places.is_literal_typed(node, file_path)
                                    for node in ast.walk(tree))


def texts_written_by_name(asked, named_lines, slots, repository_index):
    """USE_EXISTING_CONSTANT/written-by-name of the texts whose place says nothing (named_lines: (file, line) the search by place knows a constant for): the value
    alone leads to the constant, and the project writes it by its name as a rule."""
    found, habit = [], Habit(slots, OneFact(slots))
    for file_path, changed_lines in asked.items():
        syntax_tree = parsed_repository_file(file_path)
        if syntax_tree is None:
            continue
        skipped = named_and_nested_constant_lines(syntax_tree)[1].union(*(
            range(statement.lineno, statement.end_lineno + 1) for _, _, statement in iterate_constant_assignments(syntax_tree)))
        texts_by_line = collect_literals(syntax_tree, changed_lines, skipped, repository_index, file_path)
        for line in closest_lines(file_path, texts_by_line):
            parts = [] if (file_path, line) in named_lines else [
                part for value, places in texts_by_line[line] if is_open_text(slots, file_path, line, value)
                for part in [text_by_name(slots, habit, file_path, line, value, places)] if part]
            if parts:
                found.append(ConstantFinding(code="USE_EXISTING_CONSTANT", sub_rule="written-by-name", file=file_path, line=line,
                                             message="value " + "; value ".join(dict.fromkeys(parts)) + ".", fix="use that constant if it means the same thing"))
    return found


def is_set_from_outside(model, name):
    """config.AS_OF = value or setattr(config, "AS_OF", value) in the code of the program: the name is a setting that changes, and its first text says little."""
    word = re.escape(name.rpartition(".")[2])
    pattern = re.compile(r"(?m)^\s*[a-z_][\w.]*\.{0}\s*=[^=]|\bsetattr\([^,\n]+,\s*[\"']{0}[\"']".format(word))
    return any(pattern.search(model.source(file)) for file in model.files_with(name.rpartition(".")[2]) if not is_test_module(file))


def text_by_name(slots, habit, file_path, line, value, places):
    """What the finding says of the first constant the project writes by its name; None without one."""
    for place in places:
        counts = habit_of(slots, habit, file_path, line, value, place)
        if counts and not is_set_from_outside(slots.model, place[0]):
            if any(item.needs_value and (item.name, item.file) == tuple(place[:2]) for item in slots.vocabularies.with_value(value)):
                place = (place[0] + ".value", *place[1:])   # a member of a plain enum is not equal to its text
            return "{!r} is already the value of {}".format(value, describe_places([place])) + BY_NAME.format(*counts)
    return None


MAXIMUM_EXISTING_CONSTANT_FINDINGS = 3   # per file: the closest ones; a file full of matches is mostly chance


def constant_distance(file_path, matches):
    """0 for a constant of this file, 1 of its folder, 2 of another place: how close the nearest constant is."""
    places = [place for match in matches for place in match[1]]
    if any(place[1] == file_path for place in places):
        return 0
    return 1 if any(os.path.dirname(place[1]) == os.path.dirname(file_path) for place in places) else 2


def closest_lines(file_path, texts_by_line):
    """At most MAXIMUM_EXISTING_CONSTANT_FINDINGS lines of a file, those with the closest constants, in the order of the file."""
    return sorted(sorted(texts_by_line, key=lambda line: (constant_distance(file_path, texts_by_line[line]), line))[:MAXIMUM_EXISTING_CONSTANT_FINDINGS])


def add_existing_constant_findings(file_path, texts_by_line, findings):
    """One finding for each line: every text on it that is already the value of a constant; at most
    MAXIMUM_EXISTING_CONSTANT_FINDINGS lines per file, the closest constants first."""
    for line_number in closest_lines(file_path, texts_by_line):
        matches = texts_by_line[line_number]
        parts_by_form = {}
        for value, same_value in matches:
            part = "{!r} is already the value of {}".format(value, describe_places(same_value))
            parts = parts_by_form.setdefault(literal_constant_form(same_value), [])
            if part not in parts:
                parts.append(part)
        for form, parts in parts_by_form.items():
            findings.add(CHECK, file_path, line_number, "USE_EXISTING_CONSTANT",
                         "value " + "; value ".join(parts) + ".", "use that constant if it means the same thing",
                         sub_rule=sub_rule_of("USE_EXISTING_CONSTANT", form))


def literal_constant_form(places):
    """The form of USE_EXISTING_CONSTANT in a script: a text of an enum or object member (Status.PAID), a text of a plain constant."""
    return "member" if all("." in place[0] for place in places) else "text"


TYPE_DECLARATION_LINE_PATTERN = re.compile(r"^\s*(export\s+)?(declare\s+)?type\s+[A-Za-z_$]")
SPECIFIC_TEXT_PATTERN = re.compile(r"[-_/.:@\d]")       # 'auth-token', '/api/v2': not a common word like 'red'


@functools.lru_cache(maxsize=None)
def script_package_folder(file_path):
    """Folder of the nearest package.json above the file ('' at the repository root): one JavaScript package."""
    folder = os.path.dirname(file_path)
    while folder:
        if os.path.isfile(os.path.join(folder, "package.json")):
            return folder
        folder = os.path.dirname(folder)
    return ""


def is_type_position(tokens, index):
    """A text in a TypeScript type: a member of a union ('a' | 'b'), a key of an indexed type (Schemas['User']) or
    a conditional type (T extends 'Bool'). A type cannot use a constant, so the same text there is no copy."""
    before = tokens[index - 1][1] if index > 0 else ""
    after = tokens[index + 1][1] if index + 1 < len(tokens) else ""
    is_index_key = before == "[" and after == "]" and index > 1 and (
        tokens[index - 2][0] == "name" or tokens[index - 2][1] in (")", "]"))
    return before in ("|", "&", "extends") or after in ("|", "&") or is_index_key


SCRIPT_TEST_NAME_PATTERN = re.compile(r"[.-](?:tests?|spec|\w+test|\w+spec|mocks?|fixtures?)\.[cm]?[jt]sx?$|(?:^|/)(?:tests?|e2e|__mocks__)/")
SCRIPT_IMPORT_PATTERN = re.compile(r"""(?:\bfrom\s+|\bimport\s*\(\s*|\brequire\s*\(\s*|^\s*import\s+)['"]([^'"]+)['"]""",
                                   re.M)
SCRIPT_EXTENSION_PATTERN = re.compile(r"\.(?:[cm]?[jt]sx?|vue|svelte)$")
SCRIPT_COMPARE_OPERATORS = ("===", "!==", "==", "!=")
SCRIPT_NAME_CHAIN_TOKENS = (".", "?.", "!")


def script_imported_stems(source_text, file_path):
    """Path stems of the modules a JavaScript file imports: relative ones resolved from its folder, aliases
    (@/lib/constants, ~/x, @scope/pkg/x) kept as the path after the alias, matched as the end of a path."""
    stems, folder = set(), os.path.dirname(file_path)
    for specifier in SCRIPT_IMPORT_PATTERN.findall(source_text):
        if specifier.startswith("."):
            stems.add(os.path.normpath(os.path.join(folder, specifier)).replace("\\", "/"))
        else:
            parts = specifier.lstrip("@~#/").split("/")
            is_scoped_package = specifier.startswith("@") and not specifier.startswith("@/") and len(parts) > 1
            stems.add("/".join(parts[1:] if is_scoped_package else parts))
    return frozenset(SCRIPT_EXTENSION_PATTERN.sub("", stem) for stem in stems if stem)


def is_reachable_script_constant(file_path, constant_file, imported_stems, plain_word=False):
    """A constant of the same file or folder, or of a module the file imports; a constant of a test file is not
    offered to code outside tests ('status' of an ARIA role and STATUS = 'status' of a fixture)."""
    if is_test_file(constant_file) and not is_test_file(file_path):
        return False
    if constant_file == file_path or (os.path.dirname(constant_file) == os.path.dirname(file_path) and (
            not plain_word or SHARED_DEFINITIONS_FILE_PATTERN.search(constant_file))):
        return True
    stem = SCRIPT_EXTENSION_PATTERN.sub("", constant_file)
    stem = stem[:-len("/index")] if stem.endswith("/index") else stem
    return any(stem == imported or stem.endswith("/" + imported) for imported in imported_stems)


def script_chain_words(tokens, index, step):
    """Words of the name chain that ends (step -1) or starts (step 1) next to tokens[index]: props.file.mimeType."""
    words = set()
    while 0 <= index < len(tokens) and (tokens[index][0] == "name" or tokens[index][1] in SCRIPT_NAME_CHAIN_TOKENS):
        if tokens[index][0] == "name":
            words |= normal_words(tokens[index][1])
        index += step
    return words


def script_literal_context(tokens, index):
    """(words of the place, True when compared) of the text tokens[index], as literal_context for Python:
    file.mimeType === 'video'; AppError('CODE', ...); asset_type: 'survey'; const rules = ['a', 'b']. None for
    a JSX attribute (size="small"): the component types its own values."""
    before = tokens[index - 1][1] if index > 0 else ""
    after = tokens[index + 1][1] if index + 1 < len(tokens) else ""
    if before in SCRIPT_COMPARE_OPERATORS:
        return script_chain_words(tokens, index - 2, -1) - CONTEXT_WORD_STOPLIST, True
    if after in SCRIPT_COMPARE_OPERATORS:
        return script_chain_words(tokens, index + 2, 1) - CONTEXT_WORD_STOPLIST, True
    if before == "case":
        return set(), True
    position = index - 1
    while position >= 0 and (tokens[position][0] == "text" or tokens[position][1] in (",", "[", "?")):
        position -= 1   # the start of a list or of the arguments: ['a', 'b'] or f('a', 'b')
    if position < 0:
        return set(), False
    marker = tokens[position][1]
    previous = tokens[position - 1] if position > 0 else ("", "", 0)
    if marker == "=" and previous[0] == "name" and position + 1 == index and position > 1 and (
            tokens[position - 2][0] == "text" or (tokens[position - 2][0] == "name" and tokens[position - 2][1] not in (
                "const", "let", "var", "export", "return", "else")) or (tokens[position - 2][1] == "}" and (
                    after in ("/", ">") or (index + 2 < len(tokens) and tokens[index + 2][1] == "=")))):
        return None   # <Typography variant="label" size="small">: an attribute of a component
    if marker == ":" and previous[0] == "text" and position > 1 and tokens[position - 2][1] == "?":
        return set(), False   # n === 1 ? 'case' : 'cases': the branches of a conditional, not a property
    if marker in ("=", ":", "(") and previous[0] in ("name", "text"):
        name = previous[1] if previous[0] == "name" else previous[1][1:-1]
        return normal_words(name) - CONTEXT_WORD_STOPLIST, False
    return set(), False


SCRIPT_MEMBER_ACCESS_PATTERN = re.compile(r"\b([A-Z][A-Za-z0-9_]*)\s*(?:\??\.\s*[A-Za-z_$]|\[\s*['\"])")


def is_unused_script_vocabulary(repository_index, package_folder, place, source_text):
    """Members of an object (not an enum: a text there needs a cast) the package never reads by name
    (TIME_UNIT.minute nowhere, 'minute' everywhere; FILTER_COLUMNS[type] is a lookup): the package writes the texts,
    the object is a list or a map of them. Or an `as const` object a union type is made of (type BoardEntityType =
    (typeof BOARD_ENTITY_TYPES)[keyof ...]) and the file uses that type: the compiler checks the literal."""
    object_name = place[0].split(".")[0]
    if is_script_enum(place[1], object_name):
        return False
    accessed = getattr(repository_index, "_accessed_script_objects", None)
    if accessed is None:
        accessed = repository_index._accessed_script_objects = {}
    if package_folder not in accessed:
        names = set()
        for other_file in repository_index.entries_by_file:
            if SCRIPT_EXTENSION_PATTERN.search(other_file) and script_package_folder(other_file) == package_folder:
                names.update(SCRIPT_MEMBER_ACCESS_PATTERN.findall(read_text(other_file)))
        accessed[package_folder] = names
    if object_name not in accessed[package_folder]:
        return True
    type_name = union_type_of_object(place[1], object_name)
    return bool(type_name) and bool(re.search(r"\b{}\b".format(re.escape(type_name)), source_text))


@functools.lru_cache(maxsize=None)
def is_script_enum(constant_file, object_name):
    return bool(re.search(r"^\s*(?:export\s+)?(?:declare\s+)?(?:const\s+)?enum\s+{}\b".format(re.escape(object_name)),
                          read_text(constant_file), re.M))


@functools.lru_cache(maxsize=None)
def union_type_of_object(constant_file, object_name):
    """BoardEntityType of type BoardEntityType = (typeof BOARD_ENTITY_TYPES)[keyof typeof BOARD_ENTITY_TYPES] next
    to const BOARD_ENTITY_TYPES = {...} as const; '' when the type also takes any string (| (string & {}))."""
    text, name = read_text(constant_file), re.escape(object_name)
    if not re.search(r"\bconst\s+{}\b[^=]*=\s*\{{[^}}]*\}}\s*as\s+const\b".format(name), text):
        return ""
    match = re.search(r"\btype\s+(\w+)\s*=\s*\(?\s*typeof\s+{0}\s*\)?\s*\[\s*keyof\s+typeof\s+{0}\s*\]"
                      r"\s*(?:;|$)".format(name), text, re.M)
    return match.group(1) if match else ""


SCRIPT_COLLECTION_START_PATTERN = re.compile(
    r"^(?:export\s+)?const\s+([A-Z][A-Z0-9_]*)\s*(?::[^=]+)?=\s*(?:Object\.freeze\(\s*)?\[")
MINIMUM_SHARED_COLLECTION_WORDS = 2   # TIME_ZONES and DEFAULT_DOCUMENT_TIME_ZONE: one vocabulary


def named_collection_of_line(source_lines, line_number):
    """The name of the module-level UPPER_CASE array the line is in (const CHART_MEASURE_COLORS = ['#eda100', ...],
    const DS_RULES = [...]), '' outside one: a list of values with its own name."""
    if line_number > len(source_lines):
        return ""
    match = SCRIPT_COLLECTION_START_PATTERN.match(source_lines[line_number - 1])
    if match:
        return match.group(1)
    for index in range(line_number - 2, -1, -1):
        line = source_lines[index]
        match = SCRIPT_COLLECTION_START_PATTERN.match(line)
        if match:
            text = "\n".join(source_lines[index:line_number - 1])
            return match.group(1) if text.count("[") + text.count("{") > text.count("]") + text.count("}") else ""
        if line and not line[0].isspace() and not line.startswith(("]", "}", ")", "//", "/*", "*")):
            return ""   # another statement at module level: the line is not inside a collection
    return ""


def is_other_collection_vocabulary(collection_name, place):
    """A text of a named list is a vocabulary of its own (a palette next to a scale of colours, a registry of rule
    names) unless the list and the constant name one subject (TIME_ZONES and DEFAULT_DOCUMENT_TIME_ZONE)."""
    shared = normal_words(collection_name) & normal_words(place[0].split(".")[0]) - KIND_WORDS - CONTEXT_WORD_STOPLIST
    return len(shared) < MINIMUM_SHARED_COLLECTION_WORDS


SCRIPT_SCHEMA_TEXT_PATTERN = re.compile(
    r"""\b([A-Za-z_$][\w$]*)\s*:\s*z\.literal\(\s*['"]([^'"\n]+)['"]"""
    r"""|\b([A-Za-z_$][\w$]*)\s*:\s*z\.enum\(\s*\[([^\]]*)\]""")


def script_type_text_words(tokens):
    """{text: words of the property or alias typed with it} of the type declarations of one file:
    mode: 'apply_ops' | 'read' in an interface, type McpTransport = 'SSE' | 'STREAMABLE_HTTP'."""
    words_by_text = {}
    for index in sorted(script_type_declaration_indexes(tokens)):
        if tokens[index][0] != "text":
            continue
        position = index - 1
        while position >= 0 and (tokens[position][0] == "text" or tokens[position][1] == "|"):
            position -= 1
        if position < 1:
            continue
        marker, previous = tokens[position][1], tokens[position - 1]
        if marker == "?" and position >= 2:   # mode?: 'a' | 'b'
            position -= 1
            marker, previous = tokens[position][1], tokens[position - 1]
        if marker in (":", "=") and previous[0] == "name":
            words_by_text.setdefault(tokens[index][1][1:-1], set()).update(normal_words(previous[1]))
    return words_by_text


def script_typed_literal_words(repository_index):
    """{text: [(words of a property typed with it, file, "union" or "schema")]} of the package: mode: 'apply_ops' |
    'read' in a type,
    type: z.literal('prompt-version'), auth: z.enum(['x-api-key', ...]), and the texts of a union alias
    (type McpTransport = 'SSE' | 'STREAMABLE_HTTP') with the alias words. The compiler or the schema checks a literal
    there."""
    cached = getattr(repository_index, "_script_typed_literal_words", None)
    if cached is not None:
        return cached
    words_by_text = {}
    for other_file in repository_index.entries_by_file:   # every package: a monorepo shares its types
        if not SCRIPT_EXTENSION_PATTERN.search(other_file):
            continue
        text = read_text(other_file)
        for match in SCRIPT_SCHEMA_TEXT_PATTERN.finditer(text):
            name = match.group(1) or match.group(3)
            texts = [match.group(2)] if match.group(2) else QUOTED_TEXT_PATTERN.findall(match.group(4))
            for value in texts:
                words_by_text.setdefault(value, []).append((frozenset(normal_words(name)), other_file, "schema"))
        if re.search(r"\b(?:type|interface)\s+[A-Za-z_$]", text):
            for value, words in script_type_text_words(script_tokens(text)).items():
                words_by_text.setdefault(value, []).append((frozenset(words), other_file, "union"))
    repository_index._script_typed_literal_words = words_by_text
    return words_by_text


def script_container_siblings(tokens, index):
    """Other texts of the array the text is an element of, or the other keys of the object it is a key of:
    disabledPaths: ['/token', '/sign-up/email', ...], customRules: {'/sign-in/email': ..., '/oauth2/token': ...}."""
    before = tokens[index - 1][1] if index > 0 else ""
    after = tokens[index + 1][1] if index + 1 < len(tokens) else ""
    if before not in ("[", "{", ",") or after not in (",", "]", "}", ":"):
        return set()
    depth, start = 0, index - 1
    while start >= 0:
        token_text = tokens[start][1] if tokens[start][0] != "text" else ""
        if token_text in (")", "]", "}"):
            depth += 1
        elif token_text in ("(", "[", "{"):
            if depth == 0:
                break
            depth -= 1
        start -= 1
    if start < 0 or tokens[start][1] not in ("[", "{"):
        return set()
    is_key = after == ":"
    siblings, depth, position = set(), 0, start + 1
    while position < len(tokens):
        kind, token_text = tokens[position][0], tokens[position][1]
        if kind != "text" and token_text in (")", "]", "}"):
            if depth == 0:
                break
            depth -= 1
        elif kind != "text" and token_text in ("(", "[", "{"):
            depth += 1
        elif kind == "text" and depth == 0 and position != index and tokens[position - 1][1] in ("[", "{", ","):
            following = tokens[position + 1][1] if position + 1 < len(tokens) else ""
            if (following == ":") == is_key and following in (",", "]", "}", ":"):
                siblings.add(token_text[1:-1])
        position += 1
    return siblings


def is_other_script_container_vocabulary(tokens, index, place, repository_index):
    """The text is one of an array or of the keys of an object most of whose other texts are no constants of the
    constant's module: the paths of a route table are that table's vocabulary, not CREDENTIAL_SIGNUP_PATH's."""
    siblings = script_container_siblings(tokens, index)
    if len(siblings) < MINIMUM_VOCABULARY_SIBLINGS:
        return False
    class_name = place[0].split(".")[0] if "." in place[0] else ""
    known = sum(1 for text in siblings if any(
        other[1] == place[1] and (other[0].split(".")[0] if "." in other[0] else "") == class_name
        for other in repository_index.constants_with_value("script", text)))
    return known * 2 < len(siblings)


def is_typed_script_place(value, context_words, places, repository_index):
    """The place is a property typed with a union or a schema literal of that text, declared in another file than
    the constants: request.mode === 'apply_ops' (mode: 'apply_ops' | 'read') and APPLY_OPS_TOOL_NAME of a tool list.
    A union declared next to the object of its values (type PermissionCodename and PERMISSIONS_CODENAMES of
    permConstants.ts) is that object's vocabulary: the constant stays the way to write it."""
    constant_files = {place[1] for place in places}
    return any(context_words & (words - CONTEXT_WORD_STOPLIST) and declaring_file not in constant_files
               for words, declaring_file, _ in script_typed_literal_words(repository_index).get(
                   value, ()))


def is_schema_literal(tokens, index):
    """The text is the argument of z.literal(...) or an item of z.enum([...]): a type of a schema."""
    position = index - 1
    while position >= 0 and (tokens[position][0] == "text" or tokens[position][1] in (",", "[")):
        position -= 1
    return position >= 2 and tokens[position][1] == "(" and tokens[position - 1][1] in ("literal", "enum") \
        and tokens[position - 2][1] == "."


JS_TYPEOF_RESULTS = {"string", "number", "boolean", "object", "function", "undefined", "symbol", "bigint"}
# A scoped npm package ('@refinedev/core'): it names itself wherever it is written, like an import specifier
SCOPED_PACKAGE_PATTERN = re.compile(r"^@[a-z0-9][\w.-]*/[a-z0-9][\w.-]*$")
SWITCH_LOOKBACK_TOKENS = 400   # how far back a case looks for its switch


def is_typeof_result(tokens, index):
    """The text is a result of typeof: typeof config.logo === 'string', 'object' !== typeof value,
    switch (typeof v) { case 'number': }. ConfigOptionType.String = 'string' is another vocabulary."""
    if tokens[index][1][1:-1] not in JS_TYPEOF_RESULTS:
        return False
    before = tokens[index - 1][1] if index > 0 else ""
    after = tokens[index + 1][1] if index + 1 < len(tokens) else ""
    if before in SCRIPT_COMPARE_OPERATORS:
        position = index - 2
        while position >= 0 and (tokens[position][0] == "name" or tokens[position][1] in SCRIPT_NAME_CHAIN_TOKENS):
            if tokens[position][1] == "typeof":
                return True
            position -= 1
        return False
    if after in SCRIPT_COMPARE_OPERATORS:
        return index + 2 < len(tokens) and tokens[index + 2][1] == "typeof"
    if before == "case":
        for position in range(index - 2, max(-1, index - SWITCH_LOOKBACK_TOKENS), -1):
            if tokens[position][1] == "switch":
                return position + 2 < len(tokens) and tokens[position + 2][1] == "typeof"
    return False


def check_script_constants(file_path, source_text, changed_lines, repository_index, findings):
    if is_test_file(file_path) or SCRIPT_TEST_NAME_PATTERN.search(file_path):
        return   # expect(code).toBe('INTERNAL_SERVER_ERROR'): the expected value is written on purpose
    entry = repository_index.entries_by_file.get(file_path, {})
    definition_lines = {line_number for _, line_number, _ in entry.get("constants", [])}
    package_folder = script_package_folder(file_path)
    imported_stems = script_imported_stems(source_text, file_path)
    source_lines = source_lines_of(source_text)
    tokens = script_tokens(source_text)
    type_indexes = script_type_declaration_indexes(tokens)   # 'kobo--lock_all'?: boolean is a key of a type
    file_names = {text for kind, text, _ in tokens if kind == "name"} | set(script_import_specifiers(source_text))
    texts_by_line = {}
    for index, (kind, text, line_number) in enumerate(tokens):
        value = text[1:-1]
        if kind != "text" or line_number not in changed_lines or line_number in definition_lines \
                or not is_meaningful_constant_value(value) or is_type_position(tokens, index) or index in type_indexes:
            continue
        line = source_lines[line_number - 1] if line_number <= len(source_lines) else ""
        if TYPE_DECLARATION_LINE_PATTERN.match(line) or CSS_CLASS_LINE_PATTERN.search(line) or is_standard_text(value):
            continue   # CSS classes: 'text-primary' is a class name, not VARIANT_MAP.primary
        if is_schema_literal(tokens, index) or is_typeof_result(tokens, index) or SCOPED_PACKAGE_PATTERN.match(value):
            continue   # z.literal('x-api-key') is a type of a schema; typeof x === 'string'; '@scope/package'
        context = script_literal_context(tokens, index)
        if context is None:
            continue
        context_words, is_compared = context
        same_value = [
            place for place in plausible_text_constants(value, [
                place for place in repository_index.constants_with_value("script", value, file_path, line_number)
                if script_package_folder(place[1]) == package_folder   # another package: another meaning
                and (place[1] == file_path or is_exported_script_name(place[1], place[0].split(".")[0]))
                # const CACHE_NO_STORE of response.ts, not exported: the place cannot import it (as _NAME in Python)
                and is_reachable_script_constant(file_path, place[1], imported_stems, is_plain_word(value))
                and not names_constant_on_line(line, place)
                and not (is_unimportable_script_constant(file_path, place)
                         and not EXPORTED_DEFINITION_PATTERN.match(line))
                and not ("." in place[0] and is_lookup_table_member(place[1], place[2]))
                and not ("." in place[0]
                         and is_unused_script_vocabulary(repository_index, package_folder, place, source_text))])
            if is_meant_text_constant(value, place, context_words, is_compared)]
        if not same_value:
            continue
        collection_name = named_collection_of_line(source_lines, line_number)   # const DS_RULES = ['control-size']
        same_value = [place for place in same_value
                      if is_vocabulary_of_place(value, place, same_value, file_names, context_words, file_path)
                      and not (collection_name and is_other_collection_vocabulary(collection_name, place))
                      and not is_other_script_container_vocabulary(tokens, index, place, repository_index)]
        if same_value and is_typed_script_place(value, context_words, same_value, repository_index):
            continue   # request.mode === 'apply_ops' where mode: 'apply_ops' | 'read': the compiler checks it
        if same_value:
            texts_by_line.setdefault(line_number, []).append((value, same_value))
    add_existing_constant_findings(file_path, texts_by_line, findings)
