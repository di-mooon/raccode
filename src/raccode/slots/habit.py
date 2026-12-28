"""How the project itself writes the values of a vocabulary: by the names or as texts. Part of the search for repeated constants (slots/api.py).

An equal text alone proves nothing, and where most places write the text nobody changes one of them. Where the names are the rule, a text is the exception: the place that
is forgotten when the constant changes."""
import ast

from raccode.facts import ONE_OFF_SCRIPT_PATH_PATTERN, SCRIPT_FOLDER_PATTERN
from raccode.model.base import last_part
from raccode.slots.names import is_specific, words_of
from raccode.slots.vocabulary import is_frozen

TEXTS_OF_A_HABIT = 5   # fewer texts are no habit
TEXTS_FOR_A_NAME = 7   # equal texts of other things are counted too, so the texts have to be many times the names
WRITTEN_AT_THE_FIELD = {"declared", "field-name"}   # proofs of a place that is declared with the vocabulary
PLACES_OF_A_RULE = 2   # one name is the default in the declaration of the field, or the first try
TEXTS_BESIDE_A_NAME = 2   # more texts than that for every name: the names are not how this field is written
NAMES_OF_COLUMNS = {"key", "field", "column", "header"}   # X_KEY = "x" is the name of a field, not a value a field holds


class Habit:
    def __init__(self, slots, one_fact):
        self.slots, self.one_fact = slots, one_fact
        self._kept, self._statements, self._ruled, self._folders = {}, {}, {}, {}

    def count(self, vocabulary, value, constant, file, node):
        """(places written with a name, with a text) when the names are the rule and the place means the constant; None when not. Numbers are left out: 128 is the
        length of many things."""
        if not isinstance(value, str) or SCRIPT_FOLDER_PATTERN.search(file) or not self.one_fact.go_together(file, constant.file):
            return None
        uses = self.slots.uses(vocabulary)
        if not any(uses.get(place.slot.key) for place in self.slots.places.of_value(node, file)) and not self._is_only_name(vocabulary, value, constant, file, node):
            return None
        named, plain = self._of(vocabulary)
        if len(named) <= len(plain) or file != constant.file and all(place[0] == constant.file for place in named):
            return None                     # a constant only its own module reads: nobody has decided to share it
        return len(named), len(plain)

    def is_no_exception(self, match):
        """One more text at this place is none: a script that is run by hand, a line inside the class that declares the values, a set of names nobody uses,
        a project that writes the texts, or a field that is seldom written with the names."""
        constant = match.constants[0]
        return ONE_OFF_SCRIPT_PATH_PATTERN.search(match.file) is not None or self._is_inside(match, constant) or self.is_text(match.vocabulary, constant) \
            or not self._is_new(constant) and self._is_text_of_folder(match) \
            or not constant.needs_value and not self._is_new(constant) and not self._is_field_of_names(match)   # a member of a plain enum is not equal to its text

    def _is_field_of_names(self, match):
        """The places that hold these values write the names, not only some other line of the project. Equal texts of other things are not counted here, so few places
        are enough to tell."""
        vocabulary, field = match.vocabulary, match.slot.key
        if "uses" in self.slots.allowance.missed:
            return True
        uses = self.slots.uses(vocabulary)
        for key in (None, field):      # all fields of the vocabulary; then this one alone: another field that is written as text says nothing about it
            # an enum is the type of the field (choices=, the hint): its default alone is enough; a number has to be written by name in this very field
            is_told = match.proof == "declared" and vocabulary.is_enum and (key == field or isinstance(match.constants[0].value, str))
            least = 1 if is_told else PLACES_OF_A_RULE
            if (vocabulary.key, key, least) not in self._ruled:
                names = {place for slot, by_constant in uses.items() if key in (None, slot) for places in by_constant.values() for place in places}
                self._ruled[vocabulary.key, key, least] = len(names) >= least and not self._has_more_texts(vocabulary, match.slot, len(names) * TEXTS_BESIDE_A_NAME, key)
            if self._ruled[vocabulary.key, key, least]:
                return True
        return False

    def _is_text_of_folder(self, match):
        """providers/post.py, providers/courier.py, ...: no file of the folder writes a name of the set, and enough of their lines write its texts at such fields."""
        folder, vocabulary = match.file.rpartition("/")[0], match.vocabulary
        if (vocabulary.key, folder) not in self._folders:
            named, _plain = self._of(vocabulary)
            self._folders[vocabulary.key, folder] = match.constants[0].file.rpartition("/")[0] != folder and all(place[0].rpartition("/")[0] != folder for place in named) \
                and self._has_more_texts(vocabulary, match.slot, TEXTS_OF_A_HABIT - 1, folder=folder)
        return self._folders[vocabulary.key, folder]

    def _has_more_texts(self, vocabulary, slot, most, field=None, folder=None):
        """More than so many lines write a value of the vocabulary as it is where one of its names belongs. The lines of the change under review are no habit yet."""
        texts, found = {item.value for items in vocabulary.members.values() for item in items if isinstance(item.value, str)}, 0
        files = {file for value in texts for file in self.slots.index.files_with(value)} if texts else self.slots.model.files_with(str(slot.key[-1]))   # a number stands in every file
        for file in sorted(file for file in files if folder is None or file.rpartition("/")[0] == folder):
            tree = self.slots.model.tree(file)
            if tree is None or is_frozen(self.slots.model, file):
                continue
            found += len({self._statement(node, file).lineno for node in ast.walk(tree) if isinstance(node, ast.Constant) and node.value != ""
                          and vocabulary.find(node.value) and not self._is_changed(file, node.lineno) and self._is_at_the_field(vocabulary, node, file, field)})   # a table of rows is one place
            if found > most:
                return True
        return False

    def _statement(self, node, file):
        parents = self.slots.places.parents(file)
        while node in parents and not isinstance(node, ast.stmt):
            node = parents[node]
        return node

    def _is_at_the_field(self, vocabulary, node, file, field=None):
        match = None if self.slots.places.is_literal_typed(node, file) else self.slots.by_slot(node, node.value, file)
        return match is not None and match.vocabulary.key == vocabulary.key and match.proof in WRITTEN_AT_THE_FIELD and field in (None, match.slot.key)

    def _is_inside(self, match, constant):
        """def category(self): if self.value in ("logout", ...) of the enum itself."""
        tree = self.slots.model.tree(match.file) if match.file == constant.file and match.vocabulary.kind == "class" else None
        return tree is not None and any(isinstance(node, ast.ClassDef) and node.name == last_part(match.vocabulary.name) and node.lineno <= constant.line <= node.end_lineno
                                        and node.lineno <= match.line <= node.end_lineno for node in ast.walk(tree))

    def is_text(self, vocabulary, constant):
        """The project writes these values as texts: the names are used by the module that declares them alone, or hardly ever. One more text is then no exception,
        and to write one name changes nothing; the author has to decide it for the whole set."""
        named, plain = self._of(vocabulary)
        if not named and not constant.needs_value and not self._is_new(constant):   # a member of a plain enum is not equal to its text
            return True
        if not self._outweighs(named, len(plain), constant):   # the cheap count of lines first
            return False
        if vocabulary.key not in self._statements:
            self._statements[vocabulary.key] = self._count_statements({item.value for items in vocabulary.members.values() for item in items if isinstance(item.value, str)}, plain)
        return self._outweighs(named, self._statements[vocabulary.key], constant)

    def _is_new(self, constant):
        """The change under review declares the name: who will use it is written now."""
        return self._is_changed(constant.file, constant.line)

    def _is_changed(self, file, line):
        change = self.slots.allowance.change
        return file in change and (change[file] is None or line in change[file])

    @staticmethod
    def _outweighs(named, texts, constant):
        return texts >= TEXTS_OF_A_HABIT and (len(named) * TEXTS_FOR_A_NAME < texts or all(place[0] == constant.file for place in named))

    def _count_statements(self, values, places):
        """A table of rows is one place, and where the type is Literal["paid"] nobody could write a name."""
        found = set()
        for file in {place[0] for place in places}:
            for node in ast.walk(self.slots.model.tree(file)):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in values and (file, node.lineno) in places and not self.slots.places.is_literal_typed(node, file):
                    found.add((file, self._statement(node, file).lineno))
        return len(found)

    def _is_only_name(self, vocabulary, value, constant, file, node):
        """The text means one thing in the project, and the place is no name of a field and not the constant itself (URL == "https://...")."""
        if not is_specific(value) or len(vocabulary.members) != 1 or not self._is_only_meaning(value):
            return False
        name = self.slots.names.around(node, file)[0]
        place, short = words_of(name or ""), last_part(constant.name)
        return name != short and not NAMES_OF_COLUMNS & set(place[-1:]) and not (NAMES_OF_COLUMNS & set(words_of(short)[-1:]) and place)

    def _is_only_meaning(self, value):
        """No other set of names of the project has the text."""
        found = (self.slots.vocabularies.of_constant(item) for item in self.slots.vocabularies.with_value(value))
        return len({frozenset(item.values) for item in found if item is not None}) == 1

    def _of(self, vocabulary):
        """({(file, line)} written with the names, the same with the texts); tests and the definitions themselves are not counted."""
        if vocabulary.key not in self._kept:
            constants = {item.key: item for items in vocabulary.members.values() for item in items}
            own = {(item.file, item.line) for item in constants.values()}
            self._kept[vocabulary.key] = self._named(vocabulary, constants, own), self._plain({item.value for item in constants.values() if isinstance(item.value, str)}, own)
        return self._kept[vocabulary.key]

    def _named(self, vocabulary, constants, own):
        shorts = {last_part(item.name) for item in constants.values()} | ({last_part(vocabulary.name)} if vocabulary.kind == "class" else set())
        asked = {last_part(vocabulary.name)} if vocabulary.is_enum else shorts
        found = set()
        for file in sorted({file for word in asked for file in self.slots.model.files_with(word)}):
            if is_frozen(self.slots.model, file):
                continue
            for node in self.slots._names_among(file, shorts):
                constant = self.slots.vocabularies.constant_at(node, file)
                if constant is not None and constant.key in constants and (file, node.lineno) not in own:
                    found.add((file, node.lineno))
        return found

    def _plain(self, values, own):
        found = set()
        for file in sorted({file for value in values for file in self.slots.index.files_with(value)}):
            tree = self.slots.model.tree(file) if not is_frozen(self.slots.model, file) else None
            for node in ast.walk(tree) if tree is not None else ():
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in values and (file, node.lineno) not in own:
                    found.add((file, node.lineno))
        return found
