"""Where a value stands: the slot of a literal or of a constant. Part of the search for repeated constants (slots/api.py).

A slot is one place of the program for values, the same one wherever the code speaks of it: a field of a class (order.status, filter(status=...),
Order(status=...)), a parameter of one function, the result of one function, a key of one container (request.session[...]), an argument of one
library call. It is found by types; a place that cannot be resolved has no slot, and the search stays silent there."""
import ast

from raccode.model.base import FUNCTION_NODES, ExternalClass, Record, constant_value, dotted_text, keyword_value, last_part, parent_pairs
from raccode.slots.vocabulary import literal_of

QUERY_METHODS = {"filter", "exclude", "get", "create", "get_or_create", "update_or_create", "update", "aget", "acreate", "aget_or_create",
                 "aupdate_or_create", "aupdate", "annotate", "alias", "aggregate", "aaggregate", "filter_by"}
FIELD_METHODS = QUERY_METHODS - {"annotate", "alias", "aggregate", "aaggregate"}   # their own keywords name new columns, not fields
CONDITIONS = {"Q", "When"}   # django.db.models: keywords are lookups of the queryset around them
EXACT_LOOKUPS = {"in", "exact", "iexact", "ne"}
TEXT_FIELDS_OF_SERIALIZER = {"ChoiceField", "MultipleChoiceField", "TypedChoiceField", "TypedMultipleChoiceField", "ChoiceFilter", "MultipleChoiceFilter"}
VALIDATED = {"validated_data", "cleaned_data"}
KEY_METHODS = {"get", "pop", "setdefault"}
MAXIMUM_DEPTH = 5
MAXIMUM_ALIASES = 3   # Tag = ToolTag, ToolTag = Literal["tool"]
EQUALITY = (ast.Eq, ast.NotEq, ast.Is, ast.IsNot)
MEMBERSHIP = (ast.In, ast.NotIn)


class Slot(Record):
    """key: the same for every mention of the place. label: how to name it to a person. vocabulary: the names it is declared with, None when it is
    not declared. how: field, parameter, result, key, argument, variable, member (an expression whose type is an enum). one_row: the field is unique,
    its value names one row of the data. of_library: a parameter, an attribute or a container of a library: every program puts values of its own there."""
    __slots__ = ("key", "label", "vocabulary", "how", "node", "file", "literal_type", "owner", "one_row", "of_library")


class Place(Record):
    """slot, and form: compare, membership, keyword, positional, assign, default, return, case, lookup, key."""
    __slots__ = ("slot", "form", "node")


class Places:
    def __init__(self, vocabularies):
        self.vocabularies = vocabularies
        self.let_go()

    def let_go(self):
        self._parents, self._slots, self._declared = {}, {}, {}

    @property
    def model(self):
        return self.vocabularies.model

    def parents(self, file):
        if file not in self._parents:
            tree = self.model.tree(file)
            self._parents[file] = dict(parent_pairs(tree)) if tree is not None else {}
        return self._parents[file]

    # ---- from a value to the slots it stands in ----
    def of_value(self, node, file):
        """[Place] of a literal or of a named constant: what it is compared with, passed to, stored in."""
        parents = self.parents(file)
        found, inside_collection = [], False
        while True:
            parent = parents.get(node)
            if isinstance(parent, (ast.Tuple, ast.List, ast.Set)) and not inside_collection and isinstance(getattr(parent, "ctx", ast.Load()), ast.Load):
                inside_collection = True
            elif isinstance(parent, ast.IfExp) and parent.test is not node:
                pass
            elif isinstance(parent, ast.BoolOp):
                for sibling in parent.values:   # order.status or "new"
                    if sibling is not node and not inside_collection:
                        self._add(found, self.of_expression(sibling, file), "default", node)
            elif isinstance(parent, ast.Attribute) and parent.attr == "value":   # Status.PAID.value
                pass
            elif isinstance(parent, ast.Call) and len(parent.args) == 1 and parent.args[0] is node and last_part(dotted_text(parent.func) or "") in ("Value", "str", "frozenset", "set", "tuple", "list"):
                pass
            else:
                break
            node = parent
        self._around(found, node, parent, file, inside_collection)
        return found

    @staticmethod
    def _add(found, slot, form, node):
        if slot is not None:
            found.append(Place(slot=slot, form=form, node=node))

    def _around(self, found, node, parent, file, collection):
        if isinstance(parent, ast.Compare):
            self._compared(found, node, parent, file, collection)
        elif isinstance(parent, (ast.MatchValue, ast.MatchOr)):
            subject = parent
            parents = self.parents(file)
            while isinstance(subject, (ast.MatchValue, ast.MatchOr)):
                subject = parents.get(subject)
            statement = parents.get(subject) if isinstance(subject, ast.match_case) else None
            if isinstance(statement, ast.Match):
                self._add(found, self.of_expression(statement.subject, file), "case", node)
        elif isinstance(parent, ast.keyword):
            call = self.parents(file).get(parent)
            if isinstance(call, ast.Call) and parent.arg:
                for slot, form in self.of_argument(call, parent.arg, file, collection):
                    self._add(found, slot, form, node)
        elif isinstance(parent, ast.Call) and node in parent.args and not any(isinstance(item, ast.Starred) for item in parent.args):
            for slot, form in self.of_argument(parent, parent.args.index(node), file, collection):
                self._add(found, slot, form, node)
        elif isinstance(parent, (ast.Assign, ast.AnnAssign)) and node is parent.value and not collection:
            for target in parent.targets if isinstance(parent, ast.Assign) else [parent.target]:
                self._add(found, self.of_expression(target, file), "assign", node)
        elif isinstance(parent, ast.Return) and not collection:
            function = self.model.enclosing_function(parent, file)
            self._add(found, self.of_result(function), "return", node)
        elif isinstance(parent, ast.arguments):
            self._add(found, self._defaulted(node, parent, file), "default", node)
        elif isinstance(parent, ast.Dict) and node in parent.values and not collection:
            key = parent.keys[parent.values.index(node)]
            for slot in self._entry(parent, constant_value(key), file):
                self._add(found, slot, "keyword", node)
        elif isinstance(parent, ast.Subscript) and node is parent.slice:
            self._add(found, self.of_keys(parent.value, file), "key", node)

    def _compared(self, found, node, compare, file, collection):
        if len(compare.ops) != 1:
            return
        operator, other = compare.ops[0], compare.comparators[0]
        if node is compare.left:
            if isinstance(operator, EQUALITY) and not collection:
                self._add(found, self.of_expression(other, file), "compare", node)
            elif isinstance(operator, MEMBERSHIP) and not collection:   # "key" in request.session
                self._add(found, self.of_keys(other, file), "key", node)
        elif isinstance(operator, EQUALITY) and not collection or isinstance(operator, MEMBERSHIP) and collection:
            self._add(found, self.of_expression(compare.left, file), "membership" if collection else "compare", node)

    def _defaulted(self, node, arguments, file):
        function = self.parents(file).get(arguments)
        info = self.model.function_info(function, file) if isinstance(function, FUNCTION_NODES) else None
        for parameter in info.parameters if info is not None else ():
            if parameter.default is node:
                return self.of_parameter(info, parameter)
        return None

    def _entry(self, dictionary, name, file):
        """Slots of {"status": ...} where the dictionary is passed as fields: Order(**{...}), defaults={...}, Order.objects.create(**{...})."""
        parents = self.parents(file)
        parent = parents.get(dictionary)
        if not isinstance(name, str) or not isinstance(parent, ast.keyword):
            return []
        call = parents.get(parent)
        if parent.arg is None:
            return [slot for slot, _form in self.of_argument(call, name, file, False)]
        if parent.arg in ("defaults", "create_defaults") and isinstance(call.func, ast.Attribute) and call.func.attr.endswith("or_create"):
            return [slot for slot, _form in self.of_argument(call, name, file, False)]
        return []

    # ---- arguments ----
    def of_argument(self, call, which, file, collection):
        """[(Slot, form)] of an argument: which is its keyword or its position."""
        if isinstance(call.func, ast.Attribute):
            method = call.func.attr
            if which == 0 and method in KEY_METHODS and not collection:
                slot = self.of_keys(call.func.value, file)
                if slot is not None:
                    return [(slot, "key")]
            if which == 1 and method in KEY_METHODS and not collection:
                slot = self.of_expression(call, file)
                return [(slot, "default")] if slot is not None else []
            if isinstance(which, str) and method in FIELD_METHODS:
                receiver = self.model.type_of(call.func.value, file)
                if receiver is not None and receiver.kind in ("queryset", "manager"):
                    slot = self.of_lookup(receiver.params[0] if receiver.params else None, which, collection)
                    return [(slot, "lookup")] if slot is not None else []
        name = last_part(dotted_text(call.func) or "")
        if which in ("default", "server_default", "initial"):   # status = CharField(choices=..., default="new")
            slot = self._declared_with(call, file)
            if slot is not None:
                return [(slot, "declaration")]
        if name == "getattr" and which == 2 and isinstance(call.func, ast.Name):
            slot = self.of_expression(call, file)
            return [(slot, "default")] if slot is not None else []
        if name in CONDITIONS and isinstance(which, str):
            definition = self.model.resolve(call.func, file) if dotted_text(call.func) else None
            if definition is not None and definition.external == "django":
                slot = self.of_lookup(self._row_around(call, file), which, collection) if which not in ("then", "condition") else None
                return [(slot, "lookup")] if slot is not None else []
        slot = self._argument_slot(call, which, file)
        return [(slot, "keyword" if isinstance(which, str) else "positional")] if slot is not None else []

    def _declared_with(self, call, file):
        """Slot of the class attribute whose declaration the call is."""
        statement = self.parents(file).get(call)
        if not isinstance(statement, (ast.Assign, ast.AnnAssign)) or statement.value is not call or not isinstance(self.parents(file).get(statement), ast.ClassDef):
            return None
        target = statement.targets[0] if isinstance(statement, ast.Assign) else statement.target
        return self.of_expression(target, file) if isinstance(target, ast.Name) else None

    def _row_around(self, node, file):
        """Row type of the queryset whose method holds a Q(...) or When(...)."""
        parents = self.parents(file)
        node = parents.get(node)
        while node is not None and not isinstance(node, ast.stmt):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in QUERY_METHODS:
                receiver = self.model.type_of(node.func.value, file)
                if receiver is not None and receiver.kind in ("queryset", "manager"):
                    return receiver.params[0] if receiver.params else None
            node = parents.get(node)
        return None

    def of_lookup(self, row, lookup, collection):
        """Field at the end of «order__status__in»."""
        if row is None or row.definition is None or not self.model.django.used:
            return None
        parts = lookup.split("__")
        if len(parts) > 1 and parts[-1] in EXACT_LOOKUPS:
            parts = parts[:-1]
        elif collection:
            return None
        path = self.model.django.path(row, "__".join(parts))
        if not path or not hasattr(path[-1], "choices"):
            return None
        return self.of_field(path[-1])

    def _argument_slot(self, call, which, file):
        if not dotted_text(call.func) and not isinstance(call.func, ast.Attribute):
            return None
        called = self.model.type_of(call.func, file)
        if called is not None and called.kind == "class" and isinstance(which, str):
            info = self.model.class_info(called.definition) if called.definition is not None else None
            if info is not None:
                slot = self.of_member(info, which) if "__init__" not in info.methods else None
                if slot is not None:
                    return slot
        for info in self.model.resolve_call(call, file)[:1]:
            return self._parameter_slot(info, call, which)
        if called is not None and called.kind == "function" and called.definition is not None and called.definition.external:
            return self._library_argument(called.definition.name, which)
        definition = self.model.resolve(call.func, file) if dotted_text(call.func) else None
        if definition is not None and definition.external and definition.kind != "module":
            return self._library_argument(definition.name, which)
        return None

    @staticmethod
    def _library_argument(name, which):
        if name.startswith("builtins."):
            return None
        return Slot(key=("argument", name, which), label="{}({})".format(last_part(name), which if isinstance(which, str) else "argument {}".format(which + 1)), how="argument",
                    of_library=True)

    def _parameter_slot(self, info, call, which):
        parameters = [item for item in info.parameters if item.kind in ("positional", "keyword")]
        if isinstance(which, str):
            found = [item for item in parameters if item.name == which]
        else:
            bound = info.cls is not None and not info.is_static and not self._is_unbound(info, call)
            positional = [item for item in parameters if item.kind == "positional"]
            index = which + (1 if bound else 0)
            found = positional[index:index + 1]
        return self.of_parameter(info, found[0]) if found else None

    @staticmethod
    def _is_unbound(info, call):
        """Base.method(self, ...): the first argument is the object."""
        return isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name) and info.cls is not None \
            and call.func.value.id == info.cls.short_name and not info.is_classmethod and info.name != "__init__"

    def of_parameter(self, info, parameter):
        key = ("parameter", info.file, info.line, info.name, parameter.name)
        if key not in self._slots:
            vocabulary, literal_type = self._of_annotation(parameter.annotation, info.file)
            self._slots[key] = Slot(key=key, label="{} of {}()".format(parameter.name, info.qualname), how="parameter", vocabulary=vocabulary,
                                    literal_type=literal_type, node=info.node, file=info.file)
        return self._slots[key]

    def of_result(self, info):
        if info is None:
            return None
        key = ("result", info.file, info.line, info.name)
        if key not in self._slots:
            vocabulary, literal_type = self._of_annotation(info.node.returns, info.file)
            self._slots[key] = Slot(key=key, label="the result of {}()".format(info.qualname), how="result", vocabulary=vocabulary,
                                    literal_type=literal_type, node=info.node, file=info.file)
        return self._slots[key]

    # ---- declarations ----
    def _of_annotation(self, annotation, file):
        """(vocabulary of an annotation that names an enum, True for Literal["a", "b"])."""
        if annotation is None:
            return None, False
        if self._is_literal_type(annotation, file):
            return None, True
        return self._of_type(self.model.types.annotation_type(annotation, file)), False

    def is_typed_with_literal(self, annotation, file):
        return annotation is not None and self._is_literal_type(annotation, file)

    def _is_literal_type(self, node, file, depth=0, quoted=False, member=None):
        """The type has Literal[...] in it, also under another name: from typing import Literal as OneOf, Tag = Literal["tool"], "Tag".
        member: only a Literal that holds this value counts."""
        others = set()
        for item in ast.walk(node):
            if member is not None and isinstance(item, ast.Subscript) and all(literal_of(part) != member for part in ast.walk(item.slice)):
                others.add(item.value)   # looked at before its parts: Literal["always", "never"] says nothing about "auto"
            if item in others:
                continue
            if isinstance(item, ast.Constant) and isinstance(item.value, str):   # an annotation in quotes; the text of Annotated[str, "a comment"] is no type
                try:
                    inner = ast.parse(item.value.strip(), mode="eval").body
                except (SyntaxError, ValueError):
                    continue
                if not isinstance(inner, ast.Constant) and self._is_literal_type(inner, file, depth, True, member):
                    return True
            if not isinstance(item, (ast.Name, ast.Attribute)):
                continue
            name = dotted_text(item)
            if last_part(name or "") == "Literal":
                return True
            definition = self.model.resolve(name if quoted else item, file) if name and depth < MAXIMUM_ALIASES else None
            if definition is None:
                continue
            if definition.external and last_part(definition.name) == "Literal":
                return True
            if definition.kind == "constant" and definition.file:   # type Tag = ... of Python 3.12 holds its value in the statement
                value = definition.node.value if type(definition.node).__name__ == "TypeAlias" else self.model.value_of(definition)
                if value is not None and self._is_literal_type(value, definition.file, depth + 1, False, member):
                    return True
        return False

    def is_literal_typed(self, node, file):
        """The value is given to a name whose own annotation is Literal[...]: the type checker compares the two, a constant would only hide the text from it.
        Also as a member of a list and as the default of a field: Field("tool"), Field(default="tool"). The members of Literal[...] themselves are the type."""
        parents = self.parents(file)
        parent, member = parents.get(node), None
        while isinstance(parent, (ast.Tuple, ast.List, ast.Set, ast.Dict, ast.IfExp, ast.BoolOp)):
            if not isinstance(parent, (ast.IfExp, ast.BoolOp)) and member is None:   # dict[str, tuple[Literal["always", "never"], str]]: not every value inside is of the Literal
                member = literal_of(node)
            node, parent = parent, parents.get(parent)
        if isinstance(parent, ast.Subscript) and node is parent.slice:
            return self._is_literal_type(parent.value, file)
        call = parents.get(parent) if isinstance(parent, ast.keyword) and parent.arg == "default" else parent
        if isinstance(call, ast.Call) and (call is not parent or call.args[:1] == [node]):
            node, parent = call, parents.get(call)
        annotation = None
        if isinstance(parent, ast.AnnAssign) and parent.value is node:
            annotation = parent.annotation
        elif isinstance(parent, ast.arguments):
            positional = parent.posonlyargs + parent.args
            pairs = list(zip(positional[len(positional) - len(parent.defaults):], parent.defaults)) + list(zip(parent.kwonlyargs, parent.kw_defaults))
            annotation = next((argument.annotation for argument, default in pairs if default is node), None)
        return annotation is not None and self._is_literal_type(annotation, file, member=member)

    def _of_type(self, found):
        """Vocabulary of an object whose class is an enum of the project."""
        if found is None or found.kind != "instance" or found.definition is None or not found.definition.file:
            return None
        info = self.model.class_info(found.definition)
        if info is None or not (self.model.is_subclass(info, "enum.Enum") or self.model.is_subclass(info, "django.db.models.Choices")):
            return None
        return self.vocabularies.of_class(info)

    # ---- fields ----
    def of_field(self, field):
        """Slot of a model field; its choices are the declared names."""
        if field.type in ("ForeignKey", "OneToOneField", "ManyToManyField", "BooleanField", "NullBooleanField"):
            return None
        key = ("field", field.file, field.line, field.name)
        if key not in self._slots:
            vocabulary = self.vocabularies.of_choices(field.choices, field.file) if field.choices is not None else None
            self._slots[key] = Slot(key=key, label="field {}".format(field.name), how="field", vocabulary=vocabulary, node=field.node, file=field.file,
                                    owner=(getattr(field.model, "short_name", None), field.name), one_row=field.unique is True or field.primary_key is True)
        return self._slots[key]

    def of_member(self, info, name):
        """Slot of an attribute of a class: the field of a model, a column, a declared or assigned attribute."""
        if isinstance(info, ExternalClass):
            return None
        model = self.model.django.model_of_class(info) if self.model.django.used else None
        if model is not None and name in model.fields:
            return self.of_field(model.fields[name])
        first, nearest = None, None   # the first class that has the field names the slot; the nearest annotation says what this class allows
        for item in info.mro:
            if isinstance(item, ExternalClass):
                continue
            own = item.own_attributes.get(name)
            if nearest is None and own is not None and own.annotation is not None:
                nearest = own
                if self._is_literal_type(own.annotation, own.file):
                    return self._narrowed(nearest)
            if name in item.own_methods:
                return self.of_result(item.own_methods[name]) if item.own_methods[name].is_property else None
            if name in item.own_attributes:
                first = item.own_attributes[name]
        if first is None or first.name.isupper():
            return None
        key = ("field", first.file, first.line, name)
        if key not in self._slots:
            vocabulary, literal_type = self._of_attribute(first)
            self._slots[key] = Slot(key=key, label="field {} of {}".format(name, first.owner.short_name), how="field", vocabulary=vocabulary,
                                    literal_type=literal_type, node=first.assignments[0][2], file=first.file, owner=(first.owner.short_name, name))
        return self._slots[key]

    def _narrowed(self, attribute):
        """type: Literal["tool"] in a subclass, whatever a base class declares: the values stand in the annotation."""
        key = ("field", attribute.file, attribute.line, attribute.name)
        if key not in self._slots:
            self._slots[key] = Slot(key=key, label="field {} of {}".format(attribute.name, attribute.owner.short_name), how="field", literal_type=True,
                                    node=attribute.assignments[0][2], file=attribute.file, owner=(attribute.owner.short_name, attribute.name))
        return self._slots[key]

    def _of_attribute(self, attribute):
        annotation = attribute.annotation
        if annotation is not None:
            inner = annotation
            if isinstance(annotation, ast.Subscript) and last_part(dotted_text(annotation.value) or "") in ("Mapped", "ClassVar", "Final"):
                inner = annotation.slice
            vocabulary, literal_type = self._of_annotation(inner, attribute.file)
            if vocabulary is not None or literal_type:
                return vocabulary, literal_type
        call = attribute.value
        if isinstance(call, ast.Call) and not attribute.in_init:   # Column(Enum(Status)), ChoiceField(choices=Status.choices)
            choices = keyword_value(call, "choices")
            if choices is not None:
                return self.vocabularies.of_choices(choices, attribute.file), False
            kinds = list(call.args[:2]) + [word.value for word in call.keywords if word.arg in ("type_", "sa_type")]
            column = keyword_value(call, "sa_column")
            if isinstance(column, ast.Call):
                kinds += column.args[:2]
            for kind in kinds:
                found = self.vocabularies.of_choices(kind, attribute.file) if isinstance(kind, (ast.Call, ast.Name, ast.Attribute)) else None
                if found is not None and found.is_enum:
                    return found, False
        return None, False

    # ---- from an expression to its slot ----
    def of_expression(self, node, file, depth=0):
        """Slot an expression reads; None when it is not known."""
        if depth > MAXIMUM_DEPTH or node is None:
            return None
        key = (file, node.lineno, node.col_offset, node.end_lineno, node.end_col_offset, type(node).__name__) if hasattr(node, "lineno") else None
        if key in self._declared:
            return self._declared[key]
        self._declared[key] = None   # a name that is computed from itself
        found = self._expression(node, file, depth)
        if (found is None or found.vocabulary is None and not found.literal_type) and not isinstance(node, (ast.Constant, ast.Compare)):
            whole = node.value if isinstance(node, ast.Attribute) and node.attr == "value" else node   # order.status.value: the value of the enum
            vocabulary = self._of_type(self.model.type_of(whole, file)) if getattr(whole, "ctx", None) is None or isinstance(whole.ctx, ast.Load) else None
            if vocabulary is not None:
                found = Slot(key=found.key if found is not None else ("member",) + vocabulary.key, label=found.label if found is not None else ast.unparse(node)[:60],
                             how=found.how if found is not None else "member", vocabulary=vocabulary, node=node, file=file)
        self._declared[key] = found
        return found

    def _expression(self, node, file, depth):
        if isinstance(node, ast.Await):
            return self.of_expression(node.value, file, depth + 1)
        if isinstance(node, ast.NamedExpr):
            return self.of_expression(node.value, file, depth + 1)
        if isinstance(node, ast.Attribute):
            return self._attribute(node, file, depth)
        if isinstance(node, ast.Name):
            return self._name(node, file, depth)
        if isinstance(node, ast.Call):
            return self._call(node, file, depth)
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str):
            return self._item(node.value, node.slice.value, file, depth)
        return None

    def _attribute(self, node, file, depth):
        if node.attr == "value":
            inner = self.of_expression(node.value, file, depth + 1)
            if inner is not None and inner.vocabulary is not None and inner.vocabulary.is_enum:
                return inner
        definition = self.model.resolve(node.value, file) if dotted_text(node.value) else None
        if definition is not None and definition.external and definition.name in ("django.conf.settings", "django.conf.LazySettings"):
            return Slot(key=("setting", node.attr), label="settings." + node.attr, how="setting")
        receiver = self.model.type_of(node.value, file)
        if receiver is None or receiver.kind not in ("instance", "class") or receiver.definition is None:
            return None
        if receiver.definition.file:
            info = self.model.class_info(receiver.definition)
            return self.of_member(info, node.attr) if info is not None else None
        return Slot(key=("field", receiver.name, node.attr), label="{}.{}".format(last_part(receiver.name), node.attr), how="library", of_library=True)

    def _name(self, node, file, depth):
        frames = self.model.frames(node, file)
        if not frames:
            return None
        if len(frames) > 1 and isinstance(frames[-1].node, ast.ClassDef):   # status: str = "new" in a class body
            info = self.model.class_info(frames[-1].node, file)
            return self.of_member(info, node.id) if info is not None and isinstance(node.ctx, ast.Store) and not node.id.isupper() else None
        if len(frames) == 1 or not isinstance(frames[-1].node, FUNCTION_NODES):
            return None
        scope = self.model.scope(frames[-1].node)
        if node.id in scope.globals or not scope.binds(node.id) or node.id in scope.poisoned:
            return None
        function = self.model.function_at(frames[-1].node, file)
        if isinstance(node.ctx, ast.Load):
            around = self.model.around(frames, node)
            bindings = [binding for binding, _flag in scope.reaching(node.id, frames[-1].steps, around)]
        else:
            bindings = []
        if len(bindings) == 1 and bindings[0].kind == "parameter" and bindings[0].parameter.kind in ("positional", "keyword"):
            return self.of_parameter(function, bindings[0].parameter)
        if len(bindings) == 1 and bindings[0].kind in ("assign", "annotation") and bindings[0].path == () and bindings[0].value is not None:
            if bindings[0].annotation is not None:
                vocabulary, literal_type = self._of_annotation(bindings[0].annotation, file)
                if vocabulary is not None or literal_type:
                    return Slot(key=("variable", file, frames[-1].node.lineno, node.id), label=node.id, how="variable", vocabulary=vocabulary, literal_type=literal_type)
            found = self.of_expression(bindings[0].value, file, depth + 1)
            if found is not None:
                return found
        return Slot(key=("variable", file, frames[-1].node.lineno, node.id), label="{} in {}()".format(node.id, frames[-1].node.name), how="variable",
                    node=frames[-1].node, file=file)

    def _call(self, node, file, depth):
        name = last_part(dotted_text(node.func) or "")
        if name == "getattr" and isinstance(node.func, ast.Name) and len(node.args) >= 2 and isinstance(constant_value(node.args[1]), str):
            receiver = self.model.type_of(node.args[0], file)
            info = self.model.class_info(receiver.definition) if receiver is not None and receiver.kind == "instance" and receiver.definition is not None else None
            return self.of_member(info, node.args[1].value) if info is not None else None
        if name == "str" and isinstance(node.func, ast.Name) and len(node.args) == 1:
            return self.of_expression(node.args[0], file, depth + 1)
        if isinstance(node.func, ast.Attribute) and node.func.attr in KEY_METHODS and node.args and isinstance(constant_value(node.args[0]), str):
            found = self._item(node.func.value, node.args[0].value, file, depth)
            if found is not None:
                return found
        for info in self.model.resolve_call(node, file)[:1]:
            return self.of_result(info) if info.name != "__init__" else None
        called = self.model.type_of(node.func, file) if isinstance(node.func, (ast.Name, ast.Attribute)) else None
        if called is not None and called.kind == "function" and called.definition is not None and called.definition.external and not called.definition.name.startswith("builtins."):
            return Slot(key=("result", called.definition.name), label="{}()".format(last_part(called.definition.name)), how="library", of_library=True)
        return None

    def _item(self, container, name, file, depth):
        """validated_data["status"], attrs["status"]: a field of the serializer or form, or a key of a known container."""
        receiver = self.model.type_of(container, file)
        if receiver is not None and receiver.kind == "instance" and receiver.definition is not None and receiver.definition.file:
            info = self.model.class_info(receiver.definition)
            if info is not None and self.model.is_subclass(info, "builtins.dict"):   # TypedDict
                return self.of_member(info, name)
        owner = self._validated_by(container, file)
        if owner is not None:
            slot = self._serializer_field(owner, name)
            if slot is not None:
                return slot
        base = self.of_expression(container, file, depth + 1)
        if base is None:
            return None
        return Slot(key=("item", base.key, name), label="{}[{!r}]".format(base.label, name), how="item", node=base.node, file=base.file, of_library=base.of_library)

    def _validated_by(self, node, file):
        """Class of the serializer or form whose checked values the expression is."""
        if isinstance(node, ast.Attribute) and node.attr in VALIDATED:
            receiver = self.model.type_of(node.value, file)
            return self.model.class_info(receiver.definition) if receiver is not None and receiver.kind == "instance" and receiver.definition is not None else None
        if isinstance(node, ast.Name) and node.id in ("validated_data", "attrs", "data"):
            function = self.model.enclosing_function(node, file)
            if function is not None and function.cls is not None and function.name in ("validate", "create", "update") and any(
                    item.name == node.id for item in function.parameters) and self.model.is_subclass(function.cls, "rest_framework.serializers.BaseSerializer"):
                return function.cls
        return None

    def _serializer_field(self, info, name):
        if not self.model.django.used:
            return None
        found = self.model.django.serializer(info)
        field = (found.fields or {}).get(name) if found is not None else None
        if field is not None and not field.declared and hasattr(field.model_field, "choices"):
            return self.of_field(field.model_field)
        return self.of_member(info, name)

    # ---- keys ----
    def of_keys(self, container, file):
        """The set of keys of one container: request.session, os.environ, a JSON field."""
        if last_part(dotted_text(container) or "") in ("Literal", "Annotated"):   # a type, not a container
            return None
        base = self.of_expression(container, file)
        if base is None:
            definition = self.model.resolve(container, file) if dotted_text(container) else None
            if definition is None or definition.kind == "module" or definition.kind == "class" or definition.external and last_part(definition.name) in ("Literal", "Annotated"):
                return None
            return Slot(key=("keys", definition.name), label="the keys of " + last_part(definition.name), how="key", of_library=bool(definition.external))
        if base.how == "variable":
            return None
        return Slot(key=("keys", base.key), label="the keys of " + base.label, how="key", node=base.node, file=base.file, of_library=base.of_library)
