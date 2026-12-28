"""One environment variable with two default values in one program: ENV_VARIABLE/two-defaults.

    LIMIT = int(os.getenv("UPLOAD_LIMIT", "10"))      in api/files.py
    limit = int(os.getenv("UPLOAD_LIMIT", "50"))      in core/config.py
While nobody sets the variable, two parts of one process work with two values. A value set for another process, for tests, for development
or for one of several ways the same function can go is no contradiction."""
import collections
import math
import re

from raccode.model.base import all_nodes, dotted_text, last_part
from raccode.model.imports import _loads_of
from raccode.sides.variable_reads import DEVELOPER_TEST, ENV_METHODS
from raccode.syntax import ast

# key: the value as the program understands it ("5" and 5, "true" and True are equal); written: as the code spells it
Default = collections.namedtuple("Default", "name key written file line node")
Pair = collections.namedtuple("Pair", "here there")
READS = re.compile(r"environ|getenv|\benv\b|\bconfig\(")
SETTINGS = re.compile(r"(?:^|/)(?:settings|config|conf|configs|core/config|constants|env)(?:/[^/]+)?\.py\Z|(?:^|/)[^/]*(?:settings|config)[^/]*\.py\Z")
SETTINGS_FOLDER = re.compile(r"(?:^|/)(?:settings|configs?|conf)/[^/]+\.py\Z|(?:^|/)settings[^/]*\.py\Z")   # one of them is loaded, by the name of the environment
COMMAND = re.compile(r"(?:^|/)(?:cli|manage|__main__|commands?)(?:/|\.py\Z)")   # started by hand, a process of its own
NO_VALUE = re.compile(r"|unknown|none|null|n/?a|-|\?|undefined|unset|local|(?:not|no) .*|:memory:|sqlite://(?:/:memory:)?")   # said to people, or nothing is kept on purpose
SHOWN = re.compile(r"(?:^|\.)(?:print|echo|secho|debug|info|warning|warn|error|exception|critical|log|write)\Z")
SECRET_NAME = re.compile(r"(?i)secret|token|passw|pwd|salt|(?:^|_)key|credential|(?:^|_)pin(?:_|\Z)|_ur[li]\Z|dsn")
EFFECTS = (("security", re.compile(r"(?i)secret|token|passw|pwd|salt|(?:^|_)key|auth|cors|origin|samesite|cookie|secure|csrf|debug|environment|(?:^|_)env\Z|admin|role|verify|allow|enforc|expir|ttl")),
           ("money", re.compile(r"(?i)price|cost|fee|balance|budget|credit|currency|commission|discount|(?:^|_)tax|usdt?\b|amount|payment")),
           ("a limit", re.compile(r"(?i)limit|max|min|timeout|size|count|retr|interval|seconds|threshold|quota|workers|concurren|batch|rate|days|hours|top_k|tokens")),
           ("an address", re.compile(r"(?i)ur[li]\Z|host|port\Z|endpoint|path|dir\Z|folder|bucket|domain|email|database|(?:^|_)db|name\Z|queue|topic|region|server|model|provider|mode\Z")))


class TwoDefaults:
    """The pairs of one project: find(name) yields them, the place with the rarer value first."""

    def __init__(self, model, is_aside):
        self.model, self.is_aside = model, is_aside
        self.defaults = collections.defaultdict(list)
        self._importers = None
        self._parents = {}
        for file in model.files:
            if not is_aside(file) and READS.search(model.source(file) or "") and model.tree(file) is not None:
                for default in defaults_of(file, model.tree(file)):
                    self.defaults[default.name].append(default)

    def find(self, name):
        by_key = collections.defaultdict(list)
        for default in self.defaults.get(name, ()):
            if not self._is_only_shown(default):
                by_key[default.key].append(default)
        keys = sorted(by_key, key=lambda key: len(by_key[key]))
        for index, key in enumerate(keys):
            for other in keys[index + 1:]:
                for here in by_key[key]:
                    yield from (Pair(here, there) for there in by_key[other] if not is_same_server(here, there) and self._meet(here, there))

    def _meet(self, one, other):
        """One process comes by both reads, and nothing at the reads says why they differ."""
        ways, others = self._around(one), self._around(other)
        if any(isinstance(node, ast.If) and DEVELOPER_TEST.search(ast.unparse(node.test)) for node in ways + others):
            return False
        if one.file == other.file:
            # two ways of one function, two classes for two services: the reader sees both at once
            return not any(isinstance(node, (ast.If, ast.IfExp, ast.Try, ast.Match)) for node in ways + others) \
                and [node for node in ways if isinstance(node, ast.ClassDef)] == [node for node in others if isinstance(node, ast.ClassDef)]
        if SETTINGS_FOLDER.search(one.file) and SETTINGS_FOLDER.search(other.file):
            return False
        if (COMMAND.search(one.file) is None) != (COMMAND.search(other.file) is None):
            return False
        users, others = self._users(one.file), self._users(other.file)
        return any(not self.is_aside(file) for file in users & others)

    def _around(self, default):
        if default.file not in self._parents:
            self._parents = {default.file: {child: node for node in all_nodes(self.model.tree(default.file)) for child in ast.iter_child_nodes(node)}} | \
                dict(list(self._parents.items())[-3:])
        parents, node, found = self._parents[default.file], default.node, []
        while node in parents:
            inner, node = node, parents[node]
            if not (isinstance(node, (ast.If, ast.IfExp)) and inner is node.test):
                found.append(node)
        return found

    def _is_only_shown(self, default):
        """logger.info("... %s", os.getenv("MODE", "x")): a text for people."""
        for node in self._around(default):
            if isinstance(node, ast.stmt) and not isinstance(node, ast.Expr):
                return False
            if isinstance(node, ast.Call) and SHOWN.search(dotted_text(node.func) or ""):
                return True
        return False

    def _users(self, file):
        """The file and every file that imports it, at any depth."""
        if self._importers is None:
            self._importers, loads = collections.defaultdict(set), _loads_of(self.model)
            for source in self.model.files:
                for target, *_flags in loads.of(source)[0]:
                    self._importers[target].add(source)
                for module in self.model.project.summary(source)["m"]:   # imports inside a function too
                    target = self.model.modules.find(module, source)[0]
                    if target is not None:
                        self._importers[target].add(source)
        found, pending = {file}, [file]
        while pending:
            new = self._importers[pending.pop()] - found
            found |= new
            pending.extend(new)
        return found


def defaults_of(file, tree):
    getters = {"os.getenv", "os.environ.get", "environ.get", "getenv"}
    helpers = {"env", "config"} if any(isinstance(node, ast.ImportFrom) and node.module == "decouple" or isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)
                                       and last_part(dotted_text(node.value.func) or "") in ("Env", "FileAwareEnv", "AutoConfig") for node in all_nodes(tree)) else set()
    either = {id(node.values[0]): node.values[1] for node in all_nodes(tree) if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or) and len(node.values) == 2}
    for node in all_nodes(tree):
        if not isinstance(node, ast.Call) or not node.args or not isinstance(node.args[0], ast.Constant) or not isinstance(node.args[0].value, str):
            continue
        called = dotted_text(node.func) or ""
        owner, _dot, method = called.partition(".")
        if called not in getters and not (owner in helpers and (not method or method in ENV_METHODS)):
            continue
        value = node.args[1] if len(node.args) > 1 else next((item.value for item in node.keywords if item.arg == "default"), None)
        value = constant_of(either.get(id(node)) if value is None or constant_of(value) in (None, ("text", "")) else value)
        if value is not None and not (value[0] == "text" and NO_VALUE.fullmatch(value[1])):
            yield Default(node.args[0].value, value, written_of(node, either), file, node.lineno, node)


def written_of(node, either):
    value = node.args[1] if len(node.args) > 1 else next((item.value for item in node.keywords if item.arg == "default"), None)
    return ast.unparse(either[id(node)] if (value is None or constant_of(value) in (None, ("text", ""))) and id(node) in either else value)


def constant_of(node):
    """("number", 5.0) or ("text", "redis://localhost:6379"); None: not written as one value."""
    if isinstance(node, ast.Call) and len(node.args) == 1 and not node.keywords and dotted_text(node.func) in ("str", "int", "float", "bool"):
        node = node.args[0]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) and isinstance(node.operand, ast.Constant) and isinstance(node.operand.value, (int, float)):
        text = "-" + str(node.operand.value)
    elif isinstance(node, ast.Constant) and isinstance(node.value, (str, int, float)):
        text = str(node.value).strip().lower()
    else:
        return None
    try:
        number = float(text)
        if not text.lstrip("+-").isdigit() or not math.isinf(number):   # a whole number above 1.8e308 stays a text: two of them are not the same
            return "number", number
    except ValueError:
        pass
    if text in ("true", "yes", "on", "false", "no", "off"):
        return "number", float(text in ("true", "yes", "on"))
    text = re.sub(r"127\.0\.0\.1|\[::1\]|0\.0\.0\.0", "localhost", text).rstrip("/")
    return "text", re.sub(r"\A\./", "", text)


def is_same_server(one, other):
    """redis://localhost:6379 and redis://localhost:6379/1: the parts of the program keep apart what they store."""
    first, second = (re.sub(r"/\d+\Z", "", item.key[1]) if item.key[0] == "text" and item.key[1].startswith("redis") else None for item in (one, other))
    return first is not None and first == second


def effect_of(name):
    return next((effect for effect, words in EFFECTS if words.search(name)), None)


def shown_value(default):
    """A default of a secret is not repeated in the report."""
    return "one value" if SECRET_NAME.search(default.name) and default.key[0] == "text" else default.written if len(default.written) <= 60 else default.written[:57] + "..."


def one_place(pair):
    """The module the others should take the value from: the settings of the project, else the one with the more usual value."""
    return next((item for item in pair if SETTINGS.search(item.file)), pair.there)
