"""Which names a class of the project offers, and whether that set is closed.

    offers = ClosedNames(model)
    offers.query_path(order_model, "customer__city__icontains")   -> Answer: HAS, MISSING or OPEN
    offers.attribute(class_info, "label")                          -> the same for an attribute of an object

MISSING is given only when the set is proven to be closed: every base is known, no code adds the name from outside, no
relation with an unknown side may bring it. Everything else is OPEN: a rule stays silent."""
import ast
import bisect
import difflib
import re

from raccode.model import library
from raccode.model.base import (
    ExternalClass, Record, all_nodes, constant_value, dotted_text, is_test_path, keyword_value, last_part, parameters_of, string_elements,
)
from raccode.names.unread import Unread

HAS, MISSING, OPEN = "has", "missing", "open"
BASE_LOOKUPS = {"exact", "iexact", "gt", "gte", "lt", "lte", "in", "contains", "icontains", "startswith", "istartswith", "endswith",
                "iendswith", "range", "isnull", "regex", "iregex"}
RELATION_LOOKUPS = {"exact", "in", "gt", "gte", "lt", "lte", "isnull"}
DATE_LOOKUPS = {"year", "month", "day", "week", "week_day", "iso_week_day", "iso_year", "quarter"}
TIME_LOOKUPS = {"hour", "minute", "second", "microsecond"}
TEXT_LOOKUPS = {"search", "unaccent", "trigram_similar", "trigram_word_similar", "trigram_strict_word_similar", "length", "lower", "upper"}
LOOKUPS = {"DateField": DATE_LOOKUPS, "TimeField": TIME_LOOKUPS, "DateTimeField": DATE_LOOKUPS | TIME_LOOKUPS | {"date", "time"}}
TEXT_FIELDS = {"CharField", "TextField", "SlugField", "EmailField", "URLField", "FileField", "ImageField", "FilePathField", "GenericIPAddressField"}
PLAIN_FIELDS = TEXT_FIELDS | set(LOOKUPS) | {
    "AutoField", "BigAutoField", "SmallAutoField", "IntegerField", "BigIntegerField", "SmallIntegerField", "PositiveIntegerField",
    "PositiveBigIntegerField", "PositiveSmallIntegerField", "BooleanField", "NullBooleanField", "FloatField", "DecimalField", "UUIDField",
    "DurationField"}
AGGREGATE_ENDS = {"count", "sum", "avg", "min", "max", "stddev", "variance"}   # Count("lines") without a name: lines__count
NAMING_CALLS = {"annotate", "alias", "extra", "values", "values_list", "aggregate"}
MODEL_EXTRAS = {"pk", "_meta", "_state", "DoesNotExist", "MultipleObjectsReturned", "_default_manager", "_base_manager",
                "_prefetched_objects_cache"}
# relations that well-known applications put on the user model or on every model, by their documentation
APPLICATION_NAMES = re.compile(
    r"auth_token(_set)?$|emailaddress(_set)?$|socialaccount(_set)?$|social_auth$|logentry(_set)?$|oauth2_provider_\w+$|"
    r"\w*devices?(_set)?$|history$|historical\w*$|notifications$|tagged_items$|taggit_\w+$|user_permissions$|groups$|versions?$")
RELATION_ENDS = ("ForeignKey", "OneToOneField", "ManyToManyField", "ParentalKey")
RELATION_FIELDS = ("add_to_class", "contribute_to_class", "TreeForeignKey", *RELATION_ENDS)
QUIET_DECORATORS = re.compile(
    r"(^|\.)(dataclass|dataclasses\.dataclass|total_ordering|final|runtime_checkable|python_2_unicode_compatible|deconstructible|"
    r"define|frozen|mutable|unique|register|method_decorator|override_settings|override|deprecated|extend_schema(_view|_serializer|_field)?|"
    r"add_metaclass|attr\.s|attrs|attributes|never_cache|csrf_exempt|receiver|tag|skipIf|skipUnless|skip)$")
DOTTED_TEXT = re.compile(r"[\"']((?:\w+\.)+[A-Z]\w*)[\"']")
PLACES = {   # the order of the arguments of a relation field
    "ForeignKey": ("to", "on_delete", "related_name", "related_query_name"), "OneToOneField": ("to", "on_delete", "to_field"),
    "ManyToManyField": ("to", "related_name", "related_query_name")}
LIBRARY_MODEL = re.compile(r"django\.contrib\.\w+\.(?:base_user|models)\.\w+$")
CONCRETE_LIBRARY_MODEL = re.compile(r"django\.contrib\.\w+\.models\.(?!Abstract|\w*(?:Mixin|Manager)$)\w+$")
SETS_NAMES = {"__getattr__", "__getattribute__"}
REGISTERS_FOR_RELATION = {"ForeignKey", "OneToOneField", "ManyToManyField", "ForeignObject", "RelatedField", "Field"}
GIVING_WORDS = ("aggregate(", "alias(", "annotate(", "extra(", "values(", "to_attr", "add_to_class", "setattr(", "__dict__", "__base__", "type(")
GIVES_NAMES = re.compile(r"\b(?:" + "|".join(sorted(name for name in NAMING_CALLS if not name.startswith("values"))) + r")\(|\bvalues\([^)]*[=*(]|to_attr|add_to_class|\bsetattr\(|__dict__|__base__|\btype\([^,()]*(?:\([^()]*\))?[^,()]*,")


def holds(source, words, pattern):
    """pattern.search(source), asked only where one of its words stands: plain words are found many times faster."""
    return any(word in source for word in words) and pattern.search(source) is not None


def nodes_at(tree, source, pattern):
    """The nodes that stand on a line where the pattern begins, and those around them: a fraction of the walk over a big file."""
    lines, line, at = [], 1, 0
    for found in pattern.finditer(source):
        line, at = line + source.count("\n", at, found.start()), found.start()
        lines.append(line)
    pending = [tree] if lines else []
    while pending:
        node = pending.pop()
        yield node
        for child in ast.iter_child_nodes(node):
            if hasattr(child, "lineno"):
                first = min([child.lineno, *(item.lineno for item in getattr(child, "decorator_list", ()))])
                position = bisect.bisect_left(lines, first)
                if position == len(lines) or lines[position] > child.end_lineno:
                    continue
            pending.append(child)


class Answer(Record):
    """state: has, missing, open. For missing: part, owner (short name of the class), kind (field, lookup, attribute), known names."""
    __slots__ = ("state", "part", "owner", "kind", "known", "field")

    def close_to(self, cutoff=0.72):
        """The known name that is written most like the missing one."""
        return next(iter(difflib.get_close_matches(self.part, sorted(self.known or ()), n=1, cutoff=cutoff)), None)


HAS_IT, NOT_SURE = Answer(state=HAS), Answer(state=OPEN)


def is_child_of_library_model(info, abstract=False):
    """class Team(Group): the table of Django has fields and relations of its own that stand nowhere in the project."""
    return any(isinstance(item, ExternalClass) and (LIBRARY_MODEL if abstract else CONCRETE_LIBRARY_MODEL).match(item.name) for item in info.mro)


class ClosedNames:
    def __init__(self, model, budget):
        self.model, self.django, self.budget, self.unread = model, model.django, budget, Unread(model)
        self.file = ""   # the file whose names are read now
        self._made = self._patterns = self._lookups = self._loose = self._backrefs = self._apps = self._literal_stores = self._reverse = self._named = self._twins = None
        self._closed, self._translated, self._any_lookup, self._paths, self._relation_lookups = {}, None, False, {}, None
        self._computed_stores, self._built_upon, self._open_objects = [], set(), None
        self._loose_patterns = []

    # ---------- names that code gives to rows and objects ----------
    def _read_made(self):
        """Names of annotate(total=...), extra(select={...}), Prefetch(to_attr=...), add_to_class(...), setattr(x, "name", ...)
        anywhere in the project but its tests; patterns of the computed ones."""
        self._made, self._patterns, self._literal_stores, self._keys_read = set(), [], {}, set()
        for file in self.model.passing([file for file in self.model.files if not is_test_path(file) and holds(self.model.source(file), GIVING_WORDS, GIVES_NAMES)]):
            if self.model.tree(file) is None:
                continue
            for node in nodes_at(self.model.tree(file), self.model.source(file), GIVES_NAMES):
                if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store) and (dotted_text(node.value) or "").endswith("__dict__"):
                    name = constant_value(node.slice)   # request.__dict__["user"] = user
                    if isinstance(name, str) and isinstance(node.value, ast.Attribute):
                        self._literal_stores.setdefault(name, []).append((node.value.value, file))
                if not isinstance(node, ast.Call):
                    continue
                called = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", None)
                if called in NAMING_CALLS:
                    for keyword in node.keywords:
                        if keyword.arg is None:
                            self._take_mapping(keyword.value, file)
                        elif keyword.arg == "select" and called == "extra":
                            self._take_mapping(keyword.value, file)
                        else:
                            self._made.add(keyword.arg)
                elif called == "Prefetch" and keyword_value(node, "to_attr") is not None:
                    self._take_text(keyword_value(node, "to_attr"), file)
                elif called == "add_to_class" and node.args:
                    self._take_text(node.args[0], file)
                elif called == "setattr" and len(node.args) == 3:
                    name = constant_value(node.args[1])
                    if isinstance(name, str):
                        self._literal_stores.setdefault(name, []).append((node.args[0], file))
                    else:
                        self._computed_stores.append((node.args[0], file))
                elif called == "update" and isinstance(node.func, ast.Attribute) and (dotted_text(node.func.value) or "").endswith(".__dict__"):
                    self._computed_stores.append((node.func.value.value, file))
                elif keyword_value(node, "__base__") is not None:   # create_model("Form", __base__=Order, **fields)
                    self._built_upon.add((keyword_value(node, "__base__"), file))
                elif called == "type" and len(node.args) == 3 and isinstance(node.args[1], ast.Tuple):
                    self._built_upon.update((base, file) for base in node.args[1].elts)

    def _take_mapping(self, node, file):
        """Keys of a dictionary given with **: written there, or in the function that builds the variable."""
        if isinstance(node, ast.Dict):
            for key in node.keys:
                if key is not None:
                    self._take_text(key)
        elif isinstance(node, ast.DictComp):
            self._take_text(node.key)
        elif isinstance(node, ast.Call) and dotted_text(node.func) == "dict":
            self._made.update(keyword.arg for keyword in node.keywords if keyword.arg)
        else:   # a variable, a call: every text that is a key in the file it comes from may be one
            self._take_callers(node, file)
            source = node.func if isinstance(node, ast.Call) else node
            definition = self.model.resolve(source, file) if dotted_text(source) else None
            other = definition.file if definition is not None and definition.file and definition.file != file else None
            fresh = [path for path in (file, other) if path and path not in self._keys_read and self.model.tree(path) is not None]
            self._keys_read.update(fresh)
            for item in [found for path in fresh for found in all_nodes(self.model.tree(path))]:
                if isinstance(item, ast.Dict):
                    for key in item.keys:
                        if key is not None:
                            self._take_text(key)
                elif isinstance(item, ast.DictComp):
                    self._take_text(item.key)
                elif isinstance(item, ast.Subscript) and isinstance(item.ctx, ast.Store):
                    self._take_text(item.slice)

    def _take_callers(self, node, file):
        """def with_totals(self, **names): self.annotate(**names): the keywords of every call of the function are names."""
        function = self.model.enclosing_function(node, file) if isinstance(node, ast.Name) else None
        if function is not None and any(item.kind == "kwarg" and item.name == node.id for item in parameters_of(function.node)):
            for site in self.model.calls_named(function.name):
                self._made.update(keyword.arg for keyword in site.node.keywords if keyword.arg)

    def _take_text(self, node, file=None):
        if isinstance(node, (ast.Name, ast.Attribute)) and file is not None:   # model.add_to_class(STATES_FIELD, ...)
            text = self.django.constant(node, file)
            if isinstance(text, str):
                self._made.add(text)
        elif isinstance(node, ast.Constant):
            if isinstance(node.value, str):
                self._made.add(node.value)
        elif isinstance(node, ast.JoinedStr):
            pattern = "".join(re.escape(part.value) if isinstance(part, ast.Constant) else r"\w+" for part in node.values)
            if pattern != r"\w+":
                self._patterns.append(re.compile(pattern + "$"))

    def made(self, name):
        """Some query or some code of the project gives this name to rows or objects."""
        if self._made is None:
            self._read_made()
        return name in self._made or any(pattern.match(name) for pattern in self._patterns)

    @property
    def lookups(self):
        """Names of the lookups and transforms the project registers; None: one of an unknown class is registered."""
        if self._lookups is None:
            self._lookups = set()
            for file in self.model.passing([file for file in self.model.files if re.search("register_lookup|lookup_name", self.model.source(file))]):
                if self.model.tree(file) is None:
                    continue
                for node in all_nodes(self.model.tree(file)):
                    if isinstance(node, ast.Assign) and any(last_part(dotted_text(target) or "") == "lookup_name" for target in node.targets):
                        name = constant_value(node.value)
                        if isinstance(name, str):
                            self._lookups.add(name)
                    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "register_lookup":
                        self._lookups.update(argument.value for argument in node.args[1:] if isinstance(argument, ast.Constant))
                        self._lookups.update(keyword.value.value for keyword in node.keywords if isinstance(keyword.value, ast.Constant))
                        definition = self.model.resolve(node.args[0], file) if node.args and dotted_text(node.args[0]) else None
                        if definition is None or definition.kind != "class" and not definition.external:   # register_lookup(*lookup)
                            self._any_lookup = True
                        else:   # CharField.register_lookup(Length)
                            self._lookups.add(last_part(definition.name).lower())
        return self._lookups

    def _is_relation_lookup(self, part):
        """ForeignKey.register_lookup(Near), or @ForeignKey.register_lookup over the class: only these are asked for right after a relation."""
        if self._relation_lookups is None:
            self._relation_lookups = set()
            for file in self.model.files_with("register_lookup"):
                for node in all_nodes(self.model.tree(file)) if self.model.tree(file) is not None else ():
                    marks = node.decorator_list if isinstance(node, ast.ClassDef) else ()
                    if any(self._registers_for_relation(mark) for mark in marks):
                        self._relation_lookups.add(self._name_of_lookup(self.model.global_name(file, node.name)))
                    elif isinstance(node, ast.Call) and (self._registers_for_relation(node.func) or self._registers_in_loop(node.func, file)):
                        named = constant_value(node.args[1]) if len(node.args) > 1 else constant_value(keyword_value(node, "lookup_name")) if keyword_value(node, "lookup_name") is not None else None
                        definition = self.model.resolve(node.args[0], file) if node.args and dotted_text(node.args[0]) else None
                        self._relation_lookups.add(named or self._name_of_lookup(definition))
        return part in self._relation_lookups or None in self._relation_lookups   # None: a lookup whose name cannot be read

    @staticmethod
    def _registers_for_relation(node):
        return isinstance(node, ast.Attribute) and node.attr == "register_lookup" and last_part(dotted_text(node.value) or "") in REGISTERS_FOR_RELATION

    def _registers_in_loop(self, node, file):
        """for kind in (ForeignKey, OneToOneField): kind.register_lookup(Near)"""
        return isinstance(node, ast.Attribute) and node.attr == "register_lookup" and isinstance(node.value, ast.Name) and any(
            isinstance(loop, ast.For) and getattr(loop.target, "id", None) == node.value.id and any(last_part(dotted_text(item) or "") in REGISTERS_FOR_RELATION for item in ast.walk(loop.iter))
            for loop in all_nodes(self.model.tree(file)))

    def _name_of_lookup(self, definition):
        """lookup_name of the class or of a class above it; None when it cannot be read."""
        info = self.model.class_info(definition) if definition is not None and definition.file else None
        for item in info.mro if info is not None else ():
            for statement in item.node.body if isinstance(getattr(item, "node", None), ast.ClassDef) else ():
                if isinstance(statement, ast.Assign) and getattr(statement.targets[0], "id", None) == "lookup_name":
                    return constant_value(statement.value)
        return None

    def _is_lookup(self, part):
        """The project registers it, or registers some that cannot be read."""
        return part in self.lookups or self._any_lookup

    @property
    def loose_relations(self):
        """Names that relation fields with an unknown target or a computed related_name may put on any model."""
        if self._loose is None:
            self._loose = set()
            for info in self.django.by_key.values():
                for field in info.fields.values():
                    # a field class nobody knows may be a relation
                    relation = self.django.relation_of(field, info) if field.type is None or field.is_relation else None
                    if field.type not in PLAIN_FIELDS and not field.is_relation and field.keywords is not None and field.node is not None:
                        self._loose.update(self._reverse_names(info, field, None))
                    elif relation is not None and (relation.target is None or self.django.model(relation.target) is None
                                                   or field.keywords.get("related_name") is not None and relation.related_name is None):
                        self._loose.update(self._reverse_names(info, field, relation))
            self._loose.update(self._names_outside_of_models())
        return self._loose

    def _names_outside_of_models(self):
        """Relation fields that stand in no class body the model knows: Order.add_to_class("parent", ForeignKey(..., related_name="children")),
        type(name, (Model,), {...}), a class inside of a function."""
        places = {(field.file or info.cls.file, field.node.lineno) for info in self.django.by_key.values() for field in info.fields.values() if field.node is not None}
        names, files = set(), dict.fromkeys(file for word in RELATION_FIELDS for file in self.model.files_with(word))
        for file in self.model.passing([file for file in files if "/migrations/" not in "/" + file and not is_test_path(file)]):
            nodes = all_nodes(self.model.tree(file)) if self.model.tree(file) is not None else []
            loose = [node for node in nodes if isinstance(node, ast.Call) and last_part(dotted_text(node.func) or "").endswith(RELATION_ENDS)
                     and (file, node.lineno) not in places]
            if not loose:
                continue
            owners = {item.name.lower() for item in nodes if isinstance(item, ast.ClassDef)}
            for node in nodes:
                if isinstance(node, ast.Call):   # Order.add_to_class("tag", ...), field.contribute_to_class(Order, "tag"), type("Copy", ...)
                    called = last_part(dotted_text(node.func) or (node.func.attr if isinstance(node.func, ast.Attribute) else ""))
                    given = node.func.value if called == "add_to_class" else node.args[0] if called in ("contribute_to_class", "type") and node.args else None
                    text = constant_value(given) if isinstance(given, ast.Constant) else dotted_text(given) if given is not None else None
                    owners |= {last_part(text).lower()} if isinstance(text, str) and text else set()
                    if called == "type" and len(node.args) == 3 and text is None:   # type(cls.__name__ + "Copy", (Model,), {...})
                        self._loose_patterns.append(re.compile(""))
                    names |= {item.value for item in node.args if called == "contribute_to_class" and isinstance(item, ast.Constant) and isinstance(item.value, str)}
            for node in loose:
                given = [keyword_value(node, option) for option in ("related_name", "related_query_name")] + node.args[1:2]
                texts = [text for text in map(constant_value, [item for item in given if item is not None]) if isinstance(text, str)]
                names.update(text for text in texts if "%" not in text)
                self._loose_patterns += [self.unread.pattern_of(text) for text in texts if "%" in text]
                for item in given[:2]:   # PREFIX + "orders"
                    if item is not None and not isinstance(item, ast.Constant):
                        end = constant_value(item.right) if isinstance(item, ast.BinOp) and isinstance(item.op, ast.Add) else None
                        self._loose_patterns.append(re.compile(r"\w*" + re.escape(end) + "$" if isinstance(end, str) else ""))
                names |= {owner + end for owner in owners for end in ("", "_set")} if given[0] is None else set()
        return names

    @property
    def reverse_names(self):
        """{model: names that the relation fields of all models put on it}, read from the fields themselves."""
        if self._reverse is None:
            self._reverse = {}
            for info in self.django.by_key.values():
                for field in info.fields.values():
                    relation = self.django.relation_of(field, info) if field.is_relation else None
                    target = self.django.model(relation.target) if relation is not None and relation.target is not None else None
                    for model in [target] + target.parents if target is not None else ():   # one of a proxy is on the model behind it
                        self._reverse.setdefault(model.name, set()).update(self._names_given(info, field))
        return self._reverse

    def _names_given(self, info, field):
        """The name in queries and the attribute one relation field puts on its target: related_name takes the place of the default."""
        given = relation_options(field)
        own = {option: self._text_of(given.get(option), info, field) for option in ("related_name", "related_query_name")}
        shared = info.meta.get("default_related_name")
        if shared is not None and not own["related_name"]:
            own["related_name"] = constant_value(shared)
            if not isinstance(own["related_name"], str):
                return self._reverse_names(info, field, None)
        if any(given.get(option) is not None and not isinstance(text, str) for option, text in own.items()):
            return self._reverse_names(info, field, None)
        texts = {text for text in own.values() if text}
        if not texts:
            return {info.short_name.lower(), info.short_name.lower() + "_set"}
        if not own["related_name"]:
            texts.add(info.short_name.lower() + "_set")
        return {text.replace("%(class)s", info.short_name.lower()).replace("%(app_label)s", info.app_label.lower())
                .replace("%(model_name)s", info.short_name.lower()) for text in texts}

    def _text_of(self, node, info, field):
        """related_name=LINES, a constant of the class body or of a module."""
        text = constant_value(node)
        if text is None and isinstance(node, ast.Name):
            for owner in [field.model, info]:
                own = getattr(getattr(owner, "cls", None), "own_attributes", {}).get(node.id)
                if own is not None and isinstance(constant_value(own.value), str):
                    return constant_value(own.value)
        return self.django.constant(node, field.file or info.cls.file) if text is None and node is not None else text

    def _reverse_names(self, info, field, relation):
        names = {info.short_name.lower(), info.short_name.lower() + "_set"}
        for option in ("related_name", "related_query_name"):
            text = self._text_of(relation_options(field).get(option), info, field)
            if isinstance(text, str):
                names.add(text.replace("%(class)s", info.short_name.lower()).replace("%(app_label)s", info.app_label.lower())
                          .replace("%(model_name)s", info.short_name.lower()))
        return names

    # ---------- closed classes ----------
    def is_closed(self, info):
        """No base, metaclass, decorator or method of the class may give it a name that is not written in its code."""
        if info.key not in self._closed:
            self._closed[info.key] = self._is_closed(info)
        return self._closed[info.key]

    @property
    def named_by_text(self):
        """Dotted names in texts of the project: ACCOUNT_FORM = "shop.forms.Signup" lets a library build a class on top of ours."""
        if self._named is None:
            self._named = {match for file in self.model.files for match in DOTTED_TEXT.findall(self.model.source(file))}
        return self._named

    def _is_closed(self, info):
        if info.name in self.named_by_text:
            return False
        for item in info.mro:
            if isinstance(item, ExternalClass):
                if not item.known or SETS_NAMES.intersection(item.members):
                    return False
                continue
            if any(base is None for base in item.bases) or SETS_NAMES.intersection(item.own_methods) or SETS_NAMES.intersection(item.own_attributes):   # __getattr__ = dict.get
                return False
            if item.metaclass is not None and library.class_entry(library.canonical(item.metaclass)) is None:
                return False
            if self._takes_more(item):
                return False
            if any(name is None or not QUIET_DECORATORS.search(name) and not self._plain_decorator(name) for name in item.decorators):
                return False
        return True

    def _takes_more(self, info):
        """model_config = ConfigDict(extra="allow") or class Config: extra = "allow": pydantic keeps names that are not declared."""
        settings = self.model.class_by_name(info.file, info.qualname + ".Config")
        values = [info.own_attributes[name].value for name in ("model_config",) if name in info.own_attributes]
        values += [settings.own_attributes["extra"].value] if settings is not None and "extra" in settings.own_attributes else []
        values += info.node.decorator_list if info.node is not None else []   # @dataclass(config=ConfigDict(extra="allow"))
        return any(value is not None and re.search(r"\ballow\b", ast.unparse(value)) for value in values)

    def _plain_decorator(self, name):
        """A decorator of the project that returns the class and sets nothing on it."""
        function = self.model.function_info(self.model.lookup(name)) if name else None
        if function is None:
            return False
        text = ast.unparse(function.node)
        return "setattr" not in text and "type(" not in text and "__dict__" not in text and "class " not in text

    @property
    def translated(self):
        """The project registers models for translated copies of their fields (name_en, name_de)."""
        if self._translated is None:
            self._translated = any(module.split(".")[0] == "modeltranslation" for file in self.model.files
                                   for module in self.model.project.summary(file)["m"])
        return self._translated

    @property
    def foreign_apps(self):
        """Applications of INSTALLED_APPS outside the project and Django: they may have relations to the user model."""
        if self._apps is None:
            self._apps = set()
            for setting in self.django.setting("INSTALLED_APPS"):
                for node in ast.walk(setting.node):
                    if isinstance(node, ast.Constant) and isinstance(node.value, str) and not node.value.startswith("django.contrib.") \
                            and self.model.modules.find(node.value.split(".")[0])[0] is None \
                            and self.model.modules.find(node.value.split(".")[0])[1] is None:
                        self._apps.add(node.value.split(".")[0])
        return self._apps

    # ---------- names of a query ----------
    def twins(self, info):
        """Other models with the same dotted name: a second copy of the application in the repository. A name alone does not tell which one is meant,
        only the folder of the file that is read: a copy further away from it than this one is left out."""
        if self._twins is None:
            self._twins = {}
            for item in self.django.by_key.values():
                self._twins.setdefault(item.name, []).append(item)
        others = [item for item in self._twins.get(info.name, ()) if item is not info]
        return [item for item in others if self._nearness(item) >= self._nearness(info)] if others else others

    def _nearness(self, info):
        """How long the folder is that the copy of the application and the file that is read have in common, 0 when the file is not in it."""
        file = "/" + info.cls.file
        folder = file[:max(0, file.find("/" + info.name.split(".")[0] + "/")) + 1]
        return len(folder) if ("/" + self.file).startswith(folder) else 0

    def model_name(self, info, name):
        """(state, next model or None, field or None) of one part of a lookup path on a model."""
        relations = info.relations
        if name in relations and relations[name].forward:
            return self._step(relations[name], info)
        for relation in relations.values():
            if not relation.forward and relation.related_query_name == name:
                return self._step(relation, info)
        if name == "pk":
            key = info.primary_key
            return (HAS, None, key) if key is not None else (OPEN, None, None)
        field = info.fields.get(name)
        if field is None and name.endswith("_id"):
            field = info.fields.get(name[:-3])
            if field is not None and not field.is_relation:
                if field.type not in PLAIN_FIELDS:   # ParentalKey: a field class of a library may be a foreign key
                    return OPEN, None, None
                field = None
        if field is not None:
            return HAS, None, field
        for parent in info.parents:   # a child of a concrete model has its fields, its id and what points at it
            if parent.abstract:
                continue
            state, following, found = self.model_name(parent, name)
            if state != MISSING:
                return state, following, found
        if name in self.reverse_names.get(info.name, ()) or name == "_order" and "order_with_respect_to" in info.meta:
            return OPEN, None, None
        if is_child_of_library_model(info.cls):
            return OPEN, None, None   # a child of Group: "user" and other names that point at Group from outside
        for item in info.cls.mro:   # AbstractUser gives username; a field the model could not read
            if name in item.members if isinstance(item, ExternalClass) else name in item.own_attributes and not self._no_field(item, name):
                return OPEN, None, None
        if any(self._is_named_by_code(item, info.cls.file) for item in info.fields.values()):
            return OPEN, None, None
        if any(sub.short_name.lower() == name for sub in self.model.subclasses(info.cls)) or name.endswith("_ptr"):
            return OPEN, None, None
        return (OPEN if self.may_come_from_outside(info, name) else MISSING), None, None

    def _is_named_by_code(self, field, file):
        """ForeignKey(Note, name=PREFIX + "notes"): the name in queries cannot be read."""
        file = getattr(field, "file", None) or file
        said = keyword_value(field.node, "name") if field is not None and isinstance(field.node, ast.Call) else None
        if said is None or isinstance(said, ast.Constant):
            return False
        return not (dotted_text(said) and isinstance(constant_value(self.model.value_of(self.model.resolve(said, file))), str))

    @staticmethod
    def _no_field(item, name):
        """The class attribute is no field: a constant, a list, a manager."""
        value = item.own_attributes[name].value
        return value is not None and not isinstance(value, (ast.Call, ast.Name, ast.Attribute, ast.IfExp))

    def _step(self, relation, info):
        if relation.target is None or relation.kind == "generic" and relation.target is None:
            return OPEN, None, None
        target = self.django.model(relation.target)
        return (HAS, target, relation) if target is not None else (OPEN, None, relation)

    def may_come_from_outside(self, info, name):
        """A base, an annotation, a relation of an unknown side or an installed application may give the name."""
        if any(isinstance(item, ExternalClass) and not item.name.startswith(("django.", "builtins.", "abc.", "typing.")) for item in info.cls.mro):
            return True   # MPTTModel gives lft and rght, a polymorphic model its type
        if info.unknown_base or not self.is_closed(info.cls) or self.made(name) or name in self.loose_relations or self.translated:
            return True
        if any(attribute.computed or isinstance(attribute.value, ast.Call) and self._adds_names(attribute, name)
               for item in info.cls.mro if not isinstance(item, ExternalClass) for attribute in item.own_attributes.values()
               if not attribute.in_init):
            return True
        if APPLICATION_NAMES.match(name) or self.unread.may_relate(name) or any(pattern.match(name) for pattern in self._loose_patterns):
            return True
        return self.is_user_model(info) and (bool(self.foreign_apps) or self.django.settings_elsewhere or self.django.setting_unknown("INSTALLED_APPS"))

    def is_user_model(self, info):
        """The model of AUTH_USER_MODEL. When the setting cannot be read: any model that logs in, those must have USERNAME_FIELD."""
        user = self.django.user_model
        if user is None:
            return any(item.name.startswith("django.contrib.auth.") if isinstance(item, ExternalClass) else "USERNAME_FIELD" in item.own_attributes
                       for item in info.cls.mro)
        return user == info.name or any(parent.name == user for parent in info.parents)

    def _adds_names(self, attribute, name):
        """MoneyField adds price_currency next to price, HistoricalRecords adds a relation: a field class that is not known may
        add names that begin with its own."""
        call = attribute.value
        definition = self.model.resolve(call.func, attribute.file) if dotted_text(call.func) else None
        if definition is None:
            return True
        if definition.external and library.class_entry(definition.name) is not None:
            return False
        info = self.model.class_info(definition) if definition.file else None
        if info is not None:
            adds = any("contribute_to_class" in item.own_methods for item in info.mro if not isinstance(item, ExternalClass))
            return (adds or info.unknown_base) and (name.startswith(attribute.name) or not self.django.field_class(call, attribute.owner)[1])
        return name.startswith(attribute.name) or definition.kind != "function" and self.django.field_class(call, attribute.owner)[1] is None

    def query_path(self, info, path):
        """Answer for a name in a query of the model: relations, a field, then lookups. Code of an abstract model runs for its children."""
        self.budget.check()
        key = (info.cls.key, path, tuple(item.cls.key for item in self.twins(info)))   # two services of one repository may both have shop.models.Order
        if key not in self._paths:
            with self.budget.apart():
                self._paths[key] = self._query_path_of_all(info, path)
        return self._paths[key]

    def _query_path_of_all(self, info, path):
        answer = self._query_path(info, path)
        if answer.state == MISSING:
            for item in self.model.subclasses(info.cls):
                row = self.django.model_of_class(item)
                if row is None or self._query_path(row, path).state != MISSING:
                    return NOT_SURE
        return answer

    def _query_path(self, info, path):
        parts = path.split("__")
        if "" in parts:
            return NOT_SURE
        current, field, relation = info, None, None
        for index, part in enumerate(parts):
            if current is not None:
                state, following, found = self.model_name(current, part)
                if state == MISSING:
                    if any(self.model_name(twin, part)[0] != MISSING for twin in self.twins(current)):
                        return NOT_SURE
                    if relation is not None and (part in BASE_LOOKUPS | DATE_LOOKUPS or self._is_relation_lookup(part)):
                        return self._relation_lookup(relation, part)
                    if part in AGGREGATE_ENDS and index:
                        return NOT_SURE
                    return Answer(state=MISSING, part=part, owner=current.short_name, kind="field", known=self.query_names(current))
                if state == OPEN:
                    return NOT_SURE
                current, field = following, found if following is None else None
                relation = found if following is not None else None
                continue
            return self._lookup(field, parts[index:])
        return HAS_IT

    def _relation_lookup(self, relation, part):
        if part in RELATION_LOOKUPS or self._is_lookup(part) or self._is_relation_lookup(part):
            return HAS_IT
        return Answer(state=MISSING, part=part, owner=relation.name, kind="lookup for a relation", known=RELATION_LOOKUPS, field=relation)

    def _lookup(self, field, rest):
        """What follows a field: a transform or a lookup."""
        if field is None or getattr(field, "type", None) is None or not hasattr(field, "class_name"):
            return NOT_SURE
        if field.is_relation:   # author_id__name
            return NOT_SURE
        if field.type not in PLAIN_FIELDS or field.cls is not None and any(
                not isinstance(item, ExternalClass) and {"get_transform", "get_lookup"}.intersection(item.own_methods) for item in field.cls.mro):
            return NOT_SURE
        if not field.class_name.startswith("django.db.models.") and field.cls is None:
            return NOT_SURE
        allowed = set(BASE_LOOKUPS)
        allowed |= LOOKUPS.get(field.type, set()) | (TEXT_LOOKUPS if field.type in TEXT_FIELDS else set())
        for number, part in enumerate(rest, 1):
            if part in AGGREGATE_ENDS:
                return NOT_SURE
            if part not in allowed:   # only now the whole project is asked for lookups and annotations of its own
                if any(self._is_lookup(item) or self.made(field.name + "__" + item) for item in rest[:number]):
                    return NOT_SURE
                answer = Answer(state=MISSING, part=part, owner=field.name, kind="lookup", known=allowed | self.lookups, field=field)
                # an installed application may register a lookup; a slip of the pen is like one that exists
                return NOT_SURE if self.foreign_apps and answer.close_to() is None else answer
            allowed |= DATE_LOOKUPS | TIME_LOOKUPS
        return HAS_IT

    def query_names(self, info):
        names = set(info.fields) | {name for name, relation in info.relations.items() if relation.forward}
        return names | {relation.related_query_name for relation in info.relations.values() if not relation.forward and relation.related_query_name}

    # ---------- attributes of an object ----------
    def attribute(self, info, name):
        """Answer for object.name where the object is an instance of a class of the project or of a class below it."""
        self.budget.check()
        if name.startswith("__") and name.endswith("__"):
            return NOT_SURE
        row = self.django.model_of_class(info)
        if row is not None and is_child_of_library_model(info) and not self._has_member(info, name):
            return NOT_SURE
        family = [info] + self.model.subclasses(info) + [twin.cls for twin in (self.twins(row) if row is not None else ())]
        for item in family:
            if self._has_member(item, name):
                return HAS_IT
        if not all(self.is_closed(item) for item in family) or self.model.is_subclass(info, "django.http.HttpRequest"):
            return NOT_SURE   # every middleware puts attributes on a request
        rows = [found for found in map(self.django.model_of_class, family) if found is not None]
        for row in rows:
            if self.may_come_from_outside(row, name) or name in self.loose_relations or name in self.reverse_names.get(row.name, ()):
                return NOT_SURE
        if self.unread.mentions(name) or self.set_from_outside(name, family) or any(self._sets_computed(item) for item in family):
            return NOT_SURE
        return Answer(state=MISSING, part=name, owner=info.short_name, kind="attribute", known=self.attribute_names(info))

    def _has_member(self, info, name):
        owner, _member = info.find(name)
        if owner is not None or name in info.attributes or name in info.methods:
            return True
        if any(isinstance(item, ExternalClass) and name in item.members for item in info.mro):
            return True
        row = self.django.model_of_class(info)
        if row is not None and self._row_has(row, name):
            return True
        table = self.model.web.table(info)
        return table is not None and (name in table.columns or name in table.relationship_info or name in self.backrefs)

    def _row_has(self, row, name):
        if name in row.fields or name in row.relations or name in MODEL_EXTRAS or name in row.managers:
            return True
        if name.endswith("_id") and name[:-3] in row.fields or name.endswith("_ptr"):
            return True
        shown = re.match(r"get_(?:(?:next|previous)_by_)?(\w+?)(?:_display|_order)?$", name)
        if shown and (shown.group(1) in row.fields or name.endswith("_order")):
            return True
        return any(sub.short_name.lower() == name for sub in self.model.subclasses(row.cls)) or name == "_order" and "order_with_respect_to" in row.meta

    @property
    def backrefs(self):
        """Names relationship(backref=...) puts on the class at the other side."""
        if self._backrefs is None:
            self._backrefs = set()
            for file in self.model.passing(self.model.files_with("backref")):
                if self.model.tree(file) is None:
                    continue
                for node in all_nodes(self.model.tree(file)):
                    if isinstance(node, ast.Call):
                        found = keyword_value(node, "backref")
                        for item in ast.walk(found) if found is not None else ():
                            if isinstance(item, ast.Constant) and isinstance(item.value, str):
                                self._backrefs.add(item.value)
                        if last_part(dotted_text(node.func) or "") == "backref" and node.args:
                            text = constant_value(node.args[0])
                            if isinstance(text, str):
                                self._backrefs.add(text)
        return self._backrefs

    def _sets_computed(self, info):
        """Some code gives an object of the class attributes whose names are computed, builds classes on top of it while the
        program runs, or the class only describes objects of others (typing.Protocol)."""
        if self._open_objects is None:
            if self._made is None:
                self._read_made()
            self._open_objects = set()
            for receiver, file in self._computed_stores:
                receiver = self._object_of(receiver, file)
                found = self.model.type_of(receiver, file)
                owner = self.model.class_info(found.definition) if found is not None and found.definition is not None else None
                if owner is None and isinstance(receiver, ast.Name) and receiver.id in ("self", "cls"):
                    owner = self.model.enclosing_class(receiver, file)
                if owner is not None:
                    self._open_objects.add(owner.key)
            for base, file in self._built_upon:
                definition = self.model.resolve(base, file) if dotted_text(base) else None
                owner = self.model.class_info(definition) if definition is not None and definition.file else None
                if owner is not None:
                    self._open_objects.add(owner.key)
        return any(item.key in self._open_objects or item.node is not None and any(
            last_part(dotted_text(base.value if isinstance(base, ast.Subscript) else base) or "") == "Protocol" for base in item.node.bases)
                   for item in info.mro if not isinstance(item, ExternalClass))

    def _object_of(self, receiver, file):
        """setattr(root.__class__, key, option), setattr(type(root), key, option): root is what tells the class, a parameter by the value it has without an argument."""
        if isinstance(receiver, ast.Attribute) and receiver.attr == "__class__":
            receiver = receiver.value
        elif isinstance(receiver, ast.Call) and dotted_text(receiver.func) == "type" and len(receiver.args) == 1:
            receiver = receiver.args[0]
        function = self.model.enclosing_function(receiver, file) if isinstance(receiver, ast.Name) else None
        given = next((item.default for item in parameters_of(function.node) if item.name == receiver.id), None) if function is not None else None
        return given if given is not None and self.model.type_of(receiver, file) is None else receiver

    def set_from_outside(self, name, family):
        """Some code gives the attribute to an object that may be of one of these classes."""
        keys = {item.key for info in family for item in info.mro if not isinstance(item, ExternalClass)}
        if self._made is None:
            self._read_made()
        places = [(receiver, file) for receiver, _value, _statement, file in self.model.stores_of(name)]
        for receiver, file in places + self._literal_stores.get(name, []):
            found = self.model.type_of(receiver, file)
            other = self.model.class_info(found.definition) if found is not None and found.definition is not None else None
            if found is None or other is None and found.definition is None or other is not None and other.key in keys:
                return True
        return False

    def attribute_names(self, info):
        names = set(info.attributes) | set(info.methods)
        row = self.django.model_of_class(info)
        if row is not None:
            names |= set(row.fields) | set(row.relations)
        table = self.model.web.table(info)
        return names | (set(table.columns) | set(table.relationship_info) if table is not None else set())


def relation_options(field):
    """{option: node} of a relation field, those given by their place too: ManyToManyField(Tag, "orders")."""
    options = dict(field.keywords or {})
    call = getattr(field, "node", None)
    if isinstance(call, ast.Call) and not any(isinstance(item, ast.Starred) for item in call.args):
        places = PLACES.get(last_part(field.class_name or "") or "", ())
        options.update({option: value for option, value in zip(places, call.args) if option not in options})
    return options


def texts_of(node):
    """[(text, node)] of the string elements of a literal list, tuple or set, other elements left out."""
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return [(item.value, item) for item in node.elts if isinstance(item, ast.Constant) and isinstance(item.value, str)]
    return []


__all__ = ["HAS", "MISSING", "OPEN", "Answer", "ClosedNames", "string_elements", "texts_of"]
