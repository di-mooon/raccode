"""A file that could not be read is taken for an empty one, one part of it is changed, and the whole is written back: everything else it held is lost."""
import re

from raccode.core import CHECK, is_silent_rule, is_test_file, sub_rule_of
from raccode.flow import api as flow_module
from raccode.model import base
from raccode.shared import project_model
from raccode.syntax import ast

READ_ERRORS = {"Exception", "BaseException", "OSError", "IOError", "EnvironmentError", "PermissionError", "ValueError", "JSONDecodeError", "TOMLDecodeError", "TomlDecodeError", "YAMLError", "UnicodeDecodeError", "UnicodeError", "DecodeError"}
PARSE_CALL = re.compile(r"^(?:_?(?:json|orjson|ujson|simplejson|json5|yaml|toml|tomllib|tomli|pickle|plistlib))\.(?:safe_|full_)?loads?$")
WORDS_OF_A_READ = (r"\bopen\b|\bread_(?:text|bytes)\b", r"\bexcept\b", r"\bloads?\(")      # a file without one of them has no place
DUMP_CALL = re.compile(r"^(?:_?(?:json|orjson|ujson|simplejson|json5|yaml|toml|tomli_w|pickle|plistlib))\.(?:safe_)?dumps?$")
CHANGED_BY = {"append", "update", "pop", "setdefault", "insert", "extend", "remove", "clear", "popitem"}
KEEPS_THE_OLD = re.compile(r"(?i)backup|\.bak\b|corrupt|broken|quarantine|\brename\(|\breplace\(|\bmove\(|\bcopy\w*\(")
# what the program makes again by itself
MADE_AGAIN = re.compile(r"cache|usage|stat(?:s|e|us|istics)?(?![a-z])|last_|latest|seen|history|metric|index|checkpoint|progress|session|offset|cursor|throttl|receipt|(?<![a-z])(?:pid|lock|tmp|temp|log|logs|queue|kv)(?![a-z])|"
                        r"recent|heartbeat|snapshot|report|result|tracker|manifest|marker|verdict|rating|mapping|approval|output|generated|onboard|artifact|dist|build|uptime|health|sample|observ|measure")
# what a person wrote or set, and no program can make again
WRITTEN_BY_A_PERSON = re.compile(r"conf(?:ig)?(?![a-z])|configuration|setting|preference|(?<![a-z])prefs?(?![a-z])|account|user|member|customer|client|credential|secret|token|password|passwd|vault|(?<![a-z])(?:api_)?keys?(?![a-z])|auth|trust|role|permission|profile|registr|"
                         r"repositor|subscri|favou?rite|bookmark|(?<![a-z])notes?(?![a-z])|contact|project|workspace|alias|override|(?<![a-z])rules?(?![a-z])|schedule|calendar|task|todo|template|label|(?<![a-z])tags?(?![a-z])|server|remote|device|"
                         r"white_?list|black_?list|allow_?list|deny_?list|block_?list|watch_?list|ignore|remind|employee|student|patient|order|invoice|product|booking|channel|keybinding|persona|budget|wallet|portfolio")
STARTS_ANEW = re.compile(r"(?i)corrupt|invalid|unreadable|damaged|malformed|broken|falls? ?back|best[- ]effort|never raises?|tolera|unparse?able|start(?:s|ing)? (?:fresh|anew|over)|treated as|reads as|损坏|解析失败|不可读|无法读取|无法解析|повреж|битый")
TESTED_BROKEN = re.compile(r"(?i)corrupt|malformed|garbage|invalid[ _-]json|not[ _-](?:valid[ _-])?json|broken[ _-](?:json|file|config)|\{(?:not|bad|invalid|broken|oops)")
# a file under the home folder, in a hidden folder (.name/) or a hidden file of settings (.name.json): other programs keep their own entries in it
OF_ANOTHER_PROGRAM = re.compile(r"""(?i)\bPath\.home\(\)|expanduser|['"]~|appdata|settings\.json|keybindings|"""
                                r"""['"/]\.[a-z][\w-]*(?:/|['"]\s*[/,)]|\.(?:json|ya?ml|toml)\b)""")
MINIMUM_KEYS = 3                    # one or two fixed keys: the write sets them all again, nothing else is in the file
EMPTIED_FIX = "let the error through (or stop the write), and take only a file that does not exist for an empty one: except FileNotFoundError: return {0}"

SAYS_IN_A_LOG = re.compile(r"^(?:\w+\.)*_*(?:log|logger|logging|LOG|LOGGER|traceback|sentry_sdk|capture_exception|getLogger\(.*\)|warnings)\b", re.I)
PRINTS_IT = re.compile(r"^(?:print|(?:sys\.)?std(?:out|err)\.write|self\.std(?:out|err)\.write|(?:click|typer)\.s?echo|console\.print)$")
TAKES_BACK = {"rollback", "close", "aclose", "cancel", "abort"}


def split_name(name):
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).replace(".", "_")


def one_line_of(node):
    return " ".join(ast.unparse(node).split())


def cut_to(text, most=60):
    return text if len(text) <= most else text[:most - 3] + "..."


def call_in(node):
    """The call of a statement, awaited or not."""
    node = node.value if isinstance(node, (ast.Expr, ast.Assign, ast.Await)) else node
    node = node.value if isinstance(node, ast.Await) else node
    return node if isinstance(node, ast.Call) else None


def caught(handler):
    return {"BaseException"} if handler.type is None else {flow_module.last_name(item) for item in getattr(handler.type, "elts", [handler.type])}


def defs_in(model, file):
    return [node for node in ast.walk(model.tree(file)) if isinstance(node, base.FUNCTION_NODES)]


def tries_of(function):
    return [node for node in base.own_nodes(function) if isinstance(node, ast.Try)]


def under(statements):
    return [node for statement in statements for node in ast.walk(statement)]


def is_quiet(handler):
    """The handler does nothing with the error but a line in the log or on the screen."""
    for item in handler.body:
        if isinstance(item, (ast.Pass, ast.Continue)) or isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant):
            continue
        call = call_in(item) if isinstance(item, ast.Expr) else None
        if call is None or not PRINTS_IT.match(ast.unparse(call.func)) and not SAYS_IN_A_LOG.match(ast.unparse(call.func)) and flow_module.last_name(call.func) not in TAKES_BACK:
            return False
    return True


def is_nothing_yet(node):
    """{}, [], {"version": 1, "items": []}, DEFAULTS.copy(): what stands for a file that has nothing in it yet."""
    if isinstance(node, (ast.List, ast.Dict)):
        return all(isinstance(item, ast.Constant) or is_nothing_yet(item) for item in (node.values if isinstance(node, ast.Dict) else node.elts)) and not getattr(node, "elts", None)
    text = one_line_of(node)
    return isinstance(node, ast.Call) and text in ("dict()", "list()") or isinstance(node, (ast.Call, ast.Name, ast.Attribute)) and re.search(r"(?i)(?:^|[_.(])(?:default|empty)", text) is not None and len(text) < 60


def check_emptied_files(file_path, changed_lines, findings):
    """SWALLOWED_ERROR/unread-file-emptied"""
    if is_silent_rule("SWALLOWED_ERROR/unread-file-emptied") or is_test_file(file_path):
        return
    model = project_model()
    if model.tree(file_path) is None or not all(re.search(words, model.source(file_path)) for words in WORDS_OF_A_READ):
        return
    for line, empty, message in EmptiedFiles(model, file_path).find():
        if line in changed_lines:
            findings.add(CHECK, file_path, line, "SWALLOWED_ERROR", message, EMPTIED_FIX.format(empty), sub_rule=sub_rule_of("SWALLOWED_ERROR", "unread-file-emptied"))


class Paths:
    """Which file a function reads or writes, as the text of its path: names that are set once in the function are followed, arguments of an own helper are put in."""

    def __init__(self, model):
        self.model = model

    def names(self, function):
        """{name: value} of the names a function sets once."""
        found, twice = {}, set()
        for node in base.own_nodes(function):
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
                for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    if isinstance(target, ast.Name):
                        (twice.add(target.id) if target.id in found else found.__setitem__(target.id, node.value))
            elif isinstance(node, (ast.For, ast.AsyncFor)):
                twice |= set(base.target_names(node.target))
        return {name: value for name, value in found.items() if name not in twice}

    def key(self, node, names, depth=0):
        """The path without what does not change it: str(), Path(), .resolve(); None for a text that says nothing."""
        while isinstance(node, ast.Call) and (flow_module.last_name(node.func) in ("str", "Path", "fspath", "open") and len(node.args) >= 1 or
                                              isinstance(node.func, ast.Attribute) and node.func.attr in ("resolve", "absolute", "expanduser", "as_posix") and not node.args):
            node = node.args[0] if node.args else node.func.value
        if isinstance(node, ast.Name) and node.id in names and depth < 4:
            return self.key(names[node.id], names, depth + 1)
        text = one_line_of(node)
        for name, value in names.items() if depth < 2 and not isinstance(node, ast.Name) else ():
            if re.search(r"\b{}\b".format(re.escape(name)), text) and not isinstance(value, ast.Call):
                text = re.sub(r"(?<![\w.]){}\b".format(re.escape(name)), lambda _match, value=value: one_line_of(value), text)
        return text

    def read(self, attempt, function):
        """Paths that the body of a try reads and gives to a parser, [] when it parses nothing."""
        body = under(attempt.body)
        if not any(isinstance(node, ast.Call) and PARSE_CALL.match(base.dotted_text(node.func) or "") for node in body):
            return []
        names = self.names(function)
        found = []
        for node in body:
            if isinstance(node, ast.Call):
                if flow_module.last_name(node.func) == "open" and not self._is_for_writing(node):
                    found.append(node.func.value if isinstance(node.func, ast.Attribute) and base.dotted_text(node.func) not in ("io.open", "codecs.open", "aiofiles.open", "gzip.open") else node.args[0] if node.args else None)
                elif isinstance(node.func, ast.Attribute) and node.func.attr in ("read_text", "read_bytes"):
                    found.append(node.func.value)
        return [self.key(node, names) for node in found if node is not None]

    @staticmethod
    def _is_for_writing(call):
        of_path = isinstance(call.func, ast.Attribute) and base.dotted_text(call.func) not in ("io.open", "codecs.open", "aiofiles.open", "gzip.open")
        mode = base.keyword_value(call, "mode") or (call.args[0 if of_path else 1] if len(call.args) > (0 if of_path else 1) else None)
        return isinstance(mode, ast.Constant) and isinstance(mode.value, str) and any(letter in mode.value for letter in "wx")

    def written(self, function, file, depth=0):
        """Paths a function writes as a whole, its own helpers read one step further."""
        names, found = self.names(function), set()
        for node in base.own_nodes(function):
            if not isinstance(node, ast.Call):
                continue
            name = flow_module.last_name(node.func)
            if name == "open" and self._is_for_writing(node):
                of_path = isinstance(node.func, ast.Attribute) and base.dotted_text(node.func) not in ("io.open", "codecs.open", "aiofiles.open", "gzip.open")
                found.add(self.key(node.func.value if of_path else node.args[0], names))
            elif isinstance(node.func, ast.Attribute) and name in ("write_text", "write_bytes"):
                found.add(self.key(node.func.value, names))
            elif name in ("replace", "rename", "move") and node.args and base.dotted_text(node.func) in ("os.replace", "os.rename", "shutil.move") and len(node.args) == 2:
                found.add(self.key(node.args[1], names))
            elif name in ("replace", "rename") and isinstance(node.func, ast.Attribute) and len(node.args) == 1 and not isinstance(node.args[0], ast.Constant):
                found.add(self.key(node.args[0], names))
            elif depth < 2 and (node.args or node.keywords):
                for info in self.model.resolve_call(node, file)[:1]:
                    if info.node is not function:
                        found |= {self._put_in(path, info, node, names) for path in self.written(info.node, info.file, depth + 1)}
        return found

    def _put_in(self, path, info, call, names):
        """The path of a helper with the arguments of this call in the place of its parameters."""
        given = self.given(info, call)
        for name, value in given.items():
            if re.search(r"(?<![\w.]){}\b".format(re.escape(name)), path):
                text = self.key(value, names)
                path = text if path == name else re.sub(r"(?<![\w.]){}\b".format(re.escape(name)), lambda _match, text=text: text, path)
        return path

    @staticmethod
    def given(info, call):
        wanted = [one.name for one in info.parameters if one.name not in ("self", "cls")]
        return {**dict(zip(wanted, call.args)), **{word.arg: word.value for word in call.keywords if word.arg in wanted}}


class EmptiedFiles:
    """load() answers {} for a file it could not read, save() writes the whole file: the next change of one entry throws all the others away."""

    def __init__(self, model, file):
        self.model, self.file, self.paths = model, file, Paths(model)

    def find(self):
        for function in defs_in(self.model, self.file):
            for attempt in tries_of(function):
                for handler in attempt.handlers:
                    line, value, name = self._outcome(function, attempt, handler)
                    if value is None:
                        continue
                    read = self.paths.read(attempt, function)
                    if not read or not self._is_of_a_person(function, handler, read):
                        continue
                    place = self._written_back(function, attempt, read, name) if name is not None else None
                    if place is None and (name is None or any(isinstance(item, ast.Return) and isinstance(item.value, ast.Name) and item.value.id == name for item in base.own_nodes(function))):
                        place = self._by_callers(function, read)
                    if place is not None and not self._is_tested(function.name, place[0][:-2]):
                        yield line, value, "a file that cannot be read ({}) becomes {} here, then {} ({}) changes one part of it and writes the whole file back: everything else in {} is lost".format(
                            ", ".join(sorted(caught(handler) & READ_ERRORS)) if handler.type is not None else "any error", value, place[0], place[1], cut_to(read[0], 40))
                        break

    def _is_of_a_person(self, function, handler, read):
        """The names say that somebody wrote what the file holds, and the author did not decide to start anew."""
        source = self.model.source(self.file).split("\n")
        if STARTS_ANEW.search(ast.get_docstring(function) or "") or any("#" in line and STARTS_ANEW.search(line.split("#", 1)[1]) for line in source[handler.lineno - 2:handler.end_lineno]):
            return False
        above = [node.name for node in base.class_nodes(self.model.tree(self.file)) if node.lineno <= function.lineno <= node.end_lineno]
        words = split_name(" ".join([function.name, *self._named(read), *above])).lower()
        return MADE_AGAIN.search(words) is None and WRITTEN_BY_A_PERSON.search(words + " " + split_name(self.file.rsplit("/", 1)[-1]).lower()) is not None

    def _is_tested(self, *names):
        """A test gives one of these functions a broken file: what comes of it was decided."""
        return any(base.is_test_path(file) and TESTED_BROKEN.search(self.model.source(file) or "") for name in names if len(name.strip("_")) > 6 for file in self.model.files_with(name))

    @staticmethod
    def _outcome(function, attempt, handler):
        """(line, text of the value, name or None): what an unreadable file is after this handler; (None, None, None) when the old file is kept or the error goes on."""
        nothing = None, None, None
        if not caught(handler) & READ_ERRORS or any(isinstance(node, ast.Raise) for node in under(handler.body)) or KEEPS_THE_OLD.search("\n".join(ast.unparse(item) for item in handler.body)):
            return nothing
        for item in handler.body:
            if isinstance(item, ast.Return):
                return (item.lineno, one_line_of(item.value), None) if item.value is not None and is_nothing_yet(item.value) else nothing
            target = item.targets[0] if isinstance(item, ast.Assign) else item.target if isinstance(item, ast.AnnAssign) else None
            if isinstance(target, ast.Name) and item.value is not None and is_nothing_yet(item.value):
                return item.lineno, one_line_of(item.value), target.id
        if not is_quiet(handler):
            return nothing
        for name in [node.targets[0].id for node in attempt.body if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)]:
            before = [node for node in base.own_nodes(function) if isinstance(node, ast.Assign) and node.lineno < attempt.lineno and any(isinstance(target, ast.Name) and target.id == name for target in node.targets)]
            if len(before) == 1 and is_nothing_yet(before[0].value):
                return handler.lineno, one_line_of(before[0].value), name
        return nothing

    def _by_callers(self, function, read):
        info = self.model.function_info(function, self.file)
        if info is None or not self.model.keeps_result(info):
            return None
        found, keys, dynamic = None, set(), OF_ANOTHER_PROGRAM.search(" ".join(self._named(read))) is not None
        for site in self.model.callers(info, tests=False):
            if site.function is None or MADE_AGAIN.search(split_name(site.function.name).lower()) or not self._runs(site.function):
                continue
            node, names = site.node, self.paths.names(site.function.node)
            paths = {self.paths._put_in(path, info, node, names) for path in read}
            holder = next((item for item in base.own_nodes(site.function.node) if isinstance(item, ast.Assign) and (item.value is node or call_in(item.value) is node) and isinstance(item.targets[0], ast.Name)), None)
            line = self._changed_and_written(site.function.node, site.file, holder.targets[0].id, holder.lineno, paths) if holder is not None else None
            if line is not None:
                fixed, free = self._parts(site.function.node, holder.targets[0].id, holder.lineno)
                keys, dynamic = keys | fixed, dynamic or free
                found = found or ("{}()".format(site.function.name), "{}:{}".format(site.file, line) if site.file != self.file else "line {}".format(line))
        return found if dynamic or len(keys) >= MINIMUM_KEYS else None

    def _runs(self, info):
        """Somebody calls the function, or a decorator or a framework may."""
        return bool(info.node.decorator_list) or info.name in ("main", "handle", "run", "__call__") or any(True for _site in self.model.each_possible_caller(info, tests=False))

    @classmethod
    def _parts(cls, function, name, start):
        """({fixed keys that are set}, True when a key comes from a variable or a row is added): what else the file holds."""
        fixed, free = set(), False
        for node in base.own_nodes(function):
            if getattr(node, "lineno", 0) < start or not cls._changes(node, name):
                continue
            targets = node.targets if isinstance(node, (ast.Assign, ast.Delete)) else [node.target] if isinstance(node, ast.AugAssign) else [node]
            for target in targets:
                keys, inner = [], target
                while isinstance(inner, (ast.Subscript, ast.Attribute, ast.Call)):
                    if isinstance(inner, ast.Subscript):
                        keys.append(inner.slice)
                    elif isinstance(inner, ast.Call) and isinstance(inner.func, ast.Attribute):
                        given = inner.args[:1]
                        keys += [key for item in given for key in (item.keys if isinstance(item, ast.Dict) else [item])] if inner.func.attr in ("setdefault", "pop", "get", "update") else [None] if inner.func.attr in CHANGED_BY else []
                    inner = inner.value if not isinstance(inner, ast.Call) else inner.func
                texts = [key.value if isinstance(key, ast.Constant) and isinstance(key.value, str) else None for key in keys]
                free = free or None in texts
                fixed |= {texts[-1]} if texts else set()
        return fixed - {None}, free

    def _named(self, read):
        """The paths and what the constants in them stand for."""
        values = {target.id: ast.unparse(node.value) for node in self.model.tree(self.file).body if isinstance(node, ast.Assign) for target in node.targets if isinstance(target, ast.Name)}
        return [*read, *(values[word] for word in re.findall(r"\w+", " ".join(read)) if word in values)]

    def _written_back(self, function, attempt, read, name):
        line = self._changed_and_written(function, self.file, name, attempt.end_lineno, set(read))
        fixed, free = self._parts(function, name, attempt.end_lineno)
        info = self.model.function_info(function, self.file)
        if not free and len(fixed) < MINIMUM_KEYS and not OF_ANOTHER_PROGRAM.search(" ".join(self._named(read))) or info is None or not self._runs(info):
            return None
        return ("{}()".format(function.name), "line {}".format(line)) if line is not None else None

    def _changed_and_written(self, function, file, name, start, paths):
        """The line of the write that an empty value reaches as well: nothing on the way asks what was read."""
        later = [node for node in base.own_nodes(function) if getattr(node, "lineno", 0) >= start]
        if any(isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == name for target in node.targets) and node.lineno > start for node in later) or not any(self._changes(node, name) for node in later):
            return None
        for node in sorted((item for item in later if isinstance(item, ast.Call)), key=lambda item: item.lineno):
            given = [*node.args, *(word.value for word in node.keywords)]
            if not any(isinstance(item, ast.Name) and item.id == name for item in given):
                continue
            if DUMP_CALL.match(base.dotted_text(node.func) or ""):
                written = self.paths.written(function, file, depth=1)
            else:
                names = self.paths.names(function)
                written = {self.paths._put_in(path, info, node, names) for info in self.model.resolve_call(node, file)[:1] for path in self.paths.written(info.node, info.file)}
            if paths & written:
                return node.lineno if not self._asks_before(function, name, start, node) else None
        return None

    @classmethod
    def _asks_before(cls, function, name, start, write):
        """if key in data: ..., for row in data: ..., if data.get(key) is None: return: an empty value does not come to the write, or it is not known."""
        read = {name}
        nodes = sorted((node for node in base.own_nodes(function) if start <= getattr(node, "lineno", 0) <= write.lineno), key=lambda node: (node.lineno, node.col_offset))
        for node in nodes:
            value, targets = (node.value, node.targets) if isinstance(node, ast.Assign) else (node.iter, [node.target]) if isinstance(node, (ast.For, ast.AsyncFor)) else (None, [])
            if value is not None and any(isinstance(item, ast.Name) and item.id in read for item in ast.walk(value)):
                read |= {found for target in targets for found in base.target_names(target)}
        for node in nodes:
            asked = node.test if isinstance(node, (ast.If, ast.While)) else node.iter if isinstance(node, (ast.For, ast.AsyncFor)) else None
            if asked is None or not any(isinstance(item, ast.Name) and item.id in read for item in ast.walk(asked)):
                continue
            answer = False if isinstance(node, (ast.For, ast.AsyncFor)) and isinstance(asked, ast.Name) and asked.id == name else cls._when_empty(asked, name)
            inside = any(item is write for item in under(node.body))
            if inside and answer is not True or not inside and any(item is write for item in under(node.orelse)) and answer is not False:
                return True
            leaves = any(isinstance(item, (ast.Return, ast.Raise)) or isinstance(item, ast.Call) and flow_module.last_name(item.func) in ("exit", "Exit", "abort") for item in under(node.body))
            if not inside and leaves and answer is not False:
                return True
        return False

    @classmethod
    def _when_empty(cls, test, name):
        """What a question says when the value has nothing in it: True, False or None (not known)."""
        def is_nothing(node):
            return isinstance(node, ast.Name) and node.id == name or isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and is_nothing(node.func.value) and (
                node.func.attr in ("keys", "values", "items") or node.func.attr == "get" and (len(node.args) < 2 or is_nothing_yet(node.args[1])))
        if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
            answer = cls._when_empty(test.operand, name)
            return None if answer is None else not answer
        if isinstance(test, ast.BoolOp):
            answers = [cls._when_empty(item, name) for item in test.values]
            decides = isinstance(test.op, ast.Or)
            return decides if decides in answers else None if None in answers else not decides
        if isinstance(test, ast.Compare) and len(test.ops) == 1:
            if isinstance(test.ops[0], (ast.In, ast.NotIn)) and is_nothing(test.comparators[0]):
                return isinstance(test.ops[0], ast.NotIn)
            if isinstance(test.ops[0], (ast.Is, ast.IsNot)) and isinstance(test.left, ast.Call) and is_nothing(test.left) and len(test.left.args) == 1:
                return isinstance(test.ops[0], ast.Is)
            return None
        return False if is_nothing(test) else None

    @staticmethod
    def _changes(node, name):
        """data[key] = ..., del data[key], data.update(...): the rest of it stays as it was read."""
        targets = node.targets if isinstance(node, (ast.Assign, ast.Delete)) else [node.target] if isinstance(node, ast.AugAssign) else [node.func.value] if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in CHANGED_BY else []
        for target in targets:
            inner = target
            while isinstance(inner, (ast.Subscript, ast.Attribute, ast.Call)):
                inner = inner.value if not isinstance(inner, ast.Call) else inner.func
            if isinstance(inner, ast.Name) and inner.id == name and (inner is not target or isinstance(node, ast.Call)):
                return True
        return False
