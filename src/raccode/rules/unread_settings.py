"""unread_settings.py - ENV_VARIABLE/never-read: a field of the settings class that no code reads.

    class Settings(BaseSettings):
        max_upload_mb: int = 20      # nobody reads settings.max_upload_mb: whoever sets MAX_UPLOAD_MB changes nothing"""
import re

from raccode.core import CHECK, is_test_file, read_text
from raccode.model.base import ExternalClass, all_nodes
from raccode.shared import files_with, project_model
from raccode.syntax import ast

BASES = ("pydantic_settings.BaseSettings", "pydantic_settings.main.BaseSettings", "pydantic.BaseSettings", "pydantic.env_settings.BaseSettings")
KINDS_OF_FILES = ("*.py", "*.html", "*.j2", "*.jinja", "*.jinja2", "*.ipynb")
READ_AS_WHOLE = r"\b(?:{0})(?:\(\))?\.(?:model_dump|model_dump_json|dict|json|model_fields|__fields__|model_copy|__dict__)\b|\b(?:vars|asdict|getattr)\((?:{0})\b|\bself\.(?:model_dump|dict|model_fields|__dict__)\b|getattr\(self|\*\*(?:{0})\b"


EXAMPLE_FOLDER = re.compile(r"(^|/)(?:examples?|samples?|demos?|tutorials?|docs)/")


def check_unread_settings(file_path, changed_lines, findings):
    if is_test_file(file_path):
        return
    for _form, line, message, fix in unread_settings(project_model(), file_path):
        if line in changed_lines:
            findings.add(CHECK, file_path, line, "ENV_VARIABLE", message, fix, sub_rule="never-read")


def unread_settings(model, file_path):
    if "BaseSettings" not in model.source(file_path) or EXAMPLE_FOLDER.search(file_path):
        return
    for node in all_nodes(model.tree(file_path) or ast.Module([], [])):
        info = model.class_info(node, file_path) if isinstance(node, ast.ClassDef) else None
        if info is None or not any(isinstance(item, ExternalClass) and item.name in BASES for item in info.mro):
            continue
        fields = [item for item in node.body if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name) and not item.target.id.startswith("_") and "ClassVar" not in ast.unparse(item.annotation)]
        unread = [item for item in fields if not is_named_twice(model, item.target.id)]
        # a class nobody reads at all is taken over whole: another program or package reads it
        if not unread or len(unread) == len(fields) or is_read_as_whole(model, info):
            continue
        for item in unread:
            if is_for_another_program(item.target.id):
                continue
            yield ("never-read", item.lineno, "no code reads the setting `{}` of {}: whoever sets it changes nothing.".format(item.target.id, node.name),
                   "use it where the value is needed, or delete the field")


def is_named_twice(model, name):
    """The word stands a second time in code or a page: the first one is the field."""
    known = [file for file in model.files_with(name) if file.endswith(".py")]   # the index answers for most fields, a search of git for each is dear
    if len(known) > 1:
        return True
    files = files_with(name, *KINDS_OF_FILES)
    return len(files) > 1 or any(len(re.findall(r"\b{}\b".format(re.escape(name)), model.source(file))) > 1 for file in files if file.endswith(".py"))


def is_for_another_program(name):
    """${POSTGRES_USER} in a compose file or script: the variable has its own reader, the field only lets the shared .env pass."""
    pattern = re.compile(r"\$\{?\w*" + re.escape(name.upper()) + r"\b")
    return any(pattern.search(read_text(file) or "") for file in files_with(name.upper(), "*.yml", "*.yaml", "*.sh", "*Dockerfile*", "*Makefile*", "*.conf", "*.template"))


def is_read_as_whole(model, info):
    """Some file that knows the settings turns them into a dictionary or walks over the fields."""
    pattern = re.compile(READ_AS_WHOLE.format("|".join(sorted({info.short_name, "settings", "config"}))))
    return any(pattern.search(model.source(file)) for file in model.files_with(info.short_name))
