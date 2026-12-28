"""What still speaks for a caller of an export of JavaScript or TypeScript that no other place names: the same question as
surely_unused.py asks for Python.

    export_doubt(file, line, name)     "" when nothing does, else the doubt, as words of the message"""
import collections
import functools
import posixpath
import re

from raccode.core import PLAIN_GREP, is_script_code_file, read_text, run_process
from raccode.script_modules import BUILT_FOLDER_PATTERN, ENDING_PATTERN, SOURCE_ROOTS, is_below, joined_path, read_loose_json, script_modules, texts_in
from raccode.surely_unused import WORD_PATTERN, are_halves, told_by_author

EXPORTED_NAME_PATTERN = re.compile(r"^export\s+(?:declare\s+)?(?:abstract\s+)?(?:async\s+)?(?:function\s*\*?|class|const|let|var)\s+([A-Za-z_$][\w$]*)", re.MULTILINE)
LEAST_COMPONENT_SET_FILES = 4
LEAST_SET_FILES, LEAST_SHARE_OF_HELPER, MOST_SHARE_OF_OTHERS = 10, .8, .1
LEAST_PARTS_OF_SET, LEAST_ALIKE, LONGEST_MEMBER = 4, 7, 400
DECLARED_PATTERN = re.compile(r"(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:function\s*\*?|class|const|let)\s+([A-Za-z_$][\w$]*)")
PART_OF_NAME_PATTERN = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")
NAME_OR_NUMBER_PATTERN = re.compile(r"[A-Za-z_$][\w$.]*|\d+")
TEXT_OR_COMMENT_PATTERN = re.compile(r"""//[^\n]*|/\*.*?\*/|'[^'\n]*'|"[^"\n]*"|`[^`]*`""", re.DOTALL)
LEAST_CROWD = 10   # so many modules of a folder, or exports of a module, are told in one finding when they are half of it or more


def export_doubt(path, line, name):
    if path in registry_files():
        return "registry.json offers its file to other projects"
    if is_part_of_component_set(path):
        return "it is part of a component set that was copied into the project as a whole"
    if is_part_of_set(path):
        return "its folder is a set of parts that know nothing of the project but one helper"
    if is_offered_by_package(path):
        return "the package is published and offers its module"
    text = read_text(path) or ""
    kept = told_by_author(path, name, "_".join(WORD_PATTERN.findall(name)) + "\n" + comment_above(text.split("\n"), line), head_comment(text))
    if kept:
        return kept
    others = [other for other in dict.fromkeys(EXPORTED_NAME_PATTERN.findall(text)) if other != name]
    half = next((other for other in others if are_halves(other, name)), "")
    return "it is the other half of {}, which is used".format(half) if half else ""


# ---- what the comments say ----
def comment_above(rows, line):
    above, rows = [], rows[:line - 1]
    while rows and rows[-1].strip().startswith(("//", "*", "/*", "@")):
        above.append(rows.pop().strip().lstrip("/* "))
    return "\n".join(reversed(above))


def head_comment(text):
    found = re.match(r"\s*(?:/\*.*?\*/|(?:[ \t]*//[^\n]*\n)+)", text, re.DOTALL)
    return "\n".join(row.strip().lstrip("/* ") for row in found[0].split("\n")) if found else ""


# ---- what the settings say ----
@functools.lru_cache(maxsize=None)
def settings_files(name):
    _, output, _ = run_process(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", name, "*/" + name])
    return [path for path in output.split("\0") if path and "node_modules/" not in path]


@functools.lru_cache(maxsize=1)
def registry_files():
    """The files of the items in a registry.json: other projects copy them by the name of the item."""
    found = set()
    for path in settings_files("registry.json"):
        items = read_loose_json(path).get("items")
        for item in items if isinstance(items, list) else ():
            files = item.get("files") if isinstance(item, dict) else None
            for file in files if isinstance(files, list) else ():
                name = file.get("path") if isinstance(file, dict) else file
                if isinstance(name, str):
                    found.add(joined_path(posixpath.dirname(path), name))
    return frozenset(found)


@functools.lru_cache(maxsize=1)
def component_sets():
    """[(folder of the component set, folder its registries write beside it or None, [folders its files import from])] of every components.json."""
    found = []
    for path in settings_files("components.json"):
        aliases = read_loose_json(path).get("aliases")
        if not isinstance(aliases, dict):
            continue
        folder = posixpath.dirname(path)
        places = {key: folder_named(folder, name) for key, name in aliases.items() if isinstance(name, str)}
        components = places.get("components")
        component_set = places.get("ui") if "ui" in aliases else components and components + "/ui"
        utils = aliases.get("utils")
        helpers = [places.get("lib"), places.get("hooks"), script_modules().resolved(folder, utils) if isinstance(utils, str) else None]
        if component_set:
            found.append((component_set, components if components != component_set else None, [component_set, *filter(None, helpers)]))
    return found


def folder_named(folder, name):
    """The folder "@/components/ui" stands for: by the paths of tsconfig.json, or in a package of the repository."""
    modules, places = script_modules(), []
    for start, end, targets in modules.aliases(folder):
        if start and end is not None and name.startswith(start):
            places += [target.replace("*", name[len(start):]) for target in targets]
    package = next((one for one in modules.packages if name.startswith(one + "/")), None)
    if package:
        places += [joined_path(modules.packages[package], root, name[len(package) + 1:]) for root in ("src", "")]
    if name[:2] in ("@/", "~/", "#/"):
        places += [joined_path(modules.package_of_folder(folder) or "", root, name[2:]) for root in SOURCE_ROOTS]
    return next((place for place in places if place and any(is_below(path, place) for path in modules.files)), None)


def is_part_of_set(path):
    """A component set without its settings file: nearly every file of the folder takes the same helper and hardly anything else of the project."""
    helper = helper_of_set(posixpath.dirname(path))
    return helper is not None and all(other == helper or posixpath.dirname(other) == posixpath.dirname(path) for other in script_modules().imports(path))


@functools.lru_cache(maxsize=None)
def helper_of_set(folder):
    modules = script_modules()
    inside = [path for path in modules.files if posixpath.dirname(path) == folder and is_script_code_file(path)]
    if len(inside) < LEAST_SET_FILES:
        return None
    taken = collections.Counter(other for path in inside for other in set(modules.imports(path)) if posixpath.dirname(other) != folder).most_common(2)
    if not taken or taken[0][1] < LEAST_SHARE_OF_HELPER * len(inside) or len(taken) > 1 and taken[1][1] > MOST_SHARE_OF_OTHERS * len(inside):
        return None
    return taken[0][0]


def is_one_of_set(path, name):
    """DropdownMenuGroup beside DropdownMenu, DropdownMenuItem and DropdownMenuLabel; the seventh function that differs from the others in names and texts
    only: the module keeps the set whole. A few alike functions are no set, most unused ones of those are plainly forgotten."""
    declared = declared_in(path)
    if name not in declared:
        return False
    if name[0].isupper() and path.endswith("x"):
        first = PART_OF_NAME_PATTERN.findall(name)[:1]
        if sum(other[0].isupper() and PART_OF_NAME_PATTERN.findall(other)[:1] == first for other in declared) >= LEAST_PARTS_OF_SET:
            return True
    return sum(form == declared[name] for form in declared.values()) >= LEAST_ALIKE


@functools.lru_cache(maxsize=512)
def declared_in(path):
    """Name -> code without its names, texts and numbers, of everything declared at the top of a module"""
    rows, found = (read_text(path) or "").split("\n"), {}
    for place, row in enumerate(rows):
        declared = DECLARED_PATTERN.match(row)
        if declared is None:
            continue
        is_one_row = row.rstrip().endswith(";") and all(row.count(one) == row.count(other) for one, other in ("()", "{}"))
        end = place if is_one_row else next((at for at in range(place, min(len(rows), place + LONGEST_MEMBER)) if rows[at][:1] in ("}", "]", ")")), place)
        code = NAME_OR_NUMBER_PATTERN.sub("w", TEXT_OR_COMMENT_PATTERN.sub(lambda text: "s" if text[0][0] in "'\"`" else "", "\n".join(rows[place:end + 1])))
        found.setdefault(declared[1], "".join(code.split()))
    return found


def is_part_of_component_set(path):
    for component_set, components, helpers in component_sets():
        if is_below(path, component_set):
            return True
        if components and is_below(path, components) and path.count("/") > components.count("/") + 1:
            folder = "/".join(path.split("/")[:components.count("/") + 2])
            if is_foreign_component_set(folder, tuple(helpers)):
                return True
    return False


@functools.lru_cache(maxsize=None)
def is_foreign_component_set(folder, helpers):
    """components/ai-elements: a folder that knows nothing of the project but the component set and its helpers, and most of whose files nobody imports."""
    modules = script_modules()
    files = [path for path in modules.files if is_below(path, folder)]
    if len(files) < LEAST_COMPONENT_SET_FILES or not any(is_below(other, helpers[0]) for path in files for other in modules.imports(path)) \
            or any(not any(is_below(other, place) for place in (folder, *helpers)) for path in files for other in modules.imports(path)):
        return False
    name = posixpath.basename(folder)
    endings = ("*.ts", "*.tsx", "*.js", "*.jsx", "*.vue", "*.svelte", "*.mdx")
    _, output, _ = run_process([*PLAIN_GREP, "--untracked", "-l", "-F", "-e", name + "/", "-e", name + "'", "-e", name + '"', "--", *endings])
    pending = {
        other for path in output.split("\0") if path in modules.files and not is_below(path, folder) for other in modules.imports(path) if is_below(other, folder)}
    used = set()
    while pending:
        used.add(one := pending.pop())
        pending |= {other for other in modules.imports(one) if is_below(other, folder)} - used
    return len(used) * 2 <= len(files)


@functools.lru_cache(maxsize=None)
def offered_places(folder):
    """(files, [patterns of files]) that package.json names for those who install the package."""
    settings, modules, files, patterns = read_loose_json(joined_path(folder, "package.json")), script_modules(), set(), []
    for text in texts_in([settings.get(key) for key in ("exports", "source", "types", "module", "main")]):
        for made_of in (text, BUILT_FOLDER_PATTERN.sub("src/", text), BUILT_FOLDER_PATTERN.sub("", text)):
            place = ENDING_PATTERN.sub("", joined_path(folder, made_of.replace(".d.ts", ".ts")))
            if "*" in place:
                patterns.append(re.compile(re.escape(place).replace(r"\*", ".+")))
            elif modules.file_of(place):
                files.add(modules.file_of(place))
    return files, patterns


def is_offered_by_package(path):
    """A module package.json names, or one an index file hands on whole from there: who installs the package calls it."""
    modules = script_modules()
    folder = modules.package_folder(path)
    if folder is None or not modules.is_published(folder):
        return False
    files, patterns = offered_places(folder)
    return any(pattern.fullmatch(ENDING_PATTERN.sub("", path)) for pattern in patterns) or any(modules.reaches(entry, path) for entry in files)


# ---- one finding for a catalogue ----
def crowds(unused):
    """{(file, line) of the first one: words of the finding}, {all (file, line) those stand for}: unused is [(file, line, name)]"""
    by_file, by_folder = collections.defaultdict(list), collections.defaultdict(list)
    for path, line, name in unused:
        by_file[path].append((line, name))
    for path in by_file:
        by_folder[posixpath.dirname(path)].append(path)
    told, members = {}, set()
    for folder, paths in sorted(by_folder.items()):
        if len(paths) >= LEAST_CROWD:
            modules = script_modules()
            inside = [path for path in modules.files if posixpath.dirname(path) == folder and is_script_code_file(path)]
            alone = sorted(path for path in paths if not modules.importers.get(path))
            if len(alone) >= LEAST_CROWD and len(alone) * 2 >= len(inside):
                told[alone[0], min(by_file[alone[0]])[0]] = "{} of {} modules of {}/ are used nowhere".format(len(alone), len(inside), folder)
                members.update((path, line) for path in alone for line, _ in by_file[path])
    for path, found in sorted(by_file.items()):
        rest = [line for line, _ in found if (path, line) not in members]
        exported = set(EXPORTED_NAME_PATTERN.findall(read_text(path) or ""))
        if len(rest) >= LEAST_CROWD and len(rest) * 2 >= len(exported):
            told[path, min(rest)] = "{} of {} exports of this module are used nowhere".format(len(rest), len(exported))
            members.update((path, line) for line in rest)
    return told, members
