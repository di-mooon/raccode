"""Rules of one project: this package does not know them, its team writes them. The program that starts the checks passes them as a
JSON list (PROJECT_RULES_VARIABLE of runtime.py), an entry has the fields
  files   - a glob of paths from the root of the repository (a string or a list; ** is any folders): where to check;
  added   - a regular expression: a changed line of such a file in which it is found is a violation;
  unless  - an optional expression: a file that has it anywhere is not checked;
  say     - what to tell the reader: what is wrong and how to do it right (in English, one or two sentences);
  note    - where the team wrote the rule down (optional), the report shows it.
An example (the goods are found by the code of the shelf, so the code of a box must not get into that field):

[{"files": "backend/warehouse/**/*.py", "added": "shelf_code\\s*=.*box_code",
  "say": "shelf_code keeps the code of the shelf (WH-...): stock.py finds the goods by it.",
  "note": "docs/warehouse.md"}]

This module has no dependencies; the report calls it (the rule PROJECT_RULE, after every edit and in a review).
Run by itself, it checks such a file for its author:
    raccode project-rules [<file>]
prints the rules it found and the errors of the entries; code 1 if there are errors."""
import argparse
import functools
import json
import os
import re

from raccode.runtime import PROJECT_RULES_VARIABLE, passed_file

FIELDS = ("files", "added", "unless", "say", "note")
REQUIRED = ("files", "added", "say")


def glob_pattern(glob):
    """Regex of a path glob: ** any folders (also none), * and ? inside one folder name."""
    parts, index = [], 0
    while index < len(glob):
        if glob.startswith("**/", index):
            parts.append("(?:.*/)?")
            index += 3
        elif glob.startswith("**", index):
            parts.append(".*")
            index += 2
        elif glob[index] == "*":
            parts.append("[^/]*")
            index += 1
        elif glob[index] == "?":
            parts.append("[^/]")
            index += 1
        else:
            parts.append(re.escape(glob[index]))
            index += 1
    return re.compile("".join(parts) + r"\Z")


def parse_check(item, where):
    """(check, None) or (None, error) of one entry."""
    if not isinstance(item, dict):
        return None, "{}: an entry is not a JSON object".format(where)
    unknown = sorted(set(item) - set(FIELDS))
    missing = [name for name in REQUIRED if not item.get(name)]
    if unknown or missing:
        return None, "{}: {}".format(where, "; ".join(
            (["unknown field " + ", ".join(unknown)] if unknown else [])
            + (["no " + ", ".join(missing)] if missing else [])))
    files = item["files"] if isinstance(item["files"], list) else [item["files"]]
    if not all(isinstance(glob, str) and glob for glob in files) or not isinstance(item["say"], str) or not isinstance(item.get("note") or "", str):
        return None, "{}: files is a glob or a list of globs, say and note are texts".format(where)
    compiled = {}
    for name in ("added", "unless"):
        if item.get(name) is None:
            continue
        try:
            compiled[name] = re.compile(item[name])
        except (re.error, TypeError) as error:
            return None, "{}: {} is not a regular expression: {}".format(where, name, error)
    return {"files": [glob_pattern(glob.strip("/")) for glob in files], "globs": files, "added": compiled["added"],
            "unless": compiled.get("unless"), "say": " ".join(item["say"].split()), "note": (item.get("note") or "").strip()}, None


def load():
    """(checks, errors of the entries) of the file that PROJECT_RULES_VARIABLE names."""
    return parsed_checks(json.dumps(passed_file(PROJECT_RULES_VARIABLE)[0]))


def place_of(number, item):
    """How an error names the entry: with the note the rule comes from, a program that joins many notes gives them no number the author knows."""
    note = item.get("note") if isinstance(item, dict) else None
    return "entry {} ({})".format(number, " ".join(note.split())) if isinstance(note, str) and note.strip() else "entry {}".format(number)


@functools.lru_cache(maxsize=2)   # asked for every changed file
def parsed_checks(text):
    parsed = [parse_check(item, place_of(number, item)) for number, item in enumerate(json.loads(text), start=1)]
    return [check for check, _error in parsed if check], [error for _check, error in parsed if error]


def applies(check, relative_path):
    return any(pattern.match(relative_path) for pattern in check["files"])


def violations(checks, relative_path, file_text, changed_lines):
    """[(line number, check)] of the changed lines of one file that a rule of the project forbids."""
    relative_path = relative_path.replace("\\", "/")
    relative_path = relative_path[2:] if relative_path.startswith("./") else relative_path
    lines = file_text.splitlines()
    found = []
    for check in checks:
        if not applies(check, relative_path) or (check["unless"] and check["unless"].search(file_text)):
            continue
        found += [(number, check) for number in sorted(changed_lines)
                  if 0 < number <= len(lines) and check["added"].search(lines[number - 1])]
    return found


def main(arguments=None):
    parser = argparse.ArgumentParser(prog="raccode project-rules", description="Reads a JSON file with rules of one project, lists them and names the mistakes in it.")
    parser.add_argument("file", nargs="?", help="without it the file that {} names".format(PROJECT_RULES_VARIABLE))
    file = parser.parse_args(arguments).file
    if file:
        os.environ[PROJECT_RULES_VARIABLE] = os.path.abspath(file)
    (checks, errors), problem = load(), passed_file(PROJECT_RULES_VARIABLE)[1]
    errors = [*errors, *filter(None, [problem])]
    for check in checks:
        print("{}{} -> /{}/: {}".format(check["note"] and check["note"] + ": ", ", ".join(check["globs"]), check["added"].pattern, check["say"]))
    for error in errors:
        print("ERROR " + error)
    print("{} rules, {} errors in {}".format(len(checks), len(errors), os.environ.get(PROJECT_RULES_VARIABLE) or "(no file named)"))
    return 1 if errors or not os.environ.get(PROJECT_RULES_VARIABLE) else 0
