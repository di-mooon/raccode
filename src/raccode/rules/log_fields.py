"""log_fields.py - UNKNOWN_MEMBER/log-field: a format of the log asks for a field no record has.

    "format": "{levelname} {correlation_id} {message}"      # no filter, extra=, adapter or record factory of the project gives correlation_id

logging does not raise: it prints "--- Logging error ---" for every record and the message itself is lost."""
import re

from raccode.core import CHECK, is_test_file, sub_rule_of
from raccode.model.base import all_nodes, constant_value as model_constant, dotted_text, keyword_value as model_keyword
from raccode.shared import files_with, project_model
from raccode.syntax import ast

RECORD_FIELDS = set("name msg args levelname levelno pathname filename module exc_info exc_text stack_info lineno funcName created msecs relativeCreated thread threadName "
                    "processName process message asctime taskName".split())
# given with extra= by Django itself (django.request, django.server, django.db.backends) and by servers for their own loggers
LIBRARY_FIELDS = set("request status_code server_time duration sql params alias host status byte client_addr request_line levelprefix data scope".split())
PERCENT_FIELD, BRACE_FIELD, DOLLAR_FIELD = re.compile(r"%\((\w+)\)"), re.compile(r"(?<!\{)\{(\w+)(?:[!:][^{}]*)?\}"), re.compile(r"(?<!\$)\$\{?(\w+)")
STYLES = {"%": PERCENT_FIELD, "{": BRACE_FIELD, "$": DOLLAR_FIELD}
PLAIN_FORMATTERS = ("logging.Formatter",)
RECORD_NAME = re.compile(r"(?i)rec(ord)?$|^(log_?)?(rec|record|event|lr|r)$")
HANDS_ON_CONTEXT = re.compile(r"\bextra\b|LoggerAdapter|LogRecord|makeRecord|getLogRecordFactory")


def check_log_fields(file_path, changed_lines, findings):
    if is_test_file(file_path):
        return
    for form, line, message, fix in unknown_log_fields(project_model(), file_path):
        if line in changed_lines:
            findings.add(CHECK, file_path, line, "UNKNOWN_MEMBER", message, fix, sub_rule=sub_rule_of("UNKNOWN_MEMBER", form))


def unknown_log_fields(model, file_path):
    source = model.source(file_path)
    if "ormat" not in source or not re.search(r"formatters|Formatter\(|basicConfig\(", source):
        return
    for text, style, line, filters in formats_of(model, file_path):
        for name in dict.fromkeys(STYLES[style].findall(text)):
            if name in RECORD_FIELDS or name in LIBRARY_FIELDS or name.startswith(("otel", "dd_", "elasticapm")) or any(may_set(model, one, file_path, name) for one in filters):
                continue
            if not gives_context(model, name):
                yield ("log-field", line, "the format asks for `{}`, and no filter, extra= or record factory of the project gives it to a record: every message ends as a formatting error.".format(name),
                       "attach a filter that sets record.{} to the handler, or take the field out of the format".format(name))


def formats_of(model, file_path):
    """(text, style, line, filters) of the formats the file gives to the plain formatter of logging."""
    for node in all_nodes(model.tree(file_path) or ast.Module([], [])):
        if isinstance(node, ast.Dict):
            parts = entries_of(node)
            if isinstance(parts.get("formatters"), ast.Dict) and isinstance(parts.get("handlers"), ast.Dict):
                yield from formats_of_config(parts, model, file_path)
        elif isinstance(node, ast.Call):
            definition = model.resolve(node.func, file_path) if dotted_text(node.func) else None
            name = definition.name if definition is not None else ""
            if name in PLAIN_FORMATTERS and model_keyword(node, "defaults") is None or name == "logging.basicConfig":
                text = model_keyword(node, "fmt") or model_keyword(node, "format") or (node.args[0] if node.args and name != "logging.basicConfig" else None)
                style = model_constant(model_keyword(node, "style")) if model_keyword(node, "style") is not None else "%"
                text = model.django.constant(text, file_path) if text is not None else None
                if isinstance(text, str) and style in STYLES:
                    yield text, style, node.lineno, attached_filters(model, file_path)


def entries_of(node):
    return {model_constant(key): value for key, value in zip(node.keys, node.values) if key is not None}


def attached_filters(model, file_path):
    """What the code around hands to addFilter()."""
    return [node.args[0] for node in all_nodes(model.tree(file_path) or ast.Module([], [])) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "addFilter" and node.args]


def formats_of_config(parts, model, file_path):
    filters = entries_of(parts["filters"]) if isinstance(parts.get("filters"), ast.Dict) else {}
    for name, formatter in entries_of(parts["formatters"]).items():
        given = entries_of(formatter) if isinstance(formatter, ast.Dict) else {}
        text = given.get("format", given.get("fmt"))
        made_by = given.get("()", given.get("class"))
        style = model_constant(given["style"]) if "style" in given else "%"
        text = model.django.constant(text, file_path) if text is not None else None
        if not isinstance(text, str) or style not in STYLES or "defaults" in given or made_by is not None and model_constant(made_by) not in PLAIN_FORMATTERS:
            continue
        users = [entries_of(handler) for handler in entries_of(parts["handlers"]).values() if isinstance(handler, ast.Dict)]
        users = [handler for handler in users if model_constant(handler.get("formatter")) == name]
        if users:
            attached = [filters.get(model_constant(item), item) for handler in users for item in getattr(handler.get("filters"), "elts", ())]
            loggers = [entries_of(item) for item in ast.walk(parts.get("loggers") or ast.Dict([], [])) if isinstance(item, ast.Dict)] + [entries_of(parts["root"]) if isinstance(parts.get("root"), ast.Dict) else {}]
            attached += [filters.get(model_constant(item), item) for logger in loggers for item in getattr(logger.get("filters"), "elts", ())]
            yield text, style, next((value.lineno for key, value in zip(formatter.keys, formatter.values) if model_constant(key) in ("format", "fmt")), formatter.lineno), attached


def may_set(model, given, file_path, name):
    """The filter puts a field of this name on the record, or it is one the project does not show."""
    if isinstance(given, ast.Dict):
        given = entries_of(given).get("()", entries_of(given).get("class"))
        if given is None:
            return False    # {"name": "app"}: logging.Filter
    text = model_constant(given)
    if isinstance(given, ast.Call):
        given = given.func
    definition = model.lookup(text) if isinstance(text, str) else model.resolve(given, file_path) if dotted_text(given) else None
    if definition is None or not definition.file:
        return definition is None or not definition.name.startswith(("django.utils.log.", "logging."))
    node = model.definition_node(definition)
    return node is None or any(name in text for text in texts_and_stores(node)) or "__dict__" in ast.unparse(node) or "setattr" in ast.unparse(node)


def texts_and_stores(node):
    for item in ast.walk(node):
        if isinstance(item, ast.Attribute) and isinstance(item.ctx, ast.Store):
            yield {item.attr}


def gives_context(model, name):
    """Some file sets the field on a record, or names it where it hands a context to the log. A filter counts only when code attaches it with
    addFilter(): the filters of the configuration have been asked."""
    for file in model.files_with(name):
        source, tree = model.source(file), model.tree(file)
        if HANDS_ON_CONTEXT.search(source) and re.search(r"[\"']{0}[\"']\s*:|\b{0}\s*=(?!=)|\[[\"']{0}[\"']\]\s*=|setattr\([^)]*[\"']{0}".format(name), source):
            return True
        for node in all_nodes(tree or ast.Module([], [])):
            if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store) and node.attr == name and RECORD_NAME.search(dotted_text(node.value) or ""):
                function, cls = model.enclosing_function(node, file), model.enclosing_class(node, file)
                if function is None or cls is None or function.node.name != "filter" or is_attached_by_code(model, cls.short_name):
                    return True
    return bool(files_with("setLogRecordFactory", "*.py")) and bool(model.files_with(name)[1:])


def is_attached_by_code(model, class_name):
    return any("addFilter" in model.source(file) for file in model.files_with(class_name))
