"""The check after one edit: which rules hold on unfinished work, and what of them the reader is told.

The program that runs it after an edit gives this process a few seconds and ends it when they are over. So the answer is written part by part,
one JSON object on a line (--json); the caller keeps the parts that were ready, a part without a line was not checked:
    {"part": "format", "notice": "..."}                                           the project ruff changed the file
    {"part": "rules", "problem": "...", "notice": "...", "notes": [...], "unchecked": "..."}
    {"part": "copies", "problem": "...", "notes": [...], "unchecked": "..."}
    {"part": "...", "crashed": ["the check ... did not finish on this file: ..."], ...}
problem: BLOCKING findings, to fix now. DUPLICATES_GATE is for the review: here its codes never block (code on
its way to another file is a copy for one edit), those in STEP_RULES are notes, the others wait for the review.
notes: [{"rule", "line", "text", "key"}], the first ones matter most; key is the same after other edits of the file: the caller
shows a note once. Of a copy it is the place that is repeated, key_of_new the copy itself: when the code has moved, the search
may find the first copy as the place that exists.
unchecked (why a part looked at less than the whole project) and crashed (a check that ended with an error) are for the person."""
import difflib
import json
import re

from raccode.clones import api as clones
from raccode.clones import proven
from raccode.core import (
    ALL_CODES_SETTING, BLOCKING, DUPLICATE_CODES, SETTING_BLOCK, SETTING_OFF, SETTING_ON, FindingList, apply_allow_comments,
    apply_project_rules, finding_rule_id, hide_default_off, is_off_by_default, list_repository_code_files, read_check_mode,
    read_enabled_codes, read_project_rules, read_rules_catalog, read_setting, read_text, rule_level, source_lines_of,
    split_rule_id, superseded_by_codes,
)
from raccode.index import RepositoryIndex, index_python_source, parsed_repository_file
from raccode.js import index_script_source
from raccode.rules.copies import COPY_RULES
from raccode.syntax import ast

# The notes of a step, the most useful first: rules that are right before the work is finished and whose advice was right in
# most of the findings read. What the next edit may still answer (a function nobody calls yet, a parameter nobody passes, no
# test, code left behind) is not here, the review tells it. The reader acts on a note at once, so a wrong one costs more here
# than in the review: a copy of a block, a helper whose lines stand in the new code and the other forms of
# copies stay there. Of the copies with something left to decide (possible-copy) only a short whole function is a note.
STEP_RULES = (
    "DUPLICATE_FUNCTION/function-copy", "DUPLICATE_FUNCTION/method-copy", "DUPLICATE_CLASS/class-copy",
    "DUPLICATE_CONSTANT/same-file", "DUPLICATE_CONSTANT/same-name", "DUPLICATE_CONSTANT/same-folder",
    "DEAD_CHECK/never", "DEAD_CHECK/never-unless-call",
    "QUERY_IN_LOOP/get-per-row", "QUERY_IN_LOOP/get-per-row-hint",
)
# Places that differ in a copy a step tells: with more, following the advice was mostly wrong or arguable. The limit was
# chosen on the same few notes that show it, no others were read
COPY_DIFFERENCES = 1
DIFFERENCES_PATTERN = re.compile(r", (\d+) places? differs?: ")
STEP_CODES = frozenset(split_rule_id(rule_id)[0] for rule_id in STEP_RULES)
ONE_FILE_CODES = frozenset(("DEAD_CHECK", "DUPLICATE_CONSTANT"))   # proven by the edited file alone
READ_ANEW = 20   # so many files are read again after an edit; with more the project was not read yet, or another branch is out
NO_INDEX = "the index of the project is not built yet"
FUNCTION_NODES = (ast.FunctionDef, ast.AsyncFunctionDef)


class Answer:
    """The parts of the answer. as_json: each is written at once; else the caller prints them at the end."""

    def __init__(self, as_json):
        self.as_json, self.parts = as_json, []

    def tell(self, part, **values):
        self.parts.append(dict(part=part, **{name: value for name, value in values.items() if value}))
        if self.as_json:
            print(json.dumps(self.parts[-1]), flush=True)

    def print_text(self):
        """The same for a person or a program that does not read JSON: problems, then what is only to be known."""
        lines = [part["problem"] for part in self.parts if "problem" in part]
        lines += [part["notice"] for part in self.parts if "notice" in part]
        lines += ["Note, line {}: {}".format(note["line"], note["text"]) for part in self.parts for note in part.get("notes", ())]
        lines += ["Not checked: " + reason for part in self.parts for reason in [*part.get("crashed", ()), part.get("unchecked")] if reason]
        if lines:
            print("\n".join(lines))


# ---- the lines of the edit ----
def parse_lines(text):
    """"12-30,44-44" -> {12, ..., 30, 44}; None: not known, the edit may have been anywhere in the file."""
    if not text:
        return None
    lines = set()
    for part in text.split(","):
        first, _, last = part.partition("-")
        lines.update(range(int(first), int(last or first) + 1))
    return lines


def moved_lines(lines, before, after):
    """The same lines after a formatter wrote the file anew."""
    if lines is None or before == after:
        return lines
    moved = set()
    for tag, start, end, new_start, new_end in difflib.SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        if tag == "equal":
            moved.update(line - start + new_start for line in lines if start < line <= end)
        elif any(start < line <= end for line in lines):
            moved.update(range(new_start + 1, new_end + 1))
    return moved


def edited_places(file_path, lines, changed_lines):
    """The changed lines of the functions the edit touched: a note may stand at the loop, the edit inside it."""
    syntax_tree = parsed_repository_file(file_path) if lines is not None and file_path.endswith(".py") else None
    if lines is None:
        return changed_lines
    places = set(lines)
    for node in ast.walk(syntax_tree) if syntax_tree is not None else ():
        if isinstance(node, FUNCTION_NODES):
            function_lines = range(min([node.lineno, *(item.lineno for item in node.decorator_list)]), node.end_lineno + 1)
            if not lines.isdisjoint(function_lines):
                places.update(function_lines)
    return places & changed_lines


# ---- which checks run ----
def codes_of_a_step(has_index):
    """What can block, and the rules of the notes; without the index only those the edited file proves alone."""
    blocking = {item["code"] for item in read_rules_catalog().values()
                if BLOCKING in [rule_level(item), *(rule_level(item, sub_rule) for sub_rule in item.get("sub_rules", ()))]
                or read_check_mode(item["code"] + "_CHECK") == SETTING_BLOCK}
    codes = blocking | (STEP_CODES if has_index else ONE_FILE_CODES)
    stronger = (codes_above for code, codes_above in superseded_by_codes().items() if code in codes)
    # In a serializer SERIALIZER_QUERY takes the place of QUERY_IN_LOOP on a line, but a step does not tell it, and its search
    # of the whole project for the views of a serializer takes seconds: without it the note of QUERY_IN_LOOP stays
    return codes.union(("ruff", "eslint"), *stronger) - ({"SERIALIZER_QUERY"} - blocking)


def project_index(file_path):
    """(the index of the project, why it is of the edited file only)"""
    index = RepositoryIndex(list_repository_code_files(), maximum_read=READ_ANEW)
    if not index.is_unread:
        return index, ""
    text = read_text(file_path)
    entry = index_python_source(text, file_path) if file_path.endswith(".py") else index_script_source(text)
    return RepositoryIndex([file_path], entries={file_path: entry}), NO_INDEX


# ---- notes ----
def split_findings(findings, base_commit, notes, places=None):
    """(BLOCKING findings, those that become notes, the most useful first). places: the lines a note may stand at."""
    enabled_codes = read_enabled_codes(base_commit, notes)
    shows_all = read_setting(ALL_CODES_SETTING, SETTING_OFF).strip().lower() == SETTING_ON
    blocking, told = [], []
    for finding in findings.findings:
        rule_id = finding_rule_id(finding)
        if finding[0] == BLOCKING and finding[3] not in DUPLICATE_CODES:
            blocking.append(finding)
        elif rule_id in STEP_RULES and (places is None or finding[2] in places) \
                and (shows_all or not is_off_by_default(rule_id, enabled_codes)):
            told.append(finding)
    return blocking, sorted(told, key=lambda finding: (STEP_RULES.index(finding_rule_id(finding)), finding[2]))


def crashed_checks(findings):
    """What run.py says of a check that ended with an error."""
    return [finding[4] for finding in findings.findings if finding[3] == "CHECKS_SKIPPED"]


def note_of(finding, key, key_of_new=()):
    """One line for the reader: what is there and what to do."""
    message, fix = finding[4].strip(), finding[5].strip().rstrip(".")   # the message may begin with a name of the code
    text = "{} {}{}.".format(message, fix[:1].upper(), fix[1:])
    return {"rule": finding_rule_id(finding), "line": finding[2], "text": " ".join(text.split()), "key": "|".join(key),
            **({"key_of_new": "|".join(key_of_new)} if key_of_new else {})}


def rule_notes(findings):
    """Notes of the rules of one file. The key has the text of the line: it stays when the line moves."""
    notes = []
    for finding in findings:
        lines = source_lines_of(read_text(finding[1]))
        line = lines[finding[2] - 1].strip() if finding[2] <= len(lines) else ""
        notes.append(note_of(finding, (finding[3], finding[1], line)))
    return notes


# ---- copies ----
def step_copies(file_path, base_commit, lines, changed_lines):
    """(BLOCKING findings, notes, why less than the whole project was searched). lines: None or the lines of the edit; only
    the functions with one of them are compared: what an earlier edit copied was told then (when that check did not finish,
    the caller gives no lines the next time)."""
    indexes, _ = clones.project_indexes(clones.default_cache_path(), with_left_out=False, maximum_read=READ_ANEW)
    unchecked = "" if indexes else NO_INDEX
    touched = changed_lines if lines is None else lines
    findings, names, notes = FindingList(), {}, []
    for index in indexes or [clones.Index([file_path], clones.PythonFiles)]:
        entries = clones.changed_entries(index, base_commit) if base_commit else index.entries   # no commit yet: all is new
        probes = [entry for entry in entries if entry.file == file_path
                  and not touched.isdisjoint(range(entry.line, entry.end_line + 1))]
        copies = clones.find_copies(index, base_commit, {file_path}, with_left_behind=False, probes=probes,
                                    with_unused=False)[0] if probes else ()   # a caller may come with the next edit
        for copy in copies:
            differences = DIFFERENCES_PATTERN.search(copy.message)   # of a class copy only the text has all of them
            if differences and int(differences[1]) > COPY_DIFFERENCES:
                continue   # the review tells it
            # a short function that was just copied is told now, under the name of what was copied: joining it costs least now
            is_short = copy.doubt == proven.LITTLE_WORK and copy.code != "DUPLICATE_BLOCK"
            level, code, rule_id = COPY_RULES["{}/{}".format(copy.code, copy.sub_rule) if is_short else copy.rule_id]
            sub_rule = split_rule_id(rule_id)[1]
            message = copy.message.replace(clones.DOUBT_NOTE.format(copy.doubt), "") if is_short else copy.message
            findings.add(level, file_path, copy.line, code, message, copy.fix, sub_rule=sub_rule)
            names[code, sub_rule, copy.line] = [(code, entry.file, name) for entry, name in zip(
                (copy.pair.other, copy.pair.own), reversed(copy.names))]
    hide_default_off(findings, base_commit, notes)
    apply_project_rules(findings, read_project_rules(notes, base_commit))
    apply_allow_comments(findings, notes, {file_path: changed_lines})
    blocking, told = split_findings(findings, base_commit, notes)
    # The key is the place it repeats: while the author moves that code to a shared class, the new class is a copy of it too
    return blocking, [note_of(finding, *names[finding[3], finding.sub_rule, finding[2]]) for finding in told], unchecked
