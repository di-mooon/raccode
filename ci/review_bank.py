"""Runs the bank of defect forms ci/review_bank/ through ci/launch/review_checks.py. A folder of a kind that
KIND_CODES does not name is left out, with a line about it.

For every sample <kind>/<form>/ it builds a temporary git repository: a commit of base/, the files of change/ on top
of it (not committed), and runs the checks with --base HEAD. A defect form is caught if its function (case.json: file,
function) has a finding with a code of this kind. A control sample is a false alarm if it has such a finding.
Findings "ruff ..." do not count: the project chooses the rules of ruff, the bank does not check ruff. A form of a kind
with ruff codes that no own code of the package catches gets the status "linter" (like "wemake"): neither caught nor a regression.

Run from the root of the repository:
    python ci/review_bank.py                 # all kinds, a summary by kind
    python ci/review_bank.py 03 20 -v        # only the kinds 03 and 20, with the findings of every form
    python ci/review_bank.py --check         # compare with the baseline ci/review_bank_baseline.json
    python ci/review_bank.py --check --jobs 3   # three forms at the same time (projects of their own); the same output and total
    python ci/review_bank.py --update-baseline   # write the baseline from the current state
Without --check the exit code is 0: this is a measurement. With --check: 0: no regression; 1: a form was caught and is
missed now, a control sample was clean and is a false alarm now, a form is not in the baseline or a form of the baseline
is not in the bank; 2: no ruff of the version in ci/requirements-ci.txt or no baseline file (nothing was checked).
"""
import argparse
import ast
import concurrent.futures
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import package_source

ROOT = Path(__file__).resolve().parent.parent
BANK = Path(os.environ.get("REVIEW_BANK", str(ROOT / "ci" / "review_bank")))
TOOLS = Path(os.environ.get("REVIEW_TOOLS", str(ROOT / "ci" / "launch")))
BASELINE = ROOT / "ci" / "review_bank_baseline.json"
REQUIREMENTS = ROOT / "ci" / "requirements-ci.txt"
TIME_LIMIT_SECONDS = 300

# Forms that only wemake-python-styleguide (WPS509) catches: review_checks.py does not repeat its rules.
# Without flake8 with wemake on PATH a form gets the status "wemake" and is neither caught nor a regression.
LEFT_TO_WEMAKE = {"15-deep-nesting/nested-conditional-expressions"}
# Findings of the project ruff: its rules are the project's choice, the bank does not check ruff. A form of a kind
# with ruff codes that no own code of the package catches gets the status «linter»: neither caught nor a regression.
RUFF_CODE_PREFIX = "ruff "

# Kind of defect (number of the folder) -> codes of the findings that catch it. An empty set: the kind is left to the reviewer.
KIND_CODES = {
    "01": {"SERIALIZER_QUERY", "N_PLUS_ONE", "DRF_N_PLUS_ONE", "QUERY_IN_LOOP"},
    "02": {"QUERY_IN_PROPERTY", "N_PLUS_ONE", "QUERY_IN_LOOP"},
    "03": {"DRF_N_PLUS_ONE", "N_PLUS_ONE", "SERIALIZER_QUERY"},
    "04": {"AGGREGATE_IN_PYTHON", "LEN_OF_QUERYSET"},
    "05": {"UNINDEXED_FILTER"},
    "06": {"HTTP_WITHOUT_TIMEOUT", "ruff S113"},
    "07": {"OBJECT_NOT_FILTERED"},   # QUERYSET_NOT_FILTERED removed (6/66 right): left to the model
    "08": {"WRITABLE_OWNER", "MASS_ASSIGNMENT"},
    "09": {"ENDPOINT_TESTS"},   # NO_DENIAL_TEST places are listed in one ENDPOINT_TESTS line
    "10": {"LOG_REQUEST_DATA"},
    "11": {"SECRET_LITERAL", "ruff S105", "ruff S106", "ruff S107"},
    "12": {"DUPLICATE_FUNCTION", "DUPLICATE_BLOCK", "SIMILAR_FUNCTION"},
    "13": {"SIMILAR_FUNCTION", "DUPLICATE_FUNCTION"},   # SIMILAR_QUERY removed (12/144 right): left to the model
    "14": {"ruff PLR2004"},   # USE_EXISTING_CONSTANT (49/285 right), DUPLICATE_CONSTANT (26/225) removed: left to the model
    "15": {"ruff C901", "ruff PLR1702", "ruff PLR0912", "ruff PLR0911", "wemake WPS509"},
    "16": {"UNUSED_NEW_CODE"},
    "17": {"OPTION_NEVER_PASSED"},
    "18": set(),   # left to the model: WRAPPER_* removed (precision 7/190 on the noise corpus)
    "19": {"VALIDATOR_CHECKS_NOTHING"},
    "20": {"STATE_NOT_SAVED"},
    "21": set(),
    "22": {"CHANGED_RETURN"},
    "23": {"NO_TRANSACTION"},
    "25": {"ruff BLE001", "ruff S110", "ruff S112", "SWALLOWED_ERROR"},
    "26": {"ruff B904", "ruff TRY200", "ruff TRY201", "ERROR_LOST_CAUSE", "EXCEPT_ORDER", "wemake WPS448"},
    "27": {"UNBOUNDED_RETRY"},
    "28": {"ruff B019", "DECORATOR_ORDER"},
    "29": {"ruff SIM115", "CONTEXT_MANAGER"},
    "30": {"EXTERNAL_IN_TRANSACTION"},
    "31": {"ruff ASYNC210", "ruff ASYNC220", "ruff ASYNC221", "ruff ASYNC222", "ruff ASYNC230", "ruff ASYNC251",
           "BLOCKING_IN_ASYNC"},
    "32": {"ruff RUF006", "ASYNC_MISUSE"},
    "33": {"SHARED_STATE_WITHOUT_LOCK"},
    "34": {"THREAD_LIFECYCLE"},
    "35": {"STATUS_BEFORE_EFFECT", "SPLIT_COMMITS", "NO_TRANSACTION", "EXTERNAL_IN_TRANSACTION"},
    "36": {"TASK_CONTRACT", "CHANGED_RETURN"},
    "37": {"STATUS_BEFORE_EFFECT", "FLAG_NOT_RESET", "SPLIT_COMMITS", "EXTERNAL_IN_TRANSACTION", "NO_TRANSACTION"},
    "38": {"NON_IDEMPOTENT_HANDLER", "NO_TRANSACTION"},
    "39": {"STALE_SAVE", "EVENT_ORDER", "COUNTER_RACE", "NO_TRANSACTION", "STATE_NOT_SAVED"},
    "40": {"ruff PT011", "ruff PT012", "ruff PT014", "ruff PT015", "ruff B011", "ruff PT017", "ruff PT028",
           "ruff PT031", "ruff B015", "ruff B018"},   # ruff test rules of templates/ruff.toml.example
    "41": {"ASSERT_SWALLOWED"},   # assert in try, except catches it and does not raise (ASSERT_SWALLOWED_CHECK)
}
FINDING_LINE = re.compile(r"^\s+(?P<file>[^\s:]+):(?P<line>\d+) \[(?P<code>[^\]]+)\]")


def run(command, folder, environment=None):
    try:
        completed = subprocess.run(command, cwd=str(folder), capture_output=True, text=True, encoding="utf-8",
                                   errors="replace", timeout=TIME_LIMIT_SECONDS, env=environment)
    except subprocess.TimeoutExpired:
        return "TIMEOUT"
    return completed.stdout + completed.stderr


def required_ruff_version():
    """The ruff version pinned in ci/requirements-ci.txt (ruff==X.Y.Z); None when the file does not pin it."""
    try:
        text = REQUIREMENTS.read_text(encoding="utf-8")
    except OSError:
        return None
    match = re.search(r"^ruff==(\S+)", text, re.MULTILINE)
    return match.group(1) if match else None


def found_ruff_version():
    """Version of the ruff review_checks.py will run in a bank project (no project virtualenv there), chosen the same
    way as its find_ruff_command: the first ruff file of the active virtualenv, else of PATH, even if it does not
    start; only without both, python -m ruff. None when that ruff gives no version."""
    command = None
    virtualenv = os.environ.get("VIRTUAL_ENV", "")
    for candidate in ([os.path.join(virtualenv, "Scripts", "ruff.exe"), os.path.join(virtualenv, "bin", "ruff")]
                      if virtualenv else []):
        if os.path.isfile(candidate):
            command = [candidate]
            break
    if command is None and shutil.which("ruff"):
        command = [shutil.which("ruff")]
    if command is None:
        command = [sys.executable, "-m", "ruff"]
    match = re.match(r"ruff (\S+)", run(command + ["--version"], ROOT).strip())
    return match.group(1) if match else None


def compare_with_baseline(statuses, baseline, kinds):
    """Lines about regressions (code 1) and about improvements (to update the baseline)."""
    regressions, improvements = [], []
    for key, status in sorted(statuses.items()):
        before = baseline.get(key)
        if status == "unjudged":
            regressions.append("{}: not judged (the place of case.json is not in the file), in the baseline {}".format(key, before))
        elif before is None:
            regressions.append("{}: not in the baseline (now {}); update it: --update-baseline".format(key, status))
        elif status in ("wemake", "linter"):
            continue   # wemake catches it (LEFT_TO_WEMAKE) without flake8 here, or only the project ruff does
        elif before == "caught" and status != "caught":
            regressions.append("{}: was caught, now {}".format(key, status))
        elif before == "clean" and status != "clean":
            regressions.append("{}: the control was clean, now {}".format(key, status))
        elif before != status:
            improvements.append("{}: {} -> {}".format(key, before, status))
    for key in sorted(set(baseline) - set(statuses)):
        if not kinds or key[:2] in kinds:
            regressions.append("{}: in the baseline, not in the bank".format(key))
    return regressions, improvements


def place_range(file_path, place_name):
    """(first, last) lines of a function, Class.method or class of the file; None when not found."""
    try:
        tree = ast.parse(file_path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError):
        return None
    nodes = [tree]
    for part in place_name.split("."):
        nodes = [child for node in nodes for child in ast.iter_child_nodes(node) if named(child, part)] or [
            child for node in nodes for child in ast.walk(node) if named(child, part)]
    if not nodes:
        return None
    node = nodes[0]
    first = min([node.lineno] + [decorator.lineno for decorator in getattr(node, "decorator_list", [])])
    return first, getattr(node, "end_lineno", node.lineno)


def named(node, name):
    """A function, class, or an assignment of that name: a serializer field (Serializer.owner), a constant."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return node.name == name
    if isinstance(node, (ast.Assign, ast.AnnAssign)):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        return any(isinstance(target, ast.Name) and target.id == name for target in targets)
    return False


def add_linter_settings(project):
    """The bank is a work repository that turned wemake on: without its own flake8 settings a case gets a .flake8
    that selects WPS. No ruff settings are added: the project ruff is not the host program's check (RUFF_CODE_PREFIX)."""
    if not any((project / name).is_file() for name in (".flake8", "setup.cfg", "tox.ini")):
        (project / ".flake8").write_text("[flake8]\nextend-select = WPS\n", encoding="utf-8", newline="\n")


def build_project(case_folder, project):
    git = ["git", "-c", "user.name=bank", "-c", "user.email=bank@example.invalid", "-c", "commit.gpgsign=false"]
    if (case_folder / "base").is_dir():
        shutil.copytree(str(case_folder / "base"), str(project), dirs_exist_ok=True)
    add_linter_settings(project)
    run(git + ["init", "-q"], project)
    run(git + ["add", "-A"], project)
    run(git + ["commit", "-q", "--allow-empty", "-m", "base"], project)
    shutil.copytree(str(case_folder / "change"), str(project), dirs_exist_ok=True)
    run(git + ["add", "-A"], project)


def findings_of(project):
    environment = package_source.package_environment(
        TOOLS.parent.parent, dict(os.environ, BASE_BRANCH="HEAD", REVIEW_ALL_CODES="on"))   # the bank measures every code
    output = run([sys.executable, str(TOOLS / "review_checks.py"), "--base", "HEAD"], project, environment)
    findings = [(match.group("file"), int(match.group("line")), match.group("code"))
                for match in map(FINDING_LINE.match, output.splitlines()) if match]
    for line in output.splitlines():   # one ENDPOINT_TESTS line lists every endpoint: file.py:12, other.py:30
        if "[ENDPOINT_TESTS]" in line:
            findings += [(place.group(1), int(place.group(2)), "ENDPOINT_TESTS")
                         for place in re.finditer(r"([\w./-]+\.py):(\d+)", line.split("[ENDPOINT_TESTS]", 1)[1])]
    return findings, output


def own_codes(kind_number):
    """Codes of the kind that the checks find themselves, without the project ruff."""
    return {code for code in KIND_CODES.get(kind_number, set()) if not code.startswith(RUFF_CODE_PREFIX)}


def left_to_linter(kind_number):
    return any(code.startswith(RUFF_CODE_PREFIX) for code in KIND_CODES.get(kind_number, set()))


def judge(case, findings, project, kind_number):
    """True when a finding of the kind's codes is inside the case's place; None when that place is not in the file
    (a typo in case.json): the case is not judged, not counted as caught."""
    codes = own_codes(kind_number)
    place = place_range(project / case["file"], case["function"])
    if place is None:
        return None
    for finding in findings:
        file_path, line_number, code = finding[:3]
        if code not in codes or file_path != case["file"]:
            continue
        if place[0] <= line_number <= place[1]:
            return True
    return False


def evaluate_case(case_folder, kind_number):
    """(case, findings, review output, hit) of one form in its own temporary project: forms run in parallel (--jobs)."""
    case = json.loads((case_folder / "case.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix="review-bank-") as temporary:
        project = Path(temporary) / "project"
        project.mkdir()
        build_project(case_folder, project)
        findings, output = findings_of(project)
        hit = judge(case, findings, project, kind_number)
    return case, findings, output, hit


def evaluate_all(kind_folders, jobs):
    """{case folder: evaluate_case(...)} of every form of these kinds; jobs > 1 runs that many forms at once."""
    work = [(case_folder, kind_folder.name[:2]) for kind_folder in kind_folders
            for case_folder in sorted(path for path in kind_folder.iterdir() if (path / "case.json").is_file())]
    if jobs <= 1:
        return {case_folder: evaluate_case(case_folder, kind_number) for case_folder, kind_number in work}
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:   # each form is a review_checks process
        results = pool.map(lambda item: evaluate_case(*item), work)
        return dict(zip((case_folder for case_folder, _ in work), results))


def main():
    parser = argparse.ArgumentParser(description="Runs the bank of defect forms through the review checks.")
    parser.add_argument("kinds", nargs="*", help="numbers of kinds (01, 02...); without them all")
    parser.add_argument("-v", "--verbose", action="store_true", help="show the findings of every form")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="compare with the baseline; code 1 on a regression")
    mode.add_argument("--update-baseline", action="store_true", help="write the baseline from the current state")
    parser.add_argument("--jobs", type=int, default=1, metavar="N",
                        help="how many forms to check at the same time (each has its own project); the same output and total")
    arguments = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    baseline = {}
    if arguments.check or arguments.update_baseline:
        required, found = required_ruff_version(), found_ruff_version()
        if not required or found != required:
            print("no ruff {}: found {}. Install it: pip install -r ci/requirements-ci.txt".format(
                required or "(no version in ci/requirements-ci.txt)", found or "none"))
            return 2
        if arguments.update_baseline and arguments.kinds:
            print("--update-baseline writes the baseline of the whole bank: run it without numbers of kinds")
            return 2
    if arguments.check:
        try:
            baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            print("no baseline {}: {}. Write it: python ci/review_bank.py --update-baseline".format(BASELINE.name, error))
            return 2
    if not BANK.is_dir():
        print("no bank of forms {}: the bank and the baseline are not in git, only the keeper of the bank has them. "
              "Put the bank into ci/review_bank/ or give its path in REVIEW_BANK".format(BANK))
        return 2
    statuses = {}
    total_shapes = total_caught = total_controls = total_false = 0
    total_unjudged = []
    kind_folders = [path for path in sorted(BANK.iterdir()) if path.is_dir()
                    and (not arguments.kinds or path.name[:2] in arguments.kinds)]
    unknown = [path.name for path in kind_folders if path.name[:2] not in KIND_CODES]
    if unknown:
        print("not checked, KIND_CODES has no such kind: {}".format(", ".join(unknown)))
        kind_folders = [path for path in kind_folders if path.name not in unknown]
        arguments.kinds = [path.name[:2] for path in kind_folders] or arguments.kinds
    evaluated = evaluate_all(kind_folders, arguments.jobs)
    for kind_folder in kind_folders:
        kind_number = kind_folder.name[:2]
        caught, missed, false_alarms, controls, shapes, unjudged = [], [], [], 0, 0, []
        left_to_wemake, left_to_ruff = [], []
        for case_folder in sorted(path for path in kind_folder.iterdir() if (path / "case.json").is_file()):
            case, findings, output, hit = evaluated[case_folder]
            key = "{}/{}".format(kind_folder.name, case_folder.name)
            if hit is None:
                statuses[key] = "unjudged"
                unjudged.append(case_folder.name)
                print("    {}/{}: the place {} is not found in {}: the form is not judged".format(
                    kind_folder.name, case_folder.name, case["function"], case["file"]))
                continue
            if case["defect"] and not hit and key in LEFT_TO_WEMAKE:
                statuses[key] = "wemake"
                left_to_wemake.append(case_folder.name)
                continue
            if case["defect"] and not hit and left_to_linter(kind_number):
                statuses[key] = "linter"
                left_to_ruff.append(case_folder.name)
                continue
            if case["defect"]:
                shapes += 1
                (caught if hit else missed).append(case_folder.name)
                statuses[key] = "caught" if hit else "missed"
            else:
                controls += 1
                if hit:
                    false_alarms.append(case_folder.name)
                statuses[key] = "false" if hit else "clean"
            if arguments.verbose:
                print("    {}/{}: {} {}".format(kind_folder.name, case_folder.name, "defect" if case["defect"] else "control",
                                             "HIT" if hit else "-"))
                for finding in findings:
                    print("        {}:{} [{}]".format(*finding[:3]))
                if "Traceback" in output:
                    print("        " + output.strip().splitlines()[-1])
        model_only = " (the kind is left to the reviewer)" if not KIND_CODES.get(kind_number) else ""
        print("{}: caught {}/{}{}{}{}{}{}".format(
            kind_folder.name, len(caught), shapes, model_only,
            ", left to wemake: " + ", ".join(left_to_wemake) if left_to_wemake else "",
            ", left to ruff of the project: " + ", ".join(left_to_ruff) if left_to_ruff else "",
            ", missed: " + ", ".join(missed) if missed else "",
            ", false alarms on controls: {}/{} ({})".format(len(false_alarms), controls, ", ".join(false_alarms))
            if false_alarms else ", no false alarms ({} controls)".format(controls)))
        if own_codes(kind_number):
            total_shapes += shapes
            total_caught += len(caught)
        total_controls += controls
        total_false += len(false_alarms)
        total_unjudged += ["{}/{}".format(kind_folder.name, name) for name in unjudged]
    print("Total: caught {}/{} forms (without the kinds left to the reviewer), false alarms {}/{} controls.".format(
        total_caught, total_shapes, total_false, total_controls))
    if total_unjudged:
        print("Not judged (the place is not in the file, fix case.json): " + ", ".join(total_unjudged))
    if not statuses:
        print("no samples for the numbers of kinds {}: a number is the two digits of the folder, for example 06".format(" ".join(arguments.kinds)))
        return 2
    if arguments.update_baseline:
        if total_unjudged:
            print("The baseline is not written: some forms are not judged, fix case.json")
            return 2
        BASELINE.write_text(json.dumps(statuses, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                            encoding="utf-8", newline="\n")
        print("The baseline is written: {} ({} samples)".format(BASELINE.name, len(statuses)))
        return 0
    if arguments.check:
        regressions, improvements = compare_with_baseline(statuses, baseline, arguments.kinds)
        for line in improvements:
            print("Better than the baseline (update it: --update-baseline): " + line)
        for line in regressions:
            print("REGRESSION: " + line)
        print("Check against the baseline: {}".format("regression, {} lines".format(len(regressions)) if regressions else "ok"))
        return 1 if regressions else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
