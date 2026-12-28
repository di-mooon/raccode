"""false_findings.py - findings somebody looked at and called wrong, kept outside of the code: the JSON list of FALSE_FINDINGS_VARIABLE (runtime.py).

    [{"rule": "N_PLUS_ONE", "file": "shop/views.py", "line": "for row in rows:", "under": "def index(request):", "reason": "two rows at most"}]

rule    the code as in the report, CODE/sub-rule for one form of it;
file    from the root of the repository, with /;
line    the text of the line without the spaces around it; without it the mark is for the whole file;
under   the nearest line above that is less indented, not blank and no comment, without spaces around it; "" when there is none;
reason  why the finding is wrong, the report shows it.
The place is a text and not a number: the mark holds while other lines of the file move. An entry with another key, or without a rule, a file or a
reason, is not applied, and a Note tells of it: a misspelled "line" would turn off the whole file."""
from raccode.former_names import present_code
from raccode.runtime import FALSE_FINDINGS_VARIABLE, passed_file

MARK_KEYS = {"rule": True, "file": True, "reason": True, "line": False, "under": False}   # is it needed
COMMENT_STARTS = ("#", "//", "/*", "*", "<!--", "{#")


def problem_of_a_mark(item):
    if not isinstance(item, dict):
        return "a mark is an object"
    unknown = sorted(set(item) - set(MARK_KEYS))
    if unknown:
        return "unknown keys: " + ", ".join(unknown)
    if not all(isinstance(value, str) for value in item.values()):
        return "every value is a text"
    missing = [key for key, is_needed in MARK_KEYS.items() if is_needed and not item.get(key, "").strip()]
    return "no " + ", ".join(missing) if missing else ""


def false_findings():
    """The marks that can be applied."""
    return [{"line": "", "under": "", **item, "rule": present_code(item["rule"].strip()), "file": item["file"].replace("\\", "/")} for item in passed_file(FALSE_FINDINGS_VARIABLE)[0] if not problem_of_a_mark(item)]


def problems_of_marks():
    """For the Notes: which entries are not applied."""
    return ["{}: mark {} not applied: {}".format(FALSE_FINDINGS_VARIABLE, number, problem_of_a_mark(item))
            for number, item in enumerate(passed_file(FALSE_FINDINGS_VARIABLE)[0], start=1) if problem_of_a_mark(item)]


def line_it_is_under(source_lines, line_number):
    text = source_lines[line_number - 1].expandtabs(4)
    indent = len(text) - len(text.lstrip())
    for above in range(line_number - 2, -1, -1):
        line = source_lines[above].expandtabs(4)
        stripped = line.strip()
        if stripped and not stripped.startswith(COMMENT_STARTS) and len(line) - len(line.lstrip()) < indent:
            return stripped
    return ""


def is_at(mark, source_lines, line_numbers):
    """The mark is for the whole file, or for one of these lines."""
    return not mark["line"].strip() or any(
        1 <= number <= len(source_lines) and source_lines[number - 1].strip() == mark["line"].strip()
        and line_it_is_under(source_lines, number) == mark["under"].strip() for number in line_numbers)
