"""Guards for a case that cannot come: an if around a loop over the same thing, a default for a value that is always there.

    for again in NeedlessGuards(validated).checks("app/views.py"): ...      # rules.already_there.Again, kind "loop" or "default" """
import collections
import re

from raccode.core import MIGRATION_FILE_PATTERN, finding_rule_id, is_test_file
from raccode.flow import api as flow_module
from raccode.flow.api import FUNCTIONS as FUNCTION_KINDS, FlowTooLarge, is_none, last_name as end_of_name
from raccode.flow.conditions import constant_of
from raccode.flow.project import HARMLESS_DECORATORS, bind_arguments
from raccode.rules.already_there import Again, Fact, parsed, same_text
from raccode.rules.constants import listed_places
from raccode.stand_ins import StandIns
from raccode.syntax import ast

LISTS = {"builtins.list", "builtins.tuple", "builtins.set", "builtins.dict", "builtins.frozenset", "builtins.str"}
NOT_YET_BUILT = {"__init__", "__new__", "__setattr__", "__getattr__", "__getattribute__", "__delattr__", "__del__", "__setstate__", "__repr__"}
SAME_OBJECT = HARMLESS_DECORATORS | {"property", "cached_property", "setter", "action"}     # self stays the object of the class
MADE_BARE = re.compile(r"\.__new__\(\s*(?:\w+\.)*(\w+)")
OWNER_PART = re.compile(r": (the (?:settings|class \S+)) always has it \((\S+):(\d+)\)\.$")
WITHOUT_CONSTRUCTOR = re.compile(r"\b(c?[pP]ickle|cloudpickle|dill|joblib|shelve|jsonpickle)\.(loads?|open|Unpickler|decode)\b|\b__setstate__\b|\.__new__\(")
EMPTY = {ast.ListComp: ast.List, ast.SetComp: ast.Call, ast.DictComp: ast.Dict}


def is_place(node):
    """rows, self.rows, d["rows"]: read twice it gives the same object."""
    return isinstance(node, ast.Name) or flow_module.is_path(node)


def default_of(function, name):
    """The default of a parameter; None when it has none."""
    given = function.args
    places = given.posonlyargs + given.args
    found = dict(zip([one.arg for one in places[len(places) - len(given.defaults):]], given.defaults))
    found.update((one.arg, value) for one, value in zip(given.kwonlyargs, given.kw_defaults) if value is not None)
    return found.get(name)


class NeedlessGuards:
    """with_settings: also getattr(settings, "NAME", default). In old code such a default is mostly the habit of the project, a new one is a choice of its author."""

    def __init__(self, validated, with_settings=True):
        self.with_settings = with_settings
        self.validated, self.known = validated, validated.known
        self.model, self.engine = self.known.model, self.known.engine
        self._always_set, self._unpickles, self._made_bare, self._stand_ins = {}, None, None, StandIns(self.model)

    def checks(self, path, lines=None, with_loops=True):
        """with_loops=False: only the defaults."""
        module = self.engine.module(path)
        if module is None or is_test_file(path) or MIGRATION_FILE_PATTERN.search(path):
            return []
        found = []
        for function in module.functions:
            nodes = [node for node in module.scope_nodes(function, *((ast.If, ast.IfExp, ast.Call) if with_loops else (ast.Call,))) if lines is None or node.lineno in lines]
            nodes = [node for node in nodes if self._looks_so(node)]
            if not nodes:
                continue
            try:
                flow = module.flow(function, hidden=True)
            except FlowTooLarge:
                continue
            for node in nodes:
                if isinstance(node, ast.Call):
                    found += self._default(module, function, flow, node)
                elif self._never_none(module, function, flow, node.test):
                    what = Fact(node.test, True, "the loop itself", path, node.lineno)
                    found.append(Again(path, node.lineno, node.lineno, function, node, node.test, True, [what], "full", "loop"))
        return found

    @staticmethod
    def _looks_so(node):
        if isinstance(node, ast.If):
            loop = node.body[0]
            return not node.orelse and len(node.body) == 1 and isinstance(loop, (ast.For, ast.AsyncFor)) and not loop.orelse and same_text(
                loop.iter) == same_text(node.test) and is_place(node.test)
        if isinstance(node, ast.IfExp):
            kind = EMPTY.get(type(node.body))
            if kind is None or not is_place(node.test) or same_text(node.body.generators[0].iter) != same_text(node.test):
                return False
            other = node.orelse
            return isinstance(other, kind) and not (getattr(other, "elts", None) or getattr(other, "keys", None)) and (
                not isinstance(other, ast.Call) or end_of_name(other) == "set" and not other.args)
        if isinstance(node.func, ast.Name):
            return (node.func.id, len(node.args)) in (("getattr", 3), ("hasattr", 2)) and constant_of(node.args[1]) is not None
        return isinstance(node.func, ast.Attribute) and node.func.attr == "get" and len(node.args) == 2 and not node.keywords

    def _never_none(self, module, function, flow, value):
        if self.known._never_none(module, flow, value):
            return True
        if any(one.source.startswith(("every caller", "the only caller")) and same_text(one.test) == same_text(parsed("{} is None".format(ast.unparse(value))))
               and not one.positive for one in self.known.on_entry(module, function)):
            return isinstance(value, ast.Name) and self.known._names_kept(flow, value)
        kind = self.model.type_of(value, module.path, function)
        if kind is None or kind.optional or isinstance(value, ast.Name) and self._may_get_none(module, function, value.id):
            return False
        return kind.kind == "queryset" or kind.kind == "instance" and kind.name in LISTS

    def _may_get_none(self, module, function, name):
        """members: list[str], and a caller hands on its own members=None: the annotation promises too much."""
        info = self.model.function_info(function, module.path)
        if info is None or name not in {one.arg for one in function.args.posonlyargs + function.args.args + function.args.kwonlyargs}:
            return False
        for site in self.model.callers(info):
            given = bind_arguments(site.node, function, info.cls is not None).get(name) if isinstance(site.node, ast.Call) else None
            above = getattr(site, "function", None)
            above = getattr(above, "node", above)
            if given is not None and is_none(given) or isinstance(given, ast.Name) and isinstance(above, FUNCTION_KINDS) and is_none(default_of(above, given.id)):
                return True
        return False

    # ---- defaults

    def _default(self, module, function, flow, call):
        if isinstance(call.func, ast.Name):
            name = constant_of(call.args[1])
            if name is None or not isinstance(name[0], str):
                return []
            if end_of_name(call.args[0]) != "settings":
                return self._attribute(module, function, call, name[0])
            place = self._setting(module, name[0]) if call.func.id == "getattr" and self.with_settings else None
            return self._told(module, function, call, place, "the settings") if place is not None else []
        name = constant_of(call.args[0])
        if name is None or not isinstance(name[0], str):
            return []
        holder = self.validated._holder(module, function, flow, call.func.value, call)
        if holder is not None and holder[1]:
            promise = self.validated.promises(holder[0], name[0])
            if function.name.startswith("clean") and function.name != "clean_" + name[0]:
                return []                   # the other fields are cleaned later, or have failed
            return self._told(module, function, call, (holder[0].file, holder[0].line), "the field {}.{}".format(holder[0].short_name, name[0])) if (
                promise is not None and promise[1]) else []
        made = flow.definitions(call.func.value) if isinstance(call.func.value, ast.Name) else []
        if len(made) != 1 or made[0].kind != "assign" or not isinstance(made[0].value, ast.Dict):
            return []
        there = [key for key in made[0].value.keys if key is not None and constant_of(key) == name]
        if not there or call.func.value.id in flow.open_names() or not self.known._stays(flow, parsed("{}[{!r}]".format(call.func.value.id, name[0])), made[0].value, call):
            return []
        return self._told(module, function, call, (module.path, there[0].lineno), "the dictionary")

    def _attribute(self, module, function, call, name):
        """getattr(order, "total", 0), hasattr(order, "total") where the class of the object gives it the attribute itself. A relation
        without a row and a property can raise AttributeError: there the default is used."""
        kind = self.model.type_of(call.args[0], module.path, function)
        info = self.model.class_info(kind.name) if kind is not None and kind.kind == "instance" and not kind.optional else None
        if info is None or info.unknown_base or name == function.name or function.name in NOT_YET_BUILT or any(
                end_of_name(one) == "Protocol" or isinstance(one, ast.Subscript) and end_of_name(one.value) == "Protocol" for one in info.node.bases):
            return []                       # a Protocol names what an object may have
        if isinstance(call.args[0], ast.Name) and call.args[0].id == "self" and any(
                end_of_name(one) not in SAME_OBJECT for one in function.decorator_list + [each for each in info.node.decorator_list if end_of_name(each) != "dataclass"]):
            return []                       # a decorator can call the method with another object
        member = info.find(name)[1]
        table = self.model.django.model(info)
        if member is None or isinstance(member, str) or table is not None and (name in table.relations or name.endswith("_id") and name[:-3] in table.relations):
            return []
        if hasattr(member, "assignments"):
            in_body = any(given[1] is None and given[0] is not None for given in member.assignments)
            if not in_body and (self._skips_constructors() or self._is_made_bare(info) or not any(self._is_always_set(info, call, given) for given in member.assignments)):
                return []
        elif not hasattr(member, "decorators") or member.is_property or any("property" in one for one in member.decorators):
            return []
        if self._stand_ins.is_rebuilt(info.short_name) or self._is_another_object(module, function, call.args[0], name) or self._comes_from_cast(call.args[0], module.path, function):
            return []
        return self._told(module, function, call, (member.file, getattr(member, "line", 0) or member.node.lineno), "the class {}".format(info.short_name))

    def _is_another_object(self, module, function, holder, name):
        """The code asks "not isinstance(message, Message)" first, or a test of it gives an object of its own that has no such attribute."""
        words = same_text(holder)
        for test, others in ((one.test, one.body if isinstance(one.test, ast.UnaryOp) and isinstance(one.test.op, ast.Not) else one.orelse)
                             for one in ast.walk(function) if isinstance(one, ast.If)):
            asked = test.operand if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not) else test
            if isinstance(asked, ast.Call) and end_of_name(asked) == "isinstance" and asked.args and same_text(asked.args[0]) == words and any(
                    part is holder for one in others for part in ast.walk(one)):
                return True
        if getattr(holder, "id", "") == "self":
            return False
        for first in ast.walk(function):    # if hasattr(rows, "parts") and hasattr(rows, "convert") ... elif hasattr(rows, "parts"): the names tell kinds of objects apart
            tests = [] if not isinstance(first, ast.If) else [first.test]
            while tests and len(first.orelse) == 1 and isinstance(first.orelse[0], ast.If):
                first = first.orelse[0]
                tests.append(first.test)
            asked = [names for names in ({constant_of(one.args[1]) for one in ast.walk(test) if isinstance(one, ast.Call) and end_of_name(one) == "hasattr" and len(one.args) == 2
                                          and same_text(one.args[0]) == words} for test in tests) if names]
            if len(asked) > 1 and any(names != asked[0] for names in asked) and any(part is holder for test in tests for part in ast.walk(test)):
                return True
        if isinstance(holder, ast.Attribute) and getattr(holder.value, "id", "") == "self" and self._stand_ins.is_given_without(self._given_to(module, function, holder.attr), name):
            return True
        read, read_in_module = ({one.attr for one in ast.walk(tree) if isinstance(one, ast.Attribute) and same_text(one.value) == words} - {name}
                                for tree in (function, self.model.tree(module.path)))
        return self._stand_ins.lacks(module.path, function.name, read, read_in_module, name)

    def _given_to(self, module, function, attribute):
        """[(class, its place among the arguments, its name)] of the parameter that __init__ keeps under this attribute: self.client = client."""
        info = self.model.class_info(module.class_of(function), file=module.path) if module.class_of(function) is not None else None
        found = info.find("__init__")[1] if info is not None else None
        node = getattr(found, "node", None)
        if not isinstance(node, FUNCTION_KINDS):
            return []
        names = [one.arg for one in node.args.posonlyargs + node.args.args][1:]
        kept = [one.value.id for one in ast.walk(node) if isinstance(one, ast.Assign) and isinstance(one.value, ast.Name) and any(
            isinstance(target, ast.Attribute) and target.attr == attribute and getattr(target.value, "id", "") == "self" for target in one.targets)]
        return [(one.short_name, names.index(word) if word in names else None, word) for word in kept if word in names + [one.arg for one in node.args.kwonlyargs]
                for one in [info, *self.model.subclasses(info)]]

    def _comes_from_cast(self, value, path, function, steps=4):
        """agent = cast("Agent", state["agent"]): nothing looks at the object, any other class can be in it. The value is followed to where it
        is made: through a name, the arguments of the callers, a field the constructor gets, the return of a function of the project."""
        if steps == 0 or value is None:
            return False
        if isinstance(value, ast.Await):
            return self._comes_from_cast(value.value, path, function, steps)
        if isinstance(value, ast.Call):
            if end_of_name(value) == "cast" and len(value.args) == 2:
                named = self.model.resolve(value.func, path, function)      # builder.cast(value, "int64") of the project makes an object of its own
                return named is not None and named.external and named.name in ("typing.cast", "typing_extensions.cast")
            for info in self.model.resolve_call(value, path, function):
                node = getattr(info, "node", None)
                if isinstance(node, FUNCTION_KINDS) and any(self._comes_from_cast(one.value, info.file, node, steps - 1) for one in ast.walk(node) if isinstance(one, ast.Return)):
                    return True
            return False
        if isinstance(value, ast.Name) and function is not None:
            given = [one.value for one in ast.walk(function) if isinstance(one, (ast.Assign, ast.AnnAssign)) and any(
                getattr(target, "id", "") == value.id for target in (one.targets if isinstance(one, ast.Assign) else [one.target]))]
            if given:
                return any(self._comes_from_cast(one, path, function, steps - 1) for one in given)
            info = self.model.function_info(function, path)
            names = {one.arg for one in function.args.posonlyargs + function.args.args + function.args.kwonlyargs}
            return value.id != "self" and value.id in names and info is not None and any(
                self._comes_from_cast(bind_arguments(site.node, function, info.cls is not None).get(value.id), site.file, getattr(site.function, "node", None), steps - 1)
                for site in self.model.callers(info) if isinstance(site.node, ast.Call) and not is_test_file(site.file))
        if isinstance(value, ast.Attribute):
            kind = self.model.type_of(value.value, path, function)
            owner = self.model.class_info(kind.name) if kind is not None and kind.kind == "instance" else None
            return owner is not None and any(
                self._comes_from_cast(word.value, site.file, getattr(site.function, "node", None), steps - 1)
                for site in self.model.calls_named(owner.short_name, tests=False) for word in site.node.keywords if word.arg == value.attr)
        return False

    @staticmethod
    def _is_always_set(info, call, given):
        """In __init__ on every way. A method that reads its own object can run before that: __init__ calls it, or hands the object on."""
        _, method, statement = given
        if method is None or method.name != "__init__" or any(isinstance(one, ast.Return) for one in ast.walk(method.node)):
            return False
        place = next((number for number, one in enumerate(method.node.body) if one.lineno == statement.lineno and type(one) is type(statement)), None)
        if place is None:
            return False
        if not isinstance(call.args[0], ast.Name) or call.args[0].id != "self":
            return True
        constructors = sum("__init__" in getattr(one, "own_methods", ()) for one in info.mro)
        for one in (part for before in method.node.body[:place + 1] for part in ast.walk(before)):
            if isinstance(one, ast.Call) and (end_of_name(one) == "super" and constructors > 1 or any(
                    isinstance(part, ast.Name) and part.id == "self" for part in [getattr(one.func, "value", None)] + one.args + [word.value for word in one.keywords])):
                return False
        return True

    def _skips_constructors(self):
        """Objects of the project can come into being without __init__: from a pickle, a copy with __setstate__, cls.__new__(cls)."""
        if self._unpickles is None:
            self._unpickles = any(WITHOUT_CONSTRUCTOR.search(self.model.source(file) or "") for file in self.model.files if not is_test_file(file))
        return self._unpickles

    def _is_made_bare(self, info):
        """Runner.__new__(Runner) in a test: this one object has only what the test gives it, and the default is what the test relies on."""
        if self._made_bare is None:
            self._made_bare = {name for file in self.model.files if is_test_file(file) for name in MADE_BARE.findall(self.model.source(file) or "")}
        return bool(self._made_bare) and any(one.short_name in self._made_bare for one in [info, *self.model.subclasses(info)])

    @staticmethod
    def _told(module, function, call, place, source):
        return [Again(module.path, call.lineno, call.lineno, function, call, call, True, [Fact(call, True, source, *place)], "full", "default")]

    def _setting(self, module, name):
        """(file, line) of a setting every settings module of the project gives a value; None when one can lack it."""
        if name not in self._always_set:
            self._always_set[name] = self._setting_place(module, name) if name.isupper() and not self._stand_ins.is_taken_away(name) else None
        return self._always_set[name]

    def _setting_place(self, module, name):
        django = self.model.django
        function = next(iter(module.functions), None)
        if function is None or self.known.is_library() or django.settings_elsewhere:
            return None
        project, own = django.project, {}
        for file in django.settings_files:
            tree = self.model.tree(file)
            if tree is None:
                return None                     # a settings file nobody can read may set the name or not
            line = next((one.lineno for one in tree.body if isinstance(one, (ast.Assign, ast.AnnAssign)) and one.value is not None and name in [
                end_of_name(target) for target in (one.targets if isinstance(one, ast.Assign) else [one.target]) if isinstance(target, ast.Name)]), 0)
            above = [project.modules.relative(dotted, level, file)[0] if level else project.modules.find(dotted, file)[0] for dotted, level in project.project.summary(file)["s"]]
            own[file] = (line, [one for one in above if one])
        if not own:
            return None

        def place(file, seen=()):
            line, above = own.get(file, (0, []))
            if line:
                return file, line
            return next((found for one in above if one not in seen for found in [place(one, seen + (file,))] if found), None)
        used = {one for _, above in own.values() for one in above}
        places = [place(file) for file in own if file not in used]
        return places[0] if places and all(places) else None


def join_defaults(findings):
    """getattr(call, "bot_id", None), getattr(call, "bot_name", None), ... of one class, or one setting that is read again and again, are one
    decision: the first place tells it and names the others."""
    groups = collections.defaultdict(list)
    for finding in findings.findings:
        owner = OWNER_PART.search(finding[4]) if finding_rule_id(finding) == "ALREADY_CHECKED/default-never-used" else None
        if owner is not None:
            groups[owner.groups() if owner[1] == "the settings" else owner.groups()[:2]].append(finding)
    said, gone = {}, set()
    for group in groups.values():
        first, *others = sorted(group, key=lambda finding: (finding[1], finding[2]))
        if others:
            said[id(first)] = "{} It is the same at {}.".format(first[4], listed_places(others))
            gone.update(map(id, others))
    findings.findings = [finding.replaced(message=said[id(finding)]) if id(finding) in said else finding for finding in findings.findings if id(finding) not in gone]
