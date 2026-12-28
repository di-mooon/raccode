"""What breaks when the advice of a finding is followed to the letter (a module of clones/api.py): a check of
access only one side has, another exception, another signature, a transaction, a module that cannot be imported from there.
Asked for the findings that are told, after they were chosen and weighed: it changes their text only."""
import ast
import collections
import os
import re

from raccode.clones.python import iterate_units
from raccode.clones.report import CORE, SHOWN_TEXT, place_of, shown_block, signature_of
from raccode.clones.tree import Step

SHOWN_RISKS = 3
NOTE_WORDS = 32   # more than that nobody reads: the first risk is always told
SHOWN_NAMES = 2
ASKED_COPIES = 5   # further copies that are compared with the kept one: one of them can have lines of its own
ASKED_MODULES = 500   # so many modules are read to see what comes with an import
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
ACCESS_PATTERN = re.compile(
    r"(^|_)(log(in|ged_in)|perms?|permissions?|authenticated|authori[sz]e[dr]?|staff|superuser|admins?|owners?|owned|ownership|"
    r"forbidden|unauthori[sz]ed|denied|access|roles?|csrf|verified)(_|$)")
ACCESS_CALL_PATTERN = re.compile(r"^_?(check|has|have|require|requires|verify|ensure|assert|can|is|may|validate|test|enforce|raise)_")
USER_PATTERN = re.compile(r"(^|\.)(current_user|request_user|(request|req|info\.context|context|g|self)\.user)(\.(id|pk|username|email))?$")
QUERY_CALLS = {"filter", "get", "exclude", "get_object_or_404", "get_list_or_404", "Q", "filter_by", "get_or_create", "aget", "where"}
LOCK_PATTERN = re.compile(r"(^|_)(atomic|r?lock|mutex|semaphore|transaction|savepoint|begin|begin_nested)(_|$)")
LOCK_CALLS = {"select_for_update", "on_commit", "commit", "rollback", "acquire", "savepoint", "with_for_update"}
# a function with one of these decorators, or of a command, is called by its name from outside the code
OUTSIDE_PATTERN = re.compile(r"(^|_)(task|receiver|hookimpl|hook|listener|subscribe|callback|command|cli|event|on|handler)(_|$)")
STATUS_PATTERN = re.compile(r"HTTP_(\d{3})_|^(\d{3})$")
RESPONSE_PATTERN = re.compile(r"^(HttpResponse(?!Redirect)\w+|HTTP\w*Error|HTTP(Bad|Not|Forbidden|Conflict)\w*)$")
FRAMEWORKS = {"django", "rest_framework", "celery", "flask", "fastapi", "sqlalchemy", "starlette", "pyramid", "tornado", "aiohttp"}
SETTINGS_PATTERN = re.compile(r"(^|/)(settings|config/settings)(/|\.py$|_)|(^|/)\w*settings\.py$")
ACCESS_FIELDS = ("permission_classes", "authentication_classes", "permission_required", "required_scopes", "raise_exception")
ACCESS_METHODS = {"get_permissions": "permission_classes", "get_authenticators": "authentication_classes", "get_permission_required": "permission_required"}
# where the module stands: a lower one does not import a higher one
LAYERS = {name: layer for layer, names in enumerate((
    ("models", "utils", "util", "helpers", "lib", "libs", "core", "common", "constants", "settings", "config", "db", "domain"),
    ("services", "service", "selectors", "tasks", "managers", "repositories", "clients"),
    ("views", "viewsets", "routers", "routes", "endpoints", "controllers", "admin", "commands", "management", "urls", "handlers"),
    ("tests", "test", "conftest"))) for name in names}


# ---- names ----
def snake(name):
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).lower()


def last_name(node):
    """atomic for transaction.atomic, transaction.atomic(...) and atomic"""
    node = node.func if isinstance(node, ast.Call) else node
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else ""


def short(node):
    text = " ".join(ast.unparse(node).split())
    return text if isinstance(node, ast.Name) or len(text) <= SHOWN_TEXT else text[:SHOWN_TEXT - 3] + "..."


def joined(names):
    names = list(names)
    return " and ".join(names[:SHOWN_NAMES]) + (" and {} more".format(len(names) - SHOWN_NAMES) if len(names) > SHOWN_NAMES else "")


def is_user(node):
    return isinstance(node, (ast.Name, ast.Attribute)) and bool(USER_PATTERN.search(ast.unparse(node)))


def is_access_name(name):
    return bool(ACCESS_PATTERN.search(snake(name)))


# ---- what stands in the lines ----
class Facts:
    """What a function (lines: these lines of it) does that must not get lost or come along unseen. Each is a dict: what is
    compared -> how it is shown."""

    def __init__(self, node, lines=None, is_called=False):
        """is_called: by its name, so the framework does not look at its parameters."""
        self.access, self.raised, self.caught, self.status, self.locks, self.unpacked = {}, {}, {}, {}, {}, {}
        if lines is None:
            self.read_signature(node, is_called)
        for statement in node.body:
            for inner in ast.walk(statement):
                line = getattr(inner, "lineno", None)
                if line is None or lines is None or lines[0] <= line <= lines[1]:
                    self.read(inner)

    def read_signature(self, node, is_called):
        for decorator in node.decorator_list:
            name = last_name(decorator)
            if is_access_name(name) or name in ACCESS_FIELDS:
                self.access[ast.dump(decorator)] = "@" + short(decorator)
            elif LOCK_PATTERN.search(snake(name)):
                self.locks[name] = "@" + short(decorator)
        arguments = node.args
        for default in (*arguments.defaults, *filter(None, arguments.kw_defaults)):
            if not is_called and last_name(default) in ("Depends", "Security") and isinstance(default, ast.Call) and default.args \
                    and (is_access_name(last_name(default.args[0])) or "user" in snake(last_name(default.args[0]))):
                self.access[last_name(default.args[0])] = short(default)

    def read(self, node):
        if isinstance(node, ast.Call):
            self.read_call(node)
        elif isinstance(node, ast.Attribute):
            if isinstance(node.ctx, ast.Load) and node.attr.startswith("is_") and is_access_name(node.attr):
                self.access[node.attr] = node.attr
        elif isinstance(node, ast.Compare):
            sides = [node.left, *node.comparators]
            if any(map(is_user, sides)) and not any(isinstance(side, ast.Constant) for side in sides):
                self.access["user"] = short(node)
        elif isinstance(node, ast.Raise) and node.exc is not None:
            name = last_name(node.exc)
            if name[:1].isupper():
                (self.access if is_access_name(name) else self.raised)[name] = name
        elif isinstance(node, ast.ExceptHandler):
            types = node.type.elts if isinstance(node.type, ast.Tuple) else [node.type] if node.type is not None else []
            self.caught.update({last_name(item): last_name(item) for item in types if last_name(item)} if node.type is not None else {"": "every error"})
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                name = last_name(item.context_expr)
                if LOCK_PATTERN.search(snake(name)):
                    self.locks[name] = short(item.context_expr)
        elif isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values):
                if key is None and isinstance(value, ast.Name):
                    self.unpacked[value.id] = "a dict"

    def read_call(self, node):
        name = last_name(node)
        if is_access_name(name) and ACCESS_CALL_PATTERN.search(snake(name)):
            self.access[name] = name + "()"
        if name in LOCK_CALLS:
            self.locks[name] = name + "()"
        if name in QUERY_CALLS:
            for keyword in node.keywords:
                if keyword.arg and is_user(keyword.value):
                    self.access["user"] = "{}={}".format(keyword.arg, short(keyword.value))
        if RESPONSE_PATTERN.search(name):
            self.status[name] = name
        for keyword in node.keywords:
            if keyword.arg in ("status", "status_code"):
                found = STATUS_PATTERN.search(last_name(keyword.value) or str(getattr(keyword.value, "value", "")))
                if found and (found[1] or found[2]) >= "400":
                    self.status[found[1] or found[2]] = "status " + (found[1] or found[2])
            elif keyword.arg is None and isinstance(keyword.value, ast.Name):
                self.unpacked[keyword.value.id] = "the call of {}()".format(name)


def function_of(entry):
    """The node of a function, None when it is not found or not Python."""
    tree = CORE.parsed_repository_file(entry.file) if entry.file.endswith(".py") and entry.kind != "class" else None
    if tree is None:
        return None
    return next((node for node, name, _, _ in iterate_units(tree) if name == entry.name and entry.line == min(
        [node.lineno, *[decorator.lineno for decorator in node.decorator_list]])), None)


def class_of(file_path, name):
    tree = CORE.parsed_repository_file(file_path) if file_path.endswith(".py") else None
    return next((node for node in ast.walk(tree) if isinstance(node, ast.ClassDef) and node.name == name.rsplit(".", 1)[-1]),
                None) if tree is not None else None


def class_access(node):
    """{field or mixin: its text} of the checks of access a class declares, by a field or by the method that is asked in its place."""
    found = {base: base for base in map(last_name, node.bases) if base.endswith("Mixin") and is_access_name(base.replace("ModelAdmin", ""))}   # a part of an admin page checks nobody
    for item in node.body:
        targets = item.targets if isinstance(item, ast.Assign) else [item.target] if isinstance(item, ast.AnnAssign) else []
        for target in targets:
            if isinstance(target, ast.Name) and target.id in ACCESS_FIELDS and item.value is not None:
                found[target.id] = "{} = {}".format(target.id, short(item.value))
    methods = {getattr(item, "name", None) for item in node.body} & ACCESS_METHODS.keys()
    return {**found, **{ACCESS_METHODS[name]: "a {}() of its own".format(name) for name in sorted(methods)}}   # the method answers, whatever the field says


def access_with_bases(place, hierarchy):
    """{field or mixin: (its text, the base class it comes from or "")} of a class; the nearest class that sets a field decides."""
    found = {}
    for step in (place, *hierarchy.ancestors(*place)):
        node = class_of(*step)
        for name, text in (class_access(node) if node is not None else {}).items():
            found.setdefault(name, (text, "" if step == place else step[1]))
    return found


# ---- the risks of two functions ----
def differing(own, other):
    """Texts of what only one of two dicts has: (only own, only other)."""
    return [text for key, text in own.items() if key not in other], [text for key, text in other.items() if key not in own]


def with_checks_outside(inside, whole):
    """The checks of two parts of functions: what one part has and the other one has not can stand above or below it, or
    another check there."""
    own, other = ({key: text for key, text in inside[side].items() if key not in whole[1 - side]} for side in (0, 1))
    if bool(own) != bool(other):
        own, other = (facts or {key: text for key, text in whole[side].items() if key not in whole[1 - side]}
                      for side, facts in enumerate((own, other)))
    return own, other


class Risks:
    """The sentences for one finding, the gravest first: (order, kind, sentence)."""

    def __init__(self, index, finding):
        self.index, self.finding, self.found, self.place = index, finding, {}, ""
        self.catching = {}   # what only one side of a pair catches -> the functions that do

    def add(self, order, kind, sentence):
        self.found.setdefault(kind, (order, sentence))

    def one_sided(self, order, kind, verb, own, other, names):
        """only X checks A / X checks A, Y checks B"""
        only_own, only_other = differing(own, other)
        if only_own and only_other:
            self.add(order, kind, "{} {} {}, {} {}".format(names[0], verb, joined(only_own), names[1], joined(only_other)))
        elif only_own or only_other:
            name, missing = names if only_own else reversed(names)
            self.add(order, kind, "only {} {} {}{}".format(name, verb, joined(only_own or only_other), (
                ": decide first whether {} needs it too".format(missing) if kind == "access" else "")))

    def of_functions(self, own, other, lines, holes):
        nodes = function_of(own), function_of(other)
        if None in nodes:
            return
        names = names_of(own, other)
        facts = [Facts(node, span) for node, span in zip(nodes, lines)]
        access = [fact.access for fact in facts]
        if lines != (None, None):
            access = with_checks_outside(access, [Facts(node).access for node in nodes])
        self.one_sided(0, "access", "checks", *access, names)
        if "access" not in self.found:
            self.of_helpers(own, other, holes)
        self.one_sided(1, "lock", "uses", facts[0].locks, facts[1].locks, names)
        self.one_sided(3, "raised", "raises", facts[0].raised, facts[1].raised, names)
        self.of_caught(own, other, [fact.caught for fact in facts], names)
        if facts[0].status and facts[1].status:
            self.one_sided(3, "status", "returns", facts[0].status, facts[1].status, names)
        for name in sorted(facts[0].unpacked.keys() & facts[1].unpacked.keys()):
            places = [fact.unpacked[name] for fact in facts]
            if places[0] != places[1] and "a dict" in places:
                self.add(2, "unpacked", "{} puts **{} into {}, {} into {}".format(names[0], name, places[0], names[1], places[1]))
        if lines == (None, None):
            self.of_signatures(own, other, nodes, names)
            self.of_decorators(nodes, names)

    def of_caught(self, own, other, facts, names):
        """Of a module or a class that is copied several pairs may differ in the same error, others in another one."""
        only_own, only_other = differing(*facts)
        if only_own and only_other:
            self.one_sided(3, ("caught", names), "catches", *facts, names)
        elif only_own or only_other:
            entry = own if only_own else other
            kind = "caught", entry.file, tuple(only_own or only_other)
            sharing = self.catching.setdefault(kind, [])
            sharing.append(entry.name if own.file == other.file else entry.short_name)
            who = "{} of {} catch".format(joined(sharing), entry.file) if len(sharing) > 1 else "{} catches".format(names[0 if only_own else 1])
            self.found[kind] = (3, "only {} {}".format(who, joined(kind[2])))

    def of_decorators(self, nodes, names):
        """Others than the ones for access and transactions: a retry, a cache, a task."""
        own, other = ({last_name(decorator): "@" + last_name(decorator) for decorator in node.decorator_list if not (
            is_access_name(last_name(decorator)) or LOCK_PATTERN.search(snake(last_name(decorator))))} for node in nodes)
        if bool(own) != bool(other) or own and other and own.keys() < other.keys() or other.keys() < own.keys():
            self.one_sided(2, "decorator", "has", own, other, names)

    def of_signatures(self, own, other, nodes, names):
        defaults = [defaults_of(node) for node in nodes]
        for name in defaults[0]:
            if name in defaults[1] and ast.dump(defaults[0][name]) != ast.dump(defaults[1][name]) and not isinstance(defaults[0][name], ast.Call):
                self.add(2, "default", "{} is {} by default in {}, {} in {}".format(
                    name, short(defaults[0][name]), names[0], short(defaults[1][name]), names[1]))
        orders = [[item.arg for item in (*node.args.posonlyargs, *node.args.args)] for node in nodes]
        common = [[name for name in order if name in orders[1 - side]] for side, order in enumerate(orders)]
        if common[0] != common[1]:
            self.add(2, "order", "their parameters stand in another order")
        outside = [name for name, entry, node in zip(names, (own, other), nodes) if is_called_from_outside(entry, node)]
        if outside and signature_of(nodes[0]) != signature_of(nodes[1]):
            self.add(2, "outside", "{} {} called from outside by name: keep name and parameters".format(
                " and ".join(outside), "is" if len(outside) == 1 else "are"))

    def of_helpers(self, own, other, holes):
        """Both call a function of their own in the same place, and only one of the two functions checks who asks."""
        for hole in holes:
            called, kinds = [called_name(node) for node in (hole.own, hole.other)], [kind_called(node) for node in (hole.own, hole.other)]
            if None in called or called[0] == called[1] and hole.own.kind != "bound":
                continue
            entries = [self.definition(name, entry.file, kind) for name, kind, entry in zip(called, kinds, (own, other))]
            nodes = [entry and function_of(entry) for entry in entries]
            if None in nodes or nodes[0] is nodes[1]:
                continue
            facts = [Facts(node, is_called=True).access for node in nodes]
            if bool(facts[0]) != bool(facts[1]):
                self.one_sided(0, "access", "checks", *facts, ["{}()".format(name) if called[0] != called[1] else "{} of {}".format(
                    name, os.path.basename(entry.file)) for name, entry in zip(called, entries)])
                return

    def definition(self, name, file_path, kind):
        """The function of the project a name stands for in this file: its own one, the only one, the only imported one. What
        is called on an object (kind method) is never the function of that name in the file."""
        entries = [entry for entry in by_short_name(self.index).get(name, ()) if entry.kind == kind and not entry.is_nested]
        for known in ([entry for entry in entries if entry.file == file_path], entries,
                      [entry for entry in entries if CORE.imports_file(file_path, entry.file)]):
            if len(known) == 1:
                return known[0]
        return None

    def of_classes(self, own_place, other_place, is_one_class, hierarchy):
        """Two methods in a mixin keep the checks of their classes, two classes that become one do not. What a base class checks is not seen at the class itself."""
        if None in (class_of(*own_place), class_of(*other_place)):
            return
        own, other = (access_with_bases(place, hierarchy) for place in (own_place, other_place))
        unlike = [name for name in {**own, **other} if own.get(name, ("",))[0] != other.get(name, ("",))[0]]
        if not unlike or not is_one_class and bool(own) == bool(other) and not any(side.get(name, ("", ""))[1] for name in unlike for side in (own, other)):
            return      # what both classes write themselves is seen there and stays there
        own_name, other_name = own_place[1], other_place[1]
        if own_name == other_name:
            own_name, other_name = ("{} of {}".format(name, path) for path, name in (own_place, other_place))
        own, other = ({name: "{} (from {})".format(text, base) if base else text for name, (text, base) in side.items()} for side in (own, other))
        if own.keys() == other.keys():
            self.add(0, "access", "{} has {}, {} has {}".format(own_name, own[unlike[0]], other_name, other[unlike[0]]))
        else:
            self.one_sided(0, "access", "has", own, other, (own_name, other_name))

    def of_modules(self, own_file, other_file, fix):
        """The advice makes this file import the other one, or both a new one: what comes along?"""
        if own_file == other_file or not own_file.endswith(".py"):
            return
        is_call = fix.startswith(("call ", "give ", "import "))
        reached = reached_modules(self.index, other_file) if is_call or self.finding.code == "DUPLICATE_CLASS" else None
        if is_call:
            if own_file in reached.files:
                hop = reached.through[own_file]
                self.place = "{} imports this module".format(other_file) if hop == own_file else "{} loads this module through {}".format(other_file, hop)
            elif SETTINGS_PATTERN.search(own_file) and (reached.packages & FRAMEWORKS or reached.has_models):
                self.place = "{} loads {} and this file is settings, which run before them".format(
                    other_file, "models" if reached.has_models else sorted(reached.packages & FRAMEWORKS)[0])
            elif layer_of(own_file) < layer_of(other_file) and layer_of(other_file) >= 2:
                self.place = "{} is in a higher layer than this module".format(other_file)
            elif not reached.is_all_read:
                self.place = "{} loads more than {} modules, whether this one is among them was not read".format(other_file, ASKED_MODULES)
        elif reached is not None:
            own = reached_modules(self.index, own_file)
            packages = own.packages & FRAMEWORKS, reached.packages & FRAMEWORKS
            if own.is_all_read and reached.is_all_read and bool(packages[0]) != bool(packages[1]):
                plain, bound = (own_file, other_file) if packages[1] else (other_file, own_file)
                self.add(1, "framework", "{} works without {}, {} needs it: the shared module must not import it".format(
                    plain, sorted(packages[0] or packages[1])[0], bound))

    def of_copies(self, compare):
        """One of the further copies has statements the kept one has not: the message is about two of them only."""
        kept, extra = self.finding.pair.other, []
        for copy in self.finding.copies[:ASKED_COPIES] if self.finding.code == "DUPLICATE_FUNCTION" else ():
            if copy.kind == "class" or kept.kind == "class":
                continue
            holes = [hole.own for hole in compare(self.index, copy, kept).match.holes if hole.other is None and isinstance(hole.own, Step)]
            holes = [step for step in holes if says_what_it_does(step)]
            if holes:
                extra.append((copy, max(holes, key=lambda step: step.end_line - step.line)))
        if extra:
            copy, step = extra[0]
            self.add(2, "copy", "only {} ({}) has {}".format(copy.short_name, place_of(copy), shown_block(step)))

    def sentences(self):
        told, words = [], 0
        for sentence in [*([self.place] if self.place else []), *(
                sentence for _, sentence in sorted(self.found.values(), key=lambda item: item[0]))][:SHOWN_RISKS]:
            words += len(sentence.split())
            if not told or words <= NOTE_WORDS:
                told.append(sentence)
        return told


def says_what_it_does(step):
    """Lines worth a sentence: more than one of them, or one that raises or writes something."""
    text = shown_block(step)
    return "(" in text and (step.end_line > step.line or "raises " in text or "writes " in text)


def names_of(own, other):
    """The names to tell the two apart, short when that is enough."""
    if own.short_name != other.short_name:
        return own.short_name, other.short_name
    if own.name != other.name:
        return own.name, other.name
    return "this {}".format(own.short_name), "that of {}".format(other.file)


def called_name(node):
    while node is not None and node.kind == "call" and node.kids:
        node = node.kids[0]
    return node.value if node is not None and node.kind in ("global", "attr", "bound", "field") and isinstance(node.value, str) else None


def kind_called(node):
    while node is not None and node.kind == "call" and node.kids:
        node = node.kids[0]
    return "method" if node is not None and node.kind == "attr" else "function"


def by_short_name(index):
    if not hasattr(index, "functions_by_name"):
        index.functions_by_name = collections.defaultdict(list)
        for entry in index.entries:
            if entry.kind != "class":
                index.functions_by_name[entry.short_name].append(entry)
    return index.functions_by_name


def defaults_of(node):
    arguments = node.args
    positional = [*arguments.posonlyargs, *arguments.args]
    found = dict(zip([item.arg for item in positional[len(positional) - len(arguments.defaults):]], arguments.defaults))
    found.update({item.arg: value for item, value in zip(arguments.kwonlyargs, arguments.kw_defaults) if value is not None})
    return found


def is_called_from_outside(entry, node):
    return any(OUTSIDE_PATTERN.search(snake(last_name(decorator))) for decorator in node.decorator_list) \
        or "/management/commands/" in "/" + entry.file and entry.short_name in ("handle", "add_arguments")


# ---- modules ----
Reached = collections.namedtuple("Reached", "files packages has_models is_all_read through")


def layer_of(file_path):
    """The highest one its path names: routers/models.py is a router. The middle for a path that says nothing."""
    return max((LAYERS[part] for part in file_path[:-3].split("/") if part in LAYERS), default=1)


def files_by_stem(index):
    if not hasattr(index, "files_by_last_name"):
        index.files_by_last_name = collections.defaultdict(list)
        for path in index.entries_by_file:
            index.files_by_last_name[CORE.file_stem(path).rsplit("/", 1)[-1]].append(path)
    return index.files_by_last_name


def packages_of(file_path):
    """The packages a module imports when it loads."""
    tree, found = CORE.parsed_repository_file(file_path), set()
    for node in CORE.load_time_nodes(tree) if tree is not None else ():
        if isinstance(node, ast.Import):
            found.update(item.name.split(".")[0] for item in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            found.add(node.module.split(".")[0])
    return found


def reached_modules(index, file_path):
    """What is loaded with this module: files of the project (without itself), packages, whether one of them has models.
    is_all_read: no more than the limit of modules stood behind it. through: by file, the module this one itself imports to get there."""
    known, packages_by_file = (index.__dict__.setdefault(name, {}) for name in ("reached_modules", "packages_by_file"))
    if file_path not in known:
        files, pending, packages, has_models, through = {file_path}, [file_path], set(), False, {}
        while pending and len(files) <= ASKED_MODULES:
            path = pending.pop(0)
            if path not in packages_by_file:
                packages_by_file[path] = packages_of(path)
            packages |= packages_by_file[path]
            has_models = has_models or CORE.file_stem(path).rsplit("/", 1)[-1] == "models" or "/models/" in path
            for stem in sorted(CORE.load_module_file_stems(path)):   # a set: the limit must cut at the same place in every run
                for found in files_by_stem(index).get(stem.rsplit("/", 1)[-1], ()):
                    if found not in files and (CORE.file_stem(found) == stem or CORE.file_stem(found).endswith("/" + stem)):
                        files.add(found)
                        through[found] = through.get(path, found)
                        pending.append(found)
        known[file_path] = Reached(files - {file_path}, packages, has_models, not pending, through)
    return known[file_path]


def neutral_place(own_file, other_file):
    """The nearest folder of both files."""
    folder = os.path.commonpath([os.path.dirname(own_file) or ".", os.path.dirname(other_file) or "."]) \
        if os.path.dirname(own_file) and os.path.dirname(other_file) else ""
    return "a new module{} that imports neither".format(" in {}/".format(folder) if folder and folder != "." else "")


# ---- the text ----
def has_own_block(holes):
    return any((hole.own is None or hole.other is None) and isinstance(hole.own or hole.other, Step) for hole in holes)


def safe_fix(finding, place, base):
    """Join what is equal, leave where it is what only one side has: right whatever differs."""
    own, other = finding.pair.own, finding.pair.other
    if finding.sub_rule == "override":
        return finding.fix
    if finding.fix.startswith(("move it ", "move the work ", "move the body ", "move these lines ")):
        return finding.fix + "; what only one side has stays there"   # says where to and why there
    where = " in " + neutral_place(own.file, other.file) if place else ""
    if finding.sub_rule == "module-copy":
        return "keep what is equal once{}, import it in both; what only one side has stays in its module".format(where or " in one module")
    parameter = ", with a parameter for what differs" if any(
        (pair.match.region or pair.match).holes if finding.code == "DUPLICATE_BLOCK" else pair.match.holes for pair in finding.parts) else ""
    if finding.code == "DUPLICATE_CLASS":
        return "move the equal methods to a base class or mixin of both{}{}; what only one side has stays in its class".format(base, parameter)
    if own.kind == other.kind == "method" and (own.file, own.owner) != (other.file, other.owner) and finding.code != "DUPLICATE_BLOCK":
        return "make one method for the equal lines in a base class or mixin of both{}{}; what only one side has stays in its class".format(
            base, parameter)
    return "make one function for the equal lines{}{}, call it in both places; what only one side has stays there".format(where, parameter)


def add_risks(index, hierarchy, findings, compare):
    """Tells in each finding what its advice would break, and makes the advice safe. compare: of two functions their pair
    with its template."""
    for finding in findings:
        if finding.sub_rule == "separate-packages":
            continue   # to change both together breaks nothing
        risks = Risks(index, finding)
        own, other = finding.pair.own, finding.pair.other
        for pair in finding.parts:
            if pair.own.kind == "class":
                continue
            region = pair.match.region
            is_part = finding.code == "DUPLICATE_BLOCK" and region is not None
            lines = (region.own_lines, region.other_lines) if is_part else (None, None)
            risks.of_functions(pair.own, pair.other, lines, region.holes if is_part else pair.match.holes)
        if finding.code == "DUPLICATE_CLASS":
            risks.of_classes((own.file, finding.names[0]), (other.file, finding.names[1]), finding.fix.startswith("keep one"), hierarchy)
        elif own.kind == other.kind == "method" and own.owner != other.owner and finding.code == "DUPLICATE_FUNCTION" and finding.sub_rule != "override":
            risks.of_classes((own.file, own.owner), (other.file, other.owner), False, hierarchy)
        if finding.sub_rule != "override":
            risks.of_modules(own.file, other.file, finding.fix)
        risks.of_copies(compare)
        sentences = risks.sentences()
        # of a part of a function part_advice has asked it already
        has_block = finding.code != "DUPLICATE_BLOCK" and finding.sub_rule != "module-copy" and any(
            has_own_block(pair.match.holes) for pair in finding.parts if pair.own.kind != "class")
        if sentences:
            finding.add_note(" Careful: {}.".format("; ".join(sentences)))
        if sentences or has_block:
            base = re.search(r" \(both extend [^)]*\)", finding.fix)
            finding.fix = safe_fix(finding, risks.place, base[0] if base else "")
