"""Which module of a JavaScript or TypeScript project imports which, and where code of two modules can live: relative paths,
path aliases of tsconfig.json, packages of a monorepo, index files. The project says itself which folder may import which: by
the imports it has."""
import collections
import functools
import json
import os
import posixpath
import re

from raccode.core import SCRIPT_FILE_PATTERN, is_script_code_file, read_text, run_git, untracked_files

ENDINGS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts", ".vue", ".svelte")
ENDING_PATTERN = re.compile(r"\.(?:[cm]?[jt]sx?|vue|svelte)$")
IMPORTED_PATTERN = re.compile(   # import x from 'm', export * from 'm', import 'm', import('m'), require('m')
    r"""(?:\bfrom\s*|\bimport\s*\(?\s*|\brequire\s*\(\s*)(['"])([^'"\n]+)\1""")
HANDED_ON_PATTERN = re.compile(r"""\bexport\s+(?:type\s+)?(\*|\{[^}]*\})\s*from\s*(['"])([^'"\n]+)\2""")
WRITTEN_FILE_PATTERN = re.compile(r"""['"]((?:\./)?[\w./-]+\.[cm]?[jt]sx?)['"]""")
LOADED_LATER_PATTERN = re.compile(r"""\b(?:import|require)\s*\(\s*['"]([^'"\n]+)['"]""")
JSON_TEXT_OR_COMMENT_PATTERN = re.compile(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/', re.DOTALL)
LAST_COMMA_PATTERN = re.compile(r'("(?:\\.|[^"\\])*")|,(?=\s*[}\]])')
SOURCE_ROOTS = ("", "src", "app", "lib")   # where an alias like @/ or ~/ points when no tsconfig says it
LEAST_MIRRORED, MIRRORED_PART = 5, 0.6   # so many files of the smaller package stand in the other one at the same place
LEAST_SIBLINGS = 3   # so many folders side by side that never import each other are kept apart on purpose
SLICES_PATTERN = re.compile(r"(?:^|/)(?:features|modules|pages|views|screens|domains|entities|widgets|apps)$")   # one of these is enough of a word
# A file its framework loads by its place: nobody imports from it
ENTRY_PATTERN = re.compile(r"(?:^|/)(?:(?:app|pages)/(?:.*/)?(?:page|layout|route|loading|error|not-found|template|default|_app|_document)"
                           r"|pages/api/.*|(?:src/)?(?:main|index))\.[cm]?[jt]sx?$")

# Folders where a router makes a page of every file: name of the folder -> (package of the router, start of a name it leaves out)
ROUTERS = {
    "routes": (("@remix-run/dev", ""), ("@react-router/fs-routes", ""), ("@tanstack/react-start", "-"), ("@tanstack/solid-start", "-"),
               ("@tanstack/router-plugin", "-"), ("@tanstack/router-vite-plugin", "-"), ("@tanstack/router-cli", "-")),
    "pages": (("next", ""), ("nuxt", ""), ("astro", "_"), ("gatsby", "")),
}


def read_loose_json(path):
    """tsconfig.json may have comments and commas after the last item."""
    text = JSON_TEXT_OR_COMMENT_PATTERN.sub(lambda found: found[1] or "", read_text(path).lstrip("\ufeff"))
    try:
        value = json.loads(LAST_COMMA_PATTERN.sub(lambda found: found[1] or "", text))
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def joined_path(*parts):
    path = posixpath.normpath(posixpath.join(*parts))
    return "" if path == "." else path


BUILT_FOLDER_PATTERN = re.compile(r"^(?:\./)?(?:dist|build|lib|out)/(?:(?:esm|cjs|es|types)/)?")   # dist/a.js is made of src/a.ts


class ScriptModules:   # one for a run: its caches live as long as it does
    """files: the script files of the project. The imports of a file are read when somebody asks for them."""

    def __init__(self, files):
        self.files = {path for path in files if SCRIPT_FILE_PATTERN.search(path)}
        self.by_stem = collections.defaultdict(list)
        for path in sorted(files):
            self.by_stem[ENDING_PATTERN.sub("", path)].append(path)
        self.packages = self.read_packages()

    # ---- names of modules ----
    @staticmethod
    def read_packages():
        """Name -> folder of every package.json of the repository."""
        found = {}
        for path in (run_git(["ls-files", "-z", "--", "package.json", "*/package.json"]) or "").split("\0"):
            if path and "node_modules/" not in path:
                name = read_loose_json(path).get("name")
                if isinstance(name, str) and name:
                    found.setdefault(name, posixpath.dirname(path))
        return found

    @functools.lru_cache(maxsize=None)
    def aliases(self, folder):
        """[(start of the name, end of it, [paths])] of the nearest tsconfig.json or jsconfig.json, the longest start first."""
        while True:
            for name in ("tsconfig.json", "jsconfig.json", "tsconfig.app.json", "tsconfig.base.json"):
                path = joined_path(folder, name)
                if os.path.isfile(path):
                    found = self.aliases_of(path)
                    if found:
                        return found
            if not folder:
                return []
            folder = posixpath.dirname(folder)

    def aliases_of(self, path, depth=0):
        settings, folder = read_loose_json(path), posixpath.dirname(path)
        options = settings.get("compilerOptions")
        options = options if isinstance(options, dict) else {}
        base = joined_path(folder, options["baseUrl"]) if isinstance(options.get("baseUrl"), str) else None
        paths = options.get("paths")
        found = []
        for name, targets in paths.items() if isinstance(paths, dict) else ():
            start, star, end = name.partition("*")
            places = [joined_path(folder if base is None else base, target) for target in targets if isinstance(target, str)] \
                if isinstance(targets, list) else []
            found.append((start, end if star else None, places))
        if base is not None:
            found.append(("", "", [joined_path(base, "*")]))
        if not found and depth < 4:
            above = settings.get("extends")
            for one in above if isinstance(above, list) else [above]:
                if isinstance(one, str) and one.startswith("."):
                    parent = joined_path(folder, one if one.endswith(".json") else one + ".json")
                    found = self.aliases_of(parent, depth + 1) if os.path.isfile(parent) else []
                    if found:
                        break
            references = settings.get("references")   # tsconfig.json of vite: the options stand in tsconfig.app.json
            for one in references if not found and isinstance(references, list) else ():
                parent = joined_path(folder, one["path"]) if isinstance(one, dict) and isinstance(one.get("path"), str) else ""
                found = self.aliases_of(parent, depth + 1) if parent.endswith(".json") and os.path.isfile(parent) else []
                if found:
                    break
        return sorted(found, key=lambda alias: -len(alias[0]))

    def file_of(self, stem):
        """The file a path without its ending names: itself, or the index of a folder."""
        for path in (stem, ENDING_PATTERN.sub("", stem), joined_path(stem, "index")):
            if path in self.by_stem:
                return self.by_stem[path][0]
        return None

    def package_folder(self, path):
        """The folder of the nearest package.json, None without one."""
        return self.package_of_folder(posixpath.dirname(path))

    @functools.lru_cache(maxsize=None)
    def package_of_folder(self, folder):
        while not os.path.isfile(joined_path(folder, "package.json")):
            if not folder:
                return None
            folder = posixpath.dirname(folder)
        return folder

    @functools.lru_cache(maxsize=None)
    def is_published(self, folder):
        """Is the package made to be installed by others: not private, and it says what it offers?"""
        settings = read_loose_json(joined_path(folder, "package.json")) if folder is not None else {}
        return bool(settings) and settings.get("private") is not True and any(
            settings.get(key) for key in ("main", "module", "exports", "publishConfig"))

    @functools.cached_property
    def entries_of_libraries(self):
        """The files a build makes a library of: named in tsup.config.ts, rollup.config.js, or by a published package.json."""
        found = set()
        for path in self.by_stem_of("tsup.config", "rollup.config"):
            folder = posixpath.dirname(path)
            found.update(self.file_of(joined_path(folder, name)) for name in WRITTEN_FILE_PATTERN.findall(read_text(path) or ""))
        for name, folder in self.packages.items():
            if self.is_published(folder):
                found.add(self.resolved(folder, name))
        return found - {None}

    def by_stem_of(self, *names):
        return [path for name in names for stem, paths in self.by_stem.items() if posixpath.basename(stem) == name for path in paths]

    def is_offered(self, path):
        """Does a library of the repository hand the file on to people outside of it?"""
        return path in self.entries_of_libraries or not self.entries_of_libraries.isdisjoint(self.all_importers(path)) and any(
            self.reaches(entry, path) for entry in self.entries_of_libraries)

    def reaches(self, entry, path):
        """export * from "./a": is the file handed on by the entry, through any number of index files?"""
        seen, pending = set(), [entry]
        while pending:
            one = pending.pop()
            if one == path:
                return True
            for name, _ in self.exports(one)[0]:
                target = self.resolved(posixpath.dirname(one), name)
                if target is not None and target not in seen:
                    seen.add(target)
                    pending.append(target)
        return False

    @functools.lru_cache(maxsize=None)
    def offered(self, folder, inner):
        """The files package.json names for an import of the package ("") or of a part of it ("icons", "server/auth")."""
        settings = read_loose_json(joined_path(folder, "package.json"))
        named, found = settings.get("exports"), []
        if isinstance(named, dict) and any(str(key).startswith(".") for key in named):
            for key, value in named.items():
                start, star, end = key.removeprefix("./").removeprefix(".").partition("*")
                if inner == start and not star:
                    found = texts_in(value) + found   # an exact name goes before a pattern
                elif star and inner.startswith(start) and inner.endswith(end) and len(inner) > len(start) + len(end):
                    found += [text.replace("*", inner[len(start):len(inner) - len(end)]) for text in texts_in(value)]
        elif not inner:
            found = texts_in(named) + texts_in([settings.get(key) for key in ("source", "types", "module", "main")])
        return tuple(dict.fromkeys(found))

    @functools.lru_cache(maxsize=None)
    def resolved(self, folder, name):
        """The file of the project an import in this folder names, None for a library."""
        if name.startswith("."):
            return self.file_of(joined_path(folder, name))
        for start, end, places in self.aliases(folder):
            if end is None and name == start or end is not None and name.startswith(start) and name.endswith(end):
                middle = name[len(start):len(name) - len(end or "")] if end is not None else ""
                for place in places:
                    path = self.file_of(place.replace("*", middle))
                    if path:
                        return path
        parts = name.split("/")
        package = "/".join(parts[:2]) if name.startswith("@") else parts[0]
        if package in self.packages:
            inner = name[len(package) + 1:]
            for target in self.offered(self.packages[package], inner):
                for made_of in (target, BUILT_FOLDER_PATTERN.sub("src/", target), BUILT_FOLDER_PATTERN.sub("", target)):
                    path = self.file_of(joined_path(self.packages[package], made_of.replace(".d.ts", ".ts")))
                    if path:
                        return path
            for root in ("src", "", "lib", "dist"):
                path = self.file_of(joined_path(self.packages[package], root, inner or "index"))
                if path:
                    return path
        if name[:2] in ("@/", "~/", "#/") or name.startswith("src/"):
            home = self.package_of_folder(folder) or ""
            for root in SOURCE_ROOTS:
                path = self.file_of(joined_path(home, root, name.split("/", 1)[1]))
                if path:
                    return path
        return None

    @functools.lru_cache(maxsize=None)
    def exports(self, path):
        """([(module, {name outside: name there} or None for all)] the file hands on, its text)"""
        text = read_text(path) or ""
        found = [(name, None if names.startswith("*") else dict(map(renamed_export, filter(None, map(str.strip, names.strip("{}").split(","))))))
                 for names, _, name in HANDED_ON_PATTERN.findall(text)]
        return found, text

    @functools.lru_cache(maxsize=None)
    def home_of(self, path, name, exported, depth=0):
        """(file that defines what this file imports under this name of the module, its name there). An index file and other
        modules only hand it on. The file is None for a library."""
        target = self.resolved(posixpath.dirname(path), name)
        if target is None or depth > 5 or exported == "*":
            return target, exported
        handed, text = self.exports(target)
        for module, names in handed:
            if names is not None and exported in names:
                return self.home_of(target, module, names[exported], depth + 1)
        if any(names is None for _, names in handed) and not re.search(
                r"\bexport\b[^;=('\"]*\b" + re.escape(exported) + r"\b", text):
            for module, names in handed:
                home = self.home_of(target, module, exported, depth + 1) if names is None else (None, "")
                if home[0] is not None and re.search(r"\bexport\b[^;=('\"]*\b" + re.escape(exported) + r"\b", self.exports(home[0])[1]):
                    return home
        return target, exported

    def are_mirrored(self, path, other):
        """The same place in two packages that have most of their files in the same places: the one is kept as a whole copy of
        the other (two editions, two frameworks), and no single function of it can be joined."""
        folders = [self.package_folder(one) for one in (path, other)]
        inside = [one[len(folder) + 1 if folder else 0:] for one, folder in zip((path, other), folders) if folder is not None]
        return folders[0] != folders[1] and len(set(inside)) == 1 and len(inside) == 2 and self.is_mirror(*sorted(folders))

    @functools.lru_cache(maxsize=None)
    def is_mirror(self, folder, other):
        sides = [{path[len(one) + 1 if one else 0:] for path in self.files if is_below(path, one)} for one in (folder, other)]
        return len(sides[0] & sides[1]) >= max(LEAST_MIRRORED, MIRRORED_PART * min(map(len, sides)))

    # ---- who imports whom ----
    @functools.lru_cache(maxsize=None)
    def imports(self, path):
        """The files of the project this file imports, also to hand them on."""
        folder = posixpath.dirname(path)
        found = {self.resolved(folder, name) for _, name in IMPORTED_PATTERN.findall(read_text(path) or "")}
        return frozenset(found - {None, path})

    @functools.cached_property
    def edges(self):
        """[(file, file it imports)] of the whole project, tests and stories left out."""
        return [(path, other) for path in sorted(self.files) if is_script_code_file(path) for other in self.imports(path)]

    @functools.cached_property
    def importers(self):
        """File -> files that import it or hand it on, tests and stories too: they are callers as well."""
        found = collections.defaultdict(set)
        for path in sorted(self.files):
            for other in self.imports(path):
                found[other].add(path)
        return found

    def all_importers(self, path):
        """The files that may import something of this file, straight or through an index file."""
        found, pending = set(), [path]
        while pending:
            for importer in self.importers.get(pending.pop(), ()):
                if importer not in found:
                    found.add(importer)
                    if self.exports(importer)[0]:
                        pending.append(importer)
        return found

    def is_loaded_later(self, path):
        """import("./Page"), lazy(() => import("./Page")): what is done with it then is not seen."""
        for importer in self.all_importers(path):
            for module in LOADED_LATER_PATTERN.findall(read_text(importer) or ""):
                if self.resolved(posixpath.dirname(importer), module) == path:
                    return True
        return False

    @functools.cached_property
    def edges_from(self):
        """Path or folder -> [(file at or below it, file it imports)]"""
        found = collections.defaultdict(list)
        for edge in self.edges:
            parts = edge[0].split("/")
            for count in range(len(parts) + 1):
                found["/".join(parts[:count])].append(edge)
        return found

    @functools.lru_cache(maxsize=None)
    def imported_between(self, folder, other):
        """How many imports lead from files at or below the one path to files at or below the other."""
        return sum(is_below(imported, other) for _, imported in self.edges_from.get(folder, ()))

    @functools.lru_cache(maxsize=None)
    def are_kept_apart(self, parent):
        """The folders right below this one do not import each other: features/orders and features/users, two pages."""
        inside, between = collections.Counter(), 0
        for path in self.files:
            if is_below(path, parent):
                step = path[len(parent) + 1 if parent else 0:].split("/")
                if len(step) > 1:
                    inside[step[0]] += 1
        for path, imported in self.edges_from.get(parent, ()):
            if is_below(imported, parent):
                one, other = (item[len(parent) + 1 if parent else 0:].split("/") for item in (path, imported))
                between += len(one) > 1 and len(other) > 1 and one[0] != other[0]
        return len(inside) >= (2 if SLICES_PATTERN.search(parent) else LEAST_SIBLINGS) and between * 20 <= sum(inside.values())

    def may_import(self, path, other):
        """Does an import of the other file go the way the imports of the project go?"""
        if path == other:
            return True
        if ENTRY_PATTERN.search(other) or path in self.imports(other):
            return False
        parent, own_step, other_step = parted(path, other)
        forth, back = (self.imported_between(*pair) for pair in ((own_step, other_step), (other_step, own_step)))
        if forth or back:
            return forth > 0 and forth * 10 >= back   # one import against the way is a mistake, not a way
        has_folders = own_step != path and other_step != other
        return not (has_folders and self.are_kept_apart(parent))

    @functools.lru_cache(maxsize=4096)
    def common_place(self, path, other, kind, needed=frozenset()):
        """The folder where one function for code of two files can live, "" when the project does not show one: their own
        folder, the folder of one of them when the other side imports from there already, else the folder with code of this
        kind that both sides import from and that imports nothing from them: "src/shared" for two pages, "packages/ui" for two
        packages. kind: "component", "hook" or "function"; needed: the files the code itself imports."""
        from raccode.script_loaders import is_read_by_place   # it needs this module
        if posixpath.dirname(path) == posixpath.dirname(other) and not self.is_folder_of_routes(posixpath.dirname(path)) \
                and not (is_read_by_place(path) and is_read_by_place(other)):
            return posixpath.dirname(path)
        parent, own_step, other_step = parted(path, other)
        for importer, holder, importer_step, step in ((path, other, own_step, other_step), (other, path, other_step, own_step)):
            if self.imported_between(importer_step, step) and self.may_import(importer, holder) and self.can_hold(posixpath.dirname(holder), needed) \
                    and not self.is_folder_of_routes(posixpath.dirname(holder)):
                return posixpath.dirname(holder)
        package, found = self.package_folder(path), {}
        for side, step in enumerate((own_step, other_step)):
            for _, imported in self.edges_from.get(step, ()):
                if not is_below(imported, own_step) and not is_below(imported, other_step) and is_of_kind(imported, kind) \
                        and not ENTRY_PATTERN.search(imported) and not self.is_folder_of_routes(posixpath.dirname(imported)):
                    found.setdefault(self.layer_of(imported, parent), [0, 0])[side] += 1
        fit = [(self.package_folder(layer + "/x") == package, len(common_start(layer, parent)), min(counts), layer)
               for layer, counts in found.items() if min(counts) and layer
               and not self.imported_between(layer, own_step) and not self.imported_between(layer, other_step)]
        return next((layer for *_, layer in sorted(fit, reverse=True) if self.can_hold(layer, needed)), "")

    @functools.lru_cache(maxsize=None)
    def is_folder_of_routes(self, folder):
        """Would the router of the package make a page of a new file in this folder? A folder _parts or -parts may be left out by it."""
        package = self.package_of_folder(folder)
        if package is None:
            return False
        settings, steps = read_loose_json(joined_path(package, "package.json")), folder[len(package):].strip("/").split("/")
        used = {name for key in ("dependencies", "devDependencies") if isinstance(settings.get(key), dict) for name in settings[key]}
        for place, step in enumerate(steps):
            if steps[:place] in ([], ["src"], ["app"], ["src", "app"]) and any(
                    router in used and not (left_out and any(below.startswith(left_out) for below in steps[place + 1:]))
                    for router, left_out in ROUTERS.get(step, ())):
                return True
        return False

    def can_hold(self, folder, needed):
        """Can code of this folder import what the lines need? Not from a folder that imports from this one, and never the
        other way: a view of layouts/ is not for ui/."""
        for path in needed:
            if not is_below(path, folder):
                step = self.layer_of(path, folder)
                if step and self.imported_between(step, folder) and not self.imported_between(folder, step):
                    return False
        return True

    def layer_of(self, path, parent):
        """The folder of a file right below the one two files have in common, or below what it has in common with that one:
        src/lib of src/lib/dates/format.ts. For a file of another package its package."""
        package = self.package_folder(path)
        if package and package != parent and not is_below(parent, package):
            return package
        folder, common = posixpath.dirname(path), common_start(posixpath.dirname(path), parent)
        return "/".join(folder.split("/")[:len(common) + 1])


def texts_in(value):
    """Every text of an entry of package.json: {"import": "./dist/a.js", "types": ["./dist/a.d.ts"]}"""
    if isinstance(value, str):
        return [value]
    return [text for item in (value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()) for text in texts_in(item)]


def renamed_export(item):
    """"a as b" of an export: (b, a)"""
    parts = re.sub(r"^type\s+", "", item).split()
    return parts[-1], parts[0]


def is_below(path, folder):
    return not folder or path == folder or path.startswith(folder + "/")


def common_start(path, other):
    parts = []
    for one, another in zip(path.split("/"), other.split("/")):
        if one != another:
            break
        parts.append(one)
    return parts


def parted(path, other):
    """(folder both stand in, the step below it that leads to the one, the step that leads to the other)"""
    parent = common_start(path, other)
    return "/".join(parent), *("/".join(item.split("/")[:len(parent) + 1]) for item in (path, other))


def is_of_kind(path, kind):
    name = ENDING_PATTERN.sub("", posixpath.basename(path))
    is_hook = re.match(r"use[-A-Z]", name) is not None or "/hooks/" in "/" + path
    if kind == "hook":
        return is_hook
    is_component = path.endswith(("x", ".vue", ".svelte")) and not is_hook
    return is_component if kind == "component" else not is_component and not is_hook


@functools.lru_cache(maxsize=1)
def script_modules():
    """The script files of the project with those git does not know yet."""
    names = {*(run_git(["ls-files", "-z"]) or "").split("\0"), *untracked_files().split("\n")}
    return ScriptModules([path for path in names if ENDING_PATTERN.search(path) and not path.endswith(".d.ts") and os.path.isfile(path)])
