r"""Which files of JavaScript and TypeScript a program reads by their place and not by an import of their names: import.meta.glob,
require.context, import(`./examples/${name}`), readdir(join(root, "src/examples")), import text from "./sample.tsx?raw",
entities: [resolve("src/entities/*.ts")], a runner that takes every /Test\.ts$/.

    is_read_by_place(path)     True when some file of the project reads this one that way"""
import collections
import functools
import posixpath
import re

from raccode.core import PLAIN_GREP, is_script_code_file, read_text, run_process
from raccode.script_modules import ENDING_PATTERN, SOURCE_ROOTS, is_below, joined_path, script_modules

READER_FILES = ("*.ts", "*.tsx", "*.js", "*.jsx", "*.mjs", "*.cjs", "*.mts", "*.cts", "*.vue", "*.svelte", "*.astro", "*.mdx")
READING_TEST_PATTERN = re.compile(r"[.-](?:test|spec)\.[cm]?[jt]sx?$|(?:^|/)(?:__tests__|tests?|e2e)/")   # reads the files only to check them
READS = (r"import\.meta\.glob|require\.context|\bglob(Sync|by|bySync)?\(|\bfg(\.sync|\.glob)?\(|\breaddir(Sync)?\b|\breadFile(Sync)?\b|\bopendir(Sync)?\b"
         r"|\b(import|require)\([[:space:]]*(/\*[^*]*\*/)?[[:space:]]*`|\?raw|raw-loader|__dirname|import\.meta\.dirname|\*[[:alnum:]_.-]*(\.|\{\.?|@\()[cm]?[jt]sx?\b")
BUILT_NAME_PATTERN = re.compile(r"\b(?:import|require)\(\s*(?:/\*.*?\*/\s*)*`([^`]*)`", re.DOTALL)
FOLDER_CALL_PATTERN = re.compile(r"import\.meta\.glob(?:Eager)?(?:<[^(]*>)?\(|require\.context\(")
SAMPLE_IMPORT_PATTERN = re.compile(r"""(['"])(?:!*raw-loader!)?([^'"!\n]+?)(?:\?raw)?\1""")
DISK_PATTERN = re.compile(r"\b(?:readdir|readFile|opendir|glob|globby|globbySync|globSync|readdirSync|readFileSync|opendirSync|fg)\b")
WHOLE_TREE_PATTERN = re.compile(r"\brecursive\b|\*\*|withFileTypes|isDirectory\(")
# loadAll(__dirname), autoload(app, join(__dirname, "routes")): what is given a folder reads it; join() only makes a name
OWN_FOLDER = r"(?:__dirname|import\.meta\.dirname)"
GIVEN_FOLDER_PATTERN = re.compile(
    r"\b(?!(?:join|resolve|dirname|basename|relative|normalize|fileURLToPath|if|return|log|String)\b)[\w$]+\s*(?:<[^()]*>)?\(\s*(?:[\w$.]+\s*,\s*)?(?:"
    + OWN_FOLDER + r"|(?:path\.)?(?:join|resolve)\(\s*" + OWN_FOLDER + r"""((?:\s*,\s*(?:"[^"\n]*"|'[^'\n]*'))+)\s*,?\s*\))\s*[,)]""")
TEXT_PATTERN = re.compile(r"""(['"])((?:(?!\1)[^\\\n]){1,200})\1|`([^`\\]{1,200})`""")
GAP_PATTERN = re.compile(r"^\s*,\s*$")
HOLE_PATTERN = re.compile(r"\$\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}")
STEP_PATTERN = re.compile(r"^(?:[\w@.()\[\]-]|\0)+$")
GLOB_ENDING_PATTERN = re.compile(r"(?:\.|\.?[{(@]+\.?)[cm]?[jt]sx?(?:[,|]\.?[cm]?[jt]sx?)*[})]?$")
# entities: [resolve(process.cwd(), "src/entities/*.ts")]: an option of a library, which loads them
OPTION_PATTERN = re.compile(r"([A-Za-z_]\w*)['\"]?\s*:\s*\[?[^\]:;{}]*$")
CHOOSING_OPTION_PATTERN = re.compile(r"(?i)exclude|ignore|include|content|files|input|entry|project|scope|watch|pattern|glob|test|spec|source")
TOOL_SETTINGS_PATTERN = re.compile(r"(?:^|/)\.|[.-]config\.|\.conf\.|rc\.[cm]?[jt]s$|(?:^|/)[Gg]runtfile|(?:^|/)[Gg]ulpfile")
# name.endsWith("Test.ts"), /Test\.ts$/: the end of a name and more than its extension
NAME_END_PATTERN = re.compile(r"""\bendsWith\(\s*['"]([\w.-]*\w\.[cm]?[jt]sx?)['"]|/([\w-]*(?:\\?\.)?[\w-]+\\\.(?:[cm]?[jt]sx?\??|\(\??:?[a-z|]+\)|\[[a-z]+\]s?x?\??))\$/""")
LEAST_STEPS, LEAST_FOREIGN_STEPS = 2, 3   # of a path; three when it names a folder of another package


def is_read_by_place(path):
    """A script that walks through all of src/ reads the ordinary modules too: those somebody imports."""
    is_imported = bool(script_modules().importers.get(path))
    return path in places_read()[0] or not is_imported and (stands_where_read(path) or is_picked_by_name(path))


def is_picked_by_name(path):
    return any(pattern.search(path) and is_below(path, folder) and (is_loader or not is_mostly_imported_group(pattern, folder)) for pattern, folder, is_loader in names_picked())


@functools.lru_cache(maxsize=None)
def is_mostly_imported_group(pattern, folder):
    importers = script_modules().importers
    group = [path for path in script_modules().files if is_below(path, folder) and pattern.search(path)]
    return sum(bool(importers.get(path)) for path in group) * 2 > len(group)


@functools.lru_cache(maxsize=1)
def names_picked():
    """[(pattern of the paths, folder of the package of the reader, does a library load what the pattern finds?)]"""
    found, modules = set(), script_modules()
    for reader in readers():
        if READING_TEST_PATTERN.search(reader) or TOOL_SETTINGS_PATTERN.search(reader):
            continue
        text, package = read_text(reader) or "", modules.package_folder(reader) or ""
        for match in TEXT_PATTERN.finditer(text):
            written = HOLE_PATTERN.sub("", match[2] if match[2] is not None else match[3])
            pattern = pattern_of_glob(written)
            if pattern is not None:
                option = OPTION_PATTERN.search(text[max(0, match.start() - 200):match.start()])
                is_loader = option is not None and not CHOOSING_OPTION_PATTERN.search(option[1])
                if is_loader or pattern[1]:
                    found.add((pattern[0], "" if is_loader and pattern[1] else package, is_loader))
        if DISK_PATTERN.search(text):
            for one, other in NAME_END_PATTERN.findall(text):
                found.add((re.compile((re.escape(one) if one else other) + "$"), package, False))
    return sorted(found, key=str)


def pattern_of_glob(written):
    """(pattern of the paths of "../src/**/*.job.{ts,js}", does it ask for more of the name than the extension?), None of a text that is no such glob
    or one that takes every script."""
    ending = GLOB_ENDING_PATTERN.search(written)
    if ending is None or "*" not in written or written.startswith("!") or " " in written:
        return None
    steps = [step for step in written[:ending.start()].split("/")]
    while steps and steps[0] in ("", ".", ".."):
        steps.pop(0)
    has_own_name = bool(steps) and re.search(r"\w{2}", steps[-1]) is not None
    if not has_own_name and not any(re.fullmatch(r"[\w.-]+", step) and step not in SOURCE_ROOTS for step in steps[:-1]) or any(re.search(r"[^\w.*-]", step) for step in steps):
        return None
    made = "/".join(steps).replace("**/", "\0")
    made = re.escape(made).replace(re.escape("\0"), "(?:.*/)?").replace(r"\*", "[^/]*")
    return re.compile("(?:^|/)" + made + r"\.[cm]?[jt]sx?$"), has_own_name


@functools.lru_cache(maxsize=1)
def readers():
    _, output, _ = run_process([*PLAIN_GREP, "--untracked", "-l", "-e", READS, "--", *READER_FILES])
    return [path for path in output.split("\0") if path]


@functools.lru_cache(maxsize=None)
def is_mostly_imported(folder):
    """A script that lists such a folder makes an inventory of ordinary modules, it loads none of them."""
    importers = script_modules().importers
    inside = [path for path in script_modules().files if posixpath.dirname(path) == folder and is_script_code_file(path)]
    return sum(bool(importers.get(path)) for path in inside) * 2 > len(inside)


def stands_where_read(path):
    files, folders, steps = places_read()
    if path in files:
        return True
    folder = posixpath.dirname(path)
    if any(folder == one or is_whole and is_below(folder, one) for one, is_whole in folders):
        return True
    package, above = script_modules().package_folder(path), folder.split("/")
    for pattern, is_whole, reader_package in steps.get(above[-1], []) + steps.get("\0", []) + [
            found for step in above[:-1] for found in steps.get(step, ()) if found[1]]:
        if len(pattern) < (LEAST_STEPS if package == reader_package else LEAST_FOREIGN_STEPS):
            continue
        ends = range(len(pattern), len(above) + 1) if is_whole else [len(above)]
        if any(end >= len(pattern) and all(fits(step, wanted) for step, wanted in zip(above[end - len(pattern):end], pattern)) for end in ends):
            return not is_mostly_imported(folder)
    return False


def fits(step, wanted):
    return wanted == step or "\0" in wanted and re.fullmatch(re.escape(wanted).replace(re.escape("\0"), ".*"), step) is not None


@functools.lru_cache(maxsize=1)
def places_read():
    """(files read as a text, [(folder, with those below it?)], {last step of a path: [(its steps, with those below?, package of the reader)]})"""
    modules, files, folders, steps = script_modules(), set(), set(), collections.defaultdict(list)
    for reader in readers():
        if READING_TEST_PATTERN.search(reader):
            continue
        text, folder = read_text(reader) or "", posixpath.dirname(reader)
        for _, name in SAMPLE_IMPORT_PATTERN.findall("\n".join(row for row in text.split("\n") if "?raw" in row or "raw-loader" in row)):
            files.add(modules.resolved(folder, name))
        for name in BUILT_NAME_PATTERN.findall(text):
            fixed = name.partition("${")[0]
            if "/" in fixed and fixed != name:
                folders.update((place, True) for place in folders_named(modules, folder, fixed.rpartition("/")[0]))
        for call in FOLDER_CALL_PATTERN.finditer(text):
            for _, one, other in TEXT_PATTERN.findall(text[call.end():call.end() + 400].partition(")")[0]):
                fixed = (one or other).lstrip("!").partition("*")[0]
                if fixed.startswith((".", "/", "@", "~")):
                    below = "**" in (one or other) or "context" in call[0]
                    folders.update((place, below) for place in folders_named(modules, folder, fixed.rpartition("/")[0] if "*" in (one or other) else fixed))
        folders.update(folders_given(modules, folder, text))
        if DISK_PATTERN.search(text):
            is_whole, package = WHOLE_TREE_PATTERN.search(text) is not None, modules.package_of_folder(folder)
            for path in set(paths_written(text)):
                steps[path[-1] if "\0" not in path[-1] else "\0"].append((path, is_whole, package))
    return files - {None}, folders, steps


def folders_given(modules, folder, text):
    """[(folder, with those below?)] the module hands to a function. The folder of a whole package is what a build tool asks for, it loads no module."""
    for found in GIVEN_FOLDER_PATTERN.finditer(text):
        steps = "/".join(one or other for _, one, other in TEXT_PATTERN.findall(found[1] or ""))
        place = joined_path(folder, steps) if steps else folder
        if place and not steps.endswith("..") and place != modules.package_of_folder(place) and posixpath.basename(place) not in SOURCE_ROOTS:
            yield place, bool(steps)


def folders_named(modules, folder, name):
    """The folders "../examples", "/src/examples" or "@/examples" stand for."""
    package = modules.package_of_folder(folder) or ""
    if name.startswith("."):
        places = [joined_path(folder, name)]
    elif name.startswith("/"):
        places = [joined_path(package, name.lstrip("/"))]
    else:
        places = [joined_path(target.replace("*", name[len(start):])) for start, end, targets in modules.aliases(folder)
                  if start and end is not None and name.startswith(start) for target in targets]
        places += [joined_path(package, root, name[2:]) for root in SOURCE_ROOTS if name[:2] in ("@/", "~/")]
    return [place for place in places if place and posixpath.basename(place) not in SOURCE_ROOTS]


def paths_written(text):
    """The steps of every path in the texts of a file: "../a/src/examples", join(root, "src", "examples"), `components/${name}/examples`;
    a step built at run time is \\0. Without the name of a file at the end."""
    found, end = [], None
    for match in TEXT_PATTERN.finditer(text):
        written = HOLE_PATTERN.sub("\0", match[2] if match[2] is not None else match[3])
        if end is not None and GAP_PATTERN.match(text[end:match.start()]):
            found[-1] += "/" + written
        else:
            found.append(written)
        end = match.end()
    for written in found:
        path = []
        for step in written.replace("\\", "/").split("/"):
            if step in ("", ".", "..") or "*" in step or not STEP_PATTERN.match(step):
                if path or "*" in step:
                    break
                continue
            path.append(step)
        if path and (ENDING_PATTERN.search(path[-1]) or path[-1] == "\0" and len(path) > 1):
            path.pop()
        while path and path[0] == "\0":   # `${root}/src/samples`
            path.pop(0)
        if len(path) >= LEAST_STEPS and path[-1] not in SOURCE_ROOTS and any("\0" not in step and step not in SOURCE_ROOTS for step in path):
            yield tuple(path)
