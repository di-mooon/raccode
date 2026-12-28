"""One text written for the same field in several files, and no constant with it in the project: a vocabulary without names.
Linters count equal literals inside one module (WPS226) and compare with numbers (PLR2004); neither sees that the places mean one field.
Part of the search for repeated constants (slots/api.py)."""
import ast
import re

from raccode.model.base import FUNCTION_NODES, Record, all_nodes, dotted_text, last_part
from raccode.slots.names import ACTIONS, STANDARD_TEXTS, words_of
from raccode.slots.vocabulary import CHOICES, ENUM, is_frozen, literal_of, spelled

MINIMUM_PLACES = 3
MINIMUM_FILES = 2
MAXIMUM_TEXTS = 12   # of a collection that are looked up as values of the field
# The code decides something by the value there; a text that is only stored (a title, a description, a link) is data
DECIDING_FORMS = {"compare", "membership", "case", "lookup"}
SETTING_FORMS = {"assign", "keyword", "default", "declaration", "positional"}
# Fields that name one row or are free text: a name of a person or a code of a language is data, not a state of the program
OPEN_FIELDS = {"name", "code", "slug", "key", "id", "pk", "uuid", "identifier", "username", "email", "title", "label", "path", "url", "host", "hostname", "text", "description",
               "message", "content", "version", "codename", "app_label", "model", "created_by", "updated_by", "created", "filename", "basename", "acronym",
               "currency", "country", "language", "locale", "lang", "timezone", "namespace", "field", "column", "attribute"}
CELERY_STATES = {"PENDING", "RECEIVED", "STARTED", "SUCCESS", "FAILURE", "REVOKED", "REJECTED", "RETRY"}   # celery.states has the names
# Names a standard gives to a kind of file, of identifier or of checksum: everybody writes them, an enum of the project would only repeat the standard
NAMES_OF_STANDARDS = {"json", "xml", "csv", "tsv", "yaml", "yml", "toml", "html", "pdf", "zip", "tar", "gz", "svg", "png", "jpg", "jpeg", "gif", "webp", "tiff", "mp3", "mp4", "md",
                      "markdown", "txt", "xlsx", "docx", "epub", "doi", "isbn", "issn", "orcid", "arxiv", "pmid", "pmcid", "ror", "uuid", "uri", "urn", "md5", "sha1", "sha256",
                      "sha512", "bearer", "basic", "application/json", "text/html", "text/plain"}
COLLECTIONS = (ast.Tuple, ast.List, ast.Set, ast.Dict)
TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:[_.:-][A-Za-z0-9]+)*\Z")
VALUE_FORMS = {"compare", "membership", "case", "lookup", "assign", "keyword", "default", "declaration", "positional"}


class Repeated(Record):
    """places: [(file, line)] of every mention of the value for the slot, the asked one first; is_set: one of them gives the field the value."""
    __slots__ = ("file", "line", "value", "slot", "form", "places", "values", "is_set")


class UnnamedValues:
    def __init__(self, slots):
        self.slots, self.places = slots, slots.places
        self._written, self._declared, self._named = {}, {}, {}

    @property
    def model(self):
        return self.slots.model

    def survey(self, values, asked=None):
        """One pass over the project for many texts, see ConstantSlots.survey(). asked: {file: its lines}; only the texts that are a state of some field there are
        looked for in the whole project: the types of every place that writes a text cost more than all the rest."""
        wanted = {value for value in values if self._may_repeat(value)}
        if asked is not None:
            wanted = {value for file, lines in asked.items() for value in self._states_in(file, lines, wanted)}
        self._read(sorted(wanted), self.slots.relax)

    def _states_in(self, file, lines, wanted):
        """The texts of these lines that stand for a field an answer of of_file() can be about."""
        tree = self.model.tree(file) if wanted and not is_frozen(self.model, file) else None
        return {node.value for node in all_nodes(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in wanted
                and (lines is None or node.lineno in lines) and any(self._is_state(place) for place in self.places.of_value(node, file))} if tree is not None else set()

    def _is_state(self, place):
        """A field that holds one of a few words: not a type that lists them, not a name of one row or a free text."""
        slot = place.slot
        if slot.how != "field" or slot.literal_type or slot.vocabulary is not None or place.form not in VALUE_FORMS:
            return False
        name = last_part(str(slot.owner[1] if slot.owner else slot.label)).split(" ")[-1]
        return not (name in OPEN_FIELDS or name.rpartition("_")[2] in OPEN_FIELDS or any(other.vocabulary is not None for other in self.slots.connected(slot)))

    def _may_repeat(self, value):
        """What is known before the types: a word without an enum in enough places."""
        return isinstance(value, str) and TOKEN.match(value) is not None and value not in STANDARD_TEXTS and self.slots.index.is_repeated(value, MINIMUM_PLACES, MINIMUM_FILES) \
            and not self._has_name(value)

    def written(self, value):
        """{slot key: [(file, line, form)]} of the places of the project that write this text for a field."""
        if value not in self._written:
            self._read([value], lambda: None)
        return self._written[value]

    def _read(self, values, relax):
        by_file = {}
        for value in values:
            if value not in self._written:
                self._written[value] = {}
                for file in self.slots.index.files_with(value):
                    by_file.setdefault(file, set()).add(value)
        for file in self.slots.allowance.within(sorted(by_file), "places", self.slots.text):
            self._read_file(file, by_file[file])
            relax()

    def _read_file(self, file, wanted):
        """In a function of its own: a variable that still names a place of the file would keep the whole model alive when it is let go after the file."""
        tree = self.model.tree(file)
        for node in all_nodes(tree) if tree is not None else ():
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in wanted:
                for place in self.places.of_value(node, file):
                    if place.slot.how == "field" and place.form in VALUE_FORMS:
                        self._written[node.value].setdefault(place.slot.key, []).append((file, node.lineno, place.form))

    def _has_name(self, value):
        """An enum of the project holds the text: the advice is to use it, not to make another one."""
        return any(constant.is_enum for constant in self.slots.vocabularies.with_value(value))

    # ---- the values are declared, with or without names ----
    def is_declared(self, slot, value):
        """The project already says what the field may hold: its choices, a list next to it, a constant called like the field. Or nobody has to say it: one row of the
        data, a class of the project, an action of the framework."""
        key = (slot.key, value)
        if key not in self._declared:
            field = words_of(slot.owner[1] if slot.owner else last_part(slot.label))
            self._declared[key] = bool(slot.one_row or value in NAMES_OF_STANDARDS or field[-1:] == ("action",) and value in ACTIONS or value in CELERY_STATES and bool(self.model.files_with("celery"))
                                       or self._is_constant_of(slot, field, value)
                                       or self._in_declaration(slot, value) or self._beside_field(slot, value) or self._in_enum(value) or self._is_class(value)
                                       or self._in_named_collection(slot, field, value) or self._is_told_elsewhere(slot, value))
        return self._declared[key]

    def _is_constant_of(self, slot, field, value):
        """DINGTALK_PROVIDER for the provider "dingtalk": every word of the name is the field, its owner or the value."""
        said = set(field) | set(words_of(slot.owner[0] or "") if slot.owner else ()) | set(words_of(value))
        return any(set(words_of(last_part(constant.name))) <= said for constant in self.slots.vocabularies.with_value(value))

    def _is_told_elsewhere(self, slot, value):
        """Another module lists what a field of this name may hold: status: Literal["paid", "open"], CheckConstraint("status IN ('paid', 'open')"), a table
        {("orders", "status"): ("paid", "open")}; or the text is the key of a registry, @backends.register("paid")."""
        field = re.escape(slot.owner[1] if slot.owner else last_part(slot.label))
        text = "[\"']" + re.escape(value) + "[\"']"
        typed = re.compile(r"\b{0}\b\s*:[^\n=]*\bLiteral\[[^\]]*{1}|[\"']{0}[\"']\)?\s*:\s*[\[({{](?=[^\])}}]*,\s*[\"'])[^\])}}:]*{1}|^\s*@[\w.]*regist\w*\(\s*{1}".format(field, text), re.MULTILINE)
        in_query = re.compile(r"\b{}\b[\"`]?\s+in\s*\([^)]*{}".format(field, text), re.IGNORECASE)
        for file in self.slots.index.files_with(value):
            source = self.model.source(file)
            if typed.search(source):
                return True
            if in_query.search(source) and any(isinstance(node, ast.Constant) and isinstance(node.value, str) and in_query.search(node.value)
                                               for node in all_nodes(self.model.tree(file) or ast.Module([], []))):
                return True
        return False

    def _in_declaration(self, slot, value):
        """choices=STATUSES, Enum("up", "down"), validate=OneOf(["up", "down"]), a field class of the project that sets its choices itself."""
        if slot.node is None or not slot.file:
            return False
        return any(isinstance(item, ast.keyword) and item.arg == "choices" for item in ast.walk(slot.node)) or self._holds(slot.node, slot.file, value)

    def _holds(self, node, file, value, depth=0):
        for item in ast.walk(node):
            parts = item.elts if isinstance(item, (ast.Tuple, ast.List, ast.Set)) else item.keys if isinstance(item, ast.Dict) else item.args if isinstance(
                item, ast.Call) and last_part(dotted_text(item.func) or "").lower() == "enum" else ()
            if len(parts) > 1 and any(literal_of(part) == value for part in parts if part is not None):
                return True
            if depth < 3 and isinstance(item, (ast.Name, ast.Attribute)) and isinstance(item.ctx, ast.Load):
                definition = self.model.resolve(item, file)
                if definition is None or not definition.file or definition.external:
                    continue
                if definition.kind == "class":
                    if "choices" in (ast.get_source_segment(self.model.source(definition.file), definition.node) or ""):
                        return True
                elif definition.kind in ("constant", "attribute"):
                    found = self.model.value_of(definition)
                    if found is not None and self._holds(found, definition.file, value, depth + 1):
                        return True
        return False

    def _beside_field(self, slot, value):
        """A list, tuple or dictionary with the value has a name in the module or the class of the field: SEVERITIES = {"Critical": 0, "High": 1}."""
        tree = self.model.tree(slot.file) if slot.file else None
        pending = list(tree.body) if tree is not None else []
        while pending:
            statement = pending.pop()
            if isinstance(statement, ast.ClassDef):
                pending.extend(statement.body)
            elif isinstance(statement, (ast.Assign, ast.AnnAssign)) and statement.value is not None and isinstance(statement.value, (*COLLECTIONS, ast.Call)):
                if any(literal_of(item) == value for part in ast.walk(statement.value) if isinstance(part, COLLECTIONS) for item in ast.iter_child_nodes(part)):
                    return True
        return False

    def _in_named_collection(self, slot, field, value):
        """RUN_PURPOSES = ("tuning", "holdout") for the purpose, TERMINAL_STATES = {"done", "cancelled"} in another module: called like the field, or it holds
        one more text the project writes for it. The advice would be to use that name, not to make another one."""
        for file in self.slots.index.files_with(value):
            for name, texts in self._collections(file):
                if value in texts and (words_of(name)[-1:] == field[-1:] or any(slot.key in self.written(text) for text in sorted(texts - {value})[:MAXIMUM_TEXTS])):
                    return True
        return False

    def _collections(self, file):
        """[(name, its texts)] of the tuples, lists, sets and dictionaries (their keys) with a name in a module or a class."""
        if file not in self._named:
            found, tree = [], self.model.tree(file)
            pending = list(tree.body) if tree is not None else []
            while pending:
                statement = pending.pop()
                if isinstance(statement, ast.ClassDef):
                    pending.extend(statement.body)
                elif isinstance(statement, (ast.Assign, ast.AnnAssign)) and statement.value is not None:
                    target = statement.targets[0] if isinstance(statement, ast.Assign) else statement.target
                    texts = {literal_of(item) for part in ast.walk(statement.value) if isinstance(part, COLLECTIONS) for item in (part.keys if isinstance(part, ast.Dict) else part.elts)}
                    texts = {text for text in texts if isinstance(text, str) and TOKEN.match(text)}
                    if isinstance(target, ast.Name) and len(texts) > 1:
                        found.append((target.id, texts))
            self._named[file] = found
        return self._named[file]

    def _in_enum(self, value):
        """An enum holds the text inside a member: PAID = ("paid", 1), PAID = State(db_name="paid"), Enum("State", "paid new")."""
        forms = spelled(value)
        for file in self.slots.index.files_with(value):
            for qualname in self.slots.vocabularies.classes_in(file) if any(form in self.model.source(file) for form in forms) else ():
                info = self.model.class_by_name(file, qualname)
                if info is not None and (self.model.is_subclass(info, ENUM) or self.model.is_subclass(info, CHOICES)) and any(
                        literal_of(item) == value for statement in info.node.body if not isinstance(statement, FUNCTION_NODES) for item in ast.walk(statement)):
                    return True
        return False

    def _is_class(self, value):
        """object_type == "Query": the name of a class is declared by the class."""
        return value[:1].isupper() and any(info.short_name == value for info in self.model.classes)

    def of_file(self, file, lines=None):
        tree = self.model.tree(file)
        if tree is None or is_frozen(self.model, file):
            return []
        found = []
        for node in all_nodes(tree):
            if not isinstance(node, ast.Constant) or lines is not None and node.lineno not in lines or not self._may_repeat(node.value):
                continue
            for place in self.places.of_value(node, file):
                slot = place.slot
                if not self._is_state(place):
                    continue
                written = self.written(node.value).get(slot.key, ())
                if not any(item[2] in DECIDING_FORMS for item in written):
                    continue
                places = list(dict.fromkeys((item[0], item[1]) for item in written))
                files = {item[0] for item in places}
                if len(places) < MINIMUM_PLACES or len(files) < MINIMUM_FILES or self.is_declared(slot, node.value):
                    continue
                places.sort(key=lambda item: item != (file, node.lineno))
                found.append(Repeated(file=file, line=node.lineno, value=node.value, slot=slot, form=place.form, places=places, values=len(files),
                                      is_set=any(item[2] in SETTING_FORMS for item in written)))
                break
        return found
