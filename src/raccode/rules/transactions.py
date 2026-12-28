"""Transactions, races of rows, states saved before an outside effect."""
import functools
import os
import re

from raccode.core import BLOCKING, CHECK, is_silent_rule, is_test_file, read_text, source_lines_of, sub_rule_of
from raccode.syntax import (
    ast, attribute_chain, build_parent_map, called_name, class_base_names, innermost_function_at, is_literal_text,
    is_true_constant, iterate_functions, keyword_value, literal_value, node_line_range, node_source, own_nodes,
    parameter_names,
)
from raccode.index import parsed_repository_file
from raccode.model.unique_columns import unique_in_migrations, unique_in_scripts
from raccode.rules.number_use import does_harm
from raccode.rules.races import is_run_by_hand
from raccode.shared import project_model
from raccode.facts import (
    ONE_OFF_DATA_PATH_PATTERN, REQUEST_OBJECT_NAMES, SINGLE_OBJECT_SOURCES, STATE_FIELD_PATTERN, call_sites,
    changed_functions, direct_outside_call, imported_from, is_atomic_context, is_commit_aware_task_call,
    is_frozen_constant_file, is_passed_to_on_commit, is_test_module, module_file, queried_object_variables,
)

NUMBER_CHANGE_OPERATORS = (ast.Add, ast.Sub)
ROW_WRITE_METHODS = {"create", "bulk_create", "get_or_create", "update_or_create"}
TEXT_VALUE_TYPES = (ast.JoinedStr, ast.List, ast.Tuple, ast.ListComp)


def object_text(node):
    """Dotted text of the object a call or attribute is on; super() counts as self."""
    if isinstance(node, ast.Call) and called_name(node) == "super":
        return "self"
    return ".".join(attribute_chain(node))


def number_changes(function_node):
    """(object, attribute, line) of obj.attr += n, obj.attr -= n and obj.attr = obj.attr +/- n."""
    for node in own_nodes(function_node):
        if (isinstance(node, ast.AugAssign) and isinstance(node.op, NUMBER_CHANGE_OPERATORS)
                and isinstance(node.target, ast.Attribute) and not isinstance(node.value, TEXT_VALUE_TYPES)
                and not is_literal_text(node.value)):
            yield object_text(node.target.value), node.target.attr, node.lineno
        elif (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Attribute)
              and isinstance(node.value, ast.BinOp) and isinstance(node.value.op, NUMBER_CHANGE_OPERATORS)
              and not any(isinstance(side, TEXT_VALUE_TYPES) or is_literal_text(side) for side in (node.value.left, node.value.right))):
            target_chain = attribute_chain(node.targets[0])
            if target_chain in (attribute_chain(node.value.left), attribute_chain(node.value.right)):
                yield object_text(node.targets[0].value), node.targets[0].attr, node.lineno


def row_writes(function_node):
    """([(object, line)] of obj.save() calls, [line] of create/bulk_create/get_or_create/update_or_create)."""
    saves, creates = [], []
    for node in own_nodes(function_node):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr == "save":
                saves.append((object_text(node.func.value), node.lineno))
            elif node.func.attr in ROW_WRITE_METHODS:
                creates.append(node.lineno)
    return saves, creates


ACCEPTED_RACE_PATTERN = re.compile(r"#.*\brace\b(.*\n\s*#)*.*\b(ok|fine|acceptable|inexact|harmless|on purpose)\b",
                                   re.IGNORECASE)


def race_accepted(file_path, function_node):
    """A comment in the function says the race is known and accepted: «Race condition: ... It's OK to be a little
    inexact here» (a counter that limits the rate of calls)."""
    first_line, last_line = node_line_range(function_node)
    text = "\n".join(source_lines_of(read_text(file_path))[first_line - 1:last_line])
    return bool(ACCEPTED_RACE_PATTERN.search(text))


def has_transaction_or_lock(function_node):
    decorator_names = {name for decorator in function_node.decorator_list for name in attribute_chain(decorator)}
    if "atomic" in decorator_names:
        return True
    for node in own_nodes(function_node):
        if isinstance(node, (ast.With, ast.AsyncWith)) and any(
                "atomic" in attribute_chain(item.context_expr) for item in node.items):
            return True
        if isinstance(node, ast.Attribute) and node.attr == "select_for_update":
            return True
    return False


def is_management_command_file(file_path):
    """A Django management command: one operator runs it, at the terminal (create_dummy_data asks with input())."""
    return "/management/commands/" in "/" + file_path


def is_refused_by_the_table(model_name, file_path, asked):
    """A unique rule of an abstract parent, of a migration or of a script covers the fields of the question: {"owner", "name"}."""
    model = project_model()
    definition = model.resolve(model_name, file_path) if model.django.used else None
    row = model.django.model(definition) if definition is not None else None
    if row is None:
        return False
    asked = {row.field_called(name) for name in asked}
    return row.has_unread_rules or any(set(fields) <= asked for fields in [*row.unique_sets, *(names for names, _condition in unique_in_migrations(model, row)), *unique_in_scripts(model, row)])


def has_unique_constraint(repository_index, model_name, file_path):
    """The model declares a unique rule (UniqueConstraint, unique_together, a unique=True field): the second of two
    racing creates fails with IntegrityError instead of writing a duplicate row."""
    for model_file in repository_index.model_files.get(model_name, ()):
        syntax_tree = parsed_repository_file(model_file)
        for node in ast.walk(syntax_tree) if syntax_tree is not None else []:
            if isinstance(node, ast.ClassDef) and node.name == model_name:
                for item in ast.walk(node):
                    if isinstance(item, ast.Call) and called_name(item) == "UniqueConstraint" or isinstance(
                            item, ast.Name) and item.id == "unique_together" or isinstance(
                            item, ast.keyword) and item.arg in ("unique", "primary_key") and is_true_constant(item.value):
                        return True
    return False


@functools.lru_cache(maxsize=None)
def callers_hold_transaction(function_name, depth=2):
    """Every caller of the function (outside tests) runs it inside transaction.atomic or with a row lock, itself or
    through its own callers (OrderImporter.import_order() under the @transaction.atomic import_order(), depth levels)."""
    callers = [caller for caller in call_sites(function_name) if not is_test_file(caller[0])]
    if not callers:
        return False
    for caller_file, line_number, _ in callers:
        syntax_tree = parsed_repository_file(caller_file)
        if syntax_tree is None:
            return False
        _, caller_function = innermost_function_at(syntax_tree, line_number)
        if caller_function is None:
            return False
        if not has_transaction_or_lock(caller_function) and not (
                depth > 1 and caller_function.name != function_name
                and callers_hold_transaction(caller_function.name, depth - 1)):
            return False
    return True


def check_unprotected_writes(file_path, syntax_tree, changed_lines, findings):
    """NO_TRANSACTION: a number changed in Python and saved, and another row written after it, without atomic or a
    lock."""
    if is_test_module(file_path):
        return   # a test runs alone: no second request races it
    for qualified_name, function_node in changed_functions(syntax_tree, changed_lines):
        changes = list(number_changes(function_node))
        if not changes or has_transaction_or_lock(function_node) or race_accepted(file_path, function_node):
            continue
        saves, creates = row_writes(function_node)
        for object_name, attribute_name, change_line in changes:
            own_saves = [line for saved_object, line in saves if saved_object == object_name]
            other_writes = sorted(line for line in [line for saved_object, line in saves if saved_object != object_name]
                                  + creates if line > change_line)
            relevant_lines = {change_line} | set(own_saves) | set(other_writes)
            if not own_saves or not other_writes or not changed_lines.intersection(relevant_lines):
                continue
            if object_name.split(".")[0] in parameter_names(function_node) and callers_hold_transaction(
                    function_node.name.split(".")[-1]):
                break   # _pay_order_action(order): its callers lock the order in transaction.atomic
            findings.add(BLOCKING, file_path, change_line, "NO_TRANSACTION",
                         "{0}: {1}.{2} is changed in Python and saved (line {3}), and another row is written at line "
                         "{4}, without transaction.atomic or select_for_update: two requests at once lose an update, "
                         "and a failure between the writes leaves the data half written.".format(
                             qualified_name, object_name, attribute_name, own_saves[0], other_writes[0]),
                         "wrap the writes in transaction.atomic() and read the row with select_for_update(), or change "
                         "the number in the database: update({}=F('{}') - n)".format(attribute_name, attribute_name),
                         sub_rule="change-then-write")
            break


VERSION_FIELD_NAMES = {"version", "revision", "lock_version"}
CELERY_TASK_DECORATORS = {"shared_task", "task", "periodic_task", "actor", "job"}


def reads_locked(value):
    """Model.objects.select_for_update().get(...) or get_object_or_404(Model.objects.select_for_update(), ...); a lock in another argument is of another row."""
    rows = value.args[0] if isinstance(value, ast.Call) and called_name(value) == "get_object_or_404" and value.args else value
    return "select_for_update" in attribute_chain(rows)


def locked_variables(function_node):
    """Variables read with select_for_update(), and the ones get_or_create/create returns (a new row is not raced)."""
    locked = set()
    for node in own_nodes(function_node):
        if isinstance(node, ast.Assign) and (reads_locked(node.value) or isinstance(
                node.value, ast.Call) and called_name(node.value) == "create" and "objects" in attribute_chain(node.value)):
            for target in node.targets:
                names = target.elts if isinstance(target, ast.Tuple) else [target]
                locked.update(name.id for name in names if isinstance(name, ast.Name))
    return locked


def has_atomic(function_node):
    decorator_names = {name for decorator in function_node.decorator_list for name in attribute_chain(decorator)}
    return "atomic" in decorator_names or any(
        isinstance(node, (ast.With, ast.AsyncWith)) and any("atomic" in attribute_chain(item.context_expr)
                                                           for item in node.items) for node in own_nodes(function_node))


def catches_integrity_error(function_node):
    return any(isinstance(node, ast.ExceptHandler) and node.type is not None and "IntegrityError" in ast.dump(node.type)
               for node in own_nodes(function_node))


FIXTURE_COMMAND_PATTERN = re.compile(r"(?:^|/)management/commands/[^/]*fixture[^/]*\.py$", re.I)   # loads dev data


def is_command_handle(syntax_tree, function_node):
    """handle() of a Django management command (a class of the module based on BaseCommand)."""
    return function_node.name == "handle" and any(
        isinstance(node, ast.ClassDef) and "BaseCommand" in class_base_names(node) and function_node in node.body
        for node in syntax_tree.body)


def is_in_existing_row_branch(function_node, write_node, created_flag):
    """obj, created = X.objects.get_or_create(...); if not created: obj.save(): the row was there before, so there is no
    half-built first write to protect: this is a second, independent write."""
    return created_flag is not None and any(
        isinstance(branch, ast.If) and isinstance(branch.test, ast.UnaryOp) and isinstance(branch.test.op, ast.Not)
        and isinstance(branch.test.operand, ast.Name) and branch.test.operand.id == created_flag
        and any(item is write_node for statement in branch.body for item in ast.walk(statement))
        for branch in own_nodes(function_node))


# NO_TRANSACTION/check-then-add: SQLAlchemy / SQLModel reads one row by a condition, adds a new row of the same model
# when none came back, and commits (concurrency-guard CG-004). Reads: session.query(M).filter(...).first() /
# one_or_none() / scalar(), session.execute(select(M).where(...)).scalar_one_or_none() / scalars().first(),
# session.scalar(select(M).where(...)), session.exec(select(M).where(...)).first() (SQLModel), awaited or not. The add:
# session.add(M(...)) or session.add(row) with row = M(...). Not reported: IntegrityError caught in the function, the
# read locks (with_for_update), an upsert (on_conflict_do_*, merge), a read by a unique rule of the model (all primary
# key columns, a unique=True column, the columns of a UniqueConstraint: the second insert fails instead of writing a
# duplicate), a comment that accepts the race.
ROW_READ_ONE_CALLS = {"first", "one_or_none", "scalar_one_or_none", "scalar", "one"}
ROW_SELECT_CALLS = {"select", "query"}
ROW_CONDITION_CALLS = {"where", "filter", "filter_by"}


def selected_model(call_node):
    """M of select(M) / session.query(M) inside the read, when the read has a condition; '' otherwise."""
    names = {called_name(node) for node in ast.walk(call_node) if isinstance(node, ast.Call)}
    if not names & ROW_CONDITION_CALLS or "with_for_update" in names:
        return ""
    for node in ast.walk(call_node):
        if isinstance(node, ast.Call) and called_name(node) in ROW_SELECT_CALLS and node.args \
                and isinstance(node.args[0], ast.Name) and node.args[0].id[:1].isupper():
            return node.args[0].id
    return ""


def condition_columns(call_node, model_name):
    """Columns the read compares: M.email == x in where()/filter(), email=x in filter_by()."""
    columns = set()
    for node in ast.walk(call_node):
        if not (isinstance(node, ast.Call) and called_name(node) in ROW_CONDITION_CALLS):
            continue
        columns.update(keyword.arg for keyword in node.keywords if keyword.arg)
        columns.update(item.attr for argument in node.args for item in ast.walk(argument)
                       if isinstance(item, ast.Attribute) and isinstance(item.value, ast.Name)
                       and item.value.id == model_name)
    return columns


# setup code that runs once, alone (an operator command, start-up provisioning): manage.py, init_database,
# seed_*, provision_*, bootstrap, populate_*, load_fixtures; the race of two requests does not apply
ONE_OFF_SETUP_PATTERN = re.compile(r"(?i)(^|_)(manage|init|initiali[sz]e|seed|provision\w*|bootstrap|install|populate"
                                   r"|load_fixtures?|fixtures?)(_|\.py$|$)")
GENERATED_KEY_CALL_PATTERN = re.compile(r"(?i)uuid|random|token|secrets|now|time|nanoid|ulid|cuid")


def model_primary_columns(model_name, file_path, repository_index):
    """Primary key columns of a SQLAlchemy / SQLModel class (primary_key=True)."""
    for model_file in list(repository_index.model_files.get(model_name, ())) or [file_path]:
        syntax_tree = parsed_repository_file(model_file)
        for node in ast.walk(syntax_tree) if syntax_tree is not None else []:
            if isinstance(node, ast.ClassDef) and node.name == model_name:
                return {statement.target.id if isinstance(statement, ast.AnnAssign) else statement.targets[0].id
                        for statement in node.body
                        if isinstance(statement, (ast.Assign, ast.AnnAssign)) and isinstance(statement.value, ast.Call)
                        and isinstance(statement.target if isinstance(statement, ast.AnnAssign) else statement.targets[0],
                                       ast.Name)
                        and any(keyword.arg == "primary_key" and is_true_constant(keyword.value)
                                for keyword in statement.value.keywords)}
    return set()


def sets_fixed_primary_key(construction, model_name, file_path, repository_index):
    """M(id=f"{tenant}_{name}", ...): every primary key column gets a value built from the inputs (no uuid4(), random,
    time): a second insert of the same row fails on the key instead of writing a duplicate."""
    primary = model_primary_columns(model_name, file_path, repository_index)
    values = {keyword.arg: keyword.value for keyword in construction.keywords if keyword.arg} if construction is not None else {}
    return bool(primary) and primary <= set(values) and not any(
        isinstance(item, ast.Call) and GENERATED_KEY_CALL_PATTERN.search(called_name(item) or "")
        or isinstance(item, ast.Constant) and item.value is None
        for column in primary for item in ast.walk(values[column]))


def read_is_unique(model_name, columns, file_path, repository_index):
    """The columns of the read cover a unique rule of the model: all its primary key columns, a unique=True column,
    or all columns of a UniqueConstraint: the second of two racing inserts fails instead of writing a duplicate."""
    files = list(repository_index.model_files.get(model_name, ())) or [file_path]
    for model_file in files:
        syntax_tree = parsed_repository_file(model_file)
        for node in ast.walk(syntax_tree) if syntax_tree is not None else []:
            if not (isinstance(node, ast.ClassDef) and node.name == model_name):
                continue
            primary = set()
            for statement in node.body:
                targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target] \
                    if isinstance(statement, ast.AnnAssign) else []
                value = getattr(statement, "value", None)
                if len(targets) != 1 or not isinstance(targets[0], ast.Name) or not isinstance(value, ast.Call):
                    continue
                flags = {keyword.arg for keyword in value.keywords if is_true_constant(keyword.value)}
                if "unique" in flags and targets[0].id in columns:
                    return True
                if "primary_key" in flags:
                    primary.add(targets[0].id)
            if primary and primary <= columns:
                return True
            for item in ast.walk(node):
                if isinstance(item, ast.Call) and called_name(item) == "UniqueConstraint":
                    names = {argument.value for argument in item.args if is_literal_text(argument)}
                    if names and names <= columns:
                        return True
    return False


def check_sqlalchemy_check_then_add(file_path, syntax_tree, changed_lines, repository_index, findings):
    """NO_TRANSACTION/check-then-add: see ROW_READ_ONE_CALLS. A migration (an Alembic revision) runs once, alone."""
    if is_test_file(file_path) or is_frozen_constant_file(file_path):
        return
    origins = imported_from(syntax_tree)   # CloudEmbeddingProvider as CloudEmbeddingProviderModel: the class name
    if ONE_OFF_SETUP_PATTERN.search(file_path.rsplit("/", 1)[-1]):
        return
    for qualified_name, function_node in changed_functions(syntax_tree, changed_lines):
        if catches_integrity_error(function_node) or race_accepted(file_path, function_node) \
                or ONE_OFF_SETUP_PATTERN.search(function_node.name):
            continue
        own = list(own_nodes(function_node))
        calls = {called_name(node) for node in own if isinstance(node, ast.Call)}
        if not calls & {"commit", "flush"} or calls & {"merge", "on_conflict_do_nothing", "on_conflict_do_update"}:
            continue
        reads, built = {}, {}
        for node in own:
            if not (isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None):
                continue
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if not (len(targets) == 1 and isinstance(targets[0], ast.Name)):
                continue
            value = node.value.value if isinstance(node.value, ast.Await) else node.value
            if isinstance(value, ast.Call) and called_name(value) in ROW_READ_ONE_CALLS | {"scalar"}:
                model = selected_model(value)
                if model:
                    reads[targets[0].id] = (model, node.lineno, condition_columns(value, model))
            elif isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id[:1].isupper():
                built[targets[0].id] = value
        if not reads:
            continue
        tested = {(item.id, node.lineno) for node in own if isinstance(node, ast.If)
                  for item in ast.walk(node.test) if isinstance(item, ast.Name)}
        for node in own:
            if not (isinstance(node, ast.Call) and called_name(node) == "add" and isinstance(node.func, ast.Attribute)
                    and len(node.args) == 1 and node.lineno in changed_lines):
                continue
            argument = node.args[0]
            construction = argument if isinstance(argument, ast.Call) and isinstance(argument.func, ast.Name) \
                else built.get(argument.id) if isinstance(argument, ast.Name) else None
            added = construction.func.id if construction is not None else ""
            found = next(((name, line, columns) for name, (model, line, columns) in reads.items()
                          if model == added and line < node.lineno and any(
                              test_name == name and line < test_line <= node.lineno for test_name, test_line in tested)),
                         None)
            model_name = origins.get(added, ("", added))[1]
            if found and not read_is_unique(model_name, found[2], file_path, repository_index) \
                    and not sets_fixed_primary_key(construction, model_name, file_path, repository_index):
                findings.add(CHECK, file_path, node.lineno, "NO_TRANSACTION",
                             "{0}: reads a {1} by a condition (line {2}) and adds a new one when none came back: two "
                             "requests at once both find nothing and insert two rows.".format(
                                 qualified_name, added, found[1]),
                             "add a unique constraint and catch IntegrityError around commit, or use an upsert "
                             "(insert(...).on_conflict_do_nothing()), or lock with with_for_update()",
                             sub_rule="check-then-add")
                break


def check_races(file_path, syntax_tree, changed_lines, repository_index, findings):
    """NO_TRANSACTION: a lost update (a number read, changed in Python and saved without a row lock, also inside
    atomic), a check-then-create race, and writes that depend on each other without transaction.atomic."""
    for qualified_name, function_node in changed_functions(syntax_tree, changed_lines):
        if is_test_module(file_path):
            return   # a test runs alone: no second request races it
        if race_accepted(file_path, function_node):
            continue
        locked = locked_variables(function_node)
        saves, creates = row_writes(function_node)
        saved_objects = {saved for saved, _ in saves}
        queried = queried_object_variables(function_node, repository_index) | {
            target.id for node in own_nodes(function_node) if isinstance(node, ast.Assign)
            for target in (node.targets[0].elts[:1] if isinstance(node.targets[0], ast.Tuple) else node.targets[:1])
            if isinstance(target, ast.Name) and isinstance(node.value, ast.Call)
            and called_name(node.value) == "get_object_or_404"}
        lost = [(attribute_name, change_line, object_name) for object_name, attribute_name, change_line in number_changes(function_node)
                if object_name.split(".")[0] not in locked and object_name.split(".")[0] in queried and object_name in saved_objects and "locked" not in function_node.name
                and change_line in changed_lines and attribute_name not in VERSION_FIELD_NAMES]
        reported = bool(lost) and not is_run_by_hand(file_path, function_node)
        if reported:
            is_told = not is_silent_rule("NO_TRANSACTION/lost-update", "NO_TRANSACTION/lost-update-hint")   # else nobody reads which of the two it is
            places = {}                      # the first of each kind
            for place in lost:
                places.setdefault(bool(is_told and does_harm(file_path, function_node, place[1], place[0])), place)
            for is_harmful, (attribute_name, change_line, object_name) in places.items():
                message = ("{0}: {1}.{2} is read, changed in Python and saved without a row lock: two requests at once read the same value and one change is lost "
                           "(transaction.atomic alone does not lock the row).").format(qualified_name, object_name, attribute_name)
                fix = "update({0}=F('{0}') +/- n) in the database, or read the row with select_for_update() inside transaction.atomic()".format(attribute_name)
                if is_harmful:
                    findings.add(CHECK, file_path, change_line, "NO_TRANSACTION", message, fix, sub_rule="lost-update")
                else:
                    findings.add(CHECK, file_path, change_line, "NO_TRANSACTION", message + " No line that decides something by this number was found: ask what a lost step does.",
                                 fix, sub_rule="lost-update-hint")
        lock_lines = [node.lineno for node in own_nodes(function_node)
                      if isinstance(node, ast.Attribute) and node.attr == "select_for_update"]
        uses_lock = locked or "locked" in function_node.name or bool(lock_lines)
        if reported or "locked" in function_node.name or catches_integrity_error(function_node):
            continue
        checked_models, created_models, asked_fields = {}, {}, {}
        for node in own_nodes(function_node):
            if isinstance(node, ast.If) and isinstance(node.test, ast.Call) and node.body and isinstance(
                    node.body[-1], (ast.Return, ast.Raise)):   # if X.objects.filter(...).exists(): return / raise
                chain = attribute_chain(node.test)
                if len(chain) >= 3 and chain[1] == "objects" and chain[-1] == "exists":
                    checked_models.setdefault(chain[0], []).append(node.lineno)
                    asked_fields.setdefault(chain[0], set()).update(word.arg for call in ast.walk(node.test) if isinstance(call, ast.Call)
                                                                    and called_name(call) == "filter" for word in call.keywords if word.arg)
            if isinstance(node, ast.Call):
                chain = attribute_chain(node)
                if len(chain) >= 3 and chain[1] == "objects" and repository_index.model_for(chain[0], file_path) \
                        and chain[-1] == "create":
                    created_models.setdefault(chain[0], node.lineno)
        for model_name, create_line in created_models.items():
            check_lines = sorted(line for line in checked_models.get(model_name, []) if line < create_line)
            check_line = check_lines[0] if check_lines else None
            if any(lock_line < line for lock_line in lock_lines for line in check_lines):
                continue   # a check after a row lock: the lock makes the second request wait and see the new row
            if check_line and create_line in changed_lines and not is_management_command_file(file_path) \
                    and not has_unique_constraint(repository_index, model_name, file_path) and not is_refused_by_the_table(model_name, file_path, asked_fields.get(model_name, ())):
                findings.add(CHECK, file_path, create_line, "NO_TRANSACTION",
                             "{0}: checks that no {1} exists (line {2}) and then creates one: two requests at once both "
                             "pass the check and create two rows.".format(qualified_name, model_name, check_line),
                             "add a UniqueConstraint and catch IntegrityError, or use get_or_create, or lock the parent "
                             "row with select_for_update()", sub_rule="check-then-create")
                reported = True
                break
        decorators = {last for decorator in function_node.decorator_list for last in attribute_chain(decorator)[-1:]}
        # a management command is run by an operator who sees its failure and runs it again (an install command
        # that get_or_creates its rows), not by a scheduler that leaves the half state behind
        runs_unattended = bool(decorators & CELERY_TASK_DECORATORS) and not ONE_OFF_DATA_PATH_PATTERN.search(file_path)
        if reported or uses_lock or has_atomic(function_node) or not runs_unattended:
            continue
        created_names, created_flags = {}, {}
        for node in own_nodes(function_node):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and called_name(node.value) in (
                    "create", "get_or_create", "update_or_create") and "objects" in attribute_chain(node.value):
                for target in node.targets:
                    names = target.elts if isinstance(target, ast.Tuple) else [target]
                    created_names.update({name.id: node.lineno for name in names[:1] if isinstance(name, ast.Name)})
                    if len(names) == 2 and all(isinstance(name, ast.Name) for name in names):
                        created_flags[names[0].id] = names[1].id
        for node in own_nodes(function_node):
            if not (isinstance(node, ast.Call) and called_name(node) in ("update", "save", "create", "bulk_create")
                    and node.lineno in changed_lines):
                continue
            used = [name for name, line in created_names.items() if line < node.lineno and any(
                isinstance(item, ast.Name) and item.id == name for item in ast.walk(node))
                and not is_in_existing_row_branch(function_node, node, created_flags.get(name))]
            if used:
                findings.add(CHECK, file_path, node.lineno, "NO_TRANSACTION",
                             "{0}: this write uses {1} created at line {2}, without transaction.atomic: a failure or a "
                             "retry between the two writes leaves the first row without the second, and other code "
                             "(a periodic task, a request) meanwhile reads the first row half built.".format(
                                 qualified_name, used[0], created_names[used[0]]),
                             "wrap both writes in transaction.atomic()", sub_rule="dependent-writes")
                break


def orm_row_names(scope_node):
    """Names a scope binds to rows or querysets of the ORM: session = CheckoutSession.objects.get(...), obj =
    get_object_or_404(...). session.delete() on them is a row delete, not an HTTP call."""
    names = set()
    for node in ast.walk(scope_node):
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
            value = node.value.value if isinstance(node.value, ast.Await) else node.value
            if "objects" in attribute_chain(value) or isinstance(value, ast.Call) and \
                    called_name(value) in SINGLE_OBJECT_SOURCES:
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                names.update(item.id for target in targets for item in ast.walk(target) if isinstance(item, ast.Name))
    return names


@functools.lru_cache(maxsize=None)
def outside_functions_of(file_path):
    """Names of the module functions of a file that call an outside system themselves (one level)."""
    syntax_tree = parsed_repository_file(file_path)
    if syntax_tree is None:
        return {}
    found = {}
    for node in syntax_tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            deferred = {id(item) for call in own_nodes(node) if isinstance(call, ast.Call) and called_name(call) == "on_commit"
                        for item in ast.walk(call)}
            orm_rows = orm_row_names(node)
            kinds = [direct_outside_call(item, orm_rows) for item in own_nodes(node) if isinstance(item, ast.Call)
                     and id(item) not in deferred and not is_commit_aware_task_call(item)]
            # not in nested functions or on_commit, not a task that waits for the commit: those run after the commit
            kinds = [kind for kind in kinds if kind]
            if kinds:
                found[node.name] = kinds[0]
    return found


def outside_call(call_node, file_path, imports, own_functions, orm_rows=()):
    """The outside system a call reaches, directly or through one function of this project."""
    direct = direct_outside_call(call_node, orm_rows)
    if direct:
        return direct
    chain = attribute_chain(call_node.func)
    name = called_name(call_node)
    if len(chain) == 1 and name in own_functions:
        return own_functions[name] + " (in " + name + ")"
    if len(chain) == 1 and name in imports:   # from app.notify import send_sms
        module, imported = imports[name]
        target = module_file(module)
        kind = outside_functions_of(target).get(imported, "") if target else ""
        return kind + " (in " + name + ")" if kind and "queued task" not in kind else ""
    if len(chain) == 2 and chain[0] in imports:
        module, imported = imports[chain[0]]
        target = module_file(module + "." + imported) or module_file(module)
        kind = outside_functions_of(target).get(name, "") if target else ""
        return kind + " (in " + ".".join(chain) + ")" if kind else ""
    return ""


def after_commit_node_ids(scope_node):
    """Ids of the nodes inside nested functions of a scope that run after the commit: decorated with
    @transaction.on_commit, or passed to on_commit by name (on_commit(send), on_commit(partial(send, x)),
    on_commit(lambda: send()), on_commit(send, robust=True))."""
    found = set()
    for node in ast.walk(scope_node):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node is not scope_node and (
                any("on_commit" in attribute_chain(decorator.func if isinstance(decorator, ast.Call) else decorator)
                    for decorator in node.decorator_list) or is_passed_to_on_commit(node.name, scope_node)):
            found.update(id(item) for item in ast.walk(node))
    return found


def atomic_blocks(syntax_tree):
    """Statements run inside transaction.atomic: with-blocks and functions with the decorator."""
    for node in ast.walk(syntax_tree):
        if isinstance(node, (ast.With, ast.AsyncWith)) and any(
                is_atomic_context(item.context_expr) for item in node.items):
            yield node, node.body
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(
                is_atomic_context(decorator) for decorator in node.decorator_list):
            yield node, node.body


def check_outside_calls_in_transactions(file_path, syntax_tree, changed_lines, findings):
    """EXTERNAL_IN_TRANSACTION: an HTTP call, an e-mail or a queued task inside transaction.atomic (not on_commit):
    a rollback does not take it back, the task may run before the commit, the lock is held while the service answers;
    and select_for_update of a whole table."""
    imports = imported_from(syntax_tree)
    own_functions = outside_functions_of(file_path)
    reported = set()
    request_aliases = {target.id for node in ast.walk(syntax_tree) if isinstance(node, ast.Assign)
                       and REQUEST_OBJECT_NAMES & set(attribute_chain(node.value)) for target in node.targets
                       if isinstance(target, ast.Name)}   # session = request._request.session
    for block, body in atomic_blocks(syntax_tree):
        on_commit_calls = {id(item) for statement in body for node in ast.walk(statement)
                           if isinstance(node, ast.Call) and called_name(node) == "on_commit"
                           for item in ast.walk(node)}
        _, scope = innermost_function_at(syntax_tree, block.lineno)
        scope = block if scope is None or isinstance(block, (ast.FunctionDef, ast.AsyncFunctionDef)) else scope
        on_commit_calls |= after_commit_node_ids(scope)
        orm_rows = orm_row_names(scope)
        for statement in body:
            for node in ast.walk(statement):
                if not isinstance(node, ast.Call) or id(node) in on_commit_calls or node.lineno in reported \
                        or node.lineno not in changed_lines:
                    continue
                kind = outside_call(node, file_path, imports, own_functions, orm_rows)
                chain = attribute_chain(node.func)
                if kind == "an HTTP call" and chain[:1] and chain[0] in request_aliases:
                    kind = ""
                if kind == "a queued task":
                    kind = ""   # task.delay() itself in the block is TASK_BEFORE_COMMIT; here only a helper that queues
                if not kind and chain[:1] and re.match(r"(?i)^(cache|caches|redis|redis_client|r)$", chain[0]) and \
                        called_name(node) in CACHE_WRITE_NAMES and not (node.args and re.search(
                            r"(?i)revoke|blacklist|lock|ban|block|deny", node_source(node.args[0]))) \
                        and not (statement is body[-1] and isinstance(statement, ast.Expr) and statement.value is node):
                    # the last statement of the block: nothing after it can roll back, a failed write rolls back
                    # the database (the order chosen for a store that has no transaction)
                    reported.add(node.lineno)
                    findings.add(CHECK, file_path, node.lineno, "EXTERNAL_IN_TRANSACTION",
                                 "{}() writes the cache inside transaction.atomic: readers get the new value before "
                                 "the commit, and when the transaction rolls back the cache keeps a value the "
                                 "database never had.".format(".".join(chain)),
                                 "write the cache in transaction.on_commit, or delete the key there",
                                 sub_rule="cache-write")
                if kind and not is_commit_aware_task_call(node):
                    reported.add(node.lineno)
                    findings.add(CHECK, file_path, node.lineno, "EXTERNAL_IN_TRANSACTION",
                                 "{} inside transaction.atomic: a rollback does not take it back (the request "
                                 "is sent, the mail is gone), a queued task may run before the commit, and the "
                                 "transaction holds its locks while the service answers.".format(kind),
                                 "call it after the commit (transaction.on_commit) or before the transaction, with an "
                                 "idempotency key", sub_rule=sub_rule_of("EXTERNAL_IN_TRANSACTION", kind.split(" (")[0]))
                chain = attribute_chain(node.func)
                if called_name(node) in ("all", "iterator") and "select_for_update" in chain and not set(chain) & {
                        "filter", "get", "exclude"}:
                    reported.add(node.lineno)
                    findings.add(CHECK, file_path, node.lineno, "EXTERNAL_IN_TRANSACTION",
                                 "select_for_update of every row: the whole table is locked until the transaction "
                                 "ends, and every request that writes one of these rows waits.",
                                 "lock and process the rows in small batches, each in its own short transaction",
                                 sub_rule="lock-whole-table")


CACHE_WRITE_NAMES = {"set", "set_many", "add", "incr", "decr", "hset", "setex", "rpush", "lpush"}
FLAG_FIELD_PATTERN = re.compile(r"(?i)^(is_)?(processing|in_progress|running|locked|busy|claimed|working|syncing|importing|exporting)$")
CHAIN_WRITE_METHODS = {"create", "bulk_create", "update", "bulk_update", "get_or_create", "update_or_create", "delete"}
OBJECT_WRITE_METHODS = {"save", "delete", "asave", "adelete"}
FAILURE_STATE_PATTERN = re.compile(r"(?i)fail|error|cancel|reject|declin|expire|abort")
INTERMEDIATE_STATE_PATTERN = re.compile(r"(?i)process|pending|progress|start|sending|charging|claim|reserv|wait|queued|running")
LOAD_METHODS = {"get", "first", "last", "get_object_or_404", "latest", "earliest"}


def statement_ranges(function_node, predicate):
    """Line ranges of the with-blocks of a function whose context matches predicate (transaction.atomic)."""
    ranges = []
    for node in own_nodes(function_node):
        if isinstance(node, (ast.With, ast.AsyncWith)) and any(predicate(item.context_expr) for item in node.items):
            ranges.append((node.lineno, getattr(node, "end_lineno", node.lineno)))
    if any("atomic" in attribute_chain(decorator) for decorator in function_node.decorator_list):
        ranges.append((function_node.lineno, getattr(function_node, "end_lineno", function_node.lineno)))
    return ranges


def in_ranges(line_number, ranges):
    return any(first <= line_number <= last for first, last in ranges)


def chain_facts(file_path, syntax_tree, function_node, imports, own_functions):
    """Outside calls (HTTP and e-mail, not queued tasks and not on_commit), saves, state assignments, state
    comparisons and loaded objects of one function, each with its line."""
    deferred = {id(item) for node in own_nodes(function_node) if isinstance(node, ast.Call) and called_name(node) == "on_commit"
                for item in ast.walk(node)}
    facts = {"outside": [], "saves": [], "assigned": [], "compared": [], "loaded": {}, "locked": set()}
    for node in own_nodes(function_node):
        if isinstance(node, ast.Call) and id(node) not in deferred:
            kind = outside_call(node, file_path, imports, own_functions)
            if kind and "queued task" not in kind:
                facts["outside"].append((node.lineno, kind, ".".join(attribute_chain(node.func)), node))
            name = called_name(node)
            chain = attribute_chain(node.func)
            if name in ("save", "asave") and len(chain) == 2:
                fields = keyword_value(node, "update_fields")
                names = {literal_value(item) for item in getattr(fields, "elts", [])} if fields is not None else None
                facts["saves"].append((node.lineno, chain[0], names))
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and STATE_FIELD_PATTERN.match(target.attr):
                    facts["assigned"].append((node.lineno, target.value.id, target.attr, node_source(node.value)))
            value = node.value
            if (len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) and isinstance(value, ast.Call)
                    and called_name(value) in LOAD_METHODS and ("objects" in attribute_chain(value.func)
                                                               or called_name(value) == "get_object_or_404")):
                if "select_for_update" in attribute_chain(value.func):
                    facts["locked"].add(node.targets[0].id)   # the row is locked: nobody writes it meanwhile
                facts["loaded"].setdefault(node.targets[0].id, node.lineno)
        elif isinstance(node, ast.Compare):
            for side in [node.left] + list(node.comparators):
                if isinstance(side, ast.Attribute) and isinstance(side.value, ast.Name):
                    facts["compared"].append((node.lineno, side.value.id, side.attr))
    for key in ("outside", "saves", "assigned", "compared"):
        facts[key].sort(key=lambda item: item[0] if isinstance(item, tuple) else item)
    return facts


def flag_writes(function_node):
    """(line, flag, value) of flags like is_processing set by obj.flag = True/False or .update(flag=...)."""
    writes = []
    for node in own_nodes(function_node):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Attribute) and FLAG_FIELD_PATTERN.match(target.attr) and isinstance(
                        node.value, ast.Constant) and isinstance(node.value.value, bool):
                    writes.append((node.lineno, target.attr, node.value.value))
        elif isinstance(node, ast.Call) and called_name(node) == "update":
            for keyword in node.keywords:
                if keyword.arg and FLAG_FIELD_PATTERN.match(keyword.arg) and isinstance(keyword.value, ast.Constant) \
                        and isinstance(keyword.value.value, bool):
                    writes.append((node.lineno, keyword.arg, keyword.value.value))
    return sorted(writes)


def check_flag_reset(file_path, function_node, changed_lines, findings):
    """FLAG_NOT_RESET: a flag like is_processing set to True, work that can fail, then the flag set back to False with
    no finally or except that resets it: after one error the row stays «processing» and nobody takes it again."""
    writes = flag_writes(function_node)
    protected = []   # lines of try bodies whose finally or except sets a flag back
    for node in own_nodes(function_node):
        if isinstance(node, ast.Try) and node.body and any(
                any(value is False for _, _, value in flag_writes(ast.Module(body=[item], type_ignores=[])))
                for block in [node.finalbody] + [handler.body for handler in node.handlers] for item in block):
            protected.append((node.lineno, getattr(node, "end_lineno", node.lineno)))
    for line_number, flag, value in writes:
        if value is not True or line_number not in changed_lines:
            continue
        reset = next((item for item in writes if item[0] > line_number and item[1] == flag and item[2] is False), None)
        if reset is None or in_ranges(reset[0], protected):
            continue
        work = sorted((node for node in own_nodes(function_node) if isinstance(node, ast.Call)
                       and line_number < node.lineno < reset[0] and called_name(node) not in ("get", "filter", "select_related")),
                      key=lambda item: (item.lineno, item.col_offset))
        if work:
            findings.add(CHECK, file_path, line_number, "FLAG_NOT_RESET",
                         "{} is set to True here and back to False only at line {}: when {}() between them raises "
                         "(or the worker dies), the row stays {} for good and the code that picks rows with "
                         "{}=False never takes it again.".format(flag, reset[0], called_name(work[0]), flag, flag),
                         "reset the flag in finally (or in except before re-raising), and add a timeout: a "
                         "started_at field so a stale claim can be taken again")


def check_service_chains(file_path, syntax_tree, changed_lines, findings):
    """Steps of a chain of services in the wrong order (STATUS_BEFORE_EFFECT) and a save of an object loaded before
    a slow outside call (STALE_SAVE)."""
    imports = imported_from(syntax_tree)
    own_functions = outside_functions_of(file_path)
    for _, function_node in changed_functions(syntax_tree, changed_lines):
        facts = chain_facts(file_path, syntax_tree, function_node, imports, own_functions)
        check_flag_reset(file_path, function_node, changed_lines, findings)
        if not facts["outside"]:
            continue
        atomic = statement_ranges(function_node, lambda node: "atomic" in attribute_chain(node))
        reported = set()
        for line_number, owner, field, value in facts["assigned"]:   # A: if job.status == DONE: return; status = DONE; save; HTTP call
            guarded = any(line < line_number and name == owner and attribute == field
                          for line, name, attribute in facts["compared"])
            save = next((item for item in facts["saves"] if item[0] >= line_number and item[1] == owner
                         and (item[2] is None or field in item[2])), None)
            if not guarded or save is None or INTERMEDIATE_STATE_PATTERN.search(value) \
                    or FAILURE_STATE_PATTERN.search(value) \
                    or re.search(r"(?i)activ", value) and re.search(r"(?i)job|task|import|export|run|sync", owner):
                continue   # FAILED saved, then a mail that tells about it; job.status = "active": the job runs now
            effect = next((item for item in facts["outside"] if item[0] > save[0]
                           and not (in_ranges(save[0], atomic) and in_ranges(item[0], atomic))), None)
            handler_lines = [(handler.lineno, getattr(handler, "end_lineno", handler.lineno)) for node in own_nodes(function_node)
                             if isinstance(node, ast.Try) for handler in node.handlers]
            if effect and any(item[0] > effect[0] and item[1] == owner and item[2] == field
                              and not in_ranges(item[0], handler_lines) for item in facts["assigned"]):
                continue   # the state written before the call is replaced after it: an intermediate one
            if effect and {line_number, save[0], effect[0]} & changed_lines and line_number not in reported:
                reported.add(line_number)
                findings.add(CHECK, file_path, line_number, "STATUS_BEFORE_EFFECT",
                             "{}.{} is saved (line {}) before {} at line {} ({}): other code and a retry already see "
                             "the new state while the effect has not happened; when the call fails or the process "
                             "dies, the state stays and the guard on {}.{} skips the work for good.".format(
                                 owner, field, save[0], effect[2], effect[0], effect[1], owner, field),
                             "save the final state after the effect succeeds (an intermediate PROCESSING state with "
                             "a retry that takes it), or do the effect in transaction.on_commit",
                             sub_rule="final-state-before-call")
        for name, load_line in facts["loaded"].items():   # D: x = get(); slow call; x.save() of every field
            if name in facts["locked"]:
                continue
            slow = next((item for item in facts["outside"] if item[0] > load_line), None)
            save = next((item for item in facts["saves"] if slow and item[0] > slow[0] and item[1] == name
                         and item[2] is None), None)
            if slow and save and save[0] in changed_lines:
                findings.add(CHECK, file_path, save[0], "STALE_SAVE",
                             "{} is loaded at line {}, {} at line {} waits on an outside service, then {}.save() "
                             "writes every field: a change another request or task made meanwhile (a block, a "
                             "status, a counter) is overwritten with the old values.".format(
                                 name, load_line, slow[2], slow[0], name),
                             "save(update_fields=[...]) with only the fields this code sets, or reload the row "
                             "with select_for_update after the call", sub_rule="save-after-slow-call")


STALE_GUARD_TEXT = 100_000_000   # bytes of the files with callers that the STALE_SAVE check reads in a run, not seconds: the same on every machine
SEARCH_AS_TEXT = 200_000   # one search by git for a name takes the time of so many bytes
stale_guard_search = {"spent": 0}


def guarded_self_field(test):
    """The self.<state> field an if test reads: self.status != X, self.status not in (...), self.is_active, not
    self.is_active; None for other tests."""
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        test = test.operand
    sides = [test.left] + list(test.comparators) if isinstance(test, ast.Compare) else [test]
    for side in sides:
        if isinstance(side, ast.Attribute) and attribute_chain(side.value) == ["self"] and STATE_FIELD_PATTERN.match(side.attr):
            return side.attr
    return None


def self_state_guard(method):
    """(guard line, field) of a model method that refuses a transition by the in-memory self.<state>
    (if self.status != DONE: raise / return), then sets a self.<state> field and saves it; None when it reloads or
    locks."""
    if any(isinstance(node, ast.Attribute) and node.attr in ("select_for_update", "refresh_from_db")
           for node in own_nodes(method)):
        return None
    for node in own_nodes(method):
        if not (isinstance(node, ast.If) and node.body and isinstance(node.body[-1], (ast.Raise, ast.Return))
                and guarded_self_field(node.test)):
            continue
        assigned = sorted((item.lineno, target.attr) for item in own_nodes(method) if isinstance(item, ast.Assign)
                          and item.lineno > node.lineno for target in item.targets
                          if isinstance(target, ast.Attribute) and attribute_chain(target.value) == ["self"]
                          and STATE_FIELD_PATTERN.match(target.attr))
        for item in own_nodes(method):
            if not (isinstance(item, ast.Call) and called_name(item) in ("save", "asave")
                    and attribute_chain(item.func)[:1] == ["self"]):
                continue
            fields = keyword_value(item, "update_fields")
            names = {literal_value(element) for element in getattr(fields, "elts", [])} if fields is not None else None
            if any(line < item.lineno and (names is None or field in names) for line, field in assigned):
                return node.lineno, guarded_self_field(node.test)
    return None


def queue_stale_guards(file_path, syntax_tree, changed_lines, repository_index, deferred_checks):
    """STALE_SAVE candidates: a changed model method that checks and saves the in-memory state (self_state_guard)."""
    for class_node in syntax_tree.body:
        if not isinstance(class_node, ast.ClassDef) or not repository_index.model_for(class_node.name, file_path):
            continue
        for method in class_node.body:
            if not isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)) or method.name.startswith("_"):
                continue
            first_line, last_line = node_line_range(method)
            guard = self_state_guard(method) if changed_lines.intersection(range(first_line, last_line + 1)) else None
            if guard:
                deferred_checks.append(functools.partial(
                    report_stale_guard, file_path, class_node.name, method.name, guard))


def loaded_model(value):
    """Model name of Model.objects....get(...) or get_object_or_404(Model, ...); None for anything else."""
    if not isinstance(value, ast.Call):
        return None
    if called_name(value) == "get_object_or_404" and value.args:
        chain = attribute_chain(value.args[0])
        return chain[0] if chain else None
    chain = attribute_chain(value.func)
    return chain[0] if len(chain) >= 3 and chain[1] == "objects" else None


def caller_files(method_name):
    return [path for path in sorted({use[0] for use in call_sites(method_name)}) if not is_test_file(path)]


def slow_callers(model_name, method_name, files):
    """(file, line, object, load line, slow call text, its line) of callers in these files that load an object of model_name without
    a lock, wait on an outside service (HTTP, e-mail) and then call object.method_name() without reloading it."""
    found = []
    for caller_file in files:
        caller_tree = parsed_repository_file(caller_file)
        if caller_tree is None:
            continue
        imports = imported_from(caller_tree)
        own_functions = outside_functions_of(caller_file)
        for _, function_node, _ in iterate_functions(caller_tree):
            facts = chain_facts(caller_file, caller_tree, function_node, imports, own_functions)
            locked = locked_variables(function_node)
            loads = {}   # variable -> [(line, model)] of every assignment and loop over rows
            reloads = {}   # variable -> lines of refresh_from_db()
            for node in own_nodes(function_node):
                if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                    loads.setdefault(node.targets[0].id, []).append((node.lineno, loaded_model(node.value)))
                elif isinstance(node, (ast.For, ast.AsyncFor)) and isinstance(node.target, ast.Name):
                    rows = loaded_model(node.iter) if "select_for_update" not in attribute_chain(node.iter) else None
                    loads.setdefault(node.target.id, []).append((node.lineno, rows))   # for order in Order.objects...
                elif isinstance(node, ast.Call) and called_name(node) == "refresh_from_db":
                    reloads.setdefault(".".join(attribute_chain(node.func)[:-1]), []).append(node.lineno)
            for node in own_nodes(function_node):
                chain = attribute_chain(node.func) if isinstance(node, ast.Call) else []
                if len(chain) != 2 or chain[1] != method_name or chain[0] in locked:
                    continue
                before = sorted((load for load in loads.get(chain[0], []) if load[0] < node.lineno),
                                key=lambda load: load[0])   # own_nodes does not walk in line order
                if not before or before[-1][1] != model_name:
                    continue   # an object of another model, or of a type the check does not know
                load_line = before[-1][0]
                slow = next((item for item in facts["outside"] if load_line < item[0] < node.lineno), None)
                if slow and not any(slow[0] < line < node.lineno for line in reloads.get(chain[0], [])):
                    found.append((caller_file, node.lineno, chain[0], load_line, slow[2], slow[0]))
    return found


def report_stale_guard(file_path, model_name, method_name, guard, findings):
    left = STALE_GUARD_TEXT - stale_guard_search["spent"]
    files = caller_files(method_name) if left > 0 else []
    size = SEARCH_AS_TEXT + sum(map(os.path.getsize, files))
    if size > left:
        findings.add(CHECK, file_path, guard[0], "CHECKS_SKIPPED",
                     "the callers of {}.{} were not searched for STALE_SAVE: the files with callers of such methods hold more text than the {} MB "
                     "read for that search in a run.".format(model_name, method_name, STALE_GUARD_TEXT // 10 ** 6),
                     "read the callers yourself: does one load the object, wait on an outside call, then call it?")
        stale_guard_search["spent"] += SEARCH_AS_TEXT
        return
    stale_guard_search["spent"] += size
    callers = slow_callers(model_name, method_name, files)
    if not callers:
        return
    caller_file, call_line, name, load_line, slow_text, slow_line = callers[0]
    findings.add(CHECK, file_path, guard[0], "STALE_SAVE",
                 "{}.{} checks self.{} as it was loaded, then saves a new state; {}:{} loads {} at line {}, waits on "
                 "{} at line {} and then calls it: a change another request or task made meanwhile (a cancel, another "
                 "status) is not seen, the check passes on the old value and the save overwrites it.".format(
                     model_name, method_name, guard[1], caller_file, call_line, name, load_line, slow_text, slow_line),
                 "check and write in the database: {0}.objects.filter(pk=self.pk, {1}=<expected>)"
                 ".update(...) and refuse when it updates 0 rows, or reload the row with select_for_update "
                 "inside transaction.atomic".format(model_name, guard[1]), sub_rule="stale-guard-in-method")


@functools.lru_cache(maxsize=None)
def writing_functions_of(file_path):
    """Module functions of a file that write rows and commit them themselves (transaction.atomic inside)."""
    syntax_tree = parsed_repository_file(file_path)
    if syntax_tree is None:
        return set()
    found = set()
    for node in syntax_tree.body:
        commits = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
            any("atomic" in attribute_chain(decorator) for decorator in node.decorator_list)
            or any(isinstance(item, (ast.With, ast.AsyncWith)) and any("atomic" in attribute_chain(context.context_expr)
                                                                        for context in item.items) for item in own_nodes(node)))
        if commits and any(
                isinstance(item, ast.Call) and (called_name(item) in CHAIN_WRITE_METHODS and "objects" in attribute_chain(item.func)
                                                or called_name(item) in OBJECT_WRITE_METHODS and len(attribute_chain(item.func)) == 2)
                for item in own_nodes(node)):
            found.add(node.name)
    return found


def branch_sides(node, parents):
    """{id(if or try node): side} on the way from node up: body, orelse, a handler, so two steps of different sides
    of one if (or the try body and its handler) never run together."""
    sides = {}
    child = node
    while child in parents:
        parent = parents[child]
        if isinstance(parent, (ast.If, ast.Try)):
            for side in ("body", "orelse", "handlers", "finalbody"):
                if child in getattr(parent, side, []):
                    sides[id(parent)] = side
        if hasattr(ast, "Match") and isinstance(parent, ast.Match):
            sides[id(parent)] = id(child)
        child = parent
    return sides


def run_together(first, second, parents):
    first_sides, second_sides = branch_sides(first, parents), branch_sides(second, parents)
    return all(second_sides[key] == side for key, side in first_sides.items() if key in second_sides)


SPLIT_COMMIT_CALLER_DEPTH = 4   # levels of callers searched for the transaction.atomic that holds both steps


def check_split_commits(file_path, syntax_tree, changed_lines, findings):
    """SPLIT_COMMITS: outside transaction.atomic, a function calls a function of another module that writes rows,
    then writes more rows (itself or through another such call): when the second step fails, the first stays."""
    imports = imported_from(syntax_tree)
    for _, function_node in changed_functions(syntax_tree, changed_lines):
        atomic = statement_ranges(function_node, is_atomic_context)
        if any(first <= function_node.body[0].lineno and last >= function_node.body[-1].lineno for first, last in atomic):
            continue
        parents = build_parent_map(function_node)
        steps = []   # (line, text, is a call of another module, node)
        for node in own_nodes(function_node):
            if not isinstance(node, ast.Call) or in_ranges(node.lineno, atomic):
                continue
            chain = attribute_chain(node.func)
            name = called_name(node)
            if len(chain) in (1, 2) and chain[0] in imports:
                module, imported = imports[chain[0]]
                target = (module_file(module + "." + imported) or module_file(module)) if len(chain) == 2 else module_file(module)
                function_name = name if len(chain) == 2 else imported
                if target and target != file_path and function_name in writing_functions_of(target):
                    steps.append((node.lineno, ".".join(chain), True, node))
                    continue
            if name in CHAIN_WRITE_METHODS and "objects" in chain or name in OBJECT_WRITE_METHODS and len(chain) == 2:
                steps.append((node.lineno, ".".join(chain), False, node))
        steps.sort(key=lambda step: step[0])
        first = next((step for step in steps if step[2]), None)
        end = None   # the block of the first step returns or raises after it: steps after that never follow it
        child = first[3] if first else None
        while child is not None and child in parents and end is None:
            parent = parents[child]
            for side in ("body", "orelse", "finalbody"):
                block = getattr(parent, side, None)
                if isinstance(block, list) and child in block:
                    stops = [statement.lineno for statement in block[block.index(child) + 1:]
                             if isinstance(statement, (ast.Return, ast.Raise, ast.Continue, ast.Break))]
                    end = stops[0] if stops else None
            child = parent
        loop = first[3] if first else None   # the innermost loop of the first step: a later step must be in it
        while loop is not None and not isinstance(loop, (ast.For, ast.AsyncFor, ast.While)):
            loop = parents.get(loop)
        loop_lines = (loop.lineno, getattr(loop, "end_lineno", loop.lineno)) if loop is not None else None
        later = [step for step in steps if first and step[0] > first[0] and run_together(first[3], step[3], parents)
                 and (end is None or step[0] <= end) and (loop_lines is None or in_ranges(step[0], [loop_lines]))]
        if first and later and (first[0] in changed_lines or later[0][0] in changed_lines) \
                and not callers_hold_transaction(function_node.name, SPLIT_COMMIT_CALLER_DEPTH):
            # _import_order under import_order() of OrderImporter, under _import_orders() and import_shop() of
            # ShopImporter, under the @transaction.atomic import_shop(): an importer's chain of steps
            findings.add(CHECK, file_path, first[0], "SPLIT_COMMITS",
                         "{}() writes its rows and commits them by itself, then {} at line {} writes more outside a "
                         "common transaction: when the second step fails (IntegrityError, an error, the process dies) "
                         "the first one stays (the first rows saved, the rest missing).".format(first[1], later[0][1], later[0][0]),
                         "wrap both steps in one transaction.atomic (the called function's atomic becomes a savepoint), "
                         "or undo the first step in except", sub_rule="self-committing-call")
