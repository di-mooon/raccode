"""The file rules in the review of a branch: which findings of the whole repository belong to the branch.
Python 3.10+, needs PyYAML.

files/api.py always checks the whole repository, because a rule compares two files. A finding belongs to the branch when
- its line is a line the branch added or changed;
- a file it is compared with (finding.related) differs from the base;
- the base commit does not have it: the branch took away what the other file names (a file, an ARG, a make target), or
  changed a line beside the one the finding is on.
"""
import os
import posixpath
import re
import subprocess

from raccode.core import (
    BLOCKING, MIGRATION_FILE_PATTERN, TEMPLATE_FILE_PATTERN, base_tree_files, is_python_code_file, is_script_code_file,
    is_skipped_path, is_test_file, read_rules_catalog, rule_level, run_git,
)

FILE_RULE_CODES = frozenset(("ANSIBLE", "CI_PIPELINE", "COMPOSE", "DEPS", "DOCKERFILE", "SHELL"))
NOT_CHECKED_NOTE_START = "not checked: "
TOOL_ERROR_NOTE_START = "tool error: "
MAXIMUM_NAMED_FILES = 3
FILE_NAME = re.compile(r"[\w./-]*\w\.[A-Za-z]\w{0,9}(?=[\"'`])")   # "site/nginx.conf" in the text of a program
CONFIGURATION_MASKS = ("*.yml", "*.yaml", "*.sh", "*.bash", "*.toml", "*.json", "*.mk", "*akefile*", "*ockerfile*", "*ontainerfile*", "*.cfg", "*.env*")
# parts of a message that change with every edit above or beside the finding
MOVING_NUMBERS = re.compile(r"\bline \d+|\b\d+ (?=(?:such|other|lines|files|packages)\b)")


def is_program_source(file_path):
    folder, _slash, below = file_path.rpartition("/templates/")
    if below and os.path.isdir(os.path.join(folder, "tasks")):
        return False   # roles/web/templates/index.html: the variables of an Ansible role
    return bool(is_python_code_file(file_path) or is_script_code_file(file_path) or is_test_file(file_path)
                or MIGRATION_FILE_PATTERN.search(file_path) or TEMPLATE_FILE_PATTERN.search(file_path))


def level_of(code, sub_rule):
    return rule_level(read_rules_catalog()[code], {"id": sub_rule})


def has_blocking_file_rule():
    """A file rule is BLOCKING: the hook after an edit shows only those, without one it does not read the repository."""
    catalog = read_rules_catalog()
    return any(level_of(code, sub_rule["id"]) == BLOCKING and "default_off" not in sub_rule
               for code in FILE_RULE_CODES if code in catalog for sub_rule in catalog[code]["sub_rules"])


def files_of_branch(base_commit):
    """The files that differ from the base, the deleted ones and those that only lost lines too. New files git does not
    know yet are not here: they are among the changed files of the review."""
    names = ["diff", "--no-color", "--no-ext-diff", "--name-only", "--no-renames", "-z", base_commit]
    output = run_git(names) if base_commit else ""
    return {path for path in (output or "").split("\0") if path}


def names_a_program(root, changed_paths, base_commit):
    """A config file or a script of the repository names one of these programs: python tools/release.py, python -m ci.release.
    What the program writes or reads can be the other half of a finding there. The same for a file name the branch took out
    of a program: nothing makes that file any more."""
    removed = [line[1:] for line in (run_git(["diff", "-U0", "--no-color", "--no-ext-diff", base_commit, "--", *sorted(changed_paths)])
                                     or "").splitlines() if line.startswith("-") and not line.startswith("---")] if base_commit else []
    if any("GITHUB_OUTPUT" in line or "GITHUB_ENV" in line or "set-output" in line for line in removed):
        return True   # a value a later step reads
    names = {posixpath.basename(path) for path in changed_paths} - {"__init__.py"}
    for path in changed_paths:
        parts = re.sub(r"(?:/__main__)?\.py\Z", "", path).split("/") if path.endswith(".py") else []
        names.update(".".join(parts[start:]) for start in range(len(parts) - 1))   # src/ci/meta.py is ci.meta for python -m
    names.update(posixpath.basename(name) for line in removed for name in FILE_NAME.findall(line))
    command = ["git", "-C", root, "grep", "--untracked", "-lwF", "-f", "-", "--", *CONFIGURATION_MASKS]
    found = subprocess.run(command, input="\n".join(sorted(names)).encode("utf-8"), capture_output=True, check=False)
    return found.returncode != 1   # 1: git looked and found nothing


def only_in(findings, before, own=frozenset()):
    """The findings the base does not have. The same message twice: as many stay as were added, those whose line is
    farthest from the lines of the base. own: the findings of the branch by their line, they are the added ones first."""
    known = {}
    for finding in before:
        known.setdefault(message_key(finding), []).append(finding.line)
    pairs = sorted((finding in own, abs(line - finding.line), position, line) for position, finding in enumerate(findings)
                   for line in known.get(message_key(finding), ()))
    matched = set()
    for _is_own, _distance, position, line in pairs:
        lines = known[message_key(findings[position])]
        if position not in matched and line in lines:
            matched.add(position)
            lines.remove(line)
    return [finding for position, finding in enumerate(findings) if position not in matched]


def message_key(finding):
    return finding.path, finding.code, finding.sub_rule, MOVING_NUMBERS.sub("", finding.message)


def findings_of_branch(root, changed_lines_by_file, base_commit, only_these_files, notes):
    """The findings of the branch. only_these_files: the hook after an edit of one file, nothing else counts."""
    differing = set() if only_these_files else files_of_branch(base_commit)
    changed_paths = differing | set(changed_lines_by_file)
    if all(is_program_source(path) for path in changed_paths) and all(os.path.lexists(path) for path in differing) \
            and (only_these_files or not names_a_program(root, changed_paths, base_commit)):
        return []   # Python and JavaScript only, nothing was deleted, and no config file names what changed
    from raccode.files import api as files_api   # its readers cost more than most hooks take
    from raccode.files.base import BaseProject
    from raccode.files.project import ProjectFiles

    head = ProjectFiles(root)
    result = files_api.check(root, project=head)
    add_notes(result, changed_paths, notes)
    own, others = [], []
    for finding in result.findings:
        is_own = any(line in changed_lines_by_file.get(path, ()) if path == finding.path else path in changed_paths
                     for path, line in ((finding.path, finding.line), *finding.related))
        (own if is_own else others).append(finding)
    if not base_commit:
        return own + others   # the first commit is not made yet: everything is new
    if others and not only_these_files and base_tree_files(base_commit) is not None:
        with BaseProject(root, base_commit, changed_paths, head) as project:
            before = files_api.check_project(project)
        if before.failed:   # its findings are missing there and would all look new
            notes.append(TOOL_ERROR_NOTE_START + "the file rules did not read the base commit ({}): what this branch "
                         "broke in lines it did not change is not reported".format(before.failed[0][1]))
        else:
            own += [finding for finding in only_in(result.findings, before.findings, own) if finding in others]
    return own


def add_notes(result, changed_paths, notes):
    from raccode.files.yaml import TEMPLATE_REASON   # needs PyYAML
    unread = {path: (line, reason) for path, line, reason in reversed(result.unread) if not is_skipped_path(path)}   # the first reason of each file
    templates = sorted(path for path in unread if path in changed_paths and unread[path][1] == TEMPLATE_REASON)
    if templates:
        notes.append("{}{} YAML templates, they are YAML only after they are filled in: {}{}".format(
            NOT_CHECKED_NOTE_START, len(templates), ", ".join(templates[:MAXIMUM_NAMED_FILES]),
            ", ..." if len(templates) > MAXIMUM_NAMED_FILES else ""))
    notes.extend("{0}{1}: {3} (line {2})".format(NOT_CHECKED_NOTE_START, path, *unread[path]) for path in sorted(unread)
                 if path in changed_paths and path not in templates)
    others = sorted(path for path in unread if path not in changed_paths)
    if others:
        notes.append("{}{} files this branch does not change cannot be read, what they say is not known to the file rules: "
                     "{}{}".format(NOT_CHECKED_NOTE_START, len(others), ", ".join(others[:MAXIMUM_NAMED_FILES]),
                                   ", ..." if len(others) > MAXIMUM_NAMED_FILES else ""))
    notes.extend("{}the file rule {} stopped, its findings are missing: {}".format(TOOL_ERROR_NOTE_START, name, error)
                 for name, error in result.failed)


def check_project_files(changed_lines_by_file, base_commit, findings, notes, blocking_only):
    """The findings of the file rules that belong to the branch; blocking_only: the hook after an edit of one file."""
    if blocking_only and not has_blocking_file_rule():
        return
    try:
        found = findings_of_branch(os.getcwd(), changed_lines_by_file, base_commit, blocking_only, notes)
    except Exception as error:   # no memory, a file that vanished: the other checks still count, and the reader knows
        notes.append("{}the file rules did not run ({}: {}), Dockerfiles, compose, CI, manifests and scripts are not compared"
                     .format(TOOL_ERROR_NOTE_START, type(error).__name__, error))
        return
    for finding in sorted(found, key=lambda item: item.key()):
        if not is_skipped_path(finding.path):
            sub_rule = finding.sub_rule
            findings.add(level_of(finding.code, sub_rule), finding.path, finding.line, finding.code, finding.message + ".",
                         finding.fix, sub_rule=sub_rule)
