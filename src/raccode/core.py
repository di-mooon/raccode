"""Settings, processes and git, files of the review, findings, allow marks, the rules catalog and the project rules."""
import ast
import codecs
import collections.abc
import concurrent.futures
import contextlib
import difflib
import fnmatch
import functools
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from raccode import project_config
from raccode.diffs import PREFIXES, batch_contents, hunks, plain_names
from raccode.processes import holds_a_lock
from raccode.former_names import present_code
from raccode.false_findings import false_findings, is_at, problems_of_marks
from raccode.runtime import (
    DECISIONS_FILE_VARIABLE, DEFAULTS_FILE_VARIABLE, PACKAGE_FOLDER, PARTIAL_CLONE, SETTINGS_FILE_VARIABLE, are_exceptions_of_the_base,
    checks_command, command_for_a_mark, environment_for_one_fetch, ops_areas, passed_python, passed_file, problems_of_passed_files,
)
from raccode.own_report import find_reports, reports, without_reports

# migrations/test_upgrade.py and conftest.py are the tests of migrations, not migrations
ENCODING_LINE_PATTERN = re.compile(rb"(?:[ \t\f]*(?:#[^\r\n]*)?(?:\r\n?|\n))?[ \t\f]*#[^\r\n]*?coding[:=][ \t]*([-\w.]+)")   # as Python reads it: one of the first two lines
MIGRATION_FILE_PATTERN = re.compile(r"(^|/)migrations/(?!test_|conftest\.py$)[^/]+\.py$")
REVISION_PATTERN = re.compile(rb"(?ms)(?=.*^revision\b[^=\n]*=(?!=))(?=.*^down_revision\b[^=\n]*=(?!=))")   # a migration of alembic, in any folder
SKIPPED_FOLDER_PATTERN = re.compile(
    r"(^|/)(node_modules|\.venv|venv|env|static|dist|build|coverage|\.git|__pycache__|third_party|third-party|3rdparty"
    r"|lib(?:64)?/python\d\.\d+)/")   # the last one: Python itself, installed into the repository
# a folder named build/ holds the project's code when the file is a source no build writes: .py outside the
# setuptools copies (build/lib/, build/bdist.*), .ts/.tsx (a build writes .js): server/features/build/ can be a package.
BUILD_FOLDER_PATTERN = re.compile(r"(^|/)build/")
BUILD_SOURCE_FILE_PATTERN = re.compile(r"\.(py|ts|tsx)$")
SETUPTOOLS_BUILD_PATTERN = re.compile(r"(^|/)build/(lib[^/]*|bdist[^/]*)/")
VENDOR_FOLDER_PATTERN = re.compile(r"(^|/)vendor/")
COPIED_PACKAGE_FOLDER_PATTERN = re.compile(r"(^|/)(?:_vendor(ed)?|lib(?:64)?/python\d(?:\.\d+)?)/")   # the standard library in the tree too
VENDORED_FILE_PATTERN = re.compile(r"\.(js|mjs|cjs|jsx|ts|tsx|css|scss|less)$")
# a library file named with its version (prettify-1.0.js, chartlib_4.8.0.js, jquery-3.7.1.min.js)
VERSIONED_LIBRARY_PATTERN = re.compile(r"(^|/)[A-Za-z][\w.]*?[-_.]v?\d+\.\d+(?:\.\d+)?(?:[-.]min)?\.(?:js|css)$")
# the license banner a library keeps at the top of its file (/*! Font Awesome Free 5.13.0 ... License - https://...)
LIBRARY_BANNER_PATTERN = re.compile(rb"\A\s*/\*!|@license\b|\bLicen[cs]e\s*[-:]\s*https?://")
TEMPLATE_FILE_PATTERN = re.compile(r"(^|/)templates/.+\.(html|txt|xml)$")
SCRIPT_FILE_PATTERN = re.compile(r"\.(js|jsx|ts|tsx|mjs|cjs)$")
SCRIPT_SKIPPED_FILE_PATTERN = re.compile(
    r"[.-](test|spec|stories|mocks?)\.[jt]sx?$|(^|/)(__tests__|__mocks__)/|\.d\.ts$|\.min\.js$|(^|/)[^/]*\.config\.[cm]?[jt]s$")
TEST_FILE_PATTERN = re.compile(r"((^|/)(unit)?tests?/.+|(^|/)tests|(^|/)tests?_[^/]*|_tests?|(^|/)conftest)\.py$"
                               r"|\.(test|spec|cy)\.[cm]?[jt]sx?$|(^|/)__tests__/.+\.[cm]?[jt]sx?$")
# Names of tests and of product code: a folder admin_tests or lab_tests, test.py, factories.py. What the file imports and
# whether the folder is a Django app of its own decides (is_test_by_content).
MAYBE_TEST_FILE_PATTERN = re.compile(r"(^|/)(test|factories)\.py$|(^|/)[^/]*_tests?/.+\.py$")
TEST_FOLDER_PATTERN = re.compile(r"^(?:.*/)?[^/]*_tests?(?=/)")
TEST_IMPORT_PATTERN = re.compile(
    r"^[ \t]*(?:from|import)[ \t]+(?:unittest|pytest|factory|model_bakery|mixer|hypothesis|django\.test|rest_framework\.test|"
    r"fastapi\.testclient|starlette\.testclient)\b|^[ \t]*from[ \t]+django[ \t]+import[ \t][^\n]*\btest\b", re.M)
APP_PARTS = ("apps.py", "models.py", "urls.py", "views.py", "migrations")
COMMENT_LINE_STARTS = ("#", "//", "/*", "*")
IMPORT_LINE_STARTS = ("import ", "from ")
MODELS_FILE_PATTERN = re.compile(r"(^|/)models(/|\.py$)")
ALLOW_COMMENT_PATTERN = re.compile(r"review-check:\s*allow\s+([\w\-,/]+)\s+\S")
# "# noqa: SIM115, E501": the author turned off these linter rules on the line; an own code whose catalog "analog" names
# one of them (CONTEXT_MANAGER and ruff SIM115) is the same problem, turned off the same way. A bare "# noqa" names none.
# A code of this package is named by its number (RVC061) or its name; a name makes flake8 turn off all of its rules there.
NOQA_CODE = r"[A-Z][A-Z0-9_]*(?:/[a-z][a-z0-9-]*)?\b"
NOQA_CODES_PATTERN = re.compile(r"(?:#|//|/\*|<!--|\{#|--)\s*noqa:\s*(" + NOQA_CODE + r"(?:\s*,\s*" + NOQA_CODE + ")*)")
CODE_NUMBER_PATTERN = re.compile(r"\A(RVC\d{3})(/[a-z][a-z0-9-]*)?\Z")
# What else such a comment line holds that is no reason: more codes and the switches of other tools
SWITCH_TEXT_PATTERN = re.compile(r"\b[A-Z]+[0-9]+\b|\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b|type:\s*ignore(\[[^\]]*\])?|\bnosec\b|(pylint|pyright|mypy|ruff|fmt):\s*[\w-]+"
                                 r"(=[\w,-]+)?|pragma:\s*no\s*cover|\bnoqa\b")
# A comment before the noqa of the line; a "#" inside of a string has a quote after it
COMMENT_BEFORE_PATTERN = re.compile(r"(?:^|\s)#([^\"']*)$")
# A silent noqa hides a real defect too often here: without a reason it makes the finding a CHECK and does not turn it off
NOQA_NEEDS_REASON = {"HTTP_WITHOUT_TIMEOUT": ("S113", "add timeout= or write why none is needed")}
# A sub-rule of an own code: QUERY_IN_LOOP/get-per-row (one form of the code, its own fix or its own false positives).
# The upper case code keeps it apart from eslint rules (react/no-danger).
SUB_RULE_PATTERN = re.compile(r"\A([A-Z][A-Z0-9_]{2,})/([a-z][a-z0-9-]*)\Z")
CHECK_SWITCH_PATTERN = re.compile(
    r"(?:#|//|/\*|<!--|\{#|--)\s*noqa|eslint-disable|review-check:\s*allow|#\s*type:\s*ignore|#\s*nosec|@ts-ignore|@ts-expect-error"
    r"|@ts-nocheck|pragma:\s*no\s*cover")
SWITCH_WORDS = ("noqa", "eslint-disable", "review-check:", "ignore", "nosec", "@ts-", "pragma:")   # a line of CHECK_SWITCH_PATTERN holds one of them
VIRTUALENV_FOLDER_NAMES = (".venv", "venv")
SUBPROCESS_TIME_LIMIT_SECONDS = 180
# at most this many programs at once (greps started ahead and the main thread): waiting for a slot is not part of the
# time limit, so a grep of a large repository does not run out of its 180 seconds beside four others
PROCESS_SLOTS = threading.BoundedSemaphore(4)

# Project ruff after each edit (RUFF_ON_EDIT): fixes and format with the project settings
SETTING_ON, SETTING_OFF = "on", "off"
SETTING_REPORT, SETTING_BLOCK = "report", "block"   # a check under an off/report/block setting

BLOCKING = "BLOCKING"
CHECK = "CHECK"


def use_utf8_output():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def read_setting(name, default_value):
    """The first that names the setting: the environment variable, the settings of this machine (SETTINGS_FILE_VARIABLE), those of the
    project (project_config.py), the defaults of the program that starts the checks (DEFAULTS_FILE_VARIABLE)."""
    own_config = project_config.setting_in(name, configs_on_disk(), are_exceptions_of_the_base())
    for value in (os.environ.get(name), passed_file(SETTINGS_FILE_VARIABLE)[0].get(name), own_config, passed_file(DEFAULTS_FILE_VARIABLE)[0].get(name)):
        if value not in (None, ""):
            return str(value)
    return default_value


def own_file_text(name):
    return read_text(name) if os.path.isfile(name) else None


def configs_on_disk():
    """The settings files of the project (project_config.py); outside of git also those of the folders above."""
    root = os.getcwd()
    found = project_config.read_configs(own_file_text, project_config.folders_with_settings(root))
    return found if os.path.exists(".git") else found + project_config.configs_above(root)


def read_number_setting(name, default_value):
    try:
        return int(read_setting(name, str(default_value)))
    except ValueError:
        return default_value


def read_list_setting(name, default_value):
    return [item.strip() for item in read_setting(name, default_value).split(",") if item.strip()]


DOUBTED = "Read before you believe it"   # how the text of a finding begins that is a question, not a claim
KEPT_TO_USERS = " give out rows that the project keeps to their users: "
LIMIT_IN_TEXT = re.compile(re.escape(KEPT_TO_USERS) + r"[^()]*\(([^():]+):(\d+)(, .*?)\);")   # Shop (shop/views.py:12, narrowed by get()): the endpoint does it itself
LIMITED = "limit: "
ENDPOINT_TEST_CODES = ("NO_DENIAL_TEST", "NO_QUERY_COUNT_TEST")   # printed as one ENDPOINT_TESTS line

# The BLOCKING gate: a code right in fewer than 80 % of its labeled findings (right/labeled) is
# printed as CHECK, the reviewer decides. Codes with no labels keep their severity.
CHECK_ONLY_CODES = {
    "ASYNC_MISUSE",             # 0 of 5
    "BLOCKING_IN_ASYNC/sync-orm-call",   # an ORM of coroutines, or an objects of the project itself, looks the same
    "CONTEXT_MANAGER",          # 9 of 48
    "DRF_N_PLUS_ONE",           # 58 of 139
    "DUPLICATE_BLOCK",          # 153 of 372
    "DUPLICATE_CONSTANT",       # 36 of 330
    "DUPLICATE_FUNCTION",       # 116 of 291
    "ERROR_LOST_CAUSE",         # 7 of 31
    "HTTP_WITHOUT_TIMEOUT/stdlib-client",  # 10 of 12
    "HTTP_WITHOUT_TIMEOUT/stdlib-unattended",   # 18 of 23, on branches 3 of 4
    "HTTP_WITHOUT_TIMEOUT/urlopen-call",        # 35 of 68, on branches 0 of 3
    "HTTP_WITHOUT_TIMEOUT/urlopen-unattended",  # 25 of 35, on branches 3 of 5
    "LOG_REQUEST_DATA",         # 13 of 26, independent reader
    "MASS_ASSIGNMENT",          # 1 of 13
    "MIGRATION_NOT_NULL",       # 0 of 54
    "MOCK_RECURSION",           # 2 of 3
    "N_PLUS_ONE",               # 44 of 137
    "NO_CSRF_TOKEN",            # 0 of 18
    "NO_QUERY_COUNT_TEST",      # 1 of 31
    "NO_TRANSACTION",           # 14 of 27
    "OBJECT_NOT_FILTERED",      # 12 of 43 on projects it was not written on
    "PS_AD_ALL_PROPERTIES",     # 3 of 5
    "PS_DISABLED_PROTECTION/certificate-check-off",  # 12 of 14
    "PS_DISABLED_PROTECTION/defender-off",           # 1 of 2
    "PS_DISABLED_PROTECTION/firewall-off",           # 0 of 1
    "PS_DISABLED_PROTECTION/winrm-unencrypted",      # 1 of 3
    "PS_HTTP_DOWNLOAD",         # 21 of 26
    "PS_UNPINNED_INSTALL/gallery-module",            # 11 of 15
    "QUERY_IN_LOOP",            # 59 of 219
    "QUERY_IN_PROPERTY",        # 10 of 68
    "SECRET_LITERAL",           # 4 of 45
    "STATE_NOT_SAVED",          # 0 of 41
    "TEST_SKIPPED",             # 14 of 112
    "UNBOUNDED_RETRY",          # 5 of 27
    "USE_EXISTING_CONSTANT",    # 74 of 420
    "WRITABLE_OWNER",           # 4 of 37
    "XSS",                      # 19 of 221
}


# Code that repeats code the project already has (the MRs grew too big). DUPLICATES_GATE report (default): they are CHECK
# or off, as the other codes. block: these codes are BLOCKING on the changed lines, also the ones off by default and in
# CHECK_ONLY_CODES; the reviewer merges the copy into the existing code or rejects the finding with the reason.
DUPLICATE_CODES = ("DUPLICATE_FUNCTION", "DUPLICATE_CLASS", "SIMILAR_FUNCTION", "DUPLICATE_BLOCK")
# Of a repeated constant only the form that was right in every read finding blocks: the field is declared with the names.
# The others are right in 70 to 90 %, or off by default.
BLOCKING_COPIES = ("USE_EXISTING_CONSTANT/declared-field",)
# The gate leaves these on CHECK. Two trees deployed apart have no module both can import: to merge the copy is a decision
# of the team, not a fix of the branch. Copies that are not sure (whole-copy, likely-copy) are for a reader to decide, and
# so is a method that repeats the one it overrides: too few of them were read to block a branch.
COPIES_THAT_NEVER_BLOCK = (
    "DUPLICATE_FUNCTION/separate-packages",
    "DUPLICATE_FUNCTION/override",
    "DUPLICATE_FUNCTION/override-hint",
    "DUPLICATE_FUNCTION/whole-copy",
    "DUPLICATE_FUNCTION/short-copy",
    "DUPLICATE_FUNCTION/short-copy-hint",
    "DUPLICATE_FUNCTION/possible-copy",
    "DUPLICATE_FUNCTION/likely-copy",
    "DUPLICATE_FUNCTION/proven-script-copy",
    "DUPLICATE_FUNCTION/script-copy",
    "DUPLICATE_FUNCTION/likely-script-copy",
    "DUPLICATE_FUNCTION/same-script-type",
    "DUPLICATE_FUNCTION/short-script-copy",
    "DUPLICATE_BLOCK/twice-in-function",
    "USE_EXISTING_CONSTANT/declared-field",
    "USE_EXISTING_CONSTANT/declared-script-place",
    "USE_EXISTING_CONSTANT/same-script-place",
    "USE_EXISTING_CONSTANT/script-written-by-name",
    "DUPLICATE_CONSTANT/same-script-values",
)
DUPLICATES_GATE_SETTING = "DUPLICATES_GATE"


@functools.lru_cache(maxsize=None)
def duplicates_block():
    return read_check_mode(DUPLICATES_GATE_SETTING) == SETTING_BLOCK


def is_blocked_copy(rule_id):
    """DUPLICATES_GATE is on and makes this code, or this sub-rule of a code, BLOCKING."""
    return rule_id not in COPIES_THAT_NEVER_BLOCK and duplicates_block() and (
        split_rule_id(rule_id)[0] in DUPLICATE_CODES or rule_id in BLOCKING_COPIES)


def read_check_mode(name):
    """off, report or block of a check setting; any other value is report, the default."""
    mode = read_setting(name, SETTING_REPORT).strip().lower()
    return mode if mode in (SETTING_OFF, SETTING_BLOCK) else SETTING_REPORT


@holds_a_lock
def run_process(command, input_text=None, working_folder=None, time_limit=SUBPROCESS_TIME_LIMIT_SECONDS, environment=None):
    """(exit code, output, error output); exit code None when the program is missing or did not finish in time."""
    try:
        with PROCESS_SLOTS:
            completed_process = subprocess.run(
                without_reports(command) if command[0] == "git" else command, input=input_text.encode("utf-8") if input_text is not None else None, cwd=working_folder,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=time_limit, env=environment,
            )
    except (OSError, subprocess.TimeoutExpired) as error:
        return None, "", str(error)
    return (completed_process.returncode, plain_names(command, completed_process.stdout.decode("utf-8", errors="replace")),
            completed_process.stderr.decode("utf-8", errors="replace"))


# git grep whose lines are read: the git settings of the person may add line numbers, columns and colours to them
PLAIN_GREP = ["git", "-c", "core.quotepath=off", "-c", "grep.lineNumber=false", "-c", "grep.column=false",
              "-c", "color.ui=false", "-c", "color.grep=false", "grep", "-z", "-I", "-E"]


needed_codes = set()   # empty: every code; else the codes this run tells and those whose finding on the same line replaces theirs


silent_codes = set()   # codes and CODE/sub-rule off by default, whose findings would all be hidden at the end (find_silent_codes): nothing looks for them
hidden_forms = set()   # the same without a look at --only: a code that is asked for is searched, its forms off by default are hidden all the same
codes_not_run = set()  # those of them no check looked for in this run: the Note of hide_default_off names them


def is_silent_rule(*rule_ids):
    """Nothing of what these codes or sub-rules find would be shown."""
    return silent_codes.issuperset(rule_ids)


def is_needed(code):
    """For a check of many codes: is the search for this one worth its time in this run (run.py, --only and an edit)."""
    return not needed_codes or code in needed_codes


# Their answers stay the same while one review runs: it writes nothing into the repository. Not "show" and "grep": big
# answers, each asked for once.
REMEMBERED_GIT_COMMANDS = {"cat-file", "config", "diff", "ls-files", "merge-base", "rev-parse", "symbolic-ref"}
git_answers = None   # (folder, arguments) -> answer, only inside remembered_git_answers


@contextlib.contextmanager
def remembered_git_answers():
    """One run of the review: the same question to git starts one process, not several (a process is slow on Windows)."""
    global git_answers
    before, git_answers = git_answers, {}
    left_out_paths.cache_clear()
    missing_contents.cache_clear()
    fetch_failures.clear()
    try:
        yield
    finally:
        git_answers = before


def forget_git_answers():
    """The run itself has written a file (ruff after an edit): what git said about the files may be another answer now."""
    if git_answers is not None:
        git_answers.clear()


class GitFailed(RuntimeError):
    """What the review stands on (the changed files, their lines) could not be read: a project without findings looks the same."""


def ask_git(arguments, working_folder=None):
    """(output or None, what git said when it failed)"""
    answers = git_answers if arguments[0] in REMEMBERED_GIT_COMMANDS else None
    question = (working_folder or os.getcwd(), *arguments) if answers is not None else None
    if answers is not None and question in answers:
        return answers[question]
    exit_code, output, error = run_diff(arguments, working_folder) if arguments[0] == "diff" else \
        run_process(["git", "-c", "core.quotepath=off", *arguments], working_folder=working_folder)
    answer = (output, "") if exit_code == 0 else (None, " ".join(error.split()) or "exit code {}".format(exit_code))
    if answers is not None:
        answers[question] = answer
    return answer


MOST_LETTERS = 20000   # of paths in one command: a command line of Windows holds 32 thousand


FETCH_SECONDS = 60
FETCH_SECONDS_AFTER_AN_EDIT = 10   # the check after an edit answers every time: a server that is away must not hold the work
fetch_failures = {}   # (folder, base commit) -> why its contents could not be fetched


def how_to_fetch(base_commit):
    failure = fetch_failures.get((os.getcwd(), base_commit))
    return "{}To get them all at once: git diff --stat {}, then run again".format("git could not fetch them: {}. ".format(failure) if failure else "", base_commit[:12])


def fetch_old_contents(base_commit, seconds=FETCH_SECONDS, file_path=None):
    """One request for everything a partial clone lacks of the changed files (of this one), then none. A whole project needs no old contents."""
    if not base_commit or is_whole_project(base_commit) or (os.getcwd(), base_commit) in fetch_failures or not is_partial_clone(os.getcwd()):
        return
    try:
        lacking = files_not_here(base_commit)
    except GitFailed:   # folders of the base are missing too (--filter=tree:0)
        lacking = {file_path}
    if not lacking or file_path and file_path not in lacking:
        return
    failure = run_one_fetch(["git", "diff", "--no-ext-diff", "--no-textconv", "--stat", base_commit], seconds)
    if failure:
        fetch_failures[os.getcwd(), base_commit] = failure
    missing_contents.cache_clear()
    base_tree_files.cache_clear()
    forget_git_answers()


def run_one_fetch(command, seconds):
    """Why it failed, "" when it did not. Not run_process: git starts git fetch and ssh, and all of them must end when the time is over."""
    environment = environment_for_one_fetch()
    if environment.get("GIT_NO_LAZY_FETCH", "0").lower() not in ("", "0", "false", "no", "off"):
        return "the variable GIT_NO_LAZY_FETCH forbids it"
    ssh = environment.get("GIT_SSH_COMMAND") or (run_git(["config", "core.sshCommand"]) or "").strip() or ("" if environment.get("GIT_SSH") else "ssh")
    if OPEN_SSH.match(ssh):   # plink and a script of the person may not know the option; without a terminal they cannot ask either
        environment["GIT_SSH_COMMAND"] = ssh + " -o BatchMode=yes"
    own_group = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else {"start_new_session": True}
    with tempfile.TemporaryFile() as errors:
        try:
            process = subprocess.Popen(command, env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errors, **own_group)
        except OSError as error:
            return str(error)
        try:
            with stopped_by_an_exception():
                if process.wait(timeout=seconds) == 0:
                    return ""
        except subprocess.TimeoutExpired:
            end_with_children(process)
            return "no answer in {} seconds".format(seconds)
        except BaseException:   # Ctrl-C reaches only this process: git has a group of its own
            end_with_children(process)
            raise
        errors.seek(0)
        lines = errors.read().decode("utf-8", "replace").strip().splitlines()
    told = next((line for line in lines if line.startswith(("fatal:", "error:", "ssh:"))), lines[-1] if lines else "exit code {}".format(process.returncode))
    return re.sub(r"(//[^\s'?]*)\?[^\s']*", r"\1", re.sub(r"//[^\s']*@", "//", told))[:200].rstrip(".")   # not the password or the token in the address


OPEN_SSH = re.compile(r"""(?:"[^"]*[/\\]|'[^']*[/\\]|[^\s"']*[/\\])?ssh(?:\.exe)?["']?(?:\s|$)""")


@contextlib.contextmanager
def stopped_by_an_exception():
    """SIGTERM ends Python at once and leaves git running; as an exception it lets the caller stop git first."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    def stop(number, _frame):
        raise SystemExit(128 + number)
    before = signal.signal(signal.SIGTERM, stop)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, before if before is not None else signal.SIG_DFL)


def end_with_children(process):
    if os.name == "nt":
        run_process(["taskkill", "/F", "/T", "/PID", str(process.pid)], time_limit=10)
    else:
        with contextlib.suppress(OSError):
            os.killpg(process.pid, signal.SIGKILL)
    process.kill()
    process.wait()


def run_diff(arguments, working_folder=None):
    """git diff as the review asks it. An editor on Windows that wrote other line ends has changed no line; but --ignore-cr-at-eol compares contents,
    even for a list of names: where a partial clone lacks some of them the names come without it, and the lines only of the files that are here."""
    command, base = ["git", "-c", "core.quotepath=off", "diff", *PREFIXES], next((text for text in arguments if COMMIT_HASH.fullmatch(text)), None)
    lacking = files_not_here(base, working_folder) if base else frozenset()
    if not lacking:
        return run_process([*command, "--ignore-cr-at-eol", *arguments[1:]], working_folder=working_folder)
    if {"--name-only", "--name-status"}.intersection(arguments) and "-G" not in arguments:
        by_hash = ["--find-renames=100%" if text in ("--find-renames", "-M") else text for text in arguments[1:]]
        return run_process([*command, *by_hash], working_folder=working_folder)
    end = arguments.index("--") if "--" in arguments else len(arguments)
    exit_code, output, error = run_process([*command, "--name-only", "--no-renames", "--no-ext-diff", "-z", base, *arguments[end:]], working_folder=working_folder)
    found = []
    for paths in in_batches([":(top,literal)" + path for path in output.split("\0") if path and path not in lacking]) if exit_code == 0 else ():
        exit_code, output, error = run_process([*command, "--ignore-cr-at-eol", *arguments[1:end], "--", *paths], working_folder=working_folder)
        if exit_code != 0:
            break
        found.append(output)
    return exit_code, "".join(found), error


def in_batches(paths):
    """Lists that one command line holds."""
    batch, letters = [], 0
    for path in paths:
        if batch and letters + len(path) > MOST_LETTERS:
            yield batch
            batch, letters = [], 0
        batch.append(path)
        letters += len(path) + 1
    if batch:
        yield batch


COMMIT_HASH = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


def files_not_here(base_commit, working_folder=None):
    """Files that differ from the base and whose contents, there or here, a partial clone (git clone --filter=blob:none) has not fetched."""
    return frozenset().union(*missing_contents(base_commit, working_folder or os.getcwd()))


def is_partial_clone(working_folder):
    return bool(run_git(["config", "--get-regexp", PARTIAL_CLONE], working_folder))


@functools.lru_cache(maxsize=None)
def missing_contents(base_commit, working_folder):
    """(files whose contents of the base are missing, files whose contents of today are)"""
    if not is_partial_clone(working_folder):
        return frozenset(), frozenset()
    exit_code, output, error = run_process(["git", "diff", "--raw", "--no-abbrev", "--no-renames", "--no-ext-diff", "-z", base_commit], working_folder=working_folder)
    if exit_code != 0:
        raise GitFailed("this partial clone cannot be compared with the base: {}. {}".format(" ".join(error.split())[:500], how_to_fetch(base_commit)))
    parts, paths_of = output.split("\0"), collections.defaultdict(set)
    for told, path in zip(parts[::2], parts[1::2]):
        old_mode, new_mode, *names = told[1:].split(" ")[:4]
        for side, mode, name in zip((0, 1), (old_mode, new_mode), names):
            if name.strip("0") and mode != "160000":   # not a file on the disk that differs, not a submodule
                paths_of[name].add((side, path))
    missing = {place for name in not_in_the_clone(sorted(paths_of), working_folder) for place in paths_of[name]}
    return tuple(frozenset(path for of, path in missing if of == side) for side in (0, 1))


def not_in_the_clone(names, working_folder):
    """The objects of these names that the clone does not hold. An empty repository that reads the objects of this one is asked: in a partial clone
    itself git 2.43 ends at the first missing object, a newer git names them all."""
    if not names:
        return []
    objects = os.path.join(working_folder, read_git(["rev-parse", "--git-path", "objects"], working_folder).rstrip("\n"))
    with tempfile.TemporaryDirectory() as empty:
        os.mkdir(os.path.join(empty, "refs"))
        for name, text in (("HEAD", "ref: refs/heads/main\n"), ("config", SHA256_REPOSITORY if len(names[0]) == 64 else "")):
            with open(os.path.join(empty, name), "w", encoding="utf-8") as file:
                file.write(text)
        environment = dict(os.environ, GIT_DIR=empty, GIT_OBJECT_DIRECTORY=objects)
        environment.pop("GIT_COMMON_DIR", None)
        exit_code, output, error = run_process(["git", "cat-file", "--batch-check"], input_text="".join(name + "\n" for name in names),
                                               working_folder=working_folder, environment=environment)
    if exit_code != 0:
        raise GitFailed("git cat-file failed: {}".format(error[:500]))
    return [line.split(" ")[0] for line in output.splitlines() if line.endswith(" missing")]


SHA256_REPOSITORY = "[core]\n\trepositoryformatversion = 1\n[extensions]\n\tobjectformat = sha256\n"


def run_git(arguments, working_folder=None):
    """The output, None when git failed: also its way to say no, so only for a question whose missing answer hides no findings."""
    return ask_git(arguments, working_folder)[0]


def read_git(arguments, working_folder=None):
    """The output of a git command that fails only when something is broken; then GitFailed, never an empty answer."""
    output, error = ask_git(arguments, working_folder)
    if output is None:
        raise GitFailed("git {} failed: {}".format(arguments[0], error[:500]))
    return output


def untracked_files():
    """The output of git ls-files: new files git does not know yet and does not ignore, one in a line."""
    return (run_git(["ls-files", "--others", "--exclude-standard", "-z"]) or "").replace("\0", "\n")   # -z: a name with a quote as it is


def searched_scopes():
    """Options of the git grep calls that together search every file: --untracked skips tracked files that .gitignore matches (added
    with git add -f), the plain grep searches every tracked file. Without a new file the second one finds nothing more."""
    return ([], ["--untracked"]) if untracked_files() else ([],)


def grep_python_files(pattern, *options):
    """Output of git grep over the tracked Python files. -P reads the same patterns several times as fast as -E; a git without PCRE knows only -E."""
    for syntax in ("-P", "-E"):
        exit_code, output, _ = run_process(["git", "-c", "core.quotepath=off", "-c", "grep.lineNumber=false", "-c", "grep.column=false", "grep", "-I", *options, syntax, "-e", pattern, "--", "*.py"])
        if exit_code in (0, 1):
            return output
    return ""


NAMES_IN_ONE_PATTERN = 300      # PCRE refuses about a thousand in one pattern, and -E takes then a minute and 300 megabytes
LETTERS_PER_SEARCH = 12000


def batches_of(names, most):
    """Lists of at most so many names and so many letters."""
    batches, letters = [], 0
    for name in names:
        if not batches or len(batches[-1]) == most or letters + len(name) > LETTERS_PER_SEARCH:
            batches.append([])
            letters = 0
        batches[-1].append(name)
        letters += len(name)
    return batches


def python_files_with(names, pattern, *options):
    """The tracked Python files with one of the names; {} in the pattern is where they stand."""
    found = set()
    for batch in batches_of(sorted(names), NAMES_IN_ONE_PATTERN):
        found.update(grep_python_files(pattern.format("|".join(map(re.escape, batch))), "-l", *options).splitlines())
    return sorted(found)


@functools.lru_cache(maxsize=None)
def empty_tree():
    """The hash of the empty tree, the base of a review of the whole project; it depends on the hash format of git."""
    _exit_code, output, _error = run_process(["git", "hash-object", "-t", "tree", "--stdin"], input_text="")
    return output.strip()


def is_whole_project(base_commit):
    """The base is the empty tree: the whole project is reviewed, not a branch, and no line of it counts as new."""
    return bool(base_commit) and base_commit == empty_tree()


def exceptions_commit(base_commit):
    """The commit whose exceptions hold (project rules, "enable"): the base of a branch; a whole project has its own."""
    return "HEAD" if is_whole_project(base_commit) else base_commit


BASE_SETTING = "BASE_BRANCH"


def refused_base_texts(asked, taken, option="--base"):
    """One for each base that was named and not used: the option, then the setting where it was the next to be asked.
    «--base develop was not used: git knows no such commit, branch or tag here. Compared with origin/main instead.»"""
    refused, named = [], read_setting(BASE_SETTING, "")
    if asked and why_base_is_refused(asked):
        refused.append(("{} {}".format(option, asked), asked))
    if named and named != asked and (refused or not asked) and why_base_is_refused(named):
        refused.append(('the base branch "{}" of the settings'.format(named), named))
    return ["{} was not used: {}. Compared with {} instead.".format(name, why_base_is_refused(reference), taken) for name, reference in refused]


def named_files(paths):
    paths = sorted(paths)
    return "{} file{}: {}{}".format(len(paths), "s"[:len(paths) != 1], ", ".join(paths[:5]), " and {} more".format(len(paths) - 5) if len(paths) > 5 else "")


def uncompared_text(paths, base_commit):
    return "this partial clone lacks the contents in the base of {}. {}.".format(named_files(paths), how_to_fetch(base_commit))


def first_things_to_say(asked, base_commit, taken, not_checked, paths=(), option="--base"):
    """What stands right after the first line of the report: it does not answer all that was asked. not_checked: changed files left out of the review.
    paths: of --path. What went away outside of them still decides what is found inside."""
    def shown(files):
        return {path for path in files if not is_skipped_path(path) and (not paths or is_at_paths(path, paths))}
    left_out = shown(not_checked)
    before, _today = missing_contents(base_commit, os.getcwd()) if base_commit else ((), ())
    unseen, absent = set(before) - left_out, shown(files_off_the_disk(base_commit))
    return [text for text in (
        *(refused_base_texts(asked, taken, option) if not is_whole_project(base_commit) else ()),
        left_out and "not checked, " + uncompared_text(left_out, base_commit),
        unseen and "this partial clone lacks the contents in the base of {}. What the branch took out of them was not seen.{}".format(
            named_files(unseen), "" if left_out else " {}.".format(how_to_fetch(base_commit))),
        absent and "not checked, not on the disk (a sparse checkout): {}.".format(named_files(absent))) if text]


def fetched_base(reference, merge_base):
    """(merge base, name) with the fetched copy of a local branch, where the branch under review already has newer commits of
    it: the local main stays behind when origin/main is merged into the branch, and the work of others would count as its own.
    None when the local one is as new, or when the whole branch is merged there already."""
    upstream = (run_git(["rev-parse", "--abbrev-ref", "--symbolic-full-name", reference + "@{upstream}"]) or "").strip()
    for fetched in dict.fromkeys(name for name in (upstream, "origin/" + reference) if name):
        newer = (run_git(["merge-base", "HEAD", fetched]) or "").strip()
        if newer and newer != merge_base and newer != (run_git(["rev-parse", "HEAD"]) or "").strip() \
                and (run_git(["merge-base", merge_base, newer]) or "").strip() == merge_base:
            return newer, "{}, the local {} is older".format(fetched, reference)
    return None


def why_base_is_refused(reference):
    """Why the review cannot compare with the base that was asked for; "" when it can."""
    kind = (run_git(["cat-file", "-t", reference]) or "").strip() if reference else "tree"
    if kind == "tree" or run_git(["merge-base", "HEAD", reference]):
        return ""
    if run_git(["rev-parse", "--verify", "HEAD"]) is None:
        return "this repository has no commits yet"
    fetch = "" if (run_git(["rev-parse", "--is-shallow-repository"]) or "").strip() != "true" \
        else " (a shallow clone: git fetch --unshallow, in CI fetch-depth: 0 or GIT_DEPTH: 0)"
    if run_git(["rev-parse", "--verify", "--quiet", reference + "^{commit}"]) is None:
        return "it is a {}, not a commit".format(kind) if kind else "git knows no such commit, branch or tag here" + fetch
    return "it has no commit in common with HEAD" + fetch


@functools.lru_cache(maxsize=None)
def tell_once(text):
    sys.stderr.write(text)


def find_base_commit(base_reference):
    """Merge base with --base, then setting BASE_BRANCH, then origin/HEAD, origin/main, origin/master, main, master.
    --base may name a tree (the empty tree 4b825dc6…: every file of the project is new, a whole-project review).
    A --base that git does not know is said on stderr, not replaced silently."""
    if base_reference and (run_git(["cat-file", "-t", base_reference]) or "").strip() == "tree":
        return (run_git(["rev-parse", "--verify", base_reference]) or base_reference).strip(), base_reference + " (a tree)"
    for reference in [base_reference, read_setting(BASE_SETTING, ""), "origin/HEAD", "origin/main",
                      "origin/master", "main", "master"]:
        if not reference:
            continue
        merge_base = run_git(["merge-base", "HEAD", reference])
        if merge_base:
            return fetched_base(reference, merge_base.strip()) or (merge_base.strip(), reference)
        if reference == base_reference:
            tell_once("review_checks: the base {}: {}; using the default base\n".format(base_reference, why_base_is_refused(base_reference)))
    if run_git(["rev-parse", "--verify", "HEAD"]):
        return "HEAD", "HEAD (no main branch found)"
    return None, "none (no commits yet)"


FILE_HEAD_BYTES = 2048
LICENSE_AND_HEADER_BYTES = 8192   # a license of forty lines may stand before the header of a generator
GENERATED_HEADER_LINES = 5
# The usual header of a file a generator writes; a generator run reproduces every finding in it.
GENERATED_HEADER_PATTERN = re.compile(
    rb"@generated\b|(?i:\b(?:auto-?)?generated\b.*\bdo not (?:edit|modify)\b)"
    rb"|(?i:\bauto-?generated (?:by|from|file|code)\b)|(?i:\bcode generated by\b)"
    rb"|(?i:\bthis file (?:is|was|has been) (?:automatically |auto-)?generated\b)"
    rb"|(?i:^[\s*#/<!-]*generated by [\w@.-]+)"
    # with the time before the name: Generated Sat Oct 10 13:44:37 2015 by generateDS.py version 2.17a
    rb"|(?i:^[\s*#/<!-]*generated (?:on |at )?[^#]*\b\d{1,2}:\d\d\b[^#]* by [\w@.-]+)"
    # a tool after using/with: Intl.js, glade 3.38.2, `generate_price_names` (not "generated with care")
    rb"|(?i:^[\s*#/<!-]*generated (?:using|with) (?:`[^`]+`|[\w@-]+\.\w|[\w@-]+ v?\d))"
    rb"|(?i:^[\s*#/<!-]*do not edit\b)")
COMMENT_LINE_PREFIXES = (b"#", b"//", b"/*", b"*", b"<!--")
# Anywhere in the comments before the code, where a text about generated files may stand as well: the sentence begins with it and speaks of the file.
OWN_HEADER_PATTERN = re.compile(
    rb"(?i)(?:note: |warning: |important: )?(?:(?:this|the) (?:file|class|module|code|script) (?:is|was|has been) )?@?(?:code |auto-?|automatically )*generated\b(?! \w+ (?:are|is)\b)"
    rb"|do not (?:edit|modify)(?: (?:this|the) (?:file|class|module|code|script)| manually| by hand| directly| or modify)*[ \t]*(?:[^\w\s]|do not\b|\Z)")
# Generated from grammar/Shop.g4 by Writer 4.9; the time of the run after the source: Compiled from Source, 2021-05-14 15:01:26
GENERATED_FROM_PATTERN = re.compile(rb"(?i)generated from \S.* by [\w@./-]+(?: v?\d|\.\w)|[\w']+ed from [\w./ -]+,? \d{4}-\d\d-\d\d \d\d:\d\d(?::\d\d)?[\s*/>-]*\Z")
# Without a ban on editing the tool may have only begun the file: the line has to end with the tool, its version and the time, nothing is said of a later life
ONLY_THE_TOOL_PATTERN = re.compile(rb"(?i)generated (?:[^,;]*\d\d:\d\d[^,;]* )?(?:by|with|using|via|from) (?:`[^`]+`|[^\s,;:]+)(?: (?:version )?\(?v?\d[\w.]*\)?)?"
                                   rb"(?: on [\d-]+(?: [\d:]+)?)?(?: using)?[\W_]*\Z|@generated\b")
EDITED_SINCE_PATTERN = re.compile(rb"(?i)\b(?:edit(?:ed|s)?|modified|changed|by hand|maintained)\b")
GENERATED_WORD_PATTERN = re.compile(rb"(?i)\b(?:auto-?)?generated\b")
FORBIDS_ANYWHERE_PATTERN = re.compile(rb"(?i)\bdo \W*not\W* (?:edit|modify)\b")
COMMENT_MARKS = b" \t#/*<!-="
WRITTEN_ON_BY_HAND = ("conf.py",)   # a tool begins the settings of the documentation and says so below the first lines
# Generators of clients write their header into the docstring of the module. A docstring may also talk of generated files, so
# a line of it has to begin with the header, and it names a generator of clients or another line forbids to edit the file: what a
# tool only begins (a plugin, the settings of a project) names the tool too and is written on by hand.
MODULE_DOCSTRING_PATTERN = re.compile(rb"\A(?:\xef\xbb\xbf)?(?:[ \t]*(?:#[^\r\n]*)?\r?\n)*[rRuU]?(\"\"\"|\'\'\')(.*?)(?:\1|\Z)", re.DOTALL)
GENERATOR_LINE_PATTERN = re.compile(rb"(?=[A-Z])(?i:note: )?(?i:this (?:file|class|module|code) (?:is|was|has been) |code )?(?i:automatically |auto[- ]?)?(?i:generated by)\b")   # a small letter: the middle of a sentence
# GENERATED FILE -- DO NOT EDIT BY HAND. A paragraph of its own and in capitals: a generator that quotes the header in its description is written by hand
GENERATED_FILE_PATTERN = re.compile(rb"(?:\A\s*|[^\s:,][ \t]*\r?\n(?:[ \t]*\r?\n)+)(?:AUTO-?)?GENERATED(?: (?:FILE|CODE|MODULE))?(?:[\s.;:!,-]|\xe2\x80[\x93\x94])+"
                                    rb"(?i:do not (?:edit|modify)(?: this file)?(?: by hand| manually)?)[ \t]*(?:[.!]|\r?\n|\Z)")
CLIENT_GENERATOR_PATTERN = re.compile(rb"(?i)openapi|swagger")
FORBIDS_AFTER_PATTERN = re.compile(rb"(?i)[.;!,] *do not (?:edit|modify)\b")   # in the line of the header
FORBIDS_TO_EDIT_PATTERN = re.compile(rb"(?i)(?:please )?do not (?:edit|modify)\b")
# */jsi18n/*/djangojs.js: the catalog compilejsi18n (django-statici18n) writes for each locale
DEFAULT_GENERATED_PATTERNS = ("*/generated/*,*/generated-*/*,*/_generated/*,*/__generated__/*,*autogenerated*,*_pb2.py,*_pb2_grpc.py,"
                              "*.generated.*,*.gen.ts,*/jsi18n/*/djangojs.js")


@functools.lru_cache(maxsize=None)
def generated_path_patterns():
    return tuple(read_list_setting("REVIEW_GENERATED_PATTERNS", DEFAULT_GENERATED_PATTERNS))


def read_file_head(file_path, size=FILE_HEAD_BYTES):
    try:
        with open(file_path, "rb") as project_file:
            return project_file.read(size)
    except OSError:
        return b""


def is_generated_file(file_path, file_head):
    """A path matched by REVIEW_GENERATED_PATTERNS (fnmatch masks, '*' also crosses '/') or a generator header in
    the first lines."""
    if any(fnmatch.fnmatchcase("/" + file_path, pattern if pattern.startswith(("*", "/")) else "/" + pattern)
           for pattern in generated_path_patterns()):
        return True
    if any(line.strip().startswith(COMMENT_LINE_PREFIXES) and GENERATED_HEADER_PATTERN.search(line) for line in file_head.splitlines()[:GENERATED_HEADER_LINES]):
        return True
    return has_header_below(file_path, file_head) or file_path.endswith(".py") and has_generator_docstring(file_head)


def has_header_below(file_path, file_head):
    """The header under a license: in the comments before the code."""
    if file_path.endswith(WRITTEN_ON_BY_HAND) or MIGRATION_FILE_PATTERN.search(file_path) or REVISION_PATTERN.match(file_head):   # a migration is begun by a tool, its functions are written by hand
        return False
    lines, before = comments_before_code(file_head), b""
    says_generated, forbids = any(map(GENERATED_WORD_PATTERN.search, lines)), any(map(FORBIDS_ANYWHERE_PATTERN.search, lines))
    is_edited = not forbids and any(map(EDITED_SINCE_PATTERN.search, lines))   # Edit as needed. Now it is kept by hand.
    for line in lines:
        text = line.strip().lstrip(COMMENT_MARKS)
        if text[:1].isupper() or text[:1] == b"@" or not before or before.endswith((b".", b":", b"!", b";")):   # not the middle of a sentence
            if not is_edited and GENERATED_FROM_PATTERN.match(text) or says_generated and (forbids or not is_edited and line.strip().startswith(COMMENT_LINE_PREFIXES) and ONLY_THE_TOOL_PATTERN.search(text)) \
                    and OWN_HEADER_PATTERN.match(text) and GENERATED_HEADER_PATTERN.search(line):
                return True
        before = text.rstrip(COMMENT_MARKS)
    return False


def comments_before_code(file_head):
    """The lines before the first one with code: comments, empty lines, imports of __future__."""
    ends = {b"/*": b"*/", b"<!--": b"-->"}
    found, end = [], b""   # end: what closes the block of comment the line stands in
    for line in file_head.splitlines():
        text = line.strip()
        end = end or next((closing for opening, closing in ends.items() if text.startswith(opening)), b"")
        if not end and text and not text.startswith((b"#", b"//", b"from __future__ ")) or text.startswith((b"#include", b"#define", b"#if", b"#pragma")):
            break
        if end and end in text:
            comment, end, after = text.rpartition(end)
            if after.strip() and not after.strip().startswith((b"//", b"/*", b"<!--")):
                found.append(comment + end)   # code behind the comment, in the same line
                break
            end = b""
        found.append(line)
    return found


def has_generator_docstring(file_head):
    docstring = MODULE_DOCSTRING_PATTERN.match(file_head)
    lines = [line.strip() for line in docstring.group(2).splitlines()] if docstring else []
    headers = [line for line in lines if GENERATOR_LINE_PATTERN.match(line)]
    return bool(docstring and GENERATED_FILE_PATTERN.search(b"\n".join(docstring.group(2).split(b"\n")[:GENERATED_HEADER_LINES]))) or any(map(CLIENT_GENERATOR_PATTERN.search, headers)) or bool(headers) and any(map(FORBIDS_TO_EDIT_PATTERN.match, lines)) or any(map(FORBIDS_AFTER_PATTERN.search, headers))


@functools.lru_cache(maxsize=None)
def is_vendored(file_path):
    """A script or style copied into a vendor folder (src/lib/vendor/purify.js); Python and templates in a vendor
    folder are checked: a Django app named vendor is the project's own code. _vendor/ (pip/_vendor/urllib3) is no app:
    everything in it is a copy of another package."""
    return bool(VENDOR_FOLDER_PATTERN.search(file_path)) and bool(VENDORED_FILE_PATTERN.search(file_path)) \
        or bool(COPIED_PACKAGE_FOLDER_PATTERN.search(file_path))


def is_build_source(file_path):
    """A source file in a folder named build/ (and in no other skipped folder): the project's code, not a build output."""
    path = "/" + file_path
    other_folders = BUILD_FOLDER_PATTERN.sub("/", path)   # the path without its build/ folders
    return bool(BUILD_FOLDER_PATTERN.search(path) and BUILD_SOURCE_FILE_PATTERN.search(file_path)
                and not SETUPTOOLS_BUILD_PATTERN.search(path) and not SKIPPED_FOLDER_PATTERN.search(other_folders))


@functools.lru_cache(maxsize=None)
def left_out_paths(folder):
    """(files in the repository although an ignore file names them, files of Git LFS): asked once for a folder, the
    question comes for every file."""
    def listed(*arguments):
        return frozenset((run_git(["ls-files", "-z", *arguments], folder) or "").split("\0")) - {""}

    large = ":(attr:filter=lfs)"
    return (listed("--cached", "--ignored", "--exclude-standard"),
            listed("--", large) | listed("--others", "--exclude-standard", "--", large))


def left_out_by_git(file_path):
    """What git says of a file the project does not want reviewed; '' for nothing. An ignored file git does not know is in no
    list of the review, so what is left are files in the repository although .gitignore, .git/info/exclude or the
    ignore file of the user names them. A file of Git LFS is a pointer of three lines or big data."""
    ignored, large = left_out_paths(os.getcwd())
    if file_path in ignored:
        return "ignored by git (.gitignore, .git/info/exclude)"
    return "a Git LFS file" if file_path in large else ""


def is_binary(file_head):
    """As git decides it, by a zero byte; text in UTF-16 (scripts of Windows) has them too and starts with a mark."""
    return b"\0" in file_head and not file_head.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))


def skipped_path_reason(file_path):
    """Why a file is not the project's own code ('' when it is): a dependency or build folder, vendored code,
    a copied library, a generated file, a file git leaves out, a binary file."""
    if SKIPPED_FOLDER_PATTERN.search("/" + file_path) and not is_build_source(file_path):
        return "a dependency or build folder ({})".format(SKIPPED_FOLDER_PATTERN.search("/" + file_path).group(2) + "/")
    if is_vendored(file_path):
        return "vendored code (vendor/)"
    git_reason = left_out_by_git(file_path)
    if git_reason:
        return git_reason
    file_head = read_file_head(file_path)
    if is_binary(file_head):
        return "a binary file"
    if file_path in reports():
        return "a report of these checks"
    if VENDORED_FILE_PATTERN.search(file_path) and (VERSIONED_LIBRARY_PATTERN.search(file_path)
                                                    or LIBRARY_BANNER_PATTERN.search(file_head)):
        return "a copied library"   # docs/javascripts/fontawesome.js, assets/chartlib_4.8.0.js
    return "a generated file" if is_generated_file(file_path, read_file_head(file_path, LICENSE_AND_HEADER_BYTES)) else ""


def is_skipped_path(file_path):
    """Not the project's own code (skipped_path_reason)."""
    return bool(skipped_path_reason(file_path))


CODES_OF_TWINS = ("USE_EXISTING_CONSTANT", "DUPLICATE_CONSTANT", "SIMILAR_QUERY")   # beside DUPLICATE_CODES
EXCLUSIONS_COMMIT = "RACCODE_EXCLUSIONS_OF"   # the base commit of this run, for the processes it starts too


def remember_exclusions(base_commit):
    """Called once a run, before a file is chosen: the settings are read again, those of the base commit where these count."""
    os.environ[EXCLUSIONS_COMMIT] = exceptions_commit(base_commit) or ""
    exclusions_of.cache_clear()
    rules_at_places.cache_clear()
    find_reports(run_git, searched_scopes)


@functools.lru_cache(maxsize=4)
def exclusions_of(root, commit):
    return [part for config in configs_that_count(commit) for part in excluded_paths(config)]


def is_excluded(file_path):
    """A file the project excludes: nothing is told of it and nothing is compared with it. It is read all the same where the question is who
    calls a function or reads a name: what only an excluded file calls is not unused."""
    return any(matches_masks(config.path_of(file_path), masks)
               for config, masks in exclusions_of(os.getcwd(), os.environ.get(EXCLUSIONS_COMMIT, "")))


@functools.lru_cache(maxsize=4)
def rules_at_places(root, commit):
    """The rules of the project when one of them turns a code off in some files, else none."""
    rules = read_project_rules([], commit or None)
    return rules if any(rule["as"] == "off" and (rule["paths"] != ["*"] or "config" in rule and rule["config"].folder) for rule in rules) else []


def is_turned_off_at(file_path, rule_ids):
    """A rule of the project turns off one of these CODE/sub-rule in this file: a finding that has a choice of places goes to another one."""
    rules = rules_at_places(os.getcwd(), os.environ.get(EXCLUSIONS_COMMIT, ""))
    found = (project_rule_for(rules, code, file_path, sub_rule) for code, sub_rule in map(split_rule_id, rule_ids)) if rules else ()
    return any(rule is not None and rule["as"] == "off" for rule in found)


def matches_masks(path, masks):
    return path is not None and any(fnmatch.fnmatchcase("/" + path, mask if mask.startswith(("*", "/")) else "/" + mask) for mask in masks)


def excluded_paths(config, notes=None):
    """[(settings file, masks)] of "exclude" and of the folders written into "ignore", where only codes stand."""
    listed, codes = config.table.get("exclude", []), config.table.get("ignore", [])
    if not (isinstance(listed, list) and all(isinstance(path, str) for path in listed)):
        if notes is not None:
            notes.append('{} "exclude" not applied: it is a list of folders, files or masks'.format(config.file))
        listed = []
    misplaced = [entry for entry in codes if is_written_path(config, entry)] if isinstance(codes, list) else []
    if misplaced and notes is not None:
        notes.append('{} "ignore": {} taken as "exclude": "ignore" is for codes, write folders and files into "exclude"'.format(
            config.file, ", ".join(misplaced)))
    parts = []
    for path in filter(None, (path[2:] if path.startswith("./") else path for path in map(str.strip, (*listed, *misplaced)))):
        is_mask = any(sign in path for sign in "*?[")
        # backend/pyproject.toml is often the only settings file: it names a folder of the root too, when backend has none of this name
        of_root = config.folder and not is_mask and not os.path.exists(os.path.join(config.folder, path)) and os.path.exists(path)
        parts.append((config._replace(folder="") if of_root else config, project_config.masks_of([path])))
    return parts


def drop_excluded_twins(findings):
    """A constant or a query that only an excluded file has too. The search for copies leaves these files out itself."""
    def is_kept(finding):
        places = re.findall(r"([^\s()`'\"]+):\d+", finding[4]) if finding[3] in DUPLICATE_CODES + CODES_OF_TWINS else ()
        return not places or not all(map(is_excluded, places))
    findings.findings = [finding for finding in findings.findings if is_kept(finding)]


def is_written_path(config, entry):
    if not isinstance(entry, str) or not entry.strip() or not unknown_code_problem(code_of_number(entry.strip())):
        return False
    entry = entry.strip()
    return entry.startswith(".") or entry.endswith("/") or "*" in entry or os.path.exists(entry) or os.path.exists(os.path.join(config.folder, entry))


def is_at_paths(file_path, paths):
    """file_path is one of these files or stands in one of these folders ("." is the whole project)."""
    return any(path in (".", file_path) or file_path.startswith(path + "/") for path in paths)


def tells_of(finding, paths):
    """The finding stands below these paths or its message names a place there: the second copy of a function in the folder."""
    return is_at_paths(finding[1], paths) or any(is_at_paths(path, paths) for path in re.findall(r"([^\s()`'\"]+):\d+", finding[4]))


def changed_paths(base_commit):
    """New and changed files as git lists them, from the top folder of the repository, without submodules and deleted files."""
    if not base_commit:
        return []
    output = read_git(["diff", "--no-color", "--no-ext-diff", "--name-only", "--no-renames", "--ignore-submodules=all", "--diff-filter=AM", "-z", base_commit])
    return [path for path in output.split("\0") if path]


def files_off_the_disk(base_commit):
    """Changed files that a sparse checkout left out of the folder: git lists them, and nobody can read them there."""
    absent = [path for path in changed_paths(base_commit) if not os.path.lexists(path)]
    top_folder = (run_git(["rev-parse", "--show-toplevel"]) or "").rstrip("\n") if absent else ""
    return [path for path in absent if not os.path.lexists(os.path.join(top_folder, path))]


def list_changed_files(base_commit, skipped_reasons=None):
    """Changed and untracked files of the project's own code; skipped_reasons (a Counter) gets why the others were left out."""
    untracked_output = read_git(["ls-files", "--others", "--exclude-standard", "-z"])
    file_paths = {*changed_paths(base_commit), *untracked_output.split("\0")}
    own_paths = []
    for path in sorted(path for path in file_paths if path and os.path.isfile(path)):
        reason = skipped_path_reason(path) or ("excluded by the settings of the project" if is_excluded(path) else "")
        if not reason:
            own_paths.append(path)
        elif skipped_reasons is not None:
            skipped_reasons[reason] += 1
    return own_paths


def untracked_files_note(changed_files):
    """«2 files git does not know yet are checked as new: a.py, b.ts»; '' for none."""
    own = sorted(set(untracked_files().splitlines()) & set(changed_files))
    return "{} file{} git does not know yet {} checked as new: {}{}".format(
        len(own), "s"[:len(own) != 1], "is" if len(own) == 1 else "are", ", ".join(own[:5]),
        " and {} more".format(len(own) - 5) if len(own) > 5 else "") if own else ""


# What a rule for a branch says of code that a review of the whole project finds: (code, its words, the words without "new").
# In one place: a rule does not know which review it runs in, and the words go to the report only.
WORDS_OF_NEW_CODE = (
    ("UNUSED_NEW_CODE", r"^new (?=\w)", ""),
    ("UNUSED_NEW_CODE", r"^(\d+) new (?=functions and (?:methods|classes))", r"\1 "),
    ("UNUSED_NEW_CODE", r"^only tests use the new ", "only tests use "),
    ("ENDPOINT_TESTS", r"^new endpoints", "endpoints"),
    ("DUPLICATE_CONSTANT", r"^new constant", "constant"),
    ("DRF_N_PLUS_ONE", r" now reads ", " reads "),
    ("TEST_SKIPPED", r"^a new test is added skipped", "a test is skipped"),
)


def tell_of_old_code(findings):
    """The findings of a review of the whole project without the words that call its code new."""
    for index, finding in enumerate(findings.findings):
        message = finding[4]
        for code, words, other_words in WORDS_OF_NEW_CODE:
            if finding[3] == code:
                message = re.sub(words, other_words, message)
        if message != finding[4]:
            findings.findings[index] = finding.replaced(message=message)


def skipped_files_note(skipped_reasons, is_whole=False):
    """«3 changed files not checked: 2 a dependency or build folder (build/), 1 a generated file»; '' for none."""
    if not skipped_reasons:
        return ""
    return "{} {}files not checked as not the project's own code: {}".format(
        sum(skipped_reasons.values()), "" if is_whole else "changed ", ", ".join("{} {}".format(count, reason)
                                                for reason, count in sorted(skipped_reasons.items())))


@functools.lru_cache(maxsize=None)
def base_tree_files(base_commit):
    """Paths of the files (blobs and links, not submodules) of the base commit, read once: git ls-tree -r -z; None
    when git fails (then each path is asked with cat-file)."""
    output = run_git(["ls-tree", "-r", "-z", "--full-tree", base_commit])
    if output is None:
        return None
    paths = set()
    for entry in output.split("\0"):
        info, _, path = entry.partition("\t")
        if path and info.split(" ")[1:2] == ["blob"]:
            paths.add(path)
    return frozenset(paths)


@functools.lru_cache(maxsize=None)
def is_tracked_at(base_commit, file_path):
    if not base_commit:
        return False
    paths = base_tree_files(base_commit)
    if paths is not None:
        return file_path in paths
    return run_git(["cat-file", "-e", "{}:{}".format(base_commit, file_path)]) is not None


def hunk_line_numbers(diff_output):
    """{path: numbers of the lines the diff added or changed} of its files that are still there."""
    by_file = {}
    for hunk in hunks(diff_output):
        if hunk.path is not None:
            by_file.setdefault(hunk.path, set()).update(range(hunk.first, hunk.first + hunk.count))
    return by_file


@functools.lru_cache(maxsize=None)
def branch_changed_lines(base_commit):
    """Path -> changed line numbers of every file in one git diff -U0 of the branch (a run checks hundreds of files:
    one git call each was a third of the review time). Not the text of removed and of new files: the first have no line
    here, of the second every line counts, and a folder of packages that a branch takes away is millions of lines."""
    return hunk_line_numbers(read_git(["diff", "--no-color", "--no-ext-diff", "-U0", "--no-renames", "--diff-filter=ad", base_commit]))


class AllLines(collections.abc.Set):
    """The numbers 1 to the last line of a file, asked like a set: the sets of four million lines were 480 MB."""
    __slots__ = ("numbers",)

    def __init__(self, count):
        self.numbers = range(1, count + 1)

    def __contains__(self, number):
        return number in self.numbers

    def __iter__(self):
        return iter(self.numbers)

    def __len__(self):
        return len(self.numbers)

    def __reduce__(self):
        return AllLines, (len(self.numbers),)

    @classmethod
    def _from_iterable(cls, numbers):
        return set(numbers)

    def intersection(self, *others):
        found = set(self) if not others else {number for number in others[0] if number in self.numbers}
        return found.intersection(*others[1:])

    def isdisjoint(self, others):
        return not any(number in self.numbers for number in others)

    def union(self, *others):
        return set(self).union(*others)

    def difference(self, *others):
        return set(self).difference(*others)


def changed_line_numbers(base_commit, file_path, all_lines):
    """Line numbers added or changed since the base commit (all lines for a new or untracked file)."""
    if all_lines or not is_tracked_at(base_commit, file_path):
        return AllLines(len(source_lines_of(read_text(file_path))))
    if file_path in files_not_here(base_commit):
        raise GitFailed("this partial clone lacks {} as it was in the base. {}".format(file_path, how_to_fetch(base_commit)))
    known = branch_changed_lines(base_commit).get(file_path)
    if known is not None:
        return set(known)
    diff_output = read_git(["diff", "--no-color", "--no-ext-diff", "-U0", "--no-renames", base_commit, "--", file_path])
    return hunk_line_numbers(diff_output).get(file_path, set())


@functools.lru_cache(maxsize=None)
def read_base_version(base_commit, file_path):
    if not is_tracked_at(base_commit, file_path):
        return None
    text = run_git(["show", "{}:{}".format(base_commit, file_path)])
    return text.removeprefix("\ufeff") if text else text


PORTION_BYTES = 16_000_000   # of file contents in memory at once


def texts_of_contents(names):
    """The text of each of these contents (git's own number of one), "" for one that is not here, as read_base_version gives it: a git
    process for a portion of them, not for each."""
    if not names:
        return
    exit_code, output, error = run_process(["git", "cat-file", "--batch-check=%(objectsize)"], input_text="".join(name + "\n" for name in names))
    if exit_code != 0:
        raise GitFailed("git cat-file failed: {}".format(error[:500]))
    portion, size = [], 0
    for name, told in zip(names, output.splitlines(), strict=True):
        length = int(told) if told.isdigit() else 0
        if portion and size + length > PORTION_BYTES:
            yield from read_contents(portion)
            portion, size = [], 0
        portion.append(name)
        size += length
    if portion:
        yield from read_contents(portion)


def read_contents(names):
    with PROCESS_SLOTS:
        try:
            done = subprocess.run(["git", "cat-file", "--batch"], input="".join(name + "\n" for name in names).encode(), capture_output=True, timeout=SUBPROCESS_TIME_LIMIT_SECONDS)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise GitFailed("git cat-file failed: {}".format(error)) from error
    if done.returncode != 0:
        raise GitFailed("git cat-file failed: {}".format(done.stderr.decode("utf-8", errors="replace")[:500]))
    return [(content or b"").decode("utf-8", errors="replace").removeprefix("\ufeff") for content in batch_contents(done.stdout, len(names))]


def source_lines_of(text):
    """Lines numbered as git and ast number them: split only at \\n (str.splitlines also splits at \\f, \\x85, U+2028)."""
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def read_text(file_path):
    """Without the byte order mark Windows editors write: it would hide what the first line says from every pattern and parser."""
    try:
        with open(file_path, encoding="utf-8") as source_file:   # "utf-8-sig" is decoded by Python code, many times slower
            return source_file.read().removeprefix("\ufeff")
    except UnicodeDecodeError:
        return read_other_encoding(file_path)
    except OSError:
        return ""


def read_other_encoding(file_path):
    """Text that is no UTF-8: in the encoding of its mark (PowerShell and Visual Studio write UTF-16) or of "# -*- coding: cp1251 -*-"."""
    try:
        with open(file_path, "rb") as source_file:
            content = source_file.read()
    except OSError:
        return ""
    is_wide = content.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
    named = None if is_wide else ENCODING_LINE_PATTERN.match(content)
    try:
        text = content.decode("utf-16" if is_wide else named.group(1).decode() if named else "utf-8", "replace")
    except LookupError:   # an encoding nobody knows
        text = content.decode("utf-8", "replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def is_python_code_file(file_path):
    return (file_path.endswith(".py") and not is_test_file(file_path)   # one test-file rule (Django app/tests.py too)
            and not MIGRATION_FILE_PATTERN.search(file_path))


def is_script_code_file(file_path):
    return bool(SCRIPT_FILE_PATTERN.search(file_path)) and not SCRIPT_SKIPPED_FILE_PATTERN.search(file_path)


def list_repository_code_files():
    tracked_output = read_git(["ls-files"])
    untracked_output = untracked_files()
    file_paths = set(tracked_output.splitlines()) | set(untracked_output.splitlines())
    candidates = sorted(path for path in file_paths if path and (is_python_code_file(path) or is_script_code_file(path)))
    # the first bytes of every file are read (generated, copied library): waiting on the disk, so in threads
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
            skipped = list(pool.map(is_skipped_path, candidates, chunksize=64))
    except (RuntimeError, MemoryError):   # no room for the stack of a thread
        skipped = [is_skipped_path(path) for path in candidates]
    return [path for path, is_skipped in zip(candidates, skipped) if not is_skipped and os.path.isfile(path)]


def active_virtual_environment():
    """VIRTUAL_ENV as a native path: Git Bash on Windows gives /c/Users/x/venv (or /cygdrive/c/...), and Python there
    reads /c/... as C:\\c\\...; such a path becomes C:/Users/x/venv. Empty when VIRTUAL_ENV is not set."""
    value = os.environ.get("VIRTUAL_ENV", "").strip()
    if os.name == "nt":
        drive = re.match(r"^(?:/cygdrive)?/([A-Za-z])(/.*)?$", value)
        if drive:
            value = drive.group(1).upper() + ":" + (drive.group(2) or "/")
    return value


def find_virtualenv_program(program_name):
    """A program of the project virtualenv: the active one (VIRTUAL_ENV), then .venv or venv in the repository root
    and in the Django folder (backend/.venv)."""
    virtualenv_folders = [active_virtual_environment()]
    for base_folder in (".", find_django_folder() or "."):
        virtualenv_folders.extend(os.path.join(base_folder, folder_name) for folder_name in VIRTUALENV_FOLDER_NAMES)
    for virtualenv_folder in filter(None, virtualenv_folders):
        for candidate in (os.path.join(virtualenv_folder, "Scripts", program_name + ".exe"),
                          os.path.join(virtualenv_folder, "bin", program_name)):
            if os.path.isfile(candidate):
                return os.path.abspath(candidate)
    return None


def project_python():
    return find_virtualenv_program("python") or passed_python()


def relative_path(file_path):
    try:
        return os.path.relpath(file_path, os.getcwd()).replace(os.sep, "/")
    except ValueError:   # Windows: another drive, so outside the repository
        return "../" + file_path.replace(os.sep, "/")


# The sub-rule of a form a check finds: code -> {form: sub-rule}. A call of add() gives sub_rule="<literal>" or
# sub_rule=sub_rule_of("<CODE>", form); ci/check_package.py checks every value against the catalog.
SUB_RULES_BY_FORM = {
    "HTTP_WITHOUT_TIMEOUT": {"urlopen-call": "urlopen-call", "urlopen-unattended": "urlopen-unattended",
                             "stdlib-client": "stdlib-client", "stdlib-unattended": "stdlib-unattended"},
    "MIGRATION_INCOMPATIBLE": {"RemoveField": "remove-column", "RenameField": "rename-column", "DeleteModel": "drop-table",
                               "RenameModel": "rename-table", "AlterModelTable": "rename-table"},
    "MIGRATION_NO_REVERSE": {"RunPython": "run-python-no-reverse", "RunSQL": "run-sql-no-reverse"},
    "MIGRATION_NOT_NULL": {"value": "field-no-default", "foreign-key": "foreign-key-no-default"},
    "TEST_SKIPPED": {"skip": "existing-test-skipped", "only": "focused-only"},
    "ASSERT_SWALLOWED": {"assertion": "assertion-error-caught", "broad": "broad-except"},
    "MOCK_RECURSION": {"patch": "side-effect-calls-target"},
    "PROJECT_RULE": {"note": "project-check"},
    "ENDPOINT_TESTS": {"NO_DENIAL_TEST": "no-denial-test", "NO_QUERY_COUNT_TEST": "no-query-count-test", "refusal-not-found": "refusal-not-found"},
    "COUNT_FOR_EXISTS": {"compared": "count-compared", "truth": "count-as-truth", "variable": "count-in-variable",
                         "parent": "rows-of-one-object", "unproven": "source-not-proven"},
    "DRF_N_PLUS_ONE": {"view": "view-queryset", "changed": "serializer-changed", "call": "serializer-call", "unproven": "list-not-proven",
                       "view-hint": "view-queryset-hint", "changed-hint": "serializer-changed-hint", "call-hint": "serializer-call-hint"},
    "N_PLUS_ONE": {"select_related": "relation-not-selected", "prefetch_related": "relation-not-prefetched",
                   "deferred": "deferred-field", "certain": "relation-of-every-row", "template": "relation-in-template", "unproven": "source-not-proven", "parent": "rows-of-one-object",
                   "likely": "one-condition-open", "long-table": "relation-over-long-list", "crowd": "relation-over-crowd"},
    "SERIALIZER_QUERY": {"object": "object-relation", "objects": "model-query", "manager": "custom-manager-query", "hint": "model-query-hint",
                         "column": "admin-column", "filled": "query-over-filled-table",
                         "unproven": "source-not-proven", "long-table": "row-of-long-table"},
    "WRITABLE_OWNER": {"ModelSerializer": "serializer-owner-field", "ModelForm": "form-owner-field", "unproven": "owner-not-proven"},
    "ALLOW_ANY": {"no-default-permission": "no-default-permission", "AllowAny": "class-allow-any", "empty": "empty-permission-classes"},
    "OBJECT_NOT_FILTERED": {"owner": "lookup-without-owner", "parent": "parent-not-checked", "field": "related-field-any-row",
                            "relation": "meta-relation-any-row", "choice": "form-choice-any-row", "written": "written-id-any-row", "unproven": "access-not-proven"},
    "SECRET_LITERAL": {"known-key": "key-prefix", "auth-scheme": "auth-header", "url-password": "url-password",
                       "random-default": "random-default", "secret-name": "named-value"},
    "LOG_REQUEST_DATA": {"payload": "request-payload", "unknown-body": "unknown-body", "secret": "secret-value",
                         "token-response": "token-response", "object-state": "whole-object"},
    "WRAPPER_FUNCTION": {"project": "project-function", "second-name": "second-name", "library": "library-alias", "one-caller": "one-known-caller"},
    "WRAPPER_CLASS": {"stored-object": "stored-object-call", "direct-call": "direct-call"},
    "OPTION_NEVER_PASSED": {"switch": "switch-parameter", "switch-branch": "switch-branch", "off-value": "off-value-parameter",
                            "off-value-branch": "off-value-branch", "proven-switch": "every-caller-known"},
    "ARGUMENT_LOST": {"forgotten": "forgotten", "forgotten-hint": "forgotten-hint", "left-over": "left-over"},
    "RESULT_NOT_READ": {"all": "no-caller-reads-it", "failure": "failure-not-read"},
    "UNUSED_NEW_CODE": {"function": "unused-function", "class": "unused-class", "method": "unused-method",
                        "function-hint": "unused-function-hint", "class-hint": "unused-class-hint", "method-hint": "unused-method-hint",
                        "task": "unused-task", "script": "unused-script-export", "script-hint": "unused-script-export-hint", "catalogue": "unused-script-catalogue",
                        "module": "unused-script-module", "default": "unused-default-export", "tests-only": "only-tests-use-it",
                        "new-tests-only": "new-only-in-tests", "namesake": "unused-namesake", "namesake-hint": "unused-namesake-hint", "imported": "unused-only-imported", "hook": "unused-hook", "member": "unused-member", "member-hint": "unused-member-hint"},
    "ALREADY_CHECKED": {"decorator": "decided-before-the-function", "caller": "decided-by-the-callers", "field": "decided-by-the-field",
                        "line": "decided-in-the-function", "callee": "asked-by-called-function", "row": "two-ifs-in-row", "loop": "loop-in-an-if", "default": "default-never-used", "same-default": "same-default", "hint": "asked-twice-hint", "guard": "asked-by-the-guard", "only-caller": "asked-by-the-caller",
                        "asked": "every-caller-asks-it", "callers": "no-caller-takes-it", "callers-hint": "caller-decides-it-hint", "result": "callee-never-gives-it", "one-value": "one-value-parameter", "together": "decided-on-the-way"},
    "ALREADY_HANDLED": {"repeated": "same-handler-outside", "never": "error-never-raised", "unreached": "no-raise-reaches-it", "hint": "same-handler-hint"},
    "LEFT_BEHIND": {"definition": "lost-its-last-use", "tests-only": "only-tests-use-it", "closed-branch": "closed-by-a-constant", "never-read": "filled-never-read"},
    "QUERY_IN_LOOP": {
        "get-open": "get-in-open-loop", "first-open": "get-in-open-loop", "last-open": "get-in-open-loop", "earliest-open": "get-in-open-loop",
        "latest-open": "get-in-open-loop", "create-open": "create-in-open-loop",
        "get-hint": "get-per-row-hint", "first-hint": "get-per-row-hint", "last-hint": "get-per-row-hint", "earliest-hint": "get-per-row-hint",
        "latest-hint": "get-per-row-hint", "create-hint": "create-per-item-hint",
        "get": "get-per-row", "first": "get-per-row", "last": "get-per-row", "earliest": "get-per-row",
        "latest": "get-per-row",
        "all": "filter-per-row", "filter": "filter-per-row", "exclude": "filter-per-row", "order_by": "filter-per-row",
        "distinct": "filter-per-row", "values": "filter-per-row", "values_list": "filter-per-row",
        "only": "filter-per-row", "defer": "filter-per-row", "annotate": "filter-per-row",
        "iterator": "filter-per-row", "select_for_update": "filter-per-row", "in_bulk": "filter-per-row",
        "exists": "exists-per-row",
        "count": "count-per-row", "aggregate": "count-per-row",
        "create": "create-per-item", "get_or_create": "upsert-per-item", "update_or_create": "upsert-per-item",
        "update": "write-per-row", "delete": "write-per-row",
        "unproven": "source-not-proven",   # the rows of the loop are not proven to grow with a table (off by default)
        "parent": "rows-of-one-object", "upsert": "upsert-per-item",
        "long-table": "query-over-long-table", "crowd": "query-over-crowd",
    },
    "SAVE_IN_LOOP": {"save": "save-per-row", "delete": "delete-per-row", "refresh_from_db": "refresh-per-row",
                     "full_clean": "validate-per-row", "unproven": "source-not-proven", "parent": "rows-of-one-object",
                     "likely": "one-condition-open"},
    "AGGREGATE_IN_PYTHON": {
        "sum": "sum-over-rows", "max": "sum-over-rows", "min": "sum-over-rows", "len": "sum-over-rows",
        "len(set())": "sum-over-rows", "Counter": "sum-over-rows", "mean": "sum-over-rows", "fmean": "sum-over-rows",
        "median": "sum-over-rows", "mode": "sum-over-rows", "stdev": "sum-over-rows", "pstdev": "sum-over-rows",
        "any": "any-over-rows", "all": "any-over-rows", "accumulator": "loop-accumulator",
        "unproven": "source-not-proven", "parent": "rows-of-one-object", "likely": "one-condition-open",
        "long-table": "aggregate-over-long-table",
    },
    "QUERY_IN_PROPERTY": {"query": "query-property", "relation": "relation-property", "unproven": "source-not-proven",
                          "parent": "rows-of-one-object", "likely": "one-condition-open"},
    "LEN_OF_QUERYSET": {"query": "len-of-query", "relation": "len-of-relation", "unproven": "source-not-proven",
                        "likely": "one-condition-open"},
    "UNPAGINATED_LIST": {"list": "list-without-pagination", "unproven": "source-not-proven", "long-table": "whole-long-table",
                         "own-rows": "own-rows-that-grow"},
    "UNINDEXED_FILTER": {"filter": "filter-unindexed", "order_by": "order-unindexed", "unproven": "source-not-proven"},
    "SIMILAR_QUERY": {"rows": "same-rows", "subquery": "same-rows", "mixed": "same-rows", "check": "same-check",
                      "write": "same-write"},
    "NO_TRANSACTION": {"claimed-twice": "claimed-twice", "limit-passed": "limit-passed",
                       "second-row-breaks-get": "second-row-breaks-get", "second-row-breaks-question": "second-row-breaks-question", "balance-race": "balance-race"},
    "STATE_NOT_SAVED": {"change-dropped": "change-dropped", "field-not-in-update": "field-not-in-update"},
    "VALIDATOR_CHECKS_NOTHING": {"unique-check-off": "unique-check-off"},
    "SWALLOWED_ERROR": {"validity-not-read": "validity-not-read", "failed-write-hidden": "failed-write-hidden", "gathered-errors-dropped": "gathered-errors-dropped",
                        "unread-file-emptied": "unread-file-emptied"},
    "NON_IDEMPOTENT_HANDLER": {"repeated-by-retry": "repeated-by-retry"},
    "THREAD_LIFECYCLE": {"pool-error-unseen": "pool-error-unseen"},
    "UNBOUNDED_RETRY": {"retry-without-pause": "retry-without-pause"},
    "STALE_SAVE": {"other-field-lost": "other-field-lost"},
    "TASK_BEFORE_COMMIT": {"new-row-not-committed": "new-row-not-committed",
                           "changed-row-not-committed": "changed-row-not-committed",
                           "signal-inside-transaction": "signal-inside-transaction"},
    "EXTERNAL_IN_TRANSACTION": {"effect-before-rollback": "effect-before-rollback", "lock-held-while-waiting": "lock-held-while-waiting",
                                "an HTTP call": "http-call", "an e-mail": "mail", "a queued task": "queued-task"},
    # the value a text of a script repeats: of a plain constant, of a member of an enum or object
    "USE_EXISTING_CONSTANT": {"text": "string-literal", "member": "enum-member"},
    # where the constant of the same value is, the nearest one: this file, its folder
    "DUPLICATE_CONSTANT": {"same-file": "same-file", "same-name": "same-name", "same-folder": "same-folder"},
    "UNKNOWN_MEMBER": {"query-name": "query-name", "view-option": "view-option", "admin-option": "admin-option",
                       "filter-field": "filter-field", "method-name": "method-name",
                       "serializer-field": "serializer-field", "serializer-meta": "serializer-meta",
                       "form-option": "form-option", "form-key": "form-key", "hook-name": "hook-name",
                       "key-as-attribute": "key-as-attribute", "attribute-text": "attribute-text",
                       "own-attribute": "own-attribute", "object-attribute": "object-attribute", "method-attribute": "method-attribute", "builtin-attribute": "builtin-attribute",
                       "call-arguments": "call-arguments", "template-file": "template-file", "project-import": "project-import", "local-name": "local-name",
                       "lost-in-this-branch": "lost-in-this-branch", "dotted-path": "dotted-path", "log-field": "log-field"},
    "FRAMEWORK_IGNORES": {"event-with-lifespan": "event-with-lifespan", "declared-read-only": "declared-read-only", "declared-kwargs": "declared-kwargs",
                          "serializer-option": "serializer-option", "old-model-config": "old-model-config", "old-setting": "old-setting", "delete-view": "delete-view",
                          "choices-not-checked": "choices-not-checked", "validators-not-run": "validators-not-run"},
    "UTC_DAY": {"now-date": "now-date"},
    "CONTRACT_BROKEN": {"signal-receiver": "signal-receiver", "shadowed-route": "shadowed-route", "two-actions-one-path": "two-actions-one-path",
                        "queryset-of-class": "queryset-of-class", "formset-without-management": "formset-without-management", "name-in-class-body": "name-in-class-body"},
    "TEST_PROVES_NOTHING": {"half-known": "half-known", "any-status": "any-status", "source-text": "source-text",
                            "message-for-value": "message-for-value", "always-holds": "always-holds", "own-stand-in": "own-stand-in", "replaced-itself": "replaced-itself",
                            "check-under-condition": "check-under-condition", "prints-verdict": "prints-verdict", "answer-not-read": "answer-not-read", "empty-test": "empty-test", "constants-only": "constants-only"},
    "ROUTE_MISMATCH": {"route-name": "route-name", "route-arguments": "route-arguments",
                       "route-text": "route-text", "route-method": "route-method",
                       "route-address": "route-address", "viewset-action": "viewset-action"},
}


def sub_rule_of(code, form):
    """The sub-rule of a form; KeyError for a form without a sub-rule (a new form needs its sub-rule first)."""
    return SUB_RULES_BY_FORM[code][form]


def endpoint_test_form(finding):
    return "refusal-not-found" if finding[3] == "NO_DENIAL_TEST" and finding[4].startswith(DOUBTED) else finding[3]


def remarks_of(finding):
    """" (where the code itself refuses a stranger; what speaks against the finding)" of an endpoint without a test."""
    limit = LIMIT_IN_TEXT.search(finding[4])
    remarks = [LIMITED + ("line " + limit.group(2) if limit.group(1) == finding[1] else ":".join(limit.group(1, 2))) + limit.group(3)] if limit else []
    if finding[4].startswith(DOUBTED):
        remarks.append(finding[4][len(DOUBTED) + 2:].partition("): ")[0])
    return " ({})".format("; ".join(remarks)) if remarks else ""


# a sub-rule that took findings over from another one -> that one: who has allowed or turned off the first has done so with these too
SPLIT_OFF = {"DUPLICATE_FUNCTION/override-hint": "override", "DUPLICATE_FUNCTION/short-copy-hint": "short-copy", "ARGUMENT_LOST/forgotten-hint": "forgotten"}


def split_rule_id(rule_id):
    """(code, sub-rule) of "QUERY_IN_LOOP/get-per-row"; (rule_id, "") for a code without a sub-rule."""
    match = SUB_RULE_PATTERN.match(rule_id)
    return (match.group(1), match.group(2)) if match else (rule_id, "")


class Finding(tuple):
    """(severity, file_path, line_number, code, message, fix_hint) as before; .sub_rule: "" or "get-per-row"."""

    def __new__(cls, items, sub_rule="", strength=0, copied=None):
        finding = super().__new__(cls, items)
        finding.strength = strength   # of a likely copy: the strongest stand first in the report
        finding.copied = copied   # of a copy: (the files of the two sides, how much code they share, the place of the side nobody uses, [(file, line, name)] of the two
        # definitions, the files of all sides)
        finding.sub_rule = sub_rule
        finding.allowed_by = ""   # the allow comment token that turned it off, when it named a sub-rule
        return finding

    @property
    def rule_id(self):
        return "{}/{}".format(self[3], self.sub_rule) if self.sub_rule else self[3]

    def replaced(self, severity=None, message=None):
        return Finding((severity or self[0],) + self[1:4] + (message or self[4], self[5]), self.sub_rule, self.strength, self.copied)


def finding_rule_id(finding):
    """rule_id of a Finding, the code of a plain tuple."""
    return getattr(finding, "rule_id", finding[3])


def join_in_folders(findings, is_whole, key_of, tell):
    """Findings of one kind that are one decision: two or more of a top folder become one line (of the branch, when it is no whole project).
    key_of: finding -> its kind, "" for one that stays as it is; tell: (kind, folder or "", the findings) -> (message, fix hint)."""
    groups, said, gone = collections.defaultdict(list), {}, set()
    for finding in sorted((finding for finding in findings.findings if key_of(finding)), key=lambda finding: (finding[1], finding[2])):
        groups[key_of(finding), finding[1].partition("/")[0] if is_whole and "/" in finding[1] else ""].append(finding)
    for (kind, folder), (first, *others) in groups.items():
        if others:
            said[id(first)] = Finding((*first[:4], *tell(kind, folder, [first, *others])), first.sub_rule, first.strength)
            gone.update(map(id, others))
    findings.findings = [said.get(id(finding), finding) for finding in findings.findings if id(finding) not in gone]


OWN_CONFIG = " by the project's own config"
LINTERS = {"ruff": (OWN_CONFIG, "ruff check"), "wemake": (OWN_CONFIG, "flake8"), "eslint": (OWN_CONFIG, "npx eslint ."),
           "shellcheck": ("", "shellcheck <script>"), "ansible-lint": ("", "ansible-lint")}
LINTER_CODE_STARTS = tuple(name + " " for name in LINTERS)
LINTER_RULES_NAMED = 5


# A finding of the first code is dropped when a finding of a second code is on the same line
SUPERSEDED_BY = {
    "QUERY_IN_LOOP": ("N_PLUS_ONE", "SERIALIZER_QUERY"),
    "ruff PLR2004": ("USE_EXISTING_CONSTANT",),
    "XSS": ("eslint react/no-danger",),
    "ruff S105": ("SECRET_LITERAL",),
    "ruff S106": ("SECRET_LITERAL",),
    "ruff B011": ("ruff PT015",),   # assert False in a test: one finding
    # Partial duplicates of linters (the field linter_misses of the catalog): where the linter reports the line,
    # its finding stays; the own code is left for what the linter misses.
    # The ruff rules of the catalog field analog are added by superseded_by_codes().
    "CONTEXT_MANAGER": ("wemake WPS515",),
    "EXTERNAL_IN_TRANSACTION": ("TASK_BEFORE_COMMIT",),   # the same task.delay() inside atomic: one finding
    "ALREADY_CHECKED": ("DEAD_CHECK",),   # one condition with one answer: the branch that never runs says more
    "LEFT_BEHIND": ("DEAD_CHECK",),
}


class FindingList:
    def __init__(self):
        self.findings = []
        self.has_noted = False        # a Note names places that are not in the list (take_noted)
        self.seen_keys = set()        # (file, line, code): a stronger code on the line (remove_superseded)
        self.seen_rule_keys = set()   # (file, line, code, sub-rule): a repeat; two forms of a code on a line both stay

    def add(self, severity, file_path, line_number, code, message, fix_hint, sub_rule="", strength=0, copied=None, may_block=True):
        """may_block: False keeps a finding of a copy on CHECK whatever DUPLICATES_GATE says."""
        rule_key = (file_path, line_number, code, sub_rule)
        if rule_key in self.seen_rule_keys:
            return
        self.seen_rule_keys.add(rule_key)
        self.seen_keys.add((file_path, line_number, code))
        finding = Finding((severity, file_path, line_number, code, message, fix_hint), sub_rule, strength, copied)
        if finding.rule_id in COPIES_THAT_NEVER_BLOCK or not may_block:
            finding = finding.replaced(severity=CHECK)
        elif is_blocked_copy(finding.rule_id):
            finding = finding.replaced(severity=BLOCKING) if severity != BLOCKING else finding
        elif severity == BLOCKING and (code in CHECK_ONLY_CODES or finding.rule_id in CHECK_ONLY_CODES):
            finding = finding.replaced(severity=CHECK)
        self.findings.append(finding)

    def keep_one_per_code(self):
        """One finding per (file, line, code) after the allow comments: two forms of a code on a line are one fix
        for the reader; the first one stays."""
        seen, kept = set(), []
        for finding in self.findings:
            key = (finding[1], finding[2], finding[3])
            if key not in seen:
                seen.add(key)
                kept.append(finding)
        self.findings = kept

    def collapse_endpoint_tests(self):
        """NO_DENIAL_TEST and NO_QUERY_COUNT_TEST of a run become ENDPOINT_TESTS lines, one per kind of test, with
        every place: the reviewer reads one list, not a finding per endpoint. Each line is at the first place of
        its list."""
        places = collections.defaultdict(list)
        for finding in self.findings:
            if finding[3] in ENDPOINT_TEST_CODES:
                places[endpoint_test_form(finding)].append(finding)
        if not places:
            return
        self.findings = [finding for finding in self.findings if finding[3] not in ENDPOINT_TEST_CODES]
        texts = {"NO_DENIAL_TEST": "without a test that another user is denied: ",
                 "refusal-not-found": "where no test that another user is denied was recognized, but something speaks against the finding: ",
                 "NO_QUERY_COUNT_TEST": "without a test of the number of queries: "}
        denial_hint = "add a test that another user gets 403 or 404 where the endpoint serves objects of a user"
        hints = {"NO_DENIAL_TEST": denial_hint,
                 "refusal-not-found": "look for the test first; if there is none, " + denial_hint,
                 "NO_QUERY_COUNT_TEST": "add a test that counts the queries of the list "
                                        "(assertNumQueries/django_assert_num_queries)"}
        for form in texts:
            if not places[form]:
                continue
            first = places[form][0]
            named = ["{}:{}{}".format(finding[1], finding[2], remarks_of(finding)) for finding in places[form]]
            self.add(CHECK, first[1], first[2], "ENDPOINT_TESTS", "new endpoints {}{}.{}".format(
                texts[form], ", ".join(named), " A limit is where the code refuses a stranger, as far as the review sees: no test proves it."
                if any("(" + LIMITED in name for name in named) else ""),
                hints[form], sub_rule=sub_rule_of("ENDPOINT_TESTS", form))

    def take_linter_notes(self):
        """A review of the whole project: the findings of its linters go out of the list, a sentence for each linter comes back. The
        project runs these linters itself; thousands of their findings would bury what only this review finds."""
        counts = collections.defaultdict(collections.Counter)
        for finding in self.findings:
            if finding[3].startswith(LINTER_CODE_STARTS):
                linter, _, rule = finding[3].partition(" ")
                counts[linter][rule] += 1
        self.findings = [finding for finding in self.findings if not finding[3].startswith(LINTER_CODE_STARTS)]
        notes = []
        for linter, (owner, command) in LINTERS.items():
            rules = sorted(counts[linter].items(), key=lambda item: (-item[1], item[0]))
            if rules:
                named = ["{} {}".format(count, rule) for rule, count in rules[:LINTER_RULES_NAMED]]
                notes.append("{}: {} findings{}, {}{}; to list them: {}".format(
                    linter, sum(counts[linter].values()), owner, ", ".join(named), ", ..." if len(rules) > len(named) else "", command))
        return notes

    def remove_copies_of_unused(self):
        """One cause, one finding: when the report tells that nobody uses one side of a copy, there is nothing to join. Asked of what is left after the
        paths, the allow comments and the settings of the project; a guess takes nothing away."""
        unused = {(finding[1], finding[2]) for finding in self.findings if finding[3] == "UNUSED_NEW_CODE" and not finding.sub_rule.endswith("-hint")}
        self.findings = [finding for finding in self.findings if not (finding.copied and finding.copied[2] in unused)]

    def remove_superseded(self, are_linters_told=True):
        """are_linters_told: False when the report only counts the findings of the linters; an own finding stays then. A finding that will be
        hidden itself (its form is off by default, --only named its code or not) takes no other away: the line would be told by neither."""
        told = {(path, line, code) for path, line, code, sub_rule in self.seen_rule_keys
                if hidden_forms.isdisjoint((code, "{}/{}".format(code, sub_rule)))}
        superseded_by = superseded_by_codes()
        guesses = {(finding[1], finding[2], finding[3]) for finding in self.findings if finding.sub_rule.endswith("-hint")}   # a guess takes no proven finding away
        self.findings = [
            finding for finding in self.findings
            if not any((finding[1], finding[2], stronger_code) in told
                       for stronger_code in superseded_by.get(finding[3], ()) if ((finding[1], finding[2], stronger_code) not in guesses or finding.sub_rule.endswith("-hint"))
                       and (are_linters_told or not stronger_code.startswith(LINTER_CODE_STARTS)
                            or finding[3].startswith(LINTER_CODE_STARTS)))
        ]


@functools.lru_cache(maxsize=None)
def superseded_by_codes():
    """SUPERSEDED_BY plus the analog rules of the catalog: an own code with "analog": "ruff S113" is
    dropped on a line where the project ruff reported S113 (ruff runs only with the project ruff settings). An analog
    rule that the own code itself supersedes (ruff S105 under SECRET_LITERAL) stays as SUPERSEDED_BY says."""
    superseded_by = {code: tuple(stronger_codes) for code, stronger_codes in SUPERSEDED_BY.items()}
    try:
        catalog = read_rules_catalog()
    except (OSError, ValueError, KeyError):
        return superseded_by   # no catalog next to the script: only the fixed list
    for code, item in catalog.items():
        analog_rules = [rule for rule in (part.strip() for part in item.get("analog", "").split(","))
                        if rule.startswith("ruff ") and code not in superseded_by.get(rule, ())]
        known_rules = superseded_by.get(code, ())
        superseded_by[code] = known_rules + tuple(rule for rule in analog_rules if rule not in known_rules)
    return {code: stronger_codes for code, stronger_codes in superseded_by.items() if stronger_codes}


def codes_that_allow(code):
    """Short codes whose allow comment covers a finding: its own code and the codes of the same problem found by
    another check (XSS and eslint react/no-danger, SECRET_LITERAL and ruff S105)."""
    superseded_by = superseded_by_codes()
    related_codes = set(superseded_by.get(code, ())) | {code}
    related_codes.update(weaker_code for weaker_code, stronger_codes in superseded_by.items()
                         if code in stronger_codes)
    return {related_code.split()[-1] for related_code in related_codes}


DEF_LINE_PATTERN = re.compile(r"\s*(?:async\s+def|def|class)\s")


def lines_above_def(file_path, line_number):
    """The lines from the one above the first decorator to the one above the def or class of this line, () for any other line:
    a comment or a mark for a function stands on its def, but also where its decorators begin."""
    from raccode.index import parsed_repository_file   # index.py imports this module
    try:
        tree = parsed_repository_file(file_path)
    except MemoryError:   # a finding too many, not a report too few
        tree = None
    for node in ast.walk(tree) if tree is not None else ():
        if getattr(node, "decorator_list", None) and node.lineno == line_number:
            return range(min(decorator.lineno for decorator in node.decorator_list) - 1, line_number)
    return ()


def allow_comment_codes(source_lines, line_number, new_lines=frozenset(), more_lines=()):
    """Codes of "review-check: allow" comments and of "# noqa: X" linter rules on the line and on the line above; of
    more_lines (lines_above_def) only the review-check ones. Where the exceptions of the base count (EXCEPTIONS_VARIABLE), a review-check comment on a line the
    branch added (new_lines) does not (ALLOW_COMMENT); the comments in the old code still do."""
    allowed_codes = set()
    for nearby_line in {line_number, line_number - 1, *more_lines}:
        if not 1 <= nearby_line <= len(source_lines):
            continue
        allow_match = ALLOW_COMMENT_PATTERN.search(source_lines[nearby_line - 1])
        if allow_match and (nearby_line not in new_lines or not are_exceptions_of_the_base()):
            allowed_codes.update(map(present_code, allow_match.group(1).split(",")))
        if nearby_line < line_number - 1:
            continue
        nearby_text = source_lines[nearby_line - 1]
        noqa_match = NOQA_CODES_PATTERN.search(nearby_text)
        for token in noqa_match.group(1).split(",") if noqa_match else ():
            code = code_of_number(token.strip())
            if nearby_line == line_number or LINTER_RULE_PATTERN.match(code) or not nearby_text[:noqa_match.start()].strip():
                allowed_codes.add(code)   # the code of the line above keeps its own noqa for itself
    return allowed_codes


@functools.lru_cache(maxsize=None)
def codes_by_number():
    """{"RVC061": "N_PLUS_ONE"}: the numbers of the codes, the form of code every linter reads in a noqa."""
    try:
        return {item["number"]: code for code, item in read_rules_catalog().items() if item.get("number")}
    except (OSError, ValueError, KeyError):
        return {}


def code_of_number(code):
    """N_PLUS_ONE for RVC061, N_PLUS_ONE/certain for RVC061/certain; any other text as it is."""
    match = CODE_NUMBER_PATTERN.match(code)
    return codes_by_number().get(match.group(1), match.group(1)) + (match.group(2) or "") if match else present_code(code)


def number_of_code(rule_id):
    """RVC061/certain for N_PLUS_ONE/certain; a code without a number as it is."""
    code, sub_rule = split_rule_id(rule_id)
    number = next((number for number, name in codes_by_number().items() if name == code), code)
    return "{}/{}".format(number, sub_rule) if sub_rule else number


def noqa_of(source_line, linter_rule):
    """The match of the "# noqa: X" of the line that names the linter rule, or None."""
    noqa_match = NOQA_CODES_PATTERN.search(source_line)
    return noqa_match if noqa_match and linter_rule in re.split(r"\s*,\s*", noqa_match.group(1)) else None


def noqa_lacks_reason(source_line, linter_rule):
    """The line turns the linter rule off by a noqa and says nowhere in its comments why."""
    noqa_match = noqa_of(source_line, linter_rule)
    if not noqa_match:
        return False
    before = COMMENT_BEFORE_PATTERN.search(source_line[:noqa_match.start()])
    comments = "{} {}".format(before.group(1) if before else "", source_line[noqa_match.end():])
    return not re.search(r"[^\W\d_]{2}", SWITCH_TEXT_PATTERN.sub(" ", comments))


def drop_noqa_without_reason(finding, tokens, source_lines):
    """Takes the linter rule of NOQA_NEEDS_REASON out of tokens when the noqa of the finding (of its line, else of the
    line above) gives no reason; returns the sentence the finding gets for it, or ""."""
    linter_rule, what_to_do = NOQA_NEEDS_REASON.get(finding[3], ("", ""))
    if linter_rule not in tokens:
        return ""
    nearby_lines = [source_lines[number - 1] for number in (finding[2], finding[2] - 1) if 1 <= number <= len(source_lines)]
    silencing_line = next(line for line in nearby_lines if noqa_of(line, linter_rule))
    if not noqa_lacks_reason(silencing_line, linter_rule):
        return ""
    tokens.discard(linter_rule)
    return " The noqa: {} gives no reason: {}.".format(linter_rule, what_to_do)


def comment_allows(finding, tokens):
    """The token of an allow comment that turns the finding off, or "": "allow C" turns off every form of C,
    "allow C/S" only the form S; a related code (codes_that_allow) counts as before, a sub-rule only with its code."""
    allowed_codes = codes_that_allow(finding[3])
    finding_sub_rule = getattr(finding, "sub_rule", "")
    for token in sorted(tokens):
        code, sub_rule = split_rule_id(token)
        if code in allowed_codes and (not sub_rule or (code == finding[3] and sub_rule in (finding_sub_rule, SPLIT_OFF.get(finding.rule_id if finding_sub_rule else "")))):
            return token
    return ""


ALLOW_COMMENT_NOTE_START = "review-check: allow "


def allow_comment_problems(finding, tokens):
    """Notes for allow comment tokens near the finding that name its code with a sub-rule the code does not have:
    a typo turns nothing off."""
    problems = []
    for token in sorted(tokens):
        code, sub_rule = split_rule_id(token)
        if not sub_rule or code != finding[3] or sub_rule in sub_rule_ids(code):
            continue
        known = sub_rule_ids(code)
        close = difflib.get_close_matches(sub_rule, known, n=1)
        problems.append("{}{} at {}:{} turns nothing off: {} {}{} (allow {} turns off every form)".format(
            ALLOW_COMMENT_NOTE_START, token, finding[1], finding[2], code,
            "has no sub-rule " + sub_rule if known else "has no sub-rules",
            ", did you mean {}/{}?".format(code, close[0]) if close else "", code))
    return problems


def mark_allows(finding, marks, source_lines, more_lines=()):
    """The reason of a mark (false_findings.py) that turns the finding off, or "": the same file, a rule that allows its
    code (as a comment token), and its line or one of more_lines."""
    file_path, places = finding[1].replace("\\", "/"), (finding[2], *more_lines)
    return next((mark["reason"] for mark in marks if mark["file"] == file_path and comment_allows(finding, {mark["rule"].split()[-1]})
                 and is_at(mark, source_lines, places)), "")


def add_allow_comments(findings, changed_lines_by_file):
    """ALLOW_COMMENT on each line the branch added with a "review-check: allow" comment, where the exceptions of the base count
    (EXCEPTIONS_VARIABLE): it turns nothing off there. Elsewhere the comment does what its author wants."""
    if not are_exceptions_of_the_base():
        return
    for file_path, changed_lines in sorted(changed_lines_by_file.items()):
        source_lines = source_lines_of(read_text(file_path))
        for line_number in sorted(changed_lines):
            if ALLOW_COMMENT_PATTERN.search(source_lines[line_number - 1] if line_number <= len(source_lines) else ""):
                place = file_path + ":<line>"
                findings.add(BLOCKING, file_path, line_number, "ALLOW_COMMENT",
                             "a review-check: allow comment in new code: exceptions are kept out of the code here, "
                             "this comment turns nothing off.", "delete the comment; for a wrong finding {} {}".format(
                                 "run" if command_for_a_mark("<CODE>", place) else "write", allow_command("<CODE>", place)))


def allow_command(rule, place):
    """What to do about a wrong finding: the command of the program that starts the checks, without one a comment."""
    return command_for_a_mark(rule, place) or f'the comment "# noqa: {number_of_code(rule)}" at the end of the line {place}'


def what_allows(finding, source_lines, new_lines, marks):
    """(the token of a comment that turns the finding off or "", the reason of a mark or "", the sentence about a noqa without a reason, all tokens)."""
    line_number = finding[2]
    is_def = 1 <= line_number <= len(source_lines) and DEF_LINE_PATTERN.match(source_lines[line_number - 1])
    more_lines = lines_above_def(finding[1], line_number) if is_def else ()
    tokens = allow_comment_codes(source_lines, line_number, new_lines, more_lines)
    missing_reason = drop_noqa_without_reason(finding, tokens, source_lines)
    allowed_by = comment_allows(finding, tokens)
    return allowed_by, "" if allowed_by else mark_allows(finding, marks, source_lines, more_lines), missing_reason, tokens


def is_allowed_at(file_path, line_number, rule_ids, new_lines=frozenset()):
    """A comment or a mark at this line turns off a finding with one of these CODE/sub-rule."""
    text, marks = read_text(file_path) or "", [mark for mark in false_findings() if mark["file"] == file_path.replace("\\", "/")]
    if not marks and "noqa" not in text and "review-check" not in text:
        return False
    source_lines = source_lines_of(text)
    asked = (Finding((CHECK, file_path, line_number, code, "", ""), sub_rule) for code, sub_rule in map(split_rule_id, sorted(rule_ids)))
    return any(any(what_allows(finding, source_lines, new_lines, marks)[:2]) for finding in asked)


def apply_allow_comments(findings, notes=None, changed_lines_by_file=None):
    """Removes findings allowed by a mark (false_findings.py) or by "review-check: allow
    <CODE> <reason>" (or <CODE>/<sub-rule>) on their line or the line above in the old code, for a function also at its
    decorators (lines_above_def); returns the allowed ones.
    A noqa that needs a reason and gives none (NOQA_NEEDS_REASON) leaves the finding as a CHECK.
    A token with an unknown sub-rule of the code gives a note."""
    lines_by_file = {}
    kept_findings, allowed_findings = [], []
    marks = false_findings()
    for finding in findings.findings:
        file_path = finding[1]
        if file_path not in lines_by_file:
            lines_by_file[file_path] = source_lines_of(read_text(file_path))
        new_lines = (changed_lines_by_file or {}).get(file_path) or frozenset()
        allowed_by, mark, missing_reason, tokens = what_allows(finding, lines_by_file[file_path], new_lines, marks)
        if mark and isinstance(finding, Finding):
            finding.allowed_reason = mark
        allowed_by = allowed_by or ("mark" if mark else "")
        if split_rule_id(allowed_by)[1] and isinstance(finding, Finding):
            finding.allowed_by = allowed_by
        if notes is not None and not allowed_by:
            notes.extend(problem for problem in allow_comment_problems(finding, tokens) if problem not in notes)
        if missing_reason and not allowed_by:
            finding = finding.replaced(severity=CHECK, message=finding[4] + missing_reason)
        (allowed_findings if allowed_by else kept_findings).append(finding)
    findings.findings = kept_findings
    return allowed_findings


PROJECT_CONFIG_TEXT = "[tool.raccode] of pyproject.toml"
SIMPLE_RULE_KEYS = {"ignore", "check", "per-file-ignores", "reasons", "enable"}   # enable: read_enabled_codes
LINTER_CODE_PREFIXES = ("ruff ", "eslint ", "wemake ")   # codes of the linters in the report: "ruff S105"
LINTER_RULE_PATTERN = re.compile(r"\A[A-Z]{1,4}\d{2,4}\Z")   # a ruff or wemake rule without its prefix: PLR2004
RULES_CATALOG_FILE = os.path.join(PACKAGE_FOLDER, "data", "review-rules-catalog.json")
OPS_RULES_FILE = os.path.join(PACKAGE_FOLDER, "data", "ops-rules.json")
# The head of `--list-rules --markdown`, the tables of codes and kinds follow; docs/rules-reference.md is made from it (ci/rules_guide.py)
RULES_MARKDOWN_HEADER = """# All rules and their kinds

A rule has a code and a number. Most rules have several kinds: a kind is one form of the mistake with its own advice. The report names it after the
word `Rule:`, for example `N_PLUS_ONE/admin-list`. One rule with an example and the figures: `raccode --explain <CODE>`.

- **Level.** BLOCKING: repair it before you merge. CHECK: the reviewer decides. note: right less often than 7 times in 10, so the report only names the
  places in a line `Note:`; `--only <CODE>` puts them back into the list.
- **State.** What works without settings. A rule or a kind is off when more than 30 % of its findings were not worth a change, when too few of them were
  read to know, or when a linter finds the same. Switch it on in the settings of the project: `enable = ["<CODE>"]` or `enable = ["<CODE>/<kind>"]`;
  everything at once: `all-codes = true`.
- **Turn off.** "only to CHECK" is a rule about security: the settings of a project can make it CHECK, but cannot remove it.
- **Linter.** A linter rule that finds a part of the same. The rule here is for what the linter does not find; `--explain` says what that is.

The report also shows findings of the linters of your project: `ruff <rule>`, `wemake WPS<number>`, `eslint <rule>`. They are turned off in the same way.
ESLint runs with the settings of your project, no rules are added: its "error" is BLOCKING, its "warn" is CHECK, only changed lines count. Without
settings of ESLint or without `node_modules/eslint` the report has one note about it.

How to turn off a finding:

- One line: `# noqa: RVC061` at its end, with the number from the table; in JavaScript `// noqa: RVC061`.
- The project: `ignore`, `check` and `per-file-ignores` in the table `[tool.raccode]` of `pyproject.toml` or in `raccode.toml`.

## Rules

| Code | Number | Area | Level | State | Turn off | Linter | What it finds |
|---|---|---|---|---|---|---|---|"""
KINDS_MARKDOWN_HEADER = """
## Kinds

`<CODE>` in `noqa` and in the settings means all kinds of the rule, `<CODE>/<kind>` means one.

| Kind | Level | State | What it finds |
|---|---|---|---|"""
PROJECT_RULE_KEYS = {"code", "paths", "as", "reason", "decision"}
PROJECT_RULE_ACTIONS = ("off", "check")
MINIMUM_RULE_REASON_LENGTH = 15   # a reason a reviewer can check, not "ok" or "legacy"
# A project may lower these to CHECK, never turn them off: a mistake there is a hole, not noise
SECURITY_CODES = {"XSS", "eslint react/no-danger", "SECRET_LITERAL", "CSRF_EXEMPT", "NO_CSRF_TOKEN", "ALLOW_ANY",
                  "OBJECT_NOT_FILTERED", "QUERYSET_NOT_FILTERED", "WRITABLE_OWNER", "MASS_ASSIGNMENT", "NO_DENIAL_TEST",
                  "TOKEN_IN_STORAGE", "LOG_REQUEST_DATA", "HTTP_WITHOUT_TIMEOUT",
                  "ANSIBLE_NO_CERT_CHECK", "ANSIBLE_PLAIN_SECRET", "ANSIBLE_SECRET_NO_LOG"}
# The security codes the catalog may switch off by default: almost no finding of theirs is right, so they hide the others.
# A person decides on each one; no measurement alone adds a code here. CODE/sub-rule: only that part, the rest stays on
SECURITY_CODES_MAY_BE_OFF = {"ALLOW_ANY", "ALLOW_ANY/no-default-permission", "QUERYSET_NOT_FILTERED", "CSRF_EXEMPT", "LOG_REQUEST_DATA/unknown-body"}


def is_security_code(code):
    """A sub-rule of a security code is a security code too (the part before /)."""
    code = split_rule_id(code)[0]
    return code in SECURITY_CODES or code.startswith("ruff S")


def is_always_on(code):
    """A security code, or one CODE/sub-rule of it, the noise budget never hides."""
    return is_security_code(code) and not {code, split_rule_id(code)[0]} & SECURITY_CODES_MAY_BE_OFF


@functools.lru_cache(maxsize=None)
def read_rules_catalog():
    """Codes of the report from data/review-rules-catalog.json: code -> entry."""
    with open(RULES_CATALOG_FILE, encoding="utf-8") as handle:
        catalog = {item["code"]: item for item in json.load(handle)}
    return with_ops_rules(catalog) if ops_areas() else catalog


def with_ops_rules(catalog):
    """The catalogue with data/ops-rules.json: "rules" says after which code a group of rules stands, "texts" the fields another rule has with them."""
    with open(OPS_RULES_FILE, encoding="utf-8") as handle:
        added = json.load(handle)
    joined = {}
    for code, item in catalog.items():
        joined[code] = item
        joined.update((rule["code"], rule) for rule in added["rules"].get(code, ()))
    for rule_id, fields in added["texts"].items():
        code, kind = split_rule_id(rule_id)
        entry = next(item for item in joined[code]["sub_rules"] if item["id"] == kind) if kind else joined[code]
        entry.update(fields)
    return joined


@functools.lru_cache(maxsize=None)
def read_sub_rules(code):
    """Sub-rules of a code from the catalog ("sub_rules", optional): a tuple of entries with id, what_en, what_ru,
    example, not_flagged, fix_en. Empty for a code without them or without the catalog."""
    try:
        item = read_rules_catalog().get(code)
    except (OSError, ValueError, KeyError):
        return ()
    return tuple(item.get("sub_rules", ())) if item else ()


def sub_rule_ids(code):
    return [sub_rule["id"] for sub_rule in read_sub_rules(code)]


# Noise budget: a code noisier than this on the corpus is off by default
NOISE_BUDGET_PERCENT = 30
ALL_CODES_SETTING = "REVIEW_ALL_CODES"   # on: every code, also the ones off by default (corpus measurements)


@functools.lru_cache(maxsize=None)
def default_off_entries():
    """Rule ids off by default: "default_off" of a code or of a sub-rule in the catalog -> {"noise", "reason_en"}.
    A security code is off only when SECURITY_CODES_MAY_BE_OFF names it (check_package.py rejects the others)."""
    try:
        catalog = read_rules_catalog()
    except (OSError, ValueError, KeyError):
        return {}
    entries = {}
    for item in catalog.values():
        if item.get("default_off"):
            entries[item["code"]] = item["default_off"]
        for sub_rule in item.get("sub_rules", ()):
            if sub_rule.get("default_off"):
                entries["{}/{}".format(item["code"], sub_rule["id"])] = sub_rule["default_off"]
    return {rule_id: entry for rule_id, entry in entries.items() if not is_always_on(rule_id)}


def default_off_entry(rule_id):
    """The "default_off" entry of a code or of CODE/sub-rule (its own, then of its code); None when it is on."""
    entries = default_off_entries()
    return entries.get(rule_id) or entries.get(split_rule_id(rule_id)[0])


def is_off_by_default(rule_id, enabled_codes):
    """True: the finding is hidden. "enable" of the project names the code (every form) or CODE/sub-rule."""
    if rule_id in enabled_codes or split_rule_id(rule_id)[0] in enabled_codes:
        return False
    return default_off_entry(rule_id) is not None


def turn_on_hint(rule_id):
    return "{}, or the setting {}={}".format(decision_text("enable", rule_id), ALL_CODES_SETTING, SETTING_ON)


def passed_decisions():
    """(the decisions passed in the file of DECISIONS_FILE_VARIABLE, how the report calls the place they come from; "" when none are passed)."""
    data = passed_file(DECISIONS_FILE_VARIABLE)[0]
    return {key: value for key, value in data.items() if key != "source"}, str(data.get("source") or DECISIONS_FILE_VARIABLE) if data else ""


def written_decision(key, rule_id, mask=""):
    """The decision as the project writes it: JSON for passed ones, else TOML."""
    signs = ('{{"{}": {}}}', '{{"{}": {}}}') if passed_decisions()[1] else ("{} = {}", '{{"{}" = {}}}')
    codes = '["{}"]'.format(rule_id)
    return signs[0].format(key, signs[1].format(mask, codes) if mask else codes)


def where_to_decide():
    return (passed_decisions()[1] or PROJECT_CONFIG_TEXT) + (" of the base branch" if are_exceptions_of_the_base() else "")


def decision_text(key, rule_id):
    return "{} in {}".format(written_decision(key, rule_id), where_to_decide())


def default_off_line(rule_id):
    """--explain line of a code off by default; empty for a code that is on."""
    entry = default_off_entry(rule_id)
    if entry is None:
        return ""
    return "Off by default: noise {} ({}). Turn on: {}.".format(entry["noise"], entry["reason_en"],
                                                                turn_on_hint(rule_id))


def configs_that_count(base_commit):
    """The settings files that turn findings off: of the disk, or of the base commit (EXCEPTIONS_VARIABLE)."""
    return configs_of_commit(base_commit) if are_exceptions_of_the_base() else configs_on_disk()


def configs_of_commit(commit):
    if not commit:
        return []
    listed = run_git(["grep", "-l", "-z", "-e", project_config.TABLE_NAME, "-e", "=", commit, "--",
                      *(":(glob)**/" + name for name in project_config.CONFIG_FILES)]) or ""
    paths = [path.partition(":")[2] for path in listed.split("\0") if path]
    folders = {os.path.dirname(path) for path in paths} - {""}
    return project_config.read_configs(lambda name: read_base_version(commit, name) if name in paths else None, sorted(
        (folder for folder in folders if folder.count("/") < project_config.MOST_FOLDERS_DEEP), key=lambda folder: (folder.count("/"), folder)))


def changes_the_config(base_commit):
    """The settings file whose settings this branch changes, or ""."""
    before, now = ({config.file: config.table for config in configs} for configs in (configs_of_commit(base_commit), configs_on_disk()))
    return next((name for name in (*now, *before) if now.get(name) != before.get(name)), "")


def read_enabled_codes(base_commit, notes):
    """"enable" of the decisions of the project: codes off by default that it turns on."""
    enabled_codes = enabled_codes_of(*passed_decisions(), notes)
    for config in configs_that_count(base_commit):
        enabled_codes |= enabled_codes_of(config.table, config.file, notes)
    return enabled_codes


def enabled_codes_of(data, source, notes):
    codes = data.get("enable", []) if isinstance(data, dict) else []
    if not (isinstance(codes, list) and all(isinstance(code, str) for code in codes)):
        notes.append('{} "enable" not applied: it is a list of codes'.format(source))
        return set()
    enabled_codes = set()
    for code in map(code_of_number, map(str.strip, codes)):
        problem = unknown_code_problem(code)
        if problem:
            notes.append('{} "enable": {}'.format(source, problem))
            continue
        enabled_codes.add(code)
    return enabled_codes


def shows_all_codes():
    return read_setting(ALL_CODES_SETTING, SETTING_OFF).strip().lower() == SETTING_ON


def find_silent_codes(base_commit, asked_codes=()):
    """The CODE/sub-rule of which hide_default_off keeps no finding, and the codes all of whose sub-rules are such.
    asked_codes: named by --only, they are looked for."""
    if not default_off_entries() or shows_all_codes():
        return set()
    enabled_codes = read_enabled_codes(exceptions_commit(base_commit), [])   # its notes come from hide_default_off
    silent = set()
    for code in {split_rule_id(rule_id)[0] for rule_id in default_off_entries()} - set(asked_codes):
        if is_always_on(code) or read_check_mode(code + "_CHECK") == SETTING_BLOCK:
            continue
        rule_ids = ["{}/{}".format(code, sub_rule) for sub_rule in sub_rule_ids(code)] or [code]
        hidden = {rule_id for rule_id in rule_ids if is_off_by_default(rule_id, enabled_codes) and not is_blocked_copy(rule_id)}
        silent.update(hidden)
        if len(hidden) == len(rule_ids) and not is_blocked_copy(code):
            silent.add(code)
    return silent


def hide_default_off(findings, base_commit, notes):
    """Noise budget: drops the findings of codes off by default, unless "enable" of the project or REVIEW_ALL_CODES
    turns them on, or the check setting of the code (ASSERT_SWALLOWED_CHECK) is block: the team chose to block it.
    Returns the Note for the end of the report; empty when nothing was hidden. A code of which the report shows another
    form is named with the hidden form: the reader sees the code above and would not believe that it is off."""
    if not default_off_entries() or shows_all_codes():
        return ""
    enabled_codes = read_enabled_codes(exceptions_commit(base_commit), notes)
    hidden, kept, shown_codes = collections.Counter(), [], set()
    for finding in findings.findings:
        rule_id = finding_rule_id(finding)
        if finding[3] in ENDPOINT_TEST_CODES:   # printed later as ENDPOINT_TESTS (collapse_endpoint_tests): its entry
            rule_id = "ENDPOINT_TESTS/" + sub_rule_of("ENDPOINT_TESTS", endpoint_test_form(finding))
        if is_always_on(finding[3]):   # NO_DENIAL_TEST: the noise budget never hides a security check
            kept.append(finding)
        elif read_check_mode(finding[3] + "_CHECK") == SETTING_BLOCK:   # set by the team, not a default
            kept.append(finding)
        elif is_blocked_copy(rule_id):   # DUPLICATES_GATE: the team blocks copies
            kept.append(finding)
        elif is_off_by_default(rule_id, enabled_codes):
            hidden[rule_id] += 1
            continue
        else:
            kept.append(finding)
        shown_codes.add(split_rule_id(rule_id)[0])
    findings.findings = kept
    names = {rule_id if split_rule_id(rule_id)[0] in shown_codes else split_rule_id(rule_id)[0] for rule_id in hidden}
    told = []
    if hidden:
        told.append("{} findings of {} codes are off by default (noise above {} % on the corpus, or too few to prove): {}".format(
            sum(hidden.values()), len({split_rule_id(rule_id)[0] for rule_id in hidden}), NOISE_BUDGET_PERCENT, ", ".join(sorted(names))))
    if codes_not_run:
        told.append("off by default and not looked for: " + ", ".join(sorted(codes_not_run)))
    if not told:
        return ""
    return '{}; turn on: "enable" in {} or {}={}'.format("; ".join(told), passed_decisions()[1] or PROJECT_CONFIG_TEXT, ALL_CODES_SETTING, SETTING_ON)


@functools.lru_cache(maxsize=None)
def noted_rules():
    """Rule ids with "in_note" in the catalog: less than 70 % of their findings are right, and they are about access. They stay out of
    the list, and a Note names every place: a hole must not disappear with them."""
    return {"{}/{}".format(code, sub_rule["id"]) for code, item in read_rules_catalog().items() for sub_rule in item.get("sub_rules") or () if sub_rule.get("in_note")}


def is_asked_by_name(rule_id, base_commit, asked):
    """--only, "enable" of the project, REVIEW_ALL_CODES or the check setting of the code asks for every finding of the rule."""
    code = split_rule_id(rule_id)[0]
    return bool(shows_all_codes() or code in asked or {rule_id, code} & read_enabled_codes(exceptions_commit(base_commit), [])
                or read_check_mode(code + "_CHECK") == SETTING_BLOCK)


def take_noted(findings, base_commit, asked, command):
    """Takes the findings of noted_rules() out of the list; [Note], one per code. They stay in it when --only, "enable" of the project,
    REVIEW_ALL_CODES or the check setting of the code asks for them. command: how to list them."""
    if shows_all_codes():
        return []
    enabled, places, kept = None, collections.defaultdict(lambda: collections.defaultdict(set)), []
    for finding in findings.findings:
        rule_id = "ENDPOINT_TESTS/" + sub_rule_of("ENDPOINT_TESTS", endpoint_test_form(finding)) if finding[3] in ENDPOINT_TEST_CODES else finding_rule_id(finding)
        if rule_id in noted_rules() and enabled is None:
            enabled = read_enabled_codes(exceptions_commit(base_commit), [])   # its notes come from hide_default_off
        if rule_id not in noted_rules() or finding[3] in asked or {rule_id, split_rule_id(rule_id)[0]} & enabled or read_check_mode(
                finding[3] + "_CHECK") == SETTING_BLOCK:
            kept.append(finding)
        else:
            places[finding[3]][finding[1]].add(finding[2])
    findings.findings, findings.has_noted = kept, bool(places)
    return ["{}: {} more place{} to check by hand, a finding of this kind is right less often than 7 times in 10: {}; to list {} with the reasons: {} --only {}".format(
        code, count, "" if count == 1 else "s", "; ".join("{}:{}".format(path, ", ".join(map(str, sorted(files[path])))) for path in sorted(files)),
        "it" if count == 1 else "them", command, code) for code, files in sorted(places.items()) for count in [sum(map(len, files.values()))]]


def default_state(rule_id):
    """"on", "off" or "2 of 5 kinds": what of a code or of CODE/kind works without settings of the project."""
    if default_off_entry(rule_id):
        return "off"
    kinds = sub_rule_ids(rule_id)
    working = [kind for kind in kinds if not default_off_entry("{}/{}".format(rule_id, kind))]
    return "on" if len(working) == len(kinds) else "{} of {} kinds".format(len(working), len(kinds)) if working else "off"


def rule_level(item, sub_rule=None):
    """The level printed for a code (or one of its sub-rules): CHECK_ONLY_CODES holds codes and code/sub-rule ids;
    DUPLICATES_GATE block makes DUPLICATE_CODES and BLOCKING_COPIES blocking."""
    if sub_rule is not None and "{}/{}".format(item["code"], sub_rule["id"]) in COPIES_THAT_NEVER_BLOCK:
        return CHECK
    if is_blocked_copy(item["code"] if sub_rule is None else "{}/{}".format(item["code"], sub_rule["id"])):
        return BLOCKING
    if item["code"] in CHECK_ONLY_CODES:
        return CHECK
    if sub_rule is not None and "{}/{}".format(item["code"], sub_rule["id"]) in CHECK_ONLY_CODES:
        return CHECK
    return (sub_rule or {}).get("severity", item["severity"])   # a kind has its own when the checks print another level than for the code


def markdown_cell(text):
    return text.replace("|", "\\|")


def rules_markdown(catalog):
    """--list-rules --markdown: every code and every kind as tables."""
    lines = [RULES_MARKDOWN_HEADER]
    lines += ["| `{}` | {} | {} | {} | {} | {} | {} | {} |".format(
        item["code"], item.get("number", ""), item["area"], rule_level(item), default_state(item["code"]),
        "only to CHECK" if is_security_code(item["code"]) else "yes", markdown_cell(item["analog"]), markdown_cell(item["what_en"])) for item in catalog.values()]
    kinds = [(item, sub_rule) for item in catalog.values() for sub_rule in read_sub_rules(item["code"])]
    if kinds:
        lines.append(KINDS_MARKDOWN_HEADER)
    lines += ["| `{0}` | {1} | {2} | {3} |".format(
        rule_id, "note" if sub_rule.get("in_note") else rule_level(item, sub_rule), default_state(rule_id), markdown_cell(sub_rule["what_en"]))
        for item, sub_rule in kinds for rule_id in ["{}/{}".format(item["code"], sub_rule["id"])]]
    return "\n".join(lines)


def list_rules(as_markdown):
    """--list-rules: one line per code of the report; --markdown: the tables of docs/rules-reference.md."""
    catalog = read_rules_catalog()
    if as_markdown:
        print(rules_markdown(catalog))
        return 0
    sub_rule_count = sum(len(read_sub_rules(code)) for code in catalog)
    print("Codes of the report: {}{}. Level: BLOCKING (fix before push), CHECK (the reviewer decides). "
          "Off: no = a security code, a project only makes it CHECK.".format(
              len(catalog), ", sub-rules: {}".format(sub_rule_count) if sub_rule_count else ""))
    print("{:<26} {:<7} {:<10} {:<8} {:<3} {}".format("CODE", "NUMBER", "AREA", "LEVEL", "OFF", "WHAT IT CATCHES [overlapping linter rule]"))
    for item in catalog.values():
        print("{:<26} {:<7} {:<10} {:<8} {:<3} {}{}".format(
            item["code"], item.get("number", ""), item["area"], rule_level(item), "no" if is_security_code(item["code"]) else "yes",
            item["what_en"], " [{}]".format(item["analog"]) if item["analog"] else ""))
        for sub_rule in read_sub_rules(item["code"]):
            print("  {:<24} {:<10} {:<8} {:<3} {}".format(
                "/" + sub_rule["id"], "", rule_level(item, sub_rule), "no" if is_security_code(item["code"]) else "yes",
                sub_rule["what_en"]))
    print("The report also has linter codes: ruff <rule> (ruff rule <rule>), wemake WPS<number>, eslint <rule>; "
          "they are turned off the same way.")
    if default_off_entries():
        print("Off by default (noise above {} % on the corpus, or too few to prove): {}; turn on: {}.".format(
            NOISE_BUDGET_PERCENT, ", ".join(default_off_entries()), turn_on_hint("<CODE>")))
    print("One code: {} --explain <CODE>{}.".format(checks_command(), " or <CODE>/<sub-rule>" if sub_rule_count else ""))
    return 0


def explain_sub_rule(code, sub_rule_id):
    """--explain CODE/sub-rule: one form of a code."""
    catalog = read_rules_catalog()
    item = catalog.get(code)
    if item is None:
        close_codes = difflib.get_close_matches(code, list(catalog), n=3)
        print("{} is not a code of the report.{} All codes: {} --list-rules.".format(
            code, " Did you mean: {}?".format(", ".join(close_codes)) if close_codes else "", checks_command()))
        return 2
    sub_rule = next((entry for entry in read_sub_rules(code) if entry["id"] == sub_rule_id), None)
    if sub_rule is None:
        known = sub_rule_ids(code)
        close = difflib.get_close_matches(sub_rule_id, known, n=3)
        print("{}/{} is not a sub-rule of the report: {}.{} The whole code: {} --explain {}.".format(
            code, sub_rule_id, "sub-rules of {}: {}".format(code, ", ".join(known)) if known
            else "{} has no sub-rules".format(code),
            " Did you mean: {}?".format(", ".join("{}/{}".format(code, name) for name in close)) if close else "",
            checks_command(), code))
        return 2
    rule_id = "{}/{}".format(code, sub_rule_id)
    security = is_security_code(code)
    print("{} ({}, level {}; {})".format(rule_id, item["area"], rule_level(item, sub_rule),
                                          "a security code: a project can only make it CHECK" if security
                                          else "a project can turn it off"))
    print("What: " + sub_rule["what_en"])
    print("Why: " + item["why_en"])
    print("Example:")
    for line in sub_rule["example"].splitlines():
        print("    " + line)
    print("Fix: " + sub_rule["fix_en"])
    if sub_rule.get("not_flagged"):
        print("Not flagged: " + sub_rule["not_flagged"])
    if default_off_line(rule_id):
        print(default_off_line(rule_id))
    if rule_id in noted_rules():
        print("Right less often than 7 times in 10: the report names its places in a Note. To have it in the list: --only {}, {}.".format(
            "NO_DENIAL_TEST" if code == "ENDPOINT_TESTS" else code, turn_on_hint(rule_id)))
    print('Turn off on one line: {} (this form only; "{}" turns off every form).'.format(
        allow_command(rule_id, "<file>:<line>"), code))
    print("Project decision: {}{}.".format(
        decision_text("check" if security else "ignore", rule_id),
        '; "ignore" of a security code is applied as "check"' if security else ", or {} makes it CHECK".format(written_decision("check", rule_id))))
    return 0


def explain_rule(code):
    """--explain: what a code catches, why, an example, the fix, what it skips, how to turn it off."""
    code = code_of_number(code.strip())
    sub_rule_match = SUB_RULE_PATTERN.match(code)
    if sub_rule_match:   # before the linter branches: QUERY_IN_LOOP/get-per-row is a form of an own code
        return explain_sub_rule(sub_rule_match.group(1), sub_rule_match.group(2))
    if code.startswith("ruff ") or LINTER_RULE_PATTERN.match(code) and not code.startswith("WPS"):
        print("{} is a ruff rule: run `ruff rule {}`. Turn it off as any code: \"ruff {}\".".format(
            code, code.split()[-1], code.split()[-1]))
        return 0
    if code.startswith(("wemake ", "WPS")):
        print("{} is a wemake-python-styleguide rule: https://wemake-python-styleguide.rtfd.io, search {}. It runs "
              "with the flake8 settings of the project; turn it off there or as any code: \"wemake {}\".".format(
                  code, code.split()[-1], code.split()[-1]))
        return 0
    if code.startswith("eslint "):
        print("{} is an ESLint rule: https://eslint.org/docs/latest/rules/ or the docs of its plugin.".format(code))
        return 0
    catalog = read_rules_catalog()
    item = catalog.get(code) or catalog.get(code.upper())
    if item is None:
        close_codes = difflib.get_close_matches(code.upper(), list(catalog), n=3)
        print("{} is not a code of the report.{} All codes: {} --list-rules.".format(
            code, " Did you mean: {}?".format(", ".join(close_codes)) if close_codes else "", checks_command()))
        return 2
    code = item["code"]
    security = is_security_code(code)
    print("{} ({}, {}, level {}; {})".format(code, item.get("number", ""), item["area"], rule_level(item),
                                          "a security code: a project can only make it CHECK" if security
                                          else "a project can turn it off"))
    print("What: " + item["what_en"])
    print("Why: " + item["why_en"])
    print("Example:")
    for line in item["example"].splitlines():
        print("    " + line)
    print("Fix: " + item["fix_en"])
    if item["notes"]:
        print("Not flagged: " + item["notes"])
    if item["analog"]:
        print("Linter rules that overlap: {}; this code adds what they miss: {}.".format(
            item["analog"], item["linter_misses"]))
    else:
        print("Linter rules that overlap: none in ruff or wemake.")
    sub_rules = read_sub_rules(code)
    if sub_rules:
        print("Sub-rules (one form each: --explain {}/<sub-rule>):".format(code))
        for sub_rule in sub_rules:
            print("    {}/{}: {}".format(code, sub_rule["id"], sub_rule["what_en"]))
    if default_off_line(code):
        print(default_off_line(code))
    print('Turn off on one line: {}.{}'.format(
        allow_command(code, "<file>:<line>"), ' One form only: "{}/<sub-rule>" in place of the code.'.format(code)
        if sub_rules else ""))
    if security:
        print('Project decision: {} makes it CHECK; "ignore" of a security code is applied as "check".'.format(decision_text("check", code)))
    else:
        print("Project decision: {} everywhere, {} on some paths, {} makes it CHECK.".format(
            decision_text("ignore", code), written_decision("per-file-ignores", code, "scripts/*"), written_decision("check", code)))
    return 0


def read_project_rules(notes, base_commit):
    """The decisions of the project that turn findings off: its settings (project_config.py) and what the program that starts the checks passes."""
    notes.extend(problems_of_passed_files() + problems_of_marks())
    return rules_of_config(notes, base_commit) + rules_of_decisions(notes, base_commit)


def rules_of_config(notes, base_commit):
    """The rules of the files raccode.toml and of the tables [tool.raccode] in pyproject.toml."""
    if are_exceptions_of_the_base() and changes_the_config(base_commit):
        notes.append(READ_FROM_THE_BASE_NOTE.format(changes_the_config(base_commit)))
    return [{"config": config, **rule} for config in configs_that_count(base_commit) for rule in rules_of_file(config, notes)]


def rules_of_file(config, notes):
    source, data, problem = config[:3]
    if problem:
        notes.append("{} {}".format(source, problem))
    if project_config.unknown_keys(data):
        notes.append("{}: unknown keys not applied: {} (known: {})".format(source, ", ".join(project_config.unknown_keys(data)), ", ".join(
            sorted(project_config.RULE_KEYS | set(project_config.SETTING_KEYS)))))
    rules = [{"number": '"exclude"', "code": "*", "paths": masks, "as": "off", "reason": "", "decision": "", "count": 0, "config": owner}
             for owner, masks in excluded_paths(config, notes)]
    codes = data.get("ignore")
    if isinstance(codes, list):
        data = {**data, "ignore": [code for code in codes if not is_written_path(config, code)]}
    return rules + simple_project_rules(data, notes, source)


READ_FROM_THE_BASE_NOTE = "{}: the settings that turn findings off are read from the base, the new ones work after the merge"


def rules_of_decisions(notes, base_commit):
    """Rules of the passed decisions (DECISIONS_FILE_VARIABLE): the keys of the settings of a project, and "rules", each with its reason and the
    place where it was decided: without them it is not applied (a note says which and why)."""
    data, source = passed_decisions()
    if are_exceptions_of_the_base() and os.path.isfile(source) and read_text(source) != (read_base_version(base_commit, source) if base_commit else None):
        notes.append(READ_FROM_THE_BASE_NOTE.format(source))
    unknown_keys = set(data) - SIMPLE_RULE_KEYS - {"rules"}
    if unknown_keys:
        notes.append("{}: unknown keys not applied: {} (known: ignore, check, per-file-ignores, reasons, enable, rules)".format(
            source, ", ".join(sorted(unknown_keys))))
    items = data.get("rules", [])
    if not isinstance(items, list):
        notes.append('{}: "rules" not applied: it is a list of rules'.format(source))
        items = []
    items = [{**item, "code": present_code(item["code"].strip())} if isinstance(item, dict) and isinstance(item.get("code"), str) else item for item in items]
    rules = []
    for number, item in enumerate(items, start=1):
        problem = project_rule_problem(item)
        if problem:
            notes.append("{} rule {} not applied: {}".format(source, number, problem))
            continue
        paths = item.get("paths", ["*"])
        action = item["as"]
        if action == "off" and is_security_code(item["code"]):
            notes.append("{} rule {}: {} is a security check, it is made CHECK, not turned off".format(
                source, number, item["code"]))
            action = "check"
        rules.append({"number": number, "code": item["code"], "paths": [paths] if isinstance(paths, str) else paths,
                      "as": action, "reason": item["reason"].strip(), "decision": item["decision"].strip(),
                      "count": 0})
    return rules + simple_project_rules(data, notes, source)


def simple_project_rules(data, notes, source):
    """Rules of the linter-like keys: "per-file-ignores" (mask -> codes off there), "ignore" (codes off everywhere),
    "check" (codes made CHECK everywhere), "reasons" (code -> why, optional). An unknown code is not applied (a note
    names the closest code: a typo turns nothing off); a security code is made CHECK, not turned off."""
    reasons = data.get("reasons", {})
    if not isinstance(reasons, dict):
        notes.append('{}: "reasons" not applied: it is an object {{"<code>": "<why>"}}'.format(source))
        reasons = {}
    reasons = {present_code(code): reason for code, reason in reasons.items()}
    listings = []
    per_file = data.get("per-file-ignores", {})
    if isinstance(per_file, dict):
        listings += [("per-file-ignores " + mask, codes, [mask], "off") for mask, codes in per_file.items()]
    else:
        notes.append('{}: "per-file-ignores" not applied: it is an object {{"<mask>": [codes]}}'.format(
            source))
    listings += [(key, data.get(key, []), ["*"], "off" if key == "ignore" else "check") for key in ("ignore", "check")]
    rules = []
    for label, codes, paths, action in listings:
        if not (isinstance(codes, list) and all(isinstance(code, str) for code in codes)):
            notes.append('{} "{}" not applied: it is a list of codes'.format(source, label))
            continue
        for code in map(code_of_number, map(str.strip, codes)):
            problem = unknown_code_problem(code)
            if problem:
                notes.append('{} "{}": {}'.format(source, label, problem))
                continue
            rule_action = action
            if action == "off" and is_security_code(code):
                notes.append('{} "{}": {} is a security check, it is made CHECK, not turned off'.format(
                    source, label, code))
                rule_action = "check"
            reason = reasons.get(code) or reasons.get(number_of_code(code))
            rules.append({"number": '"{}"'.format(label), "code": code, "paths": paths, "as": rule_action,
                          "reason": reason.strip() if isinstance(reason, str) else "", "decision": "", "count": 0})
    return rules


# Sub-rules the package no longer has: a project that still names one gets no note, there is nothing left to turn off or on
REMOVED_SUB_RULES = {
    "USE_EXISTING_CONSTANT": {"same-place", "same-name", "same-values", "same-text", "collection", "imported-text", "only-name", "same-module", "number", "weak-values"},
    "DUPLICATE_CONSTANT": {"other-folder", "same-meaning"},
}


def unknown_code_problem(code):
    """Why a code of the project rules is not a code of the report; empty for a known one."""
    if code.startswith(LINTER_CODE_PREFIXES) and len(code.split()) == 2:
        return ""
    catalog = read_rules_catalog()
    if code in catalog or code == "ENDPOINT_TESTS":
        return ""
    base_code, sub_rule = split_rule_id(code)
    if sub_rule and base_code in catalog:
        known = sub_rule_ids(base_code)
        if sub_rule in known or sub_rule in REMOVED_SUB_RULES.get(base_code, ()):
            return ""
        close = difflib.get_close_matches(sub_rule, known, n=1)
        return "{} is not applied: {} {}{} (sub-rules: {} --explain {})".format(
            code, base_code, "has no sub-rule " + sub_rule if known else "has no sub-rules",
            ", did you mean {}/{}?".format(base_code, close[0]) if close else "", checks_command(), base_code)
    if LINTER_RULE_PATTERN.match(code):
        return '{} is not applied: write it as in the report, "ruff {}" or "wemake {}"'.format(code, code, code)
    close_codes = difflib.get_close_matches(code.upper(), list(catalog), n=1)
    return "{} is not a code of the report, not applied{} (all codes: {} --list-rules)".format(
        code, ": did you mean {}?".format(close_codes[0]) if close_codes else "", checks_command())


def project_rule_problem(item):
    """Why a rule of the project is not applied; empty when it is complete."""
    if not isinstance(item, dict):
        return "a rule is an object"
    unknown = set(item) - PROJECT_RULE_KEYS
    if unknown:
        return "unknown keys: " + ", ".join(sorted(unknown))
    if not isinstance(item.get("code"), str) or not item["code"].strip():
        return 'no "code" (the code of the finding, as in the report: DUPLICATE_BLOCK, ruff T201)'
    if item.get("as") not in PROJECT_RULE_ACTIONS:
        return '"as" is "off" (no finding) or "check" (a finding to check, not blocking)'
    if not isinstance(item.get("reason"), str) or len(item["reason"].strip()) < MINIMUM_RULE_REASON_LENGTH:
        return 'no "reason" of at least {} characters: why the project decided so'.format(MINIMUM_RULE_REASON_LENGTH)
    if not isinstance(item.get("decision"), str) or not item["decision"].strip():
        return 'no "decision": where the decision is written (an ADR file, a ticket, a link)'
    paths = item.get("paths", ["*"])
    if not (isinstance(paths, str) or (isinstance(paths, list) and paths and all(isinstance(path, str) for path in paths))):
        return '"paths" is a mask or a list of masks (cli/*, */management/commands/*)'
    return ""


def project_rule_for(rules, code, file_path, sub_rule=""):
    """The first rule for the finding: a rule of its sub-rule (code/sub-rule) before a rule of its code, so
    "ignore C" with "check C/S" makes S CHECK and turns the other forms off."""
    rule_id = "{}/{}".format(code, sub_rule)
    rule_codes = (rule_id, *("{}/{}".format(code, whole) for whole in [SPLIT_OFF.get(rule_id)] if whole), code) if sub_rule else (code,)
    for rule_code in rule_codes:
        for rule in rules:
            path = rule["config"].path_of(file_path) if "config" in rule else file_path
            if rule["code"] in (rule_code, "*") and matches_masks(path, rule["paths"]):
                return rule
    return None


def apply_project_rules(findings, rules):
    """Turns off or makes CHECK the findings a rule of the project covers; counts them for the report."""
    if not rules:
        return
    kept = []
    for finding in findings.findings:
        rule = project_rule_for(rules, finding[3], finding[1], getattr(finding, "sub_rule", ""))
        if rule is None:
            kept.append(finding)
            continue
        rule["count"] += 1
        if rule["as"] == "check" and finding[0] == BLOCKING:
            kept.append(Finding(finding, getattr(finding, "sub_rule", "")).replaced(
                severity=CHECK, message="{} (project rule {}{})".format(
                    finding[4], rule["number"], ": " + rule["reason"] if rule["reason"] else "")))
        elif rule["as"] == "check":
            kept.append(finding)
    findings.findings = kept


def describe_project_rules(rules):
    return ["  rule {} [{}] {} on {}: {} finding(s).{}{}".format(
        "{} of {}".format(rule["number"], rule["config"].file) if "config" in rule else rule["number"], rule["code"],
        "off" if rule["as"] == "off" else "made CHECK", ", ".join(rule["paths"]),
        rule["count"], " Reason: " + rule["reason"] if rule["reason"] else " No reason given.",
        " Decision: " + rule["decision"] if rule["decision"] else "") for rule in rules if rule["count"]]


def has_switch_word(text):
    return any(word in text for word in SWITCH_WORDS)


def find_check_switches(changed_lines_by_file):
    switches = []
    for file_path, changed_lines in sorted(changed_lines_by_file.items()):
        try:
            text = read_text(file_path)
        except MemoryError:   # its checks did not run either, the report says so
            continue
        if not has_switch_word(text):   # every line of the project under --all: the words are found many times faster than the patterns
            continue
        for line_number, line in enumerate(source_lines_of(text), start=1):
            if has_switch_word(line) and line_number in changed_lines and CHECK_SWITCH_PATTERN.search(   # a new review-check comment
                    ALLOW_COMMENT_PATTERN.sub("", line)):   # turns nothing off: ALLOW_COMMENT
                switches.append("{}:{} {}".format(file_path, line_number, line.strip()[:160]))
    return switches


def find_django_folder():
    """The folder of manage.py; found once per working folder (module_file asks it for every call it follows)."""
    return django_folder_of(os.getcwd())


@functools.lru_cache(maxsize=None)
def django_folder_of(working_folder):
    configured_folder = read_setting("REVIEW_DJANGO_DIR", "")
    if configured_folder:
        return configured_folder if os.path.isfile(os.path.join(configured_folder, "manage.py")) else None
    if os.path.isfile("manage.py"):
        return "."
    for entry in sorted(os.listdir(".")):
        if os.path.isdir(entry) and not entry.startswith(".") and os.path.isfile(os.path.join(entry, "manage.py")):
            return entry
    return None


def is_test_file(file_path):
    """Python and JavaScript/TypeScript test files."""
    is_test = is_test_by_name(file_path)
    return is_test_by_content(file_path) if is_test is None else is_test


@functools.lru_cache(maxsize=None)
def is_test_by_name(file_path):
    """None when the name alone does not tell it. Asked again and again for the same files."""
    if MIGRATION_FILE_PATTERN.search(file_path):
        return False
    return bool(TEST_FILE_PATTERN.search(file_path)) or (None if MAYBE_TEST_FILE_PATTERN.search(file_path) else False)


def is_test_by_content(file_path):
    """A file whose name alone does not tell it: it imports a test library, or its folder *_tests is no Django app."""
    folder = TEST_FOLDER_PATTERN.search(file_path)
    if folder and not any(os.path.exists(os.path.join(folder.group(0), part)) for part in APP_PARTS):
        return True
    return bool(TEST_IMPORT_PATTERN.search(read_text(file_path) or ""))
