"""Findings of the search for repeated constants in the form of a review: which evidence is shown, one finding for a line, the text of the advice.

    rules = ConstantRules(ConstantSlots(ProjectModel(root)))
    rules.survey({"shop/views.py": {12, 13}})
    for finding in rules.of_file("shop/views.py", {12, 13}): ...

lines: the changed lines, None for the whole file. The new code is compared with the whole project either way."""
import ast

from raccode.clones.meaning import module_of
from raccode.facts import SCRIPT_FOLDER_PATTERN
from raccode.model.base import Record, last_part
from raccode.slots.api import DEFAULT_WORDS, SCRIPT, importable
from raccode.slots.habit import Habit
from raccode.slots.names import words_of
from raccode.slots.one_fact import OneFact
from raccode.slots.repeated import UnnamedValues
from raccode.slots.twins import Twins
from raccode.slots.vocabulary import is_frozen

# Evidence that names the constant: each is a finding where the project writes the names as a rule (habit.py); the first three are one without it
SHOWN_TIERS = {"declared", "flow", "field-name", "constant", "constant-flow", "member", "member-flow", "beside", "name", "inclusion", "pair-near", "name-near",
               "value-near"}
SUB_RULES = {"declared": "declared-field", "flow": "passed-value", "field-name": "declared-field"}
MAXIMUM_PLACES = 3
BY_NAME = "; the project writes the names in {} places, the texts in {}"
LINES_OF_TABLE = 3   # more lines of one statement with names of the same vocabulary are a table: one finding
MISSED_STEPS = {"constants": "the constants of {} files were not read", "uses": "the places of the names in {} files were not read",
                "places": "texts without a name were not counted in {} files", "files": "{} files were not compared"}


class ConstantFinding(Record):
    __slots__ = ("code", "sub_rule", "file", "line", "message", "fix")


RULES_OF_TWINS = {"written": ("USE_EXISTING_CONSTANT/near-collection",),
                  "list": ("UNNAMED_VALUE/list", "UNNAMED_VALUE/list-in-order", "UNNAMED_VALUE/list-asked")}


class ConstantRules:
    """is_silent(rule id): nobody would see its findings, so what serves it alone is not searched."""

    def __init__(self, slots, with_waiting=False, is_silent=lambda rule_id: False):
        self.slots, self.twins, self.unnamed, self.one_fact, self.habit = slots, Twins(slots), UnnamedValues(slots), OneFact(slots), None
        self.habit = Habit(slots, self.one_fact)
        self._said = set()   # (field, value) without a name that were reported
        self.named_lines = set()   # (file, line) whose value has a name, reported or not
        self.kinds = {kind for kind, rule_ids in RULES_OF_TWINS.items() if not all(map(is_silent, rule_ids))} | ({"enum"} if with_waiting else set())   # an enum defined twice: right so far, too few findings read
        self.finds_facts = not is_silent("DUPLICATE_CONSTANT/one-fact")
        self.finds_unnamed = not (is_silent("UNNAMED_VALUE/field") and is_silent("UNNAMED_VALUE/field-set-and-asked"))

    def survey(self, asked=None):
        """Before the first of_file(): what all asked files need, see ConstantSlots.survey()."""
        values = self.slots.survey(asked)
        if self.finds_unnamed:
            self.unnamed.survey(values, asked)

    def of_files(self, asked):
        """(file, findings) of the files, {file: lines, None for all}, as many as the search may read."""
        for file in self.slots.allowance.within(asked, "files", self.slots.text):
            yield file, self.of_file(file, asked[file])

    def missed(self):
        """What was too much, for the report; empty when everything was compared."""
        missed = self.slots.allowance.missed
        parts = [text.format(len(set(missed[step]))) for step, text in MISSED_STEPS.items() if missed.get(step)]
        reason = "the search stopped after {} s".format(self.slots.allowance.seconds) if self.slots.allowance.is_stopped else "too much text for one search, the files nearest to the change were read"
        return "repeated constants: {}: {}{}".format(reason, "; ".join(parts), " (the first one: {})".format(missed["files"][0]) if missed.get("files") else "") if parts else ""

    def of_file(self, file, lines=None):
        self.slots.relax()
        found = self.existing(file, lines) + (self.duplicates(file, lines) if self.kinds or self.finds_facts else [])
        if not self.finds_unnamed or "constants" in self.slots.allowance.missed:
            return sorted(found, key=lambda item: (item.line, item.code))   # a name may stand in a file that was not read
        taken = {finding.line for finding in found}
        return sorted(found + [item for item in self.unnamed_values(file, lines) if item.line not in taken and (file, item.line) not in self.named_lines], key=lambda item: (item.line, item.code))

    # ---- a literal that has a name ----
    def existing(self, file, lines=None):
        by_line = {}
        for match in self.slots.matches(file, lines):
            if self.slots.tier(match) in SHOWN_TIERS and importable(self.slots, match)[0] and not (
                    SUB_RULES.get(self.slots.tier(match)) == "declared-field" and self.habit.is_no_exception(match)):
                by_line.setdefault(match.line, []).append(match)
        found = []
        for line, matches, others in self._tables(file, by_line):
            self.named_lines.add((file, line))
            counts = next(filter(None, (self.habit.count(match.vocabulary, match.value, match.constants[0], file, match.node) for match in matches
                                        if SUB_RULES.get(self.slots.tier(match)) != "declared-field")), None)
            sub_rule = "written-by-name" if counts else SUB_RULES.get(self.slots.tier(matches[0]))
            if sub_rule is None:
                continue   # the place alone does not prove that the constant is meant
            parts = list(dict.fromkeys("{!r} is {} ({}:{}){}".format(match.value, self.slots.name_to_write(match), match.constants[0].file, match.constants[0].line, self._reason(match))
                                       for match in matches))
            more = "; {} more lines of this statement, up to line {}, write texts of {} too".format(len(others), others[-1], matches[0].vocabulary.title) if others else ""
            found.append(ConstantFinding(code="USE_EXISTING_CONSTANT", sub_rule=sub_rule, file=file, line=line,
                                         message="; ".join(parts) + more + (BY_NAME.format(*counts) if counts else "") + ".",
                                         fix="move the constant to a module both files can use and use it in both" if all(map(self._is_local, matches)) else "use the constant"))
        return found

    def _is_run_alone(self, file):
        return SCRIPT_FOLDER_PATTERN.search(file) is not None or SCRIPT.search(self.slots.model.source(file)) is not None

    def _is_kept_whole(self, file, twin):
        """A public name whose collection no code changes, or one of this module: what is written out can be replaced by it."""
        module = module_of(twin.other_file)
        name = twin.other_name.split(".")[0]
        return not self._is_run_alone(file) and (file == twin.other_file or not last_part(twin.other_name).startswith("_")) \
            and (module is None or name not in module.changed)

    def _is_near_name(self, file, twins):
        """The values have one name, in this file, in its folder or a folder around: two parts far from each other hold equal lists for reasons of their own. DEFAULT_TYPES says
        what is taken without a choice, not which values there are. The place speaks of the subject of the name."""
        folder, others = file.rpartition("/")[0], {twin.other_file.rpartition("/")[0] for twin in twins}
        return all(self._is_kept_whole(file, twin) and twin.same_name for twin in twins) and len({last_part(twin.other_name) for twin in twins}) == 1 \
            and not DEFAULT_WORDS & set(words_of(last_part(twins[0].other_name))) and all(folder == other or other and folder.startswith(other + "/") for other in others)

    def _tables(self, file, by_line):
        """(line, its matches, the other lines of the same table): a list of 200 rows with the same column is one piece of work, not 200."""
        parents, groups = self.slots.places.parents(file) if by_line else {}, {}
        for line in sorted(by_line):
            node = by_line[line][0].node
            while node in parents and not isinstance(node, ast.stmt):
                node = parents[node]
            groups.setdefault((node, by_line[line][0].vocabulary.key, len({match.vocabulary.key for match in by_line[line]}) > 1), []).append(line)
        for (_node, _key, is_mixed), lines in groups.items():
            if len(lines) <= LINES_OF_TABLE or is_mixed:
                yield from ((line, by_line[line], []) for line in lines)
            else:
                yield lines[0], by_line[lines[0]], lines[1:]

    def _is_local(self, match):
        """A module constant that only its own module uses, one of several parts next to each other (a driver, a view): the others do not import it from there."""
        constant = match.constants[0]
        return bool(match.evidence) and constant.owner is None and constant.file != match.file and match.others + match.siblings <= len(match.evidence) \
            and all(place[0] == constant.file for place in match.evidence) and constant.file not in self.slots.imported_files(match.file)

    def _reason(self, match):
        """Why the value means the constant here."""
        tier, vocabulary = self.slots.tier(match), match.vocabulary.title
        if tier in ("declared", "flow"):
            return ": {} takes its values from {}".format(match.slot.label, vocabulary)
        if tier == "field-name":
            return ": {} and {} mean the same".format(match.slot.label, vocabulary)
        if match.evidence:
            place = match.evidence[0]
            return ": {} gets {} in {}:{}".format(match.slot.label, "it" if tier.startswith("constant") else "another one of " + vocabulary, place[0], place[1])
        if tier == "beside":
            return ": the same expression is compared with {} in this file".format(vocabulary)
        if tier in ("inclusion", "pair-near"):
            return ": all {} texts this value is compared with are in {}".format(match.written, vocabulary)
        return ""

    # ---- a constant that exists already ----
    def duplicates(self, file, lines=None):
        by_line = {}
        for twin in self.twins.of_file(file, lines):
            if twin.kind in self.kinds:
                by_line.setdefault(twin.line, []).append(twin)
        proven = {finding.line: finding for finding in self._facts(file, lines)} if self.finds_facts else {}
        return list(proven.values()) + [found for line, twins in by_line.items() if line not in proven for found in self._of_twins(file, line, twins)]

    def _facts(self, file, lines):
        """The constants another module of the program states too."""
        for item in self.slots.index.defined(file) if not is_frozen(self.slots.model, file) else ():
            if lines is None or item.line in lines:
                others = self.one_fact.of(item, self.slots.index.with_key(item.kind, item.key, file) + ([] if self.slots.index.is_complete or item.kind != "number" else [
                    other for path in self.slots.model.files_with(item.name) if path.rpartition("/")[0] != file.rpartition("/")[0]
                    for other in self.slots.index.defined(path) if other.key == item.key]))   # a number is looked for in the folder of the file only
                if others:
                    yield ConstantFinding(code="DUPLICATE_CONSTANT", sub_rule="one-fact", file=file, line=item.line, fix="keep one of them and import it; if the imports would form a cycle, move it to a module both can import",
                                          message="{} states the same as {}.".format(item.name, ", ".join("{} ({}:{})".format(other.name, other.file, other.line) for other in others[:MAXIMUM_PLACES])))

    def _of_twins(self, file, line, twins):
        first = twins[0]
        places = ", ".join("{} ({}:{})".format(twin.other_name, twin.other_file, twin.other_line) for twin in twins[:MAXIMUM_PLACES])
        if first.kind == "written":
            self.named_lines.add((file, line))
            if self._is_near_name(file, twins):
                yield ConstantFinding(code="USE_EXISTING_CONSTANT", sub_rule="near-collection", file=file, line=line, message="the same {} values have a name: {}.".format(first.size, places),
                                      fix="use the named collection")
        elif first.kind == "enum":
            yield ConstantFinding(code="DUPLICATE_CONSTANT", sub_rule="enum", file=file, line=line, message="{} has the same members as {}.".format(first.name, places),
                                  fix="keep one of them and import it; if the imports would form a cycle, move it to a module both can use")
        else:
            yield ConstantFinding(code="UNNAMED_VALUE", sub_rule="list-asked" if first.same_slot else "list-in-order" if first.same_name else "list", file=file, line=line, fix="give the list one name and use it in every place",
                                  message="the same {} values are written in {}, also in {}:{}.".format(first.size, first.other_name, first.other_file, first.other_line))

    # ---- a value without a name ----
    def unnamed_values(self, file, lines=None):
        """One finding for a value of a field in the whole review: its first line. The message says how many places there are."""
        found = []
        for item in self.unnamed.of_file(file, lines):
            if (item.slot.key, item.value) in self._said:
                continue
            self._said.add((item.slot.key, item.value))
            others = ["{}:{}".format(*place) for place in item.places if place[0] != file][:MAXIMUM_PLACES]
            found.append(ConstantFinding(code="UNNAMED_VALUE", sub_rule="field-set-and-asked" if item.is_set else "field", file=file, line=item.line, fix="declare the values of the field once (an enum, TextChoices) and use the names",
                                         message="{!r} for the {} is written in {} places of {} files, also in {}; it has no name.".format(
                                             item.value, item.slot.label, len(item.places), len({place[0] for place in item.places}), ", ".join(others))))
        return found
