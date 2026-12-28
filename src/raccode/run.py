"""Which checks run on which file, the files of a big review in worker processes."""
import collections
import contextlib
import functools
import gc
import os
import queue
import sys
import threading
import time
import traceback

from raccode.core import (
    CHECK, ENDPOINT_TEST_CODES, FindingList, GitFailed, LINTERS, MIGRATION_FILE_PATTERN, TEMPLATE_FILE_PATTERN, codes_not_run, find_silent_codes, hidden_forms, is_needed,
    is_python_code_file, is_script_code_file, is_test_file, is_whole_project, list_repository_code_files, needed_codes, read_base_version,
    read_rules_catalog, read_text, remembered_git_answers, run_git, silent_codes, superseded_by_codes,
)
from raccode.processes import KILLED, Pool, Worker, answered, exit_with_parent, is_in_time, start_thread, stop_all
from raccode.source import files_without_room
from raccode.syntax import parse_python, why_unparsed
from raccode.index import RepositoryIndex, index_python_source, parsed_repository_file
from raccode.facts import expect_name_uses
from raccode.model.index import share_of_trees
from raccode.shared import (
    ModelTooBig, forget_half_learned, forget_model, keep_branch, let_old_trees_go, let_trees_go, memory_was_short, project_model,
)
from raccode.logic import conditions as _conditions  # noqa: F401
from raccode.logic.api import check_logic
from raccode.rules.django import DjangoVisitor, check_python_aggregates
from raccode.rules.drf import check_drf, check_nested_serializer_queries, tell_each_view_once
from raccode.rules.access import (
    check_logged_payload, check_object_access, check_open_links, check_secret_literals, check_setattr_from_request,
    check_unscoped_lookups, check_writable_owner,
)
from raccode.rules.transactions import (
    check_outside_calls_in_transactions, check_races, check_service_chains, check_split_commits,
    check_sqlalchemy_check_then_add, check_unprotected_writes, queue_stale_guards, report_stale_guard, stale_guard_search,
)
from raccode.rules.tasks import (
    check_display_labels_sent, check_event_handlers, check_idempotent_handlers, check_redis_keys_in_bulk,
    check_task_payloads, queue_task_contracts, report_reordered_parameters,
)
from raccode.rules.concurrency import check_async_code, check_shared_state, check_thread_lifecycle
from raccode.rules.contracts import (
    check_empty_validators, check_partial_saves, queue_changed_return, queue_option_never_passed, queue_state_not_saved,
    report_changed_return, report_keyword_option_never_passed, report_option_never_passed, report_state_not_saved,
)
from raccode.rules.admin_list import check_admin_list
from raccode.rules.broken_contracts import check_broken_contracts, check_formset_template
from raccode.rules.empty_tests import check_empty_tests
from raccode.rules.idle_tests import PARTS_OF_IDLE_TESTS, check_idle_tests
from raccode.rules.stand_ins import check_stand_ins
from raccode.rules.emptied_file import check_emptied_files
from raccode.rules.framework_ignores import check_framework_ignores
from raccode.rules.repeated_default import check_repeated_default
from raccode.rules.log_fields import check_log_fields
from raccode.rules.unchecked_choices import check_unchecked_choices
from raccode.rules.unread_settings import check_unread_settings
from raccode.rules.api_list import check_api_list
from raccode.rules.dotted_paths import check_dotted_paths
from raccode.rules.early_tasks import check_early_tasks
from raccode.rules.lost_work import check_failed_writes, check_lost_work, check_unique_forms, check_unread_validity
from raccode.rules.repeated_work import check_gathered_errors, check_pool_errors, check_repeated_by_retry
from raccode.rules.open_api import check_open_api
from raccode.rules.open_calls import check_open_calls, check_retry_without_pause
from raccode.rules.races import check_race_shapes
from raccode.rules.second_rows import check_second_row_of_question
from raccode.rules.session_races import check_session_balance
from raccode.rules.stale_rows import check_stale_rows
from raccode.rules.argument_lost import check_lost_arguments
from raccode.rules.lost_imports import check_lost_imports
from raccode.rules.lost_names import check_lost_names
from raccode.rules.names import check_route_names, check_unknown_names, learn_names
from raccode.rules.errors import (
    check_context_managers, check_decorator_order, check_error_handling, check_network_timeouts,
    check_unbounded_retries, queue_error_results, report_ignored_error_result,
)
from raccode.rules.constant_tests import check_constant_tests
from raccode.rules.constants import (
    PARTS_OF_CONSTANTS, check_python_constants, check_repeated_constants, check_script_constants,
    find_repeated_constants, learn_constants, report_repeated_constants,
)
from raccode.rules.copies import (
    check_python_copies, check_same_answers, check_script_exports, find_python_copies, report_python_copies,
)
from raccode.rules.leftovers import PARTS_OF_LEFTOVERS, check_leftover_code
from raccode.rules.namesake import PARTS_OF_UNUSED
from raccode.rules.script_constants import check_script_places
from raccode.rules.script_dead import check_dead_scripts
from raccode.rules.script_tables import check_same_tables
from raccode.rules.script_members import check_script_members
from raccode.rules.script_short import check_short_copies
from raccode.rules.script_types import check_same_types
from raccode.rules.script_unused import check_offers_nobody_takes
from raccode.rules.unused import PROTOCOL_METHOD_CLASSES, check_new_python_definitions, check_unused_new_code
from raccode.rules.utc_day import check_utc_day
from raccode.rules.tests import (
    check_denial_tests, check_query_count_tests, check_test_copies, check_test_file, repository_has_python_tests,
)
from raccode.rules.migrations import check_migration_file
from raccode.rules.frontend import check_script_patterns, check_template_file
from raccode.rules.template_rows import check_template_rows
from raccode.rules.linters import (
    check_project_rules, check_python_with_ruff, check_python_with_wemake, check_standard_scripts, check_with_eslint,
)

from raccode.files.kinds import is_configuration_file
from raccode.files.review import FILE_RULE_CODES, check_project_files
from raccode.sides.variables import PARTS_OF_ENVIRONMENT, check_environment



def check_django(file_path, syntax_tree, changed_lines, repository_index, findings):
    DjangoVisitor(file_path, changed_lines, repository_index, findings).visit(syntax_tree)


# The codes each check may report: --only runs only the checks of the codes it names. A check that notes something
# for a later one names the codes of that one too (UNUSED_NEW_CODE of the new definitions).
CODES_OF_CHECK = {
    check_project_rules: {"PROJECT_RULE"},
    check_python_constants: {"DUPLICATE_CONSTANT"},
    check_repeated_constants: {"DUPLICATE_CONSTANT", "UNNAMED_VALUE", "USE_EXISTING_CONSTANT"},
    check_same_answers: {"SIMILAR_FUNCTION", "SIMILAR_QUERY"},
    check_python_copies: {"DUPLICATE_BLOCK", "DUPLICATE_CLASS", "DUPLICATE_FUNCTION"},
    check_new_python_definitions: {"WRAPPER_CLASS", "WRAPPER_FUNCTION", "UNUSED_NEW_CODE"},
    check_drf: {"DRF_N_PLUS_ONE", "QUERYSET_NOT_FILTERED", "UNPAGINATED_LIST"},
    check_nested_serializer_queries: {"DRF_N_PLUS_ONE"},
    check_django: {
        "AGGREGATE_IN_PYTHON", "ALLOW_ANY", "ALL_FIELDS", "COUNT_FOR_EXISTS", "CSRF_EXEMPT", "DEBUG_ON", "HTTP_IN_LOOP",
        "HTTP_WITHOUT_TIMEOUT", "LEN_OF_QUERYSET", "MASS_ASSIGNMENT", "N_PLUS_ONE", "QUERY_IN_LOOP", "QUERY_IN_PROPERTY",
        "SAVE_IN_LOOP", "SERIALIZER_QUERY", "TASK_BEFORE_COMMIT", "UNINDEXED_FILTER"},
    check_admin_list: {"N_PLUS_ONE", "SERIALIZER_QUERY"},
    check_api_list: {"N_PLUS_ONE"},
    check_object_access: {"OBJECT_NOT_FILTERED"},
    check_unscoped_lookups: {"OBJECT_NOT_FILTERED"},
    check_open_links: {"OBJECT_NOT_FILTERED"},
    check_writable_owner: {"WRITABLE_OWNER"},
    check_unknown_names: {"UNKNOWN_MEMBER", "CHECKS_SKIPPED"},
    check_log_fields: {"UNKNOWN_MEMBER"},
    check_framework_ignores: {"FRAMEWORK_IGNORES"},
    check_unchecked_choices: {"FRAMEWORK_IGNORES"},
    check_repeated_default: {"ALREADY_CHECKED"},
    check_empty_tests: {"TEST_PROVES_NOTHING"},
    check_idle_tests: {"TEST_PROVES_NOTHING"},
    check_constant_tests: {"TEST_PROVES_NOTHING"},
    check_stand_ins: {"TEST_PROVES_NOTHING"},
    check_broken_contracts: {"CONTRACT_BROKEN"},
    check_formset_template: {"CONTRACT_BROKEN"},
    check_unread_settings: {"ENV_VARIABLE"},
    check_route_names: {"ROUTE_MISMATCH", "CHECKS_SKIPPED"},
    check_setattr_from_request: {"MASS_ASSIGNMENT"},
    check_unprotected_writes: {"NO_TRANSACTION"},
    check_races: {"NO_TRANSACTION"},
    check_race_shapes: {"NO_TRANSACTION"},
    check_session_balance: {"NO_TRANSACTION"},
    check_stale_rows: {"STALE_SAVE"},
    check_open_calls: {"EXTERNAL_IN_TRANSACTION"},
    check_lost_work: {"STATE_NOT_SAVED"},
    check_failed_writes: {"SWALLOWED_ERROR"},
    check_unread_validity: {"SWALLOWED_ERROR"},
    check_repeated_by_retry: {"NON_IDEMPOTENT_HANDLER"},
    check_gathered_errors: {"SWALLOWED_ERROR"},
    check_emptied_files: {"SWALLOWED_ERROR"},
    check_pool_errors: {"THREAD_LIFECYCLE"},
    check_second_row_of_question: {"NO_TRANSACTION"},
    check_unique_forms: {"VALIDATOR_CHECKS_NOTHING"},
    check_retry_without_pause: {"UNBOUNDED_RETRY"},
    check_early_tasks: {"TASK_BEFORE_COMMIT"},
    check_sqlalchemy_check_then_add: {"NO_TRANSACTION"},
    check_python_aggregates: {"AGGREGATE_IN_PYTHON"},
    check_empty_validators: {"VALIDATOR_CHECKS_NOTHING"},
    check_error_handling: {"ERROR_LOST_CAUSE", "EXCEPT_ORDER", "SWALLOWED_ERROR"},
    check_unbounded_retries: {"UNBOUNDED_RETRY"},
    check_outside_calls_in_transactions: {"EXTERNAL_IN_TRANSACTION"},
    check_service_chains: {"FLAG_NOT_RESET", "STALE_SAVE", "STATUS_BEFORE_EFFECT"},
    check_idempotent_handlers: {"NON_IDEMPOTENT_HANDLER"},
    check_task_payloads: {"TASK_CONTRACT"},
    check_display_labels_sent: {"TASK_CONTRACT"},
    check_redis_keys_in_bulk: {"TASK_CONTRACT"},
    check_event_handlers: {"COUNTER_RACE", "EVENT_ORDER"},
    check_split_commits: {"SPLIT_COMMITS"},
    check_decorator_order: {"DECORATOR_ORDER"},
    check_context_managers: {"CONTEXT_MANAGER"},
    check_async_code: {"ASYNC_MISUSE", "BLOCKING_IN_ASYNC"},
    check_shared_state: {"SHARED_STATE_WITHOUT_LOCK"},
    check_thread_lifecycle: {"THREAD_LIFECYCLE"},
    check_network_timeouts: {"HTTP_WITHOUT_TIMEOUT"},
    check_logged_payload: {"LOG_REQUEST_DATA"},
    check_secret_literals: {"SECRET_LITERAL"},
    check_partial_saves: {"STATE_NOT_SAVED"},
    queue_state_not_saved: {"STATE_NOT_SAVED"},
    queue_option_never_passed: {"OPTION_NEVER_PASSED"},
    queue_changed_return: {"CHANGED_RETURN"},
    queue_task_contracts: {"TASK_CONTRACT"},
    queue_error_results: {"ERROR_LOST_CAUSE"},
    queue_stale_guards: {"STALE_SAVE", "CHECKS_SKIPPED"},
    check_logic: {"DEAD_CHECK", "CHECKS_SKIPPED"},
    check_test_file: {"ASSERT_SWALLOWED", "MOCK_RECURSION", "TEST_SKIPPED"},
    check_migration_file: {"MIGRATION_INCOMPATIBLE", "MIGRATION_NOT_NULL", "MIGRATION_NO_REVERSE"},
    check_template_file: {"NO_CSRF_TOKEN", "XSS"},
    check_template_rows: {"N_PLUS_ONE"},
    check_script_patterns: {"TOKEN_IN_STORAGE", "XSS"},
    check_script_constants: {"USE_EXISTING_CONSTANT"},
    check_script_places: {"USE_EXISTING_CONSTANT"},
    check_same_tables: {"DUPLICATE_CONSTANT"},
    check_script_exports: {"UNUSED_NEW_CODE"},
    check_offers_nobody_takes: {"OPTION_NEVER_PASSED"},
    check_same_types: {"DUPLICATE_FUNCTION"},
    check_short_copies: {"DUPLICATE_FUNCTION"},
    check_unused_new_code: {"UNUSED_NEW_CODE"},
    check_dead_scripts: {"UNUSED_NEW_CODE"},
    check_script_members: {"UNUSED_NEW_CODE"},
    check_leftover_code: {"ALREADY_CHECKED", "ALREADY_HANDLED", "LEFT_BEHIND", "RESULT_NOT_READ", "OPTION_NEVER_PASSED", "UNUSED_NEW_CODE",
                          "WRAPPER_FUNCTION"},
    check_test_copies: {"DUPLICATE_TEST"},
    check_denial_tests: {"NO_DENIAL_TEST"},
    check_query_count_tests: {"NO_QUERY_COUNT_TEST"},
    check_project_files: FILE_RULE_CODES,
    check_environment: {"ENV_VARIABLE"},
    check_lost_arguments: {"ARGUMENT_LOST"},
    check_lost_names: {"UNKNOWN_MEMBER"},
    check_lost_imports: {"UNKNOWN_MEMBER"},
    check_dotted_paths: {"UNKNOWN_MEMBER"},
    check_open_api: {"ALLOW_ANY"},
    check_utc_day: {"UTC_DAY"},
}
SCRIPT_STANDARD_CODE_STARTS = ("PS_", "SH_", "ANSIBLE_")   # the codes of check_standard_scripts
LINTER_NAMES = ("ruff", "wemake", "eslint")   # --only ruff: every rule of the project ruff
asked_codes = set()    # the codes --only names; empty: every check runs


def ask_for_codes(codes):
    """--only: run the checks of these codes only and report nothing else. Returns the names that are no code."""
    asked_codes.clear()
    needed_codes.clear()
    asked_codes.update(codes)
    if "ENDPOINT_TESTS" in asked_codes:   # the report line of these codes
        asked_codes.update(ENDPOINT_TEST_CODES)
    if "CHECKS_SKIPPED" not in asked_codes:   # any check may be the one that could not read a file: all of them run
        needed_codes.update(asked_codes, *(stronger_codes for code, stronger_codes in superseded_by_codes().items()
                                           if not asked_codes.isdisjoint({code, code.split(" ")[0]})))   # ruff S105: ruff
    return sorted(asked_codes - set(read_rules_catalog()) - set(LINTER_NAMES))


@contextlib.contextmanager
def only_checks_of(codes):
    """Within it only the checks run that can report one of these codes ("ruff": every rule of the project ruff)."""
    needed_before = set(needed_codes)
    needed_codes.update(codes)
    try:
        yield
    finally:
        needed_codes.clear()
        needed_codes.update(needed_before)


def is_silent(check):
    """Every finding of the check would be hidden at the end: its codes are off by default (core.find_silent_codes)."""
    codes = CODES_OF_CHECK.get(check, set()) - {"CHECKS_SKIPPED"}
    return bool(codes) and codes <= silent_codes


def silence_codes(codes, has_code=True, hidden=None, has_tests=True):
    """codes: core.find_silent_codes() of this run, hidden: the same as if --only named nothing; None: they are equal.
    has_code: the run has files the silent checks would read; has_tests: it has Python tests."""
    silent_codes.clear()
    silent_codes.update(codes)
    hidden_forms.clear()
    hidden_forms.update(codes if hidden is None else hidden)
    looked_for = {code for check, own_codes in CODES_OF_CHECK.items() if not is_silent(check) for code in own_codes}
    codes_not_run.clear()
    if has_code and not asked_codes:
        codes_not_run.update(name for name, rule_ids in {**PARTS_OF_CONSTANTS, **PARTS_OF_ENVIRONMENT, **PARTS_OF_LEFTOVERS, **PARTS_OF_UNUSED}.items() if silent_codes.issuperset(rule_ids))
        codes_not_run.update(code for check, own_codes in CODES_OF_CHECK.items() if is_silent(check) for code in own_codes - looked_for - {"CHECKS_SKIPPED"})
    if has_tests and not asked_codes and not is_silent(check_idle_tests):
        codes_not_run.update(name for name, rule_ids in PARTS_OF_IDLE_TESTS.items() if silent_codes.issuperset(rule_ids))


def is_wanted(check):
    return (not needed_codes or not needed_codes.isdisjoint(CODES_OF_CHECK.get(check, needed_codes))) and not is_silent(check)


def run_check(check, *arguments, crash_to=None):
    """The check, unless --only names none of its codes or all of them are silent. A check without a line in CODES_OF_CHECK always runs.
    crash_to: the findings that name a crash, for a check that gets no FindingList itself (it queues)."""
    if is_wanted(check):
        run_isolated(check, arguments, {}, crash_to)


def run_isolated(check, arguments, keywords, crash_to=None):
    """A crash of one check must not take the report of the others away: it is said in the report, the traceback goes
    to stderr."""
    values = [*arguments, *keywords.values(), *getattr(check, "args", ())]
    is_short = is_new = False
    try:
        check(*arguments, **keywords)
    except MemoryError as error:   # what the check held goes when this block ends
        is_short, is_new = True, not isinstance(error, ModelTooBig)
    except Exception as error:
        findings = crash_to if crash_to is not None else \
            next((value for value in values if isinstance(value, FindingList)), None)
        if findings is None:
            raise
        name = getattr(getattr(check, "func", check), "__name__", "check")
        file_path = next((value for value in values if isinstance(value, str) and os.path.isfile(value)), ".")
        is_deep = isinstance(error, RecursionError) or isinstance(error.__cause__, RecursionError)
        reason = "an expression is nested too deep to walk" if isinstance(error, RecursionError) else str(error)[:200] if is_deep \
            else "it crashed ({}: {})".format(type(error).__name__, str(error)[:200])
        findings.add(CHECK, file_path, 1, "CHECKS_SKIPPED",
                     "the check {} did not finish on this file: {}.".format(name, reason),
                     "review this file by reading it; report the crash to the authors of the checks")
        if not is_deep:
            traceback.print_exc()
    if is_short:
        tell_short_memory(check, next((value for value in values if isinstance(value, str) and os.path.isfile(value)), "."), is_new)


unchecked_for_memory = {}   # file -> the codes no check looked for in it: the memory was not enough


def tell_short_memory(check, file_path, is_new=True, codes=()):
    if is_new:
        memory_was_short(parallel_review.get("index"))
    codes = codes or CODES_OF_CHECK.get(getattr(check, "func", check), set()) - {"CHECKS_SKIPPED"}
    unchecked_for_memory.setdefault(file_path, set()).update(codes or {getattr(getattr(check, "func", check), "__name__", "a check")})


def add_unchecked(told):
    """What another process had no memory for"""
    for path, codes in told.items():
        unchecked_for_memory.setdefault(path, set()).update(codes)


def uses_django():
    return project_model().django.used


def told_unchecked():
    """What this process had no memory for"""
    return {path: unchecked_for_memory.get(path, set()) | ({"what other files use of it"} if path in files_without_room else set())
            for path in {*unchecked_for_memory, *files_without_room}}


def in_memory(work, *arguments):
    """What saves time and nothing more: None when there is not enough memory for it, the checks go on without it."""
    try:
        return work(*arguments)
    except MemoryError as error:
        is_new = not isinstance(error, ModelTooBig)
    if is_new:
        memory_was_short(parallel_review.get("index"))
    return None


def asks_for(*code_starts):
    """--only is not used, or a code it needs starts so ("ruff " also for --only ruff)."""
    return not needed_codes or any((code + " ").startswith(code_starts) for code in needed_codes)


def asks_for_a_linter():
    """--only names a linter or a rule of one: its findings are listed, in a review of the whole project too."""
    return any(code.split(" ")[0] in LINTERS for code in asked_codes)


def keep_asked_codes(findings):
    """--only: the findings of its codes, and the files a check it asked for could not read (CHECKS_SKIPPED)."""
    if asked_codes:
        findings.findings = [finding for finding in findings.findings
                             if not {finding[3], finding[3].split(" ")[0]}.isdisjoint(asked_codes | {"CHECKS_SKIPPED"})]


def deferred_check_name(deferred_check):
    """The name the check greps first (name_uses), or None for a check this does not know."""
    check_function = getattr(deferred_check, "func", None)
    if check_function is report_keyword_option_never_passed:
        return deferred_check.args[1]
    if check_function in (report_option_never_passed, report_state_not_saved, report_changed_return,
                          report_reordered_parameters, report_ignored_error_result):
        return deferred_check.args[1].name
    return None


def run_deferred_checks(deferred_checks, findings, findings_of=None):
    """Checks that read the callers of a function (git grep): only in the review, not after each edit. One grep finds
    the names of many checks (expect_name_uses). The checks run in their order.
    findings_of: index of a check -> the list its findings go to (a worker keeps them apart, check_files_part)."""
    expect_name_uses(name for name in map(deferred_check_name, deferred_checks) if name)
    for index, deferred_check in enumerate(deferred_checks):
        told = findings if findings_of is None else findings_of(index)
        _nothing, is_whole = is_in_time(SECONDS_FOR_A_FILE, run_isolated, deferred_check, (), {"findings": told})
        if not is_whole:
            forget_half_learned()
            file_path = next((value for value in getattr(deferred_check, "args", ()) if isinstance(value, str) and os.path.isfile(value)), ".")
            tell_too_long(told, file_path, "the check {} of this file".format(getattr(getattr(deferred_check, "func", deferred_check), "__name__", "")).replace("  ", " "))


def check_python_file(file_path, changed_lines, base_commit, repository_index, findings, unused_candidates,
                      deferred_checks):
    syntax_tree = parsed_repository_file(file_path)
    if syntax_tree is None:
        return   # the project linter reports syntax errors
    base_text = read_base_version(base_commit, file_path)
    base_syntax_tree = parse_python(base_text) if base_text else None
    base_entry = index_python_source(base_text, file_path, base_syntax_tree) if base_syntax_tree is not None else None
    if repository_index is not None:
        repository_index.current_file = file_path   # model names of this file resolve by its imports (model_for)
    try:
        check_python_checks(file_path, syntax_tree, base_syntax_tree, base_entry, changed_lines, repository_index,
                            findings, unused_candidates, deferred_checks)
    finally:
        if repository_index is not None:
            repository_index.current_file = None


def check_python_checks(file_path, syntax_tree, base_syntax_tree, base_entry, changed_lines, repository_index,
                        findings, unused_candidates, deferred_checks):
    run_check(check_python_constants, file_path, syntax_tree, changed_lines, repository_index, findings)
    run_check(check_same_answers, file_path, base_entry, changed_lines, repository_index, findings)
    run_check(check_new_python_definitions, file_path, syntax_tree, base_syntax_tree, changed_lines, repository_index,
              findings, unused_candidates)
    run_check(check_drf, file_path, changed_lines, repository_index, findings)
    run_check(check_nested_serializer_queries, file_path, syntax_tree, changed_lines, repository_index, findings)
    run_check(check_early_tasks, file_path, changed_lines, findings)   # its forms name the row, check_django only the transaction
    run_check(check_django, file_path, syntax_tree, changed_lines, repository_index, findings)
    run_check(check_admin_list, file_path, changed_lines, findings)
    if "N_PLUS_ONE/api-list" not in silent_codes:   # it follows the rows of every list of the file: not for findings nobody sees
        run_check(check_api_list, file_path, changed_lines, repository_index, findings)
    check_python_logic(file_path, syntax_tree, base_syntax_tree, changed_lines, repository_index, findings,
                       deferred_checks)


def check_python_logic(file_path, syntax_tree, base_syntax_tree, changed_lines, repository_index, findings,
                       deferred_checks):
    """Access to objects, secrets, logs, writes of rows and functions the branch changed."""
    run_check(check_object_access, file_path, syntax_tree, changed_lines, repository_index, findings)
    run_check(check_unscoped_lookups, file_path, syntax_tree, changed_lines, repository_index, findings)
    run_check(check_open_links, file_path, syntax_tree, changed_lines, repository_index, findings)
    run_check(check_writable_owner, file_path, syntax_tree, changed_lines, repository_index, findings)
    run_check(check_setattr_from_request, file_path, syntax_tree, changed_lines, repository_index, findings)
    run_check(check_unprotected_writes, file_path, syntax_tree, changed_lines, findings)
    run_check(check_log_fields, file_path, changed_lines, findings)
    run_check(check_framework_ignores, file_path, changed_lines, findings)
    run_check(check_unchecked_choices, file_path, changed_lines, findings)
    run_check(check_repeated_default, file_path, changed_lines, findings)
    run_check(check_broken_contracts, file_path, changed_lines, findings)
    run_check(check_unread_settings, file_path, changed_lines, findings)
    # before check_races: of two forms on a line the first one is shown, and these say what the second request does
    run_check(check_race_shapes, file_path, changed_lines, findings)
    run_check(check_session_balance, file_path, changed_lines, findings)
    run_check(check_stale_rows, file_path, changed_lines, findings)   # it names the other writer, check_service_chains only the call
    run_check(check_races, file_path, syntax_tree, changed_lines, repository_index, findings)
    run_check(check_second_row_of_question, file_path, changed_lines, findings)
    run_check(check_sqlalchemy_check_then_add, file_path, syntax_tree, changed_lines, repository_index, findings)
    run_check(check_python_aggregates, file_path, syntax_tree, changed_lines, repository_index, findings)
    run_check(check_unknown_names, file_path, changed_lines, findings)
    run_check(check_route_names, file_path, changed_lines, findings)
    run_check(check_unique_forms, file_path, changed_lines, findings)
    run_check(check_lost_work, file_path, changed_lines, findings)
    run_check(check_empty_validators, file_path, syntax_tree, changed_lines, findings, repository_index)
    if not is_test_file(file_path):
        run_check(check_unread_validity, file_path, changed_lines, findings)
        run_check(check_emptied_files, file_path, changed_lines, findings)   # it names what is lost, check_error_handling only the except
        run_check(check_failed_writes, file_path, changed_lines, findings)   # it names the write, the next one only the except
        run_check(check_error_handling, file_path, syntax_tree, changed_lines, findings)
        run_check(check_retry_without_pause, file_path, changed_lines, findings)   # it proves the endless loop, the next one only sees no limit
        run_check(check_unbounded_retries, file_path, syntax_tree, changed_lines, findings)
        run_check(check_open_calls, file_path, changed_lines, findings)   # it names the write or the lock, the next one only the call
        run_check(check_outside_calls_in_transactions, file_path, syntax_tree, changed_lines, findings)
        run_check(check_service_chains, file_path, syntax_tree, changed_lines, findings)
        run_check(check_repeated_by_retry, file_path, changed_lines, findings)
        run_check(check_idempotent_handlers, file_path, syntax_tree, changed_lines, findings)
        run_check(check_task_payloads, file_path, syntax_tree, changed_lines, findings)
        run_check(check_display_labels_sent, file_path, syntax_tree, changed_lines, findings)
        run_check(check_redis_keys_in_bulk, file_path, syntax_tree, changed_lines, findings)
        run_check(check_event_handlers, file_path, syntax_tree, changed_lines, findings)
        run_check(check_split_commits, file_path, syntax_tree, changed_lines, findings)
        run_check(check_decorator_order, file_path, syntax_tree, changed_lines, findings)
        run_check(check_context_managers, file_path, syntax_tree, changed_lines, findings)
        run_check(check_async_code, file_path, syntax_tree, changed_lines, findings)
        run_check(check_shared_state, file_path, syntax_tree, changed_lines, findings)
        run_check(check_gathered_errors, file_path, changed_lines, findings)
        run_check(check_pool_errors, file_path, changed_lines, findings)   # it knows the function of another file, the next one does not
        run_check(check_thread_lifecycle, file_path, syntax_tree, changed_lines, findings)
        run_check(queue_error_results, file_path, syntax_tree, changed_lines, deferred_checks, crash_to=findings)
        run_check(check_network_timeouts, file_path, syntax_tree, changed_lines, findings)
        run_check(check_logged_payload, file_path, syntax_tree, changed_lines, findings)
        run_check(check_secret_literals, file_path, syntax_tree, changed_lines, findings)
        run_check(check_logic, file_path, syntax_tree, changed_lines, findings)
    run_check(queue_state_not_saved, file_path, syntax_tree, changed_lines, repository_index, deferred_checks, findings)
    run_check(check_partial_saves, file_path, syntax_tree, changed_lines, repository_index, findings)
    run_check(queue_option_never_passed, file_path, syntax_tree, base_syntax_tree, changed_lines, deferred_checks,
              crash_to=findings)
    run_check(queue_changed_return, file_path, syntax_tree, base_syntax_tree, changed_lines, deferred_checks,
              crash_to=findings)
    run_check(queue_task_contracts, file_path, syntax_tree, base_syntax_tree, changed_lines, deferred_checks,
              crash_to=findings)
    if not is_test_file(file_path):
        run_check(queue_stale_guards, file_path, syntax_tree, changed_lines, repository_index, deferred_checks,
                  crash_to=findings)


def check_in_time(file_path, changed_lines, base_commit, repository_index, findings, unused_candidates, deferred_checks):
    """check_one_file; one that does not end is stopped and named."""
    try:
        checked, is_whole = is_in_time(SECONDS_FOR_A_FILE, check_one_file, file_path, changed_lines, base_commit, repository_index, findings,
                                       unused_candidates, deferred_checks)
    except MemoryError:
        checked, is_whole = None, True
    if checked is None and is_whole:
        tell_short_memory(check_one_file, file_path, codes={"a part of the checks"})
    if not is_whole:
        forget_half_learned(repository_index)
        tell_too_long(findings, file_path, "the checks of this file")
    return bool(checked)


def tell_too_long(findings, file_path, what):
    findings.add(CHECK, file_path, 1, "CHECKS_SKIPPED", "{} took more than {} seconds and were stopped: not all of it is checked.".format(what, SECONDS_FOR_A_FILE),
                 "review this file by reading it; report it to the authors of the checks")


def check_one_file(file_path, changed_lines, base_commit, repository_index, findings, unused_candidates,
                   deferred_checks):
    """Own checks of one changed file; False when the file is of a kind that is not checked."""
    run_check(check_project_rules, file_path, changed_lines, findings)   # any kind of file: the rules name their own files
    if is_python_code_file(file_path):
        check_python_file(file_path, changed_lines, base_commit, repository_index, findings, unused_candidates,
                          deferred_checks)
        let_old_trees_go(repository_index)
        if is_test_file(file_path):   # the tests.py module of a Django app is also checked as code
            run_check(check_test_file, file_path, changed_lines, findings, base_commit)
            run_check(check_empty_tests, file_path, changed_lines, findings)
            run_check(check_idle_tests, file_path, changed_lines, findings)
            run_check(check_constant_tests, file_path, changed_lines, findings, base_commit)
            run_check(check_stand_ins, file_path, changed_lines, findings)
    elif MIGRATION_FILE_PATTERN.search(file_path):
        run_check(check_migration_file, file_path, changed_lines, findings, base_commit)
    elif TEMPLATE_FILE_PATTERN.search(file_path):
        run_check(check_template_file, file_path, changed_lines, findings)
        run_check(check_template_rows, file_path, changed_lines, repository_index, findings)
        run_check(check_formset_template, file_path, changed_lines, findings)
        run_check(check_route_names, file_path, changed_lines, findings, read_text(file_path))
    elif is_script_code_file(file_path):
        source_text = read_text(file_path)
        run_check(check_script_patterns, file_path, source_text, changed_lines, findings)
        run_check(check_script_places, file_path, source_text, changed_lines, repository_index, findings)
        run_check(check_script_constants, file_path, source_text, changed_lines, repository_index, findings)   # after the places: one finding on a line
        run_check(check_same_tables, file_path, source_text, changed_lines, findings)
        run_check(check_script_exports, file_path, source_text, read_base_version(base_commit, file_path),
                  changed_lines, repository_index, unused_candidates, crash_to=findings)
        run_check(check_offers_nobody_takes, file_path, changed_lines, findings)
        run_check(check_same_types, file_path, source_text, functools.partial(read_base_version, base_commit), changed_lines, findings)
        if is_test_file(file_path):   # .cy.ts and .test.mjs are also checked as code
            run_check(check_test_file, file_path, changed_lines, findings, base_commit)
    elif is_test_file(file_path):
        run_check(check_test_file, file_path, changed_lines, findings, base_commit)
        run_check(check_empty_tests, file_path, changed_lines, findings)
        run_check(check_idle_tests, file_path, changed_lines, findings)
        run_check(check_constant_tests, file_path, changed_lines, findings, base_commit)
        run_check(check_stand_ins, file_path, changed_lines, findings)
    else:
        return False
    return True


PARALLEL_MIN_FILES = 8    # fewer files with checks of their own: one of them decides how long the others wait
# Processor seconds this process checks files alone, and seconds of work that must be left in the files for workers. What the first files make it learn of the
# project (the models, the texts, the answers of git) forked workers share; without fork each of them learns it anew, so more work must be left
SECONDS_ALONE, SECONDS_LEFT, SECONDS_LEFT_WITHOUT_FORK = 1.5, 3, 40
FILES_WITHOUT_FORK = 40   # so many files with checks of their own are enough work for workers that learn the project anew
RUN_BYTES = 4400 << 20   # all processes of a run together, also where more is free
# What a process adds to the memory of the one it was started from, for so many bytes of code
SEARCH_BYTES = 200 << 20, 45, 1900 << 20   # a check of the whole project: at least, for a byte, at most
WORKER_BYTES, TREE_BYTES, KEPT_TREES, LEARNED_BYTES = 60 << 20, 55, 1000 << 20, 2.5   # a worker of the files: itself, trees for a byte of code, at most, what it learns
FILES_TO_NEXT_TRY = 100   # memory was short for workers: after so many files it is asked again
NEW_OBJECTS = 400_000   # before the collector looks for circles: with the few it allows by itself it goes through millions of kept nodes all the time
RUN_SECONDS = 480   # a run of a giant project starts nothing new after so long: the report comes, and says what is left out
LAST_PARTS_SECONDS = 60   # the files at work when the time is over get so much more
FILE_SECONDS = 120   # a worker that needs more for one file is stopped, the file is named
SECONDS_FOR_A_FILE = 300   # of processor time: the checks of a file that need more are stopped, the report names it
PART_SECONDS, SECONDS_FOR_ONE_MORE = 600, 10   # of an ordinary run: a worker that neither ends its files nor stops them itself is ended
MAX_USELESS_ENDS = 3   # of workers before one has answered: no workers here, this process checks the files
MAX_USELESS_STARTS = 3   # of workers that took no file: no processes here
FIRST_ANSWER = "first answer"
SECONDS_AFTER = 300   # more for the searches: the definitions nobody uses are looked for when the files are checked
PART_OF_GIANT = 20   # files: a part that runs when the time is over is waited for
LEAST_LEFT = 300 << 20   # less free memory than this: the workers of a giant project start anew, what they have read goes with them
CODES_SHOWN, PATH_SHOWN = 12, 200
FOLDERS_SHOWN = 12   # of the files left out
PARTS_PER_WORKER = 8      # small parts: a part of big files does not keep one worker busy while the others wait
UNPARSED_FILES_SHOWN = 5   # by name in the report
MAX_WORKERS = 4           # a big project whole: 1 process 277 s, 4 workers 167 s, 8 210 s, 12 190 s: the slowest part decides
WORKER_MEMORY_SHARE = 2   # a worker copies the pages it touches: measured a fifth of this process, counted as a half
MEMORY_RESERVE_BYTES = 1 << 30   # left free for the rest of the machine
REPORTED_PAIR_SETS = ("reported_predicate_pairs", "reported_query_pairs")
UNKNOWN_MEMORY_WORKERS = 2   # a system that does not say how much memory is free
parallel_review = {}      # what the workers read (check_files_part): the index and the arguments of the run


def has_own_checks(file_path):
    """check_one_file() reads more of the file than the rules of the project itself do."""
    return bool(is_python_code_file(file_path) or is_script_code_file(file_path) or MIGRATION_FILE_PATTERN.search(file_path)
                or TEMPLATE_FILE_PATTERN.search(file_path) or is_test_file(file_path))


class RecordingSet(set):
    """A reported-pairs set of the index while a worker checks one file: keeps every key the checks looked up."""

    def __init__(self):
        super().__init__()
        self.looked_up = set()

    def __contains__(self, key):
        self.looked_up.add(key)
        return super().__contains__(key)


def check_files_part(file_paths):
    """Worker process: check_one_file of each file as if no file before it reported a pair, with what it found and
    which pairs it looked up and reported, the protocol methods it noted (PROTOCOL_METHOD_CLASSES, read by the unused
    check); then the deferred checks of the part, each into its own list. A STALE_SAVE
    check goes back as data: its budget is of the whole run (report_stale_guard)."""
    repository_index, changed_lines_by_file, base_commit, blocking_only = (
        parallel_review[name] for name in ("index", "changed", "base", "blocking_only"))
    results, runnable, found = [], [], []
    unchecked_for_memory.clear()
    for file_path in file_paths:
        findings, unused_candidates, deferred_checks = FindingList(), [], []
        if repository_index is not None:
            for name in REPORTED_PAIR_SETS:
                setattr(repository_index, name, RecordingSet())
        PROTOCOL_METHOD_CLASSES.clear()
        checked = check_in_time(file_path, changed_lines_by_file[file_path], base_commit, repository_index, findings,
                                unused_candidates, deferred_checks)
        pairs = {} if repository_index is None else {
            name: (set(getattr(repository_index, name)), getattr(repository_index, name).looked_up)
            for name in REPORTED_PAIR_SETS}
        segments = []
        for deferred_check in [] if blocking_only else deferred_checks:
            if getattr(deferred_check, "func", None) is report_stale_guard:
                segments.append(("stale", deferred_check.args))
            else:
                runnable.append(deferred_check)
                found.append(FindingList())
                segments.append(("found", found[-1]))
        results.append([file_path, checked, finding_data(findings), unused_candidates, segments, pairs,
                        dict(PROTOCOL_METHOD_CLASSES)])
    if runnable:
        run_deferred_checks(runnable, None, findings_of=found.__getitem__)
    for result in results:
        result[4] = [(kind, finding_data(value) if kind == "found" else value) for kind, value in result[4]]
    results[-1:] = [[*result, told_unchecked()] for result in results[-1:]]
    return results


def is_tree(base_commit):
    """--base is a tree (the empty tree): every file of the project is new."""
    return bool(base_commit) and (run_git(["cat-file", "-t", base_commit]) or "").strip() == "tree"


def windows_memory():
    """(free memory, size of this process) in bytes, asked from Windows."""
    import ctypes

    class MemoryStatus(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [
            (name, ctypes.c_ulonglong) for name in ("total", "free", "total_page_file", "free_page_file", "total_virtual",
                                                    "free_virtual", "free_extended")]

    class ProcessMemory(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("page_faults", ctypes.c_uint32)] + [
            (name, ctypes.c_size_t) for name in ("peak", "own", "peak_paged_pool", "paged_pool", "peak_other_pool",
                                                 "other_pool", "page_file", "peak_page_file")]

    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p   # a handle: 32 bits of it are not the handle
    kernel32.K32GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32]
    status, process = MemoryStatus(), ProcessMemory()
    status.size, process.size = ctypes.sizeof(MemoryStatus), ctypes.sizeof(ProcessMemory)
    if not (kernel32.GlobalMemoryStatusEx(ctypes.byref(status)) and kernel32.K32GetProcessMemoryInfo(
            kernel32.GetCurrentProcess(), ctypes.byref(process), process.size)):
        raise OSError("Windows does not say how much memory is free")
    return status.free, process.own


def limit_of_group():
    """What the control groups of this process (a container, a job of CI) still let it take, None without a limit. Cached files of a group can go, they do not count."""
    try:
        with open("/proc/self/cgroup", encoding="ascii") as groups:
            folder = "/sys/fs/cgroup" + next(line.split(":", 2)[2].strip() for line in groups if line.startswith("0::"))
    except (OSError, ValueError, StopIteration):
        return None
    left = []
    while folder.startswith("/sys/fs/cgroup"):
        try:
            with open(folder + "/memory.max", encoding="ascii") as limit, open(folder + "/memory.stat", encoding="ascii") as stat:
                most = limit.read().strip()
                if most != "max":
                    left.append(int(most) - sum(int(line.split()[1]) for line in stat if line.split()[0] in ("anon", "shmem", "kernel")))
        except (OSError, ValueError):   # the first group of all has no limit
            pass
        folder = os.path.dirname(folder)
    return max(0, min(left)) if left else None


def free_and_own_memory():
    """(free memory, size of this process) in bytes, None where the system does not say it."""
    try:
        if sys.platform == "win32":
            return windows_memory()
        with open("/proc/meminfo", encoding="ascii") as meminfo:
            free = next(int(line.split()[1]) * 1024 for line in meminfo if line.startswith("MemAvailable:"))
        limit = limit_of_group()
        with open("/proc/self/statm", encoding="ascii") as statm:
            return free if limit is None else min(free, limit), int(statm.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    except MemoryError:   # not even for this
        return 0, 0
    except (AttributeError, OSError, ValueError, StopIteration):
        return None


def is_memory_short():
    memory = free_and_own_memory()
    return memory is not None and memory[0] < LEAST_LEFT


def memory_left(memory, promised=0, still_to_come=None):
    """Bytes that new processes of the run may take. promised: what the ones that run may grow to; still_to_come: the part that is no longer free, but not taken yet."""
    free, own_size = memory
    return min(free - MEMORY_RESERVE_BYTES - (promised if still_to_come is None else still_to_come), RUN_BYTES - own_size - promised)


def size_of_search(code_bytes):
    least, for_a_byte, most = SEARCH_BYTES
    return min(most, least + for_a_byte * code_bytes)


def size_of_worker(code_bytes, share=1):
    """share: of the trees a process keeps (ProjectFiles.share)."""
    return int(WORKER_BYTES + min(KEPT_TREES, TREE_BYTES * code_bytes) * share + LEARNED_BYTES * code_bytes)


def size_of_file(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def whole_check_places(size):
    """How many checks of the whole project may run at a time: beside them two workers of the files, each a third of that, have room."""
    memory = free_and_own_memory()
    if memory is None:
        return UNKNOWN_MEMORY_WORKERS
    left = memory_left(memory)
    return 0 if left < size else max(1, (left - size * 2 // 3) // size)


def parallel_worker_count(is_forked, taken=0, own_work=0, still_to_come=None):
    """Workers by the processors and by the free memory: a forked worker may grow by a part of the size of this process
    (the index), another one reads an index of its own. 1 when the memory is short. taken: bytes other workers will need, still_to_come: those of them they have not got yet.
    own_work: bytes a worker needs for what it reads itself."""
    workers = min(MAX_WORKERS, os.cpu_count() or 1)
    memory = free_and_own_memory()
    if memory is None:
        return min(workers, UNKNOWN_MEMORY_WORKERS)
    own_size = memory[1]
    worker_size = max(own_work, own_size // WORKER_MEMORY_SHARE) if is_forked else own_size + own_work
    return max(1, min(workers, memory_left(memory, taken, still_to_come) // max(1, worker_size)))


def can_fork():
    """Windows has no fork, on macOS it is not safe, and nowhere while another thread runs here."""
    return sys.platform.startswith("linux") and threading.active_count() == 1


def read_repository_index(changed_lines_by_file, base_commit):
    repository_index = RepositoryIndex(list_repository_code_files())
    repository_index.changed_lines_by_file = changed_lines_by_file
    repository_index.whole_project = is_tree(base_commit)
    return repository_index


def answer_question(question):
    """Worker process: ("files", their paths) or ("search", the arguments of search_whole_project)."""
    kind, *arguments = question
    return check_files_part(*arguments) if kind == "files" else (search_whole_project(*arguments), told_unchecked())


def files_of(worker):
    return [path for _kind, paths in worker.questions for path in paths]


def start_empty_worker(codes, silent, hidden, has_index, changed_lines_by_file, base_commit, blocking_only):
    """A worker that is not a fork of this process: it gets the arguments of the run and reads the index itself, from the
    cache this process has just written."""
    gc.set_threshold(NEW_OBJECTS, *gc.get_threshold()[1:])
    answers = remembered_git_answers()
    answers.__enter__()
    needed_codes.update(codes)
    silence_codes(silent, hidden=hidden)
    parallel_review.update(git_answers=answers,   # kept until the worker ends: without a name it would close at once
                           index=read_repository_index(changed_lines_by_file, base_commit) if has_index else None,
                           changed=changed_lines_by_file, base=base_commit, blocking_only=blocking_only)


def is_worth_workers(seconds, files_left, is_forked):
    """seconds: processor time of each file with checks of its own so far, files_left: how many more there are. The later half says what a file takes when the
    project is known."""
    later = seconds[len(seconds) // 2:]
    return files_left >= PARALLEL_MIN_FILES and files_left * sum(later) / max(1, len(later)) >= (SECONDS_LEFT if is_forked else SECONDS_LEFT_WITHOUT_FORK)


def check_files(changed_files, changed_lines_by_file, base_commit, repository_index, findings, unused_candidates, deferred_checks, workers):
    """check_one_file of every file in order; returns how many were checked. Workers take over the files that are left when it pays."""
    checked_file_count, seconds, spent = 0, [], 0
    files_left = sum(map(has_own_checks, changed_files))
    is_forked = workers.is_forked
    if files_left >= FILES_WITHOUT_FORK and not is_forked:
        if any(map(is_python_code_file, changed_files)):
            in_memory(read_summaries)
        in_memory(workers.start)   # they learn the project anew in any case
    if workers.deadline is not None:   # not one file here: nothing could end it in time
        in_memory(workers.start)
        file_results = in_memory(workers.check_files, changed_files)
        if file_results is not None:
            return merge_file_results(file_results, changed_lines_by_file, base_commit, repository_index, findings, unused_candidates, deferred_checks,
                                      workers.deadline)
    for position, file_path in enumerate(changed_files):
        if workers.deadline is not None and time.monotonic() >= workers.deadline:
            workers.left_out = changed_files[position:]
            break
        is_worth = is_worth_workers(seconds, files_left, is_forked) and (spent >= SECONDS_ALONE or not is_forked)
        if is_worth or is_forked and spent >= SECONDS_ALONE:
            in_memory(workers.start)
        if workers.may_take(len(changed_files) - position) and (is_worth or not is_forked and not seconds and workers.pool is not None):
            file_results = in_memory(workers.check_files, changed_files[position:])
            if file_results is not None:
                return checked_file_count + merge_file_results(file_results, changed_lines_by_file, base_commit, repository_index,
                                                               findings, unused_candidates, deferred_checks)
        began = time.process_time()
        checked_file_count += check_in_time(file_path, changed_lines_by_file[file_path], base_commit, repository_index, findings,
                                            unused_candidates, deferred_checks)
        if has_own_checks(file_path):
            seconds.append(time.process_time() - began)
            spent += seconds[-1]
            files_left -= 1
    if is_forked:
        in_memory(workers.start)
    return checked_file_count


def read_summaries():
    """Of a giant project: read once here, the workers take them from the cache."""
    if project_model().project.share < 1:
        project_model().project.summaries   # noqa: B018


def search_whole_project(name, python_files, paths=(), hand_over=None):
    """Worker process: what a check of the whole project finds, as plain data for WholeCheck.report. None of them needs what another check found."""
    repository_index, changed_lines_by_file, base_commit = (parallel_review[key] for key in ("index", "changed", "base"))
    if name == "copies":
        return find_python_copies(base_commit, repository_index, hand_over)
    if name == "constants":
        return find_repeated_constants(python_files, changed_lines_by_file, repository_index)
    if name == "unused":
        return unused_definitions(parallel_review["unused"])
    findings = FindingList()
    notes = []
    check_leftover_code(changed_lines_by_file, base_commit, findings, notes, paths)
    return finding_data(findings), notes


def unused_definitions(candidates):
    findings, notes, told = FindingList(), [], set()
    run_check(check_unused_new_code, candidates, findings, notes, told)
    return finding_data(findings), notes, told, told_unchecked()


def send_searches(answers, parent_pid, names, python_files, paths, may_be_stopped=False):
    """Forked process of checks of the whole project, one after another. An answer waits in a thread until it is asked for, the next check goes on."""
    exit_with_parent(parent_pid)
    found, sending = queue.SimpleQueue(), threading.Lock()

    def send():
        with sending:
            for name, answer, problem, unchecked in iter(found.get, None):
                try:
                    answers.send((name, answer, problem, unchecked))
                except Exception as error:   # a result too deep to send
                    answers.send((name, None, "{}: {}".format(type(error).__name__, error), unchecked))

    def hand_over(answer):
        found.put((FIRST_ANSWER, answer, None, told_unchecked()))
        let_trees_go(parallel_review["index"])
        parsed_repository_file.cache_clear()

    start_thread(send)
    for number, name in enumerate(names):
        if number:   # what the one before kept is of no use for the next one
            gc.unfreeze()
            let_trees_go(parallel_review["index"])
            parsed_repository_file.cache_clear()
        gc.freeze()   # the collector neither goes through what the parent process learned nor writes into the pages shared with it
        try:
            found.put((name, search_whole_project(name, python_files, paths, hand_over if may_be_stopped else None), None, told_unchecked()))
        except Exception as error:
            found.put((name, None, "{}: {}".format(type(error).__name__, error), told_unchecked()))
    for _reader in "the thread", "this one":
        found.put(None)
    send()   # waits for the thread, or does its work when there was no memory for one


class ForkedSearch:
    """Checks of the whole project in a fork with a pipe. A pool of processes keeps threads here, and with them this process cannot fork the workers of the files
    later, when it knows the project."""

    def __init__(self, names, python_files, paths=(), may_be_stopped=False):
        """may_be_stopped: the process sends what it has proven early, for first_answer()."""
        import multiprocessing

        context = multiprocessing.get_context("fork")
        self.answers, to_send = context.Pipe(duplex=False)
        self.process = context.Process(target=send_searches, args=(to_send, os.getpid(), names, python_files, paths, may_be_stopped), daemon=True)
        self.process.start()
        to_send.close()   # the end of the process ends the pipe
        self.left, self.told = set(names), {}

    def result(self, name, seconds=None):
        """seconds: how long to wait, None for as long as it takes. TimeoutError: it is still at work, it goes on."""
        until = None if seconds is None else time.monotonic() + seconds
        while until is not None and self.left and name not in self.told:
            if not self.answers.poll(max(0, until - time.monotonic())):
                raise TimeoutError
            if not self.is_at_work():
                break
        try:
            while name not in self.told:
                self._take()
        finally:
            if not self.left or name not in self.told:
                self.stop()
        found, problem = self.told.pop(name)
        if problem:
            raise RuntimeError(problem)
        return found

    def _take(self):
        name, found, problem, unchecked = self.answers.recv()
        add_unchecked(unchecked)
        self.told[name] = found, problem
        self.left.discard(name)

    def first_answer(self):
        """What a search that did not come to its end has proven: None for nothing."""
        return self.told.get(FIRST_ANSWER, (None, None))[0]

    def is_at_work(self):
        """Takes the answers that wait: with the last one the process ends and its memory is free."""
        try:
            while self.left and self.answers.poll():
                self._take()
        except (EOFError, OSError):   # it was ended: result() says so
            return False
        return bool(self.left) and self.process.is_alive()

    def bytes_to_come(self, size):
        """What the process will take on top of what it has: that is no longer free memory."""
        try:
            with open("/proc/{}/statm".format(self.process.pid), encoding="ascii") as statm:
                _all, resident, shared = [int(number) for number in statm.read().split()[:3]]
        except (OSError, ValueError):   # it has ended
            return 0
        return max(0, size - (resident - shared) * os.sysconf("SC_PAGE_SIZE"))

    def stop(self):
        self.answers.close()
        self.process.terminate()   # its answer is here or nobody waits for it
        self.process.join()


class Workers:
    """The processes of a run: the checks of the whole project, one in each, and the files that are left. Forked: the searches start early (start()), the workers of
    the files when this process has learned the project, else each of them learns it again. Without fork every process learns it anyway: one pool for both.
    Without processes (one processor, little memory, a pool that failed) everything runs here.
    names: the checks of the whole project that are asked for; paths: the folders and files the report is about, () for everything."""

    def __init__(self, names, python_files, changed_lines_by_file, base_commit, repository_index, blocking_only, paths=()):
        self.names, self.python_files, self.repository_index, self.paths = names, python_files, repository_index, tuple(paths)
        self.changed_lines_by_file, self.base_commit, self.blocking_only = changed_lines_by_file, base_commit, blocking_only
        self.is_forked = can_fork()
        self.pool, self.is_tried, self.may_check_files, self.for_files, self.searches, self.waiting = None, False, True, 0, {}, []
        code_bytes = sum(map(size_of_file, repository_index.code_files or ())) if repository_index is not None else 0
        self.search_size, self.own_work = size_of_search(code_bytes), size_of_worker(code_bytes, share_of_trees(code_bytes))
        self.next_try = None   # with so many files left memory for workers is asked for again
        self.is_big = share_of_trees(code_bytes) < 1
        is_giant = self.is_forked and self.is_big and is_tree(base_commit)
        self.deadline = time.monotonic() + RUN_SECONDS if is_giant else None
        self.places, self.left_out, self.unfinished = 0, [], []   # files and checks of the whole project the time was over for
        self.partly = set()   # of the unfinished ones: a first answer is in the report
        self.too_big = set()   # checks of the whole project that ran out of memory in a process of their own
        self.broken, self.crashed = [], {}   # files whose worker ended, {check of the whole project: why it has no answer}

    def start(self):
        if self.is_tried:
            return
        self.is_tried = True
        if self.deadline is not None and self.python_files:
            project_model().project.read_for_forks()
        places = min(len(self.names), whole_check_places(self.search_size))
        if not self.is_forked:
            self.for_files = parallel_worker_count(False, places * self.search_size, self.own_work)
            self._start_pool(places + self.for_files)
            self.may_check_files = self.pool is not None and self.for_files > 1
            places = 0 if self.pool is None else places
        names = list(self.names) if places and (os.cpu_count() or 1) > 1 else []
        if self.deadline is not None:   # one after another, each in a new process: what the one before has kept is gone with it
            self.waiting, self.places = sorted(self.names, key="constants".__eq__), max(1, places)   # they take the longest; here nothing could end them in time
            self._fork_waiting()
            return
        if self.is_forked:
            for number in range(places if names else 0):
                self._fork_searches(names[number::places])
            return
        self.waiting = names
        for _ in range(places):
            self._search_next()

    def _fork_searches(self, names):
        if not can_fork():
            return
        self._share()
        try:
            search = ForkedSearch(names, self.python_files, self.paths, self.deadline is not None)
        except (OSError, NotImplementedError, ImportError):   # no processes here: the checks run in this one
            return
        self.searches.update((name, search) for name in names)

    def _fork_waiting(self):
        while self.waiting and can_fork() and len(self._running()) < self.places:
            self._fork_or_tell(self.waiting.pop(0))

    def _fork_or_tell(self, name):
        """For a giant project: here nothing could end the search in time."""
        self._fork_searches([name])
        if name not in self.searches:
            self.crashed[name] = "no process could be started for it"

    def _start_pool(self, count):
        count = min(os.cpu_count() or 1, count)
        if count < 2:
            return
        if self.is_forked:
            self._share()
            self.pool = Pool(count, functools.partial(Worker, answer_question))
        else:
            self.pool = Pool(count, functools.partial(Worker, answer_question, "spawn", start_empty_worker, (
                set(needed_codes), set(silent_codes), set(hidden_forms), self.repository_index is not None, self.changed_lines_by_file,
                self.base_commit, self.blocking_only)))

    def _share(self):
        """Before a fork."""
        parallel_review.update(index=self.repository_index, changed=self.changed_lines_by_file, base=self.base_commit, blocking_only=self.blocking_only)
        sys.stdout.flush()   # a forked worker flushes what it inherited: the report would be printed twice
        sys.stderr.flush()
        gc.freeze()   # the collector of a worker does not write into the shared pages of the index

    def _search_next(self):
        if not self.waiting:
            return
        name = self.waiting.pop(0)
        self.searches[name] = self.pool.submit(("search", name, self.python_files, self.paths))

    def may_take(self, files_left):
        return self.may_check_files and (self.next_try is None or files_left <= self.next_try)

    def check_files(self, files):
        """Results of check_files_part for every file in file order, or None: no processes, or the pool failed (then one process checks them)."""
        if self.deadline is not None:
            return self._check_in_rounds(files)
        if self.is_forked:
            running = [search.bytes_to_come(self.search_size) for search in set(self.searches.values()) if search.is_at_work()]
            self.for_files = parallel_worker_count(True, len(running) * self.search_size, self.own_work, sum(running))
            if self.for_files < 2 and (os.cpu_count() or 1) > 1 and len(files) > FILES_TO_NEXT_TRY:   # a search may have ended until then
                self.next_try = len(files) - FILES_TO_NEXT_TRY
                return None
            if self.for_files > 1 and can_fork():
                self._learn()
                self._start_pool(self.for_files)
        self.may_check_files = False
        if self.pool is None:
            return None
        size = max(1, -(-len(files) // (self.for_files * PARTS_PER_WORKER)))
        results = self._check_parts([files[start:start + size] for start in range(0, len(files), size)])
        if self.is_forked:
            self._close_pool()   # their memory is free
        return results

    def _check_parts(self, parts):
        """Results in the order of the files, or None: no worker has answered, this process checks them. A worker that is ended costs the one file that did it: those of
        its part are given out again, each alone. A file that no worker can take comes back without results: this process checks it, unless it may have ended one."""
        def given(part):
            return self.pool.submit(("files", part), PART_SECONDS + SECONDS_FOR_ONE_MORE * len(part))
        tasks, found, suspected, tried, ended = [given(part) for part in parts], {}, set(), set(), 0
        while tasks:
            task = self.pool.wait_for_one(tasks)
            tasks.remove(task)
            part = task.question[1]
            if task.problem is None:
                found.update((result[0], result) for result in task.answer)
                continue
            sys.stderr.write("review_checks: a worker of the files failed at {} ({})\n".format(
                part[0] if len(part) == 1 else "one of {} files from {}".format(len(part), part[0]), task.problem))
            ended += task.is_ended
            if not found and (ended >= MAX_USELESS_ENDS or not task.is_begun):
                self.pool.cancel(tasks)
                self.broken = []
                sys.stderr.write("review_checks: the parallel check failed, checking in one process (slower)\n")
                return None
            if len(part) > 1 and task.is_begun:   # each alone: only the one that did it is lost
                suspected.update(part if task.is_ended else ())
                tasks += [given([path]) for path in part]
            elif task.is_ended and part[0] not in tried:   # perhaps it was not the file
                tried.add(part[0])
                suspected.add(part[0])
                tasks.append(given(part))
            elif part[0] in suspected and (task.is_ended or not task.is_begun):   # here it could end the whole run
                self.broken += part
        broken = set(self.broken)
        return [found.get(path) or (path, False, None, (), (), {}, {}) for part in parts for path in part if path not in broken]

    def _file_workers(self, count):
        """So many forks as can be started, at most count."""
        self._share()
        workers = []
        try:
            while len(workers) < count:
                workers.append(Worker(answer_question))
        except (OSError, RuntimeError, NotImplementedError, ImportError) as error:
            sys.stderr.write("review_checks: a worker of the files could not be started ({}: {})\n".format(type(error).__name__, error))
            self.for_files = max(1, len(workers))
        return workers

    def _learn(self):
        """Before a fork: what every worker would work out for itself."""
        in_memory(self._learn_all)

    def _learn_all(self):
        if self.repository_index is not None and (not needed_codes or "UNKNOWN_MEMBER" in needed_codes):
            learn_names()
        if self.repository_index is not None and not needed_codes:
            learn_constants(self.repository_index)

    def _running(self):
        return [search.bytes_to_come(self.search_size) for search in set(self.searches.values()) if search.is_at_work()]

    def _check_in_rounds(self, files):
        """For a giant project: the workers start anew, one more of them, when a search has ended and its memory is free. What the time is over for is left out,
        tests first."""
        self.may_check_files = False
        order = sorted(files, key=lambda path: has_own_checks(path) + is_test_file(path))   # the rest takes no time
        parts = [order[start:start + PART_OF_GIANT] for start in range(0, len(order), PART_OF_GIANT)]
        found, most, tried, useless_starts = {}, MAX_WORKERS, set(), 0
        self._learn()
        while parts and time.monotonic() < self.deadline:
            self._fork_waiting()
            running = self._running()
            self.for_files = max(1, min(most, os.cpu_count() or 1, parallel_worker_count(True, len(running) * self.search_size, self.own_work, sum(running))))
            workers = self._file_workers(self.for_files)
            if not workers:
                useless_starts += 1
                if useless_starts < MAX_USELESS_STARTS:
                    time.sleep(1)
                    continue
                if not found and not self.broken:
                    return None   # no processes here: the files are checked in this one
                self.broken, parts = self.broken + sum(parts, []), []
                break
            taken, useless_starts, is_open = 0, 0, True
            try:
                while True:
                    is_open = is_open and len(workers) == self.for_files and time.monotonic() < self.deadline \
                        and not ((self.waiting or self.for_files < most) and len(self._running()) < len(running)) \
                        and not (taken > self.for_files * PARTS_PER_WORKER and is_memory_short())
                    for worker in workers:
                        if is_open and parts and not worker.questions:
                            worker.give([("files", [path]) for path in parts.pop(0)])
                            taken += 1
                    busy = [worker for worker in workers if worker.questions]
                    if not busy:
                        break
                    if time.monotonic() > self.deadline + LAST_PARTS_SECONDS:
                        slow = [path for worker in busy if worker.since < self.deadline for path in worker.questions.pop(0)[1]]
                        self.broken += slow   # it is the file that takes long, not the project
                        parts = [files_of(worker) for worker in busy if worker.questions] + parts
                        break
                    ready = answered(busy)
                    late = [worker for worker in busy if worker not in ready and time.monotonic() > worker.since + FILE_SECONDS]
                    for worker in late:
                        worker.process.terminate()   # all at once, stop() waits for each
                    for worker in ready + late:
                        is_late = worker in late
                        results, problem = (None, "more than {} seconds for a file".format(FILE_SECONDS)) if is_late else worker.answer()
                        (path,) = worker.questions.pop(0)[1]
                        if problem is None:
                            found[path] = results[0]
                            continue
                        sys.stderr.write("review_checks: a worker of the files failed at {} ({})\n".format(path, problem))
                        if is_late:
                            worker.stop()
                        if is_late or worker.is_ended:
                            workers.remove(worker)
                            most = max(1, most - 1) if worker.is_killed else most   # the system does it when there is no memory
                            parts[:0] = [files_of(worker)] if worker.questions else []
                        if is_late or path in tried:
                            self.broken.append(path)
                        else:   # perhaps it was not the file
                            tried.add(path)
                            parts.append([path])
            finally:
                stop_all(workers)
        rest = [path for part in parts for path in part]
        self.broken += [path for path in rest if path in tried]   # no time for its second try
        self.left_out = [path for path in rest if path not in tried]
        return [found[path] for path in files if path in found]

    def found(self, name):
        """What the search found, None when it has to run here."""
        if name in self.crashed:
            return None
        while self.deadline is not None and name in self.waiting and time.monotonic() < self.deadline and can_fork():   # its turn comes when the ones before it have ended
            self._fork_waiting()
            time.sleep(.1)
        if self.deadline is not None and name not in self.searches and (name in self.waiting or time.monotonic() >= self.deadline):
            self.waiting = [other for other in self.waiting if other != name]
            self.unfinished.append(name)
            return None
        search = self.searches.pop(name, None)
        if search is None:
            return None
        try:
            if self.is_forked:
                found = search.result(name, None if self.deadline is None else max(0, self.deadline - time.monotonic()))
            else:
                found, unchecked = search.result()
                add_unchecked(unchecked)
            if self.deadline is None:   # there the next one is forked when nothing else runs
                self._search_next()
            return found
        except TimeoutError:
            search.stop()
            self.unfinished.append(name)
            return self._first_answer(search, name)
        except (OSError, NotImplementedError, ImportError) as error:
            if self.deadline is not None:
                self.crashed[name] = "{}: {}".format(type(error).__name__, error)
        except Exception as error:   # the check crashed or its worker died: here it runs again and a crash gets into the report
            if str(error).startswith(("MemoryError", ModelTooBig.__name__)) or self.is_forked and search.process.exitcode == KILLED:   # here there is even less memory
                self.too_big.add(name)
                unchecked_for_memory.setdefault(".", set()).update(SEARCH_CODES[name].split(","))
                return self._first_answer(search, name) if self.deadline is not None else None
            if self.deadline is not None:   # there is no time for it
                self.crashed[name] = "its process was ended" if isinstance(error, EOFError) else str(error)
                return self._first_answer(search, name)
            sys.stderr.write("review_checks: the search of {} failed in its process ({}: {}), it runs again here "
                             "(slower)\n".format(name, type(error).__name__, error))
        return None

    def _first_answer(self, search, name):
        found = search.first_answer()
        if found is not None:
            self.partly.add(name)
        return found

    def report_unused(self, candidates, findings, notes, told):
        """check_unused_new_code of all files; in a giant project in a process of its own: it and the searches that still run get SECONDS_AFTER."""
        found = None
        if self.deadline is not None and can_fork():
            parallel_review["unused"] = candidates
            self._fork_or_tell("unused")
            self.deadline += SECONDS_AFTER
            found = self.found("unused")
        if found is None and not {"unused"}.intersection((*self.unfinished, *self.crashed, *self.too_big)):
            found = unused_definitions(candidates)
        if found is not None:
            add_found_findings(found[0], findings)
            notes.extend(found[1])
            told.update(found[2])
            add_unchecked(found[3])

    def _close_pool(self):
        if self.pool is not None:
            self.pool.close()
        self.pool = None

    def close(self):
        self._close_pool()
        for search in set(self.searches.values()) if self.is_forked else ():
            search.stop()
        self.searches.clear()
        self.waiting = []
        gc.unfreeze()
        parallel_review.clear()


def finding_data(findings):
    """The findings of a FindingList as plain data a worker sends back: (the six fields, sub-rule)."""
    return [(tuple(finding), getattr(finding, "sub_rule", "")) for finding in findings.findings]


def add_found_findings(found, findings):
    """A deferred check a worker ran: its findings, added in the place of the check."""
    for items, sub_rule in found:
        findings.add(*items, sub_rule=sub_rule)


def merge_file_results(file_results, changed_lines_by_file, base_commit, repository_index, findings,
                       unused_candidates, deferred_checks, until=None):
    """Add the results of the workers in file order, as one process adds them; returns how many files were checked.
    A file that looked up a pair an earlier file reported is checked again here: one process would have skipped it.
    until: after that time its results are taken as they are, and the pair is told at both files."""
    checked_file_count = 0
    for file_path, checked, found, candidates, segments, pairs, protocol_methods, *unchecked in file_results:
        add_unchecked(unchecked[0] if unchecked else {})
        if found is None or (until is None or time.monotonic() < until) and any(   # None: no worker could take it
                looked_up & getattr(repository_index, name) for name, (_, looked_up) in pairs.items()):
            checked_file_count += check_in_time(file_path, changed_lines_by_file[file_path], base_commit,
                                                repository_index, findings, unused_candidates, deferred_checks)
            continue
        checked_file_count += checked
        add_found_findings(found, findings)
        unused_candidates.extend(candidates)
        for kind, value in segments:
            deferred_checks.append(functools.partial(add_found_findings, value) if kind == "found"
                                   else functools.partial(report_stale_guard, *value))
        for name, (reported, _) in pairs.items():
            getattr(repository_index, name).update(reported)
        PROTOCOL_METHOD_CLASSES.update(protocol_methods)
    return checked_file_count


def short_memory_notes():
    add_unchecked(told_unchecked())
    in_files = {path: codes for path, codes in unchecked_for_memory.items() if path != "."}
    if "." in unchecked_for_memory:
        yield "NOT CHECKED in the whole project, there is not enough memory: {}. Run it again where more memory is free".format(first_of(unchecked_for_memory["."], CODES_SHOWN))
    if in_files:
        yield "NOT CHECKED in full, there is not enough memory: {}: {}. Run it again where more memory is free".format(
            first_of((path if len(path) <= PATH_SHOWN else "..." + path[-PATH_SHOWN:] for path in in_files), FOLDERS_SHOWN), first_of(set().union(*in_files.values()), CODES_SHOWN))


def first_of(names, most):
    names = sorted(names)
    return ", ".join(names[:most]) + (" and {} more".format(len(names) - most) if len(names) > most else "")


def left_out_notes(workers):
    """What a run of a giant project did not get to: the report says it, silence would read as "nothing found"."""
    if workers.left_out:
        folders = collections.Counter("/".join(path.split("/")[:-1][:2]) or "." for path in workers.left_out)
        shown = ["{} ({})".format(folder, count) for folder, count in folders.most_common(FOLDERS_SHOWN)]
        yield "NOT CHECKED: {} files, the project is too big for one run of {} minutes: {}{}. Check them with --path FOLDER".format(
            len(workers.left_out), RUN_SECONDS // 60, ", ".join(shown), " and {} more folders".format(len(folders) - len(shown)) if len(folders) > len(shown) else "")
    if workers.broken:
        yield "NOT CHECKED: {} files, the process that checked them was ended, failed, took too long or could not be started: {}{}".format(
            len(workers.broken), ", ".join(workers.broken[:FOLDERS_SHOWN]), " ..." if len(workers.broken) > FOLDERS_SHOWN else "")
    minutes, nothing = (RUN_SECONDS + SECONDS_AFTER) // 60, [SEARCH_NAMES[name] for name in workers.unfinished if name not in workers.partly]
    codes = " or --only ".join(SEARCH_CODES[name] for name in workers.unfinished if name not in workers.partly)
    if len(nothing) < len(workers.unfinished):
        yield "NOT FINISHED in {} minutes: the search for copies. Of them only sure copies of whole functions are in the report; equal parts and similar functions are not. {}".format(minutes, REST.format(SEARCH_CODES["copies"]))
    if nothing:
        yield "NOT FINISHED in {} minutes, nothing of it is in the report: the search for {}. {}".format(minutes, ", ".join(nothing), REST.format(codes))
    for name, reason in workers.crashed.items():
        yield "FAILED, {} is in the report: the search for {} ({})".format(
            "only a first part of it" if name in workers.partly else "nothing of it", SEARCH_NAMES[name], reason)


REST = "The rest: one run for each folder with --path FOLDER, or for one check alone with --only {}"
SEARCH_NAMES = {"copies": "copies of functions and classes", "constants": "repeated values", "leftovers": "lines that never run",
                "unused": "definitions nobody uses"}
SEARCH_CODES = {"copies": "DUPLICATE_FUNCTION,DUPLICATE_CLASS,DUPLICATE_BLOCK", "constants": "DUPLICATE_CONSTANT",
                "leftovers": "ALREADY_CHECKED,ALREADY_HANDLED,LEFT_BEHIND", "unused": "UNUSED_NEW_CODE"}


def report_whole_check(name, whole_checks, workers, findings, notes):
    """The findings of a check of the whole project, in its place of the report; without a worker that searched, the check itself."""
    if name not in whole_checks:
        return
    found, repository_index, python_files = workers.found(name), workers.repository_index, workers.python_files
    if found is None and (name in workers.unfinished or name in workers.crashed or name in workers.too_big):
        return
    if found is not None:
        if name == "copies":
            run_isolated(report_python_copies, (found, findings, notes), {})
        elif name == "constants":
            run_isolated(report_repeated_constants, (found, findings, notes), {})
        else:
            add_found_findings(found[0], findings)
            notes.extend(found[1])
        return
    if name == "leftovers":
        let_trees_go(repository_index)
    arguments = {"copies": (workers.base_commit, repository_index, findings, notes),
                 "constants": (python_files, workers.changed_lines_by_file, repository_index, findings, notes),
                 "leftovers": (workers.changed_lines_by_file, workers.base_commit, findings, notes, workers.paths)}[name]
    run_check(whole_checks[name], *arguments)


def unparsed_python_notes(paths, repository_index=None):
    """Only rules over text saw these files: their silence is no check. A linter tells a syntax error of its own version, not that the rest was left out."""
    entries = {} if repository_index is None else repository_index.entries_by_file
    # what the index holds of a file came from its tree: only the others are parsed again to see it
    paths = [path for path in paths if not any(entries.get(path, {}).get(part) for part in ("symbols", "constants"))]
    reasons = [(path, why_unparsed(read_text(path))) for path in paths if parsed_repository_file(path) is None and os.path.isfile(path)]
    if not reasons:
        return []
    more = len(reasons) - UNPARSED_FILES_SHOWN
    return ["not checked: {} Python file{} that Python {}.{} cannot parse: {}{}".format(
        len(reasons), "" if len(reasons) == 1 else "s", *sys.version_info[:2],
        "; ".join("{} ({})".format(path, reason) for path, reason in reasons[:UNPARSED_FILES_SHOWN]), "; and {} more".format(more) if more > 0 else "")]


@contextlib.contextmanager
def fewer_collections():
    before = gc.get_threshold()
    gc.set_threshold(max(NEW_OBJECTS, before[0]) if before[0] else 0, *before[1:])   # 0: whoever calls has switched it off
    try:
        yield
    finally:
        gc.set_threshold(*before)


@fewer_collections()
def check_changed_files(changed_files, changed_lines_by_file, base_commit, findings, notes, blocking_only,
                        repository_index=None, paths=()):
    """All checks of the changed files; returns how many files were checked. repository_index: read already (step.py); paths: the folders and
    files the report is about (--path)."""
    forget_model()
    keep_branch(changed_lines_by_file, is_tree(base_commit))
    stale_guard_search["spent"] = 0
    unchecked_for_memory.clear()
    files_without_room.clear()
    changed_files = [path for path in changed_files if not os.path.islink(path)]   # its target is checked once
    python_code_files = [path for path in changed_files if is_python_code_file(path)]
    script_files = [path for path in changed_files if is_script_code_file(path)]
    silence_codes(find_silent_codes(base_commit, asked_codes), bool(python_code_files) or any(map(TEMPLATE_FILE_PATTERN.search, changed_files)),
                  find_silent_codes(base_commit) if asked_codes else None, any(path.endswith(".py") and is_test_file(path) for path in changed_files))
    if repository_index is None and (python_code_files or script_files):
        try:
            repository_index = read_repository_index(changed_lines_by_file, base_commit)
        except MemoryError:
            repository_index = None
        if repository_index is None:
            raise GitFailed("there is not enough memory to read the project")
    elif repository_index:
        repository_index.changed_lines_by_file = changed_lines_by_file
        repository_index.whole_project = is_tree(base_commit)
    unused_candidates, deferred_checks = [], []
    whole_checks = {} if blocking_only else {   # the check after an edit runs while the code is half written: a new function is not called yet. Copies: step.py
        name: check for name, check in (("copies", check_python_copies), ("constants", check_repeated_constants if python_code_files else None),
                                        ("leftovers", check_leftover_code)) if check is not None and is_wanted(check)}
    workers = Workers(list(whole_checks), python_code_files, changed_lines_by_file, base_commit, repository_index, blocking_only, paths)
    try:
        checked_file_count = check_files(changed_files, changed_lines_by_file, base_commit, repository_index, findings, unused_candidates,
                                         deferred_checks, workers)
        if not blocking_only:
            later, later_notes, told = FindingList(), [], set()   # their place in the report is after the first two, their work is done while those search
            workers.report_unused(unused_candidates, later, later_notes, told)
            run_check(check_dead_scripts, [path for path in script_files if path not in told], changed_lines_by_file,
                      lambda path: not read_base_version(base_commit, path), later)
            run_check(check_script_members, [path for path in script_files if path not in told], changed_lines_by_file, later)
            run_deferred_checks(deferred_checks, later)
            report_whole_check("copies", whole_checks, workers, findings, notes)
            run_check(check_short_copies, script_files, changed_lines_by_file, functools.partial(read_base_version, base_commit), findings)   # not what the copies told
            report_whole_check("constants", whole_checks, workers, findings, notes)
            add_found_findings(finding_data(later), findings)
            notes.extend(later_notes)
            report_whole_check("leftovers", whole_checks, workers, findings, notes)
    finally:
        workers.close()
    notes.extend(left_out_notes(workers))
    if not blocking_only:
        if not is_tree(base_commit):   # the whole project: no test of it is new
            run_check(check_test_copies, changed_lines_by_file, base_commit, findings, notes)
        if repository_has_python_tests():   # no test file at all: the ENDPOINT_TESTS list says nothing new
            run_check(check_denial_tests, changed_lines_by_file, findings, base_commit, repository_index)
            if repository_index is not None:
                repository_index.current_file = None   # set per file by check_denial_tests
            run_check(check_query_count_tests, changed_lines_by_file, findings, repository_index, base_commit)
        elif is_needed("NO_DENIAL_TEST") and in_memory(uses_django):
            notes.append("the project has no Python test: endpoints without a test of a refused access are not listed (ENDPOINT_TESTS)")
    # test files too: the project settings say which rules apply to them (per-file-ignores)
    python_files = [path for path in changed_files if path.endswith(".py") and not MIGRATION_FILE_PATTERN.search(path)]
    if python_files and asks_for("ruff "):
        check_python_with_ruff(python_files, changed_lines_by_file, base_commit, findings, notes, blocking_only)
    if python_code_files and not blocking_only and asks_for("wemake "):   # CHECK only: after an edit BLOCKING ones are shown
        check_python_with_wemake(python_files, changed_lines_by_file, findings, notes)
    if script_files and asks_for("eslint "):
        check_with_eslint(script_files, changed_lines_by_file, findings, notes, blocking_only)
    if asks_for(*SCRIPT_STANDARD_CODE_STARTS):
        checked_file_count += check_standard_scripts(changed_files, changed_lines_by_file, base_commit, findings, notes,
                                                     blocking_only)
    if not blocking_only:
        run_check(check_environment, changed_lines_by_file, base_commit, findings, notes)
        run_check(check_lost_arguments, changed_lines_by_file, base_commit, findings)
        run_check(check_lost_names, changed_lines_by_file, base_commit, findings)
        run_check(check_lost_imports, changed_lines_by_file, base_commit, findings)
        run_check(check_dotted_paths, changed_lines_by_file, base_commit, findings)
        run_check(check_open_api, changed_lines_by_file, base_commit, findings)
        run_check(check_utc_day, changed_lines_by_file, findings)
        unchecked = {*workers.left_out, *workers.broken}   # told already: to parse thousands of them again would take half a minute
        try:
            notes.extend(unparsed_python_notes([path for path in python_files if path not in unchecked and path not in unchecked_for_memory and path not in files_without_room], repository_index))
        except MemoryError:
            unchecked_for_memory.setdefault(".", set()).add("files that do not parse")
    if asks_for(*FILE_RULE_CODES):
        checked_file_count += sum(map(is_configuration_file, changed_files))
        if workers.is_big:   # these rules do not ask the model, and read thousands of files themselves
            forget_half_learned(repository_index)
            gc.collect()
        run_check(check_project_files, changed_lines_by_file, base_commit, findings, notes, blocking_only)
    short = list(short_memory_notes())
    notes.extend(short)
    tell_each_view_once(findings, repository_index)
    findings.remove_superseded(are_linters_told=not is_whole_project(base_commit) or asks_for_a_linter())
    keep_asked_codes(findings)
    findings.has_noted = findings.has_noted or bool(short)
    return checked_file_count
