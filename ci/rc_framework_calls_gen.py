"""Makes src/raccode/data/framework_calls.txt: which names the public libraries call or read on the classes a project
gives them (framework_calls.py asks it). A person runs it when the libraries get new versions.

    python -I ci/rc_framework_calls_gen.py --packages <site-packages> --packages <another> [--shapes] [--out <file>]

Reads the sources with ast only, nothing is imported. Several folders: the versions are joined, a name counts when one of them uses it.
What the sources do not show stands in rc_framework_calls_by_hand.py, with the page of the documentation that says it."""
import argparse
import ast
import collections
import os
import re
import sys

sys.dont_write_bytecode = True
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "ci"))
import package_source  # noqa: E402

package_source.use_package_source(REPO)   # the model of this clone, not the installed one
from rc_framework_calls_by_hand import BUILT, BY_PATH, BY_SHAPE, DOCUMENTED, LIBRARIES, MADE_FOR_OTHERS, REGISTERING, UNSEEN  # noqa: E402
from raccode.model import framework_calls  # noqa: E402
from raccode.model.api import ProjectModel  # noqa: E402
from raccode.model.base import FUNCTION_NODES, block_statements, dotted_text  # noqa: E402

SKIPPED_PARTS = {"tests", "test", "testing", "locale", "conf_templates", "conftest", "_vendor", "_vendored_packages"}
SKIPPED_FILES = re.compile(r"^(rest_framework/compat|django/contrib/gis/(gdal|geos|db/backends)/.*|django/db/backends/(oracle|mysql|postgresql|sqlite3)/.*|django/contrib/\w+/migrations/.*"
                           r"|django/db/migrations/(autodetector|executor|graph|loader|optimizer|questioner|recorder|serializer|state|writer))\.py$|^(logging|unittest|concurrent)/__main__"
                           r"|^(sqlalchemy/(dialects|testing|cyextension|engine|connectors|sql/(compiler|crud|lambdas|coercions|traversals|cache_key|annotation|operators|util|roles)|ext/(mypy|asyncio))|pydantic/(v1|mypy|deprecated|_migration)|aiohttp/client|hypothesis/(internal|extra)|faker/providers|jinja2/.*(lexer|parser|compiler)"
                           r"|allauth/socialaccount/providers/(?!base|oauth|openid)|social_core/backends/(?!base|oauth|open_id)|social_core/tests|kombu/transport/(?!base|virtual)|scrapy/commands"
                           r"|urllib3/contrib|httpx/_transports|click/_|rich/_|typer/_|pytest_django/runner|tornado/platform|werkzeug/debug|import_export/templates|debug_toolbar/panels/(?!__init__)).*\.py$")
KEPT_PLACES = {"django/test"}
TEMPLATE_ENDINGS = (".html", ".txt", ".jinja", ".js")
HOLE = "\0"

def package_files(root, folders):
    for folder in folders.split():
        if os.path.isfile(os.path.join(root, folder + ".py")):
            yield folder + ".py"
        for place, inner, names in os.walk(os.path.join(root, folder)):
            here = os.path.relpath(place, root).replace(os.sep, "/")
            inner[:] = sorted(name for name in inner if name not in SKIPPED_PARTS or here + "/" + name in KEPT_PLACES)
            for name in sorted(names):
                path = os.path.relpath(os.path.join(place, name), root).replace(os.sep, "/")
                if name.endswith((".py",) + TEMPLATE_ENDINGS) and not SKIPPED_FILES.search(path):
                    yield path


def shape_of(node):
    """The text of an expression that makes a name, with a hole for each part that is not written."""
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else None
    if isinstance(node, ast.JoinedStr):
        return "".join(value.value if isinstance(value, ast.Constant) else HOLE for value in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) and isinstance(node.left, ast.Constant) and isinstance(node.left.value, str):
        return re.sub(r"%(\(\w+\))?s", HOLE, node.left.value)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = shape_of(node.left), shape_of(node.right)
        return (left or HOLE) + (right or HOLE) if left or right else None
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format" and isinstance(node.func.value, ast.Constant):
        return re.sub(r"\{[^}]*\}", HOLE, node.func.value.value) if isinstance(node.func.value.value, str) else None
    return None


def is_built_name(text):
    return bool(text) and HOLE in text and re.fullmatch(r"\w*(\0\w*)+", text) and re.search(r"[a-z]{2}", text)


class LibraryReader:
    """What one library in one folder says: names its classes have and read on themselves, names it reads on other objects."""

    def __init__(self, model, files):
        self.model, self.files = model, files
        self.classes = {}   # dotted name -> (bases, names)
        self.second = collections.defaultdict(set)   # dotted name -> the modules it can be imported from
        self.read, self.asked, self.shapes = set(), set(), collections.defaultdict(set)
        self.functions, self.fixtures = set(), set()

    def run(self):
        for file in self.files:
            if file.endswith(".py"):
                tree = self.model.tree(file)
                if tree is not None:
                    self.read_module(file, tree)
                    self.model.forget(file)
            else:
                text = self.model_text(file)
                for tag in re.findall(r"\{[{%](.*?)[%}]\}", text, re.S):
                    self.read.update(re.findall(r"\.([A-Za-z_]\w*)", tag))
        return self

    def model_text(self, file):
        with open(os.path.join(self.model.root, file), encoding="utf-8", errors="replace") as handle:
            return handle.read()

    def read_module(self, file, tree):
        module = self.model.module_of(file)
        modules = {(alias.asname or alias.name).split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
        for statement in block_statements(tree.body):
            if isinstance(statement, ast.ClassDef):
                self.read_class(self.model.class_info("{}.{}".format(module, statement.name)), statement)
            elif isinstance(statement, FUNCTION_NODES):
                self.functions.add("{}.{}".format(module, statement.name))
                if any(re.search(r"\bfixture\b", ast.unparse(item)) for item in statement.decorator_list):
                    self.fixtures.add(statement.name)
            elif isinstance(statement, ast.ImportFrom):
                for alias in statement.names:
                    if alias.name == "*" or alias.name[:1].isupper():
                        self.second_names(module, alias, statement, file)
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load) and getattr(node.value, "id", "") not in modules | {"self", "cls"}:
                self.read.add(node.attr)
            elif isinstance(node, ast.Call) and getattr(node.func, "id", "") in ("getattr", "hasattr") and len(node.args) > 1:
                name = getattr(node.args[1], "value", None)
                if isinstance(name, str) and getattr(node.args[0], "id", "") not in ("self", "cls"):
                    self.asked.add(name)

    def second_names(self, module, alias, statement, file):
        names = [alias.asname or alias.name]
        if alias.name == "*":
            found = self.model.imported(file, statement.module, None, statement.level)
            tree = self.model.tree(found.file) if found is not None and found.file else None
            names = [getattr(node, "name", None) or node.id for node in ast.walk(tree) if isinstance(node, ast.ClassDef) or isinstance(node, ast.Name)
                     and node.id[:1].isupper()] if tree is not None else []
        for name in dict.fromkeys(names):
            found = self.model.lookup("{}.{}".format(module, name))
            if found is not None and found.kind == "class" and found.file:
                self.second[found.name].add("{}.{}".format(module, name))

    def read_class(self, info, node):
        if info is None or info.name in self.classes:
            return
        names, texts, asks_any = set(), set(), False
        for item in block_statements(node.body):
            if isinstance(item, FUNCTION_NODES):
                names.add(item.name)
            elif isinstance(item, (ast.Assign, ast.AnnAssign)):
                targets = item.targets if isinstance(item, ast.Assign) else [item.target]
                names.update(part.id for target in targets for part in ast.walk(target) if isinstance(part, ast.Name))
                texts.update(part.value for part in ast.walk(item.value or ast.Pass()) if isinstance(part, ast.Constant) and isinstance(part.value, str))
            elif isinstance(item, ast.ClassDef):
                names.add(item.name)
        for part in ast.walk(node):
            if isinstance(part, ast.Attribute) and (getattr(part.value, "id", "") in ("self", "cls") or isinstance(part.value, ast.Call)
                                                    and getattr(part.value.func, "id", "") == "super"):
                names.add(part.attr)
            elif isinstance(part, ast.Call) and getattr(part.func, "id", "") in ("getattr", "hasattr") and len(part.args) > 1:
                shape = shape_of(part.args[1])
                if getattr(part.args[0], "id", "") in ("self", "cls"):
                    names.update([shape] if shape and shape.isidentifier() else [])
                    asks_any = asks_any or not shape
            shape = shape_of(part) if isinstance(part, (ast.JoinedStr, ast.BinOp, ast.Call)) else None
            if is_built_name(shape):
                self.shapes[info.name, shape.replace(HOLE, "*")].add("{}:{}".format(info.file, part.lineno))
        if asks_any:   # getattr(self, request.method.lower()) with http_method_names = ["get", ...]
            names.update(text for text in texts if text.isidentifier())
        bases = [self.model.class_of_definition(base) if base is not None else None for base in info.bases]
        self.classes[info.name] = ([base.name if base is not None else "unknown.base" for base in bases if base is None or base.name != "builtins.object"],
                                   {name for name in names if not (name.startswith("__") and name.endswith("__"))})


def read_folder(root, wanted):
    """{library: LibraryReader} of the libraries that are installed in the folder, {library: version}."""
    versions, files = {}, {}
    if os.path.isfile(os.path.join(root, "abc.py")):   # the folder of the standard library
        versions["python"] = "{}.{}".format(*sys.version_info)
    for entry in os.listdir(root):
        found = re.fullmatch(r"(.+)-(\d[^-]*)\.dist-info", entry)
        if found and re.sub(r"[-_.]+", "-", found[1]).lower() in wanted:
            versions[re.sub(r"[-_.]+", "-", found[1]).lower()] = found[2]
    for name in versions:
        files[name] = list(package_files(root, LIBRARIES[name]))
    model = ProjectModel(root, files=sorted(file for paths in files.values() for file in paths if file.endswith(".py")))
    return {name: LibraryReader(model, paths).run() for name, paths in files.items()}, versions


def joined(readers):
    """One table of the readers of several versions of a library."""
    classes, second, shapes, read, asked, fixtures = {}, collections.defaultdict(set), collections.defaultdict(set), set(), set(), set()
    for reader in readers:
        for name, (bases, names) in reader.classes.items():
            kept = classes.setdefault(name, ([], set()))
            if "unknown.base" in kept[0] and "unknown.base" not in bases:   # a version whose bases are all known says more
                kept[0].clear()
            kept[0].extend(base for base in bases if base not in kept[0] and (base != "unknown.base" or not kept[0] or "unknown.base" in kept[0]))
            kept[1].update(names)
        for name, places in reader.second.items():
            second[name] |= places
        for key, places in reader.shapes.items():
            shapes[key] |= places
        read |= reader.read
        asked |= reader.asked
        fixtures |= reader.fixtures
    return classes, second, shapes, read, asked, fixtures


def second_lines(classes, second):
    """The second names that framework_calls.defined_name() would not find by itself."""
    table = framework_calls.Library()
    table.lines_of = dict.fromkeys(classes)
    found = {}
    for name, places in second.items():
        for place in places if name in classes else ():
            if place != name and table.defined_name(place) != name:
                found[place] = name
    return found


def line_names(classes, full, seen=()):
    """The names of all classes above a class."""
    found = set()
    for base in classes.get(full, ((), ()))[0]:
        if base in classes and base not in seen:
            found |= classes[base][1] | line_names(classes, base, (*seen, full))
    return found


def library_lines(name, versions, joined_parts):
    classes, second, shapes, read, asked, fixtures = joined_parts
    for full, (names, _page) in DOCUMENTED.items():
        if full in classes:
            classes[full][1].update(names.split())
    yield "[{} {}|{}]".format(name, " ".join(sorted(versions)), LIBRARIES[name])
    module = None
    for full, (bases, names) in sorted(classes.items(), key=lambda item: item[0].rpartition(".")[::2]):
        place, _dot, short = full.rpartition(".")
        if place != module:
            module = place
            yield ":" + module
        short_bases = [base[len(place) + 1:] if base.rpartition(".")[0] == place else base for base in bases]
        yield "{}|{}|{}".format(short, ",".join(short_bases), " ".join(sorted(names - line_names(classes, full))))
    for place, full in sorted(second_lines(classes, second).items()):
        yield "={}|{}".format(place, full)
    for (owner, shape), condition in sorted(BUILT.items()):
        if (owner, shape) in shapes:
            yield "*{}|{}|{}".format(owner, shape, condition)
    for (owner, shape), (condition, source) in sorted(MADE_FOR_OTHERS.items()):
        if owner in classes and (not source or (source, shape) in shapes):
            yield "*{}|{}|{}".format(owner, shape, condition)
    for _page, text, decorators in REGISTERING:
        for decorator in decorators.split():
            if decorator.split(".")[0] in LIBRARIES[name].split():
                yield "@{}|{}".format(decorator, text)
    if name in BY_PATH:
        yield "!by_path|" + BY_PATH[name][0]
    if name in BY_SHAPE:
        yield "!by_shape|" + BY_SHAPE[name]
    if fixtures:
        yield "!fixtures|" + " ".join(sorted(fixtures))
    if name == "python":   # what the standard library reads on objects of others says nothing about a class of a project
        return
    yield "?" + " ".join(sorted(item for item in asked if item.isidentifier() and not item.startswith("__")))
    if name not in ("django", "djangorestframework"):   # what the others read on objects of their own says nothing about a class of a project
        return
    yield "~" + " ".join(sorted(item for item in read - asked if not item.startswith("__")))


def tell_missing(readers):
    """Names written by hand that the installed libraries do not have."""
    for name, found in readers.items():
        classes, functions = set().union(*(set(reader.classes) for reader in found)), set().union(*(reader.functions for reader in found))
        tops = LIBRARIES[name].split()
        for owner in [*DOCUMENTED, *(owner for owner, _shape in [*BUILT, *MADE_FOR_OTHERS])]:
            if owner.split(".")[0] in tops and owner not in classes:
                print("no such class:", owner)
        for _page, _text, decorators in REGISTERING:
            for decorator in decorators.split():
                if decorator.split(".")[0] in tops and "*" not in decorator:
                    owner, _dot, member = decorator.rpartition(".")
                    if decorator not in functions and not any(owner == full and member in reader.classes[full][1] for reader in found for full in reader.classes) \
                            and not any(reader.model.lookup(decorator) is not None for reader in found):
                        print("no such decorator:", decorator)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--packages", action="append", required=True, help="a site-packages folder")
    parser.add_argument("--out", default=framework_calls.DATA)
    parser.add_argument("--shapes", action="store_true", help="only print the names the libraries put together")
    options = parser.parse_args()
    readers, versions = collections.defaultdict(list), collections.defaultdict(set)
    for root in [os.path.dirname(os.__file__), *options.packages]:
        found, kept = read_folder(os.path.abspath(root), set(LIBRARIES))
        for name, reader in found.items():
            readers[name].append(reader)
            versions[name].add(kept[name])
    tell_missing(readers)
    lines = ["Generated by ci/rc_framework_calls_gen.py, do not edit. Format: framework_calls.py."]
    for name in sorted(readers):
        parts = joined(readers[name])
        if options.shapes:
            for (owner, shape), places in sorted(parts[2].items()):
                print(name, owner, shape, BUILT.get((owner, shape), ""), sorted(places)[:2])
        lines.extend(library_lines(name, versions[name], parts))
    for name, (packages, text) in sorted(UNSEEN.items()):
        lines.extend(["[{} documentation|{}]".format(name, packages), *text.split("\n")])
        lines.extend("*{}|{}|{}".format(owner, shape, condition) for (owner, shape), (condition, _source) in sorted(MADE_FOR_OTHERS.items())
                     if owner.split(".")[0] in packages.split())
    if not options.shapes:
        with open(options.out, "w", encoding="utf-8", newline="\n") as handle:
            handle.write("\n".join(lines) + "\n")
        print("{}: {} lines, {} bytes".format(options.out, len(lines), os.path.getsize(options.out)))


if __name__ == "__main__":
    main()
