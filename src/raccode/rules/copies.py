"""Copied functions, blocks and queries."""
import functools
import json
import os
import re

from raccode.core import (
    CHECK, Finding, finding_rule_id, is_test_file, read_text, run_git, split_rule_id, sub_rule_of,
)
from raccode.syntax import (
    ast, attribute_chain, called_name, class_base_names, is_literal_value, iterate_functions, node_line_range,
    own_nodes,
)
from raccode.js import index_script_source
from raccode.shapes import (
    CONSTANTS, KEY_BATCH_MARK, LEFT_OUT, GIVEN_LIST, GIVEN_VALUE, OPPOSITE_SIGNS, MODEL_ROWS, body_without_docstring, class_models_of_methods,
    function_predicate_prints, function_query_prints,
)
from raccode.clones.api import review_findings
from raccode.clones.report import is_told_unlike
from raccode.index import parsed_repository_file
from raccode.facts import (
    EXAMPLE_COPY_PATH_PATTERN, ROUTE_DECORATOR_METHODS, TEST_COPY_PATH_PATTERN, TEST_HELP_PATTERN,
    imported_from, is_frozen_constant_file, is_published_package_export, is_script_export_kept, is_standalone_script,
)

DEPRECATED_PATTERN = re.compile(r"deprecat", re.IGNORECASE)


def function_at_line(file_path, line_number):
    syntax_tree = parsed_repository_file(file_path)
    return next((node for node in ast.walk(syntax_tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                 and node.lineno == line_number), None) if syntax_tree is not None else None


def is_deprecated_function(function, reads_docstring=True):
    """@deprecated, warnings.warn(..., DeprecationWarning) or a docstring that says deprecated: kept for old callers."""
    if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return False
    if any(DEPRECATED_PATTERN.search(name) for decorator in function.decorator_list
           for name in attribute_chain(decorator)):
        return True
    docstring = reads_docstring and ast.get_docstring(function) or ""
    return bool(DEPRECATED_PATTERN.search(docstring)) or any(
        isinstance(call, ast.Call) and called_name(call) == "warn" and any(
            isinstance(item, ast.Name) and DEPRECATED_PATTERN.search(item.id) for item in ast.walk(call))
        for call in own_nodes(function))


ROW_KEY_FIELDS = {"pk", "id", "slug", "email", "identifier", "uuid", "token", "code", "key", "username"}
MINIMUM_QUERY_PRINT_FIELDS = 2   # one field is too little to say two reads select the same rows
TRIVIAL_QUERY_FIELDS = {"user", "owner", "pk", "id", "author", "account", "organization", "tenant", "workspace", "project"}
# Reading a membership row is the access check every view repeats on purpose: WorkspaceMember(workspace, member)
MEMBERSHIP_MODEL_PATTERN = re.compile(r"Member(ship)?$")
MAXIMUM_SIMILAR_QUERIES = 2

# fixtures, factories and generators of fake data repeat the queries of the app on purpose
QUERY_COPY_EXEMPT_PATH_PATTERN = re.compile(
    r"(?i)(?:^|/)[^/]*(?:seed|fixture|factor(?:y|ies)|fake|(?:demo|sample|random|test)_data)[^/]*\.py$")


def is_query_copy_exempt(file_path):
    """Tests, migrations and fake data generators repeat the queries of the app on purpose."""
    return is_test_file(file_path) or bool(FROZEN_COPY_PATH_PATTERN.search(file_path)
                                           or QUERY_COPY_EXEMPT_PATH_PATTERN.search(file_path))


def takes_other_rows(values, other_values):
    """A condition of both reads divides the rows in another way: status=NEW and status=PAID, status=NEW and status__in=[NEW, PAID], filter(status=NEW) and
    exclude(status=NEW). exclude(status=PAID) and status__in=[NEW, OPEN] may be the same rows."""
    return any(not any(may_be_the_same(own, other) for own in left_out_together(values[name]) for other in left_out_together(other_values[name]))
               for name in values.keys() & other_values.keys())


def left_out_together(values):
    """exclude(status=NEW).exclude(status=OLD) leaves out what exclude(status__in=[NEW, OLD]) does."""
    apart = {value for is_taken, kind, *found in values if not is_taken and kind == CONSTANTS for value in found}
    return [value for value in values if value[0] or value[1] != CONSTANTS] + ([[False, CONSTANTS, *sorted(apart)]] if apart else [])


def may_be_the_same(own, other):
    """Two values of a condition as signed_condition gives them: [is taken, kind, *values]."""
    (is_taken, kind, *own_values), (is_other_taken, other_kind, *other_values) = own, other
    kinds = {kind, other_kind}
    if is_taken == is_other_taken:
        return own == other or not kinds.isdisjoint((GIVEN_LIST, GIVEN_VALUE)) or not is_taken and kinds == {CONSTANTS} and not are_written_alike([*own_values, *other_values])
    if GIVEN_VALUE in kinds or MODEL_ROWS in kinds and GIVEN_LIST not in kinds:
        return False   # one owner and all but one, the rows of a list and the rows that are not in it
    return set(own_values).isdisjoint(other_values)


def are_written_alike(constants):
    """Status.NEW and Status.OLD are two values, 'new' and 'old' too; Status.NEW and 'new' may be one."""
    return len({constant.rpartition(".")[0] if constant[:1].isalpha() and constant not in ("None", "True", "False") else "a value" for constant in constants}) == 1


def same_reads(reads, other_reads):
    """The reads of a function that ask as one of the other function does, for the same use: an exists() guard and the rows of a list differ."""
    return [(use, names) for use, names, values in reads
            if any(use == other_use and names == other_names and not takes_other_rows(values, other_values) for other_use, other_names, other_values in other_reads)]


def add_similar_query_finding(file_path, qualified_name, function_node, repository_index, findings, self_model=""):
    """SIMILAR_QUERY: one read of a model in the new function has the same conditions (the compared columns with
    their relation path; at least two, one of them not a tenant or a key) as one read of an existing function,
    for the same use (rows, a check, a write, a subquery), and no condition is compared with different constants:
    the reviewer compares the two (the same rows, the same fact?) and asks to call the existing one. The order of
    the rows may differ. A pair of two new functions is reported once; tests, migrations and fixtures are left out."""
    if is_query_copy_exempt(file_path):
        return
    called = {called_name(node) for node in ast.walk(function_node) if isinstance(node, ast.Call)}
    places = []
    for model, (_fields, reads) in function_query_prints(function_node, self_model).items():
        reads = [read for read in reads if similar_query_read(read[1])]
        if not reads or MEMBERSHIP_MODEL_PATTERN.search(model):
            continue
        for other_name, other_file, other_line, other_reads in repository_index.query_prints.get(model, []):
            if is_query_copy_exempt(other_file):
                continue
            same = same_reads(reads, other_reads)
            if not same:
                continue   # a condition one read has and the other has not selects other rows (role=USER, enabled)
            if is_deprecated_function(function_node) or is_deprecated_function(
                    function_at_line(other_file, other_line)):
                continue   # the old function is kept only for callers and points to the new one
            pair = frozenset([(file_path, qualified_name), (other_file, other_name)])
            short_name = other_name.split(".")[-1]
            if is_async_twin(qualified_name.split(".")[-1], short_name):
                continue   # delete_entry_by_file and adelete_entry_by_file: the sync and async forms of one query
            if len(pair) == 1 or short_name in called or pair in repository_index.reported_query_pairs:
                continue
            repository_index.reported_query_pairs.add(pair)
            use, names = min(same)
            places.append((model, names, other_name, other_file, other_line, use))
    if places:
        model, conditions, _, _, _, use = places[0]
        findings.add(CHECK, file_path, function_node.lineno, "SIMILAR_QUERY",
                     "{} reads {} by the conditions ({}), as {} does: it may select the same rows or the same fact, "
                     "written another way.".format(
                         qualified_name, model, ", ".join(conditions), "; ".join(
                             "{} ({}:{})".format(name, other_file, line)
                             for _, _, name, other_file, line, _ in places[:MAXIMUM_SIMILAR_QUERIES])),
                     "open both: if they select the same rows (for every status and flag value), call the existing "
                     "function; if not, say what differs", sub_rule=sub_rule_of("SIMILAR_QUERY", use))


def is_async_twin(name, other_name):
    """get_chat_model_by_name / aget_chat_model_by_name, save / save_async: the async name of the same function
    (the Django aget/get convention), kept in pairs on purpose."""
    return name != other_name and any(
        first == "a" + second or first == second + "_async" or first == "async_" + second
        for first, second in ((name, other_name), (other_name, name)))


def similar_query_read(conditions):
    """A read worth comparing: two conditions or more, one of them not a tenant or owner, none a key of one row
    (pk, slug, uuid: one row by its key, not a condition)."""
    columns = {condition.removeprefix(LEFT_OUT).removesuffix(KEY_BATCH_MARK) for condition in conditions}   # pk__in=ids is a key of rows too
    return len(conditions) >= MINIMUM_QUERY_PRINT_FIELDS and not ROW_KEY_FIELDS.intersection(columns) \
        and not columns <= TRIVIAL_QUERY_FIELDS


# code kept per version on purpose (upgrade-version-command/2-47/, migrations/): copies are frozen, not duplication
FROZEN_COPY_PATH_PATTERN = re.compile(r"(?:^|/)(?:v?\d+[-_.]\d+(?:[-_.]\d+)?|migrations|alembic/versions)/")

# alternative themes or skins of one app (CTFd/themes/admin/ and CTFd/themes/core-deprecated/): each is built and
# shipped on its own and never imports another, so a copy between two of them has no shared place
THEME_FOLDER_PATTERN = re.compile(r"(?:^|/)(?:themes|skins)/([^/]+)/")
# a dated one-off script (server/scripts/20221008000000-backfill-crdt.ts) or the folder of one
# (migration/20261027230835_backfill_question_codes/utils.ts) runs once and stays as it was
DATED_SCRIPT_PATH_PATTERN = re.compile(r"(?:^|/)\d{8,14}[-_][^/]*(?:/|$)")
TEMPLATE_DIRECTORY_PATTERN = re.compile(r"(?:^|/)templates?/")
# an Ansible role carries its own copy of a plugin: roles/x/filter_plugins/toml.py next to plugins/filter/toml.py
ANSIBLE_ROLE_PLUGIN_PATTERN = re.compile(r"(?:^|/)(?:\w+_plugins|library|module_utils)/[^/]+$")
SCRIPT_TWIN_SUFFIX_PATTERN = re.compile(r"\.(?:[cm]?[jt]sx?)$")


def is_intended_copy(file_path, other_file):
    """A copy kept on purpose, not duplication to remove: a frozen version or a migration, an example or a sample (they
    run on their own), two tests or fixtures, two themes or skins of one app, the code template of a generator and the module made from it
    (sdk/generator/template/src/a/b.ts and sdk/typescript/src/a/b.ts), the copy of a plugin an Ansible role carries,
    the .js and .ts twins of one file, or two files built into different Docker images."""
    if any(pattern.search(path) for pattern in (FROZEN_COPY_PATH_PATTERN, DATED_SCRIPT_PATH_PATTERN,
                                                EXAMPLE_COPY_PATH_PATTERN) for path in (file_path, other_file)):
        return True   # an example copies the library on purpose to run on its own, either side of the pair
    if is_frozen_constant_file(file_path) or is_frozen_constant_file(other_file):
        return True   # a migration by its folder or by its content (down_revision = ...): it keeps the code of its day
    if TEST_COPY_PATH_PATTERN.search(file_path) and TEST_COPY_PATH_PATTERN.search(other_file):
        return True
    own_theme, other_theme = THEME_FOLDER_PATTERN.search(file_path), THEME_FOLDER_PATTERN.search(other_file)
    if own_theme and other_theme and own_theme.group(1) != other_theme.group(1) \
            and file_path[:own_theme.start()] == other_file[:other_theme.start()]:
        return True   # two themes of the same themes/ folder
    for template_path, made_path in ((file_path, other_file), (other_file, file_path)):
        template_match = TEMPLATE_DIRECTORY_PATTERN.search(template_path)
        if template_match and made_path.endswith("/" + template_path[template_match.end():]):
            return True
    if os.path.basename(file_path) == os.path.basename(other_file) and file_path != other_file \
            and (ANSIBLE_ROLE_PLUGIN_PATTERN.search(file_path) or ANSIBLE_ROLE_PLUGIN_PATTERN.search(other_file)):
        return True
    if SCRIPT_TWIN_SUFFIX_PATTERN.sub("", file_path) == SCRIPT_TWIN_SUFFIX_PATTERN.sub("", other_file) \
            and file_path != other_file:
        return True
    if file_path != other_file and (is_same_file_on_disk(file_path, other_file)
                                    or is_mirrored_module(file_path, other_file)):
        return True   # a symlink to the other file, or one module of two trees deployed apart (guest analyzers)
    own_image, other_image = image_folder(file_path), image_folder(other_file)
    return file_path.endswith(".py") and bool(own_image and other_image) and own_image != other_image \
        and os.path.dirname(own_image) == os.path.dirname(other_image)   # integrations/<one>, integrations/<other>


def is_same_file_on_disk(file_path, other_file):
    """One of the paths is a symlink to the other (tools/generate_passwords.py -> ../kolla_ansible/cmd/genpwd.py):
    git keeps one file, the checks read it twice."""
    try:
        return os.path.islink(file_path) or os.path.islink(other_file) \
            or os.path.samefile(file_path, other_file)
    except OSError:
        return False


@functools.lru_cache(maxsize=None)
def python_import_root(folder):
    """The first folder up from folder without __init__.py: the folder Python imports the module from ("" for the
    repository root). Two trees with their own roots (analyzer/windows/ and analyzer/darwin/, each copied into its
    guest machine; roles/a/filter_plugins/ and roles/b/filter_plugins/) cannot import each other."""
    while folder and os.path.isfile(os.path.join(folder, "__init__.py")):
        folder = os.path.dirname(folder)
    return folder


def is_mirrored_module(file_path, other_file):
    """The same module of two Python trees with their own import roots, at the same path inside each root
    (guest/windows/lib/hashing.py and guest/linux/lib/hashing.py, main.py of two serverless functions): each tree is
    deployed alone, no module both can import. Not for modules under one root (app/systems/a.py and app/systems/b.py)."""
    if not (file_path.endswith(".py") and other_file.endswith(".py")):
        return False
    own_root = python_import_root(os.path.dirname(file_path))
    other_root = python_import_root(os.path.dirname(other_file))
    if own_root == other_root or not own_root and not other_root:
        return False
    if own_root and other_root and (own_root + "/").startswith(other_root + "/") \
            or (other_root + "/").startswith(own_root + "/") and own_root:
        return False   # one tree inside the other: the inner one can be imported from the outer
    if own_root and other_root and os.path.relpath(file_path, own_root) == os.path.relpath(other_file, other_root):
        return is_standalone_tree(own_root) and is_standalone_tree(other_root)
    # rand.py of analyzer/darwin and utils.py of analyzer/linux, or common/config.py of the host package and
    # lib/core/config.py of analyzer/windows: a tree deployed alone into a guest imports nothing from outside it
    return bool(own_root) and is_standalone_tree(own_root) and is_guest_tree(own_root) \
        or bool(other_root) and is_standalone_tree(other_root) and is_guest_tree(other_root)


@functools.lru_cache(maxsize=None)
def is_guest_tree(folder):
    """A standalone tree with an entry script of its own at its top (guest/windows/agent.py with a __main__
    guard) that imports nothing of the repository outside it: a program shipped and started apart from the
    repository's package. A service folder that imports the project's shared package (backend/ with
    from shared.core import ...) can use that package, so a copy there is still reported."""
    try:
        names = os.listdir(folder)
    except OSError:
        return False
    if not any(name.endswith(".py") and MAIN_GUARD_PATTERN.search(read_text(os.path.join(folder, name)) or "")
               for name in names):
        return False
    own_names = {re.sub(r"\.py$", "", name) for name in names}
    project_names = project_top_module_names()
    prefix = folder.rstrip("/") + "/"
    for path in (run_git(["ls-files", "--", prefix + "*.py"]) or "").splitlines():
        syntax_tree = parsed_repository_file(path)
        for node in ast.walk(syntax_tree) if syntax_tree is not None else []:
            modules = [alias.name for alias in node.names] if isinstance(node, ast.Import) else (
                [node.module] if isinstance(node, ast.ImportFrom) and node.module and not node.level else [])
            if any(module.split(".")[0] in project_names and module.split(".")[0] not in own_names
                   for module in modules):
                return False
    return True


@functools.lru_cache(maxsize=None)
def project_top_module_names():
    """Top-level names the repository's Python files are imported by (the first folder or module under each import
    root): app, lib, shared."""
    names = set()
    for path in (run_git(["ls-files", "--", "*.py"]) or "").splitlines():
        root = python_import_root(os.path.dirname(path))
        relative = path[len(root) + 1:] if root else path
        names.add(re.sub(r"\.py$", "", relative.split("/")[0]))
    return frozenset(names)


STANDALONE_TREE_MARKERS = ("Dockerfile", "function.yaml", "setup.py", "pyproject.toml", "requirements.txt")
STANDALONE_TREE_FOLDER_PATTERN = re.compile(r"(?:^|/)(?:\w+_plugins|library|module_utils)$")
MAIN_GUARD_PATTERN = re.compile(r"""^if\s+__name__\s*==\s*['"]__main__['"]""", re.MULTILINE)


@functools.lru_cache(maxsize=None)
def is_standalone_tree(folder):
    """The import root is run or shipped on its own: it has a deploy file (Dockerfile, function.yaml of a nuclio
    function, setup.py), a script (#!/usr/bin/env python, if __name__ == "__main__": analyzer/windows/analyzer.py,
    an inventory script of a book example), or it is a plugin
    folder of an Ansible role (roles/x/filter_plugins). A namespace folder of one package (utils/images/ and
    utils/videos/ without __init__.py) is not: its modules import each other."""
    if STANDALONE_TREE_FOLDER_PATTERN.search(folder):
        return True
    try:
        names = os.listdir(folder)
    except OSError:
        return False
    if any(name in STANDALONE_TREE_MARKERS for name in names):
        return True
    for name in names:
        text = read_text(os.path.join(folder, name)) or "" if name.endswith(".py") else ""
        if text.startswith("#!") or MAIN_GUARD_PATTERN.search(text):
            return True   # a script: #!/usr/bin/env python (an inventory script), or if __name__ == "__main__"
    return False


@functools.lru_cache(maxsize=None)
def image_folder(file_path):
    """The folder below the repository root with the Dockerfile the file is built into (integrations/thug/), else "":
    Python code of two sibling images (each copies only its own folder) has no module both can import."""
    folder = os.path.dirname(file_path)
    while folder:
        if os.path.isfile(os.path.join(folder, "Dockerfile")):
            return folder
        folder = os.path.dirname(folder)
    return ""


PACKAGE_DEPENDENCY_KEYS = ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies")


def is_module_option_declaration(file_path, function_name, first_line, last_line):
    """Lines of main() that declare the module's options (AnsibleModule(argument_spec=dict(...))): every module of a
    collection declares its own, a shared one would hide what the module accepts."""
    return function_name == "main" and any(
        "argument_spec" in line for line in (read_text(file_path) or "").splitlines()[first_line - 1:last_line])


@functools.lru_cache(maxsize=None)
def nearest_package_manifest(folder):
    """(folder, package name, names of its dependencies) of the nearest package.json at or above folder; None when
    there is none."""
    while True:
        manifest = os.path.join(folder, "package.json")
        if os.path.isfile(manifest):
            try:
                with open(manifest, encoding="utf-8-sig") as manifest_file:
                    package = json.load(manifest_file)
            except (OSError, ValueError):
                package = {}
            package = package if isinstance(package, dict) else {}
            dependencies = set()
            for key in PACKAGE_DEPENDENCY_KEYS:
                if isinstance(package.get(key), dict):
                    dependencies.update(package[key])
            return folder, package.get("name") or "", frozenset(dependencies)
        if folder in ("", "."):
            return None
        folder = os.path.dirname(folder)


def is_copy_between_apps(file_path, other_file):
    """Two script files of two packages (each with its own package.json) where neither depends on the other: the
    mobile and the web app, two templates or examples of a monorepo, two published libraries. Neither imports from the
    other, so there is no shared place (labels: copies between published packages 14 noise of 15); a copy between a
    package and one it depends on stays a finding."""
    own, other = nearest_package_manifest(os.path.dirname(file_path)), nearest_package_manifest(
        os.path.dirname(other_file))
    if own is None or other is None or own[0] == other[0]:
        return False
    return not ((other[1] and other[1] in own[2]) or (own[1] and own[1] in other[2]))


MAXIMUM_SCRIPT_HELPER_LINES = 5   # a helper this short in two standalone scripts: each script runs on its own


def function_node_at(syntax_tree, first_line, name):
    if syntax_tree is None:
        return None
    places = getattr(syntax_tree, "function_places", None)
    if places is None:
        places = syntax_tree.function_places = {}
        for qualified_name, node, _ in iterate_functions(syntax_tree):
            places.setdefault((qualified_name, node_line_range(node)[0]), node)
    if (name, first_line) in places:
        return places[name, first_line]
    # iterate_functions passes over a function that stands in a try, an if or a loop of another function
    for node in ast.walk(syntax_tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name.rpartition(".")[2] \
                and node_line_range(node)[0] == first_line:
            return node
    return None


def module_function_names(syntax_tree):
    return {node.name for node in syntax_tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))} \
        if syntax_tree is not None else set()


def module_constant_dump(syntax_tree, name):
    """The literal value of NAME = <value> at the top of the module (the last one): a text, a number or a tuple of
    them. "" when the module does not assign it or assigns something computed (logger = logging.getLogger(__name__)
    differs in every module and says nothing about what the code does)."""
    found = ""
    for node in syntax_tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == name
                                                for target in node.targets) \
                or isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == name:
            found = ast.dump(node.value) if node.value is not None and is_literal_value(node.value) else ""
    return found


def module_function_dump(syntax_tree, name):
    """The body of the module-level function name, without its docstring and positions: to tell two functions of one
    name in two modules apart."""
    for node in syntax_tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return "|".join(ast.dump(statement) for statement in body_without_docstring(node))
    return ""


def is_route_handler(node):
    return any(isinstance(decorator, ast.Call) and attribute_chain(decorator.func)[-1:] and
               attribute_chain(decorator.func)[-1] in ROUTE_DECORATOR_METHODS and len(attribute_chain(decorator.func)) > 1
               for decorator in node.decorator_list)


def parameter_annotations(node):
    arguments = node.args.posonlyargs + node.args.args + node.args.kwonlyargs
    return [ast.dump(argument.annotation) if argument.annotation is not None else "" for argument in arguments]


def imports_alembic_context(syntax_tree):
    return any(isinstance(node, ast.ImportFrom) and node.module == "alembic"
               and any(alias.name == "context" for alias in node.names) for node in syntax_tree.body)


def is_module_bound_copy(file_path, node, syntax_tree, other_file, other_name, other_line):
    """The same text that does not do the same: it opens a file next to its own module (__file__), it is the
    env.py alembic generates for each migration folder, it calls functions each module defines for itself
    (get_by_name of organization/service.py and of project/service.py), it is one call of a shared function already,
    two route handlers that differ in their typed parameters (the role each router injects), or a short helper of two
    standalone scripts."""
    if node is None:
        return False
    if any(isinstance(item, ast.Name) and item.id == "__file__" for item in ast.walk(node)):
        return True
    if imports_alembic_context(syntax_tree):
        return True
    statements = [item for item in node.body if not (isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant))]
    if len(statements) == 1 and isinstance(statements[0], (ast.Return, ast.Expr)) \
            and isinstance(statements[0].value, ast.Call) and isinstance(statements[0].value.func, ast.Name) \
            and (statements[0].value.func.id in module_function_names(syntax_tree)
                 or statements[0].value.func.id in imported_from(syntax_tree)
                 and statements[0].value.func.id[:1].islower()):
        return True   # return iter_options(self.get_choices(...), cutoff=...): the shared function exists
    other_tree = parsed_repository_file(other_file) if other_file != file_path else syntax_tree
    if other_tree is None:
        return False
    called = {item.func.id for item in ast.walk(node) if isinstance(item, ast.Call) and isinstance(item.func, ast.Name)}
    if other_file != file_path and any(
            module_function_dump(syntax_tree, name) != module_function_dump(other_tree, name)
            for name in called & module_function_names(syntax_tree) & module_function_names(other_tree)):
        return True   # each module's own get_by_name (another model); a module copied whole calls the same copies
    read_names = {item.id for item in ast.walk(node) if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Load)}
    if other_file != file_path and any(module_constant_dump(syntax_tree, name) != module_constant_dump(other_tree, name)
                                       for name in read_names if module_constant_dump(syntax_tree, name)
                                       and module_constant_dump(other_tree, name)):
        return True   # handle() of cc_scripts_per_once.py and cc_scripts_per_boot.py: SCRIPT_SUBDIR of each module
    other_node = function_node_at(other_tree, other_line, other_name)
    if fills_interface_of_module(file_path, node, syntax_tree, other_file, other_node, other_tree):
        return True
    own_class, other_class = class_of_method(syntax_tree, node), class_of_method(other_tree, other_node)
    return own_class is not None and other_class is not None and other_file != file_path \
        and is_field_validator(node) and is_field_validator(other_node) \
        and body_line_count(node) <= MAXIMUM_VALIDATOR_COPY_LINES
    # a three-line @field_validator of two schemas of other modules: each schema checks its field


def fills_interface_of_module(file_path, node, syntax_tree, other_file, other_node, other_tree):
    """Each of the two functions stands where its framework, its model or its script wants it, however many lines are the
    same: two route handlers that differ in their typed parameters, one function per model typed for its own model, a
    method that picks which method of its own class to call, a short helper of two standalone scripts."""
    if other_node is not None and is_route_handler(node) and is_route_handler(other_node) \
            and parameter_annotations(node) != parameter_annotations(other_node):
        return True
    own_class, other_class = class_of_method(syntax_tree, node), class_of_method(other_tree, other_node)
    if own_class is None and other_node is not None and other_file != file_path and node.name == other_node.name \
            and annotated_class_names(node) and annotated_class_names(other_node) \
            and annotated_class_names(node) != annotated_class_names(other_node):
        return True   # update(*, db_session, group: Group, group_in: GroupUpdate) of each service module: one
        # interface per model, typed for its own model
    if own_class is not None and other_class is not None and dispatches_to_own_methods(node, own_class, other_class):
        return True   # run() of two Ansible modules: if state == "present": self._ensure_present(), each class its own
    return other_file != file_path and own_class is None and body_line_count(node) <= MAXIMUM_SCRIPT_HELPER_LINES \
        and is_standalone_script(syntax_tree) and is_standalone_script(other_tree)


VALIDATOR_DECORATORS = {"validator", "field_validator", "root_validator", "model_validator"}
MAXIMUM_VALIDATOR_COPY_LINES = 4


def is_field_validator(node):
    """A pydantic validator: @validator("x"), @field_validator("x"), @model_validator(mode=...)."""
    return node is not None and any(
        (attribute_chain(decorator.func if isinstance(decorator, ast.Call) else decorator)[-1:] or [""])[0]
        in VALIDATOR_DECORATORS for decorator in node.decorator_list)


def annotated_class_names(node):
    """Class names in the parameter and return annotations of a function (Group, GroupUpdate; not str, int)."""
    annotations = [argument.annotation for argument in node.args.posonlyargs + node.args.args + node.args.kwonlyargs
                   if argument.annotation is not None] + ([node.returns] if node.returns is not None else [])
    return frozenset(item.id for annotation in annotations for item in ast.walk(annotation)
                     if isinstance(item, ast.Name) and item.id[:1].isupper() and item.id not in TYPING_GENERIC_NAMES)


TYPING_GENERIC_NAMES = {"Optional", "List", "Dict", "Set", "Tuple", "Union", "Any", "Iterable", "Iterator",
                        "Sequence", "Mapping", "Callable", "Type", "Literal", "Annotated"}


def class_of_method(syntax_tree, node):
    """The top-level class whose body defines node, else None (a module function)."""
    if syntax_tree is None or node is None:
        return None
    return next((item for item in syntax_tree.body if isinstance(item, ast.ClassDef) and node in item.body), None)


def class_method_dump(class_node, name):
    for item in class_node.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == name:
            return "|".join(ast.dump(statement) for statement in body_without_docstring(item))
    return None


def dispatches_to_own_methods(node, own_class, other_class):
    """The method only picks which method of its own class to call (self._ensure_present / self._ensure_absent) and
    those methods differ between the two classes: the same text, other work. A method that calls anything else, or the
    same methods in both, is a copy."""
    calls = [item for item in ast.walk(node) if isinstance(item, ast.Call)]
    if not calls or not all(isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name)
                            and call.func.value.id == "self"
                            and class_method_dump(own_class, call.func.attr) is not None for call in calls):
        return False   # it does work of its own too (raises, converts, calls the API): a copy
    own = {call.func.attr for call in calls}
    return any(class_method_dump(own_class, name) != class_method_dump(other_class, name) for name in own)


# What the search of copies prints: level, code, rule. DUPLICATES_GATE raises the level (core.py).
COPY_RULES = {rule[2]: rule for rule in (
    (CHECK, "DUPLICATE_FUNCTION", "DUPLICATE_FUNCTION/function-copy"),
    (CHECK, "DUPLICATE_FUNCTION", "DUPLICATE_FUNCTION/method-copy"),
    (CHECK, "DUPLICATE_FUNCTION", "DUPLICATE_FUNCTION/module-copy"),
    (CHECK, "DUPLICATE_FUNCTION", "DUPLICATE_FUNCTION/override"),
    (CHECK, "DUPLICATE_FUNCTION", "DUPLICATE_FUNCTION/override-hint"),
    (CHECK, "DUPLICATE_FUNCTION", "DUPLICATE_FUNCTION/whole-copy"),
    (CHECK, "DUPLICATE_FUNCTION", "DUPLICATE_FUNCTION/short-copy"),
    (CHECK, "DUPLICATE_FUNCTION", "DUPLICATE_FUNCTION/short-copy-hint"),
    (CHECK, "DUPLICATE_FUNCTION", "DUPLICATE_FUNCTION/possible-copy"),
    (CHECK, "DUPLICATE_FUNCTION", "DUPLICATE_FUNCTION/likely-copy"),
    (CHECK, "DUPLICATE_FUNCTION", "DUPLICATE_FUNCTION/separate-packages"),
    (CHECK, "DUPLICATE_CLASS", "DUPLICATE_CLASS/class-copy"),
    (CHECK, "DUPLICATE_BLOCK", "DUPLICATE_BLOCK/existing-helper"),
    (CHECK, "DUPLICATE_BLOCK", "DUPLICATE_BLOCK/block-copy"),
    (CHECK, "DUPLICATE_BLOCK", "DUPLICATE_BLOCK/twice-in-function"),
    (CHECK, "DUPLICATE_FUNCTION", "DUPLICATE_FUNCTION/proven-script-copy"),
    (CHECK, "DUPLICATE_FUNCTION", "DUPLICATE_FUNCTION/script-copy"),
    (CHECK, "DUPLICATE_FUNCTION", "DUPLICATE_FUNCTION/likely-script-copy"),
)}


OVERRIDE_HINT = "DUPLICATE_FUNCTION/override-hint"
OVERRIDE_PATTERN = re.compile(r"(?:lines? [\d-]+ of )?(\S+) .*? Little to join: (.*)\.$", re.DOTALL)


def join_override_hints(findings, is_whole, command):
    """override-hint: one line for a top folder of a whole project, one for a branch; it names every method with its place and reason. command: how to list them one by one."""
    groups, said, gone = {}, {}, set()
    for finding in sorted((finding for finding in findings.findings if finding_rule_id(finding) == OVERRIDE_HINT), key=lambda finding: (finding[1], finding[2])):
        groups.setdefault(finding[1].partition("/")[0] if is_whole and "/" in finding[1] else "", []).append(finding)
    for folder, (first, *others) in groups.items():
        if others:
            text = "{} methods{} repeat lines of the method they override, with little to join in each: {}.".format(len(others) + 1, " of {}/".format(folder) if folder else "", ", ".join(
                "{0} ({3}:{4}: {1})".format(*OVERRIDE_PATTERN.match(finding[4]).group(1, 2), None, *finding[1:3]) for finding in (first, *others)))
            said[id(first)] = Finding((*first[:4], text, "delete what nobody uses; call super() where that reads better; each with its lines: " + command), first.sub_rule, first.strength, first.copied)
            gone.update(map(id, others))
    findings.findings = [said.get(id(finding), finding) for finding in findings.findings if id(finding) not in gone]


def check_python_copies(base_commit, repository_index, findings, notes):
    """Functions, methods and classes that do the work of other code (clones/): what the branch wrote or changed is compared
    with the whole project; a pair that was a copy before the branch is not reported. After an edit: step.py."""
    report_python_copies(find_python_copies(base_commit, repository_index), findings, notes)


def find_python_copies(base_commit, repository_index, hand_over=None):
    """The search alone, as plain data for report_python_copies(): it may run in another process. hand_over: takes the copies of
    whole functions in the same form long before the rest is found."""
    is_whole = repository_index is not None and repository_index.whole_project
    copies, copy_notes = review_findings(None if is_whole else base_commit, code_files=None if repository_index is None else repository_index.code_files,
                                         hand_over=None if hand_over is None else lambda equal: hand_over(plain_copies(equal, [])))
    return plain_copies(copies, copy_notes)


def plain_copies(copies, copy_notes):
    told = {(copy.pair.own.file, copy.pair.own.line, copy.pair.own.end_line) for copy in copies if copy.code == "DUPLICATE_FUNCTION" and copy.is_sure}
    return [(copy.rule_id, copy.pair.own.file, copy.line, copy.message, copy.fix, copy.strength,
             (tuple(sorted({copy.pair.own.file, copy.pair.other.file})), copy.saved, copy.unused_at, tuple((entry.file, entry.line, entry.name) for entry in (copy.pair.own, copy.pair.other)), copy.files())) for copy in copies], told, copy_notes


def report_python_copies(found, findings, notes):
    copies, functions, copy_notes = found
    told = {(file, line) for file, first, last in functions for line in range(first, last + 1)}
    findings.findings = [finding for finding in findings.findings   # a copy asks the same and decides the same
                         if finding[3] not in ("SIMILAR_QUERY", "SIMILAR_FUNCTION") or (finding[1], finding[2]) not in told]
    for copy_rule, file, line, message, fix, strength, copied in copies:
        level, code, rule_id = COPY_RULES[copy_rule]
        sub_rule = split_rule_id(rule_id)[1]
        findings.add(level, file, line, code, message, fix, sub_rule=sub_rule, strength=strength, copied=copied, may_block=not is_told_unlike(message))
    notes.extend(copy_notes)


def check_same_answers(file_path, base_entry, changed_lines, repository_index, findings):
    """New functions that ask the database or decide a fact as another function does, whatever else they do."""
    syntax_tree = parsed_repository_file(file_path)
    if syntax_tree is None or file_path not in repository_index.entries_by_file:
        return
    base_symbols = {symbol[1] for symbol in (base_entry or {}).get("symbols", []) if symbol[0] == "def"}
    class_models = class_models_of_methods(syntax_tree)
    for qualified_name, function_node, _ in iterate_functions(syntax_tree):
        first_line, last_line = node_line_range(function_node)
        if qualified_name not in base_symbols and changed_lines.intersection(range(first_line, last_line + 1)):
            add_similar_query_finding(file_path, qualified_name, function_node, repository_index, findings,
                                      class_models.get(function_node, ""))
            add_same_predicate_finding(file_path, qualified_name, function_node, repository_index, findings)


MAXIMUM_NESTED_COPY_LINES = 6   # a closure this short (find(value) over a list of the enclosing function) is its part


def body_line_count(function_node):
    body = body_without_docstring(function_node)
    return body[-1].end_lineno - body[0].lineno + 1 if body else 0


def is_short_protocol_method(function_node):
    """__getattr__, __repr__, __eq__ of at most four body lines: Python calls them by name on each class."""
    name = function_node.name
    return name.startswith("__") and name.endswith("__") and len(name) > 4 \
        and body_line_count(function_node) <= MAXIMUM_PROTOCOL_METHOD_LINES


MAXIMUM_PROTOCOL_METHOD_LINES = 6   # the singleton idiom of __new__ (get the instance, else create and init it)
MAXIMUM_TRIVIAL_STATEMENT_LINES = 3   # body lines without the docstring


def is_trivial_function(function_node):
    """A body of at most three lines (return bool(self._backend.isActive()) and ..., a for with one call): the same
    short override in two classes fills one hook of each, not logic to share. A longer body (a call with ten keyword
    arguments, a check that raises its own error) is; so is a short module function copied into another module."""
    return 0 < body_line_count(function_node) <= MAXIMUM_TRIVIAL_STATEMENT_LINES


MAXIMUM_SUPER_HOOK_LINES = 10


def extends_own_super(function_node):
    """A short method that starts from super() of its own name (result = super().to_representation(obj); ...;
    instance = super().create(data); ...): it extends the hook of its own base class; two copies over two different
    bases have no common place except the framework."""
    if body_line_count(function_node) > MAXIMUM_SUPER_HOOK_LINES:
        return False
    return any(isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
               and node.func.attr == function_node.name and isinstance(node.func.value, ast.Call)
               and called_name(node.func.value) == "super" for node in own_nodes(function_node))


def is_short_signal_receiver(function_node):
    """@receiver(post_save) and @receiver(post_delete) of at most four body lines: Django connects one function per
    signal, the pair does the same few calls on purpose."""
    return body_line_count(function_node) <= MAXIMUM_HOOK_OVERRIDE_LINES and any(
        isinstance(decorator, ast.Call) and called_name(decorator) == "receiver"
        for decorator in function_node.decorator_list)


def is_super_extension(function_node):
    """schema = super().result_schema; schema['$defs'][...] = {...}; return schema: a hook that takes the value of the
    base class and changes one written-out part of it. It calls nothing but super() of its own name."""
    body = body_without_docstring(function_node)
    if not body or len(body) > MAXIMUM_DELEGATION_STATEMENTS:
        return False
    own_super = [node for node in ast.walk(body[0]) if isinstance(node, ast.Attribute)
                 and node.attr == function_node.name and isinstance(node.value, ast.Call)
                 and called_name(node.value) == "super"]
    calls = [node for statement in body for node in ast.walk(statement) if isinstance(node, ast.Call)]
    return bool(own_super) and all(called_name(call) == "super" or isinstance(call.func, ast.Attribute)
                                   and call.func.attr == function_node.name for call in calls)


def other_file_overrides_base(file_path, qualified_name, other, syntax_tree):
    """Both copies are methods of sibling classes of this module that override a method of the same name of their
    common base class in this module (StripeSofort and StripeRedirectWithPhoneNumberMethod, both
    StripeRedirectMethod, each with its own payment_form_render)."""
    other_name, other_file = other[0], other[1]
    if other_file != file_path or syntax_tree is None or qualified_name.count(".") != 1 or other_name.count(".") != 1:
        return False
    classes = {node.name: node for node in syntax_tree.body if isinstance(node, ast.ClassDef)}
    own_class, method = qualified_name.split(".")
    other_class, other_method = other_name.split(".")
    if method != other_method or own_class not in classes or other_class not in classes:
        return False
    common = set(class_base_names(classes[own_class])) & set(class_base_names(classes[other_class]))
    return any(name in classes and any(isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == method
                                       for item in classes[name].body) for name in common)


MAXIMUM_DELEGATION_STATEMENTS = 3
DELEGATION_IGNORED_CALLS = {"cast", "super"}   # typing.cast and the super() of super().name(...)


MAXIMUM_HOOK_OVERRIDE_LINES = 4
SERIALIZER_HOOK_NAME_PATTERN = re.compile(r"^(?:get_\w+|to_representation|to_internal_value|validate(?:_\w+)?)$")
SERIALIZER_CLASS_SUFFIXES = ("Serializer", "Field")


def is_serializer_hook(qualified_name, function_node):
    """A DRF hook of at most four body lines (get_<field>(self, obj) of a SerializerMethodField, to_representation,
    validate_<field>) in a serializer or field class: the framework calls it by name, two serializers with the same few
    lines have no common place for it. get_is_owner(self, obj): request = ...; return obj.is_owner(request.user)"""
    parts = qualified_name.split(".")
    body = body_without_docstring(function_node)
    return len(parts) >= 2 and parts[-2].endswith(SERIALIZER_CLASS_SUFFIXES) \
        and bool(SERIALIZER_HOOK_NAME_PATTERN.match(function_node.name)) and bool(body) \
        and body[-1].end_lineno - body[0].lineno + 1 <= MAXIMUM_HOOK_OVERRIDE_LINES


def is_state_predicate(function_node):
    """def is_completed(self): return self.status == Status.COMPLETED.value: an is_/has_ method of one or two lines
    that reads fields of self and calls nothing; every model with a status field has one."""
    body = body_without_docstring(function_node)
    arguments = function_node.args.args
    return len(body) == 1 and isinstance(body[0], ast.Return) and len(arguments) == 1 and arguments[0].arg == "self" \
        and function_node.name.startswith(("is_", "has_")) and body[0].end_lineno - body[0].lineno + 1 <= 2 \
        and not any(isinstance(node, ast.Call) for node in ast.walk(body[0]))


HOOK_OVERRIDE_CALLS = {"reverse", "_", "gettext", "gettext_lazy", "pgettext"}   # a URL or a message text
FIELD_HOOK_PREFIXES = ("validate_", "clean_")   # DRF validate_<field>(self, value), Django clean_<field>(self)


def is_short_route_handler(function_node):
    """A handler of at most four body lines registered with a router decorator (@router.get("/x"), @router.post("/x")):
    two routes that answer with the same few lines (the same call for GET and POST) keep one function each, the
    framework joins them to the URL."""
    body = body_without_docstring(function_node)
    return bool(body) and body[-1].end_lineno - body[0].lineno + 1 <= MAXIMUM_HOOK_OVERRIDE_LINES and any(
        isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute)
        and decorator.func.attr in ROUTE_DECORATOR_METHODS for decorator in function_node.decorator_list)


def is_short_hook_override(function_node):
    """A method of at most four body lines that fills a framework hook: it extends super() of its own name
    (get_context_data adds one key, to_representation drops one field, form_invalid adds a message), or only calls the
    view itself and builds a URL (get() renders get_object()). Two views with the same few lines share the framework,
    not logic of their own to extract."""
    body = body_without_docstring(function_node)
    arguments = function_node.args.args
    if not body or not arguments or arguments[0].arg != "self" \
            or body[-1].end_lineno - body[0].lineno + 1 > MAXIMUM_HOOK_OVERRIDE_LINES:
        return False
    if function_node.name.startswith(FIELD_HOOK_PREFIXES):
        return True   # a validator of one field: the value in, the value (or an error) out
    calls = [node for node in own_nodes(function_node) if isinstance(node, ast.Call)]
    extends_super = any(isinstance(call.func, ast.Attribute) and call.func.attr == function_node.name
                        and (isinstance(call.func.value, ast.Call) and called_name(call.func.value) == "super"
                             or call.args and isinstance(call.args[0], ast.Name) and call.args[0].id == "self")
                        for call in calls)   # super().name(...) or Base.name(self, ...)
    return bool(calls) and (extends_super or all(
        attribute_chain(call.func)[:1] == ["self"] or called_name(call) in HOOK_OVERRIDE_CALLS for call in calls))


def is_delegation_chain(function_node):
    """A short straight-line override that asks super() and a related object the same question it answers itself
    (return super().has_permission(user) and self.project.has_permission(user)): copies of it in two classes have
    nothing to extract. Only own-name calls on super() and on another object: one more call is logic of its own."""
    body = body_without_docstring(function_node)
    if not body or len(body) > MAXIMUM_DELEGATION_STATEMENTS \
            or not all(isinstance(statement, (ast.Assign, ast.AnnAssign, ast.Return)) for statement in body):
        return False
    calls = [node for node in own_nodes(function_node) if isinstance(node, ast.Call)
             and called_name(node) not in DELEGATION_IGNORED_CALLS]
    if not calls or any(called_name(call) != function_node.name or not isinstance(call.func, ast.Attribute)
                        for call in calls):
        return False
    on_super = [call for call in calls
                if isinstance(call.func.value, ast.Call) and called_name(call.func.value) == "super"]
    return bool(on_super) and len(on_super) < len(calls)


def how_signs_differ(sign, other_sign):
    """(words, fix) of two comparisons of the same values, "<" and ">=" with the terms on the same side."""
    if sign == other_sign:
        return "it decides the same fact", "call the existing function"
    fix = "call the existing function, with `not` where its answer is the opposite one"
    if sign == OPPOSITE_SIGNS[other_sign]:
        return "one comparison is true exactly where the other is false, the same fact asked from both sides", fix
    if sign[0] == other_sign[0]:
        return "the same fact, but only one of the comparisons is true for equal values", "call the existing function; if the boundary (< or <=) must differ, say why"
    return "one comparison is true where the other is false, but for equal values both are {}".format("true" if "=" in sign else "false"), fix + "; if the boundary must be such, say why"


def add_same_predicate_finding(file_path, qualified_name, function_node, repository_index, findings):
    """SIMILAR_FUNCTION: a new function or method that compares the same sum as another function (a fact such as
    "the trial is over" computed again, maybe the other way round or with another boundary)."""
    if is_test_file(file_path):
        return   # tests repeat the rule they check on purpose
    changed_by_file = repository_index.changed_lines_by_file
    for line_number, predicate_print, sign in function_predicate_prints(function_node):
        others = sorted((item for item in repository_index.predicate_prints.get(predicate_print, [])
                         if (item[0], item[1]) != (qualified_name, file_path)),
                        key=lambda item: item[2] in changed_by_file.get(item[1], set()))   # existing code first
        others = [item for item in others if frozenset([(qualified_name, file_path), (item[0], item[1])])
                  not in repository_index.reported_predicate_pairs]
        if not others:
            continue
        other_name, other_file, other_line, other_sign = others[0]
        repository_index.reported_predicate_pairs.add(frozenset([(qualified_name, file_path), (other_name, other_file)]))
        words, fix = how_signs_differ(sign, other_sign)
        findings.add(CHECK, file_path, line_number, "SIMILAR_FUNCTION",
                     "{} compares the same values as {} in {}:{} ({}): {}.".format(
                         qualified_name, other_name, other_file, other_line, ", ".join(term[1:] for term in predicate_print.split("|")), words), fix,
                     sub_rule="same-predicate")
        return




def check_script_exports(file_path, source_text, base_text, changed_lines, repository_index, unused_candidates):
    """New exported names of a script; whether anything uses them is asked once for all files."""
    entry = repository_index.entries_by_file.get(file_path)
    if entry is None or TEST_HELP_PATTERN.search(file_path):
        return   # a fixture of a check: nothing imports it on purpose
    base_names = {symbol[1] for symbol in index_script_source(base_text)["symbols"]} if base_text else set()
    source_lines = source_text.splitlines()
    for kind, name, line_number, _, _ in entry["symbols"]:
        if line_number not in changed_lines or name in base_names:
            continue
        declaration = source_lines[line_number - 1] if line_number <= len(source_lines) else ""
        if declaration.startswith("export ") and not declaration.startswith("export default") \
                and not is_published_package_export(file_path) \
                and not is_script_export_kept(source_lines, line_number, declaration):
            unused_candidates.append((file_path, line_number, name, "component or function" if kind == "def" else kind))
