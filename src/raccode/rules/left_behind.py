"""Code a branch leaves behind: a definition that had a use at the base of the branch and has none now.

    lost = left_behind(Version("abc123"), Version())     # base commit, files on disk (or another commit)

The proof is the difference between two versions: the last use went away with this branch, the definition still stands.
A name nobody used before the branch is not reported here."""
import functools
import posixpath
import re
from collections import Counter, OrderedDict, defaultdict, namedtuple

from raccode.core import MIGRATION_FILE_PATTERN, batches_of, is_skipped_path, is_test_file, read_git, read_text, run_git, run_process, searched_scopes, untracked_files
from raccode.diffs import hunks
from raccode.flow.api import FUNCTIONS as FUNCTION_KINDS, FlowTooLarge
from raccode.flow.conditions import verdict
from raccode.flow.project import always_after
from raccode.facts import EXAMPLE_COPY_PATH_PATTERN, TEACHING_PATH_PATTERN
from raccode.rules.already_there import is_in_a_row, tells_library
from raccode.rules.unused import is_exempt_from_unused
from raccode.surely_unused import is_stored_table
from raccode.syntax import ast, parse_python

Definition = namedtuple("Definition", "path line end_line name kind owner node")
Lost = namedtuple("Lost", "definition sub_rule used_at still along", defaults=((),))
# along: [(definition, names of the other lost ones that use it)] of what only lost definitions still use, itself or through one of them: they go with it
# sub_rule: function, method, class, constant, attribute, file (a template or a static file), test-helper, tests-only (still: the
# tests that use it), not-raised (an error class nobody raises any more, still: its handlers)

NAME_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]{2,}")
SETTINGS_PLACE_PATTERN = re.compile(r"(^|/)[\w-]*(settings?|config|conf)[\w-]*(/|\.py$)")
WAY_PATTERN = re.compile(r"(?:\b(def|class)\s+)?(\.?)\b([A-Za-z_][A-Za-z0-9_]{2,})")
PLAIN_WORDS = frozenset(dir(__import__("builtins"))) | frozenset(__import__("keyword").kwlist) | {"self", "cls", "args", "kwargs"}
TEXT_ONLY_PATTERN = re.compile(r"(^|/)(CHANGE|HISTORY|NEWS|RELEASE)[^/]*$|(^|/)(changelogs?|releasenotes|release[-_]notes|upgrad(?:e|es|ing)|locales?)/|\.(po|pot|lock|map|svg|snap)$",
                               re.IGNORECASE)
QUOTED_FILE_PATTERN = re.compile(r"""['"(]([\w./-]+\.(?:html|htm|txt|xml|mjml|css|js|svg|png|jinja2?|j2))['")]""")
GENERATED_MODULE_PATTERN = re.compile(r"(^|[._])(version|pb2|pb2_grpc|generated)(\.|$)")
PART_OF_A_NAME_PATTERN = re.compile(r"\{[^{}]*\}|%s|%\(\w+\)s")
FOLDER_OF_NAMED_FILES = re.compile(r"(^|/)(templates?|static|jinja2|emails?|views)/")
# order_list.html, order_confirm_delete.html: a generic view builds the name from the model
IMPLICIT_TEMPLATE_PATTERN = re.compile(r"_(list|detail|form|confirm_delete|archive\w*)\.html$|(^|/)(base|index|\d{3})\.html$")
TEST_HELPER_PATTERN = re.compile(r"(^|_)(tests?|fake|mock|dummy|stub)(_|$)|^(Fake|Mock|Dummy|Stub)[A-Z]")      # made for the tests on purpose
NAMES_PER_SEARCH = 600      # of git grep -P
NAMES_PER_SLOW_SEARCH = 300 # of git grep -E
WHOLE_FILE = 10 ** 9
FILES_KEPT = 48
MAXIMUM_CANDIDATES = 4000     # a branch that rewrites the project: the names of its removed lines
MAXIMUM_FILES_PER_NAME = 400
# Decorators that do not hand the function to anybody
NEUTRAL_DECORATORS = {"staticmethod", "classmethod", "property", "cached_property", "lru_cache", "cache", "wraps", "contextmanager", "asynccontextmanager",
                      "abstractmethod", "override", "final", "atomic", "login_required", "permission_required", "sync_to_async", "async_to_sync", "retry",
                      "total_ordering", "dataclass", "deprecated", "no_type_check", "inject", "setter", "getter", "deleter"}
# Bases whose class attributes are read by the library, not by name
DECLARING_BASES = re.compile(r"Enum|Choices|Model|Schema|Serializer|Form|Filter|Table|Admin|View|Settings|Config|TypedDict|NamedTuple|Protocol|Resource|"
                             r"Struct|Document|Factory|Type|Input|Mutation|Query|Meta|Struct|Command|Structure|Test")


class Version:
    """One state of the repository: a commit, or the files on disk when the commit is None."""

    def __init__(self, commit=None, parse=None, is_another=None, is_another_class=None, is_hook=None):
        """parse(path): the tree of a file on disk, when somebody has it already. is_another(definition, path, node): the attribute
        read there surely belongs to another class (its receiver is known). is_another_class(definition, path, class name): the class
        of the file surely has nothing to do with the class of the definition. is_hook(definition): a class of a library above its class has
        the name too, or can have it: the library calls it."""
        self.commit, self.parse, self.is_another, self.is_another_class, self.is_hook = commit, parse, is_another, is_another_class, is_hook
        self.trees, self.names = OrderedDict(), OrderedDict()       # of the last files
        self._is_library = self._modules = self._module_names = None
        self.asked, self.kept = frozenset(), {}
        self._diff = None
        self.spans = None                                           # of changed_spans(), for all who ask in one review

    def text(self, path):
        if self.commit is None:
            return read_text(path)
        return run_git(["show", "{}:{}".format(self.commit, path)]) or ""

    def tree(self, path):
        if self.parse is not None:
            return self.parse(path)
        return self._kept(self.trees, path, lambda: parse_python(self.text(path)))

    @staticmethod
    def _kept(cache, path, make):
        if path in cache:
            cache.move_to_end(path)
        else:
            cache[path] = make()
            if len(cache) > FILES_KEPT:
                cache.popitem(last=False)
        return cache[path]

    def diff_to(self, head):
        """[Hunk] of what the branch changed; two searches read it one after the other."""
        if self._diff is None or self._diff[0] != head.commit:
            self._diff = head.commit, hunks(read_git(["diff", "-U0", "-M", "--no-color", "--no-ext-diff", self.commit] + ([head.commit] if head.commit else [])))
        return self._diff[1]

    def is_offered(self, definition):
        """A public name of a library: other projects use it."""
        if self._is_library is None:
            self._is_library = tells_library(self.text)
        return self._is_library and not is_test_file(definition.path) and has_public_name(definition)

    def modules(self):
        """The modules and the folders with modules, without .py."""
        if self._modules is None:
            self._modules = set()
            for path in self.files_with((".py", ".pyi", ".pyx")):
                part = posixpath.splitext(path)[0]
                while part:
                    self._modules.add(part)
                    part = posixpath.dirname(part)
        return self._modules

    def module_names(self):
        """{last word: [module]}"""
        if self._module_names is None:
            self._module_names = defaultdict(list)
            for one in self.modules():
                self._module_names[posixpath.basename(one)].append(one)
        return self._module_names

    def grep(self, pattern, *options, syntaxes=()):
        """[(path, line, text)] of git grep; the files on disk include the untracked ones that are not ignored."""
        found = set()
        scopes = [[self.commit]] if self.commit else searched_scopes()
        for scope in scopes:
            flags = scope if not self.commit else []
            for syntax in syntaxes or ("-P", "-E"):         # a git without PCRE reads the same pattern as an extended one, only slower
                code, output, error = run_process(["git", "-c", "grep.column=false", "grep", *flags, "-I", "-n", "-z", "--no-color", *options, syntax, "-e", pattern,
                                                   *(scope if self.commit else [])])
                if code in (0, 1):
                    break
            else:
                raise OSError(error or "git grep failed")
            for line in output.split("\n"):
                if self.commit:
                    line = line[len(self.commit) + 1:]
                path, _, rest = line.partition("\0")           # without -z a name with a quote would come in quotes
                number, _, text = rest.replace("\0", ":", 1).partition(":")
                if number.isdigit():
                    found.add((path, int(number), text))
        return found

    def python_files(self):
        return self.files_with((".py", ".pyi"))

    def files_with(self, endings):
        listed = run_git(["ls-files", "-z"] if self.commit is None else ["ls-tree", "-r", "-z", "--name-only", self.commit]) or ""
        new = untracked_files().split("\n") if self.commit is None else []
        return sorted({path for path in listed.split("\0") + new if path.endswith(endings)})

    def grep_names(self, names, pattern, *options):
        """The rows of grep() for a pattern of many names, "{0}" in it. PCRE refuses a pattern that is too long: then two shorter ones are asked.
        The extended syntax takes gigabytes for what PCRE reads at once, so it is left to a git without PCRE and gets few names."""
        is_perl = reads_perl_patterns()
        waiting = batches_of(sorted(names), NAMES_PER_SEARCH if is_perl else NAMES_PER_SLOW_SEARCH)[::-1]
        while waiting:
            batch = waiting.pop()
            try:
                yield from self.grep(pattern.format(one_of(batch)), *options, syntaxes=("-P",) if is_perl else ("-E",))
            except OSError:
                if not is_perl or len(batch) == 1:
                    raise
                waiting += [batch[len(batch) // 2:], batch[:len(batch) // 2]]

    def places(self, names):
        """{name: {path: [line]}} of every whole word."""
        found = defaultdict(lambda: defaultdict(list))
        for path, line, name in self.grep_names(names, r"\b({0})\b", "-o"):
            found[name][path].append(line)
        return found

    def mentions(self, path):
        """Every place of a Python file that names something: {name: [Mention]}."""
        def make():
            tree = self.tree(path)
            return mentions_of(tree) if tree is not None else None
        return self._kept(self.names, path, make)


    def ask(self, names):
        """The names mentions_of_asked() will be asked for: of every file only they stay in memory."""
        if not names <= self.asked:
            self.asked, self.kept = self.asked | names, {}

    def mentions_of_asked(self, path, name):
        """(mentions of the name, names the file imports); None for a file that does not parse."""
        if path not in self.kept:
            tree = self.tree(path)
            mentions = None if tree is None else self.names[path] if path in self.names else mentions_of(tree, self.asked)
            self.kept[path] = None if mentions is None else ({one: mentions[one] for one in self.asked if one in mentions}, names_imported_in(mentions))
        found = self.kept[path]
        return found and (found[0].get(name, ()), found[1])


@functools.lru_cache(maxsize=None)
def reads_perl_patterns():
    return run_process(["git", "grep", "-q", "-P", "-e", "a"])[0] in (0, 1)


def one_of(names):
    """A pattern of the names with their common beginnings written once: total|total_price is total(?:_price)?. git grep reads it much faster."""
    beginnings = {}
    for name in names:
        rest = beginnings
        for letter in name:
            rest = rest.setdefault(letter, {})
        rest[""] = {}

    def pattern(rest):
        endings = [re.escape(letter) + pattern(after) for letter, after in sorted(rest.items()) if letter]
        if not endings:
            return ""
        return ("(" + "|".join(endings) + ")" if len(endings) > 1 or "" in rest else endings[0]) + ("?" if "" in rest else "")
    return pattern(beginnings)


def has_public_name(definition):
    names = [definition.name, definition.owner.name if definition.owner is not None else ""] + definition.path[:-len(".py")].split("/")
    return not any(name.startswith("_") and name != "__init__" for name in names)


def names_imported_in(mentions):
    return frozenset(name for name, places in (mentions or {}).items() if any(one.how == "import" for one in places))


Mention = namedtuple("Mention", "how line node")
# how: read, store, import, define, text, keyword, parameter, except, public (a string of __all__)


def mentions_of(tree, only=None):
    """only: the names to look for; the imports are kept all the same."""
    found = defaultdict(list)
    skipped = set()

    def add(name, how, node):
        if only is None or name in only:
            found[name].append(Mention(how, node.lineno, node))
    for node in ast.walk(tree):
        kind = type(node)
        if kind in (ast.Module, ast.ClassDef) + FUNCTION_KINDS:
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                skipped.add(id(body[0].value))      # a docstring is no use
        if kind is ast.Name:
            add(node.id, "read" if isinstance(node.ctx, ast.Load) else "store", node)
        elif kind is ast.Attribute:
            add(node.attr, "read" if isinstance(node.ctx, ast.Load) else "store", node)
        elif kind is ast.Constant:
            if isinstance(node.value, str) and id(node) not in skipped and len(node.value) < 4000:
                for name in set(NAME_PATTERN.findall(node.value)):
                    add(name, "text", node)
        elif kind is ast.alias:
            holder = node if hasattr(node, "lineno") else tree
            for name in set(node.name.split(".") + ([node.asname] if node.asname else [])):
                found[name].append(Mention("import", getattr(holder, "lineno", 1), node))
        elif kind is ast.keyword and node.arg:
            add(node.arg, "keyword", node)
        elif kind is ast.arg:
            add(node.arg, "parameter", node)
        elif kind is ast.ClassDef or kind in FUNCTION_KINDS:
            add(node.name, "define", node)
        elif kind is ast.ExceptHandler and node.type is not None:
            for part in ast.walk(node.type):
                if isinstance(part, (ast.Name, ast.Attribute)):
                    skipped.add(id(part))
                    found[part.id if isinstance(part, ast.Name) else part.attr].append(Mention("except", part.lineno, part))
        elif kind is ast.Assign and any(isinstance(target, ast.Name) and target.id == "__all__" for target in node.targets):
            for part in ast.walk(node.value):
                if isinstance(part, ast.Constant) and isinstance(part.value, str):
                    found[part.value].append(Mention("public", part.lineno, part))
    for name, mentions in found.items():
        if any(one.how in ("except", "public") for one in mentions):
            marked = {id(one.node) for one in mentions if one.how in ("except", "public")}
            found[name] = [one for one in mentions if one.how in ("except", "public") or id(one.node) not in marked]
    return found


def name_at_end(node):
    while isinstance(node, ast.Call):
        node = node.func
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else ""


def definitions_in(tree, path):
    """Functions, classes, methods, constants of the module and of its classes, attributes a class only sets."""
    found = []

    def body_of(statements, owner):
        for node in statements:
            if isinstance(node, FUNCTION_KINDS):
                found.append(Definition(path, node.lineno, node.end_lineno, node.name, "method" if owner is not None else "function", owner, node))
            elif isinstance(node, ast.ClassDef):
                found.append(Definition(path, node.lineno, node.end_lineno, node.name, "class", owner, node))
                body_of(node.body, node)
                found.extend(Definition(path, one.lineno, one.end_lineno, name, "instance", node, one) for name, one in kept_values(node))
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if len(targets) == 1 and isinstance(targets[0], ast.Name) and node.value is not None:
                    found.append(Definition(path, node.lineno, node.end_lineno, targets[0].id, "attribute" if owner is not None else "constant", owner, node))
            elif isinstance(node, (ast.If, ast.Try)):
                for part in [node.body, node.orelse] + [handler.body for handler in getattr(node, "handlers", ())]:
                    body_of(part, owner)
    body_of(tree.body, None)
    return found


def kept_values(owner):
    """[(name, statement)] of self.name = ... when only the class itself can know the name: no base, nothing that reads names by a text."""
    if any(name_at_end(base) != "object" for base in owner.bases) or owner.keywords or owner.decorator_list:
        return []
    if any(isinstance(one, ast.Name) and one.id in ("vars", "getattr", "setattr") or isinstance(one, ast.Attribute) and one.attr == "__dict__" for one in ast.walk(owner)):
        return []
    found = {}
    for method in owner.body:
        first = method.args.args[0].arg if isinstance(method, FUNCTION_KINDS) and method.args.args else None
        for one in ast.walk(method) if first else ():
            if isinstance(one, ast.Assign) and len(one.targets) == 1 or isinstance(one, ast.AnnAssign) and one.value is not None:
                target = one.targets[0] if isinstance(one, ast.Assign) else one.target
                if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id == first:
                    found.setdefault(target.attr, one)
    return list(found.items())


def can_mean(definition, path, mention, imported):
    """The place can be a use of this definition: a method is never read by a bare name, a function of a module never through self.
    imported: the names the file imports."""
    node = mention.node
    if definition.kind in ("method", "attribute", "instance"):
        if isinstance(node, ast.Name):
            owner = definition.owner                # the body of a method does not see the names of its class
            return definition.kind != "instance" and path == definition.path and owner.lineno <= mention.line <= owner.end_lineno and not any(
                isinstance(one, FUNCTION_KINDS) and one.body[0].lineno <= mention.line <= one.end_lineno for one in owner.body)
        return mention.how != "keyword" or definition.kind == "attribute"
    if definition.owner is None and isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        return node.value.id in imported
    return not (definition.owner is None and isinstance(node, ast.Attribute) and isinstance(node.value, ast.Call) and name_at_end(node.value) == "super")


def removed_names(base, head):
    """({names the removed lines use more often than the added ones}, {path: old path} of the changed files, {old path: removed lines}).

    Each way to write a name has its own balance: self.name() that goes is not made good by a def name() that comes, nor a call
    in the program by a call in a test."""
    balance, files, removed = Counter(), {}, defaultdict(set)
    for hunk in base.diff_to(head):
        files[hunk.path or hunk.old_path] = hunk.old_path
        in_tests = is_test_file(hunk.path or hunk.old_path or "")
        for line in hunk.removed:
            balance.update(ways_of(line, in_tests))
        removed[hunk.old_path].update(range(hunk.old_first, hunk.old_first + hunk.old_count))
        for line in hunk.added:
            balance.subtract(ways_of(line, in_tests))
    if head.commit is None:       # new files git does not know yet take part in the balance
        for path in untracked_files().split("\n"):
            if path:
                files.setdefault(path, None)
                if path.endswith((".py", ".html", ".txt", ".yml", ".yaml", ".toml", ".cfg", ".json", ".js", ".ts", ".tsx", ".jsx", ".vue")):
                    for line in read_text(path).split("\n"):
                        balance.subtract(ways_of(line, is_test_file(path)))
    return {way[0] for way, count in balance.items() if count > 0 and way[0] not in PLAIN_WORDS}, files, removed


def changed_spans(base):
    """({path: its old path or None} of the changed files, {old path: spans}, {path: spans}) against the files on disk. A removed file
    stands under its old path. A span is (first, last) of the lines that differ, in their order; (5, 4) says: nothing between the
    lines 4 and 5 here, lines in the other version."""
    if base.spans is None:
        base.spans = _read_spans(base)
    return base.spans


def _read_spans(base):
    files, before, after = {}, {}, {}
    for hunk in hunks(read_git(["diff", "-U0", "-M", "--no-color", "--no-ext-diff", base.commit])):
        files[hunk.path or hunk.old_path] = hunk.old_path
        for place, spans, start, size in ((hunk.old_path, before, hunk.old_first, hunk.old_count), (hunk.path, after, hunk.first, hunk.count)):
            if place is not None:
                spans.setdefault(place, []).append((start, start + size - 1) if size else (start + 1, start))
    for path in untracked_files().split("\n"):
        if path:
            files.setdefault(path, None)
            after.setdefault(path, [(1, WHOLE_FILE)])
    return files, before, after


def ways_of(line, in_tests):
    """[(name, "." of an attribute, "def" or "class" or "", in a test)] of a line; a comment uses nothing."""
    if line.lstrip().startswith("#"):
        return []
    return [(name, dot, word, in_tests) for word, dot, name in WAY_PATTERN.findall(line)]


def is_handed_over(definition):
    """A decorator or a base class gives it to other code: a route, a receiver, a registry, a hook of a library."""
    node, owner = definition.node, definition.owner
    name = definition.name
    if name.startswith("__") and name.endswith("__"):
        return True
    if any(name_at_end(decorator) not in NEUTRAL_DECORATORS for decorator in getattr(node, "decorator_list", ())):
        return True
    if definition.kind == "method" and any(isinstance(call, ast.Attribute) and call.attr == name and isinstance(call.value, ast.Call) and name_at_end(call.value.func) == "super"
                                           for call in ast.walk(node)):
        return True                             # super().get_formset(...): the base has the method and calls it by itself
    if definition.kind == "class":
        return bool(node.keywords)
    if definition.kind == "attribute":
        # a column of a stored table is read as a whole: rows are written with it, the metadata lists it, its deletion is a change of the database
        return bool(owner.decorator_list) or any(DECLARING_BASES.search(name_at_end(base) or "?") for base in owner.bases) or is_stored_table(owner)
    if definition.kind == "constant":
        return name.startswith("__") or name.isupper() and bool(SETTINGS_PLACE_PATTERN.search(definition.path))     # a library reads its settings by name
    return False


def is_commented_out(text, name):
    """`# warm_up(model)` where the call stood: switched off for a while, the function waits for it."""
    return text is not None and name in text and re.search(r"^[ \t]*#[ \t]*(?:[\w., ]+=[ \t]*)?(?:await\s+|return\s+)?(?:\w+\.)*" + re.escape(name) + r"\(.*$", text, re.MULTILINE) is not None


def left_behind(base, head):
    """[Lost]: definitions that stood at the base with a use in the program and have none now."""
    names, files, removed = removed_names(base, head)
    if not names or len(names) > MAXIMUM_CANDIDATES:
        return []
    asked, places, lost, dead, tested, owners, gone, users = set(), {}, {}, [], set(), defaultdict(set), {}, {}
    now = {old: new for new, old in files.items() if old}
    base.ask(names)
    gone.update(removed_uses(base, files, removed, names & words_of_shortened(base, files, removed)))
    candidates = candidates_of(base, head, {name for name, uses in gone.items() if uses}, asked, places, files, owners)      # the old version alone tells it: the search of the project is dear
    for _ in range(4):
        fresh = []
        wanted = {one.name for one in candidates}
        head.ask(wanted)
        base.ask(wanted)
        gone.update(removed_uses(base, files, removed, wanted - gone.keys()))
        for definition in candidates:
            mark = (definition.path, definition.line)
            # reads the files of the branch only
            used_at = lost_use(base, head, definition, files, gone[definition.name], dead, len(owners[definition.name]) > 1) if mark not in lost else None
            uses = uses_now(head, definition, places[definition.name], dead, tested) if used_at is not None else None
            if uses is None or definition.owner is not None and head.is_hook is not None and head.is_hook(definition) or misses_a_module(head, definition.path) or misses_a_module(head, now.get(used_at[0], used_at[0])):
                continue
            if is_commented_out(head.text(now.get(used_at[0], used_at[0])), definition.name):
                continue
            tests, handlers, users[mark] = uses
            sub_rule = "not-raised" if handlers else "test-helper" if is_test_file(definition.path) else "tests-only" if tests else definition.kind
            lost[mark] = Lost(definition, sub_rule, used_at, handlers or tests)
            if not handlers:
                fresh.append(definition)
            if tests:
                tested.add(mark)
        if not fresh:
            break
        dead += fresh                       # what only dead code uses is dead too
        inside = {name for one in fresh for name, mentions in (head.mentions(one.path) or {}).items()
                  if any(each.how == "read" and one.line <= each.line <= one.end_line for each in mentions)} - PLAIN_WORDS
        for one in fresh:
            files.setdefault(one.path, one.path)
        candidates += candidates_of(base, head, inside, asked, places, files, owners)
    classes = [one.definition for one in lost.values() if one.definition.kind == "class" and not one.still]
    lost = {mark: one for mark, one in lost.items() if not any(each.path == one.definition.path and each.line < one.definition.line <= each.end_line for each in classes)}
    return sorted(told_with_their_users(lost, users) + files_left_behind(base, head, files), key=lambda one: (one.definition.path, one.definition.line))


def told_with_their_users(lost, users):
    """One finding for a definition and for what only it still uses. Told apart, the second one reads like a mistake: its use stands in the code.
    users: {(path, line): the dead definitions that use it}."""
    def finding_of(user):
        around = [mark for mark, one in lost.items() if one.definition.path == user.path and one.definition.line <= user.line <= one.definition.end_line]
        return max(around, key=lambda mark: mark[1], default=None)

    above = {mark: {each for each in map(finding_of, users[mark]) if each not in (None, mark)} for mark in lost}

    @functools.lru_cache(maxsize=None)
    def all_above(mark):
        found, pending = set(), [mark]
        while pending:
            fresh = above[pending.pop()] - found
            found |= fresh
            pending += fresh
        return found

    @functools.lru_cache(maxsize=None)
    def tops_of(mark):
        """The findings at the upper end; its own when nothing lost uses it, or when a test or a handler still names one of them. A class and a
        function that use each other are one end, told at the first of them."""
        around = all_above(mark) | {mark}
        if any(lost[one].still for one in around):
            return [mark]
        return sorted({min(all_above(one) | {one}) for one in around if all(one in all_above(each) for each in all_above(one))})
    along = defaultdict(list)
    for mark, one in sorted(lost.items()):
        first, *others = tops_of(mark)
        if first != mark:
            along[first].append((one.definition, [lost[each].definition.name for each in others]))
    return [one._replace(along=tuple(along[mark])) for mark, one in lost.items() if tops_of(mark) == [mark]]


def shortened_files(files, removed):
    """The Python files, by their old paths, the branch took lines out of: only there a definition can have lost a use."""
    return [path for path in sorted(set(files.values()) - {None}) if path.endswith(".py") and not MIGRATION_FILE_PATTERN.search(path) and removed[path]]


def words_of_shortened(base, files, removed):
    """A name that stands in none of these files needs no search of the project: a branch that changes a program in another language removes hundreds."""
    return {word for path in shortened_files(files, removed) for word in NAME_PATTERN.findall(base.text(path))}


def candidates_of(base, head, names, asked, places, files, owners):
    """Definitions of these names a branch can leave behind; `asked`, `places` and `owners` ({name: the classes and modules of the
    program that define it}) are filled."""
    names = names - asked
    asked |= names
    defined = defined_names(head, names) if names else set()
    if not defined:
        return []
    places.update(head.places(defined))
    found = []
    before = [(path, base.mentions(path) or {}) for path in set(files.values()) - {None} if path.endswith(".py")]
    paths = set()
    for name in defined:
        if len(places[name]) > MAXIMUM_FILES_PER_NAME:
            continue
        reached = any(one.how == "import" or one.how in ("read", "except") and isinstance(one.node, ast.Attribute) or one.how == "parameter" and is_test_file(path)
                      for path, mentions in before for one in mentions.get(name, []) + mentions.get("*", []))
        paths.update(path for path, lines in defined[name].items() if path not in paths and not MIGRATION_FILE_PATTERN.search(path) and (
            path in files or reached and any(is_reachable_outside(head, path, line, text) for line, text in lines)))
    for path in sorted(paths):
        if head.tree(path) is not None:
            here = [one for one in definitions_in(head.tree(path), path) if one.name in defined]
            for one in here if not is_test_file(path) else ():
                owners[one.name].add((path, one.owner.name if one.owner is not None else ""))
            found += [one for one in here if not is_handed_over(one) and not (is_test_file(path) and is_collected(one)) and not head.is_offered(one)]
    return found


def is_reachable_outside(version, path, line, text):
    """By the text alone: false for a variable inside a function and for an attribute set on something else than self."""
    given = re.match(r"\s*(\w+)\.\w", text)
    if given and not re.match(r"\s*(async\s|def\s|class\s)", text):
        return given.group(1) in ("self", "cls")
    limit, lines = len(text) - len(text.lstrip()), version.text(path).split("\n") if text[:1].isspace() else []
    for above in reversed(lines[:line - 1]):
        depth = len(above) - len(above.lstrip())
        if depth >= limit or not above.strip() or above.lstrip().startswith("#"):
            continue
        head = re.match(r"\s*(class|def|async\s+def)\b", above)
        if head:
            return head.group(1) == "class"
        limit = depth + (above.lstrip()[0] in ")]}")       # the end of a head of several lines: its first line is as deep
        if limit == 0:
            break
    return True


def is_collected(definition):
    """The test runner finds it by its name."""
    return bool(re.match(r"test|Test|setUp|tearDown|pytest_", definition.name)) or definition.name.endswith(("Test", "Tests", "TestCase")) or (
        definition.kind in ("attribute", "method") and definition.owner is not None and bool(definition.owner.bases))


def is_error_class(definition):
    return definition.kind == "class" and any(re.search(r"(Error|Exception|Warning)$", name_at_end(base)) for base in definition.node.bases)


def files_left_behind(base, head, files):
    """Templates and static files the removed lines named and nothing names now."""
    gone = Counter()
    where = {}
    for hunk in base.diff_to(head):
        for number, line in enumerate(hunk.removed, hunk.old_first):
            for name in QUOTED_FILE_PATTERN.findall(line):
                gone[name] += 1
                where.setdefault(name, (hunk.old_path, number))
        for line in hunk.added:
            gone.subtract(QUOTED_FILE_PATTERN.findall(line))
    names = {name.lstrip("./") for name, count in gone.items() if count > 0 and where[name][0] and not TEXT_ONLY_PATTERN.search(where[name][0])}
    if not names:
        return []
    listing = (run_git(["ls-tree", "-r", "-z", "--name-only", head.commit]) if head.commit else run_git(["ls-files", "-z", "--cached", "--others", "--exclude-standard"])) or ""
    known = listing.split("\0")
    found = []
    for name in sorted(names):
        paths = [one for one in known if one.endswith("/" + name) and FOLDER_OF_NAMED_FILES.search(one)]
        if len(paths) != 1 or IMPLICIT_TEMPLATE_PATTERN.search(name) or is_skipped_path(paths[0]):
            continue
        stem = re.escape(name.rsplit("/", 1)[-1].rsplit(".", 1)[0])
        if len(stem) < 4 or any(one != paths[0] and not TEXT_ONLY_PATTERN.search(one) for one, _, _ in head.grep(r"\b" + stem + r"\b")):
            continue
        if any(re.search(shape + "$", paths[0].rpartition(".")[0]) for shape in shapes_of_names(head, paths[0].rpartition(".")[2])):
            continue
        origin = next(one for one in where if one.lstrip("./") == name)
        found.append(Lost(Definition(paths[0], 1, 1, name, "file", None, None), "file", where[origin], []))
    return found


def shapes_of_names(version, ending):
    """[pattern] of the file names the program puts together: f"detail_view_{view_name}.html", "servershell/%s.html" % name, name + ".html"."""
    found = set()
    for path, line, text in version.grep(r"""(\}|%s|%\(\w+\)s|\+ *f?["'])[^"' ]*\.""" + re.escape(ending) + r"""\b"""):
        if not path.endswith(".py"):
            continue
        is_template = bool(re.search(r"templ|render|include|extends", "\n".join(version.text(path).split("\n")[max(line - 3, 0):line]), re.IGNORECASE))       # another open(f"{name}.html", "w") writes a report
        text = re.sub(r"""["']\s*\+[^"']*\+\s*[rbfRBF]*["']""", "\0", text)
        for start in re.split(r"\." + re.escape(ending) + r"\b", PART_OF_A_NAME_PATTERN.sub("\0", text))[:-1]:
            before, _, name = re.sub(r"['\"]", "\"", start).rpartition("\"")
            if (is_template or re.search(r"\w", name)) and ("\0" in name or before.rstrip("rbfRBF").rstrip().endswith("+")):
                found.add(".*".join(map(re.escape, name.lstrip("./").split("\0"))))
    return found


def defined_names(version, names):
    """{name: {path: [(line, text)]}} of the names a def, a class or an assignment of a Python file binds."""
    found, wanted = defaultdict(lambda: defaultdict(list)), set(names)
    for path, line, text in version.grep_names(names, r"^\s*((async\s+)?def|class)\s+({0})\b|^\s*(\w+\.)?({0})\s*(:[^=]+)?=[^=]"):
        if path.endswith(".py"):
            for name in NAME_PATTERN.findall(text)[:3]:
                if name in wanted:
                    found[name][path].append((line, text))
    return found


def is_renamed(definition, path, tree, alias):
    """from its.module import name as other_name"""
    if definition.kind not in ("function", "class") or alias.name != definition.name or alias.asname in (None, alias.name):
        return False
    return any(isinstance(node, ast.ImportFrom) and any((one.lineno, one.name, one.asname) == (alias.lineno, alias.name, alias.asname) for one in node.names)
               and is_module_at(definition.path, module_asked(node, path)) for node in ast.walk(tree))


def module_asked(node, path):
    """(folder/module, True when the path is known from the root) of from ... import: the dots are followed from the folder of the file."""
    start = (node.module or "").replace(".", "/")
    if not node.level:
        return start, False
    folder = posixpath.dirname(path)
    for _ in range(node.level - 1):
        folder = posixpath.dirname(folder)
    return posixpath.join(folder, start).rstrip("/"), True


def is_module_at(path, asked):
    """An import without dots has to end like the path: the folder the program is started from is not known."""
    module, is_exact = asked
    own = path[:-len(".py")]
    own = own[:-len("/__init__")] if own.endswith("/__init__") else own
    return bool(module) and (own == module or not is_exact and own.endswith("/" + module))


def roots_of(path, module, here):
    """[the folder above the package of the file] when the import asks this same package: a folder below another package is not imported by its own name."""
    first, folder = module.split("/")[0], posixpath.dirname(path)
    while folder:
        above, _, name = folder.rpartition("/")
        if name == first and (above + "/__init__" if above else "__init__") not in here:
            return [above + "/" if above else ""] if folder + "/__init__" in here else []      # docker/run.py asks the library docker
        folder = above
    return []


def misses_a_module(version, path):
    """The file imports a module of the project that is not here (left out of git, kept in another repository): what that module uses nobody can see.
    An import that may fail, and a file that a build writes, say nothing."""
    tree = version.tree(path)
    if tree is None:
        return False
    here, names = version.modules(), version.module_names()
    may_fail = {id(one) for node in ast.walk(tree) if isinstance(node, ast.Try) for one in ast.walk(node)}
    for node in ast.walk(tree):
        if not isinstance(node, ast.ImportFrom) or id(node) in may_fail or GENERATED_MODULE_PATTERN.search(node.module or ""):
            continue
        module, is_exact = module_asked(node, path)
        if module and is_exact and module not in here or not is_exact and "/" in module and any(start + module not in here for start in roots_of(path, module, here)) \
                and not any(one.endswith("/" + module) for one in names.get(module.rpartition("/")[2], ())):     # another part of the package, under a root of its own
            return True
    return False


def may_come_from(definition, module):
    """from package import name may take it from a module of the package."""
    return module is None or module.split(".")[-1] in definition.path[:-len(".py")].split("/")


def uses_now(head, definition, places, dead, tested=()):
    """None: something uses the definition. Else (places of tests that still do, handlers of an error nobody raises, dead definitions that do).
    tested: (path, line) of the dead definitions tests still call: what those use, the tests use too."""
    tests, handlers, users, is_error = [], [], [], is_error_class(definition)
    if definition.owner is not None and is_exempt_from_unused(definition.path, definition.name):
        return None                         # getattr(self, "compare_" + name)
    for path in sorted(places, key=lambda one: (one != definition.path, is_test_file(one))):
        if not path.endswith((".py", ".pyi")):
            if TEXT_ONLY_PATTERN.search(path):
                continue
            return None
        found = head.mentions_of_asked(path, definition.name)
        if found is None:
            return None
        if path.endswith(".pyi") and any(one.how in ("define", "store") for one in found[0]):
            return None                     # a stub declares it: offered to the users of the package
        for mention in found[0]:
            if mention.how in ("define", "store", "parameter") or definition.kind in ("function", "class", "constant") and mention.how == "keyword":
                continue
            if mention.how == "read" and not can_mean(definition, path, mention, found[1]):
                continue
            # a class of the tests stands in for the one the program names
            if mention.how in ("read", "except") and isinstance(mention.node, ast.Attribute) and definition.owner is not None and head.is_another is not None \
                    and not is_test_file(definition.path) and head.is_another(definition, path, mention.node):
                continue
            if mention.how == "import" and not path.endswith("__init__.py") and not is_renamed(definition, path, head.tree(path), mention.node):
                continue                        # from x import name; under another name the file uses it without this word
            if path == definition.path and definition.line <= mention.line <= definition.end_line:
                continue                    # it calls itself
            around = [one for one in dead if one.path == path and one.line <= mention.line <= one.end_line]
            if around:
                users += around
                if not is_test_file(definition.path) and any((one.path, one.line) in tested for one in around):
                    tests.append((path, mention.line))
                continue
            if is_error and mention.how == "except":
                handlers.append((path, mention.line))
                continue
            if is_test_file(path) and not is_test_file(definition.path):
                tests.append((path, mention.line))
                continue
            return None
    return tests, handlers, users


def removed_uses(base, files, removed, names):
    """{name: [(path, mention, names the file imports)]} of the lines the branch removed."""
    found = {name: [] for name in names}
    for path in shortened_files(files, removed) if names else ():
        for name in names:
            mentions, imported = base.mentions_of_asked(path, name) or ((), ())
            found[name] += [(path, one, imported) for one in mentions if one.how in ("read", "except", "parameter")
                            and not removed[path].isdisjoint((one.line, getattr(one.node, "end_lineno", None)))]
    return found


def lost_use(base, head, definition, files, gone, dead, has_rivals):
    """(path, line) of a use on a line the branch removed, or of one inside a definition that is dead now; None when the definition
    is new or had none. has_rivals: other classes or modules define the name too, so the use has to be of this one for certain."""
    old_path = files.get(definition.path, definition.path)
    if old_path is None:
        return None
    if definition.path in files:            # the branch did not touch another file: the definition stood there
        old = base.mentions_of_asked(old_path, definition.name)
        if old is None or not any(one.how in ("define", "store") for one in old[0]):
            return None
    in_tests = is_test_file(definition.path)
    for path, one, imported in sorted(gone, key=lambda each: each[0] != old_path):
        if is_test_file(path) and not in_tests:
            continue
        is_use = one.how == "read" or one.how == "except" and not is_error_class(definition)
        if (is_use and can_mean(definition, path, one, imported) and not is_of_another_class(base, head, definition, path, one, files)
                or in_tests and one.how == "parameter") and not inside_own(base, old_path, path, one, definition) \
                and not (has_rivals and not is_certainly(definition, base, old_path, path, one)):
            return path, one.line
    for user in dead:
        mentions, imported = head.mentions_of_asked(user.path, definition.name) or ((), ())
        for one in mentions:
            if one.how == "read" and user.line <= one.line <= user.end_line and can_mean(definition, user.path, one, imported) and not (
                    has_rivals and not is_certainly(definition, head, definition.path, user.path, one)):
                return user.path, one.line
    return None


def is_of_another_class(base, head, definition, path, mention, files):
    """self.name in a class that neither extends the owner of the definition nor is extended by it: a method of a library with the same name."""
    receiver = mention.node.value if isinstance(mention.node, ast.Attribute) else None
    if definition.owner is None or head.is_another_class is None or not isinstance(receiver, ast.Name) or receiver.id not in ("self", "cls"):
        return False
    around = [one for one in definitions_in(base.tree(path), path) if one.kind == "class" and one.line <= mention.line <= one.end_line]
    return bool(around) and around[-1].name != definition.owner.name and head.is_another_class(
        definition, next((new for new, old in files.items() if old == path), path), around[-1].name)


def is_certainly(definition, version, own_path, path, mention):
    """The use is of this definition and not of another one with the same name: self.name in its class or a class below, Owner.name,
    Owner().name; a name imported from its module, or read in it."""
    node = mention.node
    receiver = node.value if isinstance(node, ast.Attribute) else None
    if definition.owner is not None:
        name = name_at_end(receiver) if isinstance(receiver, (ast.Name, ast.Call)) else ""
        if name not in ("self", "cls", "super"):
            return name == definition.owner.name
        around = [one for one in definitions_in(version.tree(path), path) if one.kind == "class" and one.line <= mention.line <= one.end_line]
        return any(one.name == name or name in [name_at_end(base) for base in one.node.bases] for one in around for name in [definition.owner.name])
    parts = own_path[:-3].split("/")
    module = parts[-2] if parts[-1] == "__init__" and len(parts) > 1 else parts[-1]
    if receiver is not None:
        return isinstance(receiver, ast.Name) and receiver.id == module
    sources = [one.module or "" for one in ast.walk(version.tree(path)) if isinstance(one, ast.ImportFrom) and any(each.name == definition.name for each in one.names)]
    return any(one.split(".")[-1] == module for one in sources) if sources else path == own_path


def inside_own(base, old_path, path, mention, definition):
    """The use stands in the definition itself (a recursion)."""
    return path == old_path and any(one.name == definition.name and one.kind == definition.kind and one.line <= mention.line <= one.end_line
                                    for one in definitions_in(base.tree(path), path))


# ---- a branch inside a function that a constant closes ------------------------------------------------------------------

FOR_NOW = re.compile(r"\b(?:todo|fixme|for now|temporar\w*|hard-?coded|revisit|placeholder|toggle|switch|set (?:to|this)|change (?:to|this)|until|not yet|disabled?|enable)\b", re.IGNORECASE)
Closed = namedtuple("Closed", "path line end_line function node test answer name value set_at others")


PLACEHOLDER = re.compile(r"\{\{.*\}\}|\{%.*%\}|\$\{\w+\}|<%.*%>")


def is_for_now(path, function, name, line):
    """Somebody changes the line to get the other branch: a comment beside it says it is for now, or the function keeps another value of the name commented out."""
    rows = (read_text(path) or "").split("\n")
    beside = [row.partition("#")[2] for row in rows[line - 1:line + (2 if rows[line - 1].rstrip().endswith("(") else 0)]]
    above = line - 2
    while above >= 0 and rows[above].strip().startswith("#"):
        beside.append(rows[above])
        above -= 1
    other = re.compile(r"\s*#\s*{}\s*=[^=]".format(re.escape(name)))
    if any(re.search(r"\b(?:change|set|put|turn|flip)\s+{}\b".format(re.escape(name)), text, re.IGNORECASE) for text in beside):
        return True                         # Change smaller to 0 to go back to the old tables
    return bool(beside[0].strip()) or any(FOR_NOW.search(text) for text in beside) or any(map(other.match, rows[function.lineno - 1:function.end_lineno]))


def is_misspelled(function, name):
    """The function gives a value to the same name in other letters (is_done, isDone): the condition was meant to see it, its branch is not left over."""
    plain = name.lower().replace("_", "")
    return any(isinstance(one, ast.Name) and isinstance(one.ctx, ast.Store) and one.id != name and one.id.lower().replace("_", "") == plain for one in ast.walk(function))


def other_values(module, function, node, name, line):
    """Lines between the constant and the question that give the name another value: found = True; return row. No way from there comes to the question."""
    rows = {}
    for one in ast.walk(function):
        if isinstance(one, ast.Name) and one.id == name and isinstance(one.ctx, ast.Store) and line <= one.lineno < node.lineno:
            above = module.parent.get(id(one))
            is_constant = isinstance(above, ast.Assign) and isinstance(above.value, ast.Constant)
            rows[one.lineno] = repr(above.value.value) if is_constant else None          # the same constant again changes nothing
    return tuple(sorted(at for at, value in rows.items() if value is None or value != rows.get(line)))


def is_in_a_handler(module, function, node):
    above = module.parent.get(id(node))
    while above is not None and above is not function:
        if isinstance(above, ast.ExceptHandler):
            return True
        above = module.parent.get(id(above))
    return False


def closed_branches(module, lines=None):
    """[Closed]: conditions on a local name that has one constant value on every way there: legacy_mode = False ... if legacy_mode.
    module: flow.api.Module. A value a loop, a handler or a nested function can change is left out by the engine."""
    found = []
    if TEACHING_PATH_PATTERN.search(module.path) or EXAMPLE_COPY_PATH_PATTERN.search(module.path):
        return found                        # logged_in = True  # try the other one: a lesson
    for function in module.functions:
        nodes = module.scope_nodes(function, ast.If, ast.IfExp)
        if not nodes:
            continue
        try:
            flow = module.flow(function, hidden=False)
        except FlowTooLarge:
            continue
        for node in nodes:
            if flow.reachable(node.test):
                one = _closed(module, function, flow, node, lines)
                if one is not None:
                    found.append(one)
    return found


def _closed(module, function, flow, node, lines):
    given, first = [], None
    for name in [part for part in ast.walk(node.test) if isinstance(part, ast.Name) and isinstance(part.ctx, ast.Load)]:
        definitions = flow.definitions(name)
        if not definitions or name.id in flow.open_names() or any(one.kind != "assign" or not isinstance(one.value, ast.Constant) or not isinstance(
                one.statement, ast.Assign) for one in definitions) or len({one.value.value for one in definitions}) != 1:
            continue
        value = definitions[0].value
        if name.id.isupper() or not always_after(flow, [one.value for one in definitions], node.test):
            continue                        # DEBUG = False: a switch set by hand; or a way past the value, where the name has none at all
        if value.value is None:
            continue                        # a type checker sees a name that is only ever None
        if isinstance(value.value, str) and PLACEHOLDER.search(value.value):
            continue                        # license = "{{ project.license }}": a template, the program that is made of it has another value there
        given.append((ast.Compare(left=ast.Name(id=name.id, ctx=ast.Load()), ops=[ast.Eq()], comparators=[value]), True))
        first = first or (name.id, value.value, definitions[0].line)
    if not given or lines is not None and node.lineno not in lines and first[2] not in lines:
        return None
    answer = verdict(node.test, given)
    if answer is None or verdict(node.test) is not None or is_in_a_row(module, node) or is_for_now(module.path, function, first[0], first[2]):
        return None
    if is_misspelled(function, first[0]):
        return None
    others = other_values(module, function, node, first[0], first[2])
    if others and is_in_a_handler(module, function, node):
        return None                         # accepted = True; the with around it fails at its end: the handler sees the new value
    return Closed(module.path, node.lineno, node.end_lineno, function, node, node.test, answer, *first, others)
