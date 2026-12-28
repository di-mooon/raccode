"""The type of an expression: literals, operators, names, annotations, elements of containers.

Part of the project model (model/api.py); members of objects are in model/members.py, calls in model/calls.py. The answer
is certain or it is None: a name with bindings of two types, a value from an unknown library function, a parameter without an
annotation have no type here."""
import ast
import re

from raccode.model import library
from raccode.model.base import (
    all_nodes, BASE_MANAGER, FUNCTION_NODES, MAPPINGS, NUMBERS, QUERYSET, SEQUENCES, Definition, TypeInfo, builtin, constant_value,
    coroutine, dotted_text, last_part, merge, none_type,
)
from raccode.model.calls import CallTypes
from raccode.model.members import MemberTypes
from raccode.model.scopes import comprehension_binding, lambda_parameter

MAX_DEPTH = 14
MAX_WORK = 3000   # bindings looked at for one question
MAX_LATER = 300   # parts of one question that are answered on their own
MAX_TRIES = 4   # incomplete answers of one part inside one question; each of them may cost as much as the question itself
INDEXED = {"builtins.list", "collections.abc.Sequence", "collections.abc.MutableSequence", "collections.deque"}
NO_TYPE = {"typing.Any", "typing.NoReturn", "typing.Never", "builtins.object", "typing.TypeVar", "typing.Callable"}
KEEP_FIRST_ARGUMENT = {"typing.Annotated", "typing.ClassVar", "typing.Final", "typing.Required", "typing.NotRequired",
                       "typing.ReadOnly", "sqlalchemy.orm.Mapped", "dataclasses.InitVar"}
COMPARED = ("builtins.", "datetime.", "decimal.", "uuid.")   # == of these gives a bool, == of a column an expression
CLASS_NAME = re.compile(r"_?[A-Z][A-Za-z0-9]*[a-z][A-Za-z0-9]*$")
MUTATING_CALLS = {"append", "add", "insert", "extend", "update", "setdefault", "appendleft", "extendleft", "__setitem__"}
MANAGERS_OF_WITH = {"contextlib.AbstractContextManager", "contextlib.AbstractAsyncContextManager",
                    "contextlib._GeneratorContextManager", "contextlib._AsyncGeneratorContextManager"}


def date_arithmetic():
    moment, day, delta, number, path = ("datetime.datetime", "datetime.date", "datetime.timedelta", "decimal.Decimal", "pathlib.Path")
    table = {(moment, "Sub", moment): delta, (day, "Sub", day): delta, (moment, "Sub", delta): moment, (moment, "Add", delta): moment,
             (day, "Sub", delta): day, (day, "Add", delta): day, (delta, "Add", moment): moment, (delta, "Add", delta): delta,
             (delta, "Sub", delta): delta, (delta, "Mult", "builtins.int"): delta, ("builtins.int", "Mult", delta): delta,
             (path, "Div", "builtins.str"): path, (path, "Div", path): path}
    for operator in ("Add", "Sub", "Mult", "Div"):
        table[(number, operator, number)] = table[(number, operator, "builtins.int")] = number
        table[("builtins.int", operator, number)] = number
    return table


ARITHMETIC = date_arithmetic()


def _give_model(found, model):
    """No when the type holds more of its old model than a reference to it."""
    if not isinstance(found, TypeInfo):   # None; the dots of tuple[int, ...]
        return True
    if found.definition is not None:
        if found.definition.owner is not None:
            return False
        if found.definition.file or found.definition.folder:
            found.definition._model = model
    return all(_give_model(part, model) for part in (found.receiver, *found.params))


class TypeEngine(CallTypes, MemberTypes):
    def __init__(self, model):
        self.model = model
        self._known, self._returns, self._open, self._attributes = {}, {}, set(), {}
        self._depth = self._cuts = self._work = self._spent = 0
        self._settling, self._given_up, self._tries = False, set(), {}
        self._later = {}   # parts of the question that lie too deep: key -> (known, compute, arguments)

    # ---------- entry ----------
    def type_of(self, node, file, function=None):
        if not isinstance(node, ast.expr):
            return None
        key, known = self._key(node, file), self._known_in(file)
        if key is not None and key in known:
            return known[key]
        return self.guarded(key, known, self._typed, self.model.current(node, file), file, function)

    def _known_in(self, file):
        """The answers about one file: they go when the model forgets it."""
        found = self._known.get(file)
        if found is None:
            found = self._known[file] = {}
        return found

    def forget(self, file):
        self._known.pop(file, None)

    def answers(self):
        """The settled answers for another model of the same files: they are names and places, only the model in them has to change."""
        return [{key: found for key, found in known.items() if _give_model(found, None)} for known in (self._attributes, self._returns)]

    def take_answers(self, answers):
        for known, given in zip((self._attributes, self._returns), answers):
            for found in given.values():
                _give_model(found, self.model)
            known.update(given)

    def forget_all_but(self, files):
        """The answers about a file stay when its tree goes: in a giant project they become more than the trees."""
        self._known = {file: known for file, known in self._known.items() if file in files}

    @staticmethod
    def _key(node, file):
        if not hasattr(node, "lineno"):
            return None
        detail = getattr(node, "attr", None) or getattr(node, "id", None)
        return file, node.lineno, node.col_offset, node.end_lineno, node.end_col_offset, type(node).__name__, detail

    def guarded(self, key, known, compute, *arguments):
        """compute(*arguments) once per key. An answer cut off because it needs itself, or by the depth, may differ when it is
        asked from another place: only a complete one, or the one asked for from outside, is kept. A name may be asked for
        again: its bindings are guarded one by one, see _merged_bindings()."""
        if key is not None and key in self._open and key[5:6] != ("Name",):
            self._cuts += 1
            return None
        if self._depth >= MAX_DEPTH:
            self._cuts += 1
            if key is not None:
                self._later.setdefault(key, (known, compute, arguments))
            return None
        found = self._compute(key, known, compute, arguments)
        if self._depth == 0 and self._later:
            found = self._from_below(key, known, compute, arguments, found)
        return found

    def _compute(self, key, known, compute, arguments):
        cuts = self._cuts
        self._depth += 1
        if key is not None:
            self._open.add(key)
        try:
            found = compute(*arguments)
        finally:
            self._depth -= 1
            if key is not None:
                self._open.discard(key)
        if key is not None and (self._cuts == cuts or self._depth == 0 and not self._later):
            known[key] = found
        if self._depth == 0:
            self._spent += self._work
            self._cuts = self._work = 0
        return found

    def _from_below(self, key, known, compute, arguments, found):
        """The question goes deeper than MAX_DEPTH: its deepest parts are answered first, as questions of their own, then it is asked again.
        So the answer does not depend on what was asked before it."""
        self._spent, seen, pending = 0, {key}, [(key, known, compute, arguments)]
        while True:
            deeper = [(part, *rest) for part, rest in self._later.items() if part not in seen and part not in rest[0]]
            if deeper and len(seen) < MAX_LATER and self._spent < MAX_WORK:
                pending += deeper
                seen.update(item[0] for item in deeper)
            else:   # the answer of the last one stands: nothing below it is open, or the search was long enough
                if self._spent >= MAX_WORK:
                    del pending[1:-1]
                part, part_known = pending.pop()[:2]
                if part is not None:
                    part_known[part] = found
                if not pending:
                    self._later = {}
                    return found
            self._later, self._given_up, self._tries = {}, set(), {}
            part, part_known, part_compute, part_arguments = pending[-1]
            found = part_known[part] if part is not None and part in part_known else self._compute(part, part_known, part_compute, part_arguments)

    def settled(self, key, known, compute, *arguments):
        """The type of an attribute, a constant or the result of a function: a question of its own, answered once for all places that need
        it. Inside such a question a part that had no answer because it needs itself is not tried again."""
        if key in known:
            return known[key]
        if self._settling:
            if key in self._given_up:
                self._cuts += 1
                return None
            running = key in self._open
            found = self.guarded(key, known, compute, *arguments)
            if not running and key not in known:
                self._tries[key] = self._tries.get(key, 0) + 1
                if found is None or self._tries[key] >= MAX_TRIES:
                    self._given_up.add(key)
            return found
        kept = self._open, self._depth, self._cuts, self._work, self._later
        self._open, self._depth, self._cuts, self._work, self._later = set(), 0, 0, 0, {}
        self._settling, self._given_up, self._tries = True, set(), {}
        try:
            return self.guarded(key, known, compute, *arguments)
        finally:
            self._open, self._depth, self._cuts, self._work, self._later = kept
            self._settling = False

    def _typed(self, node, file, function):
        handler = getattr(self, "_" + type(node).__name__.lower(), None)
        found = handler(node, file, function) if handler is not None else None
        if found is not None and found.optional and isinstance(node, (ast.Name, ast.Attribute)) and self._tested(node, file):
            found = found.replace(optional=False)
        return found

    def _tested(self, node, file):
        """A test above the place says the name is not None."""
        dotted = dotted_text(node)
        frames = self.model.frames(node, file) if dotted else []
        if not frames:
            return False
        frame = frames[-1]
        return self.model.scope(frame.node).dotted_not_none(dotted, frame.steps, self.model.around(frames, node))

    # ---------- literals and operators ----------
    def _constant(self, node, _file, _function):
        if node.value is None:
            return none_type()
        return builtin(type(node.value).__name__) if node.value is not Ellipsis else None

    def _joinedstr(self, _node, _file, _function):
        return builtin("str")

    def _elements(self, nodes, file, function):
        if len(nodes) > 40:   # a data table: the first rows say nothing about the rest
            return None
        return merge([self.element_type(self.type_of(node.value, file, function)) if isinstance(node, ast.Starred)
                      else self.type_of(node, file, function) for node in nodes])

    def _list(self, node, file, function):
        return builtin("list", (self._elements(node.elts, file, function),))

    def _set(self, node, file, function):
        return builtin("set", (self._elements(node.elts, file, function),))

    def _tuple(self, node, file, function):
        if any(isinstance(item, ast.Starred) for item in node.elts):
            return builtin("tuple")
        return builtin("tuple", tuple(self.type_of(item, file, function) for item in node.elts))

    def _dict(self, node, file, function):
        if any(key is None for key in node.keys):
            return builtin("dict", (None, None))
        return builtin("dict", (self._elements(node.keys, file, function), self._elements(node.values, file, function)))

    def _listcomp(self, node, file, function):
        return builtin("list", (self.type_of(node.elt, file, function),))

    def _setcomp(self, node, file, function):
        return builtin("set", (self.type_of(node.elt, file, function),))

    def _dictcomp(self, node, file, function):
        return builtin("dict", (self.type_of(node.key, file, function), self.type_of(node.value, file, function)))

    def _generatorexp(self, node, file, function):
        return TypeInfo("instance", "collections.abc.Generator", (self.type_of(node.elt, file, function),), source="literal")

    def _lambda(self, _node, _file, _function):
        return TypeInfo("function", "builtins.function", source="literal")

    def _namedexpr(self, node, file, function):
        return self.type_of(node.value, file, function)

    def _await(self, node, file, function):
        waited = self.type_of(node.value, file, function)
        if waited is None or waited.kind != "coroutine" and waited.name not in ("asyncio.Task", "asyncio.Future"):
            return None
        return waited.params[0] if waited.params else None

    def _ifexp(self, node, file, function):
        return merge([self.type_of(node.body, file, function), self.type_of(node.orelse, file, function)])

    def _boolop(self, node, file, function):
        found = [self.type_of(value, file, function) for value in node.values]
        if any(item is None for item in found):
            return None
        if isinstance(node.op, ast.Or):   # a or b: a None on the left is never the result
            left = [item.replace(optional=False) for item in found[:-1] if item.kind != "none"]
            return merge(left + [found[-1]])
        return merge(found)

    def _unaryop(self, node, file, function):
        if isinstance(node.op, ast.Not):
            return builtin("bool", source="call")
        found = self.type_of(node.operand, file, function)
        if found is None or found.kind != "instance" or found.optional or isinstance(node.op, ast.Invert):
            return None
        if found.name == "builtins.bool":
            return builtin("int")
        return found if found.name in NUMBERS + ("decimal.Decimal", "datetime.timedelta") else None

    def _compare(self, node, file, function):
        if all(isinstance(operator, (ast.In, ast.NotIn, ast.Is, ast.IsNot)) for operator in node.ops):
            return builtin("bool", source="call")
        for part in [node.left] + node.comparators:
            found = self.type_of(part, file, function)
            if found is None or found.kind != "none" and not (found.kind == "instance" and found.name.startswith(COMPARED)):
                return None
        return builtin("bool", source="call")

    def _binop(self, node, file, function):
        left, operator = self.type_of(node.left, file, function), type(node.op).__name__
        if left is None or left.kind != "instance":
            return None
        if operator == "Mod" and left.name in ("builtins.str", "builtins.bytes"):
            return left.replace(source="call")
        right = self.type_of(node.right, file, function)
        if right is None or right.kind != "instance":
            return None
        names = {left.name, right.name}
        if names <= set(NUMBERS) | {"builtins.bool"}:
            return self._number(operator, names)
        both = left.same_class(right)
        if operator == "Add" and both and left.name in ("builtins.str", "builtins.bytes", "builtins.list"):
            return merge([left, right]).replace(source="call")
        if operator in ("BitOr", "BitAnd", "Sub") and both and left.name == "builtins.set":
            return merge([left, right]).replace(source="call")
        if operator == "Mult" and names == {"builtins.str", "builtins.int"}:
            return builtin("str", source="call")
        if operator == "Mult" and left.name == "builtins.list" and right.name == "builtins.int":
            return left.replace(source="call")
        name = ARITHMETIC.get((left.name, operator, right.name))
        return TypeInfo("instance", name, source="call") if name else None

    @staticmethod
    def _number(operator, names):
        if operator == "Pow" and "builtins.float" not in names:
            return None   # 2 ** -1 is a float
        if operator in ("BitAnd", "BitOr", "BitXor") and names == {"builtins.bool"}:
            return builtin("bool", source="call")
        if "builtins.complex" in names:
            return builtin("complex", source="call")
        return builtin("float" if operator == "Div" or "builtins.float" in names else "int", source="call")

    # ---------- names ----------
    def _name(self, node, file, function):
        frames = self.model.frames(node, file)
        if not frames and function is not None:   # a node without a position: every binding of the function counts
            info = self.model.function_info(function, file)
            frames = self.model.frames(info.node.body[-1], file) if info is not None else []
            return self._outer_name(node.id, file, frames)
        around = self.model.around(frames, node)
        binding = comprehension_binding(around, node.id)
        if binding is not None:
            return self._merged_bindings([(binding, False)], file)
        if lambda_parameter(around, node.id) or not frames:
            return None
        frame = frames[-1]
        scope = self.model.scope(frame.node)
        if len(frames) == 1 or node.id in scope.globals:
            return self._global_type(node.id, file)
        in_lambda = any(isinstance(item, ast.Lambda) for item in around)   # runs later: every binding counts
        if not scope.binds(node.id) or in_lambda or node.id in scope.poisoned:
            return self._outer_name(node.id, file, frames)
        reaching = scope.reaching(node.id, frame.steps, around)
        if not reaching and isinstance(frame.node, ast.ClassDef):
            return self._outer_name(node.id, file, frames[:-1])
        found = self._after_changes(self._merged_bindings(reaching, file), node.id, scope)
        if found is None and any(self._key(binding.value, file) in self._open for binding, _not_none in reaching if binding.value is not None):
            self._later.setdefault(self._key(node, file), (self._known_in(file), self._typed, (node, file, function)))   # row = row.parent in a loop, asked for row.parent: first what row is
        return found

    def _merged_bindings(self, reaching, file):
        """One type for the bindings [(Binding, not None)]. A binding that is being computed (x = x.parent in a loop) is left out:
        the other ones say what x is, and its own type must agree with them where it was asked for."""
        last = len(reaching) == 1 and reaching[0][0].kind == "augment"
        reaching, changes = self._without_changes(reaching, file)
        found = []
        for binding, not_none in reaching:
            self._work += 1
            if self._work > MAX_WORK:   # many bindings that need each other: no answer is better than a minute of search
                self._cuts += 1
                return None
            key = ("binding", file, binding.line, binding.name, id(binding.value))
            if key in self._open:
                self._cuts += 1
                continue
            self._open.add(key)
            try:
                item = self._binding_type(binding, file)
            finally:
                self._open.discard(key)
            if item is None:
                return None
            if not not_none or item.kind != "none":
                found.append(item.replace(optional=False) if not_none else item)
        return self._changed_by(merge(found), changes, file, last and len(changes) == 1) if changes else merge(found)

    def _without_changes(self, reaching, file):
        """(bindings that give the first value, statements like x += y after them). A place reached through x += y is not None."""
        first, changes, pending, seen = [], [], list(reaching), set()
        while pending:
            binding, not_none = pending.pop(0)
            if binding.kind != "augment":
                first.append((binding, not_none))
            elif id(binding.statement) not in seen:
                seen.add(id(binding.statement))
                changes.append(binding)
                frames = self.model.frames(binding.statement, file)
                if not frames:
                    return [], []
                before = self.model.scope(frames[-1].node).reaching(binding.name, frames[-1].steps)
                known = {(id(item.value), item.line, flag) for item, flag in first + pending}
                pending += [(item, True) for item, _flag in before if (id(item.value), item.line, True) not in known]
        return first, changes

    def _changed_by(self, before, changes, file, once):
        """Type after any number of the statements x += y; once: exactly one of them ran."""
        if before is None or before.kind != "instance":
            return None
        if before.name in ("builtins.list", "builtins.set", "builtins.dict"):
            return before.replace(params=(None,) * len(before.params))
        names = {before.name}
        for binding in changes:
            value = self.type_of(binding.value, file)
            if value is None or value.kind != "instance" or value.optional:
                return None
            if before.name in NUMBERS and value.name in NUMBERS:
                made = self._number(type(binding.statement.op).__name__, names | {value.name})
                if made is None:
                    return None
                names.add(made.name)
            elif not before.same_class(value) or before.name not in ("builtins.str", "decimal.Decimal", "builtins.bytes"):
                return None
        return before if len(names) == 1 else made if once else None

    def _outer_name(self, name, file, frames):
        """A name read later than it is set: of the functions around, then of the module."""
        for position in range(len(frames) - 1, 0, -1):
            node = frames[position].node
            if isinstance(node, ast.ClassDef) and position != len(frames) - 1:
                continue
            scope = self.model.scope(node)
            if name in scope.globals:
                break
            if name in scope.poisoned:
                return None
            if scope.binds(name):
                found = self._merged_bindings([(binding, False) for binding in scope.all_bindings(name)], file)
                return self._after_changes(found, name, scope)
        return self._global_type(name, file)

    def _after_changes(self, found, name, scope):
        """A literal container that the function fills later: the first elements do not describe the rest."""
        if found is None or found.kind != "instance" or found.source != "literal" or not found.params:
            return found
        if found.name in ("builtins.list", "builtins.dict", "builtins.set") and name in self._changed_names(scope):
            return found.replace(params=(None,) * len(found.params))
        return found

    @staticmethod
    def _changed_names(scope):
        changed = getattr(scope, "changed_names", None)
        if changed is None:
            changed = scope.changed_names = set()
            for node in all_nodes(scope.node) if isinstance(scope.node, ast.Module) else ast.walk(scope.node):
                target = None
                if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store):
                    target = node.value
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in MUTATING_CALLS:
                    target = node.func.value
                elif isinstance(node, ast.AugAssign):
                    target = node.target
                if isinstance(target, ast.Name):
                    changed.add(target.id)
        return changed

    def _global_type(self, name, file):
        return self.definition_type(self.model.global_name(file, name) or self.model.builtin_definition(name))

    def definition_type(self, definition):
        """Type of the object a definition names."""
        if definition is None or definition.ambiguous:
            return None
        if definition.kind in ("class", "module", "function"):
            return TypeInfo(definition.kind, definition.name, source="literal", definition=definition)
        if definition.kind == "constant":
            key = ("constant", definition.key)
            if key in self._attributes:
                return self._attributes[key]
            return self.settled(key, self._attributes, self._constant_type, definition)
        if definition.kind == "attribute":
            if definition.external:
                text = library.returns(definition.name)
                return self.from_text(text, None, "annotation") if text and not text.startswith(("()", "await ")) else None
            return self.attribute_of_class(self.class_type(definition.owner), last_part(definition.name)) if definition.owner else None
        if definition.external:   # nothing is known: a class by its name, else some object of a library
            kind = "class" if CLASS_NAME.match(last_part(definition.name)) else "external"
            return TypeInfo(kind, definition.name, source="literal", definition=definition)
        return None

    def _constant_type(self, definition):
        """Type of a module constant: from its annotation or from every assignment; none when a function assigns it."""
        file, name = definition.file, definition.qualname
        tree = self.model.tree(file)
        if tree is None:
            return None
        scope = self.model.scope(tree)
        bindings = scope.all_bindings(name)
        for binding in bindings:
            if binding.annotation is not None:
                return self.annotation_type(binding.annotation, file)
        written = getattr(scope, "set_by_functions", None)
        if written is None:
            written = scope.set_by_functions = {item for node in (all_nodes(tree) if "global " in self.model.source(file) else ()) if isinstance(node, ast.Global) for item in node.names}
        if name in written:
            return None
        return self._after_changes(self._merged_bindings([(binding, False) for binding in bindings], file), name, scope)

    # ---------- bindings ----------
    def _binding_type(self, binding, file):
        kind = binding.kind
        if kind == "assign":
            return self._unpacked(self.type_of(binding.value, file), binding)
        if kind == "annotation":
            return self._annotated_binding(binding, file)
        if kind == "for":
            return self._unpacked(self.element_type(self.type_of(binding.value, file), bool(binding.is_async)), binding)
        if kind == "with":
            return self._unpacked(self._entered(self.type_of(binding.value, file), bool(binding.is_async)), binding)
        if kind == "augment":
            return self._augmented(binding, file)
        if kind == "parameter":
            return self._parameter_type(binding, file)
        if kind == "except":
            caught = self.type_of(binding.value, file) if not isinstance(binding.value, ast.Tuple) else None
            return self.instantiate(caught, "annotation") if caught is not None and caught.kind == "class" else None
        if kind in ("import", "function", "class"):
            return self.definition_type(self.model.binding_definition(binding, file))
        return None

    def _annotated_binding(self, binding, file):
        declared = self.annotation_type(binding.annotation, file)
        value = self.type_of(binding.value, file) if declared is not None and binding.value is not None else None
        if value is None:
            return declared
        return declared.replace(optional=value.kind == "none" or declared.optional and value.optional)

    def _unpacked(self, found, binding):
        if binding.path is None:
            return None
        for index in binding.path:
            if found is None or found.optional:
                return None
            if found.kind == "instance" and found.name == "builtins.tuple":
                if found.params and found.params[-1] is Ellipsis:
                    found = found.params[0]
                else:
                    found = found.params[index] if index < len(found.params) else None
            else:
                found = self.element_type(found)
        return found

    def _augmented(self, binding, file):
        return self._merged_bindings([(binding, False)], file)

    def _parameter_type(self, binding, file):
        parameter, node = binding.parameter, binding.statement
        if parameter.kind in ("vararg", "kwarg"):
            found = self.annotation_type(parameter.annotation, file, node)
            if parameter.kind == "kwarg":
                return builtin("dict", (builtin("str"), found), source="annotation")
            return builtin("tuple", (found, Ellipsis) if found is not None else (), source="annotation")
        if parameter.annotation is not None:
            found = self.annotation_type(parameter.annotation, file, node)
            if found is not None and isinstance(parameter.default, ast.Constant) and parameter.default.value is None:
                found = found.replace(optional=True)
            return found
        info = self.model.function_info(node, file) if isinstance(node, FUNCTION_NODES) else None
        if info is None or info.cls is None or parameter.index != 0:
            return None
        if info.is_classmethod or info.name == "__new__":
            return self.class_type(info.cls)
        if info.is_static or None in info.decorators or self.model.is_subclass(info.cls, "builtins.type"):
            return None   # an unknown decorator may pass something else; self of a metaclass is a class
        return self.instance_of(info.cls, "annotation")

    def _entered(self, manager, is_async):
        """What `with manager as x` gives."""
        if manager is None or manager.kind != "instance":
            return None
        if manager.name in MANAGERS_OF_WITH:
            return manager.params[0] if manager.params else None
        found = self.method_result(manager, "__aenter__" if is_async else "__enter__")
        if is_async:
            return found.params[0] if found is not None and found.kind == "coroutine" else None
        return found

    # ---------- elements ----------
    def element_type(self, container, is_async=False):
        """Type of one element of `for x in container`; None when it is not known."""
        if container is None:
            return None
        name, params = container.name, container.params
        if container.kind == "queryset":
            return params[-1] if params else None
        if container.kind == "class":   # for status in Status
            info = self.model.class_info(container.definition) if container.definition is not None else None
            return self.instance_of(info, "literal") if info is not None and self.model.is_subclass(info, "enum.Enum") else None
        if container.kind != "instance":
            return None
        if name in ("builtins.str", "builtins.bytes", "builtins.range"):
            return builtin("str" if name == "builtins.str" else "int", source="call")
        if name == "builtins.tuple":
            return params[0] if params and params[-1] is Ellipsis else merge(params)
        if name == "collections.abc.ItemsView":
            return builtin("tuple", params, source="call") if len(params) == 2 else None
        if name in SEQUENCES or name in MAPPINGS:
            return params[0] if params else None
        found = self.method_result(container, "__aiter__" if is_async else "__iter__")
        return self.element_type(found) if found is not None and found.name != name and found.params else None

    def _subscript(self, node, file, function):
        container = self.type_of(node.value, file, function)
        if container is None:
            return None
        index, is_slice = node.slice, isinstance(node.slice, ast.Slice)
        if container.kind == "queryset":
            if is_slice and index.step is not None:
                return builtin("list", (self.element_type(container),), source="call")
            return container.replace(source="call") if is_slice else self.element_type(container)
        if container.kind != "instance":
            return None
        name, params = container.name, container.params
        if is_slice:
            whole = name in INDEXED or name in ("builtins.str", "builtins.bytes") or name == "builtins.tuple" and Ellipsis in params
            return container.replace(source="call", optional=False) if whole else None
        if name == "builtins.str":
            return builtin("str", source="call")
        if name == "builtins.tuple":
            return self._tuple_item(params, index)
        if name in INDEXED:
            return params[0] if params else None
        if name in MAPPINGS:
            return params[1] if len(params) == 2 else None
        return self.method_result(container, "__getitem__")

    @staticmethod
    def _tuple_item(params, index):
        if params and params[-1] is Ellipsis:
            return params[0]
        position = constant_value(index)
        if isinstance(index, ast.UnaryOp) and isinstance(index.op, ast.USub) and type(constant_value(index.operand)) is int:
            position = -index.operand.value
        return params[position] if type(position) is int and -len(params) <= position < len(params) else None

    # ---------- annotations ----------
    def annotation_type(self, node, file, scope_node=None):
        """Type a value with this annotation has; None for Any, a union of several types, a type variable."""
        found = self._annotation(node, file, scope_node, 0)
        return found.replace(source="annotation") if found is not None else None

    def _annotation(self, node, file, scope_node, depth):
        if node is None or depth > 12:
            return None
        if isinstance(node, ast.Constant):
            if node.value is None:
                return none_type()
            if not isinstance(node.value, str):
                return None
            try:
                parsed = ast.parse(node.value.strip(), mode="eval").body
            except (SyntaxError, ValueError):
                return None
            return self._annotation(place_at(parsed, node), file, scope_node, depth + 1)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            return self._union([node], file, scope_node, depth)
        if isinstance(node, ast.Subscript):
            return self._generic(node, file, scope_node, depth)
        definition = self._annotation_name(node, file, scope_node)
        if definition is None:
            return None
        name = definition.name
        if name == "typing.Self":
            cls = self.model.enclosing_class(node, file)
            return self.instance_of(cls, "annotation") if cls is not None else None
        if name in NO_TYPE:
            return None
        if definition.kind == "constant":
            return self._alias(definition, depth)
        if definition.kind not in ("class", "unknown") or name.startswith("typing.") and library.class_entry(name) is None:
            return None
        return self.instantiate(TypeInfo("class", name, definition=definition), "annotation")

    def _annotation_name(self, node, file, scope_node):
        """Definition of a plain name in an annotation; None when branches of an if define it differently."""
        if dotted_text(node) is None:
            return None
        inside = scope_node if isinstance(scope_node, FUNCTION_NODES) else None
        definition = self.model.resolve(node, file, function=inside)
        return definition if definition is not None and not definition.ambiguous else None

    def _alias(self, definition, depth):
        """Name = dict[str, int], UserId = NewType("UserId", int)."""
        statement, file = definition.node, definition.file
        value = getattr(statement, "value", None)
        if isinstance(value, ast.Call):
            called = self.model.resolve(value.func, file)
            if called is not None and called.name == "typing.NewType" and len(value.args) == 2:
                return self._annotation(value.args[1], file, None, depth + 1)
            found = self.type_of(value, file)
            return self.instantiate(found, "annotation") if found is not None and found.kind == "class" else None
        if isinstance(value, (ast.Subscript, ast.BinOp)):
            return self._annotation(value, file, None, depth + 1)
        return None

    def _union(self, nodes, file, scope_node, depth):
        flat, pending = [], list(nodes)
        while pending:
            part = pending.pop()
            if isinstance(part, ast.BinOp) and isinstance(part.op, ast.BitOr):
                pending += [part.left, part.right]
            else:
                flat.append(part)
        return merge([self._annotation(part, file, scope_node, depth + 1) for part in flat])

    def _generic(self, node, file, scope_node, depth):
        base = self._annotation_name(node.value, file, scope_node)
        if base is None:
            return None
        arguments, name = list(node.slice.elts) if isinstance(node.slice, ast.Tuple) else [node.slice], base.name
        if name == "typing.Literal":
            return merge([self.type_of(part, file) for part in arguments])
        if name == "typing.Union":
            return self._union(arguments, file, scope_node, depth)
        if name in KEEP_FIRST_ARGUMENT or name == "typing.Optional":
            found = self._annotation(arguments[0], file, scope_node, depth + 1)
            return found.replace(optional=True) if found is not None and name == "typing.Optional" and found.kind != "none" else found
        endless = len(arguments) == 2 and isinstance(arguments[1], ast.Constant) and arguments[1].value is Ellipsis
        inner = [None if isinstance(part, ast.List) or constant_value(part) is Ellipsis
                 else self._annotation(part, file, scope_node, depth + 1) for part in arguments]
        if name == "builtins.type":
            found = inner[0]
            if found is None or found.kind not in ("instance", "queryset", "manager") or found.optional:
                return None
            return TypeInfo("class", found.name, definition=found.definition)
        if name == "builtins.tuple":
            return builtin("tuple", (inner[0], Ellipsis) if endless and inner[0] is not None else () if endless else inner)
        if name == "collections.abc.Callable":
            return TypeInfo("function", name, inner[-1:] if len(inner) == 2 else ())
        if name in ("collections.abc.Awaitable", "collections.abc.Coroutine"):
            return coroutine(inner[-1])
        if base.kind not in ("class", "unknown") or name.startswith("typing.") and library.class_entry(name) is None:
            return None
        if name in ("collections.abc.Generator", "collections.abc.AsyncGenerator"):
            inner = inner[:1]
        return self.instantiate(TypeInfo("class", name, definition=base), "annotation", inner)

    # ---------- objects of a class ----------
    @staticmethod
    def class_type(info):
        return TypeInfo("class", info.name, source="literal", definition=info.definition)

    def instance_of(self, info, source, params=()):
        """Type of an object of a project class; querysets and managers get the model they are used with."""
        kind = "instance"
        if self.model.is_subclass(info, BASE_MANAGER):   # first: Manager.from_queryset(X) has the methods of X too
            kind = "manager"
        elif self.model.is_subclass(info, QUERYSET):
            kind = "queryset"
        if kind != "instance" and not params:
            owners = self.model.django.models_of_manager(info)
            params = (self.instance_of(owners[0], "field"),) if len(owners) == 1 else (None,)
        return TypeInfo(kind, info.name, params, source=source, definition=info.definition)

    def instantiate(self, class_type, source, params=()):
        """Object of a class type."""
        info = self.model.class_info(class_type.definition) if class_type.definition is not None else None
        if info is not None:
            return self.instance_of(info, source, params)
        name = library.canonical(class_type.name)
        bases = library.mro(name) if library.class_entry(name) else [name]
        kind = "manager" if BASE_MANAGER in bases else "queryset" if QUERYSET in bases else "instance"
        if kind != "instance":
            params = tuple(params)[:1] or (None,)
        return TypeInfo(kind, name, params, source=source, definition=class_type.definition)

    def from_text(self, text, receiver, source, argument=None):
        """Type of a table text (model/library.py); argument(index) gives the type of an argument of the call."""
        if text and text.startswith("await "):
            return coroutine(self.from_text(text[6:], receiver, source, argument), source)
        text = text[2:] if text and text.startswith("()") else text
        if not text or text == "?":
            return None
        optional, text = text.endswith("?"), text[:-1] if text.endswith("?") else text
        if text == "None":
            return none_type(source)
        if text == "@":
            found = self.instantiate(receiver, source) if receiver is not None and receiver.kind == "class" else receiver
        elif text.startswith("$"):
            index = int(text[1:])
            found = receiver.params[index] if receiver is not None and index < len(receiver.params) else None
            found = None if found is Ellipsis else found
        elif text.startswith("#"):
            found = argument(int(text[1:])) if argument is not None else None
        else:
            name, _bracket, inside = text.partition("[")
            parts = split_arguments(inside[:-1]) if inside else ()
            params = tuple(Ellipsis if part == "..." else self.from_text(part, receiver, source, argument) for part in parts)
            name = name if "." in name else "builtins." + name
            if name == "builtins.tuple" and params == (None, Ellipsis):
                params = ()
            definition = Definition(kind="class", name=name, external=name.split(".")[0])
            found = self.instantiate(TypeInfo("class", name, definition=definition), source, params)
        return found.replace(optional=found.optional or optional, source=source) if found is not None else None


def split_arguments(text):
    """«a,b[c,d]» -> [a, b[c,d]]."""
    parts, depth, start = [], 0, 0
    for index, letter in enumerate(text):
        if letter == "[":
            depth += 1
        elif letter == "]":
            depth -= 1
        elif letter == "," and depth == 0:
            parts.append(text[start:index])
            start = index + 1
    return parts + [text[start:]]


def place_at(tree, node):
    """Names of a string annotation belong to the place of the string."""
    for item in ast.walk(tree):
        if hasattr(item, "lineno"):
            item.lineno, item.col_offset = node.lineno, node.col_offset
            item.end_lineno, item.end_col_offset = node.end_lineno, node.end_col_offset
    return tree
