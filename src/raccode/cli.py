"""Code review checks for the current branch: the command line, the report, the check after an edit.

Run from the root of the repository:
    raccode [--base <git ref> | --all] [--path <folder or file>] [--all-lines] [--no-django] [--only <codes>] [--output <file>]
        the report: lines the branch adds or changes (since the merge base with BASE_BRANCH or origin/HEAD,
        uncommitted and untracked files included); --all-lines checks whole changed files;
        --all reviews the whole project instead: nothing counts as new code, the findings of the linters are
        one note for each linter (--only ruff lists them);
        --path <folder or file> (may be repeated) reports only what stands there, as the code is now (--all) or, with
        --base, what the branch changed there; the whole project is still checked, so copies and callers outside of the folder count.
        --all and --path also work in a folder that is not in git: then only this folder is read;
        --only CODE[,CODE] runs only the checks of these codes;
        --output writes every line of the report to the file, in UTF-8.
    raccode --find <word or value> [...]
        existing functions, components, classes and constants (Python and JavaScript) whose name contains
        a word or whose value equals it: look here before writing a new function or constant.
    raccode --list-rules [--markdown]
        every code of the report: area, level, can a project turn it off, the ruff/wemake rule that overlaps,
        what it catches (data/review-rules-catalog.json; --markdown is docs/rules-reference.md).
    raccode --explain <CODE>
        one code: what it catches, why, an example, the fix, what it skips, how to turn it off.
    raccode --file <path> [--lines <first>-<last>,...] [--json]
        the check after an edit: only this file. BLOCKING findings, exit code 3 when there are any (REVIEW_ON_EDIT=off:
        only those of the project's own rules and of a hanging test); then notes, exit code 0: the edit wrote a copy
        of existing code and what else holds on unfinished work (step.py). The file is not touched; with RUFF_ON_EDIT=on
        a .py file of a project with ruff settings is first fixed (safe fixes only) and formatted with them, and
        what ruff could not fix is BLOCKING too. --lines: what the edit wrote. --json: a line per part.
    raccode --build-index
        reads the project into the caches the check after an edit needs; made to be started in the background (prepare.py).

Linter rules are not written here, the linters run on changed lines only:
  - ruff (version 0.4 or newer) of the project virtualenv (active one, .venv or venv in the repository root or in
    the Django folder) or from PATH, with the project settings only (ruff.toml, .ruff.toml or [tool.ruff] of
    pyproject.toml: rules, limits, per-file-ignores, # noqa), test files included; every finding is BLOCKING.
    No ruff settings: ruff does not run, one note;
  - flake8 with wemake-python-styleguide (project virtualenv or PATH) with the project settings (.flake8,
    setup.cfg, tox.ini): only its WPS rules, as CHECK, only when the project names wemake; a note when it is
    not installed;
  - ESLint from the frontend node_modules with the project's own ESLint config (no rules are added): messages
    on the changed lines, an "error" of the config is BLOCKING, a "warn" is CHECK; no config or no
    node_modules/eslint: one note.
For a function that existed before the branch, complexity, nesting, branches, returns, arguments and
statements (ruff C901, PLR1702, PLR0912, PLR0911, PLR0913, PLR0915; ESLint complexity and others) are reported
only when the branch made them worse.
Not checked here, because ruff or wemake-python-styleguide has the rule (the project runs them): short names
(WPS111), names that say nothing (WPS110), numbers without a name (WPS432, ruff PLR2004), nested conditional
expressions (WPS509), a broad except before a narrower built-in one (WPS448), list(queryset)[0] (ruff RUF015).
Own checks, because no linter has them (they need the rest of the repository, or they are about Django/DRF):
  - reuse: a literal that equals an existing constant (Python constants and choices, JavaScript constants,
    objects and enums; a Python number equal to a module constant or to a member of a related name), a new constant
    that repeats one;
  - copies: a Python function with the same logic as another one (local names may differ), a block of
    statements or of JavaScript code copied from another place, a new function or component whose name
    exists in another file, a new module function that names the same model constants and lookups as an
    existing one (it may select the same rows written differently); only copies the branch made are reported;
  - extra code: a new function, class or exported component that nothing in the repository uses (git grep);
  - Django ORM: queries, save() and HTTP calls inside loops, relations of the models (ForeignKey, related_name,
    ManyToMany) read in a loop over a queryset without select_related/prefetch_related, len() of a queryset,
    count() compared with 0 or 1, Celery tasks started inside transaction.atomic,
    filter/exclude/get/order_by of Model.objects on a field without a database index (not choices or boolean),
    a model @property/cached_property that runs a query read in a loop (QUERY_IN_PROPERTY), a number of an object
    changed in Python and saved together with another row without transaction.atomic or select_for_update
    (NO_TRANSACTION);
  - chains of services: a state saved after a guard on it and before an HTTP call or an e-mail
    (STATUS_BEFORE_EFFECT), an object loaded, an outside call, then save() of every field, or a model method
    that checks and saves self.status while a caller loads the object and waits on an outside call first (STALE_SAVE);
    a webhook, a retried Celery task or a stream consumer that adds a row, adds to a number or sends mail with no
    guard against a second delivery, an idempotency key cached only after the work (NON_IDEMPOTENT_HANDLER);
    a function whose positional parameters changed order while callers (.delay too) pass the old order, a dict
    sent to a queued task without the keys the task reads, a get_..._display() label sent to a task,
    a dict from in_bulk() looked up by a value read from Redis (TASK_CONTRACT);
    a flag like is_processing set to True
    and reset only after work that can fail, not in finally (FLAG_NOT_RESET); a cache write inside
    transaction.atomic (EXTERNAL_IN_TRANSACTION); a task, webhook or consumer that writes the state taken from the
    event without comparing it with the stored one (EVENT_ORDER), or adds to a number in Python and saves it in a
    task, webhook or signal receiver (COUNTER_RACE); a call of another module's function that writes rows, then more
    writes, outside one transaction.atomic (SPLIT_COMMITS);
  - threads: module or class state changed without a lock by a function run in threads or checked and then changed,
    self.x changed from its old value (+=) by a method that map() of a thread executor, its submit() in a loop or
    threads started in a loop run on one object (SHARED_STATE_WITHOUT_LOCK); a thread started at import or from a
    request handler, a non-daemon thread nobody joins, futures of submit() dropped or kept in a name nothing reads,
    a statement that throws away the result of concurrent.futures map(), a long-lived thread without
    close_old_connections (THREAD_LIFECYCLE);
  - DRF: a view whose serializer reads relations its queryset does not select_related/prefetch_related,
    queries in SerializerMethodField methods, new list views without pagination, new querysets of all
    objects without get_queryset, **request.data passed to a call, AllowAny or empty permission_classes,
    csrf_exempt, fields = "__all__" in serializers, DEBUG = True, an object of a model with an owner field read in
    a view by an id from the request without request.user (OBJECT_NOT_FILTERED), an owner field (user, owner,
    author, ...) a ModelSerializer lets the client write (WRITABLE_OWNER), new endpoints and no changed test that
    expects 403/404 (NO_DENIAL_TEST); a new list endpoint without a changed test that counts its queries
    (django_assert_num_queries, assertNumQueries, django-zeal) (NO_QUERY_COUNT_TEST);
  - secrets and logs: a key, token or password written as text (SECRET_LITERAL), request data or validated data
    written whole to a log or print (LOG_REQUEST_DATA);
  - functions the branch changed (callers found by git grep, only in the report): a parameter switch (True, False,
    None) read in a condition that no caller passes (OPTION_NEVER_PASSED), a validate_/check_ function that checks
    nothing (VALIDATOR_CHECKS_NOTHING), attributes of a model object set and never saved by the function or its
    callers (STATE_NOT_SAVED), a function of the base branch whose return kind changed (yield, annotation, list,
    tuple, dict, generator, queryset), with its callers (CHANGED_RETURN);
  - migrations: a new non-null field without a default, RunPython/RunSQL without reverse, operations that
    break the code still running during a deploy, "manage.py makemigrations --check";
  - templates: |safe, autoescape off, a POST form without csrf_token;
  - tests (pytest/unittest/Django, Jest/Vitest/Playwright): skip, skipif, xfail, skipTest, SkipTest, it.skip,
    it.skipIf, xit, .only and fit added by the branch: a red test made "green" without a fix;
  - JavaScript: dangerouslySetInnerHTML and innerHTML (when the React plugin is not configured), tokens in
    localStorage or sessionStorage.
Scripts: standards/script_standard.py.
A finding is skipped when its line or the line above has the comment "review-check: allow <CODE> <reason>", or when a mark names it
(false_findings.py). Where the exceptions of the base count (EXCEPTIONS_VARIABLE of runtime.py) such a comment on a line the branch added turns nothing off
(ALLOW_COMMENT). The report lists the reasons and other switches (noqa, eslint-disable, type: ignore, nosec) for the reviewer.
"# noqa: RVC061" (the number of the code, or its name) at the end of the line turns it off too, in new code as well.
The settings of the project: raccode.toml or [tool.raccode] of pyproject.toml (project_config.py), with
ignore = [codes], check = [codes made CHECK], per-file-ignores = {"<mask>" = [codes]}, reasons = {<code> = "..."}. A program that starts the checks may
pass the same keys and "rules" with {"code", "paths", "as", "reason", "decision"} (DECISIONS_FILE_VARIABLE of runtime.py). Security codes are only made CHECK.

The exit code of a report is 0, with findings too, and 4 when git failed and
nothing was checked (the first line says why). The index of the repository
(constants, names, shapes of code) is cached in .git/raccode-index.json, changed files are read again.
Settings from an environment variable or the settings of the project (project_config.py):
REVIEW_DJANGO_DIR and
REVIEW_FRONTEND_DIR (empty = found automatically), REVIEW_MAX_OUTPUT_LINES (80: blocking findings, logic, copies with leftovers and the rest get equal parts),
REVIEW_ON_EDIT (on by default) and RUFF_ON_EDIT (off by default), the --file mode,
BASE_BRANCH (git ref of the branch work starts from, empty = origin/HEAD, then origin/main).
"""
import argparse
import collections
import contextlib
import gc
import os
import shlex
import tempfile

from raccode.runtime import NOT_CHECKED_EXIT_CODE, checks_command, command_for_a_mark, offline, ops_areas
from raccode.output import ATTENTION, report_place, report_to
from raccode import prepare, step
from raccode.clones.api import cut_notes, strongest_likely
from raccode.clones.script import missing_packages
from raccode.core import (
    ALLOW_COMMENT_NOTE_START, BLOCKING, CHECK, FindingList, GitFailed, MIGRATION_FILE_PATTERN, MODELS_FILE_PATTERN,
    passed_decisions, where_to_decide, changes_the_config, code_of_number, number_of_code, SETTING_ON, TEMPLATE_FILE_PATTERN, add_allow_comments, allow_command,
    apply_allow_comments, apply_project_rules, changed_line_numbers, describe_project_rules, explain_rule,
    empty_tree, exceptions_commit, find_base_commit, find_check_switches, find_django_folder, hide_default_off, is_asked_by_name, take_noted, is_python_code_file, drop_excluded_twins, remember_exclusions,
    is_excluded, is_script_code_file, is_skipped_path, is_test_file, is_whole_project, list_changed_files, list_repository_code_files, list_rules,
    forget_git_answers, read_number_setting, read_project_rules, read_rules_catalog, read_setting, read_text, relative_path,
    ask_git, first_things_to_say, fetch_old_contents, refused_base_texts, FETCH_SECONDS_AFTER_AN_EDIT, remembered_git_answers, uncompared_text, files_not_here, run_git, is_at_paths, skipped_files_note, source_lines_of, tell_of_old_code, tells_of, untracked_files_note, use_utf8_output,
)
from raccode.syntax import parse_python
from raccode.index import RepositoryIndex
from raccode.rules.framework_ignores import join_ignored
from raccode.rules.argument_lost import join_lost_values
from raccode.rules.copies import join_override_hints
from raccode.rules.leftovers import join_switches
from raccode.rules.loop_queries import join_queries
from raccode.rules.needless_guard import join_defaults
from raccode.rules.old_folders import take_old_folders
from raccode.rules.namesake import join_switched_off
from raccode.rules.unused import join_unused_hints, refer_to_copies
from raccode.rules.unused_members import join_hooks
from raccode.foreign import leave_out_foreign
from raccode.rules.constants import join_declared_texts, join_same_names
from raccode.rules.tests import check_mock_recursion
from raccode.rules.migrations import check_missing_migrations
from raccode.rules.linters import (
    ESLINT_PARSE_NOTE_START, PROJECT_RUFF_NOTE_START, add_project_ruff_findings, check_project_rules, check_standard_scripts,
    fix_with_project_ruff, project_rules, project_ruff_command, script_standard_checks,
)
from raccode.files.kinds import is_configuration_file
from raccode.files.review import (
    NOT_CHECKED_NOTE_START, TOOL_ERROR_NOTE_START, check_project_files, has_blocking_file_rule,
)
from raccode.run import asked_codes, ask_for_codes, asks_for, asks_for_a_linter, check_changed_files, only_checks_of, run_check, short_memory_notes
from raccode.shared import forget_half_learned, memory_was_short
from raccode.source import has_room
from raccode.test_runs import CODES_OF_TEST_RUNS

MAXIMUM_FIND_RESULTS = 40
REPORT_ROOM = 300 << 20
MAXIMUM_HOOK_OUTPUT_LINES = 25
HOOK_EXIT_CODE_WITH_FINDINGS = 3

PROJECT_RUFF_CHANGED_NOTICE = ("The project ruff fixed or reformatted {}: read the file again before the next edit of it, "
                               "your copy of its text is old.")


def format_finding(finding):
    severity, file_path, line_number, code, message, fix_hint = finding
    rule = " Rule: {}.".format(finding.rule_id) if getattr(finding, "sub_rule", "") else ""
    fix = " Fix: {}.".format(fix_hint) if fix_hint else ""   # no advice where no change is proven
    return "  {}:{} [{}] {}{}{}".format(file_path, line_number, code, message, fix, rule)


def has_sub_rules(findings):
    return any(getattr(finding, "sub_rule", "") for finding in findings)


# These are printed after the other copies: the limit of lines cuts the least sure ones first
PRINTED_LAST = ("DUPLICATE_FUNCTION/whole-copy", "DUPLICATE_FUNCTION/script-copy")
# True, but whether one function is better than two is for the reader: they have a part of their own at the end
SIMILAR_CODE = {"DUPLICATE_FUNCTION/likely-copy", "DUPLICATE_FUNCTION/possible-copy"}
SIMILAR = "similar code"
SIMILAR_TITLE = "SIMILAR CODE (to check too, read it last; whether to join it is a matter of judgement; files that share the most stand first):"


def printing_order(finding):
    rule_id = getattr(finding, "rule_id", "")
    return PRINTED_LAST.index(rule_id) + 1 if rule_id in PRINTED_LAST else 0, finding[1], finding[2]


def lines_of_similar_code(findings):
    """[(line, is it a finding)]: what the same two files share stands together, under a line that names them; the files with
    several places come first, then by how much code they share."""
    groups = {}
    for finding in sorted(findings, key=printing_order):
        files, size = (finding.copied or ((finding[1], finding[1:3]), 0))[:2]   # not known: a group of its own
        groups.setdefault(files, []).append((size, finding))
    lines, has_groups = [], any(len(group) > 1 for group in groups.values())
    for files, group in sorted(groups.items(), key=lambda item: (len(item[1]) == 1, -sum(size for size, _finding in item[1]))):
        if len(group) > 1:
            lines.append(("  {} places {}:".format(len(group), "alike in {} and {}".format(*files) if len(files) > 1 else "of {} alike".format(*files)), False))
        elif has_groups:
            lines.append(("  Single places:", False))
            has_groups = False
        lines.extend((format_finding(finding), True) for _size, finding in group)
    return lines


# What is no copy of these stands with the logic and the access (LOGIC_AREAS of the catalogue) or with the rest: tests, scripts, configuration
COPIES = {"DUPLICATE_BLOCK", "DUPLICATE_CLASS", "DUPLICATE_CONSTANT", "DUPLICATE_FUNCTION", "DUPLICATE_TEST", "SIMILAR_FUNCTION", "SIMILAR_QUERY", "USE_EXISTING_CONSTANT"}
LEFTOVERS = {"ALREADY_CHECKED", "ALREADY_HANDLED", "DEAD_CHECK", "LEFT_BEHIND", "OPTION_NEVER_PASSED", "RESULT_NOT_READ", "UNUSED_NEW_CODE", "WRAPPER_CLASS", "WRAPPER_FUNCTION"}
LOGIC_AREAS = {"django", "drf", "python", "templates", "js/ts"}


def groups_to_check(findings):
    """[(name, findings)] in the order of the report."""
    groups, catalog = {name: [] for name in ("logic and access", "copies", "leftovers", "the rest", SIMILAR)}, read_rules_catalog()
    for finding in sorted(findings, key=printing_order):
        code = finding[3]
        groups[SIMILAR if getattr(finding, "rule_id", "") in SIMILAR_CODE else "copies" if code in COPIES else "leftovers" if code in LEFTOVERS else
               "logic and access" if catalog.get(code, {}).get("area") in LOGIC_AREAS else "the rest"].append(finding)
    return list(groups.items())


def shares(lines, sizes):
    """How many lines each group gets: equal parts; what a group does not need goes to the others."""
    if sum(sizes) <= lines:
        return list(sizes)
    given = [0] * len(sizes)
    while lines > 0:
        waiting = [number for number, size in enumerate(sizes) if given[number] < size]
        part = max(1, lines // len(waiting))
        for number in waiting:
            more = min(part, sizes[number] - given[number], lines)
            given[number] += more
            lines -= more
    return given


def shares_of_the_screen(lines, blocking, groups):
    """[lines for the blocking findings, for the logic, the copies, the leftovers, the rest, the similar code]: the copies, the leftovers
    and the similar code have one part together, of which the similar code gets what the two do not need. The line at the end of
    a cut list is not counted."""
    sizes = [blocking, *(len(items) for _name, items in groups)]
    if sum(sizes) <= lines:
        return sizes
    given = shares(max(lines, 1), [sizes[0], sizes[1], sizes[2] + sizes[3] + sizes[5], sizes[4]])
    copies, leftovers = shares(given[2], sizes[2:4])
    return [*given[:2], copies, leftovers, given[3], given[2] - copies - leftovers]


def print_review_report(findings, allowed_findings, switches, notes, base_reference, checked_file_count, max_output_lines,
                        rules=(), is_whole=False, paths=(), attention=()):
    blocking = sorted((item for item in findings.findings if item[0] == BLOCKING), key=lambda item: (item[1], item[2]))
    to_check = [item for item in findings.findings if item[0] == CHECK]
    scope = "files (whole project, not a branch: the code may be old)" if is_whole else "changed files (base {})".format(base_reference)
    if paths:
        scope = scope.replace("whole project", "all code of " + ", ".join(paths)) if is_whole else "{} of {}".format(scope, ", ".join(paths))
    similar_count = sum(getattr(item, "rule_id", "") in SIMILAR_CODE for item in to_check)
    print("Review checks: {} blocking, {} to check{}, in {} {}.".format(
        len(blocking), len(to_check), " ({} of them similar code)".format(similar_count) if similar_count else "", checked_file_count, scope))
    for text in attention:
        print(ATTENTION + text)
    groups = [(name, lines_of_similar_code(items) if name == SIMILAR else [(format_finding(item), True) for item in items]) for name, items in groups_to_check(to_check)]
    *checks, similar = groups
    titles = bool(blocking) + any(lines for _name, lines in checks) + bool(similar[1])
    blocking_share, *parts, similar_part = shares_of_the_screen(max_output_lines - 1 - 2 * titles, len(blocking), groups)
    blocking_title = "BLOCKING (a finding to check: old code may live with it for a reason, confirm each before a fix):" if is_whole \
        else "BLOCKING (confirm each, then fix before push):"
    for title, lists in ((blocking_title, [("", [(format_finding(item), True) for item in blocking], blocking_share)]),
                         ("CHECK (the reviewer decides; drop false positives with a reason):", [(name, lines, part) for (name, lines), part in zip(checks, parts)]),
                         (SIMILAR_TITLE, [(*similar, similar_part)])):
        if not any(lines for _name, lines, _part in lists):
            continue
        print("")
        print(title)
        for name, lines, part in lists:
            if 0 < part < len(lines) and not lines[part - 1][1]:
                part -= 1   # no title of a group without a place of it
            for line, _is_finding in lines[:part]:
                print(line)
            left = sum(is_finding for _line, is_finding in lines[part:])
            if left:
                print("  ... {}and {} more: fix the ones above, then run again (every line: --output FILE).".format(name and name + ": ", left))
    applied_rules = describe_project_rules(rules)
    if applied_rules:
        print("")
        print("Project rules (the settings of the project; the reviewer checks each decision):")
        for line in applied_rules:
            print(line)
    if allowed_findings or switches:
        print("")
        print("Checks turned off (the reviewer checks that each reason holds):")
        for finding in allowed_findings:
            allowed_by, reason = getattr(finding, "allowed_by", ""), getattr(finding, "allowed_reason", "")
            print("  {}:{} [{}] {}".format(finding[1], finding[2], finding[3], "allowed by a mark: " + reason
                                           if reason else "allowed by a comment" + (" ({})".format(allowed_by)
                                                                                     if allowed_by else "")))
        for switch in switches:
            print("  " + switch)
    if not findings.findings:
        print("No findings in the list, but the Notes name places to check by hand." if findings.has_noted else "No findings from the checks.")
    elif not command_for_a_mark("", ""):
        numbers = sorted({(finding[3], number_of_code(finding[3])) for finding in findings.findings if number_of_code(finding[3]) != finding[3]})
        print("")
        print("A code: {} --explain <CODE>. Turn it off: # noqa: <number> at the end of the line (// noqa: in JavaScript), or in the settings "
              "of the project: {}.{}".format(
                  checks_command(), where_to_decide(), " Numbers: {}.".format(", ".join(map(" ".join, numbers))) if numbers else ""))
    else:
        print("")
        if has_sub_rules(findings.findings):
            print('A code: {} --explain <CODE> or <CODE>/<sub-rule> (the id after "Rule:"; what it catches, '
                  'how to turn it off: {} turns off one form on one line, <CODE> every form, or {}).'.format(
                      checks_command(), allow_command("<CODE>/<sub-rule>", "<file>:<line>"), where_to_decide()))
        else:
            print('A code: {} --explain <CODE> (what it catches, how to turn it off: {} on one line, or {}).'.format(
                checks_command(), allow_command("<CODE>", "<file>:<line>"), where_to_decide()))
    for note in notes:
        print("Note: " + note)
    if max_output_lines == float("inf"):
        print("The report is complete: {} blocking and {} to check, no line was cut.".format(len(blocking), len(to_check)))


def run_review(arguments):
    """The report; its first line says when nothing was checked: without files or findings it would read like a clean project."""
    try:
        return review_changes(arguments)
    except GitFailed as error:
        print("Review checks: NOT CHECKED, no file was reviewed: {}".format(error))
        for text in () if arguments.all else refused_base_texts(arguments.base, find_base_commit(arguments.base)[1]):
            print(ATTENTION + text)
        return NOT_CHECKED_EXIT_CODE
    except MemoryError:
        pass
    memory_was_short()   # what the review held went with the error
    print("Review checks: NOT CHECKED, there is not enough memory for the report. Run it again where more memory is free.")
    return NOT_CHECKED_EXIT_CODE


def asked_scope(arguments):
    """The arguments that name what this run reviews, for a command that reviews the same."""
    return (["--all"] if arguments.all and not arguments.path else []) + (["--base", shlex.quote(arguments.base)] if arguments.base else []) + [
        part for path in arguments.path or () for part in ("--path", shlex.quote(os.path.abspath(path).replace(os.sep, "/")))] + (["--all-lines"] if arguments.all_lines else [])


def review_changes(arguments):
    base_commit, base_reference = find_base_commit(empty_tree() if arguments.all else arguments.base)
    is_whole = is_whole_project(base_commit)
    fetch_old_contents(base_commit)
    remember_exclusions(base_commit)
    changed_lines_by_file, skipped_reasons = {}, collections.Counter()
    listed = list_changed_files(base_commit, skipped_reasons)
    lacking = files_not_here(base_commit).intersection(listed) if base_commit and not is_whole and not arguments.all_lines else frozenset()
    if lacking and len(lacking) == len(listed):
        raise GitFailed(uncompared_text(lacking, base_commit))
    attention = first_things_to_say(arguments.base, base_commit, base_reference, lacking, arguments.path or ())
    for file_path in listed:
        if file_path in lacking:
            continue
        changed_lines = changed_line_numbers(base_commit, file_path, arguments.all_lines)
        if changed_lines:
            changed_lines_by_file[file_path] = changed_lines
    changed_files = sorted(changed_lines_by_file)
    findings, notes = FindingList(), ["a rule of the project is not applied, {}".format(error) for error in project_rules.load()[1]]
    if getattr(arguments, "outside_git", False):
        notes.append("the folder is not in git: only this folder was read, copies in other folders and calls from them are not seen, "
                     "and files that .gitignore of a parent folder leaves out are checked too")
    if skipped_files_note(skipped_reasons, is_whole):
        notes.append(skipped_files_note(skipped_reasons, is_whole))
    if not is_whole and untracked_files_note(changed_files):
        notes.append(untracked_files_note(changed_files))
    checked_file_count, is_short = 0, False
    try:
        checked_file_count = check_changed_files(changed_files, changed_lines_by_file, base_commit, findings, notes,
                                                 blocking_only=False, paths=arguments.path or ())
    except MemoryError:   # between two checks
        is_short = True
    if is_short:   # what is found so far is worth telling
        memory_was_short()
        notes.append("NOT FINISHED, there is not enough memory: only a part of the checks has run. Run it again where more memory is free")
        notes.extend(short_memory_notes())
    if not has_room(REPORT_ROOM):   # the checks have ended, what they learned of the project is of no more use
        forget_half_learned()
        gc.collect()
    script_files = sum(map(is_script_code_file, changed_files))
    if script_files and missing_packages() and not any(note.startswith("not checked: ") and " script files" in note for note in notes):
        notes.append("not checked: {} script files, not installed: {}".format(script_files, ", ".join(missing_packages())))
    django_folder = find_django_folder()
    models_changed = any(MODELS_FILE_PATTERN.search(path) for path in changed_files if is_python_code_file(path))
    if django_folder is not None and models_changed and not arguments.no_django and asks_for("MISSING_MIGRATION"):
        check_missing_migrations(django_folder, findings, notes)
    if arguments.path:
        findings.findings = [finding for finding in findings.findings if tells_of(finding, arguments.path)]
        checked_file_count = sum(is_at_paths(path, arguments.path) for path in changed_files)
    default_off_note = hide_default_off(findings, base_commit, notes)
    if asks_for("ALLOW_COMMENT") and not is_whole:
        add_allow_comments(findings, changed_lines_by_file)
    rules = read_project_rules(notes, exceptions_commit(base_commit))
    drop_excluded_twins(findings)
    apply_project_rules(findings, rules)
    rules_file = passed_decisions()[1] if passed_decisions()[1] in changed_lines_by_file else "" if is_whole else changes_the_config(base_commit)
    if rules_file and not is_whole and asks_for("PROJECT_RULES_CHANGED"):
        findings.add(CHECK, rules_file, 1, "PROJECT_RULES_CHANGED", "this branch changes the project review "
                     "rules: a rule turns findings off for the whole project.", "confirm each new rule with the team: "
                     "the reason holds and the decision is written down")
    allowed_findings = apply_allow_comments(findings, notes, {} if is_whole else changed_lines_by_file)
    findings.remove_copies_of_unused()
    leave_out_foreign(findings, notes)
    join_same_names(findings)
    join_ignored(findings)
    join_declared_texts(findings)
    join_defaults(findings)
    same_review = " ".join([checks_command(), *(["--all"] if is_whole and not arguments.path else asked_scope(arguments))])
    noted = take_noted(findings, base_commit, asked_codes, same_review)
    findings.keep_one_per_code()
    join_queries(findings)
    join_switches(findings)
    findings.collapse_endpoint_tests()
    join_hooks(findings)
    refer_to_copies(findings)
    folders = [] if any(is_asked_by_name(code, base_commit, asked_codes) for code in ("UNUSED_NEW_CODE", "DUPLICATE_FUNCTION")) else take_old_folders(
        findings, same_review + " --only UNUSED_NEW_CODE,DUPLICATE_FUNCTION")
    if not is_asked_by_name("UNUSED_NEW_CODE", base_commit, asked_codes):
        join_unused_hints(findings, is_whole, same_review + " --only UNUSED_NEW_CODE")
        join_switched_off(findings, is_whole, same_review + " --only UNUSED_NEW_CODE")
    if not is_asked_by_name("ARGUMENT_LOST", base_commit, asked_codes):
        join_lost_values(findings, is_whole, same_review + " --only ARGUMENT_LOST")
    if not is_asked_by_name("DUPLICATE_FUNCTION", base_commit, asked_codes):
        join_override_hints(findings, is_whole, same_review + " --only DUPLICATE_FUNCTION")
    if is_whole:
        tell_of_old_code(findings)
        if not arguments.path:
            findings.findings, cut = strongest_likely(findings.findings)
            notes.extend(cut_notes(len(cut)))
    findings.findings += folders
    if is_whole and not asks_for_a_linter():
        notes.extend(findings.take_linter_notes())
    notes.extend(noted)
    if default_off_note:
        notes.append(default_off_note)   # the last Note of the report
    most_lines = float("inf") if arguments.output else read_number_setting("REVIEW_MAX_OUTPUT_LINES", 80)
    print_review_report(findings, allowed_findings, find_check_switches(changed_lines_by_file), notes, base_reference,
                        checked_file_count, most_lines, rules, is_whole, arguments.path, attention)
    return 0


def check_test_edit(file_path, changed_lines, findings):
    """The test rule that runs after every edit of a Python test file, REVIEW_ON_EDIT off too: AST only, a second or
    less, and the mistake costs an hour when it is found at the review (a side_effect that calls the mock
    hangs the test). The rules of one project come from its team (PROJECT_RULE), not from here."""
    syntax_tree = parse_python(read_text(file_path))
    if syntax_tree is None:
        return
    check_mock_recursion(file_path, syntax_tree, changed_lines, findings)


def find_review_kind(file_path):
    """(the review checks look at this file, it is a script of the script standard)."""
    is_standard_script = bool(script_standard_checks.script_kind(file_path))
    is_checked_kind = (is_standard_script or is_python_code_file(file_path) or MIGRATION_FILE_PATTERN.search(file_path)
                       or TEMPLATE_FILE_PATTERN.search(file_path) or is_script_code_file(file_path)
                       or is_test_file(file_path) or is_configuration_file(file_path) and has_blocking_file_rule())
    return bool(is_checked_kind) and read_setting("REVIEW_ON_EDIT", SETTING_ON) == SETTING_ON, is_standard_script


def hook_notes(notes, with_findings):
    """The checks that did not run. The ESLint note goes only with findings, as before RUFF_ON_EDIT; the
    project ruff notes always."""
    note_starts = (PROJECT_RUFF_NOTE_START, NOT_CHECKED_NOTE_START, TOOL_ERROR_NOTE_START)
    if with_findings:
        note_starts += (ESLINT_PARSE_NOTE_START, ALLOW_COMMENT_NOTE_START)
    return ["Note: " + note for note in notes if note.startswith(note_starts)]


def run_hook(file_argument, edited_lines=None, as_json=False):
    """The check after an edit of one file: the project ruff fixes and formats it (RUFF_ON_EDIT), then BLOCKING
    findings on the changed lines (review checks, REVIEW_ON_EDIT, and what the project ruff could not fix), then notes:
    what else holds on unfinished work (step.py). edited_lines: the lines the edit wrote, None: not known.
    Exit code 3 with BLOCKING findings. Exit code 0 with output: notes."""
    file_path = relative_path(file_argument)
    if file_path.startswith("../") or is_skipped_path(file_path) or not os.path.isfile(file_path):
        return 0
    findings, notes, answer = FindingList(), [], step.Answer(as_json)
    ruff_command = project_ruff_command(file_path)
    is_reviewed, is_standard_script = find_review_kind(file_path)
    is_python_test = file_path.endswith(".py") and is_test_file(file_path)
    has_project_rule = any(project_rules.applies(check, file_path) for check in project_rules.load()[0])
    if not (is_reviewed or ruff_command or is_python_test or has_project_rule):
        return 0
    base_commit, _ = find_base_commit("")
    remember_exclusions(base_commit)
    if is_excluded(file_path):
        return 0
    text_before = read_text(file_path) if ruff_command else ""
    if ruff_command and fix_with_project_ruff(ruff_command, file_path, base_commit, notes):
        forget_git_answers()
        edited_lines = step.moved_lines(edited_lines, source_lines_of(text_before), source_lines_of(read_text(file_path)))
        answer.tell("format", notice=PROJECT_RUFF_CHANGED_NOTICE.format(file_path))
    fetch_old_contents(base_commit, FETCH_SECONDS_AFTER_AN_EDIT, file_path)
    changed_lines = changed_line_numbers(base_commit, file_path, False)
    unchecked = ""
    if changed_lines and is_reviewed:
        if is_standard_script:
            check_standard_scripts([file_path], {file_path: changed_lines}, base_commit, findings, notes, blocking_only=True)
            run_check(check_project_files, {file_path: changed_lines}, base_commit, findings, notes, True)
        else:
            index = None
            if is_python_code_file(file_path) or is_script_code_file(file_path):
                index, unchecked = step.project_index(file_path)
            with only_checks_of(step.codes_of_a_step(has_index=not unchecked)):
                check_changed_files([file_path], {file_path: changed_lines}, base_commit, findings, notes, True, index)
        add_allow_comments(findings, {file_path: changed_lines})
    elif changed_lines and (is_python_test or has_project_rule):
        if is_python_test:
            check_test_edit(file_path, changed_lines, findings)
        check_project_rules(file_path, changed_lines, findings)
        add_allow_comments(findings, {file_path: changed_lines})
    if changed_lines and ruff_command:
        add_project_ruff_findings(ruff_command, file_path, changed_lines, findings, notes)
        findings.remove_superseded()   # an own code with a ruff analog stays silent where ruff reported the line
    hide_default_off(findings, base_commit, notes)   # the check after an edit prints no Note: what is shown is fixed
    apply_project_rules(findings, read_project_rules(notes, base_commit))
    crashed = step.crashed_checks(findings)
    places = step.edited_places(file_path, edited_lines, changed_lines or set())
    findings.findings = [finding for part in step.split_findings(findings, base_commit, notes, places) for finding in part]
    apply_allow_comments(findings, notes, {file_path: changed_lines or set()})
    findings.keep_one_per_code()
    blocking, told = step.split_findings(findings, base_commit, notes, places)
    answer.tell("rules", problem=hook_problem_text(blocking, file_path, is_standard_script),
                notice="\n".join(hook_notes(notes, with_findings=bool(blocking))), notes=step.rule_notes(told),
                unchecked=unchecked, crashed=crashed)
    if changed_lines and is_reviewed and is_python_code_file(file_path):
        copies, told, unchecked = step.step_copies(file_path, base_commit, edited_lines, changed_lines)
        answer.tell("copies", problem=hook_problem_text(copies, file_path, False), notes=told, unchecked=unchecked)
        blocking += copies
    if not as_json:
        answer.print_text()
    return HOOK_EXIT_CODE_WITH_FINDINGS if blocking else 0


def hook_problem_text(blocking, file_path, is_standard_script):
    """What to fix now; "" without findings."""
    if not blocking:
        return ""
    title = "Script standard checks" if is_standard_script else "Review checks"
    lines = ["{} of {} (changed lines only), fix them now:".format(title, file_path)]
    lines += [format_finding(finding) for finding in sorted(blocking, key=lambda item: item[2])[:MAXIMUM_HOOK_OUTPUT_LINES]]
    if len(blocking) > MAXIMUM_HOOK_OUTPUT_LINES:
        lines.append("  ... and {} more.".format(len(blocking) - MAXIMUM_HOOK_OUTPUT_LINES))
    lines.append("A finding that is wrong for this line: {}. The reviewer checks the reason.".format(
        allow_comment_hint(file_path, has_sub_rules(blocking))))
    return "\n".join(lines)


def allow_comment_hint(file_path, with_sub_rule=False):
    """How to keep a wrong finding out: the command of the program that starts the checks, without one a comment.
    With a finding of a sub-rule: <CODE>/<sub-rule> (the id after "Rule:") turns off that form, <CODE> every form."""
    place = file_path + ":<line>"
    command = allow_command("<CODE>", place)
    hint = "run `{}` with the line of the finding; never write a review-check comment in the code".format(command) \
        if command_for_a_mark("<CODE>", place) else command
    if with_sub_rule:
        hint += ' (<CODE>/<sub-rule>, the id after "Rule:", turns off that form only; <CODE> every form)'
    return hint


def value_matches(value, word):
    if isinstance(value, str):
        return value == word
    try:
        return float(word) == float(value)
    except ValueError:
        return False
    except OverflowError:   # a whole number above 1.8e308
        return word == str(value)


def run_find(words):
    repository_index = RepositoryIndex(list_repository_code_files())
    printed_count = 0
    print("Existing code for: {} (tests and migrations are not included)".format(", ".join(words)))
    for file_path in sorted(repository_index.entries_by_file):
        entry = repository_index.entries_by_file[file_path]
        lines = []
        for kind, qualified_name, line_number, signature, docstring in entry["symbols"]:
            if any(word.lower() in qualified_name.lower() for word in words):
                owner = qualified_name.rsplit(".", 1)[0] + "." if kind == "def" and "." in qualified_name else ""
                comment = "  # " + docstring if docstring else ""
                lines.append((line_number, "{} {}{}{}".format(kind, owner, signature, comment)))
        for name, line_number, value in entry["constants"]:
            if any(word.lower() in name.lower() or value_matches(value, word) for word in words):
                lines.append((line_number, "{} = {!r}".format(name, value)))
        for line_number, text in sorted(lines):
            if printed_count >= MAXIMUM_FIND_RESULTS:
                print("  ... more results: use more exact words.")
                return 0
            print("  {}:{}  {}".format(file_path, line_number, text))
            printed_count += 1
    if printed_count == 0:
        print("  nothing found: also grep for synonyms (get/fetch/load, calc/compute, check/validate) before writing new code.")
    return 0


OTHER_COMMANDS = ("Other commands, each with --help of its own: tests (runs the tests: which changed code do they not check), graph (who calls, reads or writes a "
                  "definition), clones (all copies of a project), script-standard ({}), project-rules (checks a file with rules of one project).")


def main(command_line=None):
    use_utf8_output()
    argument_parser = argparse.ArgumentParser(prog=os.path.basename(checks_command()), description="Code review checks of the branch changes.", epilog=OTHER_COMMANDS.format(
        "whole scripts: PowerShell, bash, Ansible" if ops_areas() else "whole bash scripts"))
    argument_parser.add_argument("--base", default="", help="git reference to compare with (default: setting BASE_BRANCH, then origin/HEAD, origin/main)")
    argument_parser.add_argument("--all", action="store_true", help="review the whole project, not a branch: nothing counts as new code")
    argument_parser.add_argument("--path", action="append", metavar="FOLDER", help="report only this folder or file (may be repeated): "
                                 "the code as it is now, with --base what the branch changed there")
    argument_parser.add_argument("--all-lines", action="store_true", help="check whole changed files, not only changed lines")
    argument_parser.add_argument("--no-django", action="store_true", help="skip manage.py makemigrations --check")
    argument_parser.add_argument("--only", metavar="CODE[,CODE]", help="run only the checks of these codes (or ruff, "
                                 "wemake, eslint) and report nothing else")
    argument_parser.add_argument("--output", metavar="FILE", help="write every line of the report to this file, in UTF-8")
    argument_parser.add_argument("--file", help="the check after an edit: one file, exit code 3 on blocking findings")
    argument_parser.add_argument("--lines", metavar="FIRST-LAST,...", help="with --file: the lines the edit wrote")
    argument_parser.add_argument("--json", action="store_true", help="with --file: one JSON object per finished part")
    argument_parser.add_argument("--build-index", action="store_true", help="read the project into the caches that --file "
                                 "needs, in the background: no output, low priority, one process for a project")
    argument_parser.add_argument("--find", nargs="+", metavar="WORD", help="list existing functions, classes and constants")
    argument_parser.add_argument("--list-rules", action="store_true", help="every code of the report")
    argument_parser.add_argument("--markdown", action="store_true", help="with --list-rules: docs/rules-reference.md")
    argument_parser.add_argument("--explain", metavar="CODE", help="what a code catches and how to turn it off")
    arguments = argument_parser.parse_args(command_line)
    if arguments.only is not None and (arguments.file or arguments.find or arguments.list_rules or arguments.explain):
        argument_parser.error("--only is for the report, not for --file, --find, --list-rules or --explain")
    if arguments.all and (arguments.base or arguments.file or arguments.find or arguments.build_index):
        argument_parser.error("--all is the report of the whole project, not for --base, --file, --find or --build-index")
    if arguments.path:
        if arguments.file or arguments.find or arguments.build_index or arguments.list_rules or arguments.explain:
            argument_parser.error("--path is for the report, not for --file, --find, --build-index, --list-rules or --explain")
        missing = [path for path in arguments.path if not os.path.exists(path)]
        if missing:
            argument_parser.error("--path: no such folder or file: {}".format(", ".join(missing)))
        arguments.path = [os.path.realpath(path) for path in arguments.path]
        arguments.all = not arguments.base
    if arguments.output:
        if arguments.file or arguments.find or arguments.build_index or arguments.list_rules or arguments.explain:
            argument_parser.error("--output is for the report, not for --file, --find, --build-index, --list-rules or --explain")
        arguments.output = report_place(argument_parser, arguments.output)
    if arguments.list_rules:
        return list_rules(arguments.markdown)
    if arguments.explain:
        return explain_rule(arguments.explain)
    ask_for_codes(())   # what an earlier call in this process asked for
    if arguments.only is not None:
        codes = [code_of_number(code.strip()) for code in arguments.only.split(",") if code.strip()]
        if not codes:
            argument_parser.error("--only names no code (all codes: --list-rules)")
        unknown_codes = ask_for_codes(codes)
        if unknown_codes:
            argument_parser.error("--only: no such code: {} (all codes: --list-rules)".format(", ".join(unknown_codes)))
        codes_of_test_runs = sorted(CODES_OF_TEST_RUNS.intersection(codes))
        if codes_of_test_runs:   # "0 findings" would say that all is well
            argument_parser.error("--only: {} come from a run of the tests: raccode tests".format(", ".join(codes_of_test_runs)))

    file_argument = os.path.realpath(arguments.file) if arguments.file else None   # git reports the resolved top level
    start_folder = os.path.dirname(file_argument) if file_argument else os.getcwd()
    if arguments.path:      # not the current folder: outside of git that may be the home folder or the whole disk
        start_folder = arguments.path[0] if os.path.isdir(arguments.path[0]) else os.path.dirname(arguments.path[0])
    if file_argument and not os.path.isdir(start_folder):
        return 0
    with offline(), remembered_git_answers():
        if arguments.all and run_git(["rev-parse", "--show-toplevel"], working_folder=start_folder) is None:
            arguments.outside_git = True
            with repository_for(start_folder):
                return review_repository(arguments, file_argument, start_folder)
        return review_repository(arguments, file_argument, start_folder)


def is_inside(path, folder):
    return os.path.normcase(path) == os.path.normcase(folder) or os.path.normcase(path).startswith(
        os.path.normcase(os.path.join(folder, "")))


@contextlib.contextmanager
def repository_for(folder):
    """A folder that is not in git: an empty repository outside of it for this run, nothing is written into the folder."""
    with tempfile.TemporaryDirectory(prefix="raccode-", ignore_cleanup_errors=True) as place:
        names = {"GIT_DIR": os.path.join(place, "git"), "GIT_WORK_TREE": os.path.realpath(folder)}
        before = {name: os.environ.get(name) for name in names}
        run_git(["init", "--quiet", "--bare", names["GIT_DIR"]], working_folder=place)
        os.environ.update(names)
        forget_git_answers()
        try:
            yield
        finally:
            for name, value in before.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value
            forget_git_answers()


def has_git_folder(folder):
    """This folder or one above holds a .git: git that finds no repository there has failed, whatever its message says in the language of the person."""
    folder = os.path.realpath(folder)
    return os.path.exists(os.path.join(folder, ".git")) or os.path.dirname(folder) != folder and has_git_folder(os.path.dirname(folder))


def review_repository(arguments, file_argument, start_folder):
    """The report, the check after an edit or the search in the repository of start_folder."""
    repository_root = run_git(["rev-parse", "--show-toplevel"], working_folder=start_folder)
    if arguments.path and repository_root is not None:
        root = os.path.realpath(repository_root.strip())
        outside = [path for path in arguments.path if not is_inside(path, root)]
        if outside:
            print("Review checks: not in the repository {}: {}.".format(root, ", ".join(outside)))
            return 2
        arguments.path = [os.path.relpath(path, root).replace(os.sep, "/") for path in arguments.path]
    if repository_root is None:
        if not file_argument and has_git_folder(start_folder):
            print("Review checks: NOT CHECKED, git cannot read this repository: {}".format(ask_git(["rev-parse", "--show-toplevel"], start_folder)[1][:500]))
            return NOT_CHECKED_EXIT_CODE
        if not file_argument:
            print("Review checks: not a git repository, run from the work repository root.")
        return 0
    os.chdir(repository_root.strip())
    if file_argument:
        try:
            return run_hook(file_argument, step.parse_lines(arguments.lines), arguments.json)
        except GitFailed as error:
            answer = step.Answer(arguments.json)
            answer.tell("rules", unchecked=str(error))
            if not arguments.json:
                answer.print_text()
            return 0
    if arguments.build_index:
        return prepare.main()
    if arguments.find:
        try:
            return run_find(arguments.find)
        except GitFailed as error:
            print("Existing code: NOT SEARCHED: {}".format(error))
            return NOT_CHECKED_EXIT_CODE
    if arguments.output:
        with report_to(arguments.output, with_summary=True):
            return run_review(arguments)
    return run_review(arguments)
