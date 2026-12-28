"""What the project may declare in a place the model could not read. A name that may come from there is not known to be missing."""
import ast
import re

from raccode.model.base import ExternalClass, constant_value, dotted_text, is_test_path, keyword_value, last_part
from raccode.model.index import EMPTY_SUMMARY

# where a text that does not parse gives a name: class X, def x, x = ..., "x": ..., options["x"] = ..., name="x", add_to_class("x", ...)
DECLARED = re.compile(
    r"\b(?:class|def)\s+(\w+)|\b(?:name|related_name|related_query_name|to_attr|source|lookup_name)\s*=\s*[\"']([\w%()]+)[\"']|"
    r"(?<![\w.])(?:\w+\.)*(\w+)\s*=(?!=)|[\"'](\w+)[\"']\s*(?::|\]\s*=(?!=))|\b(?:add_to_class|setattr)\([^\"'\n]*[\"'](\w+)[\"']")
CLASS_PART = re.compile(r"%\(class\)s")
COMPUTED_NAME = re.compile(r"\brelated_(?:query_)?name\s*=\s*(?!\s|[\"'][^\"'\n]*[\"']\s*[,)])")
URL_NAME = re.compile(r"URL_FIELD_NAME[\"']?\s*\]?\s*[:=]\s*[\"'](\w+)[\"']")
ADDRESS = re.compile(r"ur[li]|href|link|^_?self$")
QUOTED = r"[\"']{}[\"']"
KNOWN_BASES = ("django.", "rest_framework.", "pydantic.", "sqlmodel.", "typing_extensions.", "enum.")
MODEL_PLACE = re.compile(r"(^|[./])(models?|db)([./]|$)")
ENDS = ("", "s", "es", "_set", "s_set", "_related", "_rel", "_items", "_objects", "_list")   # %(app_label)s_%(class)s_related


RELATIONS = ("ForeignKey", "OneToOneField", "ManyToManyField", "ParentalKey", "ParentalManyToManyField", "TreeForeignKey")
PLACES_OF_OPERATION = {   # the order of the arguments of an operation of a migration
    "CreateModel": ("name", "fields"), "DeleteModel": ("name",), "RenameModel": ("old_name", "new_name"), "AddField": ("model_name", "name", "field"),
    "AlterField": ("model_name", "name", "field"), "RemoveField": ("model_name", "name"), "RenameField": ("model_name", "old_name", "new_name")}


class Unread:
    def __init__(self, model):
        self.model = model
        self._texts = self._words = self._patterns = self._heirs = self._url_names = None

    # ---------- files that do not parse ----------
    def _read_texts(self):
        """Python 2, a template, a merge conflict. Migrations and tests declare nothing."""
        self._texts = [self.model.source(file) for file in self.model.files if self.model.project.summary(file) is EMPTY_SUMMARY
                       and "/migrations/" not in "/" + file and not is_test_path(file)]
        found = {word.lower() for text in self._texts for match in DECLARED.findall(text) for word in match if word}
        self._words = {word for word in found if "%" not in word} | self._relations_of_migrations()
        self._patterns = [self.pattern_of(word) for word in found if "%" in word]
        if any(COMPUTED_NAME.search(text) for text in self._texts):
            self._patterns.append(re.compile(""))

    def _relations_of_migrations(self):
        """Names that relations give other models, for an application of which only the migrations are left: the file with its models was left
        out of the copy or is made by a tool. The tables are there, and so are their relations."""
        folders = {}
        for file in self.model.files:
            before, found, _after = ("/" + file).rpartition("/migrations/")
            if found and not is_test_path(file):
                folders.setdefault(before, []).append(file)
        labels = set()
        for info in self.model.django.by_key.values():
            if not is_test_path(info.cls.file) and not info.proxy and not info.abstract:
                labels.add(info.app_label)
                folder = ("/" + info.cls.file).rpartition("/")[0]
                while folder and folder not in folders:
                    folder = folder.rpartition("/")[0]
                folders.pop(folder, None)
        return {name for folder, files in folders.items() if folder.rpartition("/")[2] not in labels for name in names_of_relations(map(self.model.tree, sorted(files)), folder.rpartition("/")[2])}

    @staticmethod
    def pattern_of(related_name):
        """%(app_label)s_%(class)s_items"""
        return re.compile(r"\w+".join(re.escape(part) for part in re.split(r"%\(\w+\)s", related_name.lower())) + "$")

    def mentions(self, name):
        """class Message in such a file gives other models message and message_set, related_name="threads" gives threads."""
        if self._words is None:
            self._read_texts()
        plain = name.lower()
        return plain in self._words or plain.endswith("_set") and plain[:-len("_set")] in self._words

    def may_relate(self, name):
        """A relation whose other side has a computed name: related_name="%(class)s_items" in such a file, or class Message(library.BaseMessage),
        a base nobody read may hold a relation with a name made of the class name."""
        if self._heirs is None:
            self._heirs = {end for file in self.model.files if "/migrations/" not in "/" + file and not is_test_path(file)
                           for info in self._classes(file) if self._has_unread_base(info, file) for end in self._names_of(info, file)}
        plain = name.lower()
        return self.mentions(name) or plain in self._heirs or any(pattern.match(plain) for pattern in self._patterns)

    def _classes(self, file):
        names = [qualname for qualname in self.model.project.summary(file)["c"] if "." not in qualname]
        return [info for info in (self.model.class_by_name(file, qualname) for qualname in names) if info is not None]

    @staticmethod
    def _names_of(info, file):
        own, folders = info.short_name.lower(), [part.lower() for part in file.split("/")[:-1]]
        owns = [own + end for end in ENDS] + ([own[:-1] + "ies"] if own.endswith("y") else [])
        return [front + text for front in ("", *(folder + "_" for folder in folders)) for text in owns]

    @staticmethod
    def has_outside_base(info):
        """A base of a library, or one that is not known, may have more names than its child shows."""
        return info.unknown_base or any(isinstance(item, ExternalClass) and not item.name.startswith(("django.", "rest_framework.", "builtins.", "abc.", "typing."))
                                        for item in info.mro)

    def _has_unread_base(self, info, file):
        """A base that may be a model: it comes from a module of models, or the class stands in one."""
        outside = [item.name for item in info.mro if isinstance(item, ExternalClass) and not item.name.startswith(KNOWN_BASES)
                   and item.name.split(".")[0] != "builtins" and not self.model.modules.in_stdlib(item.name.split("."))]
        return any(MODEL_PLACE.search(name) for name in outside) or bool(outside or info.unknown_base) and MODEL_PLACE.search(file[:-3]) is not None

    # ---------- names a serializer gets from elsewhere ----------
    @property
    def url_names(self):
        """Names of the field with the address of a row: url, or what the setting URL_FIELD_NAME says."""
        if self._url_names is None:
            self._url_names = {"url"} | {match.group(1) for file in self.model.files_with("URL_FIELD_NAME")
                                         for match in URL_NAME.finditer(self.model.source(file))}
        return self._url_names

    def may_be_url(self, name):
        """The setting is computed or not in the project: a name that speaks of an address, or stands in quotes in more than one place, may be the one."""
        computed = any(URL_NAME.search(self.model.source(file)) is None for file in self.model.files_with("URL_FIELD_NAME"))
        return computed and self.is_written_twice(name) or ADDRESS.search(name) is not None and (computed or self._setting_is_open("REST_FRAMEWORK"))

    def _setting_is_open(self, name):
        """The setting is not in the project, is changed later, or takes a part of its value from elsewhere: {**SHARED}, json.load(...)."""
        django = self.model.django
        return django.settings_elsewhere or django.setting_unknown(name) or any(
            not isinstance(item.node, ast.Dict) or None in item.node.keys for item in django.setting(name))

    def is_written_twice(self, name):
        quoted = re.compile(QUOTED.format(re.escape(name)))
        return sum(len(quoted.findall(self.model.source(file))) for file in self.model.files_with(name)) > 1


def names_of_relations(trees, application):
    """What the relation fields of the operations of migrations, read in their order, put on the models they point at."""
    tables = {}   # model -> {field: names}
    for tree in trees:
        calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)] if tree is not None else []
        for node in sorted(calls, key=lambda call: (call.lineno, call.col_offset)):
            operation = last_part(dotted_text(node.func) or "")
            places = PLACES_OF_OPERATION.get(operation)
            if places is None:
                continue
            given = dict(zip(places, node.args), **{word.arg: word.value for word in node.keywords if word.arg})
            texts = {place: constant_value(value).lower() for place, value in given.items() if isinstance(constant_value(value), str)}
            owner = texts.get("model_name") or texts.get("name")
            if operation == "CreateModel" and owner:
                fields = given["fields"].elts if isinstance(given.get("fields"), (ast.List, ast.Tuple)) else ()
                tables[owner] = {constant_value(pair.elts[0]): _names_of_field(pair.elts[1], owner, application) for pair in fields if isinstance(pair, ast.Tuple) and len(pair.elts) == 2}
            elif operation == "DeleteModel":
                tables.pop(owner, None)
            elif operation == "RenameModel" and texts.get("old_name") in tables and "new_name" in texts:
                old, new = texts["old_name"], texts["new_name"]
                tables[new] = {field: {{old: new, old + "_set": new + "_set"}.get(name, name) for name in names} for field, names in tables.pop(old).items()}
            elif owner and operation in ("AddField", "AlterField") and "field" in given:
                tables.setdefault(owner, {})[texts.get("name")] = _names_of_field(given["field"], owner, application)
            elif owner and operation == "RemoveField":
                tables.get(owner, {}).pop(texts.get("name"), None)
            elif owner and operation == "RenameField" and texts.get("old_name") in tables.get(owner, {}):
                tables[owner][texts.get("new_name")] = tables[owner].pop(texts["old_name"])
    return {name for fields in tables.values() for names in fields.values() for name in names}


def _names_of_field(field, owner, application):
    if not isinstance(field, ast.Call) or not last_part(dotted_text(field.func) or "").endswith(RELATIONS):
        return set()
    names = [constant_value(value) if value is not None else None for value in (keyword_value(field, "related_name"), keyword_value(field, "related_query_name"))]
    given = {name.lower().replace("%(class)s", owner).replace("%(model_name)s", owner).replace("%(app_label)s", application) for name in names if isinstance(name, str)}
    if any(name.endswith("+") for name in given):
        return set()
    return given or {owner, owner + "_set"}
