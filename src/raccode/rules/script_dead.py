"""JavaScript and TypeScript nobody asks for, seen in the graph of imports and not in a search of names: a module nobody imports, a default
export beside a named one that every importer takes."""
import functools
import posixpath
import re

from raccode.core import CHECK, PLAIN_GREP, is_script_code_file, is_silent_rule, run_process, read_text
from raccode.facts import TEST_HELP_PATTERN
from raccode.rules.unused import DEMO_PROJECT_PATTERN, FRAMEWORK_ENTRY_NAMES
from raccode.script_conventions import is_loaded_by_framework
from raccode.script_loaders import is_mostly_imported, is_read_by_place
from raccode.script_modules import ENDING_PATTERN, ENTRY_PATTERN, script_modules
from raccode.script_unused import EXPORTED_NAME_PATTERN, export_doubt

UNUSED_MODULE, UNUSED_DEFAULT = "UNUSED_NEW_CODE/unused-script-module", "UNUSED_NEW_CODE/unused-default-export"
EXPORT_PATTERN = re.compile(r"^export\b", re.MULTILINE)
DEFAULT_PATTERN = re.compile(r"^export\s+default\s+([A-Za-z_$][\w$]*)\s*;?[ \t]*(?://.*)?$", re.MULTILINE)
EXPORT_LIST_PATTERN = re.compile(r"^export\s*\{([^}]*)\}\s*;?[ \t]*$", re.MULTILINE)
IMPORT_CLAUSE_PATTERN = re.compile(r"""\b(import|export)\s+(?:type\s+)?([\w$*{][^;'"`=]*?)\s*\bfrom\s*(['"])([^'"\n]+)\3""")
OTHER_IMPORT_PATTERN = re.compile(r"""\b(?:import|require|mock)\s*\(\s*(?:/\*.*?\*/\s*)*(['"`])([^'"`\n]+)\1""")
RUN_ALONE_PATTERN = re.compile(r"\A#!|\brequire\.main\b|\bimport\.meta\.main\b|\bprocess\.argv\b|\bself\.onmessage\b|\bdefineConfig\(")
RUN_ALONE_WORDS = ("#!", "require.main", "import.meta.main", "process.argv", "self.onmessage", "defineConfig(")   # one of them stands in every match
DECLARES_ONLY_PATTERN = re.compile(r"^export\s+(?:type|interface|declare)\b")
FILES_PER_GREP = 120
MOST_FILES_READ = 300   # changed files; more of them are searched with the project
MOST_NAMES_SEARCHED = 20
CODE_FILES = ("*.ts", "*.tsx", "*.js", "*.jsx", "*.mjs", "*.cjs", "*.mts", "*.cts", "*.vue", "*.svelte", "*.astro", "*.mdx")
SCRIPT_COMMENT_PATTERN = re.compile(r"""("(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*')|/\*.*?\*/|(?<!:)//[^\n]*|<!--.*?-->""", re.DOTALL)
# declared, a parameter, a method of its own, or imported
KNOWN_NAME = r"\b(?:const|let|var|function\*?|class|enum|namespace|async|get|set)\s+{0}\b|[{{,(\[]\s*(?:\.\.\.)?{0}\s*[,}}:)=\]]|\bas\s+{0}\b|\bimport\s+{0}\b|^\s*{0}\s*\([^()]*\)\s*[:{{]"
LEAST_HABIT = 3   # modules of a folder that export their name both ways


def check_dead_scripts(paths, changed_lines_by_file, is_new_file, findings):
    """paths: the changed script files; is_new_file(path): the branch wrote all of it."""
    paths = [path for path in paths if is_script_code_file(path) and not TEST_HELP_PATTERN.search(path) and not DEMO_PROJECT_PATTERN.match(path)
             and not ENTRY_PATTERN.search(path)]
    if not is_silent_rule(UNUSED_DEFAULT):
        for path in paths:
            check_default_export(path, changed_lines_by_file.get(path, ()), findings)
    if not is_silent_rule(UNUSED_MODULE):
        offered = [path for path in paths if is_new_file(path) and offers_code(path)]
        # the branch that writes a module imports it: a search of the project and the graph of imports are for the rest only
        named = names_in_files(offered, changed_lines_by_file) if len(changed_lines_by_file) <= MOST_FILES_READ else set()
        offered = [path for path in offered if named.isdisjoint(ways_to_name(path))]
        if len(offered) > MOST_NAMES_SEARCHED:   # the graph costs less than a search of the project for so many names
            offered = [path for path in offered if is_module_alone(path)]
        named = names_of_files(offered)
        for path in offered:
            if named.isdisjoint(ways_to_name(path)) and is_module_alone(path) and not is_read_by_place(path) \
                    and not script_modules().is_folder_of_routes(posixpath.dirname(path)) and not is_loaded_by_framework(path) \
                    and not is_used_without_import(path):
                line = first_export(read_text(path))
                if not export_doubt(path, line, ""):
                    findings.add(CHECK, path, line, "UNUSED_NEW_CODE", "no file imports this module or names its path.",
                                 "delete the file, or import it where the task needs it", sub_rule="unused-script-module")


def exported_names(text):
    return {name for name in EXPORTED_NAME_PATTERN.findall(text)} | {
        item.split()[-1] for items in EXPORT_LIST_PATTERN.findall(text) for item in items.split(",") if item.strip()} - {"default"}


def is_used_without_import(path):
    """Another file calls or renders the name, or names it after a path (`"./View.tsx#View"`), and neither declares nor imports it: a tool brings
    the module in."""
    names = sorted(exported_names(read_text(path) or ""))
    if not names:
        return False
    one_of = "|".join(re.escape(name) for name in names)
    used = re.compile(r"<(?:{0})[\s/>]|(?<![\w$.\"'`])(?:{0})\s*\(|#(?:{0})[\"'`]".format(one_of))
    name_pattern = re.compile(r"[\w$]+")
    _, output, _ = run_process([*PLAIN_GREP, "--untracked", "-l", "-w", "-F", *(word for name in names for word in ("-e", name)), "--", *CODE_FILES])
    for other in filter(None, re.split(r"[\0\n]", output)):
        if other == path:
            continue
        text = SCRIPT_COMMENT_PATTERN.sub(lambda found: found[1] or " ", read_text(other) or "")
        for found in used.finditer(text):
            name = next(word for word in name_pattern.findall(found[0]) if word in names)
            if found[0][0] == "#" or not re.search(KNOWN_NAME.format(re.escape(name)), text, re.MULTILINE):
                return True
    return False


def first_export(text):
    return text[:EXPORT_PATTERN.search(text).start()].count("\n") + 1


def role_of(path):
    """web of Button.web.tsx, service of users.service.ts"""
    return posixpath.basename(ENDING_PATTERN.sub("", path)).partition(".")[2]


@functools.lru_cache(maxsize=1)
def imported_roles():
    """Button.web.tsx is imported as ./Button and Popup.editorConfig.ts by a tool, users.service.ts by its whole name"""
    return {"", *(role_of(path) for path, importers in script_modules().importers.items() if importers)}


def offers_code(path):
    """1794400000000-add-users.ts: a number in front is the order for a tool."""
    name = name_of_module(path)
    if name[:1].isdigit() or name in FRAMEWORK_ENTRY_NAMES:
        return False
    text = read_text(path) or ""
    return EXPORT_PATTERN.search(text) is not None \
        and any(not DECLARES_ONLY_PATTERN.match(row) for row in text.split("\n") if row.startswith("export")) \
        and not (any(word in text for word in RUN_ALONE_WORDS) and RUN_ALONE_PATTERN.search(text))


def is_module_alone(path):
    """Nobody imports it, but most others of its folder are imported: where few are, a framework or a tool finds them by their place, or they are a set."""
    return not script_modules().importers.get(path) \
        and is_mostly_imported(posixpath.dirname(path)) and role_of(path) in imported_roles() \
        and posixpath.dirname(path) != script_modules().package_of_folder(posixpath.dirname(path))


def name_of_module(path):
    stem = posixpath.basename(ENDING_PATTERN.sub("", path))
    return posixpath.basename(posixpath.dirname(path)) if stem == "index" else stem


def ways_to_name(path):
    """save.web and save of save.web.ts"""
    name = name_of_module(path)
    return {name, name.partition(".")[0] or name}


def names_in_files(paths, files):
    """What names_of_files finds in these files."""
    if not paths:
        return set()
    names = sorted({name for path in paths for name in ways_to_name(path)}, key=len, reverse=True)
    pattern = re.compile("[/'\"`]({})(?:/index)?(?:\\.[a-z]+)*['\"`?) ]".format("|".join(map(re.escape, names))))
    return {name for path in files for name in pattern.findall(read_text(path) or "")}


def names_of_files(paths):
    """The names of these modules that end a path or stand alone in quotes somewhere: an alias nobody resolved, a worker, a page of HTML."""
    names, found = sorted({name for path in paths for name in ways_to_name(path)}), set()
    for start in range(0, len(names), FILES_PER_GREP):
        one_of = "|".join(re.sub(r"([.\[\]()*+?{}|^$\\])", r"\\\1", name) for name in names[start:start + FILES_PER_GREP])
        _, output, _ = run_process([*PLAIN_GREP, "--untracked", "-o", "-h", "-e", "[/'\"`]({})(/index)?(\\.[a-z]+)*['\"`?) ]".format(one_of)])
        for row in re.split(r"[\0\n]", output):
            row = row[1:-1].removesuffix("/index")
            found.update({row, row.partition(".")[0], ENDING_PATTERN.sub("", row)})
    return found


def doubled_name(text):
    """(place of the line, name) of `export default Name` when the module exports Name by its name too"""
    default = DEFAULT_PATTERN.search(text)
    if default is None:
        return None
    listed = {item.split()[-1] for items in EXPORT_LIST_PATTERN.findall(text) for item in items.split(",") if item.strip()}
    return (default.start(), default[1]) if default[1] in listed.union(EXPORTED_NAME_PATTERN.findall(text)) else None


@functools.lru_cache(maxsize=None)
def is_habit_of_folder(folder):
    """Most modules of the folder export their name both ways: the project wants it so."""
    inside = [path for path in script_modules().files if posixpath.dirname(path) == folder and is_script_code_file(path)]
    both = sum(doubled_name(read_text(path) or "") is not None for path in inside)
    return both >= LEAST_HABIT and both * 2 >= len(inside)


def check_default_export(path, changed_lines, findings):
    text = read_text(path) or ""
    found = doubled_name(text)
    if found is None:
        return
    line, name, modules = text[:found[0]].count("\n") + 1, found[1], script_modules()
    if line not in changed_lines or modules.is_folder_of_routes(posixpath.dirname(path)) or is_habit_of_folder(posixpath.dirname(path)):
        return
    importers = modules.importers.get(path)
    if importers and not any(takes_default(importer, path) for importer in importers) and not is_read_by_place(path) and not export_doubt(path, line, name):
        findings.add(CHECK, path, line, "UNUSED_NEW_CODE", "{} is exported by its name and as the default, and every import takes the name.".format(name),
                     "delete this line", sub_rule="unused-default-export")


def takes_default(importer, path):
    text, folder, modules = read_text(importer) or "", posixpath.dirname(importer), script_modules()
    for word, clause, _, name in IMPORT_CLAUSE_PATTERN.findall(text):
        if modules.resolved(folder, name) == path and (
                re.search(r"\bdefault\b|\*\s*as\b", clause) or word == "import" and not clause.lstrip().startswith("{")):
            return True
    return any(modules.resolved(folder, name) == path for _, name in OTHER_IMPORT_PATTERN.findall(text))
