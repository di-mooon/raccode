"""Migrations."""
import functools
import os
import re

from raccode.core import (
    BLOCKING, CHECK, MIGRATION_FILE_PATTERN, project_python, read_text, run_git, run_process, sub_rule_of,
)
from raccode.syntax import ast, called_name, is_literal_text, keyword_value, parse_python
from raccode.index import RELATION_FIELD_KINDS, parsed_repository_file
from raccode.facts import TEST_OR_FIXTURE_PATH_PATTERN

INCOMPATIBLE_MIGRATION_OPERATIONS = {"RemoveField", "RenameField", "RenameModel", "DeleteModel", "AlterModelTable"}

EMPTY_TEXT_FIELD_SUFFIXES = ("CharField", "TextField", "FileField", "ImageField", "EmailField", "URLField", "SlugField")


# AddField of these adds no column: a many-to-many table (TaggableManager of django-taggit, a GenericRelation)
NO_COLUMN_FIELD_CLASSES = {"TaggableManager", "GenericRelation"}
FOREIGN_KEY_FIELD_CLASSES = {"ForeignKey", "OneToOneField", "TreeForeignKey", "ParentalKey"}
INITIAL_MIGRATION_NAME_PATTERN = re.compile(r"^0001_")


def new_field_call(add_field_call):
    """The field=... of AddField(model_name, name, field): the keyword or the third argument; None for anything else."""
    field_call = keyword_value(add_field_call, "field")
    if field_call is None and len(add_field_call.args) >= 3:
        field_call = add_field_call.args[2]
    return field_call if isinstance(field_call, ast.Call) else None


def is_unsafe_new_field(add_field_call):
    """AddField of a non-null column without a default: fails, or locks a table that has rows. A many-to-many field
    (ManyToManyField, TaggableManager) adds no column; an AutoField takes its values from a sequence."""
    field_call = new_field_call(add_field_call)
    field_class = called_name(field_call) if field_call is not None else ""
    inner = field_call.args[0] if field_call is not None and field_call.args else None
    if field_class and not field_class.endswith("Field") and field_class not in NO_COLUMN_FIELD_CLASSES \
            and isinstance(inner, ast.Call) and called_name(inner).endswith("Field"):
        field_call, field_class = inner, called_name(inner)   # encrypt(models.CharField(null=True)): the field inside
    if not field_class or field_class.endswith("ManyToManyField") or field_class.startswith("Null") \
            or field_class in NO_COLUMN_FIELD_CLASSES or field_class.endswith("AutoField"):
        return False   # NullCharField, NullBooleanField set null=True themselves
    if any(isinstance(keyword_value(field_call, name), ast.Constant) and keyword_value(field_call, name).value is True
           for name in ("auto_now", "auto_now_add")):
        return False   # the schema editor fills the old rows with timezone.now() (BaseDatabaseSchemaEditor._effective_default)
    null_value = keyword_value(field_call, "null")
    allows_null = isinstance(null_value, ast.Constant) and null_value.value in (True, "True")   # null='True' works too
    has_default = keyword_value(field_call, "default") is not None or keyword_value(field_call, "db_default") is not None
    blank_value = keyword_value(field_call, "blank")
    fills_empty_text = isinstance(blank_value, ast.Constant) and blank_value.value is True \
        and field_class.endswith(EMPTY_TEXT_FIELD_SUFFIXES)   # Django stores '' in the old rows of a blank text field
    return not allows_null and not has_default and not fills_empty_text


def operation_model_name(call_node, keyword_name):
    """The model of CreateModel(name=...) or AddField(model_name=...), lower case; empty when it is not a text."""
    value = keyword_value(call_node, keyword_name)
    if value is None and call_node.args:
        value = call_node.args[0]
    return value.value.lower() if isinstance(value, ast.Constant) and isinstance(value.value, str) else ""


def operation_field_name(call_node):
    """The field of AddField/RemoveField(model_name, name): lower case; empty when it is not a text."""
    value = keyword_value(call_node, "name")
    if value is None and len(call_node.args) >= 2:
        value = call_node.args[1]
    return value.value.lower() if isinstance(value, ast.Constant) and isinstance(value.value, str) else ""


def migration_class_value(syntax_tree, name):
    """The value of <name> = ... in class Migration of a migration module; None when it is not set."""
    for class_node in syntax_tree.body:
        if not (isinstance(class_node, ast.ClassDef) and class_node.name == "Migration"):
            continue
        for statement in class_node.body:
            targets = statement.targets if isinstance(statement, ast.Assign) else \
                [statement.target] if isinstance(statement, ast.AnnAssign) else []
            if any(isinstance(target, ast.Name) and target.id == name for target in targets):
                return statement.value
    return None


def is_initial_migration(file_path, syntax_tree):
    """initial = True in class Migration, or the file 0001_*.py: the first migration of an app creates its tables."""
    initial = migration_class_value(syntax_tree, "initial")
    return isinstance(initial, ast.Constant) and initial.value is True \
        or bool(INITIAL_MIGRATION_NAME_PATTERN.match(os.path.basename(file_path)))


def is_squashed_migration(syntax_tree):
    """replaces = [...] not empty: a squash replays migrations a database that has them applied never runs again.
    Also replaces built by an expression ([...] + _squashed.replaces(...), a call, a comprehension): it names the
    replaced migrations too."""
    replaces = migration_class_value(syntax_tree, "replaces")
    if isinstance(replaces, (ast.List, ast.Tuple)):
        return bool(replaces.elts)
    return isinstance(replaces, (ast.BinOp, ast.Call, ast.ListComp, ast.Name, ast.Attribute))


def is_safe_after_deploy(syntax_tree):
    """safe = Safe.after_deploy() (django-safemigrate): the migration runs after the new code is out, so no old code
    reads the column or table it removes; Safe.always() says it is safe either way."""
    safe = migration_class_value(syntax_tree, "safe")
    if isinstance(safe, ast.Call):
        safe = safe.func
    return isinstance(safe, ast.Attribute) and isinstance(safe.value, ast.Name) and safe.value.id == "Safe" \
        and safe.attr in ("after_deploy", "always")


def is_test_app_migration(file_path):
    """A migration of an app that only the tests install (tests/_site/apps/x/migrations): the test database is
    made from nothing at each run, no deploy or rollback runs it."""
    return bool(re.search(r"(?:^|/)tests?/", file_path.replace("\\", "/")))


def migration_dependencies(syntax_tree):
    """(app label, migration name) of the dependencies = [...] written as pairs of texts; swappable_dependency() and
    other calls are left out."""
    dependencies = migration_class_value(syntax_tree, "dependencies")
    pairs = []
    for item in dependencies.elts if isinstance(dependencies, (ast.List, ast.Tuple)) else ():
        if isinstance(item, ast.Tuple) and len(item.elts) == 2 and all(is_literal_text(part) for part in item.elts):
            pairs.append((item.elts[0].value, item.elts[1].value))
    return pairs


def created_model_names(syntax_tree):
    return {operation_model_name(node, "name") for node in ast.walk(syntax_tree)
            if isinstance(node, ast.Call) and called_name(node) == "CreateModel"} - {""}


def models_of_split_initial(file_path, syntax_tree):
    """Models whose table an initial migration of this app this one depends on creates, when every dependency is an
    initial migration (0002_auto: makemigrations split the foreign keys of 0001_initial off for a circular
    dependency): the tables are as empty as in 0001_initial."""
    dependencies = migration_dependencies(syntax_tree)
    if not dependencies or not all(INITIAL_MIGRATION_NAME_PATTERN.match(name) for _, name in dependencies):
        return set()
    models = set()
    for _, name in dependencies:
        dependency_tree = parsed_repository_file(os.path.join(os.path.dirname(file_path), name + ".py"))
        if dependency_tree is not None:
            models |= created_model_names(dependency_tree)
    return models


def state_only_operations(syntax_tree):
    """Operations in SeparateDatabaseAndState(state_operations=[...]): they change the models Django keeps in
    memory, not the database."""
    nodes = set()
    for node in ast.walk(syntax_tree):
        if isinstance(node, ast.Call) and called_name(node) == "SeparateDatabaseAndState":
            state = keyword_value(node, "state_operations")
            if state is None and node.args:
                state = node.args[0]
            if state is not None:
                nodes.update(id(item) for item in ast.walk(state) if isinstance(item, ast.Call))
    return nodes


@functools.lru_cache(maxsize=None)
def is_whole_project_review(base_commit):
    """--base names a tree (the empty tree): every file of the project is reviewed as new."""
    return bool(base_commit) and (run_git(["cat-file", "-t", base_commit]) or "").strip() == "tree"


@functools.lru_cache(maxsize=None)
def model_class_in_code(model_name):
    """A class <Model>( in a Python file of the repository outside the migrations (the name in lower case)."""
    output = run_git(["grep", "-l", "-i", "-E", r"^\s*class\s+{}\s*[(:]".format(re.escape(model_name)), "--", "*.py"]) or ""
    return any(not MIGRATION_FILE_PATTERN.search(path) for path in output.splitlines())


@functools.lru_cache(maxsize=None)
def is_model_unused_at(base_commit, model_name):
    """The code of the base commit (the code running during the deploy) defines the model (the name in any case) but
    names it nowhere else outside migrations and tests, and the model holds no relation field: the old code never
    queries its table (a delete of another row cascades into it only over a relation). The second step of a two-step
    removal: the code stopped using the model in an earlier change, this migration drops the table."""
    if not model_name:
        return False
    output = run_git(["grep", "-n", "-i", "-w", "-F", model_name, base_commit, "--", "*.py"])
    if output is None:
        return False
    definitions = []
    for line in output.splitlines():
        _, _, rest = line.partition(":")
        path, _, rest = rest.partition(":")
        _, _, text = rest.partition(":")
        if MIGRATION_FILE_PATTERN.search(path) or TEST_OR_FIXTURE_PATH_PATTERN.search(path):
            continue
        if not re.match(r"\s*class\s+{}\s*[(:]".format(re.escape(model_name)), text, re.IGNORECASE):
            return False   # an import, a query, admin.site.register(...): the old code uses the model
        definitions.append(path)
    if len(definitions) != 1:
        return False
    syntax_tree = parse_python(run_git(["show", "{}:{}".format(base_commit, definitions[0])]) or "")
    class_node = next((node for node in ast.walk(syntax_tree) if isinstance(node, ast.ClassDef)
                       and node.name.lower() == model_name.lower()), None) if syntax_tree is not None else None
    return class_node is not None and not any(
        isinstance(node, ast.Call) and (called_name(node) in RELATION_FIELD_KINDS.keys() - NO_COLUMN_FIELD_CLASSES
                                        or re.search(r"ForeignKey|OneToOne|ManyToMany|ParentalKey", called_name(node)))
        for node in ast.walk(class_node))


def has_reverse_operation(call_node, keyword_name):
    """RunPython(forward, reverse) / RunSQL(sql, reverse_sql), the keyword, or arguments unpacked (*pair, **options)
    that may hold it."""
    return len(call_node.args) >= 2 or keyword_value(call_node, keyword_name) is not None \
        or any(isinstance(argument, ast.Starred) for argument in call_node.args) \
        or any(keyword.arg is None for keyword in call_node.keywords)


def check_migration_file(file_path, changed_lines, findings, base_commit=None):
    """Migration operations that break a deploy (a column the running code still reads, a non-null column on a
    table with rows) or a rollback. Django never runs a module whose name starts with _ (_squashed_30.py holds
    operations a squash imports); a squash (replaces = [...]) replays migrations that have run; an initial migration
    creates empty tables and is rolled back only with the whole app; a migration of a test app (tests/) runs only on
    the fresh test database; safe = Safe.after_deploy() removes a column or table after the old code is gone."""
    if os.path.basename(file_path).startswith(("_", "~")):
        return
    syntax_tree = parse_python(read_text(file_path))
    if syntax_tree is None or is_squashed_migration(syntax_tree) or is_test_app_migration(file_path):
        return
    removes_after_deploy = is_safe_after_deploy(syntax_tree)
    initial = is_initial_migration(file_path, syntax_tree)
    created_models = created_model_names(syntax_tree)
    empty_tables = created_models | models_of_split_initial(file_path, syntax_tree)
    state_only = state_only_operations(syntax_tree)
    calls = [node for node in ast.walk(syntax_tree) if isinstance(node, ast.Call) and id(node) not in state_only]
    added_fields = {(operation_model_name(node, "model_name"), operation_field_name(node))
                    for node in calls if called_name(node) == "AddField"}
    deleted_models = {operation_model_name(node, "name") for node in calls if called_name(node) == "DeleteModel"}
    whole_project = is_whole_project_review(base_commit)
    for node in calls:
        if node.lineno not in changed_lines:
            continue
        name = called_name(node)
        if name == "AddField" and not initial and is_unsafe_new_field(node) \
                and operation_model_name(node, "model_name") not in empty_tables:   # a table of this migration is empty
            form = "foreign-key" if called_name(new_field_call(node)) in FOREIGN_KEY_FIELD_CLASSES else "value"
            findings.add(BLOCKING, file_path, node.lineno, "MIGRATION_NOT_NULL",
                         "new non-null field without a default: fails or locks a table that has rows.",
                         "add it with null=True, fill it in a data migration, then make it non-null",
                         sub_rule=sub_rule_of("MIGRATION_NOT_NULL", form))
        elif name == "RunPython" and not initial and not has_reverse_operation(node, "reverse_code"):
            findings.add(CHECK, file_path, node.lineno, "MIGRATION_NO_REVERSE", "RunPython without reverse_code: cannot be rolled back.",
                         "add reverse_code (migrations.RunPython.noop if there is nothing to undo)",
                         sub_rule=sub_rule_of("MIGRATION_NO_REVERSE", name))
        elif name == "RunSQL" and not initial and not has_reverse_operation(node, "reverse_sql"):
            findings.add(CHECK, file_path, node.lineno, "MIGRATION_NO_REVERSE", "RunSQL without reverse_sql.", "add reverse_sql",
                         sub_rule=sub_rule_of("MIGRATION_NO_REVERSE", name))
        elif name in INCOMPATIBLE_MIGRATION_OPERATIONS and not initial \
                and not (removes_after_deploy and name in ("RemoveField", "DeleteModel")) \
                and not is_recreated(node, name, created_models, added_fields, deleted_models) \
                and not (whole_project and name == "DeleteModel"
                         and not model_class_in_code(operation_model_name(node, "name"))) \
                and not (name == "DeleteModel" and base_commit and not whole_project
                         and is_model_unused_at(base_commit, operation_model_name(node, "name"))):
            findings.add(CHECK, file_path, node.lineno, "MIGRATION_INCOMPATIBLE",
                         "{}: the code still running during the deploy uses the old name or column.".format(name),
                         "deploy in two steps: first the code stops using it, then the migration",
                         sub_rule=sub_rule_of("MIGRATION_INCOMPATIBLE", name))


def is_recreated(call_node, name, created_models, added_fields, deleted_models):
    """DeleteModel X with CreateModel X, RemoveField x.f with AddField x.f in the same migration: the table or the
    column is there again when the migration ends (a redesign, a primary key changed from uuid to bigint). A
    RemoveField of a model the migration deletes is part of the DeleteModel, which is reported on its own line."""
    if name == "DeleteModel":
        return operation_model_name(call_node, "name") in created_models
    if name == "RemoveField":
        model_name = operation_model_name(call_node, "model_name")
        return (model_name, operation_field_name(call_node)) in added_fields or model_name in deleted_models
    return False


def check_missing_migrations(django_folder, findings, notes):
    exit_code, output, error_output = run_process(
        [project_python(), "manage.py", "makemigrations", "--check", "--dry-run"], working_folder=django_folder)
    if exit_code == 0:
        return
    output_text = (output + error_output).strip()
    if exit_code is not None and "Migrations for" in output_text:
        findings.add(BLOCKING, os.path.join(django_folder, "manage.py").replace(os.sep, "/"), 1, "MISSING_MIGRATION",
                     "models changed without a migration: {}".format(
                         " ".join(line.strip() for line in output_text.splitlines()[:4])),
                     "run makemigrations for these apps and add the migration to the branch")
    else:
        last_line = output_text.splitlines()[-1] if output_text else "exit code {}".format(exit_code)
        notes.append("makemigrations --check could not start Django: {}".format(last_line[:200]))
