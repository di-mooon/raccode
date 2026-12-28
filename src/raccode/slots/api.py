"""Literals that repeat a named constant of the project, proven by the slot they stand in.

The slot (slots/places.py) of a literal has a declared set of names (choices of a field, an enum as the type), or the project already writes these
names in the same slot at another place. Equal values alone prove nothing: 30 seconds and 30 rows are different things.

    python -m raccode.slots <project> [--json <file>]     every finding of the project, for measurements"""
import ast
import collections
import itertools
import re

from raccode.model.base import FUNCTION_NODES, Record, all_nodes, last_part
from raccode.model.imports import import_possible
from raccode.slots.index import ProjectIndex
from raccode.slots.memory import LAST_TREES, Allowance, Budget, own_model
from raccode.slots.names import STANDARD_TEXTS, PlaceNames, distinct, is_specific, says_vocabulary, telling, words_of
from raccode.slots.places import Places, Slot
from raccode.slots.vocabulary import Vocabularies, is_ansible_module, is_frozen, literal_of, value_key

# Places where the code decides by the value or hands it to a call; keys, rows and parts of a longer text are data
DECIDING_FORMS = {"compare", "membership", "case", "lookup", "keyword", "positional", "return"}
COMPARING_FORMS = {"compare", "membership", "case", "lookup"}
DEFAULT_WORDS = {"default", "def", "initial", "fallback"}   # DEFAULT_MODE = "replace" says what is taken without a choice, not what the word means
MAXIMUM_CALLS = 20
WORD = re.compile(r"[A-Za-z_]\w*")
FEW_WORDS = 200   # so many are looked for one by one before all words of a file are read
PASSED_ON = {"default", "fallback"}   # parameters that take what the caller asks for otherwise: get_env(name, default)
COMMON_NUMBERS = {-1, 0, 1, 2, 100}
DECLARED = {"declared", "flow", "field-name"}
PROVEN_BY_USE = {"constant", "constant-flow", "member", "member-flow"}
MEDIA_TYPE = re.compile(r"(application|audio|font|image|multipart|text|video)/[\w.+*-]+$")
SENTENCE = 20   # characters of a text with a space that two people do not write by chance
DATE_FORMAT = re.compile(r"%[-#]?[YymdHMSIpjbBaAfzZ]")
FORMAT = re.compile(r"%[a-zA-Z(]|\{[^}]*\}|://")   # "{} of {}", an address
SCRIPT = re.compile(r"""(?m)^if __name__ == ["']__main__["']""")


def calls_of(name, text):
    """The places where the name stands right before a parenthesis, not as the end of a longer name."""
    return re.finditer(r"(?<!\w){}\(".format(re.escape(name)), text)


class Match(Record):
    """A literal that has a name. proof: declared (the slot is declared with the names), constant (the same constant stands in this slot elsewhere),
    member (another name of the vocabulary does). constants: what to write. evidence: [(file, line)] of the slot with the names."""
    __slots__ = ("file", "line", "node", "value", "slot", "form", "proof", "vocabulary", "constants", "evidence", "siblings", "others", "words", "written", "place_name", "distance", "rivals")


class ConstantSlots:
    def __init__(self, model, budget=None, allowance=None):
        self.allowance = allowance or Allowance()
        self._whole, self.model = model, own_model(model)
        self._imports = own_model(model, LAST_TREES)   # the way of an import leads through hundreds of files, each is looked at once
        self._budget = budget or Budget()
        self.vocabularies = Vocabularies(self)
        self.places = Places(self.vocabularies)
        self.names = PlaceNames(self.places)
        self.index = ProjectIndex(self)
        self._uses, self._flows, self._imported, self._seldom, self._settings = {}, {}, {}, {}, None

    # ---- passes over the project ----
    def survey(self, asked=None):
        """Learn at once what the answers about these files need, letting the trees go on the way. asked: {file: its lines, None for all of them};
        None for the whole project. Without it every answer is the same, but each one goes over the project again."""
        if asked is None:
            for file in self.allowance.within(self.model.files, "constants", self.text):
                self.index.read(file)
                self.vocabularies.collect(file)
                self.relax()
            self.index.is_complete = True
            values = self.index.used_values()
        else:
            values = sorted({value for file, lines in asked.items() for value in self.literals(file, lines)}, key=repr)   # the order of a set changes from run to run
            self.index.ask(values)
        found = {}
        for value in values:
            if self.allowance.is_over():
                break
            for constant in self.vocabularies.with_value(value):
                vocabulary = self.vocabularies.of_constant(constant)
                if vocabulary is not None:
                    found[vocabulary.key] = vocabulary
            self.relax()
        self._find_uses(found.values())
        return values

    def text(self, file):
        """For a pass over the project: a method of the model itself would keep the model alive until the pass ends."""
        return self.model.source(file)

    def literals(self, file, lines=None):
        """Texts and numbers a file writes on the lines."""
        tree = self.model.tree(file) if not is_frozen(self.model, file) else None
        values = {literal_of(node) for node in all_nodes(tree) if isinstance(node, (ast.Constant, ast.UnaryOp)) and (lines is None or node.lineno in lines)} if tree is not None else set()
        return {value for value in values if value is not None and value != "" and (isinstance(value, str) or value not in COMMON_NUMBERS)}

    def relax(self):
        """Between two files: let the trees go when they are too many. No node and no slot asked for before may be used after it."""
        if self._budget.is_spent():
            swallowers, answers = self.model._swallowers, self.model.types.answers()   # found by reading the whole project: the next model takes them over
            self.model, self._flows = None, {}
            self.places.let_go()
            self.names.let_go()
            self._budget.start_again()
            self.model = own_model(self._whole)   # after the collection: what is there then counts as staying, and a model that stays holds its trees
            self.model._swallowers = swallowers
            self.model.types.take_answers(answers)

    # ---- where the names of a vocabulary are used ----
    def uses(self, vocabulary):
        """{slot key: {constant key: [(file, line)]}} of the places that write the names of the vocabulary."""
        if vocabulary.key not in self._uses:
            self._find_uses([vocabulary], False)
        return self._uses[vocabulary.key]

    def _find_uses(self, vocabularies, may_relax=True):
        """One pass over the project for the uses of many vocabularies."""
        wanted, holders, by_word = {}, {}, {}
        for vocabulary in vocabularies:
            if vocabulary.key in self._uses:
                continue
            self._uses[vocabulary.key] = {}
            constants = [item for items in vocabulary.members.values() for item in items]
            wanted[vocabulary.key] = {last_part(item.name) for item in constants} | ({last_part(vocabulary.name)} if vocabulary.kind == "class" else set())
            for item in constants:
                holders.setdefault(item.key, []).append(vocabulary.key)
            for word in [last_part(vocabulary.name)] if vocabulary.is_enum else {last_part(item.name) for item in constants}:   # the members of an enum are common words
                by_word.setdefault(word, []).append(vocabulary.key)
        for file in self.allowance.within(self.model.files, "uses", self.text) if wanted else ():
            if is_frozen(self.model, file):
                continue
            text = self.model.source(file)
            if len(by_word) < FEW_WORDS and not any(word in text for word in by_word):
                continue
            names = set()
            for word in by_word.keys() & set(WORD.findall(text)):
                for key in by_word[word]:
                    names |= wanted[key]
            if names:
                self._read_uses(file, names, holders)
            if may_relax:
                self.relax()

    def _read_uses(self, file, names, holders):
        """In a function of its own: a variable that still names a place of the file would keep the whole model alive when it is let go after the file."""
        for node in self._names_among(file, names):
            constant = self.vocabularies.constant_at(node, file)
            if constant is None or constant.key not in holders:
                continue
            is_description = self._is_description(node, constant, file)
            for place in self.places.of_value(node, file):
                for key in holders[constant.key] if place.slot.how == "key" or not is_description else ():
                    self._uses[key].setdefault(place.slot.key, {}).setdefault(constant.key, []).append((file, node.lineno))

    def _is_description(self, node, constant, file):
        """In the list of a class or module that says what its own names are: CHOICES = [Choice(GREEN, "Green", color=GREEN)] says nothing about the color of other choices."""
        if constant.file != file:
            return False
        parents, frames = self.places.parents(file), self.model.frames(node, file)
        while node in parents and not isinstance(node, ast.stmt):
            node = parents[node]
        return isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(node.value, (ast.List, ast.Tuple, ast.Dict, ast.Set)) and not (
            frames and isinstance(frames[-1].node, FUNCTION_NODES))

    def _names_among(self, file, names):
        """The whole dotted names a file reads with one of the names in them: Status.PAID once, not Status apart."""
        pending = [self.model.tree(file)]
        while pending:
            node = pending.pop()
            if isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Load):
                parts, inner = set(), node
                while isinstance(inner, ast.Attribute):
                    parts.add(inner.attr)
                    inner = inner.value
                if isinstance(inner, ast.Name):
                    if inner.id in names or not parts.isdisjoint(names):
                        yield node
                    continue
            if node is not None:
                pending.extend(ast.iter_child_nodes(node))

    # ---- slots a value goes to or comes from ----
    def connected(self, slot):
        """Slots that hold the same value as a parameter: what the function does with it, what its callers pass."""
        if slot.key in self._flows:
            return self._flows[slot.key]
        found = self._flows[slot.key] = []
        if slot.how == "parameter" and slot.node is not None:
            info = self.model.function_info(slot.node, slot.file)
            name = slot.key[-1]
            for node in ast.walk(slot.node):
                if isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Load):
                    here = self.places.of_expression(node, slot.file)
                    if here is not None and here.key == slot.key:
                        found.extend(place.slot for place in self.places.of_value(node, slot.file) if place.form != "key")
            for site in self.model.callers(info) if info is not None and self._is_seldom(info.name) else ():
                if is_frozen(self.model, site.file):
                    continue
                for argument, which in [(item, index) for index, item in enumerate(site.node.args)] + [(word.value, word.arg) for word in site.node.keywords if word.arg]:
                    if literal_of(argument) is None and any(target.key == slot.key for target, _form in self.places.of_argument(site.node, which, site.file, False)):
                        passed = self.places.of_expression(argument, site.file)
                        if passed is not None:
                            found.append(passed)
        elif slot.how == "variable" and slot.node is not None:
            name = slot.key[-1]
            for node in ast.walk(slot.node):
                if isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Load):
                    found.extend(place.slot for place in self.places.of_value(node, slot.file) if place.form != "key")
                elif isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == name for target in node.targets):
                    source = self.places.of_expression(node.value, slot.file)
                    if source is not None:
                        found.append(source)
        return found

    def _is_seldom(self, name):
        """Every call with a common name (get, save, run) needs the type of its receiver; what they pass proves nothing new about the parameter."""
        if name not in self._seldom:
            places = (place for file in self.model.files_with(name) for place in calls_of(name, self.model.source(file)))
            self._seldom[name] = sum(1 for _place in itertools.islice(places, MAXIMUM_CALLS + 1)) <= MAXIMUM_CALLS
        return self._seldom[name]

    # ---- literals ----
    def matches(self, file, lines=None):
        """[Match] of the literals of a file, on the given lines only."""
        tree = self.model.tree(file)
        if tree is None or is_frozen(self.model, file):
            return []
        found, skipped = [], set()
        for node in all_nodes(tree):
            if isinstance(node, ast.UnaryOp):
                skipped.add(node.operand)
            if node in skipped or lines is not None and getattr(node, "lineno", None) not in lines:
                continue
            value = literal_of(node)
            if value is None or value == "" or (isinstance(value, str) or self.index.is_complete) and not self.vocabularies.with_value(value):
                continue
            match = self.match(node, value, file)
            if match is not None:
                found.append(match)
        return found

    def match(self, node, value, file):
        if self.places.is_literal_typed(node, file):
            return None
        found = self.by_slot(node, value, file)
        return found if found is not None else self.by_name(node, value, file)

    def by_name(self, node, value, file):
        """No proof from the slot. beside: the same expression is compared with a name of the vocabulary; name: the place is called like the vocabulary;
        inclusion: every literal written for the place is a member of it."""
        places = self.places.of_value(node, file)
        if any(place.slot.literal_type or place.slot.vocabulary is not None or place.slot.how == "library" for place in places) or self.names.names_something_else(node, file):
            return None
        beside = {}
        for constant in self.names.beside(node, file):
            vocabulary = self.vocabularies.of_constant(constant)
            if vocabulary is not None:
                beside[vocabulary.key] = vocabulary
        for vocabulary in beside.values():
            if vocabulary.find(value) and value not in COMMON_NUMBERS:   # days <= 0 next to days < MINIMUM_DAYS
                return self._named(node, value, file, None, "compare", "beside", vocabulary, vocabulary.find(value)[0])
        if not isinstance(value, str):
            return None
        name, siblings, form = self.names.around(node, file)
        written = distinct(siblings) | {value_key(value)}
        found = []
        for constant in self.vocabularies.with_value(value):
            vocabulary = self.vocabularies.of_constant(constant)
            if vocabulary is None or constant.file == file and constant.line == node.lineno:
                continue
            words = says_vocabulary(name, constant, vocabulary) if name else 0
            if form in COMPARING_FORMS and DEFAULT_WORDS & set(words_of(last_part(constant.name))):
                continue
            inside = len(telling(written)) if written <= vocabulary.values else 0
            distance = 0 if constant.file == file else 1 if constant.file in self.imported_files(file) else 2 if constant.file.rpartition("/")[0] == file.rpartition("/")[0] else 3
            found.append((words, inside, -distance, vocabulary.is_enum, -len(vocabulary.members), vocabulary, constant))
        if not found:
            return None
        words, inside, distance, _enum, _size, vocabulary, constant = max(found, key=lambda item: item[:5])
        if not words and inside < 2 and not is_specific(value) or words < 2 and value in STANDARD_TEXTS:
            return None
        rivals = {frozenset(item[5].values) for item in found if (item[0], item[1]) == (words, inside)}
        match = self._named(node, value, file, name, form, "name" if words else "inclusion" if inside >= 2 else "value", vocabulary, constant)
        match.words, match.written, match.distance, match.rivals = words, inside, -distance, len(rivals)
        return match

    def tier(self, match):
        """Which group of evidence a match belongs to; every group is measured and switched on apart."""
        proof = match.proof
        if proof in PROVEN_BY_USE and self._by_chance(match) or proof not in DECLARED and self._of_another_program(match):
            return proof + "-chance"
        if proof == "name" and self._means_something_else(match):
            return proof + "-other"
        if proof == "name":
            return "name" if match.words >= 2 else "name-near" if self._is_near(match) and match.written else "name-far"
        if proof == "inclusion":
            return "inclusion" if match.written >= 3 else "pair-near" if self._is_near(match) else "pair-far"
        if proof == "value":
            if match.form not in DECIDING_FORMS or self._is_setting(match):
                return "value-other"
            return ("value-near" if self._is_near(match) else "value-far") + ("" if match.form in COMPARING_FORMS else "-argument")
        return proof

    def _means_something_else(self, match):
        """The place has the name of the vocabulary, but the constant is not what it means, or the file cannot take it."""
        constant = match.constants[0]
        if MEDIA_TYPE.match(match.value) or self._is_outside(match) or not self._is_used_under(match):
            return True
        return self.names.is_name_of_member(match.node, match.file) or self.names.is_the_attribute_itself(match.node, match.file, constant) \
            or constant.file != match.file and match.file in self.imported_files(constant.file) and constant.file not in self.imported_files(match.file)

    def _is_used_under(self, match):
        """One word (source, status) belongs to many vocabularies: the project has to write names of this one under the same word somewhere. Two words say it themselves."""
        own = words_of(match.place_name)
        if len(own) >= 2:
            return True
        used = [words_of(str(key[-1])) for key in self.uses(match.vocabulary)]
        return any(words and (words[-len(own):] == own or own[-len(words):] == words) for words in used)

    def _is_outside(self, match):
        """A program next to the product that drives or checks it by plain text: it takes nothing from the folder of the constant."""
        top = match.constants[0].file.split("/")[0]
        if match.file.split("/")[0] != top:
            return not any(file.split("/")[0] == top for file in self.imported_files(match.file))
        return SCRIPT.search(self.model.source(match.file)) is not None and not self.imported_files(match.file) - {match.file}

    def _is_at_hand(self, match):
        """The file defines the constant, takes names from its module already or lies next to it."""
        constant = match.constants[0].file
        return constant == match.file or constant.rpartition("/")[0] == match.file.rpartition("/")[0] or constant in self.imported_files(match.file)

    def _by_chance(self, match):
        """The place belongs to a library: strptime(text, "%Y-%m-%d"), add_argument(default="fast"), request.POST["next"]. Two parts of a project put the same text there for
        reasons of their own, unless the constant is at hand or nobody writes the text by chance."""
        if match.form == "return" and (match.vocabulary.kind == "single" or DEFAULT_WORDS & set(words_of(last_part(match.constants[0].name)))):
            return True   # UNSCORED_SEVERITY = "Medium" is one reason for the answer; `return "Medium"` a few lines below has another one
        if not match.slot.of_library:
            return False
        if not isinstance(match.value, str) or DATE_FORMAT.search(match.value):
            return not match.vocabulary.is_enum   # two forms take a date the same way without knowing of each other
        if self._is_at_hand(match):
            return False
        return not is_specific(match.value) if match.slot.how == "key" else FORMAT.search(match.value) is not None or not (len(match.value) >= SENTENCE and " " in match.value)

    def _of_another_program(self, match):
        """A constant nobody can be expected to import: of a script or a command that is started by itself, or a single attribute of a class that does something else
        (a view, a client) and is unknown to the file. Several names with one first word (TYPE_PCI, TYPE_USB) are a set the class offers to others."""
        constant = match.constants[0]
        if constant.file == match.file or constant.is_enum or constant.file in self.imported_files(match.file):
            return False
        if SCRIPT.search(self.model.source(constant.file)) or "/management/commands/" in constant.file:
            return True
        info = self.model.class_by_name(*constant.owner[:2]) if constant.owner is not None and match.vocabulary.kind == "single" else None
        return info is not None and any(not name.startswith("__") for name in info.own_methods)

    def name_to_write(self, match):
        """Status.PAID, or Status.PAID.value where a member of a plain enum would not be equal to the text."""
        constant = match.constants[0]
        if not constant.needs_value:
            return constant.name
        if match.evidence:   # as the project writes it in this place already
            file, line = match.evidence[0]
            takes_member = last_part(constant.name.rpartition(".")[0]) + "." in self._line(file, line) and ".value" not in self._line(file, line)
        else:   # the type of the place is the enum; choices= and a plain text hold the values
            place = match.slot if match.proof == "declared" else next((slot for slot in self.connected(match.slot) if slot.vocabulary is match.vocabulary), None) \
                if match.proof == "flow" else None
            takes_member = place is not None and not (place.how == "field" and place.node is not None and any(
                isinstance(item, ast.keyword) and item.arg == "choices" for item in ast.walk(place.node)))
        return constant.name if takes_member else constant.name + ".value"

    def _line(self, file, line):
        lines = self.model.source(file).split("\n")
        return lines[line - 1] if line <= len(lines) else ""

    def _is_near(self, match):
        """The only vocabulary with the value, and the file defines it or already takes names from its module."""
        return match.distance <= 1 and match.rivals == 1

    def _is_setting(self, match):
        """A default of a Django setting: code reads it through django.conf.settings, the file is not to be imported."""
        return match.constants[0].file in self.settings_files()

    def settings_files(self):
        if self._settings is None:
            self._settings = set(self.model.django.settings_files)
        return self._settings

    @staticmethod
    def _named(node, value, file, name, form, proof, vocabulary, constant):
        return Match(file=file, line=node.lineno, node=node, value=value, slot=Slot(key=("name", name), label=str(name), how="name"), form=form, proof=proof, vocabulary=vocabulary,
                     constants=[constant], evidence=[], siblings=0, others=0, place_name=name)

    def import_possible(self, source, target):
        return import_possible(self._imports, source, target)

    def imported_files(self, file):
        """Files of the project the module takes names from, at any level of its code."""
        if file not in self._imported:
            found = self._imported[file] = set()
            tree = self.model.tree(file)
            for node in all_nodes(tree) if tree is not None else ():
                names = [(node.module or "", alias.name, node.level) for alias in node.names] if isinstance(node, ast.ImportFrom) else [
                    (alias.name, None, 0) for alias in node.names] if isinstance(node, ast.Import) else []
                for module, name, level in names:
                    definition = self.model.imported(file, module, name, level) if name != "*" else None
                    if definition is not None and definition.file:
                        found.add(definition.file)
            for package in [item for item in found if item.endswith("/__init__.py") and item != file]:   # from shop import models; models.Order
                found.update(self.imported_files(package))
        return self._imported[file]

    def by_slot(self, node, value, file):
        for place in self.places.of_value(node, file):
            slot = place.slot
            if slot.literal_type:
                continue
            if slot.how == "argument" and (value in STANDARD_TEXTS or not isinstance(value, str)):
                continue   # methods=["GET"], timeout=60: the library gives these values their meaning, not a name of the project
            made = dict(file=file, line=node.lineno, node=node, value=value, slot=slot, form=place.form)
            declared = self._declared(slot, value, node.lineno)
            if declared is not None:
                vocabulary, proof = declared
                return Match(proof=proof, vocabulary=vocabulary, constants=vocabulary.find(value), evidence=[], siblings=0, others=0, **made)
            named = self._called_like_field(slot, value)
            if named is not None:
                return Match(proof="field-name", vocabulary=named[0], constants=[named[1]], evidence=[], siblings=0, others=0, **made)
            best = self._proven(slot, value, file, node.lineno) if value not in COMMON_NUMBERS and not (slot.how == "parameter" and slot.key[-1] in PASSED_ON) else None
            if best is not None and (isinstance(value, str) or best["vocabulary"].is_enum) and not (
                    place.form in COMPARING_FORMS and DEFAULT_WORDS & set(words_of(last_part(best["constants"][0].name)))) and not (
                    slot.how == "argument" and not is_specific(value) and not best["vocabulary"].is_enum):
                return Match(**made, **best)
        return None

    def _declared(self, slot, value, line):
        if slot.vocabulary is not None:
            return (slot.vocabulary, "declared") if slot.vocabulary.find(value) else None
        if slot.how == "variable" and slot.node is not None and self._has_own_words(slot, line):
            return None
        for other in self.connected(slot):
            if other.vocabulary is not None and other.vocabulary.find(value) and value not in COMMON_NUMBERS:
                return other.vocabulary, "flow"
        return None

    def _has_own_words(self, slot, line):
        """The variable holds words of another set than the one it ends in: it is a parameter typed with Literal[...], or a later
        line translates it, state = STATES.get(state, State.NEW)."""
        name, function = slot.key[-1], slot.node
        arguments = [*function.args.posonlyargs, *function.args.args, *function.args.kwonlyargs]
        if any(self.places.is_typed_with_literal(argument.annotation, slot.file) for argument in arguments if argument.arg == name):
            return True
        for node in ast.walk(function):
            if isinstance(node, ast.Assign) and node.lineno > line and any(isinstance(target, ast.Name) and target.id == name for target in node.targets):
                for part in ast.walk(node.value):
                    key = part.slice if isinstance(part, ast.Subscript) else part.args[0] if isinstance(part, ast.Call) \
                        and isinstance(part.func, ast.Attribute) and part.func.attr == "get" and part.args else None
                    if isinstance(key, ast.Name) and key.id == name:
                        return True
        return False

    def _called_like_field(self, slot, value):
        """(vocabulary, constant) of an enum called like the class and its field: OrderStatus for the field status of Order."""
        if isinstance(value, str):
            for place in [slot] + self.connected(slot):
                if place.owner is None or not place.owner[0] or place is not slot and place.owner[1] != slot.key[-1]:
                    continue   # another field that merely passes through the same parameter says nothing about its name
                words = words_of(place.owner[0]) + words_of(place.owner[1])
                for constant in self.vocabularies.with_value(value):
                    vocabulary = self.vocabularies.of_constant(constant)
                    if vocabulary is not None and vocabulary.is_enum and words in (words_of(last_part(vocabulary.name)), tuple(
                            word for part in vocabulary.name.split(".") for word in words_of(part))):
                        return vocabulary, constant
        return None

    def _proven(self, slot, value, file, line):
        """The constant with this value the project writes in the slot, or in a slot the value goes to."""
        keys, found = [slot.key], []
        keys += [other.key for other in self.connected(slot)]
        for constant in self.vocabularies.with_value(value):
            vocabulary = self.vocabularies.of_constant(constant)
            if vocabulary is None:
                continue
            uses = self.uses(vocabulary)
            for position, key in enumerate(keys):
                names = uses.get(key)
                if not names:
                    continue
                same = names.get(constant.key, [])
                if not same and isinstance(value, str) and not any(map(str.isalpha, value)):   # "2.35" of another call with a named version
                    continue
                siblings = [place for name, places in names.items() if name != constant.key for place in places]
                found.append((bool(same), position == 0, len(same) + len(siblings), dict(
                    proof=("constant" if same else "member") + ("" if position == 0 else "-flow"), vocabulary=vocabulary, constants=[constant], evidence=(same + siblings)[:3],
                    siblings=len(siblings), others=len(same))))
        return max(found, key=lambda item: item[:3])[3] if found else None


def importable(slots, match):
    """(True, False or None: not known; the reason) for the constant that the file of the literal can use best."""
    if is_ansible_module(slots.model.source(match.file)):
        return (True, None) if match.constants[0].file == match.file else (False, "ansible module")
    answers = []
    for item in match.constants:
        if item.file != match.file and any(part.startswith("_") for part in item.name.split(".")) and last_part(item.name) not in slots.model.source(match.file):
            answers.append((False, "private"))
            continue
        found = slots.import_possible(match.file, item.file)
        if item.file == match.file or found.reason in ("cycle", "unknown", "registry", None) and item.file in slots.imported_files(match.file):   # the file does it already
            answers.append((True, None))
        else:
            answers.append((found.possible, found.reason))
    return max(answers, key=lambda item: (item[0] is True, item[0] is None))


def as_row(slots, match):
    count = collections.Counter(item.file for item in match.constants)
    return dict(file=match.file, line=match.line, column=match.node.col_offset, value=match.value, slot=match.slot.label, key=list(map(str, match.slot.key)), how=match.slot.how, form=match.form,
                proof=match.proof, tier=slots.tier(match), vocabulary=match.vocabulary.name, kind=match.vocabulary.kind, is_enum=match.vocabulary.is_enum, members=len(match.vocabulary.members),
                constant=match.constants[0].name, constant_file=match.constants[0].file, constant_line=match.constants[0].line, evidence=match.evidence,
                same=match.others, siblings=match.siblings, owners=len({item.owner or item.key for item in slots.vocabularies.with_value(match.value)}),
                importable=importable(slots, match)[0], reason=importable(slots, match)[1], copies=sum(count.values()), words=match.words, written=match.written, distance=match.distance, rivals=match.rivals, name_in_file=last_part(match.vocabulary.name if match.vocabulary.kind == 'class' else match.constants[0].name) in slots.model.source(match.file), outside=len(distinct(slots.names.around(match.node, match.file)[1]) - match.vocabulary.values))
