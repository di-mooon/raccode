"""Which sure copies of JavaScript and TypeScript the code alone proves (a module of clones/api.py): the same
question as clones/proven.py asks for Python, with the facts a script has: its package.json, who imports whom."""
import os
import re

from raccode.clones import proven
from raccode.clones.report import CORE
from raccode.clones.script_code import script_modules
from raccode.clones.script_worth import ScriptSide
from raccode.clones.worth import OLD_PATTERN, SAMPLE_PATTERN
from raccode.script_unused import is_part_of_component_set, registry_files

# each file is read, copied or started alone
SNIPPET_PATTERN = re.compile(r"(^|/)(snippets?|quickstarts?|starters?|_+stor(?:y|ies)_*)/|\.stories\.|tutorial", re.IGNORECASE)
MODULE_PATTERN = re.compile(r"^\s*(import|export)\b|\brequire\s*\(|\bmodule\.exports\b|\bimport\s*\(|\bdefine\s*\(", re.MULTILINE)
LEAST_STATEMENTS = 6   # with those inside a statement and the elements of markup that hold code; fewer are not worth a function of their own


def are_plugins(own_file, other_file):
    """weather/view.jsx and openweather/view.jsx: the same file of two folders side by side that do not import each other. An
    index file has the name of its folder."""
    folders = [os.path.dirname(path) for path in (own_file, other_file)]
    names = [os.path.splitext(os.path.basename(path))[0] for path in (own_file, other_file)]
    return names[0] == names[1] != "index" and folders[0] != folders[1] and os.path.dirname(folders[0]) == os.path.dirname(folders[1]) \
        and not reaches(own_file, other_file) and not reaches(other_file, own_file)


def is_wanted(entry):
    """A comment at the function says that it repeats another one."""
    rows = (CORE.read_text(entry.file) or "").split("\n")[max(entry.line - 1 - proven.LINES_ABOVE, 0):entry.end_line]
    comments = [row.partition("//")[2] or row for row in rows if "//" in row or row.strip().startswith(("*", "/*"))]
    return any(map(proven.WANTED_PATTERN.search, comments))


def reaches(path, target):
    """Does this file import the other one, by any way?"""
    modules, seen, pending = script_modules(), {path}, [path]
    while pending:
        for found in modules.imports(pending.pop()) - seen:
            if found == target:
                return True
            seen.add(found)
            pending.append(found)
    return False


def script_doubt(index, finding, hierarchy):
    own, other, is_part = finding.pair.own, finding.pair.other, finding.code == "DUPLICATE_BLOCK"
    files = own.file, other.file
    match = finding.pair.match
    holes = (match.region if is_part and match.region is not None else match).holes
    if any(pattern.search(path) for pattern in (SAMPLE_PATTERN, SNIPPET_PATTERN, OLD_PATTERN) for path in files):
        return "one of the two is a sample or old code"
    if any(map(proven.VENDORED_PATTERN.search, files)):
        return "the code comes from another project"
    if any(path in registry_files() or is_part_of_component_set(path) for path in files):
        return "one of the two is copied into other projects file by file"
    if len(finding.parts) > 1 or own.kind == "class" or finding.sub_rule in ("class-copy", "module-copy"):
        return "what only one of the two has must stay"
    if len(holes) > 1 or not all(map(proven.is_parameter, holes)):
        return "{} place{} differ{}".format(len(holes), *(("", "s") if len(holes) == 1 else ("s", "")))
    if len(set(map(script_modules().package_folder, files))) > 1:
        return "each folder is shipped alone"
    if own.file != other.file and not all(MODULE_PATTERN.search(CORE.read_text(path) or "") for path in files):
        return "a page loads one of the files as a plain script, it cannot import"
    if own.file != other.file and (proven.equal_tail(*files) > 1 or are_plugins(*files)):
        return "each folder has the same files"
    if proven.base_has_its_own(index, finding, hierarchy):
        return "a class both extend has another method of this name"
    sides = [ScriptSide(entry, lines if is_part else None) for entry, lines in ((own, finding.lines), (other, finding.other_lines))]
    if not all(side.body for side in sides) or any(side.code_lines < proven.LEAST_LINES or side.work < LEAST_STATEMENTS for side in sides):
        return proven.LITTLE_WORK
    if any(side.inputs + side.outputs > proven.MOST_VALUES for side in sides) and is_part:
        return "a function for the lines would take and give back many values"
    if not holes and sides[0].inputs != sides[1].inputs:
        return "one of the two works with a value the other one has not"
    if is_wanted(own) or is_wanted(other):
        return "a comment says that the copy is known"
    if proven.is_frame(index, finding):
        return "more than {} functions of the project have each of these lines".format(proven.FRAME_FUNCTIONS)
    if own.file != other.file and finding.fix.startswith(("call ", "use ")) and reaches(other.file, own.file):
        return "{} imports this file".format(other.file)
    return ""
