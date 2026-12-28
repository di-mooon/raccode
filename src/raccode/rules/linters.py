"""Ruff, wemake and ESLint of the project, the script standard, the rules of the project itself."""
import json
import os
import re
import shutil

from raccode.standards import project_rules, script_standard as script_standard_checks
from raccode.runtime import passed_python
from raccode.core import (
    BLOCKING, CHECK, MIGRATION_FILE_PATTERN, SETTING_OFF, SETTING_ON, find_virtualenv_program, is_tracked_at,
    project_python, read_base_version, read_setting, read_text, relative_path, run_process, sub_rule_of,
)
from raccode.syntax import innermost_function_at, iterate_functions, node_line_range, parse_python


MAXIMUM_LINTER_ATTEMPTS = 6
PROJECT_RUFF_SETTING_FILES = ("ruff.toml", ".ruff.toml")
PYPROJECT_RUFF_SECTION_PATTERN = re.compile(r"^\s*\[tool\.ruff[\].]", re.MULTILINE)
PROJECT_RUFF_TIME_LIMIT_SECONDS = 15
# An import or a variable the model adds one edit before the code that uses it: neither removed nor reported
# after each edit; the review and the project CI report them when they stay unused.
PROJECT_RUFF_DEFERRED_RULES = ("F401", "F841")
RUFF_SYNTAX_ERROR_PATTERN = re.compile(r"Failed to parse|SyntaxError|invalid-syntax", re.IGNORECASE)
RUFF_SYNTAX_ERROR_CODE = "invalid-syntax"
PROJECT_RUFF_NOTE_START = "the project ruff "

RUFF_NO_SETTINGS_NOTE = ("the project has no ruff config (ruff.toml, .ruff.toml or [tool.ruff] in pyproject.toml): "
                         "linter rules were not checked")
# Reported for the whole function; for a function that existed before the branch, only when it got worse
RUFF_FUNCTION_RULES = {"C901", "PLR0911", "PLR0912", "PLR0913", "PLR0915", "PLR1702"}
RUFF_FIX_HINTS = [
    ("C901", "split into smaller functions with clear names, return early"),
    ("PLR1702", "return early (guard clauses), invert conditions, move the inner block to a named function"),
    ("PLR0916", "give parts of the condition names (is_overdue = ...) or move it to a function with a clear name"),
    ("PLR0911", "fewer exits: a lookup table or one result variable"),
    ("PLR0912", "split into smaller functions, replace if/elif chains with a dict"),
    ("PLR0913", "pass an object or a dataclass, or split the function"),
    ("PLR0915", "split by steps, each step a function with a clear name"),
    ("PLR2004", "use an existing constant or add a named one (settings, constants.py of the app, model choices)"),
    ("S608", "pass values as SQL params (cursor.execute(sql, [value])) or use the ORM"),
    ("S105", "read secrets from settings or the environment"), ("S106", "read secrets from settings or the environment"),
    ("S110", "catch the exact exception and log it, or let it propagate"),
    ("S113", "pass timeout= from a constant or settings"),
    ("S301", "use json"), ("S307", "parse the data explicitly (json, ast.literal_eval)"),
    ("S308", "use format_html() or escape the values"), ("S311", "use the secrets module for tokens and codes"),
    ("S324", "use hashlib.sha256 or Django password hashers"), ("S501", "keep certificate checks"),
    ("S506", "use yaml.safe_load"), ("S60", "subprocess.run with a list of arguments, no shell"),
    ("T", "remove it or use logging"), ("ERA", "delete it: git keeps the history"),
    ("DTZ", "use django.utils.timezone.now()"), ("BLE", "catch the exact exception"),
    ("B006", "use None as the default and create the value inside"), ("FIX", "finish it in this task or add the task key"),
    ("ARG", "remove the parameter and update the callers"), ("PLW2901", "give the new value its own name"),
    ("PLR1704", "give the new value its own name"),
    ("RUF015", "a queryset: use .first() (next(iter(queryset)) still loads every row); other collections: "
               "next(iter(...))"),
    # tests
    ("PT012", "keep only the call that raises inside pytest.raises; set up before it, assert after it"),
    ("PT014", "remove the duplicate parametrize case"),
    ("PT015", "call pytest.fail(\"<why this must not happen>\") (self.fail() in a TestCase)"),
    ("B011", "call pytest.fail(\"<why this must not happen>\") (self.fail() in a TestCase)"),
    ("PT017", "the test passes when nothing is raised: use with pytest.raises(...) as error and assert on "
              "error.value after the block, or add else: pytest.fail(...) to the try"),
    ("PT028", "remove the default: pytest fills test parameters from fixtures and parametrize"),
    ("PT031", "keep only the call that warns inside pytest.warns"),
    ("B015", "put assert in front of the comparison: without it the test checks nothing"),
    ("B018", "assert the value or remove the line"),
]
ESLINT_PARSE_NOTE_START = "ESLint could not parse"


def check_project_rules(file_path, changed_lines, findings):
    """PROJECT_RULE: a changed line that a rule of this project forbids; the text is the team's (standards/project_rules.py)."""
    checks = project_rules.load()[0]
    if not changed_lines or not any(project_rules.applies(check, file_path) for check in checks):
        return
    for line, check in project_rules.violations(checks, file_path, read_text(file_path), changed_lines):
        findings.add(BLOCKING, file_path, line, "PROJECT_RULE", "{} (a rule of the project{}).".format(
                         check["say"].rstrip("."), check["note"] and ": " + check["note"]),
                     "do as the rule says; read {} when the line is not clear".format(check["note"]) if check["note"] else "do as the rule says",
                     sub_rule=sub_rule_of("PROJECT_RULE", "note"))


LIMIT_VALUE_PATTERN = re.compile(r"\((\d+) > \d+\)")


def parse_metric(pattern, message):
    metric_match = pattern.search(message)
    return int(metric_match.group(1)) if metric_match else 0


def find_ruff_command():
    ruff_path = find_virtualenv_program("ruff") or shutil.which("ruff")
    if ruff_path:
        return [ruff_path]
    for python_path in sorted({project_python(), passed_python()}):
        exit_code, _, _ = run_process([python_path, "-m", "ruff", "--version"], time_limit=30)
        if exit_code == 0:
            return [python_path, "-m", "ruff"]
    return None


class RuffRunner:
    """Runs ruff from the repository root with the project settings: ruff finds ruff.toml, .ruff.toml or
    [tool.ruff] of pyproject.toml itself, so the rules, # noqa, per-file-ignores and exclude are those of the
    project CI."""

    def __init__(self, ruff_command, notes):
        self.ruff_command = ruff_command
        self.notes = notes

    def run(self, file_paths=None, stdin_text=None, stdin_file_path=None):
        """List of ruff findings (dictionaries) or None when ruff could not run. stdin_file_path names the file of
        stdin_text: its settings and per-file-ignores apply."""
        command = self.ruff_command + ["check", "--no-cache", "--force-exclude", "--exit-zero", "--output-format",
                                       "json"]
        command += ["--stdin-filename", stdin_file_path, "-"] if stdin_text is not None else list(file_paths)
        exit_code, output, error_output = run_process(command, input_text=stdin_text)
        if exit_code != 0:
            self.notes.append("ruff did not run: {}".format((error_output or output or "").strip()[:300]))
            return None
        try:
            return json.loads(output or "[]")
        except ValueError:
            self.notes.append("ruff output was not JSON: {}".format(output[:200]))
            return None


def ruff_fix_hint(code):
    for prefix, fix_hint in RUFF_FIX_HINTS:
        if code.startswith(prefix):
            return fix_hint
    return "fix as the rule says ('ruff rule {}' explains it)".format(code)


def check_with_ruff(ruff_runner, python_files, changed_lines_by_file, base_commit, findings, blocking_only):
    """Project ruff findings on changed lines, all BLOCKING (the project chose the rules, its CI fails on them);
    function-level ones only when the branch made the function worse."""
    results = ruff_runner.run(file_paths=python_files)
    if results is None:
        return
    function_findings_by_file = {}
    for result in results:
        code = result.get("code")
        if not code or code == RUFF_SYNTAX_ERROR_CODE:
            continue   # a syntax error: the project linter reports it
        if blocking_only and code in PROJECT_RUFF_DEFERRED_RULES:
            continue   # after an edit: the import or variable is often used by the next edit
        file_path = relative_path(result.get("filename", ""))
        line_number = (result.get("location") or {}).get("row", 0)
        message = result.get("message", "").rstrip(".")
        if code in RUFF_FUNCTION_RULES:
            function_findings_by_file.setdefault(file_path, []).append((code, line_number, message, BLOCKING))
        elif line_number in changed_lines_by_file.get(file_path, set()):
            findings.add(BLOCKING, file_path, line_number, "ruff " + code,
                         message if message.endswith("?") else message + ".", ruff_fix_hint(code))
    for file_path, function_findings in function_findings_by_file.items():
        add_function_findings_made_worse(ruff_runner, file_path, function_findings,
                                         changed_lines_by_file.get(file_path, set()), base_commit, findings)


def worst_function_metrics(syntax_tree, function_findings, changed_lines):
    """(code, function) -> (value, line, message, severity) of the changed functions: the worst value of each rule."""
    current_by_key = {}
    for code, line_number, message, severity in function_findings:
        function_name, function_node = innermost_function_at(syntax_tree, line_number)
        if function_node is None:
            continue
        first_line, last_line = node_line_range(function_node)
        if not changed_lines.intersection(range(first_line, last_line + 1)):
            continue
        value = parse_metric(LIMIT_VALUE_PATTERN, message)
        key = (code, function_name)
        if key not in current_by_key or value > current_by_key[key][0]:
            current_by_key[key] = (value, line_number, message, severity)
    return current_by_key


def base_function_metrics(ruff_runner, file_path, base_commit, current_by_key):
    """(code, function) -> value in the base version, for the functions that existed before the branch."""
    base_values = {}
    base_text = read_base_version(base_commit, file_path)
    base_syntax_tree = parse_python(base_text) if base_text else None
    if base_syntax_tree is None:
        return base_values
    base_function_names = {qualified_name for qualified_name, _, _ in iterate_functions(base_syntax_tree)}
    if not base_function_names.intersection(function_name for _, function_name in current_by_key):
        return base_values
    base_codes = {code for code, _ in current_by_key}
    base_results = ruff_runner.run(stdin_text=base_text, stdin_file_path=file_path) or []
    for result in (result for result in base_results if result.get("code") in base_codes):
        base_function_name, _ = innermost_function_at(base_syntax_tree, (result.get("location") or {}).get("row", 0))
        key = (result.get("code"), base_function_name)
        base_values[key] = max(base_values.get(key, 0), parse_metric(LIMIT_VALUE_PATTERN, result.get("message", "")))
    return base_values


def add_function_findings_made_worse(ruff_runner, file_path, function_findings, changed_lines, base_commit, findings):
    syntax_tree = parse_python(read_text(file_path))
    if syntax_tree is None:
        return
    current_by_key = worst_function_metrics(syntax_tree, function_findings, changed_lines)
    if not current_by_key:
        return
    base_values = base_function_metrics(ruff_runner, file_path, base_commit, current_by_key)
    for (code, function_name), (value, line_number, message, severity) in current_by_key.items():
        base_value = base_values.get((code, function_name))
        if base_value is not None and value <= base_value:
            continue
        was_before = " (was {} before this branch)".format(base_value) if base_value is not None else ""
        findings.add(severity, file_path, line_number, "ruff " + code,
                     "{}: {}{}.".format(function_name, message.rstrip("."), was_before), ruff_fix_hint(code))


def find_frontend_folder():
    configured_folder = read_setting("REVIEW_FRONTEND_DIR", "")
    candidates = [configured_folder] if configured_folder else ["."] + sorted(
        entry for entry in os.listdir(".") if os.path.isdir(entry) and not entry.startswith("."))
    for folder in candidates:
        eslint_script = os.path.join(folder, "node_modules", "eslint", "bin", "eslint.js")
        if os.path.isfile(eslint_script):
            return folder, os.path.abspath(eslint_script)
    return None, None


ESLINT_CONFIG_NAMES = ("eslint.config.js", "eslint.config.mjs", "eslint.config.cjs", "eslint.config.ts",
                       "eslint.config.mts", "eslint.config.cts", ".eslintrc", ".eslintrc.js", ".eslintrc.cjs",
                       ".eslintrc.json", ".eslintrc.yml", ".eslintrc.yaml")
ESLINT_FIX_HINT = "fix as the rule says (the rule and its level come from the project's ESLint config)"


def has_eslint_config(frontend_folder):
    """The project configures ESLint itself: eslint.config.*, .eslintrc* or eslintConfig in package.json."""
    if any(os.path.isfile(os.path.join(frontend_folder, name)) for name in ESLINT_CONFIG_NAMES):
        return True
    try:
        with open(os.path.join(frontend_folder, "package.json"), encoding="utf-8-sig") as package_file:
            package = json.load(package_file)
    except (OSError, ValueError):
        return False
    return isinstance(package, dict) and "eslintConfig" in package


class EslintRunner:
    """Runs the project's ESLint with the project's config: the project chooses the rules and their levels."""

    def __init__(self, frontend_folder, eslint_script, node_path, notes):
        self.frontend_folder = frontend_folder
        self.notes = notes
        self.base_command = [node_path, eslint_script, "--format", "json", "--no-warn-ignored"]

    def run(self, file_paths):
        """ESLint results (list of files with messages) or None when it could not run."""
        for _ in range(MAXIMUM_LINTER_ATTEMPTS):
            command = self.base_command + [os.path.abspath(path) for path in file_paths]
            exit_code, output, error_output = run_process(command, working_folder=self.frontend_folder)
            if exit_code in (0, 1):   # 1: there are findings; 2: the config or a rule failed
                try:
                    return json.loads(output or "[]")
                except ValueError:
                    pass
            error_text = (error_output or output).strip()
            if "warn-ignored" in error_text and "--no-warn-ignored" in self.base_command:   # ESLint 8 does not know it
                self.base_command.remove("--no-warn-ignored")
                continue
            self.notes.append("ESLint did not run: {}".format(error_text[:300]))
            return None
        return None


def add_eslint_file_findings(file_result, changed_lines_by_file, blocking_only, findings, notes):
    """Messages on the changed lines: an "error" of the project's config is BLOCKING, a "warn" is CHECK."""
    file_path = relative_path(file_result.get("filePath", ""))
    changed_lines = changed_lines_by_file.get(file_path, set())
    for message in file_result.get("messages", []):
        if message.get("fatal"):
            notes.append("{} {}: {} (a syntax error, or no parser for this file in the ESLint config)".format(
                ESLINT_PARSE_NOTE_START, file_path, message.get("message", "")[:150]))
            continue
        rule_name = message.get("ruleId")
        if not rule_name or message.get("line", 0) not in changed_lines:
            continue
        severity = BLOCKING if message.get("severity") == 2 else CHECK
        if blocking_only and severity != BLOCKING:
            continue
        findings.add(severity, file_path, message["line"], "eslint " + rule_name,
                     message.get("message", "").rstrip(".") + ".", ESLINT_FIX_HINT)


def check_with_eslint(script_files, changed_lines_by_file, findings, notes, blocking_only):
    frontend_folder, eslint_script = find_frontend_folder()
    node_path = shutil.which("node")
    if frontend_folder is None or node_path is None or not has_eslint_config(frontend_folder):
        notes.append("ESLint was not run: the project has no ESLint config or no node_modules/eslint.")
        return
    results = EslintRunner(frontend_folder, eslint_script, node_path, notes).run(script_files)
    checked_files = {relative_path(file_result.get("filePath", "")) for file_result in results or []}
    files_outside_config = [path for path in script_files if path not in checked_files]
    if results is not None and files_outside_config:
        notes.append("ESLint did not check {}: the project's ESLint config has no settings for these files "
                     "(files patterns, a parser for TypeScript).".format(", ".join(files_outside_config[:5])))
    for file_result in results or []:
        add_eslint_file_findings(file_result, changed_lines_by_file, blocking_only, findings, notes)


def check_python_with_ruff(python_files, changed_lines_by_file, base_commit, findings, notes, blocking_only):
    """The project ruff on the files under a ruff settings file; the package chooses no rules. Without settings ruff
    does not run: its defaults are not the project's choice."""
    configured_files = [path for path in python_files if find_project_ruff_settings(path) is not None]
    if not configured_files:
        notes.append(RUFF_NO_SETTINGS_NOTE)
        return
    ruff_command = find_ruff_command()
    if ruff_command is None:
        notes.append("ruff is not installed (not in the project virtualenv, not on PATH): the rules of the project ruff "
                     "settings were not checked. Install it from the PyPI mirror into the project virtualenv: "
                     "python -m pip install ruff")
        return
    check_with_ruff(RuffRunner(ruff_command, notes), configured_files, changed_lines_by_file, base_commit, findings,
                    blocking_only)


FLAKE8_SETTING_FILES = (".flake8", "setup.cfg", "tox.ini")
FLAKE8_SECTION_PATTERN = re.compile(r"^\s*\[flake8\]", re.MULTILINE)
WEMAKE_MENTION_PATTERN = re.compile(r"wemake|\bWPS\d*\b")
WEMAKE_REQUIREMENT_FILES = ("pyproject.toml", "requirements.txt", "requirements-dev.txt", "requirements/dev.txt",
                            "dev-requirements.txt", "poetry.lock", "uv.lock")
FLAKE8_LINE_PATTERN = re.compile(r"^(?P<path>.+?):(?P<row>\d+):(?P<column>\d+): (?P<code>[A-Z]+\d+) (?P<text>.*)$")
FLAKE8_TIME_LIMIT_SECONDS = 300
WEMAKE_CODE_PREFIX = "WPS"   # E/W/F/C90 of flake8 repeat ruff: only the wemake rules are taken


def project_wants_wemake():
    """The project names wemake: a [flake8] section of .flake8/setup.cfg/tox.ini with WPS codes or wemake settings,
    or wemake-python-styleguide in its requirements."""
    for file_name in FLAKE8_SETTING_FILES:
        text = read_text(file_name) if os.path.isfile(file_name) else ""
        if FLAKE8_SECTION_PATTERN.search(text) and WEMAKE_MENTION_PATTERN.search(text):
            return True
    return any(os.path.isfile(file_name) and "wemake-python-styleguide" in read_text(file_name)
               for file_name in WEMAKE_REQUIREMENT_FILES)


def find_flake8_command():
    """flake8 of the project virtualenv or PATH, or python -m flake8; None when there is none."""
    flake8_path = find_virtualenv_program("flake8") or shutil.which("flake8")
    if flake8_path:
        return [flake8_path]
    for python_path in sorted({project_python(), passed_python()}):
        exit_code, _, _ = run_process([python_path, "-m", "flake8", "--version"], time_limit=30)
        if exit_code == 0:
            return [python_path, "-m", "flake8"]
    return None


def flake8_has_wemake(flake8_command):
    exit_code, output, _ = run_process(flake8_command + ["--version"], time_limit=30)
    return exit_code == 0 and "wemake-python-styleguide" in re.sub(r"\s+", "", output or "")


def check_python_with_wemake(python_files, changed_lines_by_file, findings, notes):
    """WPS findings of wemake-python-styleguide on the changed lines, only in a project that turned wemake on.
    flake8 runs from the repository root, so it reads the project settings itself (.flake8, setup.cfg, tox.ini:
    select, ignore, per-file-ignores, max-*)."""
    if not project_wants_wemake():
        return
    flake8_command = find_flake8_command()
    has_wemake = flake8_command is not None and flake8_has_wemake(flake8_command)
    if not has_wemake:
        notes.append("wemake-python-styleguide is not installed (no flake8 with the wemake plugin in the project "
                     "virtualenv or on PATH): the WPS rules of the project settings were not checked. Install it "
                     "from the PyPI mirror into the project virtualenv: python -m pip install wemake-python-styleguide")
        return
    exit_code, output, error_output = run_process(flake8_command + ["--exit-zero"] + list(python_files),
                                                  time_limit=FLAKE8_TIME_LIMIT_SECONDS)
    if exit_code != 0:
        notes.append("flake8 with wemake did not run: {}".format((error_output or output or "").strip()[:300]))
        return
    for line in (output or "").splitlines():
        match = FLAKE8_LINE_PATTERN.match(line.strip())
        if not match or not match.group("code").startswith(WEMAKE_CODE_PREFIX):
            continue
        file_path = relative_path(match.group("path"))
        line_number = int(match.group("row"))
        if line_number in changed_lines_by_file.get(file_path, set()):
            code = match.group("code")
            findings.add(CHECK, file_path, line_number, "wemake " + code, match.group("text").rstrip(".") + ".",
                         "fix as the rule says (https://wemake-python-styleguide.rtfd.io, search {})".format(code))


def check_standard_scripts(changed_files, changed_lines_by_file, base_commit, findings, notes, blocking_only):
    """PowerShell, bash and Ansible files by the script standard (script_standard_checks.py); returns their count."""
    script_notes, checked_count = [], 0
    for file_path in changed_files:
        with script_standard_checks.one_file(file_path, script_notes):
            if script_standard_checks.script_kind(file_path):
                checked_count += script_standard_checks.check_script_file(
                    file_path, changed_lines_by_file[file_path], not is_tracked_at(base_commit, file_path), findings,
                    script_notes, blocking_only)
            if not blocking_only:
                script_standard_checks.check_calls_of_scripts(file_path, changed_lines_by_file[file_path], findings)
    notes.extend(script_standard_checks.unique_notes(script_notes))
    return checked_count


def find_project_ruff_settings(file_path):
    """The ruff settings file nearest to the file, up to the repository root: ruff.toml, .ruff.toml or pyproject.toml
    with a [tool.ruff] section. None: the project does not use ruff, its style is not ours to change."""
    folder = os.path.dirname(os.path.abspath(file_path))
    repository_root = os.path.abspath(".")
    while True:
        for file_name in PROJECT_RUFF_SETTING_FILES:
            if os.path.isfile(os.path.join(folder, file_name)):
                return os.path.join(folder, file_name)
        pyproject_path = os.path.join(folder, "pyproject.toml")
        if os.path.isfile(pyproject_path) and PYPROJECT_RUFF_SECTION_PATTERN.search(read_text(pyproject_path)):
            return pyproject_path
        parent_folder = os.path.dirname(folder)
        if folder in (repository_root, parent_folder):
            return None
        folder = parent_folder


def project_ruff_command(file_path):
    """Ruff command for the project style of this file, or None: RUFF_ON_EDIT is not on, the file is not Python code
    we format (migrations are generated), the project has no ruff settings, or ruff is not installed."""
    if read_setting("RUFF_ON_EDIT", SETTING_OFF) != SETTING_ON:
        return None
    if not file_path.endswith(".py") or MIGRATION_FILE_PATTERN.search(file_path):
        return None
    if find_project_ruff_settings(file_path) is None:
        return None
    return find_ruff_command()


def is_clean_at_base(command, file_path, base_commit):
    """True when the file is new or its base version gives nothing to fix or format with this command: only then
    the command may change the whole file, otherwise it would rewrite lines the branch did not touch."""
    base_text = read_base_version(base_commit, file_path) if base_commit else None
    if base_text is None:
        return True
    exit_code, _, _ = run_process(command + ["--stdin-filename", file_path, "-"], input_text=base_text,
                                  time_limit=PROJECT_RUFF_TIME_LIMIT_SECONDS)
    return exit_code == 0


def fix_with_project_ruff(ruff_command, file_path, base_commit, notes):
    """Safe fixes, then format, with the project ruff settings (no --isolated); each only when the base version
    of the file is already clean for it. True when the file changed."""
    text_before = read_text(file_path)
    common_options = ["--no-cache", "--force-exclude"]   # without --quiet: the error says why ruff failed
    fix_command = ruff_command + ["check", "--fix", "--no-unsafe-fixes"] + common_options
    for rule in PROJECT_RUFF_DEFERRED_RULES:
        fix_command += ["--unfixable", rule]
    format_command = ruff_command + ["format"] + common_options
    commands = []
    if is_clean_at_base(fix_command + ["--diff"], file_path, base_commit):
        commands.append(fix_command + ["--exit-zero", file_path])
    if is_clean_at_base(format_command + ["--check"], file_path, base_commit):
        commands.append(format_command + [file_path])
    for command in commands:
        exit_code, output, error_output = run_process(command, time_limit=PROJECT_RUFF_TIME_LIMIT_SECONDS)
        if exit_code != 0 and not (exit_code is not None and RUFF_SYNTAX_ERROR_PATTERN.search(error_output + output)):
            notes.append(PROJECT_RUFF_NOTE_START + "did not run on {}: {}".format(
                file_path, (error_output or output).strip()[:300]))
            break
    return read_text(file_path) != text_before


def add_project_ruff_findings(ruff_command, file_path, changed_lines, findings, notes):
    """What the project ruff could not fix, on the changed lines: BLOCKING, to fix now."""
    command = ruff_command + ["check", "--no-fix", "--no-cache", "--force-exclude", "--exit-zero",
                              "--output-format", "json", file_path]
    exit_code, output, error_output = run_process(command, time_limit=PROJECT_RUFF_TIME_LIMIT_SECONDS)
    results = None
    if exit_code == 0:
        try:
            results = json.loads(output or "[]")
        except ValueError:
            results = None
    if not isinstance(results, list):
        notes.append(PROJECT_RUFF_NOTE_START + "did not run on {}: {}".format(
            file_path, (error_output or output).strip()[:300]))
        return
    for result in results:
        code = result.get("code") or RUFF_SYNTAX_ERROR_CODE
        line_number = (result.get("location") or {}).get("row") or 1
        is_syntax_error = code == RUFF_SYNTAX_ERROR_CODE   # often after the last line: report it wherever it is
        if code in PROJECT_RUFF_DEFERRED_RULES or (line_number not in changed_lines and not is_syntax_error):
            continue
        message = str(result.get("message") or "").rstrip(".") + " (project ruff settings)."
        fix_hint = "the file does not parse: fix the syntax first" if is_syntax_error else ruff_fix_hint(code)
        findings.add(BLOCKING, file_path, line_number, "ruff " + code, message, fix_hint)
