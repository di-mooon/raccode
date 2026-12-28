"""unchecked_choices.py - a value of the request goes past every check into a model field that has a limit: choices, validators, a picture.

FRAMEWORK_IGNORES/choices-not-checked:

    order.status = request.data.get("status")      # any text is saved, and no list of orders by status has the row
    order.save()

Django compares choices in Field.validate(), and only full_clean() calls it: a form and a serializer do, save(), create() and update() do not.
Named only with the place that decides by the field (a comparison, a filter): a value that is only shown harms nobody.
Silent when anything of the view may check the value: a comparison, a table it is looked up in, a function that gets it or the whole body, a form, a serializer.

FRAMEWORK_IGNORES/validators-not-run:
    rating = PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(5)])
    Review.objects.create(rating=int(request.data["rating"]))      # 1000 is saved and counted in the average
    profile.avatar = request.FILES["avatar"]                       # any file is saved, only the ImageField of a form opens it

full_clean() again is the only one that runs them. The limit is named with the line of the model. The formats of a text are left out (EmailField, URLField,
validators of a CharField): who sends a wrong address mostly harms himself. Silent for a view that no address leads to: nobody includes its urls, or an earlier address
is the same (Django takes the first that fits). int(), float() and Decimal() say nothing about a limit, an attribute of a file (size, content_type) does."""
import re

from raccode.core import CHECK, MIGRATION_FILE_PATTERN, is_silent_rule, is_test_file
from raccode.model.base import ExternalClass, all_nodes, dotted_text
from raccode.shared import files_with, project_model
from raccode.syntax import ast

CHOICES_RULE = "FRAMEWORK_IGNORES/choices-not-checked"
LIMITS_RULE = "FRAMEWORK_IGNORES/validators-not-run"
VIEW_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
BODIES = re.compile(r"(?:self\.)?request\.(?:data|POST|GET|query_params)(?:\.(?:copy|dict)\(\))?\Z|json\.loads\((?:self\.)?request\.body(?:\.decode\([^()]*\))?\)\Z")
READS_WHAT_WAS_SENT = re.compile(r"\brequest\.(?:data|POST|GET|query_params|body)\b")
SAME_TEXT = {"strip", "lower", "upper", "lstrip", "rstrip"}
CHECKS_ALL = {"is_valid", "full_clean", "clean_fields", "run_validation", "validate", "model_validate", "parse_obj"}
# calls that take a value and say nothing about it
ONLY_SAYS = {"Response", "JsonResponse", "HttpResponse", "print", "debug", "info", "warning", "error", "exception", "critical", "log", "success", "format", "append", "bool", "len", "str"}
QUERIES = {"filter", "exclude", "get", "create", "acreate", "update", "aupdate", "get_or_create", "update_or_create", "aget_or_create", "aupdate_or_create", "get_object_or_404", "aget", "count"}
WRITES_FIELDS = {"create", "acreate", "get_or_create", "update_or_create", "aget_or_create", "aupdate_or_create", "update", "aupdate"}
SAVING_CALLS = {"save", "asave", "bulk_create", "abulk_create", "bulk_update", "abulk_update"}
REFUSES_TEXT = {"BooleanField", "NullBooleanField"}   # to_python() of any other text is an error
PASSES_ON = (ast.BoolOp, ast.IfExp, ast.Dict, ast.List, ast.Tuple, ast.JoinedStr, ast.FormattedValue, ast.keyword, ast.BinOp, ast.UnaryOp, ast.Await, ast.Starred)
TEXT_FIELD = re.compile(r"(?:Char|Text|Email|URL|Slug|Phone\w*)Field\Z")
TO_A_NUMBER = {"int", "float", "Decimal"}
OF_THE_USER = re.compile(r"(?:self\.)?request\.user\.(\w+)\Z")
STAND_INS = re.compile(r"(?i)(?:^|/)(?:examples?|samples?|demos?|tutorials?|docs|scripts?|seeds?|management|fixtures?)/")


def check_unchecked_choices(file_path, changed_lines, findings):
    silent, silent_limits = is_silent_rule(CHOICES_RULE), is_silent_rule(LIMITS_RULE)
    if silent and silent_limits or is_test_file(file_path) or MIGRATION_FILE_PATTERN.search(file_path) or STAND_INS.search(file_path):
        return
    model = project_model()
    if not silent_limits:
        for line, field, name in unchecked_limits(model, file_path):
            if line in changed_lines:
                add_limit(findings, file_path, line, field, name)
    if silent:
        return
    for line, field, name in unchecked_choices(model, file_path):
        reader = who_decides_by(model, field) if line in changed_lines else None
        if reader is not None:
            findings.add(CHECK, file_path, line, "FRAMEWORK_IGNORES",
                         "`{}` of the request is saved into {}.{} unchecked, and {}:{} decides by it: Django compares choices in full_clean(), which save(), create() and update() do not call.".format(
                             name, field.model.short_name, field.name, *reader),
                         "answer 400 when the value is not one of the choices, or let a form or serializer with this field read the request", sub_rule="choices-not-checked")


def add_limit(findings, file_path, line, field, name):
    validators = declared_validators(field)
    if validators is None:
        why = "is an ImageField: a form or serializer looks whether the file is a picture, save(), create() and update() do not"
    else:
        why = "limits it by {}: Django runs validators in full_clean(), which save(), create() and update() do not call".format(" ".join(ast.unparse(validators).split())[:120])
    findings.add(CHECK, file_path, line, "FRAMEWORK_IGNORES",
                 "`{}` of the request is saved into {}.{} unchecked, and {}:{} {}.".format(name, field.model.short_name, field.name, field.file, field.line, why),
                 "let a form or serializer with this field read the request, or check the value and answer 400", sub_rule="validators-not-run")


def unchecked_choices(model, file_path):
    """(line, FieldInfo, name of the value in the request)"""
    return places_of(View, model, file_path)


def unchecked_limits(model, file_path):
    """The same for validators of the field and for pictures."""
    return places_of(LimitView, model, file_path)


def places_of(kind, model, file_path):
    source = model.source(file_path)
    if not kind.reads.search(source) or not model.django.used or not kind.has_fields(model):
        return
    inner, lines = set(), source.split("\n")
    for node in all_nodes(model.tree(file_path) or ast.Module([], [])):
        if isinstance(node, VIEW_FUNCTIONS) and node not in inner:
            inner.update(item for item in ast.walk(node) if item is not node and isinstance(item, VIEW_FUNCTIONS))
            if node.name != "form_valid" and kind.reads.search("\n".join(lines[node.lineno - 1:node.end_lineno])):   # Django calls it when the form of the view has checked the same request
                yield from kind(model, file_path, node).places()


def who_decides_by(model, field):
    """(file, line) of the first code that compares the field with a value or picks rows by one: an unknown value falls out there."""
    kept, key = model.__dict__.setdefault("_facts", {}).setdefault("who decides by a field", {}), (field.model.name, field.name)
    if key not in kept:
        kept[key] = first_decision(model, field)
    return kept[key]


def first_decision(model, field):
    names = {field.name, field.name + "__in"}
    for path in sorted(files_with(field.name, "*.py")):
        if is_test_file(path) or MIGRATION_FILE_PATTERN.search(path) or STAND_INS.search(path):
            continue
        for node in all_nodes(model.tree(path) or ast.Module([], [])):
            if isinstance(node, ast.Compare):
                sides = [node.left, *node.comparators]
                if any(isinstance(side, ast.Attribute) and side.attr == field.name and is_row_of(model, side.value, path, field) for side in sides) and any(is_value(side) for side in sides):
                    return path, node.lineno
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("filter", "exclude") and is_row_of(model, node.func.value, path, field):
                if any(isinstance(item, ast.keyword) and item.arg in names and is_value(item.value) for item in ast.walk(node)):
                    return path, node.lineno
    return None


def is_row_of(model, node, path, field):
    """The expression is a row or a queryset of the model of the field."""
    info = model.django.model(model.type_of(node, path))
    return info is not None and (info.name == field.model.name or model.is_subclass(info.cls, field.model.name))


def is_value(node):
    """"paid", Order.Status.PAID, or a list of them."""
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return bool(node.elts) and all(is_value(item) for item in node.elts)
    return isinstance(node, ast.Constant) and node.value not in (None, "") or isinstance(node, ast.Attribute) and node.attr.isupper()


class View:
    """A function that reads the request, with the functions inside it."""
    reads, bodies = READS_WHAT_WAS_SENT, BODIES

    @classmethod
    def has_fields(cls, model):
        """The project has a field of the kind at all."""
        kept = model.__dict__.setdefault("_facts", {})
        if cls not in kept:
            kept[cls] = any(cls.is_limited(field) for info in model.django.models.values() for field in info.fields.values())
        return kept[cls]

    @staticmethod
    def is_limited(field):
        return field.choices is not None

    def __init__(self, model, file_path, node):
        self.model, self.file, self.node = model, file_path, node
        self.nodes = list(ast.walk(node))
        self.parents = {child: item for item in self.nodes for child in ast.iter_child_nodes(item)}
        self.values, stores = {}, {}
        for item in self.nodes:
            if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Store):
                stores[item.id] = stores.get(item.id, 0) + 1
            elif isinstance(item, ast.Assign) and len(item.targets) == 1 and isinstance(item.targets[0], ast.Name):
                self.values[item.targets[0].id] = item.value
        self.values = {name: value for name, value in self.values.items() if stores.get(name) == 1}

    def places(self):
        saved = [(value, field) for value, field in self.saved_values() if field is not None and self.is_limited(field)]
        if not saved or self.is_checked_as_a_whole():
            return
        checked = {self.key_of(item) for item in self.nodes if isinstance(item, (ast.Name, ast.Call, ast.Subscript)) and self.may_be_checked(item)}
        told = set()
        for value, field in saved:
            key = self.key_of(value)
            if key is not None and key not in checked and (key, field.name) not in told and self.is_only_checked_by_django(field):
                told.add((key, field.name))
                yield value.lineno, field, key

    # ---- what the request sends

    def is_body(self, node):
        if isinstance(node, ast.Name):
            node = self.values.get(node.id)
        return node is not None and not isinstance(node, ast.Name) and self.bodies.match(ast.unparse(node)) is not None

    def key_of(self, node):
        """"status" for request.data.get("status"), request.POST["status"].strip(), and a name that has it; None for anything else."""
        for _ in range(6):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                node = self.values.get(node.id)
            elif isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):
                node = node.values[0]
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in SAME_TEXT:
                node = node.func.value
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "str" and len(node.args) == 1:
                node = node.args[0]
            else:
                break
        key = None
        if isinstance(node, ast.Subscript) and self.is_body(node.value):
            key = node.slice
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get" and node.args and self.is_body(node.func.value):
            key = node.args[0]
        return key.value if isinstance(key, ast.Constant) and isinstance(key.value, str) else None

    # ---- where it is saved

    def saved_values(self):
        """(value, FieldInfo) of every field written here and saved."""
        is_saved = any(isinstance(item, ast.Call) and isinstance(item.func, ast.Attribute) and item.func.attr in SAVING_CALLS for item in self.nodes)
        for item in self.nodes:
            if isinstance(item, ast.Call):
                name = item.func.attr if isinstance(item.func, ast.Attribute) else getattr(item.func, "id", "")
                if name in WRITES_FIELDS and isinstance(item.func, ast.Attribute):
                    info = self.model.django.model(self.model.type_of(item.func.value, self.file))
                elif is_saved and name[:1].isupper() and dotted_text(item.func):
                    info = self.model.django.model(self.model.resolve(item.func, self.file))
                else:
                    continue
                if info is None:
                    continue
                for keyword in item.keywords:
                    if keyword.arg == "defaults" and isinstance(keyword.value, ast.Dict):
                        for key, value in zip(keyword.value.keys, keyword.value.values):
                            if isinstance(key, ast.Constant):
                                yield value, info.fields.get(key.value)
                    elif keyword.arg:
                        yield keyword.value, info.fields.get(keyword.arg)
            elif isinstance(item, ast.Assign) and is_saved:
                for target in item.targets:
                    if isinstance(target, ast.Attribute):
                        owner = self.model.type_of(target.value, self.file)
                        info = self.model.django.model(owner) if owner is not None and owner.kind == "instance" else None
                        if info is not None:
                            yield item.value, info.fields.get(target.attr)

    # ---- who may check it

    def is_checked_as_a_whole(self):
        """A form, a serializer or a function gets the whole request or body, or a decorator reads it."""
        for item in self.nodes:
            if not isinstance(item, ast.Call):
                continue
            name = item.func.attr if isinstance(item.func, ast.Attribute) else getattr(item.func, "id", "")
            if name in CHECKS_ALL:
                return True
            given = [*item.args, *(keyword.value for keyword in item.keywords)]
            if name not in ONLY_SAYS and any(self.is_body(value.value if isinstance(value, ast.Starred) else value) for value in given):
                return True
            if self.reads_the_request(item.func):
                return True
        return any(self.reads_the_request(item.func if isinstance(item, ast.Call) else item) or re.search(r"(?i)valid", ast.unparse(item)) for item in self.node.decorator_list)

    def reads_the_request(self, function):
        """A function of the project whose code reads what was sent."""
        definition = self.model.resolve(function, self.file) if dotted_text(function) else None
        info = self.model.function_info(definition) if definition is not None else None
        return info is not None and info.node is not self.node and self.reads.search(ast.unparse(info.node)) is not None

    def may_be_checked(self, node):
        """This use of a value of the request may be the check: it is compared, looked up in a table or given to a function."""
        if self.key_of(node) is None:
            return False
        parent = self.parents.get(node)
        while isinstance(parent, PASSES_ON):
            node, parent = parent, self.parents.get(parent)
        if isinstance(parent, ast.Compare):
            others = [item for item in (parent.left, *parent.comparators) if item is not node]
            if all(isinstance(item, ast.Constant) and not item.value for item in others):
                return False
            return not all(isinstance(operator, (ast.Eq, ast.NotEq)) for operator in parent.ops) or self.turns_away(parent)
        if isinstance(parent, ast.Subscript):
            return parent.slice is node
        if isinstance(parent, ast.Call):
            name = parent.func.attr if isinstance(parent.func, ast.Attribute) else getattr(parent.func, "id", "")
            if parent.func is node or name in ONLY_SAYS or name in SAME_TEXT:
                return False
            if name == "get" and not (isinstance(parent.func, ast.Attribute) and self.model.django.model(self.model.type_of(parent.func.value, self.file)) is not None):
                return not self.is_body(parent.func.value)   # TABLE.get(value)
            return name not in QUERIES and not (name[:1].isupper() and self.model.django.model(self.model.resolve(parent.func, self.file) if dotted_text(parent.func) else None) is not None)
        return isinstance(parent, (ast.Match, ast.For, ast.comprehension, ast.Yield))

    def turns_away(self, node):
        """if status == "paid": order.paid_at = now() only adds a step; with a return or raise in one of the branches it may refuse the other values."""
        while node in self.parents and not isinstance(node, ast.stmt):
            node = self.parents[node]
        return not isinstance(node, ast.If) or any(isinstance(item, (ast.Return, ast.Raise, ast.Continue, ast.Break)) for item in ast.walk(self.first_if(node)))

    def first_if(self, node):
        while isinstance(self.parents.get(node), ast.If) and self.parents[node].orelse == [node]:   # elif
            node = self.parents[node]
        return node

    def is_only_checked_by_django(self, field):
        """No class of the field or model, signal or constraint of the table checks it instead."""
        if not (field.class_name or "").startswith("django.") or field.type in REFUSES_TEXT or not self.model.django.model(field.model.cls):
            return False
        for item in field.model.cls.mro:
            if not isinstance(item, ExternalClass):
                if any(name in item.own_methods and re.search(r"full_clean|clean_fields|\braise\b|\b{}\b.*\bin\b".format(re.escape(field.name)), ast.unparse(item.own_methods[name].node)) for name in ("save", "__init__")):
                    return False
            elif not item.name.startswith("django."):
                return False
        constraints = field.model.meta.get("constraints")
        if constraints is not None and re.search(r"\b{}".format(re.escape(field.name)), ast.unparse(constraints)):
            return False
        return not any("full_clean" in self.model.source(path) for path in files_with("pre_save", "*.py"))


class LimitView(View):
    """The same for a limit that the field declares: validators=[...], or a picture."""
    reads = re.compile(READS_WHAT_WAS_SENT.pattern.replace("body", "body|FILES"))
    bodies = re.compile(BODIES.pattern.replace("query_params", "query_params|FILES", 1))

    @staticmethod
    def is_limited(field):
        return field.type == "ImageField" or TEXT_FIELD.match(field.type or "") is None and declared_validators(field) is not None

    def __init__(self, model, file_path, node):
        super().__init__(model, file_path, node)
        texts = {}
        for item in self.nodes:   # rating = float(request.data["rating"]) in the branch of POST and in the one of PUT
            for target in item.targets if isinstance(item, ast.Assign) else [item.target] if isinstance(item, (ast.For, ast.AugAssign, ast.AnnAssign, ast.NamedExpr, ast.comprehension)) else ():
                for name in ast.walk(target):
                    if isinstance(name, ast.Name):
                        texts.setdefault(name.id, []).append(item.value if isinstance(item, ast.Assign) and target is name else None)
        for name, values in texts.items():
            if len(values) > 1 and None not in values and len({ast.unparse(value) for value in values}) == 1:
                self.values[name] = values[0]

    def is_reached(self):
        """False when the urls of the project name this view, but no request comes there: nobody includes them, or an earlier address is the same."""
        owner = self.model.enclosing_class(self.node, self.file)
        info = owner or self.model.function_info(self.node, self.file)
        name = getattr(info, "name", "") if owner is not None else getattr(info, "dotted", "")
        urls, first = self.model.django.urls, {}
        own = [url for url in urls if name and url.view == name]
        if not own or not any(url.full_route is not None for url in urls):
            return True
        for url in urls:
            if url.full_route is not None and not url.regex:
                first.setdefault((url.file, url.full_route), url)
        if all(url.full_route is None for url in own):   # include(name) may stand where the model does not follow it
            return any(re.search(r"\b{}\b".format(re.escape(self.model.module_of(url.file))), self.model.source(file)) for url in own for file in self.model.files_with("urlpatterns") if file != url.file and self.included_live(file, url.file))
        return any(url.full_route is None or url.regex or first[url.file, url.full_route].view in (None, name) for url in own)

    def included_live(self, file, urls_file):
        """The module of these urls stands in the code of another urls file, not only in a comment."""
        module = self.model.module_of(urls_file)
        return any(isinstance(node, ast.Constant) and isinstance(node.value, str) and module.endswith(node.value) and node.value for node in all_nodes(self.model.tree(file) or ast.Module([], [])))

    def form_has(self, key):
        """A FormView or CreateView whose form has the field: the form has checked the same request before form_valid() and what it calls."""
        owner = self.model.enclosing_class(self.node, self.file)
        if owner is None or not self.model.is_subclass(owner, "django.views.generic.edit.FormMixin") or self.node.name in ("get", "post", "put", "dispatch"):
            return False
        given = owner.attributes.get("form_class")
        form = self.model.class_info(self.model.resolve(given.value, given.file)) if given is not None and dotted_text(given.value) else None
        listed = [item.attributes.get("fields") for item in (form and self.model.django.meta_class(form), owner) if item]
        return form is not None and key in form.attributes or any(item is not None and re.search(r"[\"']{}[\"']".format(re.escape(key)), ast.unparse(item.value)) for item in listed)

    def places(self):
        saved = [(value, field) for value, field in self.saved_values() if field is not None and self.is_limited(field) and self.key_of(value) is not None]
        if saved and self.is_checked_as_a_whole():
            saved = [] if self.files_are_given() else [(value, field) for value, field in saved if field.type == "ImageField" and self.is_file(value)]
        if not saved or not self.is_reached():
            return
        checked = {self.key_of(item) for item in self.nodes if isinstance(item, (ast.Name, ast.Call, ast.Subscript)) and self.may_be_checked(item)}
        told = set()
        for value, field in saved:
            key = self.key_of(value)
            if key not in checked and (key, field.name) not in told and self.is_only_checked_by_django(field) and not self.is_written_over(field) and not self.form_has(key):
                told.add((key, field.name))
                yield value.lineno, field, key

    @staticmethod
    def is_written_over(field):
        """def save(self): self.points = 100: whatever was sent, the row keeps another value."""
        for item in field.model.cls.mro:
            method = item.own_methods.get("save") if not isinstance(item, ExternalClass) else None
            for step in method.node.body if method is not None else ():
                if isinstance(step, ast.Assign) and any(ast.unparse(target) == "self." + field.name for target in step.targets) and "self." + field.name not in ast.unparse(step.value):
                    return True
        return False

    def saved_values(self):
        yield from super().saved_values()
        if not any(isinstance(item, ast.Call) and isinstance(item.func, ast.Attribute) and item.func.attr in SAVING_CALLS for item in self.nodes):
            return
        for item in self.nodes:
            for target in item.targets if isinstance(item, ast.Assign) else ():
                owner = target.value if isinstance(target, ast.Attribute) else None
                owner = self.values.get(owner.id) if isinstance(owner, ast.Name) else owner
                found = OF_THE_USER.match(ast.unparse(owner)) if isinstance(owner, ast.Attribute) else None
                info = row_of_the_user(self.model, found[1]) if found and self.model.type_of(target.value, self.file) is None else None
                if info is not None:
                    yield item.value, info.fields.get(target.attr)

    def key_of(self, node):
        """Also through int(), float() and Decimal()."""
        for _ in range(4):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                node = self.values.get(node.id)
            elif self.is_number(node):
                node = node.args[0]
            else:
                break
        return super().key_of(node) if node is not None else None

    def is_number(self, node):
        return isinstance(node, ast.Call) and len(node.args) == 1 and (dotted_text(node.func) or "").rsplit(".", 1)[-1] in TO_A_NUMBER

    def may_be_checked(self, node):
        if self.key_of(node) is None:
            return False
        parent = self.parents.get(node)
        if self.is_number(parent):
            return False
        if isinstance(parent, ast.Attribute) and parent.attr != "get" and parent.attr not in SAME_TEXT:   # avatar.size, code.isdigit()
            return True
        return super().may_be_checked(node)

    def is_file(self, node):
        for _ in range(3):
            node = self.values.get(node.id) if isinstance(node, ast.Name) else node
        return node is not None and re.match(r"(?:self\.)?request\.FILES\b", ast.unparse(node)) is not None

    def files_are_given(self):
        """The files too go into the form, the serializer or the function that checks: Form(request.POST) alone never sees them."""
        for item in self.nodes:
            if not isinstance(item, ast.Call):
                continue
            name = item.func.attr if isinstance(item.func, ast.Attribute) else getattr(item.func, "id", "")
            if name in CHECKS_ALL - {"is_valid", "validate"} or self.reads_the_request(item.func):
                return True
            for value in [*item.args, *(keyword.value for keyword in item.keywords)] if name not in ONLY_SAYS else ():
                value = value.value if isinstance(value, ast.Starred) else value
                value = self.values.get(value.id) if isinstance(value, ast.Name) else value
                if value is not None and re.match(r"(?:self\.)?request\.(?:FILES|data)(?:\.copy\(\))?\Z", ast.unparse(value)):
                    return True
        return any(self.reads_the_request(item.func if isinstance(item, ast.Call) else item) or re.search(r"(?i)valid", ast.unparse(item)) for item in self.node.decorator_list)


def declared_validators(field):
    """The node of validators=[...], None when the field has none or only the one that its column keeps too."""
    node = (field.keywords or {}).get("validators")
    if node is None or isinstance(node, (ast.List, ast.Tuple)) and not node.elts:
        return None
    if isinstance(node, (ast.List, ast.Tuple)) and all(isinstance(item, ast.Call) and (dotted_text(item.func) or "").rsplit(".", 1)[-1] == "DecimalValidator" for item in node.elts):   # digits of the column
        return None
    if (field.type or "").startswith("Positive") and re.fullmatch(r"[\[(](?:\w+\.)*MinValueValidator\((?:limit_value=)?0(?:, .*)?\),?[\])]", ast.unparse(node)):
        return None
    return node


def row_of_the_user(model, name):
    """ModelInfo of request.user.<name>: the only model of the project with a one-to-one relation of this name to the user."""
    kept = model.__dict__.setdefault("_facts", {})
    if "rows of the user" not in kept:
        rows = kept["rows of the user"] = {}
        for info in model.django.models.values():
            for relation in info.relations.values() if not info.abstract else ():
                if relation.kind == "o2o" and relation.target == model.django.user_model:
                    rows.setdefault(relation.related_name or info.short_name.lower(), {})[info.name] = info
    found = kept["rows of the user"].get(name, {})
    return next(iter(found.values())) if len(found) == 1 else None
