"""Where a program reads environment variables and what an unset one does there.

    reads_of(path, text)  -> [VariableRead]
Python: os.environ, os.getenv, django-environ, environs, decouple, pydantic settings. JavaScript and TypeScript: process.env,
import.meta.env. Only names and lines are kept, never a value."""
import collections
import re

from raccode.clones.script import parse_script
from raccode.syntax import ast, parse_python

# how: stops (an exception), breaks (the text "undefined", an exception a step later), quiet (None goes on), default, checked
VariableRead = collections.namedtuple("VariableRead", "name line how")
STOPS, BREAKS, QUIET, DEFAULT, CHECKED = "stops", "breaks", "quiet", "default", "checked"
READ_WORDS = r"environ|getenv|process\.env|import\.meta\.env|decouple|BaseSettings"
SCRIPT_ENDING = re.compile(r"\.(?:[cm]?[jt]s|[jt]sx)\Z")
NAME = re.compile(r"[A-Za-z]\w{2,}\Z")
ENV_METHODS = {"str", "int", "bool", "float", "url", "db", "db_url", "dj_db_url", "cache", "cache_url", "email_url", "search_url", "list", "json", "path",
               "bytes", "tuple", "dict", "decimal", "log_level", "date", "datetime", "timedelta", "uuid", "enum", "unicode"}
MISSING_ERRORS = {"KeyError", "LookupError", "Exception", "BaseException", "ImproperlyConfigured", "UndefinedValueError", "EnvError"}
SCRIPT_READ = re.compile(rb"\b(?:process|import\s*\.\s*meta)\s*\.\s*env\b")
MOST_SCRIPT_BYTES = 1_500_000
DEVELOPER_TEST = re.compile(r"(?i)(?:\b|_)(?:local|dev|debug|development|testing)(?:\b|_)")   # if LOCAL_DEV: only a developer comes here


def reads_of(path, text):
    if not text or not re.search(READ_WORDS, text):
        return []
    if path.endswith(".py"):
        return PythonReads(text).found
    return script_reads(path, text.encode("utf-8")) if SCRIPT_ENDING.search(path) else []


class PythonReads:
    def __init__(self, text):
        self.found = []
        tree = parse_python(text)
        if tree is None:
            return
        self.parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
        self.environ, self.getenv, self.readers = {"os.environ"}, {"os.getenv", "os.environ.get"}, {}
        self.settings = {"BaseSettings"}
        self.schemes = set()   # names an Env() has a default for
        for node in ast.walk(tree):
            self._learn(node)
        raw = [read for node in ast.walk(tree) for read in self._reads_at(node)]
        checked = {name for name, _node, how in raw if how in (DEFAULT, CHECKED)}
        for name, node, how in raw:
            if NAME.match(name):
                self.found.append(VariableRead(name, node.lineno, CHECKED if how == QUIET and name in checked else how))

    def _learn(self, node):
        if isinstance(node, ast.Import):
            for item in node.names:
                if item.name == "os" and item.asname:
                    self.environ.add(item.asname + ".environ")
                    self.getenv.update((item.asname + ".getenv", item.asname + ".environ.get"))
        elif isinstance(node, ast.ImportFrom):
            for item in node.names:
                own = item.asname or item.name
                if item.name == "BaseSettings":
                    self.settings.add(own)
                if node.module == "os" and item.name == "environ":
                    self.environ.add(own)
                    self.getenv.add(own + ".get")
                elif node.module == "os" and item.name == "getenv":
                    self.getenv.add(own)
                elif node.module == "decouple" and item.name == "config":
                    self.readers[own] = {""}
        elif isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(node.value, ast.Call):
            made = ast.unparse(node.value.func)
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if made.split(".")[-1] in ("Env", "FileAwareEnv") or made in ("decouple.Config", "Config", "AutoConfig", "decouple.AutoConfig") and "onfig" in ast.unparse(targets[0]):
                self.readers.update((target.id, ENV_METHODS | {""}) for target in targets if isinstance(target, ast.Name))
                self.schemes.update(keyword.arg for keyword in node.value.keywords
                                    if keyword.arg and isinstance(keyword.value, ast.Tuple) and len(keyword.value.elts) > 1)

    def _reads_at(self, node):
        if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load) and text_value(node.slice) and ast.unparse(node.value) in self.environ:
            yield text_value(node.slice), node, self._guard(node, text_value(node.slice)) or STOPS
        elif isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], (ast.In, ast.NotIn)) \
                and text_value(node.left) and ast.unparse(node.comparators[0]) in self.environ:
            yield text_value(node.left), node, CHECKED
        elif isinstance(node, ast.Call) and isinstance(node.func, (ast.Name, ast.Attribute)):
            yield from self._read_by_call(node)
        elif isinstance(node, ast.ClassDef):
            yield from self._settings_class(node)

    def _read_by_call(self, node):
        called = ast.unparse(node.func)
        name = text_value(node.args[0]) if node.args else None
        if name is None:
            return
        if called in self.getenv:
            has_default = len(node.args) > 1 or any(keyword.arg in ("default", None) for keyword in node.keywords)
            yield name, node, DEFAULT if has_default else self._guard(node, name) or self._use_of_none(node)
            return
        owner, _dot, method = called.partition(".")
        if owner in self.readers and method in self.readers[owner]:
            given = {keyword.arg for keyword in node.keywords}
            positional = 2 if "" in self.readers[owner] and len(self.readers[owner]) == 1 else 1   # decouple: config(name, default)
            has_default = bool({"default", None} & given) or name in self.schemes or len(node.args) > positional and method != "" or len(node.args) > 1 and positional == 2
            yield name, node, DEFAULT if has_default else self._guard(node, name) or STOPS

    def _guard(self, node, name):
        """The place knows that the variable may be missing: try/except, or a condition around it that speaks of the name."""
        inner = node
        while inner in self.parents:
            outer = self.parents[inner]
            if isinstance(outer, ast.Try) and inner in outer.body and any(self._catches(handler) for handler in outer.handlers):
                return CHECKED
            if isinstance(outer, (ast.If, ast.IfExp, ast.While)) and any(text_value(part) == name for part in ast.walk(outer.test)):
                return CHECKED
            if isinstance(outer, (ast.If, ast.IfExp)) and inner is not outer.test and (is_start_by_hand(outer.test) or DEVELOPER_TEST.search(ast.unparse(outer.test))):
                return CHECKED   # a trial run of one module: who starts it reads these lines
            if isinstance(outer, ast.With) and "suppress" in ast.unparse(outer.items[0]):
                return CHECKED
            inner = outer
        return None

    @staticmethod
    def _catches(handler):
        if handler.type is None:
            return True
        return any(ast.unparse(one).split(".")[-1] in MISSING_ERRORS for one in (handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]))

    def _use_of_none(self, node):
        """What becomes of the None of getenv(name)."""
        outer = self.parents.get(node)
        if isinstance(outer, ast.Attribute) or isinstance(outer, ast.Subscript) and outer.value is node or isinstance(outer, ast.FormattedValue):
            return BREAKS
        if isinstance(outer, ast.BinOp) or isinstance(outer, ast.Call) and node in outer.args and ast.unparse(outer.func) in ("int", "float", "json.loads", "Path"):
            return BREAKS
        if isinstance(outer, (ast.BoolOp, ast.Compare, ast.UnaryOp, ast.If, ast.IfExp, ast.While, ast.Assert)) \
                or isinstance(outer, ast.Call) and ast.unparse(outer.func) == "bool":
            return CHECKED
        if isinstance(outer, (ast.Assign, ast.AnnAssign, ast.NamedExpr)):
            targets = outer.targets if isinstance(outer, ast.Assign) else [outer.target]
            if any(self._is_tested(ast.unparse(target)) for target in targets if isinstance(target, (ast.Name, ast.Attribute))) or isinstance(outer, ast.NamedExpr):
                return CHECKED
            if isinstance(outer, ast.AnnAssign) and "None" in ast.unparse(outer.annotation) + ("None" if "Optional" in ast.unparse(outer.annotation) else ""):
                return CHECKED
        return QUIET

    def _is_tested(self, written):
        if not hasattr(self, "tested"):
            self.tested = set()
            for node in self.parents:
                tests = [node.test] if isinstance(node, (ast.If, ast.IfExp, ast.While, ast.Assert)) else node.values if isinstance(node, ast.BoolOp) else \
                    [node.operand] if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not) else [node] if isinstance(node, ast.Compare) else ()
                for test in tests:
                    self.tested.update(ast.unparse(part) for part in ast.walk(test) if isinstance(part, (ast.Name, ast.Attribute)))
        return written in self.tested

    def _settings_class(self, node):
        """Fields of a pydantic settings class without a default: the class cannot be made without them."""
        if not any(ast.unparse(base).split(".")[-1] in self.settings for base in node.bases):
            return
        prefix = ""
        for part in ast.walk(node):
            if isinstance(part, ast.keyword) and part.arg == "env_prefix":
                prefix = text_value(part.value)
            elif isinstance(part, ast.Assign) and ast.unparse(part.targets[0]) == "env_prefix":
                prefix = text_value(part.value)
        if prefix is None:
            return
        for field in node.body:
            if not isinstance(field, ast.AnnAssign) or not isinstance(field.target, ast.Name) or "ClassVar" in ast.unparse(field.annotation):
                continue
            alias = None
            if isinstance(field.value, ast.Call) and ast.unparse(field.value.func).split(".")[-1] == "Field":
                given = {keyword.arg: keyword.value for keyword in field.value.keywords}
                first = field.value.args[0] if field.value.args else None
                if "default_factory" in given or not is_required(given.get("default", first)):
                    continue
                named = next((given[word] for word in ("validation_alias", "alias", "env") if word in given), None)
                alias = text_value(named) if named is not None else None
                if named is not None and alias is None:
                    continue
            elif field.value is not None:
                continue
            yield alias or (prefix + field.target.id).upper(), field, STOPS


def is_start_by_hand(test):
    return isinstance(test, ast.Compare) and isinstance(test.left, ast.Name) and test.left.id == "__name__"


def is_required(default):
    return default is None or isinstance(default, ast.Constant) and default.value is Ellipsis


def text_value(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


# -- JavaScript and TypeScript -----------------------------------------------------------------------------------------

SAME_VALUE = {"parenthesized_expression", "as_expression", "satisfies_expression", "type_assertion"}
CONVERTER = re.compile(r"(?:\A|\.)(?:[Nn]umber|parse\w*|to\w*|as\w*|[Ss]tring|get[A-Z]\w*|is\w*|has\w*|[Bb]oolean|str[Tt]o\w*|string[Tt]o\w*|int\w*|float\w*)\Z")
SENDER = re.compile(r"(?:\A|\.)(?:fetch|axios)\Z|\baxios\.\w+\Z")
FLAG_READER = re.compile(r"(?i)bool|affirm|enabled|truthy|flag|(?:\A|\.)is[A-Z_]\w*\Z")


def script_reads(path, source):
    if len(source) > MOST_SCRIPT_BYTES:
        return []
    root = parse_script(path, source).root_node
    raw = []
    for match in SCRIPT_READ.finditer(source):
        node = root.descendant_for_byte_range(match.start(), match.end())
        while node is not None and node.end_byte - node.start_byte < match.end() - match.start():
            node = node.parent
        if node is not None and node.type == "member_expression" and node.end_byte == match.end():
            raw += reads_through(node, root)
    checked = {name for name, _line, how in raw if how in (DEFAULT, CHECKED)}
    return [VariableRead(name, line, CHECKED if name in checked and how != DEFAULT else how) for name, line, how in raw if NAME.match(name)]


def words(node):
    return node.text.decode("utf-8", "replace")


def reads_through(environment, root):
    """What stands around process.env: .NAME, ["NAME"], const { NAME = "x" } = process.env."""
    outer = environment.parent
    if outer is None:
        return
    line = outer.start_point[0] + 1
    if outer.type == "member_expression" and outer.child_by_field_name("object") == environment:
        yield words(outer.child_by_field_name("property")), line, script_use(outer, root)
    elif outer.type == "subscript_expression" and outer.child_by_field_name("object") == environment:
        index = outer.child_by_field_name("index")
        if index is not None and index.type == "string":
            yield words(index)[1:-1], line, script_use(outer, root)
    elif outer.type == "variable_declarator" and outer.child_by_field_name("value") == environment:
        pattern = outer.child_by_field_name("name")
        for item in pattern.named_children if pattern is not None and pattern.type == "object_pattern" else ():
            if item.type == "shorthand_property_identifier_pattern":
                yield words(item), item.start_point[0] + 1, CHECKED if is_tested_name(words(item), root) else QUIET
            elif item.type == "object_assignment_pattern":
                yield words(item.child_by_field_name("left")), item.start_point[0] + 1, DEFAULT
            elif item.type == "pair_pattern":
                has_default = item.child_by_field_name("value").type == "assignment_pattern"
                yield words(item.child_by_field_name("key")), item.start_point[0] + 1, DEFAULT if has_default else QUIET


def script_use(node, root):
    outer = node.parent
    while outer is not None and outer.type in SAME_VALUE:
        if outer.type == "as_expression" and words(outer).rstrip().endswith(" as string"):
            return BREAKS   # the code says that it is always there
        node, outer = outer, outer.parent
    if outer is None:
        return QUIET
    kind = outer.type
    if kind == "non_null_expression":
        return BREAKS
    if kind == "assignment_expression" and outer.child_by_field_name("left") == node or kind == "unary_expression":
        return CHECKED   # the code sets it, deletes it or asks for it
    if kind == "augmented_assignment_expression":
        return DEFAULT
    if kind == "binary_expression":
        operator = words(outer.child_by_field_name("operator"))
        if operator in ("||", "??"):
            return DEFAULT if outer.child_by_field_name("left") == node else CHECKED
        return BREAKS if operator == "+" else CHECKED
    if kind in ("ternary_expression", "if_statement", "while_statement") and outer.child_by_field_name("condition") == node:
        return CHECKED
    if kind == "member_expression" and outer.child_by_field_name("object") == node:
        return CHECKED if any(kid.type == "optional_chain" for kid in outer.children) else BREAKS
    if kind == "template_substitution":
        return BREAKS
    if kind == "arguments" and outer.parent is not None and outer.parent.type == "call_expression":
        return use_by_call(node, outer, root)
    if kind == "variable_declarator" and outer.child_by_field_name("name").type == "identifier" and is_tested_name(words(outer.child_by_field_name("name")), root):
        return CHECKED
    return QUIET


def use_by_call(node, given, root):
    """Number(process.env.X) || 5, intOf(process.env.X, 5), isEnabled(process.env.X): the call copes with undefined. axios.get(process.env.X) does not."""
    call = given.parent
    called = words(call.child_by_field_name("function"))
    values = [kid for kid in given.named_children if kid.type != "comment"]
    if SENDER.search(called) and values[0].id == node.id:
        return BREAKS
    if FLAG_READER.search(called):
        return CHECKED
    if not CONVERTER.search(called):
        return QUIET
    if len(values) > 1 and values[0].id == node.id and not (called.endswith("parseInt") and len(values) == 2):
        return DEFAULT
    how = script_use(call, root)
    return how if how in (DEFAULT, CHECKED) else QUIET


def is_tested_name(name, root):
    """if (name), !name, name ? a : b, name || b, name === undefined anywhere in the file."""
    word = re.escape(name).encode()
    test = re.compile(rb"(?:!|&&|\|\||\?\?|typeof\s|\bif\s*\(|\bwhile\s*\()\s*" + word + rb"\b(?!\s*[.(])|\b" + word
                      + rb"\s*(?:\)\s*\{|&&|\|\||\?\?|\?\.|\?(?!:)|[!=]==?)|\bBoolean\(\s*" + word + rb"\b|\bassert\w*\(\s*" + word + rb"\b")
    return bool(test.search(root.text))
