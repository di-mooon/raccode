"""framework_ignores.py - FRAMEWORK_IGNORES: code written for a framework that this framework, in the version of the project, never reads or calls.

Each form is proved by the source of the framework, and named only when nothing of the project reads the name itself:
- event-with-lifespan: Starlette takes lifespan= in place of the handlers of on_event(), they never run;
- declared-read-only, declared-kwargs: ModelSerializer uses read_only_fields and extra_kwargs only for the fields it makes itself;
- serializer-option: an option of class Meta that no serializer reads (write_only_fields was dropped by Django REST framework 3);
- old-model-config: Pydantic 2 warns about the keys of version 1 (orm_mode, allow_population_by_field_name) and goes on without them;
- old-setting: Django 5.1 reads STORAGES, not STATICFILES_STORAGE and DEFAULT_FILE_STORAGE;
- delete-view: since Django 4.0 DeleteView answers a POST with form_valid(), its delete() is only called for the method DELETE."""
import collections
import re

from raccode.core import CHECK, finding_rule_id, sub_rule_of
from raccode.model.base import ExternalClass, all_nodes, constant_value as model_constant, dotted_text, is_test_path as model_test_path, keyword_value as model_keyword, last_part as model_last_part
from raccode.package_versions import lowest_version
from raccode.shared import files_with, project_model
from raccode.syntax import ast

EVENTS = ("on_event", "add_event_handler")
APPS = ("starlette.applications.Starlette", "fastapi.FastAPI", "fastapi.applications.FastAPI")
MODEL_SERIALIZER = "rest_framework.serializers.ModelSerializer"
READ_ONLY_CLASSES = ("ReadOnlyField", "SerializerMethodField", "StringRelatedField", "HyperlinkedIdentityField", "HiddenField")
# what the serializers of Django REST framework, its hyperlinked ones and the generators of a schema read
SERIALIZER_OPTIONS = {"model", "fields", "exclude", "read_only_fields", "extra_kwargs", "depth", "validators", "list_serializer_class", "ref_name", "abstract",
                      "swagger_schema_fields"}
INPUT_OPTIONS = {"read_only", "write_only", "required", "allow_null", "allow_blank", "validators", "min_length", "max_length", "min_value", "max_value"}
SAYS_INPUT = ("read_only", "write_only", "required")
METHODS_WITH_DATA, WRITING_ACTIONS = {"post", "put", "patch"}, {"create", "update", "partial_update"}
DEFAULT_STORAGES = {"django.contrib.staticfiles.storage.StaticFilesStorage", "django.core.files.storage.FileSystemStorage"}
RENAMED_CONFIG = {
    "allow_population_by_field_name": "populate_by_name", "anystr_lower": "str_to_lower", "anystr_strip_whitespace": "str_strip_whitespace", "anystr_upper": "str_to_upper",
    "keep_untouched": "ignored_types", "max_anystr_length": "str_max_length", "min_anystr_length": "str_min_length", "orm_mode": "from_attributes",
    "schema_extra": "json_schema_extra", "validate_all": "validate_default"}
STORAGE_SETTINGS = {"STATICFILES_STORAGE": "staticfiles", "DEFAULT_FILE_STORAGE": "default"}


def check_framework_ignores(file_path, changed_lines, findings):
    model = project_model()
    for find in (events_beside_lifespan, options_of_declared_fields, unread_serializer_options, old_model_config, old_settings, uncalled_delete):
        for form, line, message, fix in find(model, file_path):
            if line in changed_lines:
                findings.add(CHECK, file_path, line, "FRAMEWORK_IGNORES", message, fix, sub_rule=sub_rule_of("FRAMEWORK_IGNORES", form))


# ---- FastAPI and Starlette

def join_ignored(findings):
    """One finding for all places of one cause: the first in the project, with the number of the others."""
    groups = collections.defaultdict(list)
    for finding in findings.findings:
        if finding_rule_id(finding) in ("FRAMEWORK_IGNORES/delete-view", "FRAMEWORK_IGNORES/old-model-config"):
            groups[finding[4]].append(finding)
    for message, group in groups.items():
        if len(group) > 1:
            first, *others = sorted(group, key=lambda finding: (finding[1], finding[2]))
            gone = {id(finding) for finding in group}
            told = "{} {} more place{}: {}{}.".format(message, len(others), "s" if len(others) > 1 else "", ", ".join("{}:{}".format(*finding[1:3]) for finding in others[:3]), ", ..." if len(others) > 3 else "")
            findings.findings = [first.replaced(message=told) if finding is first else finding for finding in findings.findings if finding is first or id(finding) not in gone]


def events_beside_lifespan(model, file_path):
    if not any(word in model.source(file_path) for word in EVENTS) or not files_with("lifespan", "*.py"):
        return
    for node in all_nodes(model.tree(file_path) or ast.Module([], [])):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in EVENTS:
            made = application_of(model, node.func.value, file_path)
            if made is not None and has_lifespan(model, made, file_path) and not is_called_by_project(model, node, file_path):
                yield ("event-with-lifespan", node.lineno,
                       "`{}` has lifespan=, so the application never runs the handlers of {}().".format(dotted_text(node.func.value), node.func.attr),
                       "move the work into the lifespan function: before yield for the start, after it for the end")


def application_of(model, node, file_path):
    """The call FastAPI(...) or Starlette(...) that makes the object."""
    definition = model.resolve(node, file_path) if dotted_text(node) else None
    value = model.value_of(definition)
    if not isinstance(value, ast.Call):
        return None
    made = model.type_of(value, definition.file)
    return value if made is not None and made.kind == "instance" and any(made.name == name or model.is_subclass(made, name) for name in APPS) else None


def has_lifespan(model, call, file_path):
    value = model_keyword(call, "lifespan")
    if not isinstance(value, (ast.Name, ast.Attribute, ast.Call)):
        return False
    definition = model.resolve(value, file_path) if not isinstance(value, ast.Call) and dotted_text(value) else None
    return definition is None or definition.kind == "function"   # LIFESPAN = None is no lifespan


def is_called_by_project(model, call, file_path):
    """The lifespan function runs the handlers itself: by router.startup(), by the lists on_startup and on_shutdown, or by their names."""
    if any(files_with(word, "*.py") for word in (".startup(", "on_startup", "on_shutdown")):
        return True
    names = {argument.id for argument in call.args if isinstance(argument, ast.Name)} | {
        node.name for node in all_nodes(model.tree(file_path)) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and call in node.decorator_list}
    return any(re.search(r"(?<!def )\b{}\(".format(re.escape(name)), model.source(file)) for name in names for file in model.files_with(name))


# ---- Django REST framework

def serializers_of(model, file_path):
    """(serializer, class Meta) of the model serializers a file declares whose base classes are all known."""
    if "class Meta" not in model.source(file_path) or not model.django.used:
        return
    for serializer in model.django.serializers.values():
        if serializer.cls.file == file_path and serializer.meta is not None and not serializer.cls.unknown_base and model.is_subclass(serializer.cls, MODEL_SERIALIZER):
            yield serializer, serializer.meta


def options_of_declared_fields(model, file_path):
    for serializer, meta in serializers_of(model, file_path):
        if any(name in serializer.cls.methods for name in ("get_extra_kwargs", "get_fields", "build_field", "include_extra_kwargs", "__init__")):
            continue
        declared = {name: field for name, field in model.django.declared_fields(serializer.cls).items() if takes_input(model, field)}
        gets_data = gets_input(model, serializer.cls) if declared else False
        for name, option, line in listed_options(model, meta, file_path):
            field = declared.get(name)
            if field is None or is_said_already(field, option) or not gets_data and option != "write_only=True":
                continue
            if option == "read_only_fields":
                if any(model_keyword(field.node, word) is not None for word in SAYS_INPUT):
                    continue   # the declaration speaks of input itself: the list is the mistake, not the field
                yield ("declared-read-only", field.node.lineno if field.file == file_path else line,
                       "`{}` is declared in {}, so read_only_fields does not make it read-only: a client can write it.".format(name, serializer.cls.short_name),
                       "write read_only=True in the declaration of the field and take it out of read_only_fields")
            else:
                yield ("declared-kwargs", line, "`{}` is declared in {}, so its {} in extra_kwargs has no effect.".format(name, serializer.cls.short_name, option),
                       "write {} in the declaration of the field and take it out of extra_kwargs".format(option))


def gets_input(model, serializer):
    """A view that writes uses the serializer, or some code hands it data=. Else it only makes answers, and read-only changes nothing."""
    classes = {serializer.name} | {info.name for info in model.subclasses(serializer)}
    if any(view.serializer in classes and writes_with_it(view) for view in model.django.views.values()):
        return True
    for short_name in {model_last_part(name) for name in classes}:
        called = re.compile(r"\b{}\((?:[^()]|\([^()]*\))*\bdata\s*=".format(re.escape(short_name)))
        for file in model.files_with(short_name):
            if called.search(model.source(file)):
                found = model.class_info(model.resolve(ast.Name(short_name, ast.Load()), file))
                if found is not None and found.name in classes:
                    return True
    return False


def writes_with_it(view):
    """The view takes data through serializer_class: no get_serializer_class() may choose another one."""
    if view.cls is None or "get_serializer_class" in view.cls.methods:
        return False
    return bool(WRITING_ACTIONS.intersection(view.actions) if view.kind == "viewset" else METHODS_WITH_DATA.intersection(view.methods or ()))


def takes_input(model, field):
    """A declared field a client can write: neither the class nor an argument makes it read-only."""
    if field.read_only is not False or model_last_part(field.class_name) in READ_ONLY_CLASSES or any(word.arg is None for word in field.node.keywords):
        return False
    info = model.class_info(model.resolve(field.node.func, field.file))
    return info is None or not any("read_only" in model.source(item.file) for item in info.mro if not isinstance(item, ExternalClass))


def is_said_already(field, option):
    name, _equals, value = option.partition("=")
    given = model_keyword(field.node, name)
    if name == "read_only_fields":
        return False
    if given is None:
        return value in ("False", "None") and name in ("read_only", "write_only", "allow_null", "allow_blank") or option == "required=True" and model_keyword(field.node, "default") is None
    return ast.unparse(given) == value


def listed_options(model, meta, file_path):
    """(field, "read_only_fields" or "write_only=True", line) of the options class Meta of this file gives to single fields."""
    listed = meta.own_attributes.get("read_only_fields")
    if listed is not None and meta.file == file_path:
        for name in model.django.texts(listed.value, meta.file) or ():
            yield name, "read_only_fields", listed.line
    extra = meta.own_attributes.get("extra_kwargs")
    if extra is None or meta.file != file_path or not isinstance(extra.value, ast.Dict):
        return
    for key, value in zip(extra.value.keys, extra.value.values):
        name = model_constant(key) if key is not None else None
        if isinstance(name, str) and isinstance(value, ast.Dict):
            for option, given in zip(value.keys, value.values):
                if option is not None and model_constant(option) in INPUT_OPTIONS:
                    yield name, "{}={}".format(model_constant(option), ast.unparse(given)), option.lineno


def unread_serializer_options(model, file_path):
    for serializer, meta in serializers_of(model, file_path):
        for name, attribute in meta.own_attributes.items():
            if name not in SERIALIZER_OPTIONS and not name.startswith(("_", "datatables_")) and not holds_anyway(model, serializer, meta, name) and not is_used_beside(meta.node, name) and meta.file == file_path and not is_read_by_project(model, name):
                yield ("serializer-option", attribute.line, "no serializer reads `{}` of class Meta: it has no effect.".format(name),
                       "use extra_kwargs = {{\"<field>\": {{\"{}\": True}}}}".format("write_only" if "write" in name else "read_only") if name in ("write_only_fields", "read_only", "write_only")
                       else "delete the option, or use one of read_only_fields, extra_kwargs and depth")


def holds_anyway(model, serializer, meta, name):
    """The effect the name of the option asks for is there without it, for every field of the list."""
    value = meta.own_attributes[name].value
    if isinstance(value, (ast.List, ast.Tuple, ast.Set, ast.Dict)) and not ast.unparse(value).strip("[](){},"):
        return True
    listed = model.django.texts(value, meta.file)
    if not listed:
        return False
    declared, fields = model.django.declared_fields(serializer.cls), serializer.fields or {}
    if name == "extra_fields":
        return all(field in declared for field in listed) and "fields" in meta.own_attributes and model_constant(meta.own_attributes["fields"].value) == "__all__"
    holds = next((holds for words, holds in ASKED_BY_NAME if words.search(name)), None)
    return holds is not None and all(holds(field, declared.get(field) or fields.get(field), serializer) for field in listed)


def is_read_only_anyway(name, _field, serializer):
    return name in ("id", "pk") or name in serializer.read_only


def is_write_only_anyway(name, field, serializer):
    return name in serializer.write_only or field is not None and field.declared and is_said_already(field, "write_only=True")


def is_optional(_name, field, _serializer):
    """Nobody has to send the field. Of a model field ModelSerializer makes one that is not required when it is null, blank or has a default."""
    if field is None:
        return False
    if field.declared:
        return bool(field.read_only) or model_constant(model_keyword(field.node, "required"), "") is False or model_keyword(field.node, "default") is not None
    source = getattr(field.model_field, "field", None) or field.model_field
    return bool(field.read_only) or any(getattr(source, trait, None) for trait in ("null", "blank", "has_default", "auto"))


ASKED_BY_NAME = ((re.compile(r"optional|(?:not|non|un)_?required"), is_optional), (re.compile(r"write_?only"), is_write_only_anyway),
                 (re.compile(r"read_?only"), is_read_only_anyway))


def is_used_beside(class_node, name):
    """Another line of the class uses the value: interface_model = ...; model = interface_model.Interface"""
    return any(isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Load) for node in ast.walk(class_node))


def is_read_by_project(model, name):
    """Some code of the project reads an attribute of this name or names it in a text."""
    pattern = re.compile(r"\.{0}\b|[\"']{0}[\"']".format(re.escape(name)))
    return any(pattern.search(model.source(file)) for file in model.files_with(name))


# ---- Pydantic

def old_model_config(model, file_path):
    source = model.source(file_path)
    if "pydantic" not in source or "pydantic.v1" in source or not any(name in source for name in RENAMED_CONFIG):
        return
    if (lowest_version("pydantic", file_path) or (0, 0)) < (2, 0) and not re.search(r"\b(?:ConfigDict|field_validator|model_validator|SettingsConfigDict|field_serializer)\b", source):
        return
    for node in all_nodes(model.tree(file_path) or ast.Module([], [])):
        if not isinstance(node, ast.ClassDef):
            continue
        info = model.class_info(node, file_path)
        if info is None or not any(isinstance(item, ExternalClass) and item.name.startswith("pydantic") and ".v1" not in item.name for item in info.mro):
            continue
        for name, line in config_keys(node):
            if name in RENAMED_CONFIG and has_effect(model, name, source):
                yield ("old-model-config", line, "Pydantic 2 does not read `{}`: it only warns.".format(name), "write {} in model_config = ConfigDict(...)".format(RENAMED_CONFIG[name]))


def has_effect(model, name, source):
    """Without an alias there is no second name to fill by. FastAPI reads attributes of an answer without orm_mode; only from_orm() and model_validate() need it."""
    if name == "allow_population_by_field_name":
        return re.search(r"\balias(?:_generator)?\W?\s*[=:]", source) is not None
    return name != "orm_mode" or any(model.files_with(call) for call in ("from_orm", "model_validate"))


def config_keys(class_node):
    for item in class_node.body:
        if isinstance(item, ast.ClassDef) and item.name == "Config":
            for line in item.body:
                for target in line.targets if isinstance(line, ast.Assign) else ():
                    if isinstance(target, ast.Name):
                        yield target.id, line.lineno
        elif isinstance(item, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "model_config" for target in item.targets):
            if isinstance(item.value, ast.Call):
                yield from ((word.arg, word.value.lineno) for word in item.value.keywords if word.arg)
            elif isinstance(item.value, ast.Dict):
                yield from ((model_constant(key), key.lineno) for key in item.value.keys if key is not None)


# ---- Django

def old_settings(model, file_path):
    if not any(name in model.source(file_path) for name in STORAGE_SETTINGS) or file_path not in model.django.settings_files:
        return
    if (lowest_version("django", file_path) or (0, 0)) < (5, 1):
        return
    if any(not model_test_path(value.file) and not re.search(r"(^|/)tests?(ing)?\.py$", value.file) for value in model.django.setting("STORAGES")):
        return
    for name, alias in STORAGE_SETTINGS.items():
        # one line for one setting: its first place in the settings of the project
        for value in sorted((value for value in model.django.setting(name) if model_constant(value.node) not in DEFAULT_STORAGES), key=lambda value: (value.file, value.line))[:1]:
            if value.file == file_path and not is_read_by_project(model, name):
                yield ("old-setting", value.line, "Django reads STORAGES since 5.1, not `{}`: the files go to the default storage.".format(name),
                       "write the class into STORAGES = {{\"{}\": {{\"BACKEND\": ...}}}}, with both aliases".format(alias))


def uncalled_delete(model, file_path):
    if "DeleteView" not in model.source(file_path) or (lowest_version("django", file_path) or (0, 0)) < (4, 0):
        return
    for node in all_nodes(model.tree(file_path) or ast.Module([], [])):
        if not isinstance(node, ast.ClassDef) or not any(isinstance(item, ast.FunctionDef) and item.name == "delete" for item in node.body):
            continue
        info = model.class_info(node, file_path)
        if info is None or info.unknown_base or not model.is_subclass(info, "django.views.generic.edit.DeleteView") or "post" in info.methods:
            continue
        if any("self.delete(" in ast.unparse(method.node) for method in info.methods.values() if getattr(method, "file", None)):
            continue
        delete = info.own_methods["delete"]
        if not is_only_the_base(delete.node) and not is_sent_as_delete():
            yield ("delete-view", delete.line, "Django {} answers a POST with form_valid(): this delete() does not run when the form is sent.".format("since 4.0"),
                   "move the code into form_valid(self, form)")


def is_sent_as_delete():
    """Some page of the project sends the method DELETE, so delete() may have a caller."""
    return any(files_with(text, "*.html", "*.js", "*.ts", "*.tsx", "*.jsx", "*.vue") for text in ("hx-delete", "'DELETE'", '"DELETE"', 'name="_method"'))


def is_only_the_base(function):
    """def delete(...): return super().delete(...)"""
    body = [item for item in function.body if not isinstance(item, ast.Expr) or not isinstance(item.value, ast.Constant)]
    return len(body) == 1 and isinstance(body[0], ast.Return) and "super()" in ast.unparse(body[0])
