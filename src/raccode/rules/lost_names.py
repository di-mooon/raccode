"""UNKNOWN_MEMBER/lost-in-this-branch: the branch takes a field away from a class, and a file it did not touch still names the field as a text.

    fields = ["id", "is_active"]     # serializers.py, unchanged; is_active went away from the model

The other checks of names look at changed lines only, so the side that was forgotten is never read by them."""
import os
import re

from raccode.core import CHECK, MIGRATION_FILE_PATTERN, is_silent_rule, is_skipped_path, is_test_file, is_whole_project, read_base_version, run_git, sub_rule_of
from raccode.names.api import NameChecks
from raccode.shared import project_model
from raccode.syntax import ast, parse_python

# what breaks when the field is gone: the options Django, its forms, filters and serializers look up in the class
READS_FIELDS = ("query-name", "view-option", "admin-option", "filter-field", "serializer-field", "form-option", "form-key")
MOST_LOST = 60    # a branch that rewrites the models: its other side is read by its tests
MOST_READ_FILES = 60
MOST_TOLD = 5


def check_lost_names(changed_lines_by_file, base_commit, findings):
    if is_silent_rule("UNKNOWN_MEMBER/lost-in-this-branch") or not base_commit or is_whole_project(base_commit):
        return
    lost = lost_members(base_commit)
    if not lost or len(lost) > MOST_LOST:
        return
    model = project_model()
    if not model.django.used:
        return
    checks, places = NameChecks(model, only=READS_FIELDS), {}
    for file in files_that_name(model, lost):
        for hit in checks.find(file):
            name = getattr(hit.answer, "part", None) or hit.name
            if name in lost and hit.sub_rule in READS_FIELDS:
                loser = next((place for place in lost[name] if is_class_of(model, hit.answer.owner, *place, file)), None)
                if loser is not None:
                    places.setdefault((name, *loser), []).append((file, hit.line))
    for (name, owner, path), found in sorted(places.items()):
        others = [place for place in found if place[1] not in changed_lines_by_file.get(place[0], ())]
        if others:   # a changed line is told by the check of its own kind
            findings.add(CHECK, *others[0], "UNKNOWN_MEMBER", "`{}` is named here, and this branch took it away from {} ({}){}".format(
                name, owner, path, "; so do " + told(others[1:]) if others[1:] else ""), "take the name out here too, or keep the field", sub_rule=sub_rule_of("UNKNOWN_MEMBER", "lost-in-this-branch"))


def told(places):
    rest = len(places) - MOST_TOLD
    return ", ".join("{}:{}".format(*place) for place in places[:MOST_TOLD]) + (" and {} more".format(rest) if rest > 0 else "")


def is_class_of(model, asked, owner, path, file):
    """The class that was asked for the name is the one that lost it, or a child of it. Of several classes of this name the file means the one nearest to it."""
    loser = model.class_by_name(path, owner)
    if loser is None:
        return False
    named = [place for place in model.files_with(asked) if model.class_by_name(place, asked) is not None]
    if not named:
        return False
    nearest = max(named, key=lambda place: len(os.path.commonprefix([place.split("/"), file.split("/")])))
    return loser in model.class_by_name(nearest, asked).mro


def files_that_name(model, lost):
    names = "|".join(map(re.escape, sorted(lost)))
    written = re.compile(r"""["'](?:-|\w+__)?(?:{0})(?:__\w+)?["']|\b(?:\w+__)?(?:{0})(?:__\w+)?\s*=""".format(names))   # invoice__state__in is one word: no index of words finds it
    found = []
    for file in model.files:
        if not is_test_file(file) and not is_skipped_path(file) and any(name in model.source(file) for name in lost) and written.search(model.source(file)):
            found.append(file)
    return sorted(found)[:MOST_READ_FILES]


def python_files_of_branch(base_commit):
    """Also those with nothing but deleted lines: they have no changed line, and the lists of the review leave them out."""
    return (run_git(["diff", "--name-only", "--no-renames", "--diff-filter=AMD", "-z", base_commit, "--", "*.py"]) or "").split("\0")


def lost_members(base_commit):
    """{name: [(class, file)]} of the members the classes of the branch have no more; a name another changed class has got is one that moved."""
    before, now = {}, set()
    for path in python_files_of_branch(base_commit):
        if path.endswith(".py") and not MIGRATION_FILE_PATTERN.search(path) and not is_test_file(path) and not is_skipped_path(path):
            old = read_base_version(base_commit, path)
            for owner, name in members_of(old):
                before.setdefault(name, []).append((owner, path))
            now.update(name for _, name in members_of(project_model().source(path)))
    return {name: places for name, places in before.items() if name not in now and not name.startswith("_") and len(name) > 2}


def members_of(text):
    tree = parse_python(text) if text else None
    for node in ast.walk(tree) if tree is not None else ():
        if isinstance(node, ast.ClassDef) and node.name != "Meta":
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    yield node.name, item.name
                for target in item.targets if isinstance(item, ast.Assign) else [item.target] if isinstance(item, ast.AnnAssign) else ():
                    if isinstance(target, ast.Name):
                        yield node.name, target.id
