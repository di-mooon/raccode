"""Conditions on a value that a serializer, a form or a schema has checked already.

    for again in Validated(already_there).checks("app/views.py"): ...      # rules.already_there.Again

What a declared field promises about its value (required, not null, not blank, limits, choices, type) is written as facts about
$value; a condition on that value after the validation is asked against them. A validator of the project that changes the value
after the field (validate_<name>, clean_<name>, clean() that stores) ends the promise."""
import copy
import re

from raccode.core import MIGRATION_FILE_PATTERN, is_test_file
from raccode.flow import api as flow_module
from raccode.flow.api import FlowTooLarge, key, last_name as end_of_name
from raccode.flow.conditions import constant_of, verdict
from raccode.flow.project import always_after
from raccode.rules.already_there import Again, Fact, leaf_tests, parsed
from raccode.syntax import ast

VALUE = "$value"
CREATE = ast.parse("def create(): pass").body[0]
# Every way to a checked value goes through one of these words
READS_CHECKED_DATA = re.compile(r"\b(?:validated_data|cleaned_data)\b|\.\s*errors\b|\bdef\s+validate")
SAYS_NONE = re.compile(r"Optional|\bNone\b")
SERIALIZER_BASE = "rest_framework.serializers.BaseSerializer"
FORMS = ("django.forms.forms.BaseForm", "django.forms.Form", "django.forms.forms.Form", "django.forms.ModelForm", "django.forms.models.ModelForm", "django.forms.models.BaseModelForm")
FIELDS_WITH_TEXT = {"CharField", "EmailField", "URLField", "SlugField", "RegexField", "TextField"}
NUMBER_FIELDS = {"IntegerField", "FloatField", "DecimalField", "PositiveIntegerField", "PositiveSmallIntegerField", "SmallIntegerField", "BigIntegerField"}
SEQUENCE_FIELDS = {"ListField", "MultipleChoiceField", "ModelMultipleChoiceField"}
# Functions that get the checked data and do not change it
READS_ONLY = {"len", "bool", "dict", "set", "list", "tuple", "sorted", "str", "repr", "print", "copy", "deepcopy", "Response", "JsonResponse", "debug", "info", "warning", "error"}
# Methods that change what a serializer or a form takes, gives back or remembers
CHANGES_THE_CHECK = re.compile(
    r"__(?!str__|repr__)|(get_(fields|extra_kwargs|initial|field_names|validators|default_field_names|uniqueness\w*|declared_fields)|build_\w+|run_\w+|to_internal_value|include_extra_kwargs"
    r"|full_clean|is_valid|errors|data|validated_data|cleaned_data|fields|add_error|has_error|has_changed|_\w*clean\w*|_read_only_defaults|_writable_fields)$")
READ_OF_CHECKED = {"is_valid", "errors", "data", "instance"}
READ_OF_DATA = {"get", "items", "keys", "values", "copy", "pop", "setdefault", "update"}        # the last three: _is_put_in() looks at the key
SHOWS = {"render", "render_to_response", "TemplateResponse", "render_to_string", "Response", "JsonResponse"}
OPTIONAL_VALUES = {"BooleanField", "NullBooleanField", "FileField", "ImageField", "JSONField", "SerializerMethodField", "ReadOnlyField", "HiddenField"}


def is_true(node):
    told = constant_of(node) if node is not None else (False,)
    return None if told is None else bool(told[0])


class Validated:
    def __init__(self, known):
        self.known, self.model, self.engine = known, known.model, known.engine
        self._promises = {}

    # ---- what a field promises

    def promises(self, info, name):
        """(facts about $value, True when the key is always there, place) of one field; None when it is not known."""
        mark = (info.name, name)
        if mark not in self._promises:
            self._promises[mark] = self._promises_of(info, name)
        return self._promises[mark]

    @staticmethod
    def _changes_its_check(info):
        """A method of the project that decides about the fields, the errors or the partial check: nothing is told about such a class."""
        return any(CHANGES_THE_CHECK.match(name) for one in info.mro if getattr(one, "file", None) for name in one.own_methods)

    def _is_run_by_the_program(self, name):
        """self.validate_title("") somewhere: the field is not the only one that calls it."""
        return any(re.search(r"\.{}\s*\(".format(name), self.model.source(path) or "") for path in self.model.files_with(name) if not is_test_file(path))

    def _is_another_below(self, info, name):
        """A subclass runs this method too and has another field with the name, or changes its fields."""
        return any(name in one.own_attributes or self._changes_fields(one) or {"get_fields", "get_extra_kwargs", "build_field"} & set(one.own_methods) or any(
            isinstance(node, ast.ClassDef) and node.name == "Meta" and re.search(r"extra_kwargs|\bmodel\b", ast.unparse(node)) for node in getattr(one.node, "body", ()))
                   for one in self.model.subclasses(info) if one is not info)

    @staticmethod
    def _changes_fields(info):
        """self.fields["name"].required = False, self.fields.pop("name") in a method: the class body does not tell the options."""
        for method in info.methods.values():
            for node in ast.walk(method.node) if getattr(method, "node", None) is not None else ():
                if isinstance(node, ast.Attribute) and node.attr in ("fields", "base_fields") and isinstance(node.value, (ast.Name, ast.Call)):
                    return True
        return False

    def _promises_of(self, info, name):
        if self._changes_fields(info) or self._changes_its_check(info):
            return None
        if self.model.is_subclass(info, SERIALIZER_BASE):
            serializer = self.model.django.serializer(info)
            field = (serializer.fields or {}).get(name) if serializer is not None else None
            if field is None or field.read_only or name in (serializer.read_only or ()):
                return None
            options = self._options(field.node) if field.declared else {}
            if options is None or serializer.meta is not None and not field.declared and "extra_kwargs" in serializer.meta.attributes:
                return None
            if "source" in options or field.declared and not (field.class_name or "").startswith("rest_framework."):
                return None                 # the value stands under another key, or a field of the project makes it
            kind, model = (field.class_name or "").rsplit(".", 1)[-1], field.model_field
            if field.declared:
                null, blank, required = is_true(options.get("allow_null")), is_true(options.get("allow_blank")), True
                if "required" in options or "default" in options:
                    required = is_true(options.get("required")) if "default" not in options else True
                    null = None if "default" in options else null
            else:
                if model is None or not hasattr(model, "has_default") or model.type is None:
                    return None
                null, blank, kind = model.null, model.blank, model.type
                required = not (model.has_default or model.blank or model.null)
            return self._facts(kind, null, blank, options, field.file, getattr(field.node, "lineno", 0), "{}.{}".format(info.short_name, name)), bool(required)
        attribute = info.attributes.get(name)
        if attribute is None or not isinstance(attribute.value, ast.Call):
            return None
        options = self._options(attribute.value)
        made = self.model.resolve(attribute.value.func, attribute.file)
        if options is None or made is None or not made.external or not made.name.startswith("django.forms"):
            return None
        required = is_true(options.get("required")) if "required" in options else True
        kind = end_of_name(attribute.value)
        if required is None or not required:
            return [], True                 # a form has the key of every valid field, the value can be empty
        return self._facts(kind, False, False, options, attribute.file, attribute.line, "{}.{}".format(info.short_name, name), as_text=True), True

    @staticmethod
    def _options(node):
        if not isinstance(node, ast.Call) or any(word.arg is None for word in node.keywords):
            return None
        return {word.arg: word.value for word in node.keywords}

    @staticmethod
    def _facts(kind, null, blank, options, file, line, source, as_text=False):
        """as_text: the choice field of a form gives text whatever its choices are."""
        def fact(text, positive=True):
            return Fact(parsed(text.replace(VALUE, "value")), positive, source, file, line)
        if null is not False or kind in OPTIONAL_VALUES:
            return []
        found = [fact("value is None", False)]
        if kind in FIELDS_WITH_TEXT and blank is False:
            found.append(fact("value"))
        if kind in SEQUENCE_FIELDS and is_true(options.get("allow_empty", ast.Constant(value=True))) is False:
            found.append(fact("value"))
        if kind in NUMBER_FIELDS:
            for option, operator in (("min_value", ">="), ("max_value", "<=")):
                limit = constant_of(options[option]) if option in options else None
                if limit is not None and isinstance(limit[0], (int, float)):
                    found.append(fact("value {} {}".format(operator, limit[0])))
        if kind == "ChoiceField" and "choices" in options and blank is False:
            rows = getattr(options["choices"], "elts", ())
            choices = [constant_of(one.elts[0]) if isinstance(one, (ast.Tuple, ast.List)) and one.elts else constant_of(one) for one in rows]
            is_grouped = any(isinstance(one, (ast.Tuple, ast.List)) and isinstance(one.elts[-1:] and one.elts[-1], (ast.Tuple, ast.List, ast.Name, ast.Attribute)) for one in rows)
            if choices and all(one is not None for one in choices) and not is_grouped:
                found.append(fact("value in ({},)".format(", ".join(repr(str(one[0]) if as_text else one[0]) for one in choices))))
        return found

    # ---- where a checked value is read

    def checks(self, path, lines=None):
        module = self.engine.module(path)
        if module is None or is_test_file(path) or MIGRATION_FILE_PATTERN.search(path) or not self.model.django.used:
            return []
        found = []
        for function in module.functions if READS_CHECKED_DATA.search(module.source) else ():
            tests = [node for node in module.scope_nodes(function, ast.If, ast.IfExp) if lines is None or node.lineno in lines]
            if not tests:
                continue
            try:
                flow = module.flow(function, hidden=False)
            except FlowTooLarge:
                continue
            for node in tests:
                found += self._checks_of(module, function, flow, node)
        return found

    def _checks_of(self, module, function, flow, node):
        found = []
        whole = [node.test] + [leaf for leaf in leaf_tests(node.test) if leaf is not node.test]
        for test in whole:
            answer = self._answer(module, function, flow, test)
            if answer is not None:
                told, facts = answer
                found.append(Again(module.path, test.lineno, node.end_lineno if test is node.test else test.end_lineno, function, node, test, told, facts, "full"))
                if test is node.test:
                    break
        return found

    def _answer(self, module, function, flow, test):
        """(True or False, facts) when the promise of the field answers the condition."""
        if isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], (ast.In, ast.NotIn)) and isinstance(
                test.left, ast.Constant) and isinstance(test.left.value, str):
            holder = self._holder(module, function, flow, test.comparators[0], test)
            promise = self.promises(holder[0], test.left.value) if holder is not None and holder[1] else None
            if promise is not None and promise[1] and self.model.is_subclass(holder[0], SERIALIZER_BASE) and not self._is_put_in(module, function, test.left.value):
                info = holder[0]
                return isinstance(test.ops[0], ast.In), [Fact(test, True, "{}.{}".format(info.short_name, test.left.value), info.file, info.line)]
            return None
        if isinstance(test, ast.Attribute) and test.attr == "errors" and self._was_checked(flow, test.value, test):
            kind = self.model.type_of(test.value, module.path, function)
            info = self.model.class_info(kind) if kind is not None and kind.kind == "instance" else None
            if info is not None and self.model.is_subclass(info, SERIALIZER_BASE) and self._is_only_read(module, function, flow, test.value, test) and not self._changes_its_check(
                    info) and not any(getattr(info.methods.get(one), "file", None) for one in ("errors", "is_valid")):
                return False, [Fact(test, False, "is_valid()", "", 0)]
        for part in flow_module.walk(test):
            value = self._value(module, function, flow, part, test)
            if value is None:
                continue
            facts = value
            asked = _Put(part).visit(copy.deepcopy(test))
            if flow_module.path_names(asked) - {"value"} and not isinstance(test, ast.BoolOp):
                continue
            answer = verdict(asked, [(one.test, one.positive) for one in facts], self.known.constant(module.path))
            if answer is not None and verdict(asked, (), self.known.constant(module.path)) is None:
                return answer, facts[:1]
        return None

    def _value(self, module, function, flow, node, test, depth=0):
        """The facts of the field when the expression is the value of a checked field."""
        if depth > 3 or not isinstance(node, (ast.Name, ast.Subscript, ast.Call)):
            return None
        if isinstance(node, ast.Name):
            definitions = flow.definitions(node)
            if len(definitions) != 1:
                return None
            one = definitions[0]
            if one.kind == "param":
                return self._parameter(module, function, node.id)
            if one.kind not in ("assign", "walrus") or one.value is None:
                return None
            if any(guard for guard in flow.guards(node) if key(guard.left) == node.id):
                return None                 # the code asked before: another rule tells it
            return self._value(module, function, flow, one.value, test, depth + 1)
        name = container = None
        needs_key = False
        if isinstance(node, ast.Subscript):
            told = constant_of(node.slice)
            name, container = told[0] if told else None, node.value
        elif isinstance(node.func, ast.Attribute) and node.func.attr == "get" and node.args:
            told = constant_of(node.args[0])
            name, container, needs_key = told[0] if told else None, node.func.value, True
        if not isinstance(name, str):
            return None
        holder = self._holder(module, function, flow, container, node)
        if function.name == "validate" and holder is not None and "validate_" + name in holder[0].methods:
            return None                     # validate_title() may have given another value back
        if holder is None or function.name.startswith("clean_") and name != function.name[len("clean_"):]:
            return None                     # another field may have failed: its key is not there
        promise = self.promises(holder[0], name)
        if promise is None or not promise[0] or needs_key and not (promise[1] and holder[1]) or self._is_put_in(module, function, name):
            return None
        return promise[0]

    def _parameter(self, module, function, name):
        """validate_total(self, value): the checks of the field ran before."""
        owner = module.class_of(function)
        parameters = [one.arg for one in function.args.args]
        if owner is None or not function.name.startswith("validate_") or parameters[1:2] != [name] or function.decorator_list:
            return None
        told = function.args.args[1].annotation
        if told is not None and SAYS_NONE.search(ast.unparse(told)):
            return None                     # the author has written that None may come
        info = self.model.class_info(owner, file=module.path)
        if info is None or not self.model.is_subclass(info, SERIALIZER_BASE):
            return None
        if self._is_another_below(info, function.name[len("validate_"):]) or self._is_run_by_the_program(function.name):
            return None
        promise = self.promises(info, function.name[len("validate_"):])
        return promise[0] or None if promise is not None else None

    def _holder(self, module, function, flow, node, place, depth=0):
        """(serializer or form class, the key of a required field is there) of an expression that gives the checked data."""
        if depth > 3 or node is None:
            return None
        if isinstance(node, ast.Name):
            definitions = flow.definitions(node)
            if len(definitions) != 1:
                return None
            one = definitions[0]
            if one.kind == "param":
                return self._data_parameter(module, function, node.id) if self._uses_are_plain(module, function, node.id, place, True) else None
            return self._holder(module, function, flow, one.value, place, depth + 1) if one.kind == "assign" and one.value is not None and not self._is_changed(flow, node.id) else None
        if not isinstance(node, ast.Attribute) or node.attr not in ("validated_data", "cleaned_data"):
            return None
        source = node.value
        if node.attr == "validated_data" and function.name == "perform_create" and isinstance(source, ast.Name):
            return self._of_create(module, function, source.id, place)
        if isinstance(source, ast.Name) and source.id == "self":
            owner = module.class_of(function)
            info = self.model.class_info(owner, file=module.path) if owner is not None else None
            if info is None or not function.name.startswith("clean_") or node.attr != "cleaned_data" or not self._is_form(info) or self._is_another_below(
                    info, function.name[len("clean_"):]) or self._is_run_by_the_program(function.name):
                return None
            return info, True               # the field itself is checked before clean_<field>; other fields may have failed
        kind = self.model.type_of(source, module.path, function)
        info = self.model.class_info(kind) if kind is not None and kind.kind == "instance" else None
        if info is None or not (self.model.is_subclass(info, SERIALIZER_BASE) or self._is_form(info)):
            return None
        if not self._keeps_values(info) or not self._was_checked(flow, source, place) or not self._is_only_read(module, function, flow, source, place):
            return None
        made = flow.possible_values(source)
        partial = any(isinstance(one.node, ast.Call) and (any(word.arg in ("partial", "empty_permitted", None) for word in one.node.keywords) or end_of_name(one.node) == "get_serializer") for one in made) or not made
        return info, not partial

    def _is_only_read(self, module, function, flow, source, place):
        """The function makes the serializer itself (In(data=...), nobody else has set it up) and uses nothing of it that could change it."""
        if not isinstance(source, ast.Name):
            return False
        for one in flow.every_definition(source.id):
            made = self.model.resolve(one.value.func, module.path, function=function) if one.kind == "assign" and isinstance(one.value, ast.Call) else None
            if made is None or made.kind != "class" and end_of_name(one.value) not in ("get_serializer", "get_form"):
                return False
        return self._uses_are_plain(module, function, source.id, place)

    def _uses_are_plain(self, module, function, name, place, is_data=False):
        """Before the place the name is only read: nobody else gets the serializer (is_data: the checked data) and nothing is put into it."""
        return all(self._is_plain_use(module, function, node, place, is_data) for node in self._uses_before(module, function, name, place))

    @staticmethod
    def _uses_before(module, function, name, place):
        around = [one for one in module.nodes_below(function, ast.For, ast.AsyncFor, ast.While) if one.lineno <= place.lineno <= one.end_lineno]
        end = max([place.lineno] + [one.end_lineno for one in around])          # in a loop the lines behind it have run before
        return [node for node in module.nodes_below(function, ast.Name) if node.id == name and isinstance(node.ctx, ast.Load) and node.lineno <= end]

    def _is_plain_use(self, module, function, node, place, is_data):
        above = module.parent.get(id(node))
        if isinstance(above, ast.Attribute) and isinstance(above.ctx, ast.Load) and not is_data:
            return above.attr in READ_OF_CHECKED or above.attr in ("validated_data", "cleaned_data") and self._is_plain_use(module, function, above, place, True)
        if isinstance(above, ast.Return):
            return True
        if not is_data:                         # render(request, "a.html", {"form": form})
            while isinstance(above, (ast.Dict, ast.keyword)):
                above = module.parent.get(id(above))
            return isinstance(above, ast.Call) and end_of_name(above) in SHOWS
        if isinstance(above, ast.Assign) and above.value is node:
            return all(isinstance(one, ast.Name) and self._uses_are_plain(module, function, one.id, place, True) for one in above.targets)
        if isinstance(above, ast.Attribute):
            return above.attr in READ_OF_DATA
        if isinstance(above, ast.Call):
            return above.func is not node and end_of_name(above) in READS_ONLY
        return isinstance(above, (ast.Subscript, ast.Compare, ast.BoolOp, ast.UnaryOp, ast.If, ast.For, ast.comprehension)) or isinstance(
            above, ast.keyword) and above.arg is None or isinstance(above, ast.Dict) and None in above.keys

    def _of_create(self, module, function, name, place):
        """perform_create(self, serializer) of a REST view: create() has called is_valid(raise_exception=True) on the whole serializer."""
        owner = module.class_of(function)
        info = self.model.class_info(owner, file=module.path) if owner is not None else None
        if info is None or [one.arg for one in function.args.args][1:] != [name] or not self.model.is_subclass(info, "rest_framework.mixins.CreateModelMixin") or any(
                getattr(info.methods.get(one), "file", None) for one in ("create", "get_serializer", "get_serializer_class")) or self.model.subclasses(info) or self.known.is_opened(
                    info, "serializer_class") or not self.known.is_run_by_the_framework_only(info, function) or not self.known.is_run_by_the_framework_only(info, CREATE) or not self._uses_are_plain(module, function, name, place):
            return None
        kind = info.attributes.get("serializer_class")
        made = self.model.class_info(self.model.resolve(kind.value, kind.file)) if kind is not None and getattr(kind, "value", None) is not None else None
        return (made, True) if made is not None and self._keeps_values(made) else None

    def _is_form(self, info):
        return any(self.model.is_subclass(info, one) for one in FORMS)

    def _data_parameter(self, module, function, name):
        """validate(self, attrs) of a serializer."""
        owner = module.class_of(function)
        parameters = [one.arg for one in function.args.args]
        if owner is None or (function.name, parameters.index(name) if name in parameters else 0) != ("validate", 1):
            return None                     # create(validated_data) also gets what save(amount=None) puts in
        info = self.model.class_info(owner, file=module.path)
        if info is None or not self.model.is_subclass(info, SERIALIZER_BASE) or function.name != "validate" and not self._keeps_values(info):
            return None
        return info, False                  # partial=True leaves keys out

    @staticmethod
    def _is_changed(flow, name):
        return any(isinstance(one.ctx, ast.Store) and isinstance(one.value, ast.Name) and one.value.id == name for one in flow.nodes(ast.Subscript)) or any(
            isinstance(call.func, ast.Attribute) and call.func.attr in ("update", "setdefault") and isinstance(call.func.value, ast.Name) and call.func.value.id == name
            for call in flow.nodes(ast.Call))

    @staticmethod
    def _is_put_in(module, function, name):
        """The function itself changes the checked data under this key, or hands the data to somebody who may."""
        data = {"validated_data", "cleaned_data"} | {one.arg for one in function.args.args if one.arg != "self"}
        for node in module.scope_nodes(function, ast.Assign):
            if end_of_name(node.value) in ("validated_data", "cleaned_data") or isinstance(node.value, ast.Name) and node.value.id in data:
                data |= {one.id for one in node.targets if isinstance(one, ast.Name)}

        def is_data(node):
            return isinstance(node, (ast.Name, ast.Attribute)) and end_of_name(node) in data

        def is_same(node):
            told = constant_of(node)
            return told is None or told[0] == name
        for node in module.scope_nodes(function, ast.Subscript, ast.Call, ast.AugAssign):
            if isinstance(node, ast.AugAssign):
                if is_data(node.target):
                    return True
                continue
            if isinstance(node, ast.Subscript):
                if not isinstance(node.ctx, ast.Load) and is_data(node.value) and is_same(node.slice):
                    return True
            elif isinstance(node.func, ast.Attribute) and is_data(node.func.value) and (
                    node.func.attr in ("update", "clear", "popitem", "__setitem__") or node.func.attr in ("pop", "setdefault") and node.args and is_same(node.args[0])):
                return True
            elif end_of_name(node) not in READS_ONLY and any(isinstance(one, ast.Attribute) and one.attr in ("validated_data", "cleaned_data") or isinstance(
                    one, ast.Name) and one.id in data and one.id in {"attrs", "data", "validated_data", "cleaned_data"} for one in node.args):
                return True
        return False

    def _keeps_values(self, info):
        """No method of the class puts another value in place of a checked one."""
        if self._changes_its_check(info):
            return False
        for above in info.mro:
            for name, method in above.own_methods.items() if getattr(above, "file", None) else ():
                if name.startswith(("validate_", "clean_")) or name in ("to_internal_value", "run_validation", "get_fields", "_clean_fields", "full_clean"):
                    return False
                if name in ("validate", "clean") and not self._gives_data_back(method.node, name):
                    return False
        return not info.unknown_base

    @staticmethod
    def _gives_data_back(function, name):
        """validate() and clean() return what they got, and nothing in them can change it."""
        def is_data(node):
            return node is None or isinstance(node, ast.Name) and node.id in names or end_of_name(node) == "cleaned_data" or isinstance(
                node, ast.Call) and end_of_name(node) == name and end_of_name(getattr(node.func, "value", None)) == "super"
        names = {one.arg for one in function.args.args[1:2]}
        for node in ast.walk(function):
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and is_data(node.value):
                names.add(node.targets[0].id)
        for node in ast.walk(function):
            if isinstance(node, ast.Call) and end_of_name(getattr(node.func, "value", None)) == "self" and node.func.attr != "add_error":
                return False                    # self.tidy() may reach self.cleaned_data
            if isinstance(node, ast.Subscript) and not isinstance(node.ctx, ast.Load) or isinstance(node, ast.Return) and not is_data(node.value):
                return False
            if isinstance(node, ast.AugAssign) and is_data(node.target):
                return False
            if isinstance(node, ast.Assign) and any(isinstance(one, ast.Name) and one.id in names for one in node.targets) and not is_data(node.value):
                return False
            if isinstance(node, ast.Call) and not is_data(node) and (isinstance(node.func, ast.Attribute) and node.func.attr in ("update", "pop", "popitem", "clear", "setdefault")
                                                                     or end_of_name(node) not in READS_ONLY and any(map(is_data, node.args + [word.value for word in node.keywords if word.arg]))):
                return False
        return True

    @staticmethod
    def _was_checked(flow, source, place):
        """is_valid() was true on every way to the place."""
        name = key(source)

        def is_same(asked):                 # s = In(...); s.is_valid(); s = In(...): another object under the name
            if not isinstance(source, ast.Name):
                return True
            return len(flow.every_definition(name)) == 1 or isinstance(asked, ast.Name) and set(map(id, flow.definitions(asked))) == set(map(id, flow.definitions(source)))
        if any(guard.positive and isinstance(guard.left, ast.Call) and end_of_name(guard.left) == "is_valid" and key(guard.left.func.value) == name and is_same(guard.left.func.value)
               for guard in flow.guards(place, strict=False) if isinstance(getattr(guard.left, "func", None), ast.Attribute)):
            return True
        calls = [call for call in flow.nodes(ast.Call) if isinstance(call.func, ast.Attribute) and call.func.attr == "is_valid" and key(call.func.value) == name and is_same(call.func.value) and any(
            word.arg == "raise_exception" and is_true(word.value) for word in call.keywords)]
        return bool(calls) and always_after(flow, calls, place)


class _Put(ast.NodeTransformer):
    """The checked expression of a condition becomes the name `value`."""

    def __init__(self, part):
        self.text = ast.dump(part)

    def visit(self, node):
        if isinstance(node, ast.expr) and ast.dump(node) == self.text:
            return ast.Name(id="value", ctx=ast.Load())
        return self.generic_visit(node)
