"""project_config.py - the settings a project keeps for these checks, in the place other linters use: raccode.toml or
.raccode.toml (the keys at the top level), else the table [tool.raccode] of pyproject.toml, else the places of former_names.py.
The first of them that has settings counts, the others are not read.

The file may stand in the root of the repository or in a folder of it (backend/pyproject.toml): there its masks start at that folder
and its rules hold for the files below it. In a folder that is not in git the folders above are asked too.

A person who runs the checks gets the file as it is on the disk, as with every linter. Where the author of a change must not quiet its review
(EXCEPTIONS_VARIABLE of runtime.py), what turns findings off comes from the base commit: a change of it works after the merge.
"""
import functools
import os
from typing import NamedTuple

from raccode import former_names

TABLE_NAME = "raccode"
# (file, its table; "" for the top level), the first one with settings counts
CONFIG_PLACES = tuple(dict.fromkeys([(TABLE_NAME + ".toml", ""), ("." + TABLE_NAME + ".toml", ""), ("pyproject.toml", TABLE_NAME), *former_names.FORMER_PLACES]))
CONFIG_FILES = tuple(dict.fromkeys(name for name, _table in CONFIG_PLACES))
SETTING_KEYS = {"django-dir": "REVIEW_DJANGO_DIR", "frontend-dir": "REVIEW_FRONTEND_DIR", "base-branch": "BASE_BRANCH",
                "max-output-lines": "REVIEW_MAX_OUTPUT_LINES", "all-codes": "REVIEW_ALL_CODES",
                "tests-time-limit": "REVIEW_TESTS_TIME_LIMIT", "tests-workers": "REVIEW_TESTS_WORKERS",
                "tests-memory-limit": "REVIEW_TESTS_MEMORY_LIMIT", "tests-network": "REVIEW_TESTS_NETWORK",
                "tests-disposable": "REVIEW_TESTS_DISPOSABLE"}
NOT_FROM_THE_BRANCH = {"BASE_BRANCH"}   # what a branch is compared with is no setting of that branch
FOLDER_SETTINGS = {"REVIEW_DJANGO_DIR", "REVIEW_FRONTEND_DIR"}   # paths, written from the folder of the file
MOST_FOLDERS_DEEP = 3   # services/shop/api/pyproject.toml
OTHER_CODE = {"node_modules", "venv", "env", "site-packages", "__pycache__", "dist", "build", "vendor"}
RULE_KEYS = {"ignore", "check", "per-file-ignores", "reasons", "enable", "exclude"}


class Config(NamedTuple):
    """One settings file. folder: where it stands, "" for the root; above: the way from it down to the root when it stands
    above the root ("back/api"), else ""."""
    file: str
    table: dict
    problem: str
    folder: str = ""
    above: str = ""

    def path_of(self, path):
        """The path of a file of the repository as this settings file writes it, None for a file it does not speak of."""
        if self.above:
            return self.above + "/" + path
        if not self.folder:
            return path
        return path[len(self.folder) + 1:] if path.startswith(self.folder + "/") else None


def read_configs(read, folders):
    """The settings files of the root and of these folders, in this order. read: the text of a file, by its path from the root."""
    found = []
    for folder in ("", *folders):
        name, table, problem = read_config(lambda name: read(folder + "/" + name if folder else name))
        if name:
            found.append(Config(folder + "/" + name if folder else name, table, problem, folder))
    return found


@functools.lru_cache(maxsize=16)
def folders_with_settings(root):
    """The folders below the root that have a settings file, the ones near the root first."""
    found, level = [], [""]
    for _ in range(MOST_FOLDERS_DEEP):
        below = []
        for folder in level:
            try:
                entries = sorted(os.scandir(os.path.join(root, folder)), key=lambda entry: entry.name)
            except OSError:
                continue
            below += [folder + "/" + entry.name if folder else entry.name for entry in entries
                      if not entry.name.startswith(".") and entry.name not in OTHER_CODE and entry.is_dir(follow_symlinks=False)]
        found += [folder for folder in below if any(os.path.isfile(os.path.join(root, folder, name)) for name in CONFIG_FILES)]
        level = below
    return tuple(found)


def configs_above(root):
    """The settings files of the folders above a root that is not in git, the nearest first; the home folder is not asked."""
    found, folder, home = [], os.path.dirname(root), os.path.expanduser("~")
    while folder != os.path.dirname(folder) and os.path.normcase(folder) != os.path.normcase(home):
        name, table, problem = read_config(lambda name: config_text(os.path.join(folder, name)))
        if name:
            above = os.path.relpath(root, folder).replace(os.sep, "/")
            found.append(Config("../" * (above.count("/") + 1) + name, table, problem, above=above))
        folder = os.path.dirname(folder)
    return found


def config_text(path):
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as config_file:
            return config_file.read()
    except OSError:
        return None


def read_config(read):
    """(file, its settings, what is wrong with it) of the first file that has settings, ("", {}, "") without one.
    read: gives the text of a file of the repository root, None or "" when there is none."""
    for name, table_name in CONFIG_PLACES:
        text = read(name)
        if text is None or table_name not in text:
            continue
        table, problem = settings_in(text, table_name)
        if table is not None:
            return name, table, problem
    return "", {}, ""


@functools.lru_cache(maxsize=16)
def settings_in(text, table_name):
    """(settings, problem) of [tool.<table_name>], of the top level without a name; (None, "") without the table."""
    from raccode.files.manifests import ManifestError, read_toml   # needs PyYAML, and only a project with settings needs it
    try:
        table = value_of(read_toml(text))
    except ManifestError as error:
        return {}, "is not valid TOML, nothing of it is applied: {}".format(error)
    if table_name:
        tools = table.get("tool")
        table = tools.get(table_name) if isinstance(tools, dict) else None
        if table is None:
            return None, ""
    if not isinstance(table, dict):
        return {}, "[tool.{}] is not a table".format(table_name)
    return {key.replace("_", "-"): value for key, value in table.items()}, ""


def value_of(node):
    """dict, list, str, bool or int of a Node; another value without quotes (a date, a float) as it is written."""
    if node.is_mapping:
        return {key.text: value_of(value) for key, value in node.own_pairs}
    if node.is_sequence:
        return [value_of(item) for item in node.items]
    if node.style:
        return node.text
    if node.text in ("true", "false"):
        return node.text == "true"
    return int(node.text) if node.text.lstrip("+-").isdigit() else node.text


def setting_in(name, configs, are_exceptions_of_the_base):
    """The value of the first settings file that has it; a folder is given as a path from the root."""
    for config in configs:
        value = setting_of(name, config.table, are_exceptions_of_the_base)
        if value and name in FOLDER_SETTINGS and config.above:
            return ""   # it stands above what is read
        if value:
            return os.path.normpath(os.path.join(config.folder, value)).replace(os.sep, "/") if name in FOLDER_SETTINGS and config.folder else value
    return ""


def setting_of(name, table, are_exceptions_of_the_base):
    """The value of a setting as an environment variable would give it, "" when the file does not set it."""
    key = next((key for key, setting in SETTING_KEYS.items() if setting == name), "")
    if key not in table or are_exceptions_of_the_base and name in NOT_FROM_THE_BRANCH:
        return ""
    value = table[key]
    if isinstance(value, bool):
        return "on" if value else "off"
    return str(value) if isinstance(value, (str, int)) else ""


def unknown_keys(table):
    return sorted(set(table) - RULE_KEYS - set(SETTING_KEYS))


def masks_of(paths):
    """The masks of "exclude": a folder stands for what is in it too."""
    return [mask for path in paths for mask in ([path] if any(sign in path for sign in "*?[") else [path.rstrip("/"), path.rstrip("/") + "/*"])]
