"""Folders of old code and of samples: what nobody uses there and what stands there a second time is one question for the folder."""
import collections
import re

from raccode.core import CHECK, Finding, finding_rule_id
from raccode.rules.unused import NEW_NAME_PATTERN

# The name is the whole name of a folder. "backup" is no such name: it is as often the part that makes the backups
OLD_NAMES = {"archive", "archived", "archives", "attic", "deprecated", "graveyard", "legacy", "obsolete", "old", "retired", "trash", "unused"}
SAMPLE_NAMES = {"course", "courses", "demo", "demos", "example", "examples", "exercise", "exercises", "lesson", "lessons", "sample", "samples",
                "tutorial", "tutorials", "教程", "示例", "项目示例"}
NOBODY_USES = {"UNUSED_NEW_CODE/" + kind for kind in ("unused-function", "unused-function-hint", "unused-class-hint", "unused-method-hint")}
SEVERAL_PATTERN = re.compile(r"(\d+ \w+(?: and \d+ \w+)?) of this file (?:repeat|are similar to) (\S+):")   # one finding for two files
PLACE_PATTERN = re.compile(r"([^\s()=,]+\.\w+:\d+)\b")   # of a path with a space in it: the end
STANDS_TWICE = {"DUPLICATE_FUNCTION/" + kind for kind in ("likely-copy", "possible-copy", "script-copy")}


def named_folder(path, names):
    """The path down to the first folder with such a name; .deprecated and _old are such names too."""
    parts = path.split("/")[:-1]
    for number, part in enumerate(parts, 1):
        if part.strip("._-").lower() in names:
            return "/".join(parts[:number])
    return ""


def old_folder_of(finding):
    """(folder, "old" or "sample") the finding belongs to; of a copy one side in a folder of old code is enough."""
    rule = finding_rule_id(finding)
    if finding[0] != CHECK or rule not in NOBODY_USES | STANDS_TWICE or rule in STANDS_TWICE and has_third_place(finding):
        return None
    paths = [finding[1]] + [side[0] for side in sides_of_copy(finding)] if rule in STANDS_TWICE else [finding[1]]
    old = next(filter(None, (named_folder(path, OLD_NAMES) for path in paths)), "")
    if old:
        return old, "old"
    sample = named_folder(finding[1], SAMPLE_NAMES) if rule in NOBODY_USES else ""
    return (sample, "sample") if sample else None


def has_third_place(finding):
    """2 more copies: ..., Alike too, but not the same: ...: no question of the folder alone, and the line of the folder has only two sides."""
    known = ["{}:{}".format(*finding[1:3])] + ["{}:{}".format(*side[:2]) for side in sides_of_copy(finding)]
    return any(not any(name.endswith(place) for name in known) for place in PLACE_PATTERN.findall(finding[4]))


def sides_of_copy(finding):
    return finding.copied[3] if finding.copied and len(finding.copied) > 4 else ()


def shown_place(finding):
    here = "{}:{}".format(finding[1], finding[2])
    if finding_rule_id(finding) in NOBODY_USES:
        name = NEW_NAME_PATTERN.match(finding[4])
        return "{} ({})".format(name[1], here) if name else here
    several = SEVERAL_PATTERN.match(finding[4])
    if several:
        return "{} ({}) = {}".format(several[1], here, several[2])
    sides = sides_of_copy(finding)
    if len(sides) < 2:
        return here
    return "{} ({}) = {} ({}:{})".format(sides[0][2], here, sides[1][2], *sides[1][:2])


def take_old_folders(findings, command):
    """Takes the places of a folder with two or more out of the list; returns [the line of each folder], with every place in it. The caller
    adds them when the other lines are joined and cut: a line for a whole folder is neither joined nor cut. command: how to list them one by one."""
    groups = collections.defaultdict(list)
    for finding in findings.findings:
        folder = old_folder_of(finding)
        if folder:
            groups[folder].append(finding)
    groups = {folder: places for folder, places in groups.items() if len(places) > 1}
    taken = {id(finding) for places in groups.values() for finding in places}
    findings.findings = [finding for finding in findings.findings if id(finding) not in taken]
    return [line_of_folder(folder, kind, sorted(places, key=lambda finding: (finding[1], finding[2])), command) for (folder, kind), places in groups.items()]


def line_of_folder(folder, kind, places, command):
    unused = [finding for finding in places if finding_rule_id(finding) in NOBODY_USES]
    copies = [finding for finding in places if finding_rule_id(finding) in STANDS_TWICE]
    said = ["{}: {}".format(text, ", ".join(map(shown_place, some))) for text, some in (("nobody uses", unused), ("equal or nearly equal code", copies)) if some]
    first = (unused or copies)[0]
    message = "{} places in {}/, a folder of {}; {}.".format(len(places), folder, "old code" if kind == "old" else "samples", "; ".join(said))
    hint = "ask once for the folder: delete it when nobody needs it, else leave these places" if kind == "old" else \
        "ask once for the folder: a sample may stand without a caller, delete what no text shows"
    return Finding((*first[:4], message, "{}; each with its reason: {}".format(hint, command)), first.sub_rule)
