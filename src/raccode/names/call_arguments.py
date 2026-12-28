"""A call of a function of the project with an argument the function does not take, or without one it needs. The line stops the program with TypeError.

Silent when the function that runs is not certain: a decorator, a method of a subclass that takes the argument, a function written twice, * and ** in the call."""
import ast
import re

from raccode.model.base import ExternalClass, all_nodes, dotted_text, is_test_path, last_part, parameters_of
from raccode.names.closed import MISSING, Answer
from raccode.names.object_attributes import is_a_protocol
from raccode.names.own_attributes import FUNCTIONS, OPEN_BASES
from raccode.names.queries import Hit

KEEPS_PARAMETERS = {"staticmethod", "classmethod", "abstractmethod", "override", "final"}
SAID_TO_BE_WANTED = re.compile(r"#.*(?:type:\s*ignore|pyright:\s*ignore|pylint:\s*disable|noqa|\bTypeError\b)")
DEFINED = re.compile(r"^[ \t]*(?:async[ \t]+)?(def|class)[ \t]+(\w+)", re.M)
END_OF_PARAMETERS = re.compile(r"\)[ \t]*(?:->[^\n]*)?:")
MOST_TRIES = 8
TAKEN_AS = re.compile(r"\bas[ \t]+(\w+)\b(?![ \t]*:)")   # not: with open(path) as file:
SECOND_NAME = re.compile(r"^[ \t]*(\w+)[ \t]*=[ \t]*(?:\w+\.)*([A-Za-z_]\w*)[ \t]*$", re.M)


class CallArguments:
    def __init__(self, offers, objects):
        self.model, self.offers, self.objects = offers.model, offers, objects
        self._certain, self._defined = {}, None   # {name: [(file, where its def ends its name)], None: a class or a second name, whose arguments the text does not tell}
        self._signatures = {}

    def find(self, file):
        tree = None if is_test_path(file) else self.model.tree(file)
        return self._hits(all_nodes(tree), file) if tree is not None else ()

    def find_in(self, node, file):
        """The mistakes in one statement or expression."""
        return self._hits(ast.walk(node), file)

    def _hits(self, nodes, file):
        for call in nodes:
            if not isinstance(call, ast.Call) or not isinstance(call.func, (ast.Name, ast.Attribute)) or self._is_open_receiver(call.func) or not self._is_of_project(call.func) or self._fits_every_one(call):
                continue
            self.offers.budget.check()
            targets = self.model.resolve_call(call, file)
            wrong = [self._what_is_wrong(call, target, file) for target in targets]
            if wrong and all(wrong) and all(map(self._is_certain, targets)) and not self._is_made_otherwise(call.func, targets[0], file) and not self._is_a_variable(call.func, file) and not self._is_expected(call, file):
                yield Hit(sub_rule="call-arguments", file=file, line=call.lineno, name=ast.unparse(call.func),
                          answer=Answer(state=MISSING, part=wrong[0][0], owner=targets[0].name, kind="parameter", known=()), message=self._message(call, targets[0], wrong[0]))

    def _is_of_project(self, func):
        """Some file of the project defines a function or a class of this name, or takes one over under it."""
        if self._defined is None:
            self._defined, second = {}, set()
            for file in self.model.files:
                if file.endswith(".py"):
                    text = self.model.source(file) or ""
                    for found in DEFINED.finditer(text):
                        if found[1] == "class":
                            self._defined[found[2]] = None
                        elif self._defined.setdefault(found[2], []) is not None:
                            self._defined[found[2]].append((file, found.end()))
                    self._defined.update(dict.fromkeys(TAKEN_AS.findall(text)))
                    second.update(SECOND_NAME.findall(text))
            for _again in range(2):   # run = go; start = run
                self._defined.update({name: None for name, other in second if other in self._defined})
        return (func.id if isinstance(func, ast.Name) else func.attr) in self._defined

    def _fits_every_one(self, call):
        """Every function of this name takes the call: which one runs does not matter, and the dear question for it is saved."""
        func = call.func
        name = func.id if isinstance(func, ast.Name) else func.attr
        if self._defined[name] is None or isinstance(func, ast.Attribute) and last_part(dotted_text(func.value) or "A")[:1].isupper():   # Box.show(box): self is given too
            return False
        if name not in self._signatures:
            self._signatures[name] = [self._signature_at(file, start) for file, start in self._defined[name]]
        given = {item.arg for item in call.keywords}
        if None in given or any(isinstance(item, ast.Starred) for item in call.args):
            return False
        for parameters in self._signatures[name]:
            if parameters is None:
                return False
            kinds = {item.kind for item in parameters}
            places = [item for item in parameters if item.kind == "positional"]
            if len(call.args) > len(places) and "vararg" not in kinds or "kwarg" not in kinds and not given <= {item.name for item in parameters if item.kind in ("positional", "keyword")}:
                return False
            if any(item.default is None and item.name not in given for item in places[len(call.args):] + [item for item in parameters if item.kind == "keyword"]):
                return False
        return True

    def _signature_at(self, file, start):
        """The parameters without self, read from the text; None when it is not plain."""
        text = self.model.source(file)
        for _try, end in zip(range(MOST_TRIES), END_OF_PARAMETERS.finditer(text, start)):
            try:
                found = parameters_of(ast.parse("def f" + text[start:end.start()] + "): pass").body[0])
            except (SyntaxError, ValueError):
                continue
            if found and found[0].name in ("self", "cls"):
                return found[1:]
            return found if text[text.rfind("\n", 0, start) + 1] not in " \t" else None   # a method without self, or a function inside another one
        return None

    @staticmethod
    def _is_open_receiver(func):
        """cls(...), type(self)(...): a subclass runs; super().f(): the next class is known only for one chain of bases."""
        if isinstance(func, ast.Name):
            return func.id in ("cls", "klass", "super", "type")
        holder = func.value
        return isinstance(holder, ast.Call) and dotted_text(holder.func) in ("super", "type") or isinstance(holder, ast.Name) and holder.id == "cls" or func.attr == "__class__"

    def _is_a_variable(self, func, file):
        """engine = CLIENTS[name]; engine(...): the name of the function holds a value."""
        function = self.model.enclosing_function(func, file) if isinstance(func, ast.Name) else None
        return function is not None and (any(item.name == func.id for item in parameters_of(function.node)) or any(
            isinstance(node, ast.Name) and node.id == func.id and isinstance(node.ctx, ast.Store) for node in ast.walk(function.node)))

    def _is_made_otherwise(self, func, target, file):
        """COUNT(column) with the constructor of a class above: a decorator or a metaclass of the class itself, or of one between, may have made another one.
        self.manager_class(): a class below may name another class."""
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == "self":
            around = self.model.enclosing_function(func, file)
            own = around.cls if around is not None else None
            if own is not None and target.name != func.attr:
                if any(isinstance(item, ast.Call) and dotted_text(item.func) in ("issubclass", "isinstance", "hasattr", "callable") and func.attr in ast.unparse(item) for item in ast.walk(around.node)):
                    return True
                if any(func.attr in {**item.own_attributes, **item.own_methods} for item in self.model.subclasses(own)):
                    return True
        if self._is_named_as_its_holder(func, file):
            return True
        if target.name != "__init__" or target.cls is None:
            return False
        found = self.model.type_of(func, file)
        made = self.model.class_info(found.definition) if found is not None and found.kind == "class" and found.definition is not None else None
        for item in made.mro if made is not None and made != target.cls else ():
            if item == target.cls:
                break
            if isinstance(item, ExternalClass) or item.node.decorator_list or item.node.keywords:
                return True
        return False

    def _is_named_as_its_holder(self, func, file):
        """class Pack(View): made = Pack; self.made(...): the body of the class runs before the class has its name, Pack is what was imported under it."""
        around = self.model.enclosing_function(func, file)
        while isinstance(func, ast.Attribute):
            if isinstance(func.value, ast.Name) and func.value.id == "self" and around is not None and around.cls is not None:
                return any(isinstance(node, ast.Assign) and isinstance(node.value, ast.Name) and node.value.id == item.node.name and any(isinstance(name, ast.Name) and name.id == func.attr for name in node.targets)
                           for item in around.cls.mro if not isinstance(item, ExternalClass) for node in item.node.body)
            func = func.value
        return False

    def _what_is_wrong(self, call, target, file):
        """(name, what) of the first thing the function does not accept, else None."""
        if not isinstance(target.node, FUNCTIONS):
            return None
        parameters = parameters_of(target.node)
        takes = {item.name for item in parameters if item.kind in ("positional", "keyword")}
        if not any(item.kind == "kwarg" for item in parameters):
            strange = next((item.arg for item in call.keywords if item.arg and item.arg not in takes), None)
            if strange:
                return strange, "unknown"
        if any(isinstance(item, ast.Starred) for item in call.args) or any(item.arg is None for item in call.keywords):
            return None
        places = self._places(call.func, target, [item for item in parameters if item.kind == "positional"], file)
        if places is None:
            return None
        if len(call.args) > len(places) and not any(item.kind == "vararg" for item in parameters):
            return "{} by position, the call gives {}".format(len(places), len(call.args)), "too many"
        given = {item.arg for item in call.keywords}
        needed = places[len(call.args):] + [item for item in parameters if item.kind == "keyword"]
        lacking = next((item.name for item in needed if item.default is None and item.name not in given), None)
        return (lacking, "missing") if lacking else None

    def _places(self, func, target, positional, file):
        """The parameters the call fills by position: without self where the object brings it. None: it is not known who brings it."""
        if target.cls is None or target.is_static:
            return positional
        if target.name == "__init__" and not (isinstance(func, ast.Attribute) and func.attr == "__init__") or target.is_classmethod:
            made = self.model.type_of(func, file)
            return positional[1:] if made is None or made.kind == "class" or target.is_classmethod else None   # before = Box.__init__; before(box, 3)
        if not isinstance(func, ast.Attribute):
            return None
        if isinstance(func.value, ast.Name) and func.value.id == "self":
            return positional[1:]
        found = self.model.type_of(func.value, file)
        return None if found is None else positional if found.kind == "class" else positional[1:]

    def _is_certain(self, target):
        """This function runs, with the parameters it was written with."""
        if target.key not in self._certain:
            self._certain[target.key] = self._runs_as_written(target)
        return self._certain[target.key]

    def _runs_as_written(self, target):
        if any(last_part(dotted_text(item.func if isinstance(item, ast.Call) else item) or "?") not in KEEPS_PARAMETERS for item in target.node.decorator_list):
            return False
        around = target.cls.node.body if target.cls is not None else all_nodes(self.model.tree(target.file))
        if sum(isinstance(item, FUNCTIONS) and item.name == target.name for item in around) > 1 or self.objects.stands_in_for_another(target.node, target.file):
            return False
        if target.cls is None:
            return not any(isinstance(item, ast.Name) and item.id == target.name and isinstance(item.ctx, ast.Store) for item in all_nodes(self.model.tree(target.file)))
        if self.objects.stands_in(target.cls) or target.name == "__init__" and any(isinstance(item, ExternalClass) and not item.name.startswith("builtins.") and item.name not in OPEN_BASES
                                                                                   for item in target.cls.mro):   # the library may take arguments before the constructor runs
            return False
        if is_a_protocol(target.cls) or any(not isinstance(item, ExternalClass) and "__new__" in item.own_methods for item in target.cls.mro):
            return False
        if target.cls.node.decorator_list and target.name == "__init__" or target.cls.node.keywords:   # a decorator or a metaclass may make another constructor
            return False
        return not any(target.name in item.own_methods or not self.offers.is_closed(item) for item in self.model.subclasses(target.cls)) if target.name != "__init__" else True

    def _is_expected(self, call, file):
        lines = (self.model.source(file) or "").split("\n")
        if any(SAID_TO_BE_WANTED.search(line) for line in lines[call.lineno - 1:call.end_lineno]):
            return True
        function = self.model.enclosing_function(call, file)
        for node in ast.walk(function.node) if function is not None else ():
            if isinstance(node, ast.Try) and node.lineno <= call.lineno <= node.end_lineno and any(
                    "TypeError" in ast.unparse(handler.type) for handler in node.handlers if handler.type is not None):
                return True
            if isinstance(node, ast.Attribute) and node.attr in ("signature", "getfullargspec"):
                return True
        return False

    def _message(self, call, target, wrong):
        name, what = wrong
        called = "{}()".format((last_part(dotted_text(call.func) or "") or target.name) if target.name == "__init__" else target.name)
        place = "{}:{}".format(target.file, target.node.lineno)
        said = {"unknown": "{} has no parameter `{}`".format(called, name), "missing": "{} needs `{}`, the call does not give it".format(called, name),
                "too many": "{} takes {}".format(called, name)}[what]
        return "`{}`: {} ({}), the line stops with TypeError".format(ast.unparse(call.func)[:80], said, place)
