"""Makes src/raccode/data/model_library.txt: classes, second names and result types of the standard
library and of public libraries for the project model (model/api.py). A person runs it when the libraries get new versions.

    python ci/rc_model_library_gen.py --typeshed <mypy>/typeshed/stdlib --package <site-packages>/django ... --out <file>

Reads sources with ast only. From typeshed: classes, members and result types. From a package: classes with bases and members,
result types where the source is annotated."""
import argparse
import ast
import os
import shutil
import sys
import tempfile

sys.dont_write_bytecode = True
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "ci"))
import package_source  # noqa: E402

package_source.use_package_source(REPO)   # the model of this clone, not the installed one
from raccode.model import library  # noqa: E402
from raccode.model.api import ProjectModel  # noqa: E402
from raccode.model.base import FUNCTION_NODES, block_statements, dotted_text  # noqa: E402

STDLIB = set(
    "abc argparse array ast asyncio base64 binascii bisect builtins bz2 calendar codecs collections concurrent configparser contextlib "
    "contextvars copy csv dataclasses datetime decimal difflib email enum errno fnmatch fractions ftplib functools getpass gettext glob "
    "graphlib gzip hashlib heapq hmac html http imaplib importlib inspect io ipaddress itertools json locale logging lzma math "
    "mimetypes multiprocessing numbers operator os pathlib pickle platform poplib pprint queue random re sched secrets select "
    "selectors shelve shlex shutil signal smtplib socket socketserver sqlite3 ssl stat statistics string struct subprocess sys sysconfig "
    "tarfile telnetlib tempfile textwrap threading time timeit tokenize tomllib traceback tracemalloc types typing unicodedata unittest "
    "urllib uuid warnings weakref webbrowser wsgiref xml xmlrpc zipfile zlib zoneinfo _collections_abc _socket _io _csv _thread "
    "_random _struct _pickle _json _queue _ssl _hashlib _decimal _contextvars _asyncio _typeshed _operator posixpath genericpath "
    "_heapq _bisect _warnings _weakref _weakrefset _ctypes _sitebuiltins _ast".split())
SKIPPED_PARTS = {"tests", "test_utils", "conftest", "testing", "migrations", "locale", "backends", "management", "bin", "dialects",
                 "transport", "contrib_tests", "v1", "deprecated", "_internal", "mypy", "plugin", "gis", "postgres_tests", "connectors",
                 "events", "concurrency", "worker", "cyextension"}
TARGET_VERSION = (3, 12)


def version_test(test):
    """True or False of `sys.version_info >= (3, 9)` and `sys.platform == "linux"`, None for another test."""
    if isinstance(test, ast.BoolOp):
        parts = [version_test(value) for value in test.values]
        if None in parts:
            return None
        return all(parts) if isinstance(test.op, ast.And) else any(parts)
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        inner = version_test(test.operand)
        return None if inner is None else not inner
    if not isinstance(test, ast.Compare) or len(test.ops) != 1:
        return None
    left, right, operator = dotted_text(test.left), test.comparators[0], type(test.ops[0]).__name__
    if left == "sys.version_info" and isinstance(right, ast.Tuple):
        value = tuple(item.value for item in right.elts)
        have = TARGET_VERSION[:len(value)]
        return {"GtE": have >= value, "Lt": have < value, "Gt": have > value, "LtE": have <= value}.get(operator)
    if left == "sys.platform" and isinstance(right, ast.Constant):
        return ("linux" == right.value) == (operator == "Eq")
    return None


class Flatten(ast.NodeTransformer):
    """Keeps the branch of a version test that holds."""

    def visit_If(self, node):
        self.generic_visit(node)
        known = version_test(node.test)
        if known is None:
            return node
        return (node.body if known else node.orelse) or [ast.Pass()]


def copy_stubs(source, target):
    for folder, _folders, names in os.walk(source):
        relative = os.path.relpath(folder, source)
        top = relative.split(os.sep)[0]
        for name in names:
            if not name.endswith(".pyi") or (top if relative != "." else name[:-4]) not in STDLIB:
                continue
            with open(os.path.join(folder, name), encoding="utf-8") as handle:
                tree = Flatten().visit(ast.parse(handle.read()))
            os.makedirs(os.path.join(target, relative), exist_ok=True)
            with open(os.path.join(target, relative, name[:-1]), "w", encoding="utf-8") as handle:
                handle.write(ast.unparse(ast.fix_missing_locations(tree)))


class Writer:
    def __init__(self, model, is_stub):
        self.model, self.is_stub = model, is_stub
        self.classes, self.returns, self.aliases = {}, {}, {}
        self.public, self.open_aliases = {}, set()

    def read_public_names(self):
        """A class a package shows in its __init__.py is known under that shorter name."""
        shown = {}
        for file in self.model.files:
            summary = self.model.project.summary(file)
            module = self.model.module_of(file)
            # a module right below the top package is imported as a whole and its imported names are used through it
            is_front = file.endswith("__init__.py") or module.count(".") == 1 and not self.is_stub
            if not is_front and not summary["s"]:
                continue
            names = set(summary["n"])
            for star, level in summary["s"]:
                target, _folder = (self.model.modules.relative(star, level, file) if level else self.model.modules.find(star, file))
                if target:
                    exported = self.model.project.summary(target)["a"]
                    names.update(exported if exported is not None else
                                 [name for name in self.model.project.summary(target)["n"] if not name.startswith("_")])
            for name in names:
                definition = self.model.global_name(file, name)
                if definition is None or not definition.file or definition.kind not in ("class", "function"):
                    continue
                own = "{}.{}".format(module, name)
                if own != definition.name:
                    shown.setdefault(definition.name, set()).add(own)
        for real, names in shown.items():
            package = real.rsplit(".", 2)[0]
            around = [name for name in names if real.startswith(name.rsplit(".", 1)[0] + ".")]
            private = any(part.startswith("_") for part in real.split("."))
            choice = min(around, key=lambda name: (name.count("."), name)) if around else (
                min(names, key=lambda name: (name.count("."), name)) if private and package is not None else real)
            choice = library.canonical(choice)
            self.public[real] = choice
            others = {real} | names
            others.discard(choice)
            if others:
                self.aliases.setdefault(choice, set()).update(others)

    def name(self, dotted):
        parts, tail = dotted, ""
        while parts:
            if parts in self.public:
                return self.public[parts] + tail
            parts, _dot, last = parts.rpartition(".")
            tail = "." + last + tail
        return library.canonical(dotted)

    # ---- texts of types ----
    def text(self, node, file, variables):
        """Text of an annotation; None when it is not one plain type."""
        if node is None:
            return None
        if isinstance(node, ast.Constant):
            if node.value is None:
                return "None"
            if isinstance(node.value, str):
                try:
                    return self.text(ast.parse(node.value, mode="eval").body, file, variables)
                except SyntaxError:
                    return None
            return None
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            return self.union([node.left, node.right], file, variables)
        if isinstance(node, ast.Subscript):
            base = dotted_text(node.value)
            definition = self.model.resolve(base, file) if base else None
            name = self.name(definition.name) if definition is not None else None
            arguments = list(node.slice.elts) if isinstance(node.slice, ast.Tuple) else [node.slice]
            if base and base.rsplit(".", 1)[-1] in ("Literal",):
                kinds = {type(item.value).__name__ for item in arguments if isinstance(item, ast.Constant)}
                return kinds.pop() if len(kinds) == 1 and len(arguments) else None
            if name in ("typing.Optional",):
                inner = self.text(arguments[0], file, variables)
                return inner + "?" if inner and not inner.endswith("?") else inner
            if name in ("typing.Union",):
                return self.union(arguments, file, variables)
            if name in ("typing.Annotated", "typing.ClassVar", "typing.Final"):
                return self.text(arguments[0], file, variables)
            if name in ("typing.TypeGuard", "typing.TypeIs"):
                return "bool"
            if name is None or definition.kind not in ("class", "unknown") or name in ("builtins.type", "collections.abc.Callable"):
                return None
            if name == "builtins.tuple" and len(arguments) == 2 and isinstance(arguments[1], ast.Constant):
                arguments = arguments[:1]
                inner = [self.text(arguments[0], file, variables)]
                return "tuple[{},...]".format(inner[0] or "?")
            inner = [self.text(item, file, variables) or "?" for item in arguments]
            return "{}[{}]".format(short(name), ",".join(inner))
        dotted = dotted_text(node)
        if dotted is None:
            return None
        if dotted in variables:
            return variables[dotted]
        if dotted.rsplit(".", 1)[-1] == "Self":
            return "@"
        definition = self.model.resolve(dotted, file)
        if definition is None:
            return None
        if definition.kind == "constant" and definition.file:   # StrPath: TypeAlias = str | PathLike[str]
            value = getattr(definition.node, "value", None)
            if isinstance(value, ast.Call) or value is None:
                return None
            if definition.key in self.open_aliases:   # Json = dict[str, "Json"] | str
                return None
            self.open_aliases.add(definition.key)
            try:
                return self.text(value, definition.file, {})
            finally:
                self.open_aliases.discard(definition.key)
        name = self.name(definition.name)
        if name in ("typing.Any", "typing.NoReturn", "typing.Never", "builtins.object", "typing.AnyStr"):
            return None
        return short(name) if definition.kind == "class" else None

    def union(self, nodes, file, variables):
        flat = []
        for node in nodes:
            while isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
                flat.append(node.right)
                node = node.left
            flat.append(node)
        optional = any(isinstance(node, ast.Constant) and node.value is None for node in flat)
        texts = {self.text(node, file, variables) for node in flat
                 if not (isinstance(node, ast.Constant) and node.value is None) and dotted_text(node) != "MaybeNone"}
        maybe_any = any(dotted_text(node) in ("MaybeNone", "Any") for node in flat)
        if len(texts) != 1 or None in texts or maybe_any and not optional and not texts:
            return None
        text = texts.pop()
        return text + "?" if (optional or maybe_any) and not text.endswith("?") else text

    # ---- reading ----
    def read(self):
        for file in self.model.files:
            if self.skipped(file):
                continue
            tree = self.model.tree(file)
            if tree is None:
                continue
            module = self.model.module_of(file)
            self.read_block(tree.body, file, module, None)
            self.model.forget(file)

    @staticmethod
    def skipped(file):
        parts = file[:-3].split("/")
        return any(part in SKIPPED_PARTS or part.startswith("test_") for part in parts)

    def read_block(self, body, file, prefix, cls):
        functions = {}
        variables = self.class_variables(cls, file) if cls is not None else {}
        for statement in block_statements(body):
            if isinstance(statement, FUNCTION_NODES):
                functions.setdefault(statement.name, []).append(statement)
            elif isinstance(statement, ast.ClassDef):
                info = self.model.class_info(statement, file)
                if info is not None:
                    self.read_class(info, file)
            elif isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name):
                if cls is not None or self.is_stub:
                    text = self.text(statement.annotation, file, variables)
                    if text:
                        self.returns[self.name("{}.{}".format(prefix, statement.target.id))] = text
        for name, nodes in functions.items():
            private = name.startswith("_") and name not in ("__enter__", "__aenter__", "__iter__", "__next__", "__getitem__",
                                                            "__call__", "__aiter__", "__anext__", "__sub__", "__add__")
            if private or any((dotted_text(item) or "").endswith((".setter", ".deleter")) for item in nodes[0].decorator_list):
                continue
            texts = set()
            for node in nodes:
                if any((dotted_text(item) or "").endswith((".setter", ".deleter")) for item in node.decorator_list):
                    continue
                own = dict(variables)
                first = node.args.args[0] if node.args.args else None
                if cls is not None and first is not None and first.annotation is not None and isinstance(first.annotation, ast.Name):
                    own[first.annotation.id] = "@"
                texts.add(self.text(node.returns, file, own))
            if len(texts) != 1 or None in texts:
                continue
            decorators = {(dotted_text(item.func if isinstance(item, ast.Call) else item) or "").rsplit(".", 1)[-1]
                          for item in nodes[0].decorator_list}
            text = texts.pop()
            if "contextmanager" in decorators or "asynccontextmanager" in decorators:
                continue
            if decorators & {"property", "cached_property", "hybrid_property", "util.memoized_property", "memoized_property"}:
                pass
            elif isinstance(nodes[0], ast.AsyncFunctionDef):
                text = "await " + text
            else:
                text = "()" + text
            self.returns[self.name("{}.{}".format(prefix, name))] = text

    def is_type_variable(self, name, file):
        """class str(Sequence[str]) names a class there, class list(MutableSequence[_T]) a type variable."""
        definition = self.model.resolve(name, file)
        return definition is None or definition.kind != "class"

    def class_variables(self, info, file):
        """{type variable: $index} of class C(Generic[K, V]) or class C(Base[K, V])."""
        found = {}
        for base in info.node.bases:
            if isinstance(base, ast.Subscript):
                arguments = base.slice.elts if isinstance(base.slice, ast.Tuple) else [base.slice]
                names = [item.id for item in arguments if isinstance(item, ast.Name) and self.is_type_variable(item.id, file)]
                generic = (dotted_text(base.value) or "").rsplit(".", 1)[-1] in ("Generic", "Protocol")
                if generic or not found:
                    found = {name: "${}".format(index) for index, name in enumerate(dict.fromkeys(names))}
                if generic:
                    break
        return found

    def read_class(self, info, file):
        name = self.name(info.name)
        bases = []
        for base in info.bases:
            if base is None:
                bases.append("?")
            else:
                bases.append(self.name(base.name))
        members = [member for member in dict.fromkeys(self.model.project.summary(file)["c"].get(info.qualname, [0, [], None, [], []])[4])
                   if not member.startswith("_") or member in ("__call__", "__enter__", "__iter__", "__getitem__", "__get__", "__new__")]
        members += [attribute for attribute, entry in info.own_attributes.items()
                    if entry.in_init and not attribute.startswith("_") and attribute not in members]
        # class TestCase(django.test.TestCase) under a second name of the same class
        self.classes[name] = ([base for base in bases if base != name], members)
        self.read_block(info.node.body, file, info.name, info)


KEPT_PRIVATE = ("os._Environ", "tempfile._TemporaryFileWrapper", "contextlib._", "argparse._", "hashlib._Hash", "csv._",
                "concurrent.futures._base", "unittest.mock._", "unittest.case._", "asyncio.", "builtins.")
DROPPED = ("_typeshed", "sqlalchemy.util.", "sqlalchemy.testing", "sqlalchemy.sql.compiler", "sqlalchemy.sql.coercions",
           "sqlalchemy.sql.traversals", "sqlalchemy.sql.visitors", "sqlalchemy.sql.cache_key", "sqlalchemy.sql.annotation",
           "sqlalchemy.sql.roles", "sqlalchemy.sql.lambdas", "sqlalchemy.sql.crud", "sqlalchemy.sql.naming", "sqlalchemy.orm.clsregistry",
           "sqlalchemy.orm.strategies", "sqlalchemy.orm.path_registry", "sqlalchemy.orm.persistence", "sqlalchemy.orm.instrumentation",
           "sqlalchemy.orm.state", "sqlalchemy.orm.loading", "sqlalchemy.orm.unitofwork", "sqlalchemy.orm.context", "sqlalchemy.pool.impl",
           "sqlalchemy.engine.cursor", "sqlalchemy.engine.interfaces", "sqlalchemy.engine.reflection", "sqlalchemy.engine.default",
           "sqlalchemy.log", "sqlalchemy.event", "sqlalchemy.exc.", "pydantic.json_schema", "pydantic.mypy", "ast.", "multiprocessing.",
           "importlib.", "wsgiref.", "xmlrpc.", "xml.dom", "xml.sax", "xml.parsers", "tokenize.", "inspect.", "sched.", "django.db.models.sql",
           "django.db.migrations", "django.db.models.expressions.Sql", "django.template.base", "django.template.defaulttags",
           "django.contrib.admindocs", "django.contrib.flatpages", "django.contrib.redirects", "django.contrib.sitemaps",
           "django.utils.autoreload", "django.core.cache.backends", "celery.app.log", "celery.app.trace", "celery.app.control",
           "celery.utils", "celery.platforms", "celery.beat", "celery.canvas._", "celery.result.", "celery.schedules.",
           # servers, protocol clients and tools whose objects say nothing about a defect of a project
           "celery.apps", "celery.fixups", "celery.bootsteps", "celery.loaders", "celery.security", "celery.contrib.",
           "fastapi.openapi", "fastapi.dependencies", "sqlalchemy.Dialect", "sqlalchemy.ExecutionContext", "sqlalchemy.orm.ClassManager",
           "sqlalchemy.orm.InstanceState", "sqlalchemy.orm.interfaces", "sqlalchemy.sql.util", "sqlalchemy.sql.ddl", "sqlalchemy.sql.type_api",
           "sqlalchemy.sql.base", "sqlalchemy.ext.mypy", "sqlalchemy.ext.instrumentation", "django.core.handlers", "django.core.checks",
           "django.core.serializers", "django.core.management.commands", "django.templatetags", "django.test.runner", "django.utils.feedgenerator",
           "django.contrib.postgres.operations", "django.contrib.postgres.signals", "django.contrib.admin.templatetags", "django.contrib.gis",
           "imaplib.", "socketserver.", "codecs.", "telnetlib.", "tracemalloc.", "webbrowser.", "errno.", "ssl.", "ftplib.", "poplib.",
           "gettext.", "difflib.", "selectors.", "select.", "mimetypes.", "graphlib.", "sysconfig.", "shelve.", "timeit.")


def wanted(name):
    """Names a project uses: public ones, without the inner parts of the libraries that would only make the table big."""
    if name.startswith(("sqlalchemy.exc.", "sqlalchemy.event.listen", "ast.NodeVisitor", "ast.NodeTransformer", "inspect.signature",
                        "celery.schedules.crontab", "celery.result.AsyncResult")):
        return True
    if name.startswith(DROPPED):
        return False
    private = any(part.startswith("_") and not part.startswith("__") for part in name.split("."))
    return not private or name.startswith(KEPT_PRIVATE)


def short(name):
    return name[len("builtins."):] if name.startswith("builtins.") else name


def packed(name, text):
    return "{}={}".format(name, text.replace("await ", "~")) if text else name


def class_lines(classes, returns):
    lines = []
    for name in sorted(classes):
        bases, members = classes[name]
        prefix = name + "."
        typed = [key[len(prefix):] for key in returns if key.startswith(prefix) and "." not in key[len(prefix):]]
        items = [packed(member, returns.get(prefix + member)) for member in dict.fromkeys(list(members) + typed)]
        lines.append("{}|{}|{}".format(name, ",".join(base for base in bases if base != "builtins.object"), " ".join(items)))
    return lines


def function_lines(classes, returns):
    """Functions and constants of modules: the results of methods stand with their class."""
    modules = {}
    for name, text in sorted(returns.items()):
        owner, _dot, last = name.rpartition(".")
        if owner not in classes:
            modules.setdefault(owner, []).append(packed(last, text))
    return ["{}|{}".format(module, " ".join(items)) for module, items in modules.items()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--typeshed", required=True)
    parser.add_argument("--package", action="append", default=[], help="folder of a package inside its site-packages")
    parser.add_argument("--out", default=library.DATA)
    options = parser.parse_args()
    for _pass in range(2):   # the second one reads a library with what the first learned about the others
        for item in vars(library).values():
            if hasattr(item, "cache_clear"):
                item.cache_clear()
        write_table(options)
    return 0


def write_table(options):
    classes, returns, aliases = {}, {}, {}
    folder = tempfile.mkdtemp(prefix="rc-model-stubs-")
    try:
        copy_stubs(options.typeshed, folder)
        models = [(ProjectModel(folder, cache_dir=False), True)]
        for package in options.package:
            root = os.path.dirname(os.path.abspath(package))
            files = [os.path.relpath(os.path.join(place, name), root).replace(os.sep, "/")
                     for place, _folders, names in os.walk(package) for name in names if name.endswith(".py")]
            models.append((ProjectModel(root, files=files, cache_dir=False), False))
        for model, is_stub in models:
            if is_stub:
                model.modules.in_stdlib = lambda parts: False
            writer = Writer(model, is_stub)
            writer.read_public_names()
            writer.read()
            for table, part in ((classes, writer.classes), (returns, writer.returns)):
                for name, value in part.items():
                    table.setdefault(name, value)
            for name, others in writer.aliases.items():   # a library may export what it took from the standard one, not the reverse
                own = name.partition(".")[0]
                aliases.setdefault(name, set()).update(other for other in others if is_stub or other.partition(".")[0] == own)
    finally:
        shutil.rmtree(folder)
    kept = {name for name in classes if wanted(name)}
    pending = list(kept)
    while pending:   # without a base the members of a class are not known
        bases = [base for base in classes[pending.pop()][0] if base in classes and base not in kept]
        kept.update(bases)
        pending += bases
    classes = {name: value for name, value in classes.items() if name in kept}
    returns = {name: value for name, value in returns.items() if wanted(name) or name.rpartition(".")[0] in kept}
    known = set(classes)
    second = {name: sorted(other for other in others if wanted(other)) for name, others in aliases.items() if name in known or name in returns}
    lines = ["Generated by ci/rc_model_library_gen.py, do not edit. Format: model/library.py.", "[classes]"]
    lines += class_lines(classes, returns)
    lines += ["[names]"] + ["{}|{}".format(name, " ".join(others)) for name, others in sorted(second.items()) if others]
    lines += ["[functions]"] + function_lines(classes, returns)
    with open(options.out, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(lines) + "\n")
    print("{}: {} classes, {} second names, {} result types, {} KB".format(
        options.out, len(classes), sum(map(len, second.values())), len(returns), os.path.getsize(options.out) // 1024))


if __name__ == "__main__":
    sys.exit(main())
