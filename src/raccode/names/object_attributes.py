"""x.name is read, the class of x is known, and nobody gives an object of that class the name. The line stops the program with AttributeError when it runs.

Three sub-rules: object-attribute for classes of the project, read outside of classes; method-attribute for the same in a method, where who calls it is less certain;
builtin-attribute for str, list, dict and the like.
Silent when the class of x is not certain, one of its bases is not known, or the author asks for the name first."""
import abc
import ast
import builtins
import re

from raccode.model.base import ExternalClass, all_nodes, constant_value, dotted_text, is_test_path, last_part, parameters_of
from raccode.names.closed import MISSING, Answer
from raccode.names.own_attributes import FUNCTIONS, MADE_FOR_OTHERS, OPEN_BASES, OwnAttributes, reads_of
from raccode.names.queries import Hit

OF_EVERY_CLASS = {"choices", "labels", "values", "names", "objects", "query", "metadata", "registry"}   # a metaclass or a base of a library adds them
OF_A_CHOICE = {"value", "label", "name"}
OF_A_FORM = {"base_fields", "declared_fields", "media"}   # the metaclass of a form of Django writes them
FILLED_BY_ITS_LIBRARY = {"BaseFormSet", "BaseModelFormSet", "BaseInlineFormSet", "LazyObject", "SimpleLazyObject"}   # by formset_factory(), by the object behind it
NAMES_ASKED_WITH = {"hasattr", "getattr", "setattr", "delattr"}
KINDS_ASKED_WITH = {"isinstance", "type", "callable", "issubclass"}
SAID_TO_BE_KNOWN = re.compile(r"#.*(?:type:\s*ignore|pyright:\s*ignore|pylint:\s*disable|noqa|\bAttributeError\b)")
NAMED_BY_ANNOTATE = re.compile(r"__(?:sum|count|avg|min|max|stddev|variance)$")
COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
WRITTEN_BY_PYTHON = re.compile(r"_[A-Za-z]\w*?__\w*[^_]$")   # x._Box__size, the name of a private attribute
ONLY_READS_THE_ROW = {"save", "refresh_from_db", "full_clean", "clean"}


def gives_a_value(node, name):
    return any(isinstance(item, ast.Name) and item.id == name and not isinstance(item.ctx, ast.Load) for item in ast.walk(node))


def is_a_protocol(info):
    """class Events(Protocol): the object that comes is of another class, that does not name this one."""
    return any(last_part(dotted_text(base.value if isinstance(base, ast.Subscript) else base) or "") == "Protocol"
               for item in info.mro if not isinstance(item, ExternalClass) for base in item.node.bases)


class ObjectAttributes:
    def __init__(self, offers, own=None):
        self.model, self.offers = offers.model, offers
        self.own = own or OwnAttributes(offers)
        self.is_made = lambda info: None   # False: no code that runs makes an object of the class
        self._parents, self._bare, self._own_reads = {}, {}, {}
        self._classes = {}

    def find(self, file):
        """One hit for a name of a class in a function: the first place that reads it."""
        tree = None if is_test_path(file) else self.model.tree(file)
        return self._hits(all_nodes(tree), file) if tree is not None else ()

    def find_in(self, node, file):
        """The mistakes in one statement or expression."""
        return self._hits(ast.walk(node), file)

    def _hits(self, nodes, file):
        told = set()
        own_reads = self._reads_of_library_children(file, self.model.tree(file))
        for node in nodes:
            if not isinstance(node, ast.Attribute) or not isinstance(node.ctx, ast.Load) or node.attr.startswith("__") and node.attr.endswith("__"):
                continue
            self.offers.budget.check()
            if isinstance(node.value, ast.Name) and node.value.id in ("self", "cls") and self.model.enclosing_class(node, file) is not None:
                info = own_reads.get(id(node))
                found = ("object-attribute", self._answer(info, node, file, node.value.id == "cls", is_own=True)) if info is not None else None
            else:
                found = self._of_value(node, file)
            if found is None or found[1] is None:
                continue
            function = self.model.enclosing_function(node, file)
            key = (function.key if function is not None else None, ast.unparse(node))
            if key not in told and not self._is_asked_first(node, file, function):
                told.add(key)
                yield Hit(sub_rule="method-attribute" if found[0] == "object-attribute" and self.model.enclosing_class(node, file) is not None else found[0], file=file, line=node.lineno, name=key[1], answer=found[1])

    def _reads_of_library_children(self, file, tree):
        """{id(self.x): class} where the class has a base of a library whose names are known; without such a base own-attribute looks."""
        if file in self._own_reads and self._own_reads[file][0] is tree:
            return self._own_reads[file][1]
        reads = {}
        self._own_reads[file] = tree, reads
        for cls in (node for node in all_nodes(tree) if isinstance(node, ast.ClassDef) and node.bases and not MADE_FOR_OTHERS.search(node.name)):
            found = [read for method in cls.body if isinstance(method, FUNCTIONS) for read in reads_of(method)]
            info = self.model.enclosing_class(found[0], file) if found else None
            if info is not None and info.node is cls and any(isinstance(item, ExternalClass) and item.name not in OPEN_BASES for item in info.mro):
                reads.update((id(read), info) for read in found)
        return reads

    # ---------- the class of the value ----------
    def _of_value(self, node, file):
        if isinstance(node.value, ast.Name) and self._is_bare_parameter(node.value, file):
            return None
        found = self.model.type_of(node.value, file)
        if found is None or found.kind not in ("instance", "class"):
            return None
        info = self.model.class_info(found.definition) if found.definition is not None else None
        if info is not None and found.kind == "instance" and any("__get__" in item.own_methods for item in info.mro if not isinstance(item, ExternalClass)):   # what __get__ returns comes, not the object itself
            return None
        answer = self._answer(info, node, file, found.kind == "class") if info is not None else self._builtin_answer(found, node, file)
        if info is None and answer is not None and self._hides_an_import(node.value, file):
            return "builtin-attribute", answer
        if answer is None or self._is_in_doubt(node.value, file) or self._returns_another(node.value, found, file):   # the dear questions last
            return None
        if info is not None and found.kind == "instance" and self.is_made(info) is False:   # nobody makes an object of the class: it only describes the one that comes
            return None
        return "object-attribute" if info is not None else "builtin-attribute", answer

    def _is_bare_parameter(self, value, file):
        """def show(box): box.size, nothing says what box is; most names are of this kind, and the answer costs nothing."""
        function = self.model.enclosing_function(value, file)
        if function is None:
            return False
        if function.key not in self._bare:
            given = {node.id for node in ast.walk(function.node) if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load)}
            self._bare[function.key] = {item.name for item in parameters_of(function.node) if item.annotation is None and item.default is None} - given - {"self", "cls"}
        return value.id in self._bare[function.key]

    def _builtin_answer(self, found, node, file):
        home, _, name = (found.name or "").rpartition(".")
        kind = getattr(builtins, name, None) if home == "builtins" else None
        if found.kind != "instance" or not isinstance(kind, type) or kind is object or hasattr(kind, node.attr):
            return None
        if not self._hides_an_import(node.value, file) and not self._is_proven(node.value, file) or node.attr in OF_A_CHOICE and self._is_changed_before(node.value, file):
            return None
        return Answer(state=MISSING, part=node.attr, owner=name, kind="attribute", known={item for item in dir(kind) if not item.startswith("_")})

    def _is_in_doubt(self, value, file):
        """The class the model gives the value is not sure: the name is given several values, comes out of a tuple, or its annotation is not what the code does."""
        if self._is_config_of_dicts(value, file):
            return True
        if isinstance(value, ast.Attribute):
            return self._is_stored_otherwise(value, file)
        function = self.model.enclosing_function(value, file) if isinstance(value, ast.Name) else None
        if function is None:
            return False
        function = self._that_gives(value.id, function)
        parameters = parameters_of(function.node)
        given = next((item for item in parameters if item.name == value.id), None)
        if given is not None and given is parameters[0] and function.cls is not None and not function.is_static and value.id not in ("self", "cls"):   # def find(user): in a class
            return True
        last = self._binding_before(value, function, file)
        bindings = [last] if last is not None else self._bindings(value.id, function, file)
        if given is not None and last is None:
            if given.kind in ("vararg", "kwarg") or any(not self._is_same(item, value, file) for item in bindings):
                return True
            if given.annotation is None or given.default is None or isinstance(given.default, ast.Constant) and given.default.value in (None, Ellipsis):
                return False
            says = self.model.type_of(given.default, file)
            return says is not None and says.kind == "instance" and last_part(says.name or "") not in ast.unparse(given.annotation)
        if len(bindings) > 1:
            return any(not self._is_same(item, value, file) for item in bindings)
        for item in bindings:
            if item is None:
                return True
            over = self.model.type_of(item.iter, file) if isinstance(item, (ast.For, ast.AsyncFor, ast.comprehension)) else None
            if over is not None and last_part(over.name or "") == "dict" and not isinstance(item.iter, (ast.Dict, ast.DictComp)):
                return True   # the keys of a dict only an annotation speaks of
        return False

    def _that_gives(self, name, function):
        """The function around whose parameter or variable the name is: a function inside reads those of the outer one."""
        around = function
        while around is not None:
            if any(item.name == name for item in parameters_of(around.node)) or gives_a_value(around.node, name):
                return around
            around = around.outer if isinstance(getattr(around.outer, "node", None), FUNCTIONS) else None
        return function

    def _is_config_of_dicts(self, value, file):
        """OmegaConf and Hydra give a DictConfig where the annotation names the dataclass it was made after."""
        found = self.model.type_of(value, file)
        info = self.model.class_info(found.definition) if found is not None and found.definition is not None else None
        if info is None or not any(last_part(item or "") in ("dataclass", "define", "attrs", "frozen") for item in info.decorators):
            return False
        return any(re.search(r"^\s*(?:from|import)\s+(?:omegaconf|hydra)\b", self.model.source(path), re.M) for word in ("omegaconf", "hydra") for path in self.model.files_with(word) if path.endswith(".py"))

    def _bindings(self, name, function, file):
        """What gives the name a value in the function: the value of an assignment, the statement of a loop or with, None for a part of a tuple and the rest."""
        up, found = self._parents_of(file), []
        for node in ast.walk(function.node):
            if isinstance(node, ast.Name) and node.id == name and not isinstance(node.ctx, ast.Load):
                above = up.get(id(node))
                if isinstance(above, ast.comprehension) or isinstance(above, ast.Tuple) and isinstance(up.get(id(above)), ast.comprehension):   # a name of the comprehension alone
                    continue
                if isinstance(above, (ast.Assign, ast.AnnAssign, ast.NamedExpr)):
                    found += [above.value] if above.value is not None else []
                else:
                    found.append(above if isinstance(above, (ast.For, ast.AsyncFor, ast.withitem)) else None)
        return found

    def _binding_before(self, value, function, file):
        """The one that surely gives the name the value read here: the nearest in the blocks around, no other between them. None: not certain."""
        name, up, node = value.id, self._parents_of(file), value
        while node is not function.node and id(node) in up:
            above = up[id(node)]
            if isinstance(above, COMPREHENSIONS):
                made = next((item for item in above.generators if isinstance(item.target, ast.Name) and item.target.id == name), None)
                if made is not None and node is not made.iter:
                    return made
            block = next((part for part in (getattr(above, field, None) for field in ("body", "orelse", "finalbody")) if isinstance(part, list) and any(item is node for item in part)), None)
            for sibling in reversed(block[:next(place for place, item in enumerate(block) if item is node)]) if block else ():
                if isinstance(sibling, ast.Assign) and any(isinstance(target, ast.Name) and target.id == name for target in sibling.targets):
                    return sibling.value
                if gives_a_value(sibling, name):
                    return None
            if isinstance(above, (ast.For, ast.AsyncFor, ast.While)) and any(gives_a_value(item, name) for item in above.body):
                return None
            if isinstance(above, (ast.For, ast.AsyncFor)) and block is above.body and isinstance(above.target, ast.Name) and above.target.id == name:
                return above
            if isinstance(above, (ast.With, ast.AsyncWith)) and any(item.optional_vars is not None and gives_a_value(item.optional_vars, name) for item in above.items):
                return next((item for item in above.items if isinstance(item.optional_vars, ast.Name) and item.optional_vars.id == name), None)
            if isinstance(above, ast.Try) and block is not above.body and any(gives_a_value(item, name) for item in above.body):
                return None
            node = above
        return None

    def _is_same(self, binding, value, file):
        """The binding gives the name the class the model says it has; None is no other class."""
        if binding is None or not isinstance(binding, ast.expr):
            return False
        if isinstance(binding, ast.Constant) and binding.value is None:
            return True
        gives, said = self.model.type_of(binding, file), self.model.type_of(value, file)
        return gives is not None and said is not None and (gives.name, gives.kind) == (said.name, said.kind)

    def _is_stored_otherwise(self, value, file):
        """Somebody gives an attribute of this name a value of another class than the one read here."""
        said, holder = self.model.type_of(value, file), self.model.type_of(value.value, file)
        info = self.model.class_info(holder.definition) if holder is not None and holder.definition is not None else None
        if info is not None and self._is_filled_by_setattr(info):
            return True
        stored = [(node, place) for _receiver, node, _statement, place in self.model.stores_of(value.attr)]
        for item in [*info.mro, *self.model.subclasses(info)] if info is not None else ():
            member = item.own_attributes.get(value.attr) if not isinstance(item, ExternalClass) else None
            stored += [(node, item.file) for node, function, _statement in member.assignments if function is not None] if member is not None else []   # self.x = ...
        for node, place in stored:
            if not isinstance(node, ast.expr) or isinstance(node, ast.Constant) and node.value is None:
                continue
            gives = self.model.type_of(node, place)
            if gives is not None and said is not None and not self._is_one_of(gives, said) or self._returns_another(node, said, place):
                return True
        return False

    def _is_filled_by_setattr(self, info):
        """setattr(Context, key, plugin): the attributes of the class get other values than the ones it was written with."""
        family = {info.name, *(item.name for item in self.model.subclasses(info))}
        for site in self.model.calls_named("setattr", tests=False):
            if len(site.node.args) == 3 and not isinstance(site.node.args[1], ast.Constant):
                found = self.model.type_of(site.node.args[0], site.file)
                if found is not None and found.name in family:
                    return True
        return False

    def _returns_another(self, value, found, file):
        """The value comes from a function whose annotation says one class and whose return statements, or those of the method in a subclass, give another."""
        for call in self._sources(value, file):
            targets = self.model.resolve_call(call, file) if isinstance(call, ast.Call) else ()
            for target in [*targets, *(item.own_methods[target.name] for target in targets if target.cls is not None for item in self.model.subclasses(target.cls) if target.name in item.own_methods)]:
                if getattr(target.node, "returns", None) is None:
                    continue
                for node in all_nodes(target.node):
                    if isinstance(node, ast.Return) and node.value is not None and self.model.enclosing_function(node, target.file) is target:
                        gives = self.model.type_of(node.value, target.file)
                        if self._is_row_saved(node.value, target):
                            return True
                        if gives is not None and gives.kind == "instance" and not self._is_one_of(gives, found):
                            return True
        return False

    def _is_row_saved(self, value, target):
        """return super().save(commit): a form or a serializer gives the row it saved, not the class the annotation names."""
        for call in self._sources(value, target.file):
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr in ("save", "create", "update") and (
                    isinstance(call.func.value, ast.Call) and dotted_text(call.func.value.func) == "super" or "serializer" in ast.unparse(call.func.value).lower() or "form" in ast.unparse(call.func.value).lower()):
                return True
        return False

    def _is_one_of(self, gives, said):
        if gives.name == said.name or last_part(gives.name or "") in ("None", "NoneType"):
            return True
        info = self.model.class_info(gives.definition) if gives.definition is not None else None
        if info is None:
            return last_part(gives.name or "") == last_part(said.name or "")
        return any(item.name == said.name for item in info.mro)

    def _is_changed_before(self, value, file):
        """The field got another value, or a method of its object ran, before it was read: a field with choices then holds the member and not its text."""
        function = self.model.enclosing_function(value, file)
        if function is None:
            return False
        if isinstance(value, ast.Name):
            given = [node.value for node in ast.walk(function.node) if isinstance(node, ast.Assign)
                     and any(isinstance(target, ast.Name) and target.id == value.id for target in node.targets)]
            if len(given) != 1:
                return True
            value = given[0]
        if not isinstance(value, ast.Attribute):
            return False
        holder, whole = ast.unparse(value.value), ast.unparse(value)
        for node in ast.walk(function.node):
            if getattr(node, "lineno", value.lineno) >= value.lineno:
                continue
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr not in ONLY_READS_THE_ROW and ast.unparse(node.func.value) == holder:
                return True
            if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store) and ast.unparse(node) == whole:
                return True
        return False

    def _is_proven(self, value, file, depth=0):
        """The code itself makes the value: written out, built by a type of Python, by a method of such a value, by a function whose every return does so,
        a column of a table. An annotation alone is too often wrong for a str or a dict."""
        if isinstance(value, (ast.Constant, ast.JoinedStr, ast.List, ast.Tuple, ast.Dict, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp)):
            return True
        if isinstance(value, ast.Name):
            function = self.model.enclosing_function(value, file)
            if function is None:
                bindings = [node.value for node in self.model.tree(file).body if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == value.id for target in node.targets)]
            else:
                last = self._binding_before(value, function, file)
                if last is None and any(item.name == value.id for item in parameters_of(function.node)):
                    return False
                bindings = [last] if last is not None else self._bindings(value.id, function, file)
            if len(bindings) != 1:
                return False
            return isinstance(bindings[0], ast.expr) and depth < 4 and self._is_proven(bindings[0], file, depth + 1)
        if isinstance(value, ast.Attribute):
            holder = self.model.type_of(value.value, file)
            info = self.model.class_info(holder.definition) if holder is not None and holder.definition is not None else None
            row = self.model.django.model_of_class(info) if info is not None else None
            return row is not None and value.attr in row.fields and (row.fields[value.attr].class_name or "").startswith("django.")   # another field may give what it likes
        if not isinstance(value, ast.Call) or depth >= 4:
            return False
        if isinstance(value.func, ast.Name) and isinstance(getattr(builtins, value.func.id, None), type) or isinstance(value.func, ast.Name) and value.func.id in ("input", "sorted", "repr"):
            return self.model.resolve(value.func, file) is None or not self.model.resolve_call(value, file)
        targets = self.model.resolve_call(value, file)
        if targets:
            return all(self._returns_proven(target, depth) for target in targets)
        if isinstance(value.func, ast.Attribute):
            holder = self.model.type_of(value.func.value, file)
            home, _, name = ((holder.name if holder is not None else None) or "").rpartition(".")
            return home == "builtins" and hasattr(getattr(builtins, name, None), value.func.attr)
        return False

    def _returns_proven(self, target, depth):
        returns = [node for node in all_nodes(target.node) if isinstance(node, ast.Return) and self.model.enclosing_function(node, target.file) is target]
        return bool(returns) and not target.node.decorator_list and all(node.value is not None and self._is_proven(node.value, target.file, depth + 1) for node in returns)

    def _hides_an_import(self, value, file):
        """def send(status: str): ... status.HTTP_200_OK: the name of the function hides the module the file imports under the same name."""
        function = self.model.enclosing_function(value, file) if isinstance(value, ast.Name) else None
        if function is None or not any(isinstance(node, (ast.Import, ast.ImportFrom)) and any((alias.asname or alias.name) == value.id for alias in node.names) for node in self.model.tree(file).body):
            return False
        return any(item.name == value.id for item in parameters_of(function.node)) or bool(self._bindings(value.id, function, file)) and self._binding_before(value, function, file) is None or isinstance(
            self._binding_before(value, function, file), (ast.expr, ast.For, ast.AsyncFor))

    def _sources(self, value, file):
        """The expressions a name of the function is given, else the value itself."""
        function = self.model.enclosing_function(value, file) if isinstance(value, ast.Name) else None
        if function is None:
            return [] if isinstance(value, ast.Name) else [value]
        found = [node.value for node in ast.walk(function.node) if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None
                 and any(isinstance(target, ast.Name) and target.id == value.id for target in (node.targets if isinstance(node, ast.Assign) else [node.target]))]
        return [item.value if isinstance(item, ast.Await) else item for item in found]

    # ---------- the names of the class ----------
    def _answer(self, info, node, file, is_class, is_own=False):
        name = node.attr
        if is_class and (hasattr(abc.ABCMeta, name) or name in OF_EVERY_CLASS):
            return None
        self.offers.file = file
        answer = self.offers.attribute(info, name)
        if answer.state != MISSING or WRITTEN_BY_PYTHON.match(name) or NAMED_BY_ANNOTATE.search(name):
            return None
        foreign = [item for item in info.mro if isinstance(item, ExternalClass) and item.name not in OPEN_BASES]
        own = [item for item in info.mro if not isinstance(item, ExternalClass)]
        if any("__table__" in item.attributes or "__new__" in item.own_methods or any(isinstance(base, ast.Call) for base in item.node.bases) for item in own) or any(last_part(item.name) in FILLED_BY_ITS_LIBRARY or item.name == "builtins.type" for item in info.mro if isinstance(item, ExternalClass)):   # a metaclass: cls is the class it makes
            return None
        if is_class and any(self._is_of_metaclass(item, name) for item in own) or any(self._is_in_slots(item, name) for item in own):
            return None
        if is_a_protocol(info) or name in OF_A_FORM and any(".forms." in item.name for item in foreign):
            return None
        if name.startswith("_") and foreign or self.stands_in(info) or not self.own.is_whole(info, is_at_hand=not is_own):   # a private name of a library is not in its list
            return None
        if any(map(self.own.fills_itself, own)) or self.own.is_given_aside(info, name):
            return None
        return answer

    def _is_of_metaclass(self, info, name):
        """A metaclass of the project gives the class the name: metaclass=Meta, @add_metaclass(Meta), class Box(with_metaclass(Meta))."""
        given = [item.value for item in info.node.keywords if item.arg == "metaclass"]
        given += [part for item in [*info.node.decorator_list, *info.node.bases] if isinstance(item, ast.Call) and "metaclass" in ast.unparse(item.func) for part in item.args]
        found = [self.model.class_info(self.model.resolve(item, info.file)) if isinstance(item, (ast.Name, ast.Attribute)) else None for item in given]
        return any(item is not None and self.offers.attribute(item, name).state != MISSING for item in found)

    @staticmethod
    def _is_in_slots(info, name):
        """__slots__ = ("size",): the class has the name; __slots__ = _fields: any may be there."""
        slots = info.attributes.get("__slots__")
        value = slots.value if slots is not None else None
        return value is not None and (not isinstance(value, (ast.Tuple, ast.List, ast.Set, ast.Constant, ast.Dict)) or any(isinstance(item, ast.Constant) and item.value == name for item in ast.walk(value)))

    def stands_in(self, info):
        """The class is written twice in its file, or in a try or an if, or its name is given another value (Box = Box()): another thing of this name may be the one that runs."""
        if info.key not in self._classes:
            twice = sum(isinstance(item, ast.ClassDef) and item.name == info.short_name or isinstance(item, ast.Name) and item.id == info.short_name and isinstance(item.ctx, ast.Store)
                        for item in all_nodes(self.model.tree(info.file))) > 1
            self._classes[info.key] = twice or self.stands_in_for_another(info.node, info.file)
        return self._classes[info.key]

    def stands_in_for_another(self, node, file):
        """The definition stands in a try or an if of its scope."""
        up = self._parents_of(file)
        while id(node) in up:
            node = up[id(node)]
            if isinstance(node, (ast.ClassDef, *FUNCTIONS)):
                return False
            if isinstance(node, (ast.Try, ast.If, ast.ExceptHandler)):
                return True
        return False

    def _parents_of(self, file):
        if file not in self._parents:
            tree = self.model.tree(file)
            self._parents[file] = {id(child): node for node in all_nodes(tree) for child in ast.iter_child_nodes(node)} if tree is not None else {}
        return self._parents[file]

    # ---------- the author knows ----------
    def _is_asked_first(self, node, file, function):
        lines = (self.model.source(file) or "").split("\n")
        if any(SAID_TO_BE_KNOWN.search(line) for line in lines[node.lineno - 1:node.end_lineno]):
            return True
        up, item = self._parents_of(file), node
        while id(item) in up:
            above = up[id(item)]
            if isinstance(above, ast.Try) and any(part is item for part in above.body) and any(
                    "AttributeError" in ast.unparse(handler.type) for handler in above.handlers if handler.type is not None):
                return True
            item = above
        holder, cls = ast.unparse(node.value), self.model.enclosing_class(node, file)
        for call in ast.walk(function.node if function is not None else self.model.tree(file)):
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.args:
                if call.func.id in NAMES_ASKED_WITH and len(call.args) > 1 and (constant_value(call.args[1]) == node.attr or call.func.id != "setattr" and ast.unparse(call.args[0]) == holder):
                    return True
                if call.func.id in KINDS_ASKED_WITH and ast.unparse(call.args[0]) == holder:
                    return True
        return cls is not None and cls.node is not None and any(
            isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "hasattr" and len(call.args) > 1 and constant_value(call.args[1]) == node.attr
            for call in ast.walk(cls.node))
