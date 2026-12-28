"""Search of copies: functions, methods and classes that do the same work.

    raccode clones <project> [--changed <base>] [--tests] [--json] [--candidates]

A copy is seldom literal: names are changed, a line is added, a loop is written another way. Each function becomes a
statement tree (clones/python.py) and a value graph (clones/graph.py). Functions that share many rare features are
candidates; the common template (clones/match.py) says how much of them one shared function would hold and in how many
places they differ. That is also the text of the finding.
"""
import argparse
import ast
import collections
import functools
import json
import math
import os
import re
import shlex
import subprocess
import sys

from raccode.clones.after_joining import add_steps
from raccode.clones.blocks import region_of_statements, value_of
from raccode.clones.index import Index, candidate_pairs, compare, entry_of
from raccode.clones.match import Match, different_places, forget, is_same_code, most_coverage, most_shared, new_places, nodes_of
from raccode.clones.meaning import add_module_places, add_places_to, node_of
from raccode.clones.unused import MOST_COPIES, expect_files, line_of_unused, surely_unused, advice_for_methods, advice_for_unused, is_never_loaded, unused_class, unused_copy, unused_file, unused_method
from raccode.clones.proven import NOBODY, NOBODY_CALLS, TWO_KINDS, doubt, is_against_the_imports, is_bare_frame, is_hardly_worth_joining, is_left_apart, is_small_likeness, shared_module
from raccode.clones.at_import import advice_for_program
from raccode.clones.overrides import split_overrides
from raccode.clones.python import classes_of, units_of, wide_steps
from raccode.clones.repeats import repeat_findings
from raccode.clones.risks import add_risks
from raccode.clones.script import missing_packages
from raccode.clones.script_proven import script_doubt
from raccode.clones.script_code import ScriptCode
from raccode.clones.script_worth import script_weight
from raccode.clones import worth
from raccode.clones.worth import USUAL_WEIGHT, equal_decisions, is_same_rule, strength_of, weight_of
from raccode.clones.intent import (
    are_opposite_names, differs_for_opposites, only_declares, undoes_the_other,
)
from raccode.clones.literal import (
    equal_texts, has_equal_run, have_same_body, hull_of, is_long_enough, is_same_text, is_sure_when_copied,
    literal_pieces, overlap, texts_in, texts_of,
)
from raccode.clones.report import (
    CORE, ONE_IS_ASYNC, OTHER_TEXT, SHOWN_COPIES, Hierarchy, advice, are_deployed_apart, bases_note, call_of_base, can_be_called, decorators_note, frame_note, gives_a_subclass,
    is_deliberate_copy, is_private, is_short_idiom, is_sure_copy_kept_apart, line_of, lines_of_body, part_advice, part_note, place_of, shown_changes, shown_lines,
    shown_places,
)
from raccode.clones.short import are_registered_apart, is_little, is_written_by_a_program, short_pairs, stands_alone
from raccode.clones.tree import label_id, tree_numbers
from raccode.diffs import hunks
from raccode.runtime import NOT_CHECKED_EXIT_CODE, checks_command
from raccode.output import ATTENTION, report_place, report_to
from raccode.source import parse_source

GENERATED_LISTS = ("**/.openapi-generator/FILES", ".openapi-generator/FILES")   # names of all files the program wrote
SHOWN_FAILURES = 3   # so many files that cannot be read a review names
NEAR_EQUALS = 8   # equal functions: each is compared with so many before it
QUICK_FILES = 20   # so many files are read anew in the check after an edit (about a second)
# Steps of one comparison: nodes of one function times nodes of the other. Files of thousands of nearly equal functions, as
# a generator writes them, would take hours; what is left out is told in a note.
PLACE_BUDGET = 1_000_000   # for one more place of lines that are told already
FILES_BUDGET = 60_000_000   # for the functions of two files
RUN_BUDGET = 1_500_000_000   # for all
CLASSES_BUDGET = 500_000_000   # for every method of a class with every one of another (some seconds): above it those of one name are compared first
MAXIMUM_FRESH_FUNCTIONS = 300   # so many functions that came with the base are compared with the project in a review

# The values are chosen by labelled pairs of functions. Sizes are nodes of the statement tree.
THRESHOLDS = {
    "candidate_score": 0.20,   # a pair is compared from this part of the weight of its features ...
    "candidate_bare_score": 0.35,   # ... or from this part without names and values
    "candidate_part": 0.60,   # ... or when this part of one function is in the other
    "candidate_rare": 13,   # ... or from so many features only a few functions have: a piece of a long function
    "chance_nodes": 100_000,   # ... with one rare expression among them for so many pairs of nodes ...
    "candidate_deep": 8,   # ... and never more than this
    "minimum_nodes": 10,   # a shorter function has nothing to share
    "saved": 30,   # nodes one shared function saves: nodes in common less 3 for each place that differs
    "saved_near": 24,   # from here when at most so many places differ. Below it a copy can be an idiom, or be bound to
    "near_holes": 1,   # what its module defines for itself
    "saved_short": 20,   # from here when the whole of a short function is copied: at most so many places differ in this
    "short_holes": 4,   # share of both. A part of a function that saves so little is a duplicate no more often than not
    "short_share": 0.8,
    "saved_exact": 12,   # a function without any difference is a copy from here, when it is no idiom of a framework
    "whole_share": 0.75,   # both functions are one from this share of each, below it a part of them is copied
    "class_share": 0.6,   # two classes are one from this share of each, below it methods of them are copied
    "helper_share": 0.8,   # an existing function with this share in the lines can be called for them
    "override_nodes": 12,
    "override_share": 0.95,   # this share of the overridden method is repeated: what differs is told with it
    "module_copies": 3,   # so many findings between two files are one finding for the module
    "moved_coverage": 0.8,   # a function the branch moved: this much of the one that is gone
    "left_coverage": 0.7,   # a copy that did not get the change: the two functions were one from this part of both ...
    "left_override": 0.5,   # ... or from this one, when one method overrides the other
    "changed_coverage": 0.5,   # a changed function is still the same one: this much of its old version
    "twin_score": 0.5,   # methods of the same name in two classes that may be copies
}
EQUAL_SHARE = 0.95   # of the nodes: without a difference that says anything
SEPARATE_NOTE = " The two are deployed apart: there is no module both can import."
SEPARATE_FIX = "change both together, or make a shared package"


LEVELS = SURE, WHOLE, LIKELY = 2, 1, 0
# the sub-rules of what is not sure, each with its own switch
STATEMENTS_OF_A_PLACE = 3   # a part with more places that differ is told by its longest equal piece only
PLACES_OF_MARKUP = 12   # nobody gives a component more props than that to join two of them
STATEMENTS_TO_SCATTER = 6   # so many statements in common are scattered when they stand by one or two ...
STATEMENTS_TO_JOIN = 60   # of so many a connected part is searched
STATEMENTS_OF_A_BLOCK = 4   # ... and nowhere so many in a row
LEVEL_RULES = {WHOLE: "DUPLICATE_FUNCTION/whole-copy", LIKELY: "DUPLICATE_FUNCTION/likely-copy"}
SCRIPT_RULES = {SURE: "DUPLICATE_FUNCTION/proven-script-copy", WHOLE: "DUPLICATE_FUNCTION/script-copy",
                LIKELY: "DUPLICATE_FUNCTION/likely-script-copy"}
MOST_LIKELY = 20   # likely copies in a report on the whole project; a report on a branch has all
MOST_DOUBTED_PARTS = 40   # of equal lines with something left to decide: a longer list nobody reads, the shorter ones are counted
PLACES_OF_SIMILAR_CODE = 8   # that differ, in a likely copy
DOUBTED_RULE = "DUPLICATE_FUNCTION/possible-copy"   # the text is the same; whether to join it is for the reader (clones/proven.py)
FEW_EQUAL = "few decisions and statements are equal"
PLACE_OF_A_COPY_PATTERN = re.compile(r"\(([^()\s]+):\d+\)")   # name (shop/orders.py:12), as name_and_place() writes it
DOUBT_NOTE = " Decide whether to join them: {}."
SHORT_RULE = "DUPLICATE_FUNCTION/short-copy"   # a small function that is a whole copy (clones/short.py)
SHORT_HINT = "DUPLICATE_FUNCTION/short-copy-hint"   # the same with little work in it
OWN_LEVEL = ("override", "override-hint", "separate-packages", "short-copy", "short-copy-hint", "test-copy")   # sub-rules that are on or off at every level


class Finding:
    """One finding: a function, a part of it or a class, and what it repeats."""

    def __init__(self, pair, sub_rule, message, fix, copies=(), code="DUPLICATE_FUNCTION", lines=None, more=None):
        """more: names and places of all other copies; the message ends with them, None when it names them itself."""
        self.pair, self.sub_rule, self.fix, self.copies, self.further = pair, sub_rule, fix, list(copies), []
        self.start, self.note, self.more, self.message = message, "", more, message
        if more is not None:
            self.tell_all(more)
        self.group, self.code, self.level = 0, code, SURE
        self.doubt = ""   # of a sure copy: what the code alone does not prove
        self.weight = self.facts = None   # of a likely copy: above or below the limit of clones/worth.py, and what it was counted from
        self.strength = USUAL_WEIGHT   # of a likely copy: its place in the report, the strongest first
        self.unused_at = None   # (file, line) of the one side nobody uses: the rule of unused code tells it there
        self.is_silent = False   # it stands at a copy with a comment that turns it off
        self.names, self.has_more = (pair.own.name, pair.other.name), bool(copies)
        self.lines, self.other_lines = lines or ((pair.own.line, pair.own.end_line), (pair.other.line, pair.other.end_line))
        self.other_line = self.other_lines[0] if lines else line_of(pair.other)
        self.line = self.lines[0] if lines else line_of(pair.own)   # where it is told
        self.covered = [self.lines]   # the lines of this file it tells about
        self.members = [pair.own, pair.other, *copies]
        self.parts = [pair]   # the pairs of functions it is about: many for a class or a module
        self.saved = (pair.match.region or pair.match).saved * (1 + len(self.copies)) if pair.match else 0   # by all copies

    def tell_all(self, more):
        """The message with these other copies: the first of them and how many there are."""
        self.more, self.message = more, "{}{}.{}".format(self.start, more_copies(more), self.note)

    def add_note(self, note):
        """One more sentence at the end of the message."""
        self.note += note
        if self.more is None:
            self.message += note
        else:
            self.tell_all(self.more)

    def replace_note(self, old, new):
        self.note, self.message = self.note.replace(old, new), self.message.replace(old, new)

    def full_message(self):
        """The message with the name and the place of every copy."""
        return "{}{}.{}".format(self.start, more_copies(self.more, len(self.more)), self.note) if self.more else self.message

    def files(self):
        """The files of all sides, also of the copies the message only counts."""
        return tuple(sorted({entry.file for entry in self.members} | set(PLACE_OF_A_COPY_PATTERN.findall(" ".join(self.more or ())))))

    @property
    def is_sure(self):
        """Told by default, not only when the team asks for likely copies too."""
        return self.level > LIKELY

    @property
    def rule_id(self):
        """CODE/sub-rule of the report: a copy that is not sure is told under the name of its level, whatever is copied."""
        if not self.pair.own.file.endswith(".py"):
            return SCRIPT_RULES[LIKELY if self.level == LIKELY else WHOLE if self.doubt or self.level == WHOLE else SURE]
        if self.doubt:
            return DOUBTED_RULE
        if self.level in LEVEL_RULES and self.sub_rule not in OWN_LEVEL:
            return LEVEL_RULES[self.level]
        return "{}/{}".format(self.code, self.sub_rule)

    def record(self):
        own, other, match = self.pair.own, self.pair.other, self.pair.match
        region = match.region or match
        return {"file": own.file, "line": self.line, "end_line": self.lines[1], "name": own.name,
                "other_file": other.file, "other_line": self.other_line, "other_end_line": self.other_lines[1],
                "other_name": other.name, "code": self.rule_id.split("/")[0], "sub_rule": self.rule_id.split("/")[1], "kind": self.sub_rule, "message": self.message,
                "fix": self.fix, "score": round(self.pair.score, 3), "bare_score": round(self.pair.bare_score, 3),
                "coverage": round(match.coverage, 3), "holes": len(region.holes), "saved": region.saved,
                "weight": None if self.weight in (None, -math.inf) else round(self.weight, 3), "group_saved": self.saved, "group": self.group, "nodes": own.nodes, "other_nodes": other.nodes,
                "copies": [place_of(copy) for copy in self.copies]}

    def text(self, is_full=False):
        return "{}:{} [{}] {} Fix: {}. Rule: {}.".format(self.pair.own.file, self.line, self.rule_id.split("/")[0],
                                                        self.full_message() if is_full else self.message, self.fix, self.rule_id)


def is_one_inside_other(own, other):
    return own.file == other.file and own.line <= other.end_line and other.line <= own.end_line


def is_worth_sharing(region):
    """Is a shared function for these statements shorter and clearer than the copies?"""
    if region is None:
        return False
    if region.saved >= THRESHOLDS["saved"]:
        return True
    holes, share = len(region.holes), min(region.own_share, region.other_share)
    return region.saved >= THRESHOLDS["saved_near"] and holes <= THRESHOLDS["near_holes"] \
        or region.saved >= THRESHOLDS["saved_short"] and holes <= THRESHOLDS["short_holes"] and share >= THRESHOLDS["short_share"] \
        or region.saved >= THRESHOLDS["saved_exact"] and not holes and share >= EQUAL_SHARE


def is_scattered(match, region):
    """The statements in common stand one here and one there, or in another order: fields two constructors both fill. No one
    call can take their place, however many they are. Two whole functions that are one but for the order stay a copy."""
    same = match.pairs_in(region.own_lines, region.other_lines)
    if len(same) < STATEMENTS_TO_SCATTER or is_whole_copy(region):
        return False
    runs = [1]
    for one, following in zip(same, same[1:]):
        if match.is_next(one, following):
            runs[-1] += 1
        else:
            runs.append(1)
    return max(runs) < STATEMENTS_OF_A_BLOCK and len(same) < 2 * len(runs)


def connected_part(pair):
    """The best piece of a pair whose statements in common are scattered: a Region that can be told alone, or None."""
    match = pair.match
    same = [one for one in match.pairs_in(match.region.own_lines, match.region.other_lines)][:STATEMENTS_TO_JOIN]
    pieces, told = {}, match.region
    for first in range(len(same)):
        for last in range(first + 1, len(same)):
            if same[last].other_index < same[last - 1].other_index:
                break
            lines = match.hull(same[first:last + 1], True)
            pieces[tuple(lines)] = match.region_of_lines(*lines)
    for piece in sorted((piece for piece in pieces.values() if is_clear(match, piece)), key=value_of, reverse=True):
        match.region = piece
        part = region_of_statements(pair)
        if part is not None and is_clear(match, part):
            match.region = told
            return part
    match.region = told
    return None


def is_clear(match, region):
    return is_worth_sharing(region) and not differs_much(region) and not is_scattered(match, region)


def has_helper_inside(pair):
    """All of a short existing function stands in the other one, and it can be called there."""
    region = pair.match.region
    return region is not None and region.saved >= THRESHOLDS["saved_exact"] and not region.holes \
        and region.other_share >= EQUAL_SHARE and can_be_called(pair.own, pair.other)


def is_reported(pair, are_tests=False, is_alone=True):
    """The decision about a pair of functions. is_alone False: about two methods of two classes that may be copies as a
    whole, where a constructor, a hook or a method that calls its own class is copied with the rest."""
    region = pair.match.region
    is_worth = is_worth_sharing(region) and not (is_alone and is_scattered(pair.match, region))
    return (is_worth or has_helper_inside(pair)) and not is_deliberate_copy(
        pair.own, pair.other, region, are_tests, region.saved < THRESHOLDS["saved_near"], is_alone and is_whole_copy(region)) and not (
        region.saved < THRESHOLDS["saved_near"]
        and is_short_idiom(*(pair.own, pair.other) if is_worth else (pair.other, pair.own)))


def shares_the_frame_only(pair):
    """Nothing to join, although much is the same. Not a question of is_reported: a branch that repairs one of the two still
    hears of the other one."""
    region = pair.match.region
    told = pair.match.whole if is_whole_copy(region) else region   # the places that differ in the lines it tells
    return undoes_the_other(pair.own, pair.other, told) or only_declares(pair.own, pair.other, region)


def class_of(entry):
    return entry.file, entry.owner


def are_of_two_classes(pair):
    own, other = pair.own, pair.other
    return own.kind == other.kind == "method" and (own.file, own.owner) != (other.file, other.owner)


def level_of(pair):
    """SURE: the same statements in a row, by the strict measure of clones/literal.py. WHOLE: two short functions with the
    same text that save enough. LIKELY: the same by the normal form, or with places that differ."""
    own, other, match = pair.own, pair.other, pair.match
    pieces, are_whole = literal_pieces(own, other)
    is_too_much, told = differs_much, match.region
    if not own.file.endswith(".py"):
        is_too_much = has_many_places
        if told is not None and has_many_places(told):
            match.region = are_whole = None   # long markup: told by the longest piece that is equal
    region = sure_region(match, pieces, are_whole, is_too_much)
    if region is not None:
        if region is not match.region and own.file.endswith(".py"):
            add_places_to(pair, region)
        match.region = region
        return SURE
    match.region = told
    is_whole = match.region is not None and match.region.saved >= THRESHOLDS["saved_near"] \
        and (is_same_text(own, other) or is_same_text(other, own))
    return WHOLE if is_whole else LIKELY


def wide_key(marks):
    return next((mark for mark in marks if mark.startswith("=")), "")


def rewritten_pairs(index, probes, sure):
    """Two whole functions without one difference, written in other ways (a loop and a comprehension): told at the level a
    copy of one of them by its text would have. sure: pairs that are told by their text already."""
    same = collections.defaultdict(list)
    for entry in index.entries:
        if entry.kind != "class" and wide_key(entry.marks):
            same[wide_key(entry.marks)].append(entry)
    found = {}
    for own in probes:
        for other in same.get(wide_key(own.marks), ()) if own.kind != "class" else ():
            place = frozenset((id(own), id(other)))
            if own is other or place in sure or place in found or is_one_inside_other(own, other) or have_same_body(own, other) \
                    or max(own.nodes, other.nodes) < THRESHOLDS["saved_near"] or not is_affordable(index, compare(index, own, other)):
                continue
            pair = rewritten_pair(index, own, other)
            region = pair.match.region if pair is not None else None
            if region is not None and not region.holes and min(region.own_share, region.other_share) >= 1 \
                    and is_reported(pair) and not shares_the_frame_only(pair):
                found[place] = pair
    for pair in found.values():
        pair.match.let_go()
    return list(found.values())


def rewritten_pair(index, own, other):
    nodes = [CORE.function_node_at(CORE.parsed_repository_file(entry.file), entry.line, entry.name) for entry in (own, other)]
    if None in nodes:
        return None   # a file in another encoding: the index has read its bytes, its text does not parse
    pair = compare(index, own, other)
    pair.match = Match(*map(wide_steps, nodes))
    if pair.match.region is not None:
        pair.match.region = pair.match.whole
        add_module_places(pair)
    pair.level = SURE if is_sure_when_copied(own) or is_sure_when_copied(other) else WHOLE
    pair.is_rewritten = True
    return pair


def sure_region(match, pieces, are_whole, is_too_much):
    """The lines a sure finding tells: the ones that make it sure must be among them. The best run of the normal form can
    stand elsewhere in the function, or be None: then the longest piece. None: no piece, or only short ones with too much
    of other work between them. is_too_much(region): too many places differ in it."""
    region = match.region
    if not pieces:
        return None
    if region is not None and is_whole_copy(region) and (are_whole or not is_too_much(region)):
        return region
    regions = []
    if region is not None:
        told = region.own_lines, region.other_lines
        near = [piece for piece in pieces if overlap(told, piece)]
        if near and not region.holes and is_long_enough(told):   # equal too, only shifted by a statement that is repeated
            return region
        wider = {hull_of([told, piece]) for piece in near}
        regions = [region if lines == told else match.region_of_lines(*lines) for lines in sorted(wider)]
    regions.extend(match.region_of_lines(*piece, are_equal=True) for piece in pieces)
    fallback = min(regions, key=lambda region: len(region.holes)) if are_whole else None
    return next((region for region in regions if not is_too_much(region)), fallback)


def differs_much(region):
    """Nobody gives a function a parameter for each of 20 places."""
    return len(region.holes) * STATEMENTS_OF_A_PLACE > region.statements


def has_many_places(region):
    return differs_much(region) or len(region.holes) > PLACES_OF_MARKUP


def is_whole_copy(region):
    """The two are one function; else only a part of them is the same."""
    return min(region.own_share, region.other_share) >= THRESHOLDS["whole_share"]


def compared_pairs(index, probes, is_every=False):
    """Candidate pairs of functions with their template: every one, or those that can be reported. A shared function
    saves less than the nodes of the shorter side, so below the limit for similar ones only equal ones are left."""
    minimum = THRESHOLDS["minimum_nodes" if is_every else "saved_exact"]
    probes = [entry for entry in probes if entry.nodes >= minimum and entry.kind != "class"]
    probe_ids = {id(entry) for entry in probes}
    for pair in candidate_pairs(index, probes, THRESHOLDS, minimum):
        size = min(pair.own.nodes, pair.other.nodes)
        if pair.other.kind != "class" and size >= minimum and not is_one_inside_other(pair.own, pair.other) \
                and (is_every or size >= THRESHOLDS["saved_near"]
                     or max(pair.own_part, pair.other_part) >= THRESHOLDS["candidate_part"]):
            if id(pair.other) in probe_ids and pair.own_part >= THRESHOLDS["candidate_part"] > pair.other_part:
                pair = compare(index, pair.other, pair.own)   # told at the one that has all the work of the other
            if is_affordable(index, pair) and (is_every or could_be_told(index, pair)):
                yield with_template(index, pair, is_every=is_every)


def equal_pairs(index):
    """Functions with the same statements, with their template: each with the last ones before it, for a group may have hundreds."""
    groups = collections.defaultdict(list)
    for entry in index.entries:
        if entry.nodes >= THRESHOLDS["saved_exact"] and entry.kind != "class":
            groups[entry.key].append(entry)
    for group in groups.values():
        for number, own in enumerate(group):
            for other in group[max(0, number - NEAR_EQUALS):number]:
                pair = None if is_one_inside_other(own, other) else compare(index, own, other)
                if pair is not None and is_affordable(index, pair):
                    yield with_template(index, pair)


def is_affordable(index, pair):
    """Counts the steps of a comparison and the ones left out; index.spent: two files -> steps, None -> steps of the run."""
    steps, files = pair.own.nodes * pair.other.nodes, tuple(sorted((pair.own.file, pair.other.file)))
    if index.spent[files] + steps > FILES_BUDGET or index.spent[None] + steps > RUN_BUDGET:
        index.uncompared[files] += 1
        return False
    index.spent[files] += steps
    index.spent[None] += steps
    return True


def could_be_told(index, pair):
    """can_be_told, asked of the labels of the nodes before the two are aligned."""
    steps, other_steps = index.steps(pair.own), index.steps(pair.other)
    own, other = most_shared(steps, other_steps)
    most, own_share, other_share = min(own, other), own / nodes_of(steps), other / nodes_of(other_steps)
    return most >= THRESHOLDS["saved_near"] \
        or most >= THRESHOLDS["saved_short"] and min(own_share, other_share) >= THRESHOLDS["short_share"] \
        or most >= THRESHOLDS["saved_exact"] and other_share >= EQUAL_SHARE \
        or have_same_body(pair.own, pair.other) or has_equal_run(pair.own, pair.other)


def can_be_told(pair):
    """False: neither is_reported nor level_of can make a finding of the pair, whatever more is held against it. The names
    of the modules only add places that differ, and to look at them takes longer than the comparison."""
    region = pair.match.region
    return is_worth_sharing(region) or region.saved >= THRESHOLDS["saved_exact"] and not region.holes \
        or have_same_body(pair.own, pair.other) or has_equal_run(pair.own, pair.other)


def with_template(index, pair, is_whole=False, is_every=True):
    """The pair with its common template. A name that stands for something else in each module is a place that differs.
    is_whole: the two are compared from the first line to the last, not by the best run of statements. is_every: also of
    a pair that nothing can make a finding of."""
    pair.match = Match(index.steps(pair.own), index.steps(pair.other))
    if is_whole and pair.match.region is not None:
        pair.match.region = pair.match.whole
    if pair.match.region is not None and pair.match.region.saved >= THRESHOLDS["saved_exact"]:   # else it is no copy anyway
        if not is_whole_copy(pair.match.region):
            pair.match.region = region_of_statements(pair)
        if is_every or pair.match.region is not None and can_be_told(pair):
            add_module_places(pair)
    return pair


def linked(items, members_of, is_same):
    """Connected components of pairs. members_of(item): (key, part) of both sides; two parts of one key are one place
    when is_same says so."""
    parents, parts = {}, collections.defaultdict(set)   # parts of a key: a function copied 3000 times has one, "whole"

    def root(place):
        while parents.setdefault(place, place) != place:
            parents[place] = place = parents[parents[place]]
        return place
    for item in items:
        members = members_of(item)
        for key, part in members:
            if part not in parts[key]:
                for known in parts[key]:
                    if is_same(part, known):
                        parents[root((key, part))] = root((key, known))
                parts[key].add(part)
        parents[root(members[0])] = root(members[1])
    groups = collections.defaultdict(list)
    for item in items:
        groups[root(members_of(item)[0])].append(item)
    return list(groups.values())


def groups_of(pairs):
    """Pairs of the same copy: the function is copied whole, or about the same lines of it are."""
    def members_of(pair):
        region = pair.match.region
        if is_whole_copy(region):
            return [(id(pair.own), "whole"), (id(pair.other), "whole")]
        return [(id(pair.own), region.own_lines), (id(pair.other), region.other_lines)]

    def is_same(lines, known):
        if "whole" in (lines, known):
            return lines == known
        common = min(lines[1], known[1]) - max(lines[0], known[0]) + 1
        return 2 * common > max(lines[1] - lines[0], known[1] - known[0]) + 1
    return linked(pairs, members_of, is_same)


def changed_files(base, endings):
    """({file changed since the base commit, both names of a renamed one: git's number of its old content, "" for a new one};
    new name -> old name)"""
    parts = CORE.read_git(["diff", "--no-color", "--no-ext-diff", "--raw", "--no-abbrev", "--find-renames", "-z", base]).split("\0")
    files, old_paths = {}, {}
    while len(parts) > 1:
        (_old_mode, _mode, content, _now, status), path = parts.pop(0).split(" "), parts.pop(0)
        files[path] = content if content.strip("0") else ""
        if status[:1] == "R":
            old_paths[parts[0]] = path
            files[parts.pop(0)] = ""
    return {path: content for path, content in files.items() if path.endswith(endings)}, old_paths


# a function the branch took away: units_at_base(file)[name, False][place]; its size, its normal form
Gone = collections.namedtuple("Gone", "file name place nodes steps")


def least_moved(name, other_name):
    """A changed or moved function is still the same one from this part of both."""
    return THRESHOLDS["changed_coverage" if name == other_name else "moved_coverage"]


def is_near_in_size(nodes, other_nodes, least):
    return 2 * min(nodes, other_nodes) >= least * (nodes + other_nodes)


class Before:
    """The base version of the changed files: was a pair a copy before the branch already? A file is read when a function
    of it is asked for."""

    def __init__(self, index, base):
        self.index, self.base = index, base
        self.changed_files, self.old_paths = changed_files(base, index.language.endings)
        self.changed_files.update((path, "") for path in untracked_files() if path in index.entries_by_file)   # a new file, before git add too
        self.known, self.trees = {}, {}   # id of the entry -> its unit at the base; changed file -> its tree at the base
        self.units = {}   # changed file -> {(function name, is it a class): units of the base version}
        self.times = collections.Counter()   # deleted file -> how many deleted files had its content

    def units_at_base(self, path):
        if path not in self.units:
            self.units[path] = self.units_in(CORE.read_base_version(self.base, path) or "", path)
        return self.units[path]

    def units_in(self, text, path):
        units = collections.defaultdict(list)
        for unit in self.index.language.read_text(text, path)[0]:
            units[unit.name, unit.kind == "class"].append(unit)
        return units

    def same_name(self, entry):
        return self.units_at_base(self.old_paths.get(entry.file, entry.file)).get((entry.name, entry.kind == "class"), ())

    @functools.cached_property
    def gone(self):
        """The functions the branch took away, renamed or moved, those that may be an earlier version of one it wrote. A deleted folder
        has thousands: no more is kept of them than the comparison reads."""
        entries_of = self.index.entries_by_file
        asked = collections.defaultdict(set)   # name -> sizes of the functions without an old version
        for path in self.changed_files:
            for entry in entries_of.get(path, ()):
                if entry.kind != "class" and not self.same_name(entry):
                    asked[entry.name].add(entry.nodes)
        sizes = set().union(*asked.values())

        @functools.lru_cache(maxsize=None)
        def is_near_any(nodes):
            return any(is_near_in_size(nodes, size, THRESHOLDS["moved_coverage"]) for size in sizes)
        found = []
        for path, units_of_file in self.changed_units():
            current = {entry.name for entry in entries_of.get(path, ())}
            for (name, is_class), units in units_of_file.items():
                for place, unit in enumerate(units if not is_class and name not in current else ()):
                    nodes = tree_numbers(unit.steps)[0]
                    if is_near_any(nodes) or any(is_near_in_size(nodes, size, THRESHOLDS["changed_coverage"]) for size in asked.get(name, ())):
                        found.append(Gone(path, name, place, nodes, unit.steps))
        return found

    def changed_units(self):
        """(changed file, its units at the base). Of deleted files with the same content only the first: what is equal to a function
        of it is found there."""
        deleted, first = {}, {}
        for path, content in self.changed_files.items():
            if content and "\ufffd" not in path and not self.index.entries_by_file.get(path):   # git is not asked for a name that is no UTF-8
                same = first.setdefault((content, path.rpartition(".")[2]), path)
                self.times[same] += 1
                deleted[same] = content
        texts = CORE.texts_of_contents(list(deleted.values()))
        for path, content in self.changed_files.items():
            if path in deleted:
                yield path, self.units_in(next(texts), path)
            elif content and self.index.entries_by_file.get(path):
                yield path, self.units_at_base(path)

    def unit(self, entry):
        """The function at the base; None when the branch wrote it."""
        if id(entry) not in self.known:
            self.known[id(entry)] = self.found_unit(entry)
        return self.known[id(entry)]

    def found_unit(self, entry):
        if entry.file not in self.changed_files:
            return self.index.unit(entry)
        steps, place = self.index.steps(entry), (entry.name, entry.kind == "class")
        same_name = self.same_name(entry)
        if same_name:   # a property and its setter have one name: the equal one, else the one in the same place
            now = [other for other in self.index.entries_by_file[entry.file] if (other.name, other.kind == "class") == place]
            return next((unit for unit in same_name if tree_numbers(unit.steps)[2] == entry.key),
                        same_name[min(now.index(entry), len(same_name) - 1)])
        for old in self.gone if entry.kind != "class" else ():   # moved or renamed: the function that is gone and has most of its statements
            least = least_moved(old.name, entry.name)
            if is_near_in_size(old.nodes, entry.nodes, least) and most_coverage(steps, old.steps) >= least and Match(steps, old.steps).coverage >= least:
                return self.units_at_base(old.file)[old.name, False][old.place]
        return None

    def was_copy(self, pair):
        """Not when the branch wrote the same new lines into both: that is work done twice by this branch."""
        own, other = self.unit(pair.own), self.unit(pair.other)
        if own is not None and own is other and self.times[own.file] < 2:
            return False   # there was one function, the branch made two of it
        if pair.is_rewritten and own is not None and other is not None:
            return wide_key(own.marks) == wide_key(other.marks) != ""
        if own is None or other is None or not is_worth_sharing(Match(own.steps, other.steps).region):
            return False
        return pair.level == LIKELY or equal_texts(self.texts_at_base(pair.own), self.texts_at_base(pair.other)) \
            >= equal_texts(*(texts_of(entry.file, entry.line, entry.name) for entry in (pair.own, pair.other)))

    def is_changed_twice(self, pair):
        """Two equal functions got the same change from this branch: a short copy that already costs work twice."""
        now = [texts_of(entry.file, entry.line, entry.name)[0] for entry in (pair.own, pair.other)]
        if now[0] == "" or now[0] != now[1] or self.unit(pair.own) is None or self.unit(pair.other) is None:
            return False          # the texts first: the version at the base is read for a few pairs only
        old = [self.texts_at_base(entry)[0] for entry in (pair.own, pair.other)]
        return "" != now[0] == now[1] != old[0] == old[1] != ""

    def function_node(self, entry):
        """The syntax tree of a Python function as it was; None when the branch wrote it."""
        unit = self.unit(entry)
        tree = self.tree_at_base(unit.file) if unit is not None else None
        return CORE.function_node_at(tree, unit.line, unit.name) if tree is not None else None

    def tree_at_base(self, path):
        if path not in self.trees:
            try:
                self.trees[path] = parse_source(CORE.read_base_version(self.base, path) or "")
            except (SyntaxError, ValueError, RecursionError):
                self.trees[path] = None
        return self.trees[path]

    def texts_at_base(self, entry):
        """clones/literal.py, texts_of: of the function as it was."""
        if entry.file not in self.changed_files:
            return texts_of(entry.file, entry.line, entry.name)
        unit = self.unit(entry)   # its file is the one of the base: the function may have moved
        if not unit.file.endswith(".py"):
            if unit.file not in self.trees:
                self.trees[unit.file] = ScriptCode(unit.file, (CORE.read_base_version(self.base, unit.file) or "").encode("utf-8"))
            return self.trees[unit.file].literal_texts(unit.line, unit.name)
        return texts_in(self.tree_at_base(unit.file), unit.line, unit.name)

    def is_untouched(self, entry):
        """It was there and does the same: another name of a variable or another layout is no change."""
        unit = self.unit(entry)
        return unit is not None and (tree_numbers(unit.steps)[2] == entry.key
                                     or is_same_code(unit.steps, self.index.steps(entry)))

    def old_version(self, entry):
        """The function as it was, at the place where it is now."""
        old = entry_of(self.unit(entry))
        old.tree, old.file, old.line, old.end_line = self.unit(entry).steps, entry.file, entry.line, entry.end_line
        return old


# ---- a copy that did not get the change ----
def left_behind_findings(index, hierarchy, before, probes):
    """The branch changed one copy of an old pair or group: the copies that stayed as they were. What was different
    before is no change; a place that gets like the copy is none either."""
    old_versions = {}   # id of the old version -> (old version, the function now)
    for entry in probes:
        if before.unit(entry) is not None and not before.is_untouched(entry):
            old = before.old_version(entry)
            old_versions[id(old)] = (old, entry)
    found = collections.defaultdict(list)   # id of the function now -> [(pair with the old version, places)]
    old_pairs = [pair for pair in compared_pairs(index, [old for old, _ in old_versions.values()])
                 if is_reported(pair, index.language.are_tests)]
    old_pairs += class_twins(index, [both for both in old_versions.values()], {(id(pair.own), id(pair.other)) for pair in old_pairs})
    for pair in without_nested(old_pairs):
        entry, steps = old_versions[id(pair.own)][1], index.steps(pair.other)
        least = THRESHOLDS["left_override" if hierarchy.is_override(entry, pair.other) else "left_coverage"]
        if pair.other is entry or pair.match.coverage < least or not before.is_untouched(pair.other) or calls_now(entry, pair):
            continue   # else: functions that share a block are changed for their own reasons
        change = Match(index.steps(entry), pair.own.tree)
        if change.coverage < THRESHOLDS["changed_coverage"]:
            continue
        places = new_places(change, Match(index.steps(entry), steps), pair.match)
        if places:
            found[id(entry)].append((pair, places))
    groups = collections.defaultdict(list)   # the same change in two copies, the third one left: one finding
    for copies in found.values():
        groups[frozenset(id(pair.other) for pair, _ in copies)].append(copies)
    return [left_behind_finding(group, old_versions) for group in groups.values()]


def left_behind_finding(group, old_versions):
    changed = [old_versions[id(copies[0][0].own)][1] for copies in group]
    pair, places = max(group[0], key=lambda copy: copy[0].match.region.saved)
    others = [other.other for other, _ in group[0] if other is not pair]
    copies = ["{} ({})".format(entry.name, place_of(entry)) for entry in [pair.other, *others]]   # all: each is to be looked at
    shown, sub_rule, note = compared_now(pair, changed[0]), "copy-not-changed", ""
    fix = "the same change is probably needed there: make it, or keep one function for all"
    if all(are_deployed_apart(changed[0].file, entry.file) for entry in [pair.other, *others]):
        sub_rule, note, fix = "separate-packages", SEPARATE_NOTE, SEPARATE_FIX
    message = "this branch changes {} ({}) but not {}: {}.{}".format(
        " and ".join(entry.name for entry in changed), shown_changes(places),
        "its copy" if len(copies) == 1 else "its {} copies".format(len(copies)), ", ".join(copies), note)
    return Finding(shown, sub_rule, message, fix, others)


def compared_now(pair, entry):
    """The pair with the old version, told at the function as it is now."""
    pair.own = entry
    return pair


def calls_now(entry, pair):
    """The change made this function call the copy: there is one function already."""
    calls = {label_id(prefix + pair.other.short_name) for prefix in ("call:", "call.")}
    return bool(calls.intersection(entry.features[0]).difference(pair.own.features[0]))


def class_twins(index, old_versions, known):
    """Pairs of a changed method, too short to be a copy alone, and the same method of a class that is a copy."""
    classes_with, pairs = collections.defaultdict(set), []
    for entry in index.entries if old_versions else ():
        if entry.kind == "method":
            classes_with[entry.short_name].add((entry.file, entry.owner))
    copies = {}   # (class, class) -> ClassPair or None
    for old, entry in old_versions:
        if entry.kind != "method":
            continue
        own_class = (entry.file, entry.owner)
        for other_class in sorted(classes_with[entry.short_name] - {own_class}):
            if (own_class, other_class) not in copies:
                copies[own_class, other_class] = copied_class(index, own_class, other_class)
            both = copies[own_class, other_class]
            twin = both.twin(entry) if both else None
            if twin is None or (id(old), id(twin)) in known:
                continue
            pair = compare(index, old, twin)
            pair.match = Match(old.tree, index.steps(twin))
            if pair.match.region is not None and pair.match.region.saved > 0 \
                    and not is_deliberate_copy(entry, twin, pair.match.region, index.language.are_tests):
                pairs.append(pair)
    return pairs


def copied_class(index, own_class, other_class):
    """ClassPair when the classes are copies: only for those with two close methods of the same names."""
    others = {entry.short_name: entry for entry in class_members(index, *other_class) if entry.kind == "method"}
    close = [entry for entry in class_members(index, *own_class) if entry.kind == "method" and entry.short_name in others
             and compare(index, entry, others[entry.short_name]).score >= THRESHOLDS["twin_score"]]
    both = ClassPair(index, own_class, other_class) if len(close) >= 2 else None
    return both if both is not None and both.is_copy() else None


# ---- a method that repeats the one it overrides ----
LINES_FOR_SUPER = 6


def override_findings(index, hierarchy, probes, kept):
    """A method that has the whole body of the method of its base class instead of calling super(). kept: takes the pairs that stay as they are."""
    methods = {(entry.file, entry.owner, entry.short_name): entry for entry in index.entries if entry.kind == "method"}
    findings = []
    for own in probes:
        if own.kind != "method" or "super" in own.marks or own.nodes < THRESHOLDS["override_nodes"]:
            continue
        base = next((methods[file_path, name, own.short_name] for file_path, name in hierarchy.ancestors(own.file, own.owner)
                     if (file_path, name, own.short_name) in methods), None)
        if base is None or "stub" in base.marks or base.nodes < THRESHOLDS["override_nodes"] \
                or decorators_note([compare(index, own, base)]):   # cached_property against property: not the same member
            continue
        pair = with_template(index, compare(index, own, base))
        region = pair.match.region
        if region is None or region.other_share < THRESHOLDS["override_share"] or region.holes:
            continue
        # what the other method leaves out or does another way is said: super() and the inherited method would not do it
        if region.own_share >= THRESHOLDS["override_share"]:
            holes = pair.match.holes
            differ = shown_places(holes) + frame_note([pair], is_override=True)
            if not differ and gives_a_subclass(own, base, hierarchy):
                if lines_of_body(own) < LINES_FOR_SUPER:   # super() instead of them saves next to nothing
                    kept.add(frozenset((id(own), id(base))))
                else:
                    findings.append(Finding(pair, "override", "{} repeats {} in {}, which it overrides; only its result has a closer type.".format(own.name, base.name, place_of(base)),
                                            "keep the method for its type and {} in it, or name the type once in the base class (Generic)".format(call_of_base(own, base))))
                continue
            findings.append(Finding(pair, "override", "{} is the same code as {} in {}, which it overrides{}.".format(own.name, base.name, place_of(base), differ),
                                    advice(own, base, holes, hierarchy)) if differ else
                            Finding(pair, "override", "{} repeats {} in {}, which it overrides, without a difference.".format(
                                own.name, base.name, place_of(base)), "delete the method: the class inherits it"))
            continue
        left_out = [hole for hole in pair.match.holes if hole.own is None]
        differ = shown_places(left_out) if left_out else ", only the other one is async def" if "coroutine" in base.marks and "coroutine" not in own.marks \
            else part_note(own, base, region) or (OTHER_TEXT if region.other_share < 1 else "")
        findings.append(Finding(pair, "override", "{} of {} {} {} in {}, which it overrides{}.".format(
            shown_lines(*region.own_lines), own.name, "repeats" if region.own_lines[0] == region.own_lines[1] else "repeat",
            base.name, place_of(base), differ),
            advice(own, base, pair.match.holes, hierarchy) if differ not in ("", OTHER_TEXT) else "call super().{}() and keep only what is added{}".format(
                own.short_name, ", when the two do the same" if differ else "")))
    return findings


# ---- classes ----
def best_assignment(gains):
    """Row -> column with the largest sum of gains, each column once (the Hungarian algorithm with potentials)."""
    if not gains or not gains[0]:
        return {}
    if len(gains) > len(gains[0]):
        return {column: row for row, column in best_assignment([list(line) for line in zip(*gains)]).items()}
    rows, columns, infinity = len(gains), len(gains[0]), float("inf")
    row_price, column_price = [0] * (rows + 1), [0] * (columns + 1)
    row_of, came_from = [0] * (columns + 1), [0] * (columns + 1)
    for row in range(1, rows + 1):
        row_of[0], column = row, 0
        least, used = [infinity] * (columns + 1), [False] * (columns + 1)
        while True:
            used[column] = True
            current, step, following = row_of[column], infinity, 0
            for other in range(1, columns + 1):
                if not used[other]:
                    cost = -gains[current - 1][other - 1] - row_price[current] - column_price[other]
                    if cost < least[other]:
                        least[other], came_from[other] = cost, column
                    if least[other] < step:
                        step, following = least[other], other
            for other in range(columns + 1):
                if used[other]:
                    row_price[row_of[other]] += step
                    column_price[other] -= step
                else:
                    least[other] -= step
            column = following
            if row_of[column] == 0:
                break
        while column:
            row_of[column], column = row_of[came_from[column]], came_from[column]
    return {row_of[column] - 1: column - 1 for column in range(1, columns + 1) if row_of[column]}


class ClassPair:
    """Two classes and the best matching of their methods; the fields of both are one member more."""

    def __init__(self, index, own_class, other_class, level=0, is_count=False):
        """is_count: every method the two have in common, a short one too when it has the same name in both."""
        self.own_class, self.other_class, self.level = own_class, other_class, level
        self.own_members, self.other_members = class_members(index, *own_class), class_members(index, *other_class)
        own_size, other_size = (sum(member.nodes for member in members) or 1
                                for members in (self.own_members, self.other_members))
        own_left, other_left, self.pairs = self.own_members, self.other_members, []
        if own_size * other_size > CLASSES_BUDGET:
            self.pairs = self.namesakes(index, is_count)
            own_left, other_left = ([member for member in members if id(member) not in {id(entry) for pair in self.pairs for entry in (pair.own, pair.other)}]
                                    for members in (own_left, other_left))
            if sum(member.nodes for member in own_left) * sum(member.nodes for member in other_left) > CLASSES_BUDGET:
                files = tuple(sorted((own_class[0], other_class[0])))
                index.uncompared[files] = max(1, index.uncompared[files])   # the two may be compared again for the next level
                own_left = []
        matches = [[self.compared(index, own, other, level, is_count) for other in other_left] for own in own_left]
        chosen = best_assignment([[pair.match.region.saved if pair is not None else 0 for pair in line] for line in matches])
        self.pairs += [matches[row][column] for row, column in sorted(chosen.items()) if matches[row][column] is not None]
        self.saved = sum(pair.match.region.saved for pair in self.pairs)
        self.own_share = sum(pair.match.region.own_share * pair.own.nodes for pair in self.pairs) / own_size
        self.other_share = sum(pair.match.region.other_share * pair.other.nodes for pair in self.pairs) / other_size

    def namesakes(self, index, is_count):
        """The members with one name in both. Two parsers a program wrote have a thousand methods each: every one with every one would take hours."""
        named = collections.defaultdict(list)
        for members, side in ((self.own_members, 0), (self.other_members, 1)):
            for member in members:
                named[member.kind, member.short_name].append((side, member))
        couples = [(group[0][1], group[1][1]) for group in named.values() if [side for side, _ in group] == [0, 1]]
        return [pair for pair in (self.compared(index, own, other, self.level, is_count) for own, other in couples) if pair is not None]

    @staticmethod
    def compared(index, own, other, level, is_count=False):
        """The pair when the two members are the same work: short methods only when they also have the same name."""
        if (own.kind == "class") != (other.kind == "class"):
            return None
        steps, other_steps = index.steps(own), index.steps(other)
        # most members of two classes have little in common. No part of a template shares more than this, so below the limit the answer is known
        most, other_most = most_shared(steps, other_steps)
        if min(most / nodes_of(steps), other_most / nodes_of(other_steps)) < THRESHOLDS["class_share"]:
            return None
        pair = with_template(index, compare(index, own, other), is_whole=True)   # a base class gets whole methods
        if is_count and pair.match.region is None and own.short_name == other.short_name:
            pair.match.region = pair.match.whole   # one short statement with two places that differ is no run of its own
        region = pair.match.region
        if region is None or region.saved <= 0 or min(region.own_share, region.other_share) < THRESHOLDS["class_share"] \
                or own.kind != "class" and level > LIKELY and level_of(pair) < level:
            return None
        return pair if own.kind == "class" or is_worth_sharing(region) \
            or (own.key == other.key or is_count and is_whole_copy(region)) and own.short_name == other.short_name else None

    @property
    def is_whole(self):
        """The two are one class; else only some methods of them are the same."""
        return min(self.own_share, self.other_share) >= THRESHOLDS["class_share"]

    def is_one_class(self, hierarchy):
        """One of the two can go: they have the same bases, and every method of one has its copy in the other."""
        return hierarchy.bases.get(self.own_class) == hierarchy.bases.get(self.other_class) \
            and len(self.pairs) == len(self.own_members) == len(self.other_members)

    def twin(self, member):
        """Its copy in the other class; for one that has no copy any more the method of the same name."""
        taken = {id(pair.other) for pair in self.pairs}
        return next((pair.other for pair in self.pairs if pair.own is member), None) or next(
            (other for other in self.other_members if other.kind == member.kind and other.short_name == member.short_name
             and id(other) not in taken), None)

    def is_copy(self):
        """There is more to share than one method: that one is told alone."""
        if self.level > LIKELY and sum(pair.own.kind == "method" for pair in self.pairs) < 2:
            return False
        return len(self.pairs) >= 2 and (self.is_whole or self.saved - max(
            pair.match.region.saved for pair in self.pairs) >= THRESHOLDS["saved_near"])

    def undoes_the_other(self):
        """class AddFile and class RemoveFile"""
        return are_opposite_names(self.own_class[1], self.other_class[1]) and differs_for_opposites(
            self.saved, sum(len(pair.match.region.holes) for pair in self.pairs if pair.match.region is not None))

    def members(self):
        """Both classes, each with the names of its copied members."""
        return [(self.own_class, frozenset(pair.own.short_name for pair in self.pairs)),
                (self.other_class, frozenset(pair.other.short_name for pair in self.pairs))]


def class_members(index, file_path, name):
    return [entry for entry in index.entries_by_file.get(file_path, ())
            if entry.kind == "method" and entry.owner == name or entry.kind == "class" and entry.name == name and entry.nodes]


def class_findings(index, hierarchy, pairs, new, level, base=None):
    """(one finding for each group of classes that share several members, the pairs of functions that are left)
    level: only copies as sure as that count as shared."""
    by_classes = collections.defaultdict(list)
    for pair in pairs:
        own, other = pair.own, pair.other
        if are_of_two_classes(pair):
            by_classes[(own.file, own.owner), (other.file, other.owner)].append(pair)
    copies, done = [], set()
    for (own_class, other_class), copied in by_classes.items():
        if own_class in hierarchy.ancestors(*other_class) or other_class in hierarchy.ancestors(*own_class):
            continue
        both = ClassPair(index, own_class, other_class, level)
        if both.is_copy() and level == LIKELY and both.undoes_the_other():
            done.update(id(pair) for pair in copied if pair.level == LIKELY)   # not told method by method either
        elif both.is_copy():
            matched = {frozenset((id(pair.own), id(pair.other))) for pair in both.pairs}
            done.update(id(pair) for pair in copied if level == LIKELY or frozenset((id(pair.own), id(pair.other))) in matched)
            copies.append(both)
    groups = linked(copies, ClassPair.members, lambda names, known: 2 * len(names & known) >= max(len(names), len(known)))

    def places_of(copy):
        return copy.own_class, copy.other_class

    def turned_way(copy):
        return ClassPair(index, copy.other_class, copy.own_class, level)

    def other_way(copy):
        return turned_way(copy) if base is None or all(id(pair.other) in new for pair in copy.pairs) else None

    findings, new_lines = [], NewLines(base)
    for group in groups:
        quiet, is_silent = quiet_places(group, places_of, lambda copy: [class_lines(index, place)[0] for place in places_of(copy)],
                                        quiet_rules(group[0].pairs[0], level, "DUPLICATE_CLASS"), new_lines)
        told = at_a_mark(group, places_of, quiet, turned_way) if is_silent else away_from_the_quiet(group, places_of, quiet, other_way)
        if told:
            findings.append(class_finding(index, hierarchy, group, new, told))
            findings[-1].is_silent = is_silent
    return findings, [pair for pair in pairs if id(pair) not in done and pair.is_alone]


def quiet_rules(pair, level, code="DUPLICATE_FUNCTION"):
    """The names the finding of this pair may get in the report."""
    if pair.is_short:
        return {SHORT_HINT if is_little(pair.own) else SHORT_RULE}
    if are_deployed_apart(pair.own.file, pair.other.file):
        return {"DUPLICATE_FUNCTION/separate-packages"}
    if not pair.own.file.endswith(".py"):
        return {SCRIPT_RULES[LIKELY]} if level == LIKELY else {SCRIPT_RULES[SURE], SCRIPT_RULES[WHOLE]}
    if level == LIKELY:
        return {LEVEL_RULES[LIKELY]}
    if level in LEVEL_RULES:
        return {LEVEL_RULES[level], DOUBTED_RULE}
    if code == "DUPLICATE_CLASS":
        return {"DUPLICATE_CLASS/class-copy", DOUBTED_RULE}
    if is_whole_copy(pair.match.region):
        return {"DUPLICATE_FUNCTION/" + ("method-copy" if pair.own.kind == pair.other.kind == "method" else "function-copy"), DOUBTED_RULE}
    return {"DUPLICATE_BLOCK/block-copy", "DUPLICATE_BLOCK/existing-helper", DOUBTED_RULE}


def own_lines_of(pair):
    return (pair.own.line, pair.own.end_line) if is_whole_copy(pair.match.region) else pair.match.region.own_lines


def is_at_a_finding(pair, findings):
    """One of these findings tells about lines of the function or of the part the pair would be told at."""
    first, last = own_lines_of(pair)
    return any(finding.pair.own.file == pair.own.file and any(max(first, start) <= min(last, end) for start, end in finding.covered) for finding in findings)


class NewLines:
    """The lines the branch wrote: a comment there allows nothing where the exceptions of the base count."""

    def __init__(self, base):
        self.base = base if CORE.are_exceptions_of_the_base() else None

    def of(self, file):
        if self.base is None:
            return frozenset()
        return range(1, len(CORE.source_lines_of(CORE.read_text(file))) + 1) if file in untracked_files() else changed_lines(self.base).get(file, frozenset())


def quiet_places(group, places_of, lines_of, rule_ids, new_lines):
    """(places of a group of copies that have no finding, is it silent as a whole). The settings of the project turn it off in a file, a comment or
    a mark at one copy: each speaks of its own places only, so the finding goes to another one when two copies or more are left. With fewer the
    settings leave the finding where it stands, and a comment ends the matter: the one copy that is left has no other to be joined with."""
    places = {place: line for pair in group for place, line in zip(places_of(pair), lines_of(pair))}
    off = {place for place in places if CORE.is_turned_off_at(place[0], rule_ids)}
    marked = {place for place, line in places.items() if place not in off and CORE.is_allowed_at(place[0], line, rule_ids, new_lines.of(place[0]))}
    if len(places) - len(off) - len(marked) >= 2:
        return off | marked, False
    return marked, bool(marked)


def away_from_the_quiet(group, places_of, quiet, turned_way, is_told=lambda pair: False):
    """The pairs of the group that are told outside the quiet places; the copies there are still named in the finding. places_of(pair): its own
    (file, name, ...) and the other; turned_way(pair): the pair told at the other place, None when nothing is told there; is_told(pair): its own
    place has a finding."""
    if not quiet:
        return group
    loud = [pair for pair in group if places_of(pair)[0] not in quiet]
    if all(map(is_told, loud)):
        loud += [other_way for other_way in (turned_way(pair) for pair in group if places_of(pair)[1] not in quiet)
                 if other_way is not None and places_of(other_way)[0] not in quiet]
    return [pair for pair in loud if not is_told(pair)] or loud or group


def at_a_mark(group, places_of, marked, turned_way):
    """The pairs told at a copy with a comment: the report lists the finding there as turned off. [] when none can be told there."""
    here = [pair for pair in group if places_of(pair)[0] in marked]
    return here or [pair for pair in map(turned_way, (pair for pair in group if places_of(pair)[1] in marked)) if places_of(pair)[0] in marked]


def class_lines(index, place):
    """A class inside a function or a with block is not in the list of the file: the lines of its methods stand for it."""
    listed = next(((line, end_line) for name, line, end_line, _ in index.classes_by_file[place[0]] if name == place[1]), None)
    members = [] if listed else class_members(index, *place)
    return listed or (min(entry.line for entry in members), max(entry.end_line for entry in members))


def class_finding(index, hierarchy, group, new, told):
    """group: every pair of these classes; told: the pairs that may stand in the report."""
    both = max(told, key=lambda copy: (id(copy.pairs[0].other) not in new, copy.is_whole, copy.saved))
    own_class, other_class = both.own_class, both.other_class
    # what makes the finding sure is in both; the text and the advice are about all the two have in common
    every = ClassPair(index, own_class, other_class, is_count=True)
    methods = [pair for pair in every.pairs if pair.own.kind == "method"]
    fields = [pair for pair in every.pairs if pair.own.kind == "class"]
    own_methods = sum(member.kind == "method" for member in both.own_members)
    names = ", ".join(pair.own.short_name if pair.own.short_name == pair.other.short_name else "{} = {}".format(pair.own.short_name, pair.other.short_name)
                      for pair in methods[:SHOWN_COPIES]) + (" ..." if len(methods) > SHOWN_COPIES else "")
    holes = different_places([hole for pair in methods for hole in pair.match.region.holes]
                             + [hole for pair in fields for hole in pair.match.holes if hole.own and hole.other])
    others = sorted({place for copy in group for place in (copy.own_class, copy.other_class)} - {own_class, other_class})
    message = "class {} repeats class {} in {}: {} of {} methods ({}){}{}".format(
        own_class[1], other_class[1], other_class[0], len(methods), own_methods, names,
        " and the fields" if fields else "", shown_places(holes) + frame_note(methods) + bases_note(hierarchy, own_class, other_class))
    base = hierarchy.common_base(own_class, other_class)
    if every.is_one_class(hierarchy) and ONE_IS_ASYNC in frame_note(methods):
        fix = "move the rule itself, without the waiting, to one function and call it in both classes"
    elif every.is_one_class(hierarchy):
        fix = "keep one class{}".format(", what differs is an argument or a field of a subclass" if holes else "")
    else:
        fix = "move the shared methods{} to a base class or mixin of both{}".format(
            " and fields" if fields else "", " (both extend {})".format(base) if base else "")
    best = max(both.pairs, key=lambda pair: pair.match.region.saved)
    finding = Finding(best, "class-copy", message, fix, code="DUPLICATE_CLASS",
                      lines=(class_lines(index, own_class), class_lines(index, other_class)))
    finding.tell_all(["{} ({})".format(name, file_path) for file_path, name in others])
    finding.covered = [(pair.own.line, pair.own.end_line) for pair in both.pairs if pair.own.kind == "method"] or [finding.lines]
    finding.names, finding.has_more = (own_class[1], other_class[1]), bool(others)
    finding.is_equal = every.is_one_class(hierarchy) and not holes and not frame_note(methods)
    finding.members = [entry for copy in group for pair in copy.pairs for entry in (pair.own, pair.other)]
    finding.saved, finding.parts = both.saved * (1 + len(others)), every.pairs
    return finding


# ---- functions ----
def usage(index, entry):
    """How many functions call something of this name."""
    return sum(index.frequency[0][label_id(prefix + entry.short_name)] for prefix in ("call:", "call."))


def function_findings(index, hierarchy, pairs, new, base=None, told=()):
    """One finding for a group of copies. It names the copy to keep: existing code before code of the branch, then the
    one most like this one, then the one most called. told: findings that come before these; a place of theirs has no second one."""
    def places_of(pair):
        return tuple((entry.file, entry.name, entry.line) for entry in (pair.own, pair.other))   # a name may stand twice in a file: if and else

    def lines_of(pair):
        region = pair.match.region
        return (line_of(pair.own), line_of(pair.other)) if is_whole_copy(region) else (region.own_lines[0], region.other_lines[0])

    def other_way(pair):
        return turned(index, pair) if base is None or id(pair.other) in new else None

    findings, waiting, new_lines = {}, [], NewLines(base)
    for number, group in enumerate(groups_of(pairs), 1):
        members = {id(entry): entry for pair in group for entry in (pair.own, pair.other)}
        quiet, is_silent = quiet_places(group, places_of, lines_of, quiet_rules(group[0], group[0].level), new_lines)
        if is_silent:
            marked = at_a_mark(group, places_of, quiet, functools.partial(turned, index))
            if marked:
                findings[number] = best_finding(index, hierarchy, marked, members, new)
                findings[number].is_silent = True
            continue
        if quiet:
            waiting.append((number, group, members, quiet))   # their places are chosen last, among those that have no finding of another group
            continue
        findings[number] = best_finding(index, hierarchy, group, members, new)
    for number, group, members, quiet in waiting:
        known = [*told, *findings.values()]
        findings[number] = best_finding(index, hierarchy, away_from_the_quiet(group, places_of, quiet, other_way, lambda pair: is_at_a_finding(pair, known)), members, new)
    for number, finding in findings.items():
        finding.group = number
    return [findings[number] for number in sorted(findings)]


def best_finding(index, hierarchy, group, members, new):
    def value(pair):
        region = pair.match.region
        return (id(pair.other) not in new, is_whole_copy(region), round(min(region.own_share, region.other_share), 1),
                usage(index, pair.other), region.saved)
    best = max(group, key=value)
    return pair_finding(index, hierarchy, best, [entry for entry in members.values() if entry is not best.own and entry is not best.other], new)


def more_copies(places, shown=SHOWN_COPIES):
    """"; 2 more copies: a (x.py:1), b (y.py:2)", "" for none."""
    return "; {} more cop{}: {}{}".format(len(places), "y" if len(places) == 1 else "ies", ", ".join(
        places[:shown]), " ..." if len(places) > shown else "") if places else ""


def name_and_place(entry):
    return "{} ({})".format(entry.name, place_of(entry))


# ---- every other place with the same lines ----
def add_further_places(index, findings):
    """The number of copies in a text is the number of all: also a part of a longer function, a helper written out where it
    could be called, a place too small or too different from this one to be a finding of its own. They go to
    finding.further; finding.copies stays what was compared and found as a pair."""
    asked = [finding for finding in findings if finding.more is not None and finding.code != "DUPLICATE_CLASS"]
    kept = {id(finding.pair.other): finding.pair.other for finding in asked}
    near = collections.defaultdict(list)
    for pair in candidate_pairs(index, list(kept.values()), THRESHOLDS, THRESHOLDS["saved_exact"]) if kept else ():
        for entry, other in ((pair.own, pair.other), (pair.other, pair.own)):
            if id(entry) in kept and other.kind != "class":
                near[id(entry)].append(other)
    for finding in asked:
        known = {id(entry) for entry in finding.members}
        lines = finding.pair.match.region.other_lines if finding.code == "DUPLICATE_BLOCK" else None
        for entry in sorted(near[id(finding.pair.other)], key=lambda entry: (entry.file, entry.line)):
            if id(entry) not in known and not any(is_one_inside_other(entry, member) for member in finding.members):
                line = line_of_the_work(index, entry, finding, lines)
                if line:
                    finding.further.append((entry, line))
        alike = [] if finding.level == LIKELY or finding.sub_rule == "module-copy" else [
            entry for entry in finding.copies if not line_of_the_work(index, entry, finding, lines)]
        if alike:   # a sure copy says "the same code": what has more places that differ is not counted as one more of it
            finding.add_note(" Alike too, but not the same: {}{}.".format(
                ", ".join(map(name_and_place, alike[:SHOWN_COPIES])), " ..." if len(alike) > SHOWN_COPIES else ""))
        finding.tell_all([*(name_and_place(entry) for entry in finding.copies if entry not in alike),
                          *("{} ({}:{})".format(entry.name, entry.file, line) for entry, line in finding.further)])


def line_of_the_work(index, entry, finding, lines):
    """Where the work of the finding stands in this function too, 0 when it does not: every statement of the kept copy (lines: of this part of it),
    with no more places that differ? What the kept one returns at its end, the caller may just go on with."""
    kept, most = finding.pair.other, len(finding.pair.match.region.holes)
    if entry.nodes * kept.nodes > PLACE_BUDGET or min(most_shared(index.steps(entry), index.steps(kept))) < THRESHOLDS["saved_exact"]:
        return 0
    match = Match(index.steps(entry), index.steps(kept))
    inside = [place for place, head in enumerate(match.other_heads) if lines is None or lines[0] <= head.node.line <= lines[1]]
    if len(inside) > 1 and is_plain_result(match.other_heads[inside[-1]].node):
        inside.pop()
    same = [match.same_of(place) for place in inside if place not in match.other_done]
    if not same or None in same:
        return 0
    region = match.region_of_lines(match.hull(same, True)[0], (match.other_heads[inside[0]].node.line, match.other_heads[inside[-1]].node.line))
    is_there = region.saved >= THRESHOLDS["saved_exact"] and len(region.holes) <= most and not is_scattered(match, region) \
        and not is_deliberate_copy(entry, kept, region, index.language.are_tests, is_small=False) and not are_deployed_apart(entry.file, kept.file)
    if not is_there:
        return 0
    return line_of(entry) if region.own_share >= THRESHOLDS["whole_share"] else region.own_lines[0]


def is_plain_result(node):
    """return branch"""
    return node.kind == "return" and all(kid.kind in ("local", "const") for kid in node.kids)


def is_all_of(entry, lines):
    """These lines are all the function does, but for the name it returns: with one more statement in it, to call it does more
    than the lines. Of a script the statements are not known: its helper is taken for the lines."""
    node = node_of(entry) if entry.file.endswith(".py") else None
    if node is None:
        return True
    body = node.body[1:] if ast.get_docstring(node) is not None else node.body
    outside = [statement for statement in body if not lines[0] <= statement.lineno <= statement.end_lineno <= lines[1]]
    return bool(body) and all(isinstance(statement, ast.Return) and isinstance(statement.value, ast.Name) for statement in outside)


def how_alike(pair, holes):
    """A reader who is told of the same code and then of ten differences believes neither."""
    return "similar code to" if pair.level == LIKELY and len(holes) >= PLACES_OF_SIMILAR_CODE else "the same code as"


def pair_finding(index, hierarchy, pair, others, new):
    own, other, region = pair.own, pair.other, pair.match.region
    more = [name_and_place(entry) for entry in others]
    is_new = "" if id(other) not in new else ", which this branch also adds" if id(own) in new else ", which this branch adds"
    if is_whole_copy(region):
        holes = pair.match.holes
        is_override = hierarchy.is_override(own, other)
        message = "{} is {} {} in {}{}{}".format(
            own.name, how_alike(pair, holes), other.name, place_of(other), is_new, shown_places(holes) + frame_note([pair], is_override))
        sub_rule = "override" if is_override else \
            "method-copy" if own.kind == other.kind == "method" else "function-copy"
        copy, kept = (other, own) if id(other) in new and id(own) not in new else (own, other)
        return Finding(pair, sub_rule, message, advice(copy, kept, holes, hierarchy), others, more=more)
    message = "{} of {} {} {} {} of {} in {}{}{}".format(
        shown_lines(*region.own_lines), own.name, "is" if region.own_lines[0] == region.own_lines[1] else "are", how_alike(pair, region.holes),
        shown_lines(*region.other_lines), other.name, other.file, is_new, shown_places(region.holes) + part_note(own, other, region))
    is_helper, is_own_helper = (share >= THRESHOLDS["helper_share"] for share in (region.other_share, region.own_share))
    return Finding(pair, "existing-helper" if is_helper or is_own_helper else "block-copy", message,
                   part_advice(own, other, region, is_helper and is_all_of(other, region.other_lines),
                               is_own_helper and is_all_of(own, region.own_lines)), others, "DUPLICATE_BLOCK",
                   (region.own_lines, region.other_lines), more)


def module_findings(findings):
    """Several findings for the same two files are one: the module is copied. A copy that is in a third file too stays."""
    by_files = collections.defaultdict(list)
    for finding in findings:
        if finding.pair.own.file != finding.pair.other.file and not finding.has_more and not finding.is_silent:
            by_files[finding.pair.own.file, finding.pair.other.file].append(finding)
    result, done = [], set()
    for (own_file, other_file), copies in by_files.items():
        if len(copies) < THRESHOLDS["module_copies"]:
            continue
        done.update(id(finding) for finding in copies)
        first = min(copies, key=lambda finding: finding.lines)
        classes = sum(finding.code == "DUPLICATE_CLASS" for finding in copies)
        unlike = [finding for finding in copies if not is_equal_copy(finding)]
        counts = [(len(copies) - classes, "function"), (classes, "class")]
        result.append(Finding(first.pair, "module-copy", "{} of this file {} {}: {}{}.".format(
            " and ".join("{} {}{}".format(count, word, "" if count == 1 else "es" if word == "class" else "s")
                         for count, word in counts if count), "are similar to" if len(unlike) == len(copies) else "repeat", other_file, ", ".join(
                "{} = {}".format(*finding.names) for finding in copies[:SHOWN_COPIES]),
            (" ..." if len(copies) > SHOWN_COPIES else "") + ("; none of them is equal" if len(unlike) == len(copies) else "; not equal: {}{}".format(", ".join(
                finding.names[0] for finding in unlike[:SHOWN_COPIES]), " ..." if len(unlike) > SHOWN_COPIES else "") if unlike else "")),
            module_advice(copies, own_file, other_file)))
        result[-1].group, result[-1].saved = first.group, sum(finding.saved for finding in copies)
        result[-1].members = [entry for finding in copies for entry in finding.members]
        result[-1].parts = [pair for finding in copies for pair in finding.parts]
    return [finding for finding in findings if id(finding) not in done] + result


def is_equal_copy(finding):
    """Whoever imports the other one gets the same. A class says it itself: all its methods count."""
    if finding.code == "DUPLICATE_CLASS":
        return finding.is_equal
    return finding.code == "DUPLICATE_FUNCTION" and not finding.pair.match.holes and not frame_note([finding.pair])


def module_advice(copies, own_file, other_file):
    is_literal = all(map(is_equal_copy, copies))
    if is_literal and not any(is_private(finding.pair.other) for finding in copies) and not CORE.imports_file(other_file, own_file) and not CORE.is_program_script(other_file):
        return "import them from {} instead of keeping copies".format(other_file)
    for user, used in ((own_file, other_file), (other_file, own_file)):
        if CORE.imports_file(user, used):
            return "{} already imports {}: take the shared code from there".format(user, used)
    return "keep the shared code in one module and import it in both"


def without_overlap(findings, told=()):
    """One finding for the same lines, the one that shares most with the fewest places that differ: after its fix the rest is
    looked at again. told: findings that come before all of them."""
    kept, lines_by_file = [], collections.defaultdict(list)
    for finding in told:
        lines_by_file[finding.pair.own.file].extend(finding.covered)
    for finding in sorted(findings, key=lambda finding: (
            finding.code != "DUPLICATE_CLASS", finding.code == "DUPLICATE_BLOCK", -value_of(finding.pair.match.region)[0])):
        known = lines_by_file[finding.pair.own.file]
        if all(any(2 * (min(last, end) - max(first, start) + 1) > last - first + 1 for start, end in known)
               for first, last in finding.covered):
            continue
        known.extend(finding.covered)
        kept.append(finding)
    return kept


def review_findings(base_commit, files=None, code_files=None, hand_over=None):
    """(findings, notes) for a review of what the branch changed since the base commit; base_commit None: of the whole
    project. files: after an edit, only of what stands in these files, and nothing when too many files of the project are
    to be read (their features are not kept from an earlier run): that takes longer than a check after an edit may.
    code_files: the code files of the project when the caller has listed them. hand_over: takes the copies of whole functions
    as soon as they are found, for a caller who may have no time for the rest."""
    is_whole, findings, notes = base_commit is None, [], []
    if not is_whole and not any(path.endswith(tuple(ending for language in LANGUAGES for ending in language.endings)) for path in {*changed_lines(base_commit), *untracked_files()}):
        return [], []
    indexes, index_notes = project_indexes(default_cache_path(), with_left_out=is_whole,
                                           maximum_read=None if files is None else QUICK_FILES, code_files=code_files)
    if hand_over is not None:
        try:
            hand_over([finding for index in indexes for finding in find_copies(index, is_equal_only=True)[0] if finding.is_sure])
        except Exception as error:   # the whole search still finds them
            sys.stderr.write("review_checks: the search for equal functions failed ({}: {})\n".format(type(error).__name__, error))
        for index in indexes:
            index.spent.clear()   # the whole search has all of its steps
            index.uncompared.clear()
        forget()
    for index in indexes:
        if not is_whole and not changed_entries(index, base_commit):
            if not index.failures.keys().isdisjoint({*changed_lines(base_commit), *untracked_files()}):
                notes.extend(failure_notes(index, SHOWN_FAILURES))
            continue   # the branch changed no function that can be read: there is nothing to say about copies
        found = find_copies(index, base_commit, files, with_left_behind=False)[0]
        findings.extend(found)
        if index.language is PythonFiles:
            findings.extend(repeats_in_functions(index, base_commit, files))
        older = []
        if is_whole:
            keep_groups(index, found)
        elif files is None and any(entry.kind != "class" for entry in changed_entries(index, base_commit)):
            older = old_groups_notes([index], base_commit)
        if files is None and not CORE.is_silent_rule(LEVEL_RULES[LIKELY]):
            older = weak_notes([index], base_commit) + older
        notes.extend(failure_notes(index, SHOWN_FAILURES) + older)   # after all comparisons: it tells what was left out
    forget()
    return findings, notes + index_notes


def grouped_findings(index, hierarchy, pairs, new, level, told, base=None):
    """Findings of these pairs, one for each class, group of functions or module that is copied."""
    classes, left = class_findings(index, hierarchy, pairs, new, level, base)
    return module_findings(without_overlap([*classes, *function_findings(index, hierarchy, left, new, base, classes)], told))


def repeats_in_functions(index, base=None, files=None):
    """What stands twice in one function, of the whole project or where the branch wrote one of the two."""
    if base is None:
        return repeat_findings(index.entries)
    written, untracked = changed_lines(base), untracked_files()
    return repeat_findings([entry for entry in changed_entries(index, base) if files is None or entry.file in files],
                           lambda file: None if file in untracked else written.get(file, set()), Before(index, base).function_node)


def find_copies(index, base=None, files=None, with_left_behind=True, probes=None, is_equal_only=False, with_unused=True):
    """(findings, pairs of functions) of the whole project (base None) or of what the branch changed since the base
    commit; files: only of functions in these files; probes: of these functions. Each is compared with every function of
    the project, in all files. with_left_behind: also a copy that did not get the change the branch made in the other.
    is_equal_only: only functions with the same statements, found by their number without a search."""
    hierarchy, new, left_behind = Hierarchy(index), set(), []   # new: functions the branch wrote
    if probes is None:
        probes = index.entries if base is None else changed_entries(index, base)
    if files is not None:
        probes = [entry for entry in probes if entry.file in files]
    pairs, are_tests = [], index.language.are_tests
    for pair in equal_pairs(index) if is_equal_only else compared_pairs(index, probes):
        pair.level = LIKELY if are_tests else level_of(pair)
        if pair.level == LIKELY and pair.match.region is not None and is_scattered(pair.match, pair.match.region):
            pair.match.region = connected_part(pair) or pair.match.region
        if pair.level > LIKELY and is_sure_copy_kept_apart(pair.own, pair.other, pair.match.region):
            continue
        pair.is_alone = pair.level > LIKELY or is_reported(pair, are_tests) and not shares_the_frame_only(pair)
        if is_equal_only and pair.level == LIKELY:
            continue
        if pair.is_alone or are_of_two_classes(pair) and is_reported(pair, are_tests, is_alone=False):
            pair.match.let_go()
            pairs.append(pair)
    if is_equal_only:
        probes = list({id(entry): entry for pair in pairs for entry in (pair.own, pair.other)}.values())
    elif not are_tests:
        rewritten = rewritten_pairs(index, probes, {frozenset((id(pair.own), id(pair.other))) for pair in pairs if pair.level > LIKELY})
        known = {frozenset((id(pair.own), id(pair.other))) for pair in rewritten}
        pairs = [pair for pair in pairs if frozenset((id(pair.own), id(pair.other))) not in known] + rewritten
    kept = set()
    overrides = override_findings(index, hierarchy, probes, kept)
    if base is not None and probes:
        before = Before(index, base)
        left_behind = left_behind_findings(index, hierarchy, before, probes) if with_left_behind else []
        for pair in pairs:
            if pair.level == LIKELY and not are_tests and before.is_changed_twice(pair):
                pair.level = pair.is_alone = WHOLE
        pairs = [pair for pair in pairs if not before.was_copy(pair)]
        overrides = [finding for finding in overrides if not before.was_copy(finding.pair)]
        new = {id(entry) for pair in pairs for entry in (pair.own, pair.other) if before.unit(entry) is None}
    told = kept | {frozenset((id(finding.pair.own), id(finding.pair.other))) for finding in overrides}
    outer = without_nested([turned(index, pair) if is_told_there(pair, new, files) else pair for pair in pairs
                            if frozenset((id(pair.own), id(pair.other))) not in told])
    apart = {id(pair) for pair in outer if are_deployed_apart(pair.own.file, pair.other.file)}
    # gone: functions that a surer finding says to delete; classes: pairs of classes that have one
    findings, gone, classes = overrides, set(), set()
    for level in LEVELS:
        found = grouped_findings(index, hierarchy, [
            pair for pair in outer if id(pair) not in apart and pair.level == level
            and id(pair.own) not in gone and id(pair.other) not in gone
            and not (are_of_two_classes(pair) and frozenset((class_of(pair.own), class_of(pair.other))) in classes)],
            new, level, findings, base)
        classes.update(frozenset(((finding.pair.own.file, finding.names[0]), (finding.pair.other.file, finding.names[1])))
                       for finding in found if finding.code == "DUPLICATE_CLASS")
        gone.update(id(entry) for finding in found if finding.sub_rule in ("function-copy", "method-copy", "module-copy")
                    for entry in finding.members if entry is not finding.pair.other and (
                        finding.sub_rule != "module-copy" or entry.file == finding.pair.own.file))
        for finding in found:
            finding.level = level
        findings = findings + found
    separate = grouped_findings(index, hierarchy, [pair for pair in outer if id(pair) in apart], new, LIKELY, findings, base)
    for finding in separate:
        finding.code, finding.sub_rule, finding.fix = "DUPLICATE_FUNCTION", "separate-packages", SEPARATE_FIX
        finding.level = LIKELY
        finding.message, finding.note = finding.message + SEPARATE_NOTE, SEPARATE_NOTE
    if index.language in LANGUAGES:
        # nobody would see them: their weight is not asked
        silent = {id(finding) for finding in findings if finding.level == LIKELY and CORE.is_silent_rule(finding.rule_id)}
        findings = [finding for finding in findings if id(finding) not in silent]
        told = {id(finding) for finding in findings if is_worth_telling(index, finding) and not (
            index.language is PythonFiles and finding.level == LIKELY and finding.sub_rule not in OWN_LEVEL and is_left_apart(finding))}
        index.weak = sorted((finding for finding in findings if id(finding) not in told), key=lambda finding: -(finding.weight or 0))
        findings = [finding for finding in findings if id(finding) in told]
    if not is_equal_only:
        add_further_places(index, findings)
    for finding in findings if index.language is PythonFiles else ():
        if finding.level > LIKELY and finding.sub_rule not in OWN_LEVEL:
            finding.doubt = doubt(index, finding, hierarchy, is_whole=base is None)
            pair = finding.pair
            is_call = finding.code == "DUPLICATE_FUNCTION" and finding.fix.startswith(("call ", "give " + pair.other.short_name))
            home = shared_module(index, pair.own.file, pair.other.file) if is_call else ""
            if home:   # neither of two modules side by side is the owner: the function of one would tie the other to it
                finding.fix = "move it to {}, which both load{}, and call it in both places".format(
                    home, " with a parameter for what differs" if finding.fix.startswith("give ") else "")
            if is_against_the_imports(index, finding):
                finding.fix = "move it to a module both can import ({} is built on the package of {})".format(
                    finding.pair.other.file, finding.pair.own.file)
            if finding.doubt.startswith(TWO_KINDS):
                finding.fix = "when one rule is to hold for both, move the equal lines into one function that takes either; otherwise leave the two"
            if finding.doubt:
                finding.add_note(DOUBT_NOTE.format(finding.doubt))
    for finding in findings if index.language is PythonFiles else ():
        finding.fix = advice_for_program(finding) or finding.fix
    for finding in findings if index.language is ScriptFiles else ():
        if finding.level > LIKELY and finding.sub_rule not in OWN_LEVEL:
            finding.doubt = script_doubt(index, finding, hierarchy)
            if finding.doubt:
                finding.add_note(DOUBT_NOTE.format(finding.doubt))
    findings += separate
    if index.language is PythonFiles:
        index.doubted = [finding for finding in findings if is_hardly_worth_joining(finding)]
        parts = [finding for finding in findings if finding.doubt and finding.code == "DUPLICATE_BLOCK" and finding not in index.doubted]
        parts.sort(key=lambda finding: (-finding.saved, finding.pair.own.file, finding.lines))
        index.doubted += parts[MOST_DOUBTED_PARTS:]
        findings = [finding for finding in findings if finding not in index.doubted]
        add_risks(index, hierarchy, findings, compared)
        asked = (without_weak_likely(findings) if base is None else findings) if with_unused else []
        if asked:   # one search for the names and one for the modules that unused_copy() may ask about
            entries = [entry for finding in asked if finding.doubt or finding.sub_rule not in OWN_LEVEL for entry in (finding.pair.own, finding.pair.other)]
            CORE.expect_name_uses(sorted({name for entry in entries for name in (entry.owner.partition(".")[0], entry.short_name if entry.kind == "method" else entry.name.partition(".")[0]) if name}))
            expect_files({entry.file for entry in entries})
        for finding in asked:
            if finding.level > LIKELY and finding.sub_rule not in OWN_LEVEL and (not finding.doubt or finding.doubt.startswith((NOBODY, TWO_KINDS))):
                sides = unused_sides(finding, hierarchy)
                finding.fix = advice_for_unused(finding.fix, sides) if any(sides) or finding.code != "DUPLICATE_CLASS" else advice_for_methods(
                    finding.fix, [[unused_method(entry, hierarchy) for entry in side] for side in zip(*((pair.own, pair.other) for pair in finding.parts if pair.own.kind != "class"))],
                    finding.names)
            elif finding.doubt or finding.sub_rule not in OWN_LEVEL:
                advise_to_delete(finding, hierarchy)
        if not index.language.are_tests:
            findings = split_overrides(findings, hierarchy, with_unused and base is None)   # a class of the branch gets its user with a later commit
        if not index.language.are_tests and not is_equal_only:
            findings += short_findings(index, hierarchy, probes, [*findings, *left_behind], before if base is not None and probes else None, files, with_unused)
    add_steps(findings)
    findings += left_behind
    for finding in findings if index.language.are_tests else ():
        finding.sub_rule = "test-copy"
        if finding.pair.own.name.rpartition(".")[2].startswith("test"):   # nobody calls a test
            finding.fix = "delete it when it checks the same rule with the same values; otherwise leave both, or make them one test with rows of data"
    if base is None:   # a list to work through: the sure copies, and of them what saves most, come first
        return sorted(findings, key=lambda finding: (-finding.level, finding.sub_rule == "separate-packages", -finding.strength if finding.rule_id == LEVEL_RULES[LIKELY] else -finding.saved,
                                                     finding.pair.own.file, finding.lines)), pairs
    return sorted(findings, key=lambda finding: (finding.pair.own.file, finding.lines)), pairs


def unused_sides(finding, hierarchy):
    """What nobody uses of each copy: a whole class for copied classes, the file for a copied module."""
    pair = finding.pair
    if finding.sub_rule == "module-copy":
        return [unused_file(entry.file) if is_never_loaded(entry.file) else None for entry in (pair.own, pair.other)]
    if finding.code == "DUPLICATE_CLASS":
        return [unused_class(entry.file, name) for entry, name in zip((pair.own, pair.other), finding.names)]
    more = [*finding.copies, *(entry for entry, _line in finding.further)]
    return [unused_copy(entry, hierarchy) for entry in (pair.own, pair.other, *more[:MOST_COPIES])] + [None] * len(more[MOST_COPIES:])


def advise_to_delete(finding, hierarchy):
    """Of a likely copy and of one with another doubt: when one side is surely unused, nothing is to be joined. A likely copy that only others may use,
    who install the project, is a question."""
    entries = finding.pair.own, finding.pair.other
    sides = [surely_unused(entry, hierarchy, or_for_others=not finding.doubt) if entry.kind != "class" else None for entry in entries]
    if not any(sides) or finding.code == "DUPLICATE_CLASS" or finding.sub_rule == "module-copy":
        return
    entry, unused = next(pair for pair in zip(entries, sides) if pair[1])
    if unused.kind == "replaced":
        return
    if finding.doubt:
        finding.replace_note(DOUBT_NOTE.format(finding.doubt), DOUBT_NOTE.format(NOBODY_CALLS.format(unused.name)))
    finding.fix = advice_for_unused(finding.fix, sides + [None] * len(finding.copies))
    if finding.doubt and not all(sides):   # a likely copy stays in the report beside the unused function
        finding.unused_at = entry.file, line_of_unused(entry, unused)


def strongest_likely(findings):
    """(findings with at most MOST_LIKELY likely copies, the others): for a report on the whole project."""
    likely = sorted((finding for finding in findings if getattr(finding, "rule_id", "") == LEVEL_RULES[LIKELY]), key=lambda finding: -finding.strength)
    cut = {id(finding) for finding in likely[MOST_LIKELY:]}
    return [finding for finding in findings if id(finding) not in cut], likely[MOST_LIKELY:]


def without_weak_likely(findings):
    """Without the likely copies that strongest_likely() cuts in any order of findings: what is not told needs no search for its users."""
    likely = sorted(finding.strength for finding in findings if finding.rule_id == LEVEL_RULES[LIKELY])
    least = likely[-MOST_LIKELY:][0] if likely else 0
    return [finding for finding in findings if finding.rule_id != LEVEL_RULES[LIKELY] or finding.strength >= least]


def compared(index, own, other):
    return with_template(index, compare(index, own, other))


def is_worth_telling(index, finding):
    """A likely copy of a function or of a part of one only when a reviewer would ask for a change (clones/worth.py). All
    others are told: a surer copy, a class, a module."""
    if finding.level != LIKELY or finding.sub_rule in OWN_LEVEL or finding.code == "DUPLICATE_CLASS" or finding.sub_rule == "module-copy":
        return True
    pair = with_template(index, compare(index, finding.pair.own, finding.pair.other))
    if index.language is ScriptFiles:
        finding.weight = script_weight(index, finding, pair.match, finding.code != "DUPLICATE_BLOCK")
        return finding.weight is None or finding.weight >= 0
    finding.weight = weight_of(index, finding, pair.match, finding.code != "DUPLICATE_BLOCK")
    is_told = finding.weight is None or finding.weight >= 0 or finding.weight > -math.inf and is_same_rule(finding, pair.match)
    if not is_told or pair.match.region is None or worth.WORTH is None:
        return is_told
    decisions = equal_decisions(index, finding, pair.match)
    finding.strength = strength_of(finding.weight, decisions)
    reason = "only the frame around the work is equal" if is_bare_frame(index, finding, pair.match) \
        else FEW_EQUAL if is_small_likeness(finding, pair.match, decisions) else ""
    if reason:
        finding.add_note(DOUBT_NOTE.format(reason))
    return not reason


# ---- small functions that are copies whole ----
def short_pair(index, own, other):
    pair = with_template(index, compare(index, own, other), is_whole=True)
    pair.is_short = True
    return pair


def short_findings(index, hierarchy, probes, findings, before, files, with_unused):
    """The equal functions the search is silent about because one shared function would save little."""
    if CORE.is_silent_rule(SHORT_RULE, SHORT_HINT):
        return []
    told = collections.defaultdict(set)   # id of a function -> the findings that name it
    for number, finding in enumerate(findings):
        for entry in (*finding.members, *(entry for entry, _line in finding.further), *(entry for pair in finding.parts for entry in (pair.own, pair.other))):
            told[id(entry)].add(number)

    def is_old(own, other):
        units = (before.unit(own), before.unit(other)) if before is not None else (None, None)
        return None not in units and units[0] is not units[1] and tree_numbers(units[0].steps)[2] == tree_numbers(units[1].steps)[2]
    pairs = [short_pair(index, own, other) for own, other in short_pairs(index, hierarchy, probes, told, is_old)]
    pairs = [pair for pair in pairs if pair.match.region is not None and not pair.match.whole.holes]
    new = set() if before is None else {id(entry) for pair in pairs for entry in (pair.own, pair.other) if before.unit(entry) is None}
    pairs = [turned(index, pair) if is_told_there(pair, new, files) else pair for pair in pairs]
    found = module_findings(function_findings(index, hierarchy, pairs, new, before and before.base, findings))   # several of the same two files are one
    found = [finding for finding in found if finding.sub_rule != "module-copy" or not is_written_by_a_program((finding.pair.own.file, finding.pair.other.file))]
    little = {id(finding) for finding in found if all(is_little(pair.own) for pair in finding.parts)}
    if CORE.is_silent_rule(SHORT_HINT):
        found = [finding for finding in found if id(finding) not in little]
    is_asked = with_unused and before is not None   # of a whole project the rules of unused code ask it for every function: twice would be a fiftieth of the review
    if is_asked:
        expect_files((), {entry.short_name for finding in found for entry in finding.members})
    for finding in found:
        sides = unused_sides(finding, hierarchy) if is_asked and stands_alone(finding) else ()
        if any(sides):
            finding.fix = advice_for_unused(finding.fix, sides)
        elif finding.sub_rule != "module-copy" and are_registered_apart(finding.pair.own, finding.pair.other):
            finding.fix = "keep one function under the decorators of both; where the decorator takes one only, let both call one function"
        finding.sub_rule, finding.level = "short-copy-hint" if id(finding) in little else "short-copy", LIKELY
    return found


# ---- old copies the branch has nothing to do with ----
def mark_of(entry):
    return entry.file, entry.name, entry.key


def old_group_count(index, base):
    """How many findings of the whole project are about code this branch does not touch; None when nobody has listed them:
    to compare all functions with each other takes longer than a review may. What came into the project since then
    (the base moved on) is compared alone and added."""
    known = read_groups(index)
    if known is None:
        return None
    functions, groups = known
    touched = {id(entry) for entry in changed_entries(index, base)}
    fresh = [entry for entry in index.entries if id(entry) not in touched and mark_of(entry) not in functions]
    if len(fresh) > MAXIMUM_FRESH_FUNCTIONS:
        return None
    if fresh:
        found = sure_groups(find_copies(index, probes=fresh)[0])
        groups = [group for group in groups if not any(set(group) <= set(other) for other in found)] + found
        write_groups(index, functions.union(map(mark_of, fresh)), groups)
    here = {(entry.file, entry.name) for entry in index.entries}
    untouched = {mark_of(entry) for entry in index.entries if id(entry) not in touched}

    def is_old(group):   # a function the branch deleted leaves the others as they are
        left = [mark for mark in group if mark[:2] in here]
        return len(left) >= 2 and untouched.issuperset(left)
    return sum(map(is_old, groups))


def groups_path(index):
    return index.cache_path and index.cache_path + "-groups"


def groups_key(index):
    return [index.cache_key()]


def read_groups(index):
    """(marks of all functions of the last search of the whole project, the marks of each finding), None without one."""
    try:
        with open(groups_path(index) or "", encoding="utf-8") as groups_file:
            kept = json.load(groups_file)
        if kept["key"] != groups_key(index):
            return None
        return {tuple(mark) for mark in kept["functions"]}, [[tuple(mark) for mark in group] for group in kept["groups"]]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def sure_groups(findings):
    """The functions of each finding that a review tells: the levels below are off by default."""
    return [sorted({mark_of(entry) for entry in finding.members}) for finding in findings if finding.level == SURE]


def keep_groups(index, findings):
    """The findings of the whole project, for the count of the older ones in a review."""
    write_groups(index, {mark_of(entry) for entry in index.entries}, sure_groups(findings))


def write_groups(index, functions, groups):
    path = groups_path(index)
    if not path or index.uncompared:   # a list with holes would be a wrong count in every review after this one
        return
    temporary_path = "{}.{}.tmp".format(path, os.getpid())
    try:
        with open(temporary_path, "w", encoding="utf-8") as groups_file:
            json.dump({"key": groups_key(index), "functions": sorted(functions), "groups": groups}, groups_file)
        os.replace(temporary_path, path)
    except OSError:
        if os.path.exists(temporary_path):
            os.remove(temporary_path)


def old_groups_notes(indexes, base):
    """What the review leaves out: copies in code the branch does not touch, and how to list them."""
    counts = [old_group_count(index, base) for index in indexes]
    command = checks_command() + " clones ."
    if None in counts:
        return ["copies in code this branch does not touch are not in this report, to list and count them: " + command]
    count = sum(counts)
    return ["{} older group{} of copies in code this branch does not touch, to list them: {}".format(
        count, "" if count == 1 else "s", command)] if count else []


def weak_notes(indexes, base, project="."):
    """The copies of the branch, or of the whole project (base None), that are not told because they share little work of their
    own or have no common place, and how to list them."""
    count = sum(len(index.weak) + len(index.doubted) for index in indexes)
    return ["{} further similar pair{} of less weight, to list {}: {} clones {}{} --weak".format(
        count, "" if count == 1 else "s", "it" if count == 1 else "them", checks_command(), shlex.quote(project), "" if base is None else " --changed " + shlex.quote(base))] if count else []


def cut_notes(count, project="."):
    """What strongest_likely() left out and how to see it."""
    return ["{} more likely cop{} below the {} strongest, to see {}: {} clones {} --weak, or a review of one folder with --path".format(
        count, "y" if count == 1 else "ies", MOST_LIKELY, "it" if count == 1 else "them", checks_command(), shlex.quote(project))] if count else []


def is_told_there(pair, new, files):
    """Is the finding to stand at the other function? At the new one of two; else at the one that can call the other."""
    if files is not None and pair.other.file not in files:
        return False
    if (id(pair.own) in new) != (id(pair.other) in new):
        return id(pair.other) in new
    return not can_be_called(pair.own, pair.other) and can_be_called(pair.other, pair.own)


def turned(index, pair):
    """The same pair told at the other function; as it is when the template of the other way round is a worse one (of two
    alignments with the same gain each way takes another)."""
    if pair.is_rewritten:
        return rewritten_pair(index, pair.other, pair.own)
    if pair.is_short:
        return short_pair(index, pair.other, pair.own)
    other_way = with_template(index, compare(index, pair.other, pair.own))
    other_way.is_alone, other_way.level = pair.is_alone, pair.level
    return other_way if pair.level > LIKELY and other_way.match.region is not None or is_reported(other_way, index.language.are_tests, pair.is_alone) else pair


def names_of(pairs):
    """Both functions of each pair, in both orders."""
    names = {(pair.own.file, pair.own.name, pair.other.file, pair.other.name) for pair in pairs}
    return names | {(other_file, other_name, file, name) for file, name, other_file, other_name in names}


def without_nested(pairs):
    """Two outer functions that are copies tell it for the functions inside them, when they are copies as sure as these."""
    told = [pair for pair in pairs if pair.is_alone]   # one that is kept only for its class tells nothing itself
    outer = {level: names_of([pair for pair in told if pair.level >= level]) for level in LEVELS}

    def is_told(pair):
        own_parts, other_parts = pair.own.name.split("."), pair.other.name.split(".")
        return any((pair.own.file, ".".join(own_parts[:own]), pair.other.file, ".".join(other_parts[:other])) in outer[pair.level]
                   for own in range(1, len(own_parts) + 1) for other in range(1, len(other_parts) + 1)
                   if own < len(own_parts) or other < len(other_parts))
    return [pair for pair in pairs if not is_told(pair)]


class PythonFiles:
    """Front end of a language: what the search asks for."""
    name, endings, are_tests = "python", (".py",), False

    @staticmethod
    def read(path):
        tree = CORE.parsed_repository_file(path)   # the other checks read the same tree
        if tree is None:
            with open(path, "rb") as source_file:
                tree = ast.parse(source_file.read())   # says what is wrong
        return units_of(tree, path), classes_of(tree)

    @staticmethod
    def read_text(text, path):
        """The same for another version of the file."""
        try:
            tree = parse_source(text)
        except (SyntaxError, ValueError, RecursionError):
            return [], []
        return units_of(tree, path), classes_of(tree)


class PythonTests(PythonFiles):
    """Tests are compared with tests, and only on request: a test may say all it does in one place."""
    name, are_tests = "python-tests", True


class ScriptFiles:
    """JavaScript and TypeScript, read by tree-sitter."""
    are_tests = False
    WRITTEN_BY_A_TOOL = re.compile(r"(?:^|/)(?:__generated/|generated\.[cm]?[jt]sx?$)")
    # a test may say all it does in one place
    leaves_out = classmethod(lambda cls, path: (CORE.TEST_HELP_PATTERN.search(path) or cls.WRITTEN_BY_A_TOOL.search(path)) is not None)
    name, endings = "script", (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts")
    missing = staticmethod(missing_packages)

    @classmethod
    def read(cls, path):
        with open(path, "rb") as source_file:
            return cls.read_text(source_file.read(), path)

    @staticmethod
    def read_text(text, path):
        from raccode.clones import script   # needs the packages, so only for a project with such files
        source = text.encode("utf-8") if isinstance(text, str) else text
        if script.is_made_by_a_tool(source):
            return [], []
        tree = script.parse_script(path, source)
        return script.units_of(tree, path), script.classes_of(tree) if hasattr(script, "classes_of") else []


LANGUAGES = (PythonFiles, ScriptFiles)


def read_part():
    """A program of clones/index.py, read_by_many: the files on its input, their features into the file it is given."""
    language_name, part = sys.argv[1:3]
    language = next(one for one in LANGUAGES if one.name == language_name)
    Index(json.load(sys.stdin), language, part, is_part=True)


def untracked_files():
    return set((CORE.run_git(["ls-files", "-z", "--others", "--exclude-standard"]) or "").split("\0")) - {""}


def generated_files(files):
    """Files the project itself says a program writes: by .gitattributes (linguist-generated: such files are folded in a
    review) or by the list a generator of clients keeps next to them. Their copies are gone with the next run."""
    if not files:
        return set()
    told = subprocess.run(["git", "check-attr", "-z", "--stdin", "linguist-generated"], input="\0".join(files) + "\0",
                          capture_output=True, text=True, encoding="utf-8", errors="surrogateescape").stdout.split("\0")
    found = {path for path, value in zip(told[::3], told[2::3]) if value in ("set", "true")}
    for path in (CORE.run_git(["ls-files", "-z", "--", *GENERATED_LISTS]) or "").split("\0"):
        if path and os.path.isfile(path):
            root = os.path.dirname(os.path.dirname(path))
            found.update(os.path.normpath(os.path.join(root, line.strip())).replace(os.sep, "/")
                         for line in (CORE.read_text(path) or "").splitlines() if line.strip())
    return found.intersection(files)


def files_left_out(files, generated, with_tests):
    """(test files, "5 migrations, 2 a generated file": why the other source files of the project are not compared)"""
    tracked = set((CORE.run_git(["ls-files", "-z"]) or "").split("\0")) - {""}
    tests, reasons = [], collections.Counter(["a generated file"] * len(generated))
    for path in sorted((tracked | untracked_files()).difference(files)):
        if not path.endswith(PythonFiles.endings) or not os.path.isfile(path):
            continue
        reason = CORE.skipped_path_reason(path) or ("excluded by the settings of the project" if CORE.is_excluded(path) else "")
        if not reason and CORE.is_test_file(path):
            tests.append(path)
            reason = "" if with_tests else "tests (--tests)"
        elif not reason:
            reason = "migrations" if CORE.MIGRATION_FILE_PATTERN.search(path) else "names or kinds of files the checks leave out"
        reasons.update([reason] if reason else [])
    return tests, ", ".join("{} {}".format(count, reason) for reason, count in reasons.most_common())


def project_indexes(cache_path=None, with_tests=False, with_left_out=True, maximum_read=None, code_files=None):
    """(an Index for every language the project has files of, notes on what is not compared). with_left_out: also a note on
    files left out on purpose. maximum_read: no Index when the features of more files than that are to be read anew."""
    files = [path for path in (CORE.list_repository_code_files() if code_files is None else code_files) if not CORE.is_excluded(path)]
    indexes, notes, tests, left_out = [], [], [], ""
    languages = (*LANGUAGES, *([PythonTests] if with_tests else []))
    generated = generated_files([path for path in files if any(path.endswith(language.endings) for language in languages)])
    if with_left_out or with_tests:
        tests, left_out = files_left_out(files, generated, with_tests)
    for language in languages:
        own_files = [path for path in (tests if language.are_tests else files)
                     if path.endswith(language.endings) and not path.endswith(".d.ts") and path not in generated
                     and not (hasattr(language, "leaves_out") and language.leaves_out(path))]
        missing = language.missing() if own_files and hasattr(language, "missing") else []
        if missing:
            notes.append("not checked: {} {} files, not installed: {}".format(len(own_files), language.name, ", ".join(missing)))
        elif own_files:
            index = Index(own_files, language, cache_path and "{}-{}".format(cache_path, language.name), maximum_read)
            if not index.is_unread:
                indexes.append(index)
    return indexes, notes + (["not compared on purpose: " + left_out] if left_out else [])


def uncompared_notes(index):
    """What the budget left out, with the two files that have most of it."""
    count = sum(index.uncompared.values())
    if not count:
        return []
    files, most = index.uncompared.most_common(1)[0]
    return ["not checked for copies: {} pairs of functions, {} of them between {}: so many functions that are nearly equal "
            "take too long. A program wrote the files? Leave them out with REVIEW_GENERATED_PATTERNS".format(
                count, most, " and ".join(dict.fromkeys(files)))]


def failure_notes(index, shown=None):
    """The files whose functions are not compared and why, with what helps; shown: so many of them by name."""
    failures = sorted(index.failures.items())
    if not failures:
        return uncompared_notes(index)
    version = "" if index.language.name == "script" else " by Python {}.{} (one of a newer version may need a newer Python)".format(
        *sys.version_info[:2])
    more = len(failures) - len(failures[:shown])
    return ["not checked for copies: {} file{} that cannot be read{}: {}{}".format(
        len(failures), "" if len(failures) == 1 else "s", version, "; ".join(
            "{}, {}".format(path, reason) for path, reason in failures[:shown]), "; and {} more".format(more) if more else ""),
            *uncompared_notes(index)]


def default_cache_path():
    finished = subprocess.run(["git", "rev-parse", "--git-path", "raccode-clones"], capture_output=True, text=True)
    return finished.stdout.strip() if finished.returncode == 0 else None


def changed_lines(base):
    """File -> its lines the branch wrote, and for lines it took away the one before the gap: a function is changed by
    that too."""
    changed = collections.defaultdict(set)
    for hunk in hunks(CORE.read_git(["diff", "--no-color", "--no-ext-diff", "-U0", "--no-renames", "--diff-filter=d", base])):
        if hunk.path is not None:
            changed[hunk.path].update(range(hunk.first, hunk.first + max(hunk.count, 1)))
    return changed


def changed_entries(index, base):
    """Functions with a line changed since the base commit (git diff and untracked files)."""
    if base not in index.changed:
        lines, untracked = changed_lines(base), untracked_files()
        index.changed[base] = [entry for entry in index.entries if entry.file in untracked or any(
            entry.line <= line <= entry.end_line for line in lines.get(entry.file, ()))]
    return index.changed[base]


def main(arguments=None):
    parser = argparse.ArgumentParser(prog="raccode clones", description="Functions and classes of a project that do the same work.")
    parser.add_argument("project")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--candidates", action="store_true", help="with --json: every compared pair, not only the reported ones")
    parser.add_argument("--changed", metavar="BASE", help="only what the branch changed since this commit made a copy")
    parser.add_argument("--weak", action="store_true", help="only the similar pairs that are not told: equal code hardly worth one function, then the others, the nearest to the limit first")
    parser.add_argument("--tests", action="store_true", help="also copies among the tests")
    parser.add_argument("--scripts", action="store_true", help=argparse.SUPPRESS)   # they are compared without it too
    parser.add_argument("--no-cache", action="store_true")
    parser.add_argument("--cache", help="file of the kept features (default: in the git folder of the project)")
    parser.add_argument("--output", metavar="FILE", help="write the report to this file, in UTF-8")
    options = parser.parse_args(arguments)
    if not options.output:
        return report_or_reason(options)
    with report_to(report_place(parser, options.output)):
        return report_or_reason(options)


def report_or_reason(options):
    try:
        return report_copies(options)
    except CORE.GitFailed as error:
        print("Copies: NOT SEARCHED: {}".format(error), file=sys.stderr if options.json else sys.stdout)
        return NOT_CHECKED_EXIT_CODE


def report_copies(options):
    os.chdir(options.project)
    if options.changed is not None:   # what came to the base after the branch left it is not the work of the branch
        asked, (base, taken) = options.changed, CORE.find_base_commit(options.changed)
        options.changed = base or asked
        CORE.fetch_old_contents(base)
        for text in CORE.first_things_to_say(asked, base, taken, CORE.files_not_here(base) if base else (), option="--changed"):
            print(ATTENTION + text, file=sys.stderr if options.json else sys.stdout)
    indexes, notes = project_indexes(None if options.no_cache else options.cache or default_cache_path(), options.tests)
    records = []
    for index in indexes:
        findings, pairs = find_copies(index, options.changed)
        notes[:0] = failure_notes(index)
        if options.changed is None:
            keep_groups(index, findings)   # the sure ones: --weak changes nothing in them
        cut = []
        if options.changed is None and not options.json:
            findings, cut = strongest_likely(findings)
        if options.weak:
            add_risks(index, Hierarchy(index), index.doubted + index.weak, compared)
            findings, pairs = index.doubted + cut + index.weak, []
        else:
            notes.extend(cut_notes(len(cut), options.project))
        if not options.json:
            for finding in findings:
                print(finding.text(is_full=True))
            continue
        records.extend(dict(finding.record(), reported=True) for finding in findings)
        records.extend(dict(Finding(pair, "pair", "", "").record(), reported=True) for pair in pairs)
        if options.candidates:
            known = {(id(pair.own), id(pair.other)) for pair in pairs}
            probes = index.entries if options.changed is None else changed_entries(index, options.changed)
            records.extend(dict(Finding(pair, "candidate", "", "").record(), reported=False)
                           for pair in compared_pairs(index, probes, True) if (id(pair.own), id(pair.other)) not in known
                           and pair.match.region)
    if indexes and not options.json and not options.weak:
        notes.extend(weak_notes(indexes, options.changed, options.project))
        if options.changed is not None:
            notes.extend(old_groups_notes(indexes, options.changed))
    for note in notes:
        print(note, file=sys.stderr if options.json else sys.stdout)
    if options.json:
        json.dump(records, sys.stdout, ensure_ascii=False, indent=1)
        print()
