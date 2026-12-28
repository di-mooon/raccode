"""One value under two names: enums the project defines twice; a collection written out although it has a name.
Part of the search for repeated constants (slots/api.py)."""
import ast
import os
import re

from raccode.model.base import Record, all_nodes, dotted_text, last_part
from raccode.slots.index import collection_key, order_of
from raccode.slots.names import telling, words_of
from raccode.slots.one_fact import NOT_THE_PRODUCT
from raccode.slots.vocabulary import GENERATED_TEXT, is_ansible_module, is_frozen, literal_of

MINIMUM_PLACES = 3       # the same list without any name
MINIMUM_WRITTEN = 4      # a list without a name that repeats a named one
MINIMUM_ENUM_MEMBERS = 3
CONVENTION_FILES = 5     # a name that every module of a kind declares (VERSION, DOCUMENTATION) is no copy
VERSIONED = re.compile(r"_v\d+\.py$")
WORDS_OF_COLLECTIONS = frozenset("""allowed supported valid known all type types kind kinds value values name names key keys field fields item items param params option options list set order level levels
    class classes format formats extension extensions ext suffix suffixes state states status statuses active terminal""".split())   # what any collection of texts is called
SAMPLE_SCRIPT = re.compile(r"(?:^|[/_-])(?:demo|example|sample|seed|mockup)[^/]*\.py$", re.IGNORECASE)     # scripts/demo-data.py: made-up rows
HEAD_WITH_A_LICENSE = 3000                   # "auto generated, do not edit" stands below the licence


class Twin(Record):
    """kind: enum, enum-other (its class has another name), written (a collection without a name that has one elsewhere),
    list (the same collection written several times, no name anywhere; same_name: at least three places in the same order)."""
    __slots__ = ("kind", "file", "line", "name", "other_file", "other_line", "other_name", "value", "same_name", "size", "same_slot")


class Twins:
    def __init__(self, slots):
        self.slots, self.vocabularies = slots, slots.vocabularies
        self._scripts, self._nested, self._programs, self._named = {}, {}, {}, {}

    @property
    def model(self):
        return self.slots.model

    def _may_share(self, one, other):
        """One of the two files can take the name from the other, or both can take it from a third place of the same package."""
        if one == other:
            return True
        if self._is_read_by_name(one) or self._is_read_by_name(other) or self._is_parallel(one, other) or any(is_ansible_module(self.model.source(file)) for file in (one, other)):
            return False
        answers = [self.slots.import_possible(one, other), self.slots.import_possible(other, one)]
        return any(item.possible for item in answers) or any(item.reason == "cycle" for item in answers) and not any(
            item.reason in ("package", "name", "test", "registry") for item in answers)

    def _is_read_by_name(self, file):
        """A framework reads each name of the file: settings, and the formats of a language (FORMAT_MODULE_PATH of Django)."""
        return file in self.slots.settings_files() or file.rpartition("/")[2] in ("settings.py", "formats.py")

    @staticmethod
    def _is_parallel(one, other):
        """analyzer/linux/lib/constants.py and analyzer/windows/lib/constants.py: two trees built alike, each delivered alone."""
        return one.split("/")[-2:] == other.split("/")[-2:] and one.count("/") > 1

    def _is_script(self, file):
        """A program of its own: nothing should be imported from it."""
        if file not in self._scripts:
            text = self.model.source(file)
            self._scripts[file] = text.startswith("#!") or 'if __name__ == "__main__"' in text or "if __name__ == '__main__'" in text
        return self._scripts[file]

    # ---- pairs ----
    def of_file(self, file, lines=None):
        """[Twin] of the enums the file defines and of the collections it writes out."""
        if is_frozen(self.model, file):
            return []
        return self._enums(file, lines) + self._written(file, lines)

    def _enums(self, file, lines):
        found = []
        for info in [self.model.class_by_name(file, name) for name in self.vocabularies.classes_in(file)]:
            if lines is not None and not any(line in lines for line in range(info.line, info.line + 60)):
                continue
            own = self.vocabularies.of_class(info)
            if own is None or not own.is_enum or len(own.members) < 2:
                continue
            if self._is_nested_convention(own):
                continue
            for other in self._same_members(own):
                if other.key != own.key and self._may_share(file, other.file):
                    same_name = words_of(last_part(own.name)) == words_of(last_part(other.name))
                    if same_name or len(telling(own.values)) >= MINIMUM_ENUM_MEMBERS:
                        found.append(Twin(kind="enum" if same_name else "enum-other", file=file, line=info.line, name=own.name, other_file=other.file, other_line=other.key[3], other_name=other.name,
                                          value=", ".join(sorted(str(item[1]) for item in own.values))[:160], same_name=same_name, size=len(own.members)))
        return found

    def _is_nested_convention(self, vocabulary):
        """Every class of a kind has such an enum inside, most of them with members of their own: Scopes of each permission."""
        outer, _dot, name = vocabulary.name.rpartition(".")
        if not outer:
            return False
        if name not in self._nested:
            found = [self.vocabularies.of_class(self.model.class_by_name(file, item)) for file in self.model.files for item in self.vocabularies.classes_in(file) if item.endswith("." + name)]
            self._nested[name] = [frozenset(item.values) for item in found if item is not None]
        members = self._nested[name]
        return len(members) >= CONVENTION_FILES and members.count(frozenset(vocabulary.values)) * 2 < len(members)

    def _same_members(self, vocabulary):
        first = next(iter(vocabulary.members.values()))[0]
        for constant in self.vocabularies.with_value(first.value):
            if constant.is_enum:
                other = self.vocabularies.of_constant(constant)
                if other is not None and other.values == vocabulary.values:
                    yield other

    @staticmethod
    def _is_own_layout(node, statement, parents, file):
        """Equal lists that say different things: a setting of a class (list_editable of two admins), the answers a command takes (choices=), the words of a command line,
        sample data."""
        if NOT_THE_PRODUCT.search(file) or any(isinstance(literal_of(item), str) and literal_of(item).startswith("-") for item in node.elts):
            return True
        target = statement.targets[0] if isinstance(statement, ast.Assign) else getattr(statement, "target", None)
        return isinstance(parents.get(node), ast.keyword) and parents[node].arg == "choices" \
            or isinstance(parents.get(statement), ast.ClassDef) and not (isinstance(target, ast.Name) and target.id.isupper())

    @staticmethod
    def _tells_of_its_function(node, parents):
        """Timer(steps=["setup", "train", "save"]) with start("setup") and start("train") below: the list names the parts of this function, another one has steps of its own."""
        function = node
        while function in parents and not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function = parents[function]
        values, own = {literal_of(item) for item in node.elts}, {id(item) for item in node.elts}
        used = {part.value for part in ast.walk(function) if isinstance(part, ast.Constant) and id(part) not in own and part.value in values} if isinstance(
            function, (ast.FunctionDef, ast.AsyncFunctionDef)) and isinstance(parents.get(node), ast.keyword) else set()
        return len(used) * 2 >= len(values)

    def _in_one_order(self, node, places):
        """The places that write the values in the order of this one, no copy of the module for another version among them (scoring.py, scoring_v3.py). The same values in another
        order were chosen for a question of their own: which columns a form shows, which keys are looked up."""
        written = [literal_of(item) for item in node.elts]
        found = []
        for file, line in places:
            tree = self.model.tree(file)
            for other in all_nodes(tree) if tree is not None and not VERSIONED.search(file) else ():
                if isinstance(other, (ast.Tuple, ast.List, ast.Set)) and other.lineno == line and [literal_of(item) for item in other.elts] == written:
                    found.append((file, line))
                    break
        return found

    def _written(self, file, lines):
        """if state in ("failed", "canceled", "error") where FINAL_STATES holds the same texts."""
        tree, found = self.model.tree(file), []
        parents = self.slots.places.parents(file)
        for node in all_nodes(tree) if tree is not None else ():
            if not isinstance(node, (ast.Tuple, ast.List, ast.Set)) or lines is not None and node.lineno not in lines or len(node.elts) < MINIMUM_WRITTEN \
                    or not isinstance(getattr(node, "ctx", ast.Load()), ast.Load):
                continue
            key = collection_key(node)
            if key is None or key[0] != "set" or len(telling(key[1])) < MINIMUM_WRITTEN or self.slots.names.names_something_else(node.elts[0], file):
                continue
            statement = node
            while statement in parents and not isinstance(statement, ast.stmt):
                statement = parents[statement]
            order = None if isinstance(parents.get(node), ast.Compare) or isinstance(parents.get(node), ast.keyword) and (parents[node].arg or "").endswith("__in") else order_of(node)
            defined = [item for item in self.slots.index.with_key("collection", key) if order is None or item.order == order]   # a frozenset cannot give the order of the rows
            names = [item for item in defined if item.file == file or not self._is_script(item.file)]
            if not names and self._is_own_layout(node, statement, parents, file):
                continue
            if not names:
                places = self.slots.index.lists_like(key)
                others = [place for place in places if place != (file, node.lineno)]
                if len(places) >= MINIMUM_PLACES and len({place[0] for place in places}) > 1 and others and not is_ansible_module(self.model.source(file)):
                    alike = self._in_one_order(node, others)
                    is_copied = len(alike) >= MINIMUM_PLACES - 1 and any(place[0] != file and self._are_one_program(file, place[0]) for place in alike) \
                        and any(len(item[1]) > 2 for item in key[1]) and not self._has_a_name(key) \
                        and not SAMPLE_SCRIPT.search(file) and not GENERATED_TEXT.search(self.model.source(file)[:HEAD_WITH_A_LICENSE]) \
                        and not self._tells_of_its_function(node, parents)   # A, B, C, D: the letters of an answer never grow
                    asked = [place for place in others if not VERSIONED.search(place[0]) and self._is_asked(node, file, place)]
                    is_asked = bool(asked) and self._is_membership(node, parents) and any(len(item[1]) > 2 for item in key[1]) and not self._has_a_name(key)
                    others = sorted(asked, key=lambda place: place[0] == file) if is_asked else sorted(alike, key=lambda place: place[0] == file) if is_copied else others
                    places = [(file, node.lineno), *others]
                    found.append(Twin(kind="list", file=file, line=node.lineno, name=None, other_file=others[0][0], other_line=others[0][1], other_name="{} places".format(len(places)),
                                      value=", ".join(sorted(str(item[1]) for item in key[1]))[:160], same_name=is_copied, same_slot=is_asked, size=len(key[1])))
            elif not any((item.file, item.line) == (file, statement.lineno) for item in names):
                for name, other_file, line in [(item.name, item.file, item.line) for item in defined]:
                    if other_file != file and (not self.slots.import_possible(file, other_file).possible or is_ansible_module(self.model.source(file))):
                        continue
                    found.append(Twin(kind="written", file=file, line=node.lineno, name=None, other_file=other_file, other_line=line, other_name=name,
                                      value=", ".join(sorted(str(item[1]) for item in key[1]))[:160], same_name=self._is_of_the_subject(node, file, name, parents), size=len(key[1])))
        return found

    @staticmethod
    def _is_membership(node, parents):
        """state in ("failed", "lost"), path.endswith((".jpg", ".png")): the list decides what is let through."""
        above = parents.get(node)
        while isinstance(above, ast.Call) and last_part(dotted_text(above.func) or "") in ("frozenset", "set", "tuple", "list"):
            node, above = above, parents.get(above)
        return isinstance(above, ast.Compare) and any(isinstance(sign, (ast.In, ast.NotIn)) and one is node for sign, one in zip(above.ops, above.comparators)) \
            or isinstance(above, ast.Call) and isinstance(above.func, ast.Attribute) and above.func.attr in ("startswith", "endswith") and node in above.args

    def _is_asked(self, node, file, place):
        """The other place asks the same question of its own value."""
        other_file, line = place
        if not self._are_one_program(file, other_file) and file != other_file:
            return False
        tree, key = self.model.tree(other_file), collection_key(node)
        parents = self.slots.places.parents(other_file) if tree is not None else {}
        return any(isinstance(other, (ast.Tuple, ast.List, ast.Set)) and other.lineno == line and collection_key(other) == key and self._is_membership(other, parents)
                   for other in (all_nodes(tree) if tree is not None else ()))

    def _are_one_program(self, one, other):
        """Both modules take something from the project, or one takes from the other: two scripts that stand alone have no place for a common name."""
        if self._program_of(one) != self._program_of(other):
            return False
        ours, theirs = self.slots.imported_files(one), self.slots.imported_files(other)
        return bool(ours) and bool(theirs) or other in ours or one in theirs

    def _program_of(self, file):
        """The nearest folder that is built or installed on its own: services/mail with a Dockerfile takes nothing from services/web."""
        folder = file.rpartition("/")[0]
        if folder not in self._programs:
            above = folder
            while above and not any(os.path.exists(above + "/" + name) for name in ("Dockerfile", "pyproject.toml", "setup.py", "requirements.txt")):
                above = above.rpartition("/")[0]
            self._programs[folder] = above
        return self._programs[folder]

    def _has_a_name(self, key):
        """An enum, choices, Literal[...] or a longer constant of the project holds all the values: the list needs no new name, the old one is to be used."""
        if key not in self._named:
            values = {item[1] for item in key[1]}
            files = set.intersection(*(set(self.slots.index.files_with(item[1])) for item in key[1]))
            self._named[key] = any(values <= {part.value for part in ast.walk(node) if isinstance(part, ast.Constant) and isinstance(part.value, str)}
                                   for file in sorted(files) if not NOT_THE_PRODUCT.search(file) and self.model.tree(file) is not None
                                   for node in all_nodes(self.model.tree(file)) if self._gives_a_name(node))
        return self._named[key]

    @staticmethod
    def _gives_a_name(node):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            return node.value is not None and any(isinstance(one, ast.Name) and one.id.isupper() for one in targets)
        if isinstance(node, ast.ClassDef):
            return any("Choices" in base or "Enum" in base for base in map(ast.unparse, node.bases))
        return isinstance(node, ast.Subscript) and last_part(dotted_text(node.value) or "") == "Literal"

    def _is_of_the_subject(self, node, file, name, parents):
        """The function (or the path of its module) speaks of what the name speaks of: REFERENCE_SUFFIXES says which files may be a reference, a function that never says
        "reference" asks something else of the same four texts. A table of the module is data of its own."""
        function = node
        while function in parents and not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function = parents[function]
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return False
        near = (file + "\n" + "\n".join(self.model.source(file).split("\n")[function.lineno - 1:function.end_lineno])).lower()
        return all(word.rstrip("s") in near for word in words_of(last_part(name)) if word not in WORDS_OF_COLLECTIONS)
