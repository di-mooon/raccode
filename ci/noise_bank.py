"""The noise bank ci/noise_bank/: forms of false findings of the checks (F1, F2, ...). Every form is a folder <ID>/ with
case.json and files/ (copies of the files of the sample folder, as the scanner of noise saw them). A form is noise if
review_checks.py gives its code on its line.

The project of a form is built as the scanner builds it (one way for .py, one for .ts/.tsx/.js/.jsx):
git clone --shared of the project of the corpus at the commit of case.json, the files of the form (and the tests of a
script folder, base_removed) are removed from the index and committed as the base, the copies of files/ are put on top,
review_checks.py --base <base> --all-lines --no-django. Forms with the same project, commit and set of files take one run.

The bank and the corpus are local, not in git (.gitignore), like ci/review_bank/. The path of the bank is NOISE_BANK, of
the corpus NOISE_CORPUS (it has no default), another version of the checks is REVIEW_TOOLS (the folder ci/launch of its
clone).

Run from the root of the repository:
    python ci/noise_bank.py                  # all forms; the total "noise X of N"
    python ci/noise_bank.py F3 F12 -v        # only these forms, with the findings on their lines
    python ci/noise_bank.py --jobs 3         # three projects of forms at the same time (own clones); the same output and total
    python ci/noise_bank.py --add F28 SAVE_IN_LOOP shop shop/utils/x.py:12,30 [--open]
                                             # a new form: a copy of the folder of the file from the corpus and case.json
Exit code: 0: no noise on closed forms (open ones, --open, are shown apart and do not count); 1: noise on a closed
form or the project of a form was not built; 2: no bank, no corpus or no forms with these IDs.
"""
import argparse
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
BANK = Path(os.environ.get("NOISE_BANK", str(ROOT / "ci" / "noise_bank")))
CORPUS = Path(os.environ["NOISE_CORPUS"]) if os.environ.get("NOISE_CORPUS") else None
TOOLS = Path(os.environ.get("REVIEW_TOOLS", str(ROOT / "ci" / "launch")))
TIME_LIMIT_SECONDS = 1800
GROUP_LIMIT = 30   # files of the folder in a form, as the scanner takes
FINDING_LINE = re.compile(r"^\s+(?P<file>[^\s:]+):(?P<line>\d+) \[(?P<code>[^\]]+)\]")   # as in review_bank.py
PLACE = re.compile(r"^(?P<file>.+):(?P<lines>\d+(?:,\d+)*)$")
SKIPPED_PARTS = ("migrations", "tests", "test", "fixtures")
LINTER_CODE_PREFIXES = ("eslint ",)   # ESLint runs with the config of the project: the package does not check its forms
SCRIPT_SUFFIXES = (".ts", ".tsx", ".js", ".jsx")   # as the scanner takes for scripts
# folders that the scanner does not take; it takes *.stories.tsx and *.test.ts right in the folder (its suffix pattern does not match)
SCRIPT_SKIPPED = re.compile(r"(^|/)(__tests__|tests?|e2e|__stories__|stories|__mocks__|dist|build|generated|migrations"
                            r"|legacy-[^/]*|locales?|i18n|public|api/models)(/|$)")


def git(folder, *arguments):
    environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    return subprocess.run(["git", "-c", "user.name=bank", "-c", "user.email=bank@example.invalid",
                           "-c", "commit.gpgsign=false", *arguments], cwd=str(folder), env=environment,
                          capture_output=True, text=True, encoding="utf-8", errors="replace")


def parse_findings(output):
    """[(file, line, code)] from the output of review_checks.py."""
    return [(match.group("file"), int(match.group("line")), match.group("code"))
            for match in map(FINDING_LINE.match, output.splitlines()) if match]


def noise_hits(case, findings):
    """Findings of the codes of the form on its lines: [(file, line, code)]."""
    codes = set(case["codes"])
    places = {(place["file"], line) for place in case["places"] for line in place["lines"]}
    return [finding for finding in findings if finding[2] in codes and (finding[0], finding[1]) in places]


def group_files(project_folder, file_path):
    """Files right in the folder of the file (without tests and migrations), like a group of the scanner; the file of the
    sample always. For a .py file: the .py files of the folder; for .ts/.tsx/.js/.jsx: the script files of the folder."""
    folder = file_path.rsplit("/", 1)[0] if "/" in file_path else ""
    is_script = file_path.endswith(SCRIPT_SUFFIXES)
    listed = git(project_folder, "ls-files", "--", folder or ".").stdout.splitlines()
    names = []
    for name in sorted(listed):
        parts = name.lower().split("/")
        if (name.rsplit("/", 1)[0] if "/" in name else "") != folder:
            continue
        if is_script:
            if name.endswith(SCRIPT_SUFFIXES) and not SCRIPT_SKIPPED.search(name):
                names.append(name)
            continue
        if not name.endswith(".py") or any(part in SKIPPED_PARTS for part in parts) or parts[-1].startswith("test"):
            continue
        names.append(name)
    names = names[:GROUP_LIMIT]
    if file_path not in names:
        names.append(file_path)
    return names


def script_folder_tests(project_folder, file_path):
    """Tests of a script folder that the scanner also removes from the base: <folder>/__tests__/, tests/, test/, *.test.* and
    *.spec.* in it. Nothing for .py (the scanner does not remove tests there)."""
    if not file_path.endswith(SCRIPT_SUFFIXES):
        return []
    folder = file_path.rsplit("/", 1)[0] if "/" in file_path else ""
    tests = []
    for name in git(project_folder, "ls-files", "--", folder or ".").stdout.splitlines():
        rest = name[len(folder) + 1:] if folder else name
        if rest.startswith(("__tests__/", "tests/", "test/")) \
                or ("/" not in rest and re.search(r"\.(test|spec)\.[jt]sx?$", rest)):
            tests.append(name)
    return tests


def parse_place(text):
    match = PLACE.match(text)
    if not match:
        raise ValueError("the place {}: <file>:<line>[,<line>...] is needed".format(text))
    return {"file": match.group("file"), "lines": [int(number) for number in match.group("lines").split(",")]}


def missing_corpus():
    """Why the projects of the forms cannot be read, or ""."""
    if CORPUS is None:
        return "NOISE_CORPUS is not set: it has to name the folder with the projects of the forms"
    return "" if CORPUS.is_dir() else "no corpus {}: NOISE_CORPUS has to name the folder with the projects of the forms".format(CORPUS)


def add_case(case_id, codes, project, places, is_open):
    """A new form: copies of the files of the folders of the places from the corpus and case.json. An error is a text, else ''."""
    project_folder = CORPUS / project
    if not (project_folder / ".git").exists():
        return "no corpus project {}".format(project_folder)
    case_folder = BANK / case_id
    if case_folder.exists():
        return "the form {} already exists: {}".format(case_id, case_folder)
    try:
        parsed = [parse_place(text) for text in places]
    except ValueError as error:
        return str(error)
    files, tests = [], []
    for place in parsed:
        if not (project_folder / place["file"]).is_file():
            return "no file {} in {}".format(place["file"], project_folder)
        files += [name for name in group_files(project_folder, place["file"]) if name not in files]
        tests += [name for name in script_folder_tests(project_folder, place["file"]) if name not in tests]
    commit = git(project_folder, "rev-parse", "HEAD").stdout.strip()
    for name in files:
        target = case_folder / "files" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(str(project_folder / name), str(target))
    case = {"id": case_id, "codes": codes.split(","), "project": project, "commit": commit, "files": files,
            "places": parsed, "open": is_open}
    if tests:
        case["base_removed"] = tests   # tests of the folder: removed from the base, new in the clone, as the scanner does
    (case_folder / "case.json").write_text(json.dumps(case, ensure_ascii=False, indent=1) + "\n", encoding="utf-8",
                                           newline="\n")
    return ""


def run_group(project, commit, files, case_folder, base_removed=()):
    """(findings, output) of review_checks.py on a project with these files as new ones; findings None: it was not built."""
    with tempfile.TemporaryDirectory(prefix="noise-bank-") as temporary:
        clone = Path(temporary) / project
        done = git(temporary, "clone", "-q", "--shared", "--no-checkout", str(CORPUS / project), str(clone))
        if done.returncode or git(clone, "checkout", "-q", commit).returncode:
            return None, "cannot clone {} at {}: {}".format(project, commit, done.stderr.strip())
        git(clone, "rm", "-q", "--cached", "--ignore-unmatch", "--", *files, *base_removed)
        git(clone, "commit", "-q", "--no-verify", "--allow-empty", "-m", "base without the noise files")
        base = git(clone, "rev-parse", "HEAD").stdout.strip()
        for name in files:
            shutil.copyfile(str(case_folder / "files" / name), str(clone / name))
        output = run_checks(clone, base)
    if output is None:
        return None, "review_checks.py took longer than {} s".format(TIME_LIMIT_SECONDS)
    if "Traceback" in output:
        return None, output.strip().splitlines()[-1]
    return parse_findings(output), output


def run_checks(clone, base):
    """The output of review_checks.py --all-lines --no-django in the clone (as the scanner runs it); None: timeout."""
    environment = package_source.package_environment(
        TOOLS.parent.parent, dict(os.environ, REVIEW_MAX_OUTPUT_LINES="1000000", REVIEW_ALL_CODES="on"))   # every code
    try:
        result = subprocess.run([sys.executable, str(TOOLS / "review_checks.py"), "--base", base,
                                 "--all-lines", "--no-django"], cwd=str(clone), env=environment,
                                capture_output=True, text=True, encoding="utf-8", errors="replace",
                                timeout=TIME_LIMIT_SECONDS)
    except subprocess.TimeoutExpired:
        return None
    return result.stdout + result.stderr


def load_cases(ids):
    cases = []
    for case_file in sorted(BANK.glob("*/case.json"), key=lambda path: natural_key(path.parent.name)):
        case = json.loads(case_file.read_text(encoding="utf-8"))
        case["folder"] = case_file.parent
        if not ids or case["id"] in ids:
            cases.append(case)
    return cases


def natural_key(name):
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", name)]


def is_linter_case(case):
    """A form of a linter (codes "eslint ..."): the config of the project chooses rules and levels, the package does not check them."""
    return bool(case["codes"]) and all(code.startswith(LINTER_CODE_PREFIXES) for code in case["codes"])


def check(ids, verbose, jobs=1):
    cases = load_cases(ids)
    if not cases:
        print("no forms{} in the bank {}".format(" " + " ".join(ids) if ids else "", BANK))
        return 2
    linter_cases = [case["id"] for case in cases if is_linter_case(case)]
    cases = [case for case in cases if not is_linter_case(case)]
    if linter_cases:
        print("forms of a linter, not checked (the config of the project has the rules): " + ", ".join(linter_cases))
    if not cases:
        return 0
    runs = {}
    for case in cases:
        runs.setdefault((case["project"], case["commit"], tuple(sorted(case["files"])),
                         tuple(sorted(case.get("base_removed", [])))), []).append(case)
    noisy, open_noisy, broken = [], [], []
    def run_one(item):
        (project, commit, files, base_removed), group = item
        return run_group(project, commit, list(files), group[0]["folder"], base_removed)
    if jobs > 1:   # each group is its own clone and review_checks process; results are read in the same order
        with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
            results = list(pool.map(run_one, runs.items()))
    else:
        results = [run_one(item) for item in runs.items()]
    for ((project, commit, files, base_removed), group), (findings, output) in zip(runs.items(), results):
        for case in group:
            if findings is None:
                broken.append(case["id"])
                print("{}: not checked: {}".format(case["id"], output))
                continue
            hits = noise_hits(case, findings)
            if hits:
                (open_noisy if case.get("open") else noisy).append(case["id"])
            if verbose or hits:
                print("{}{}: {}".format(case["id"], " (open)" if case.get("open") else "",
                                        "noise" if hits else "clean"))
                for file_path, line, code in hits:
                    print("    {}:{} [{}]".format(file_path, line, code))
    closed = [case for case in cases if not case.get("open")]
    opened = [case for case in cases if case.get("open")]
    print("noise {} of {}{}{}".format(
        len(noisy), len(closed), ": " + ", ".join(noisy) if noisy else "",
        "; open forms {}, noise on {}".format(len(opened), len(open_noisy)) if opened else ""))
    if broken:
        print("not checked: " + ", ".join(broken))
    return 1 if noisy or broken else 0


def main():
    parser = argparse.ArgumentParser(description="The noise bank: forms of false findings of review_checks.py.")
    parser.add_argument("ids", nargs="*", help="IDs of forms (F1, F12); without them all")
    parser.add_argument("-v", "--verbose", action="store_true", help="show every form")
    parser.add_argument("--add", nargs="+", metavar="ARG",
                        help="ID CODES PROJECT FILE:LINES [FILE:LINES ...]: a new form from the corpus")
    parser.add_argument("--open", action="store_true", help="with --add: the form is not fixed yet")
    parser.add_argument("--jobs", type=int, default=1, metavar="N",
                        help="how many projects of forms to check at the same time (each has its own clone); the same output and total")
    arguments = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if arguments.add:
        if len(arguments.add) < 4:
            print("--add: ID CODES PROJECT FILE:LINES are needed")
            return 2
        case_id, codes, project, *places = arguments.add
        error = missing_corpus() or add_case(case_id, codes, project, places, arguments.open)
        print(error or "the form {} is added: {}".format(case_id, BANK / case_id))
        return 2 if error else 0
    if not BANK.is_dir():
        print("no noise bank {}: the bank is not in git, only the keeper of the bank has it. "
              "Put the bank into ci/noise_bank/ or give its path in NOISE_BANK".format(BANK))
        return 2
    if missing_corpus():
        print(missing_corpus())
        return 2
    return check(arguments.ids, arguments.verbose, arguments.jobs)


if __name__ == "__main__":
    sys.exit(main())
