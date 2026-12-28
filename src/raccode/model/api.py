"""A model of a whole Python project that review rules ask instead of guessing by names.

    model = ProjectModel(root)
    model.resolve("Order", "shop/views.py")       what a name points to, through imports and re-exports
    model.class_info("shop.models.Order")         bases, mro, attributes, methods
    model.type_of(node, "shop/views.py")          type of an expression, None when it is not certain
    model.resolve_call(call, "shop/views.py")     the functions a call runs
    model.django, model.web                       models, relations, serializers, views, routes, tables

Reads code with ast only, never imports the project. An answer that is not proven is None: a rule stays silent then.
"""
import ast
import itertools

from raccode.model import library
from raccode.model.base import (
    all_nodes, FUNCTION_NODES, AttributeInfo, CallSite, Definition, ExternalClass, ExternalMethod, TypeInfo, block_statements,
    child_blocks, dotted_text, is_test_path, last_part, own_nodes, parameters_of, place_of,
)
from raccode.model.index import CONDITIONAL, FALLBACK, ModuleMap, ProjectFiles
from raccode.model.scopes import Scope, comprehension_binding, expressions_around, lambda_parameter, locate

BUILTIN_CLASSES = library.BUILTIN_CLASSES
NAMING_STATEMENTS = (ast.Assign, ast.AnnAssign, ast.AugAssign) + ((ast.TypeAlias,) if hasattr(ast, "TypeAlias") else ())   # type Row = ..., Python 3.12
ASSIGNING_NODES = (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.For, ast.AsyncFor, ast.withitem, ast.NamedExpr)
MUTATORS = {"append", "extend", "insert", "add", "update", "setdefault", "remove", "pop", "clear", "discard", "appendleft", "popitem"}
NOT_BASES = {"typing.Generic", "typing.Protocol", "builtins.object"}   # say nothing about the members of a class


class FunctionInfo:
    """A def of the project: name, qualname, dotted, file, line, node, cls (ClassInfo or None)."""

    def __init__(self, model, node, file, qualname, cls=None, outer=None):
        self._model, self._node, self.file, self.qualname = model, node, file, qualname
        self.cls, self.outer = cls, outer
        self.name, self.line = node.name, node.lineno
        self.is_async = isinstance(node, ast.AsyncFunctionDef)
        self._decorators = self._parameters = None

    @property
    def node(self):
        """The def in the tree that is loaded now; an info whose file was forgotten asks for it each time and holds nothing."""
        return self._node if self._node is not None else self._model.function_node(self)

    def let_go(self):
        self._node = self._parameters = None

    @property
    def dotted(self):
        return "{}.{}".format(self._model.module_of(self.file), self.qualname)

    @property
    def decorators(self):
        """Resolved dotted names of the decorators; None for one that is not a plain name."""
        if self._decorators is None:
            self._decorators = [self._model.decorator_name(item, self.file, self.outer) for item in self.node.decorator_list]
        return self._decorators

    @property
    def parameters(self):
        if self._parameters is not None:
            return self._parameters
        found = parameters_of(self.node)
        if self._node is not None:
            self._parameters = found
        return found

    @property
    def is_property(self):
        return any(name in library.PROPERTY_DECORATORS for name in self.decorators)

    @property
    def is_static(self):
        return "staticmethod" in self.decorators or self.cls is not None and self.name == "__new__"

    @property
    def is_classmethod(self):
        return "classmethod" in self.decorators or self.cls is not None and self.name in ("__init_subclass__",
                                                                                          "__class_getitem__")

    @property
    def is_abstract(self):
        return any(name and last_part(name) in ("abstractmethod", "abstractproperty") for name in self.decorators)

    @property
    def key(self):
        return (self.file, self.line, self.name)

    def __eq__(self, other):
        return isinstance(other, FunctionInfo) and self.key == other.key

    def __hash__(self):
        return hash(self.key)

    def __repr__(self):
        return "FunctionInfo({}:{} {})".format(self.file, self.line, self.qualname)


class ClassInfo:
    """A class of the project. Members are read from its code on the first question."""

    def __init__(self, model, file, qualname, line, summary=None, node=None, outer=None):
        self._model, self.file, self.qualname, self.line = model, file, qualname, line
        self.name = "{}.{}".format(model.module_of(file), qualname)
        self.short_name = last_part(qualname)
        self.outer = outer   # FunctionInfo of a class made inside a function
        self._summary, self._node = summary, node
        self._named_bases = self._bases = self._mro = self._attributes = self._methods = self._all_attributes = self._all_methods = None
        self._decorators = None

    @property
    def key(self):
        return (self.file, self.qualname, self.line)

    def __eq__(self, other):
        return isinstance(other, ClassInfo) and self.key == other.key

    def __hash__(self):
        return hash(self.key)

    def __repr__(self):
        return "ClassInfo({}:{} {})".format(self.file, self.line, self.qualname)

    @property
    def node(self):
        if self._node is None:
            self._node = self._model.class_node(self.file, self.qualname, self.line)
        return self._node

    def may_have(self, name):
        """No when the summary of the file shows that the body of the class has no such method."""
        return self._methods is not None or not self._summary or name in self._summary[4]

    def let_go(self):
        """The members are read again from the tree of the next question."""
        self._node = self._attributes = self._methods = self._all_attributes = self._all_methods = None

    @property
    def definition(self):
        return Definition(kind="class", name=self.name, file=self.file, line=self.line, qualname=self.qualname,
                          _model=self._model)

    @property
    def named_bases(self):
        """What the names in the list of bases stand for, also when that cannot be."""
        if self._named_bases is None:
            self._named_bases = []   # a class that is its own base through a name clash ends here
            self._model.naming += 1
            try:
                self._named_bases = self._model.resolve_bases(self, self._summary)
            finally:
                self._model.naming -= 1
        return self._named_bases

    @property
    def bases(self):
        if self._bases is not None:
            return self._bases
        found = [None if base is None or self._model.leads_back(base, self) else base for base in self.named_bases]
        if not self._model.naming:   # class A(B.Inner) asks for the bases of B: what is seen then may be a part
            self._bases = found
        return found

    @property
    def mro(self):
        """[ClassInfo or ExternalClass] in the order Python looks for a member, as far as the bases are known."""
        if self._mro is not None:
            return self._mro
        self._mro = [self]
        found = linearize(self, [self._model.class_of_definition(base) for base in self.bases if base is not None])
        self._mro = found if not self._model.naming else None
        return found

    @property
    def unknown_base(self):
        """A base, or a base of a base, is not known: a member may come from it."""
        return any(isinstance(item, ExternalClass) and not item.known
                   or isinstance(item, ClassInfo) and any(base is None for base in item.bases) for item in self.mro)

    @property
    def decorators(self):
        if self._decorators is None:
            texts = self._summary[3] if self._summary else None
            if texts is None or None in texts:
                self._decorators = [self._model.decorator_name(item, self.file, self.outer) for item in self.node.decorator_list]
            else:
                self._decorators = [self._model.resolved_name(text, self.file) for text in texts]
        return self._decorators

    @property
    def metaclass(self):
        """Resolved dotted name of `metaclass=`, None without one."""
        text = self._summary[2] if self._summary else next(
            (dotted_text(keyword.value) for keyword in self.node.keywords if keyword.arg == "metaclass"), None)
        return self._model.resolved_name(text, self.file) if text else None

    # ---- members ----
    def _read_members(self):
        attributes, methods, accessors = {}, {}, []
        node = self.node
        for statement in block_statements(node.body) if node is not None else ():
            if isinstance(statement, FUNCTION_NODES):
                info = self._model.function_at(statement, self.file)
                kept = methods.get(statement.name)
                # @x.setter and @x.deleter repeat the name of the property, the getter is the member
                if info is not None and not (kept is not None and is_accessor(statement)):
                    methods[statement.name] = info
                    attributes.pop(statement.name, None)
                elif info is not None:
                    accessors.append(info)
            elif isinstance(statement, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
                for target in targets:
                    if isinstance(target, ast.Name):
                        self._add_attribute(attributes, target.id, statement, statement.value,
                                            getattr(statement, "annotation", None), None)
                        methods.pop(target.id, None)
                    elif isinstance(target, (ast.Tuple, ast.List)):
                        for element in target.elts:
                            if isinstance(element, ast.Name):
                                self._add_attribute(attributes, element.id, statement, None, None, None)
        for info in attributes.values():
            if len(info.assignments) > 1 or isinstance(info.assignments[0][2], ast.AugAssign):
                self._last_value(info)
        for method in list(methods.values()) + accessors:   # a setter gives values to other attributes
            first = method.parameters[0].name if method.parameters and not method.is_static else None
            if first is None:
                continue
            for inner in sorted((node for node in own_nodes(method.node) if isinstance(node, ASSIGNING_NODES)), key=node_line):
                for target, value, annotation in assigned_parts(inner):
                    if (isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name)
                            and target.value.id == first):
                        self._add_attribute(attributes, target.attr, placed(inner), value, annotation, method)
        self._attributes, self._methods = attributes, methods

    def _last_value(self, info):
        """The assignments that count when the class body has ended."""
        reaching = self._model.scope(self.node).after_block(self.node.body, info.name)[0]
        kept = [item for item in info.assignments if any(binding.statement is item[2] for binding, _flag in reaching)]
        info.assignments = kept or info.assignments
        values = [item for item in kept if item[1] is not None or not isinstance(item[2], ast.AnnAssign)]
        info.computed = len(values) != 1 or isinstance(values[0][2], ast.AugAssign)
        info.value = values[0][0] if not info.computed else None
        info.line = info.assignments[-1][2].lineno

    def _add_attribute(self, attributes, name, statement, value, annotation, function):
        """The first place describes the attribute; every assignment is kept in .assignments [(value, function, node)]."""
        info = attributes.get(name)
        if info is None:
            info = attributes[name] = AttributeInfo(
                name=name, line=statement.lineno, value=value, annotation=annotation, owner=self,
                in_init=function is not None, function=function, file=self.file, assignments=[])
        elif annotation is not None and info.annotation is None:
            info.annotation = annotation
        info.assignments.append((value, function, statement))

    @property
    def own_attributes(self):
        if self._attributes is None:
            self._read_members()
        return self._attributes

    @property
    def own_methods(self):
        if self._methods is None:
            self._read_members()
        return self._methods

    @property
    def attributes(self):
        if self._all_attributes is None:
            self._all_attributes = self._merged("own_attributes", "own_methods")
        return self._all_attributes

    @property
    def methods(self):
        if self._all_methods is None:
            self._all_methods = self._merged("own_methods", "own_attributes")
        return self._all_methods

    def _merged(self, field, other_field):
        """Members of all classes of the mro; one hidden by a member of the other kind in a nearer class is left out."""
        merged, hidden = {}, set()
        for item in self.mro:
            if isinstance(item, ClassInfo):
                for name, member in getattr(item, field).items():
                    if name not in merged and name not in hidden:
                        merged[name] = member
                hidden.update(name for name in getattr(item, other_field) if name not in merged)
        return merged

    def find(self, name):
        """(owner, member) of the nearest class of the mro that has the name: AttributeInfo, FunctionInfo, or the name for
        an external class; (None, None) when no known class has it, or an unknown class before it may have it too. A class of an
        unknown library is taken to replace only what a framework class of the mro offers: it cannot know names of the project."""
        strangers = False
        for item in self.mro:
            if isinstance(item, ExternalClass):
                if name in item.members:
                    return (item, name) if not strangers else (None, None)
                strangers = strangers or not item.known
                continue
            member = item.own_methods.get(name) or item.own_attributes.get(name) or self._model.class_by_name(
                item.file, "{}.{}".format(item.qualname, name))
            if member is not None:
                hook = strangers and any(name in other.members for other in self.mro if isinstance(other, ExternalClass))
                return (item, member) if not hook else (None, None)
            if None in item.bases and item.bases[-1] is not None:
                return None, None   # a computed base comes before the next class
        return None, None


def is_accessor(function_node):
    """@x.setter, @x.deleter, @x.getter: a second def of a property."""
    return any(isinstance(item, ast.Attribute) and item.attr in ("setter", "deleter", "getter", "expression", "comparator")
               for item in function_node.decorator_list)


def placed(node):
    """A part of a with statement has no line of its own: its expression stands for it."""
    return node.context_expr if isinstance(node, ast.withitem) else node


def node_line(node):
    return placed(node).lineno


def assigned_parts(node):
    """[(target, value, annotation)] of an assignment, with names of an unpacked tuple; value None when it is not one
    expression for this target."""
    found = []
    if isinstance(node, ast.Assign):
        for target in node.targets:
            if isinstance(target, (ast.Tuple, ast.List)):
                same = (isinstance(node.value, (ast.Tuple, ast.List)) and len(node.value.elts) == len(target.elts)
                        and not any(isinstance(item, ast.Starred) for item in target.elts + node.value.elts))
                for index, element in enumerate(target.elts):
                    element = element.value if isinstance(element, ast.Starred) else element
                    found.append((element, node.value.elts[index] if same else None, None))
            else:
                found.append((target, node.value, None))
    elif isinstance(node, ast.AnnAssign):
        found.append((node.target, node.value, node.annotation))
    elif isinstance(node, ast.AugAssign):
        found.append((node.target, None, None))
    elif isinstance(node, (ast.For, ast.AsyncFor)):
        found.append((node.target, None, None))
    elif isinstance(node, ast.withitem) and node.optional_vars is not None:
        found.append((node.optional_vars, None, None))
    elif isinstance(node, ast.NamedExpr):
        found.append((node.target, node.value, None))
    return found


def linearize(first, bases):
    """C3 order of a class over its bases; bases that contradict each other are taken depth first."""
    chains = [list(base.mro) if isinstance(base, ClassInfo) else external_mro(base) for base in bases]
    chains = [chain for chain in chains if chain] + [list(bases)]
    order, keys = [first], {class_key(first)}
    while any(chains):
        chains = [chain for chain in chains if chain]
        picked = None
        for chain in chains:
            tails = {class_key(item) for other in chains for item in other[1:]}
            if class_key(chain[0]) not in tails:
                picked = chain[0]
                break
        if picked is None:
            picked = chains[0][0]
        key = class_key(picked)
        if key not in keys:
            keys.add(key)
            order.append(picked)
        chains = [[item for item in chain if class_key(item) != key] for chain in chains]
    return order


def class_key(item):
    return item.key if isinstance(item, ClassInfo) else item.name


def external_mro(item):
    return [external_class(name) for name in library.mro(item.name)]


_external_classes = {}


def external_class(name):
    name = library.canonical(name)
    if name not in _external_classes:
        entry = library.class_entry(name)
        _external_classes[name] = ExternalClass(name=name, known=entry is not None,
                                                members=entry[1] if entry is not None else frozenset())
    return _external_classes[name]


class ProjectModel:
    """See the module text. Lazy: nothing is read before the first question. After a fork each worker goes on with the
    parsed files of the parent and its own copies of the new ones."""

    def __init__(self, root, files=None, parse=None, cache_dir=None):
        self.project = ProjectFiles(root, files, parse, cache_dir)
        self.root = self.project.root
        self.modules = ModuleMap(self.project)
        self.naming = 0   # lists of bases that are being resolved
        self._globals, self._classes, self._definitions, self._subclasses = {}, {}, {}, None
        self._locations, self._bases_seen, self._forgotten, self._places = {}, {}, set(), {}
        self._called = {}   # {file: names that stand before a parenthesis in its text}
        self._visited = {}   # {file: length of its text}, the one visited last at the end
        self._scope_name = "scope_of_%d" % id(self)
        self._types = self._django = self._web = None
        self._callers, self._swallowers, self._changed, self._stores, self._targets = {}, None, {}, {}, {}

    # ---- parts that live in their own files, loaded when a rule asks for them ----
    @property
    def types(self):
        if self._types is None:
            from raccode.model import types as model_types
            self._types = model_types.TypeEngine(self)
        return self._types

    @property
    def django(self):
        if self._django is None:
            from raccode.model import django as model_django
            self._django = model_django.DjangoFacts(self)
        return self._django

    @property
    def web(self):
        if self._web is None:
            from raccode.model import web as model_web
            self._web = model_web.WebFacts(self)
        return self._web

    # ---- files ----
    @property
    def files(self):
        return self.project.files

    def tree(self, file):
        return self.project.tree(file)

    # ---- memory: the trees of a big project do not fit, what is known about them does ----
    def forget(self, file):
        """Let the tree and the text of a file go, with every node that hangs on it. For the time between two questions: the next question reads the
        file again. Nodes a rule still holds stay good: each question looks up the same place in the new tree."""
        self.types.forget(file)
        self._let_go(file)

    def _let_go(self, file):
        """The tree goes, the answers about the file stay."""
        if file not in self.project.loaded:   # nothing hangs on a tree that was never asked for
            return
        self._forgotten.add(file)
        self._visited.pop(file, None)
        held = [self.project.loaded[file]] + [frame.node for frames in self._locations.pop(file, {}).values() for frame in frames]
        for info in (self._definitions.pop(file, None) or {}).values():
            held.append(info._node)
            info.let_go()
        for node in held:   # what is noted at a node leads back to it: without the notes the tree goes at once, not when Python looks for circles
            for name in (self._scope_name, "named_nodes", "all_nodes", "calls_by_name"):
                getattr(node, "__dict__", {}).pop(name, None)
        self._places.pop(file, None)
        self.project.forget(file)

    def relax(self, megabytes=600, keep=()):
        """Forget files until the trees need at most so much memory; those first that nobody asked for since the last call. Between two questions."""
        for file in self.project.too_many(megabytes, keep):
            self.forget(file)

    def passing(self, files):
        """The files one after another, for a search through the whole project: a tree that was not there before goes again some files later."""
        for file in files:
            needed = file in self.project.loaded and self._visited.pop(file, None) is None
            try:
                yield file
            finally:   # also when the search stops at this file
                if not needed and self.project.is_full and file in self.project.loaded:
                    self._visited[file] = len(self.source(file))
                    self._leave_visited()

    def _leave_visited(self):
        """The files a search went through last stay a while: the next search often goes through the same ones."""
        size = sum(self._visited.values())
        while size > self.project.visited_text:
            file = next(iter(self._visited))
            size -= self._visited.pop(file)
            self._let_go(file)

    def at_hand(self, node, file):
        """current() when the file is loaded, else the node as it is: nobody can compare it with a tree, and no file is read for nothing."""
        return self.current(node, file) if file in self.project.loaded else node

    def current(self, node, file):
        """The node of the tree that is loaded now for a node of an earlier one."""
        if file not in self._forgotten or not hasattr(node, "lineno"):
            return node
        if file not in self._places:
            tree = self.tree(file)
            lines = self._places[file] = {}
            for item in all_nodes(tree) if tree is not None else ():
                if hasattr(item, "lineno"):
                    lines.setdefault(item.lineno, []).append(item)
        beside = self._places[file].get(node.lineno, ())
        if any(item is node for item in beside):
            return node
        wanted = place_of(node)
        return next((item for item in beside if item.col_offset == node.col_offset and place_of(item) == wanted), node)

    def source(self, file):
        return self.project.text(file)

    def files_with(self, word):
        """Files whose text has the word."""
        return self.project.files_with(word)

    def module_of(self, file):
        return self.modules.name_of(file)

    def path_of(self, module):
        return self.modules.file_of(module)

    # ---- definitions of a file ----
    def _file_definitions(self, file):
        """{(line, name): FunctionInfo or ClassInfo} of every def and class of the file, however deep."""
        found = self._definitions.get(file)
        if found is None:
            found = self._definitions[file] = {}
            tree = self.tree(file)
            if tree is not None:
                self._collect_definitions(tree.body, file, "", None, None, found)
        return found

    def _collect_definitions(self, block, file, prefix, cls, outer, found):
        for statement in block:
            if isinstance(statement, FUNCTION_NODES):
                info = FunctionInfo(self, statement, file, prefix + statement.name, cls, outer)
                found[(statement.lineno, statement.name)] = info
                self._collect_definitions(statement.body, file, prefix + statement.name + ".<locals>.", None, info, found)
            elif isinstance(statement, ast.ClassDef):
                info = self._class(file, prefix + statement.name, statement.lineno, statement, outer)
                found[(statement.lineno, statement.name)] = info
                self._collect_definitions(statement.body, file, prefix + statement.name + ".", info, outer, found)
            else:
                for _field, child in child_blocks(statement):
                    for part in child:
                        self._collect_definitions([part] if isinstance(part, ast.stmt) else part.body, file, prefix, cls, outer, found)

    def _class(self, file, qualname, line, node=None, outer=None):
        key = (file, qualname, line)
        info = self._classes.get(key)
        if info is None:
            summary = self.project.summary(file)["c"].get(qualname)
            if summary is not None and summary[0] != line:
                summary = None   # the name is defined twice, the summary is of the last one
            info = self._classes[key] = ClassInfo(self, file, qualname, line, summary, node, outer)
        elif node is not None and info._node is None:
            info._node = node
        return info

    def function_node(self, info):
        found = self._file_definitions(info.file).get((info.line, info.name))
        return found._node if found is not None else None

    def class_node(self, file, qualname, line):
        self._file_definitions(file)
        info = self._classes.get((file, qualname, line))
        return info._node if info is not None else None

    def class_by_name(self, file, qualname):
        """ClassInfo of a class by its qualified name in the file; None when there is none."""
        summary = self.project.summary(file)["c"].get(qualname)
        return self._class(file, qualname, summary[0]) if summary is not None else None

    def function_at(self, node, file):
        """FunctionInfo or ClassInfo of a def or class node, also of a node from another parse of the same text."""
        return self._file_definitions(file).get((node.lineno, node.name))

    def function_info(self, target, file=None):
        """FunctionInfo of a def node, a Definition, a TypeInfo of kind function or a dotted name."""
        if isinstance(target, FunctionInfo):
            return target
        if isinstance(target, FUNCTION_NODES):
            info = self.function_at(target, file)
            return info if isinstance(info, FunctionInfo) else None
        if isinstance(target, TypeInfo):
            target = target.definition
        if isinstance(target, str):
            target = self.lookup(target)
        if isinstance(target, Definition) and target.kind == "function" and target.file:
            info = self._file_definitions(target.file).get((target.line, last_part(target.qualname)))
            return info if isinstance(info, FunctionInfo) else None
        return None

    def class_info(self, target, file=None):
        """ClassInfo of a dotted name, Definition, TypeInfo or class node; None for an external or unknown one."""
        if isinstance(target, ClassInfo):
            return target
        if isinstance(target, ast.ClassDef):
            info = self.function_at(target, file)
            return info if isinstance(info, ClassInfo) else None
        if isinstance(target, TypeInfo):
            target = target.definition if target.kind != "function" else None
        if isinstance(target, str):
            target = self.lookup(target)
        found = self.class_of_definition(target) if target is not None else None
        return found if isinstance(found, ClassInfo) else None

    def class_of_definition(self, definition):
        """ClassInfo or ExternalClass of a class Definition."""
        if definition is None:
            return None
        if definition.file:
            return self._class(definition.file, definition.qualname, definition.line) if definition.kind == "class" else None
        if definition.external and definition.kind in ("class", "unknown"):
            return external_class(definition.name)
        return None

    def definition_node(self, definition):
        if definition.kind == "module":
            return self.tree(definition.file)
        if definition.kind in ("class", "function"):
            info = self._file_definitions(definition.file).get((definition.line, last_part(definition.qualname)))
            return info.node if info is not None else None
        if definition.kind == "constant":
            tree = self.tree(definition.file)
            if tree is not None and not hasattr(tree, "naming_statements"):
                tree.naming_statements = {}
                for statement in block_statements(tree.body):
                    if isinstance(statement, NAMING_STATEMENTS):
                        tree.naming_statements.setdefault(statement.lineno, statement)
            return tree.naming_statements.get(definition.line) if tree is not None else None
        if definition.kind == "attribute" and definition.owner is not None:
            attribute = definition.owner.own_attributes.get(last_part(definition.qualname))
            return attribute.assignments[0][2] if attribute is not None else None
        return None

    def value_of(self, definition):
        """The expression that gives a constant or a class attribute its value; None when there is not exactly one, or when code
        of its file changes the list, set or dictionary later."""
        if definition is None or definition.ambiguous or not definition.file or definition.external:
            return None
        if definition.kind == "attribute":
            attribute = definition.owner.own_attributes.get(last_part(definition.qualname)) if definition.owner is not None else None
            return attribute.value if attribute is not None and not attribute.in_init and len(attribute.assignments) == 1 else None
        if definition.kind != "constant" or definition.node is None or isinstance(definition.node, ast.AugAssign):
            return None
        found = [value for target, value, _annotation in assigned_parts(definition.node)
                 if isinstance(target, ast.Name) and target.id == definition.short_name]
        if len(found) != 1 or definition.short_name in self.changed_names(definition.file) or self._set_from_outside(definition):
            return None
        return found[0]

    def _set_from_outside(self, definition):
        """Another file gives the constant a new value: limits.PAGE = 5000."""
        for receiver, _value, _statement, file in self.stores_of(definition.short_name, tests=False):
            if not is_test_path(file) and dotted_text(receiver):
                owner = self.resolve(receiver, file)
                if owner is not None and owner.kind == "module" and owner.file == definition.file:
                    return True
        return False

    def changed_names(self, file):
        """Names whose list, set or dictionary some code of the file changes: X.append(1), X["a"] = 1, X += [1]."""
        if file not in self._changed:
            found = self._changed[file] = set()
            for node in all_nodes(self.tree(file)) if self.tree(file) is not None else ():
                target = None
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in MUTATORS:
                    target = node.func.value
                elif isinstance(node, ast.Subscript) and isinstance(node.ctx, (ast.Store, ast.Del)):
                    target = node.value
                elif isinstance(node, ast.AugAssign):
                    target = node.target
                elif isinstance(node, ast.Global):   # a function gives the name another value
                    found.update(node.names)
                if isinstance(target, ast.Name):
                    found.add(target.id)
        return self._changed[file]

    # ---- names on module level ----
    def global_name(self, file, name, seen=()):
        """Definition of a top-level name of a file, imports followed to the end; None when the file has no such name."""
        key = (file, name)
        if key in self._globals:
            return self._globals[key]
        if key in seen:
            return None
        found, complete = self._global_name(file, name, seen + (key,))
        if complete or not seen:
            self._globals[key] = found
        return found

    def _global_name(self, file, name, seen):
        entries = self.project.summary(file)["n"].get(name)
        if entries:
            chosen = self._choose_entries(entries, name)
            results = []
            for entry in chosen:
                definition = self._entry_definition(file, name, entry, seen)
                if definition is not None:
                    results.append(definition)
            if not results:
                return None, not any(entry[0] == "i" for entry in chosen)
            result = results[-1]
            if len({(item.key, item.line) for item in results}) > 1:
                result = copy_definition(result)
                result.ambiguous = True
            return result, True
        for module, level in self.project.summary(file)["s"]:
            target, folder = (self.modules.relative(module, level, file) if level else self.modules.find(module, file))
            if target is not None:
                exported = self.project.summary(target)["a"]
                if exported is None and name.startswith("_") or exported is not None and name not in exported:
                    continue
                found = self.global_name(target, name, seen)
                if found is not None:
                    return found, True
            elif folder is None and not level and library.has(module + "." + name):
                return self.external(module + "." + name), True
        return None, len(seen) == 1

    @staticmethod
    def _choose_entries(entries, name):
        """Entries of a name that count: not `X = None` or a wrapper `X = wrap(X)` next to the real one, not the second
        choice of an import; one entry unless branches of an if differ."""
        real = [entry for entry in entries if not (entry[0] == "v" and entry[2] in ("None", name))] or entries
        real = [entry for entry in real if not entry[3] & FALLBACK] or real
        if any(entry[0] != "v" for entry in real) and any(entry[0] == "v" for entry in real):
            last_definition = max(index for index, entry in enumerate(real) if entry[0] != "v")
            if real[-1][0] == "v" and real[-1][2] is None:   # handler = decorate(handler): the def says what it is
                real = [real[last_definition]]
        last = real[-1]
        if last[3] & CONDITIONAL:
            return [entry for entry in real if entry[3] & CONDITIONAL] or [last]
        return [last]

    def _entry_definition(self, file, name, entry, seen):
        kind, line, data, _flags = entry
        if kind == "i":
            module, attribute, level = data
            return self.imported(file, module, attribute, level, seen)
        if kind == "v":
            if data and data != "None":   # alias = Other
                target = self._global_dotted(file, data, seen)
                if target is not None and target.kind in ("class", "function", "module", "unknown"):
                    return target
            kind_name = "constant"
        else:
            kind_name = "class" if kind == "c" else "function"
        return Definition(kind=kind_name, name="{}.{}".format(self.module_of(file), name), file=file, line=line,
                          qualname=name, _model=self)

    def _global_dotted(self, file, dotted, seen=()):
        head, _dot, rest = dotted.partition(".")
        definition = self.global_name(file, head, seen)
        if definition is None:
            definition = self.builtin_definition(head)
        return self._walk(definition, rest, seen)

    def _walk(self, definition, rest, seen=()):
        for part in rest.split(".") if rest else ():
            if definition is None:
                return None
            definition = self.member(definition, part, seen)
        return definition

    def builtin_definition(self, name):
        if name in BUILTIN_CLASSES:
            return Definition(kind="class", name="builtins." + name, external="builtins")
        if name in library.BUILTIN_FUNCTIONS:
            return Definition(kind="function", name="builtins." + name, external="builtins")
        return None

    def imported(self, file, module, attribute, level, seen=()):
        """Definition behind `import module` (attribute None) or `from module import attribute`."""
        if level:
            target, folder = self.modules.relative(module, level, file)
        else:
            target, folder = self.modules.find(module, file)
        if target is None and folder is not None and not level and attribute is not None and self.modules.at(tuple(folder) + (attribute,)) == (None, None):
            return self.external("{}.{}".format(module, attribute))   # alembic/ without __init__.py gives way to the installed library
        if target is None and folder is None:
            if level:
                return None   # a generated file, or a part of the package that is not in the repository
            return self.external(module if attribute is None else "{}.{}".format(module, attribute),
                                 is_module=attribute is None)
        source = self._module_definition(target, folder)
        return source if attribute is None else self.member(source, attribute, seen)

    def _module_definition(self, file, folder):
        name = self.module_of(file) if file else self.modules.name_of_folder(folder)
        return Definition(kind="module", name=name, file=file, line=1, qualname="",
                          folder="/".join(folder) if folder is not None else None, _model=self)

    def external(self, dotted, is_module=False):
        name = library.canonical(dotted)
        kind = "module" if is_module else library.kind_of(name)
        return Definition(kind=kind, name=name, external=name.split(".")[0])

    def member(self, definition, name, seen=()):
        """Definition of definition.name: a name or submodule of a module, a member of a class."""
        if definition.external:
            return self.external("{}.{}".format(definition.name, name))
        if definition.kind == "module":
            if definition.file:
                found = self.global_name(definition.file, name, seen)
                if found is not None:
                    return found
            if definition.folder is not None and (definition.file is None or definition.file.endswith("__init__.py")):
                parts = tuple(part for part in definition.folder.split("/") if part) + (name,)
                target, folder = self.modules.at(parts)
                if target is not None or folder is not None:
                    return self._module_definition(target, folder)
            return None
        if definition.kind == "class":
            info = self.class_of_definition(definition)
            owner, member = info.find(name)
            return self.member_definition(owner, member, name)
        return None

    def member_definition(self, owner, member, name):
        if owner is None:
            return None
        if isinstance(owner, ExternalClass):
            return self.external("{}.{}".format(owner.name, name))
        if isinstance(member, ClassInfo):
            return member.definition
        qualname = "{}.{}".format(owner.qualname, name)
        kind = "function" if isinstance(member, FunctionInfo) else "attribute"
        return Definition(kind=kind, name="{}.{}".format(owner.name, name), file=owner.file, line=member.line,
                          qualname=qualname, owner=owner, _model=self)

    def lookup(self, dotted):
        """Definition of an absolute dotted name of the project or of a library."""
        parts = dotted.split(".")
        for count in range(len(parts), 0, -1):
            path = self.modules.file_of(".".join(parts[:count]))
            if path is not None:
                folder = tuple(path.split("/")[:-1]) if path.endswith("__init__.py") else tuple(path[:-3].split("/"))
                found = self._walk(self._module_definition(path, folder), ".".join(parts[count:]))
                if found is not None:
                    return found
        if len(parts) == 1:
            return self.builtin_definition(dotted)
        return self.external(dotted) if self.modules.find(parts[0])[1] is None else None

    # ---- names in a place ----
    def scope(self, node):
        found = getattr(node, self._scope_name, None)   # it lives and goes with its node
        if found is None:
            found = Scope(node, self._swallowing_managers)
            setattr(node, self._scope_name, found)
        return found

    def _swallowing_managers(self):
        """Short names of the context managers of the project that end an error: __exit__() may return True, or a
        @contextmanager function catches what its yield raises."""
        if self._swallowers is None:
            self._swallowers = set()
            for file in self.passing(self.files):
                text = self.source(file)
                if "def __exit__" not in text and "def __aexit__" not in text and "contextmanager" not in text or self.tree(file) is None:
                    continue
                for node in all_nodes(self.tree(file)):
                    if isinstance(node, ast.ClassDef):
                        ends = [item for item in node.body if isinstance(item, FUNCTION_NODES) and item.name in ("__exit__", "__aexit__")]
                        if any(isinstance(item, ast.Return) and not (item.value is None or isinstance(item.value, ast.Constant) and not item.value.value)
                               for end in ends for item in own_nodes(end)):
                            self._swallowers.add(node.name)
                    elif isinstance(node, FUNCTION_NODES) and any("contextmanager" in ast.unparse(item) for item in node.decorator_list):
                        if any(isinstance(item, ast.Try) and any(isinstance(inner, ast.Yield) for inner in own_nodes(item))
                               and any(not Scope(node).leaves(handler.body) for handler in item.handlers) for item in own_nodes(node)):
                            self._swallowers.add(node.name)
        return self._swallowers

    def frames(self, node, file):
        """[Frame] of the scopes around a node; [] when the file has no tree or the node no position."""
        if not hasattr(node, "lineno"):
            return []
        key = (node.lineno, node.col_offset)
        known = self._locations.get(file)
        if known is None:
            known = self._locations[file] = {}
        found = known.get(key)
        if found is None:
            tree = self.tree(file)
            found = known[key] = locate(tree, node.lineno, node.col_offset) if tree is not None else []
        return found

    def around(self, frames, node):
        """Expressions of the statement that hold the node, outermost first."""
        if not frames:
            return []
        statement = frames[-1].statement
        if not isinstance(statement, ast.stmt):
            return []
        if not hasattr(statement, "expressions_around"):
            statement.expressions_around = {}
        key = (node.lineno, node.col_offset)
        found = statement.expressions_around.get(key)
        if found is None:
            found = statement.expressions_around[key] = expressions_around(statement, node.lineno, node.col_offset)
        return found

    def enclosing_function(self, node, file):
        """FunctionInfo of the innermost def around the node; for a def node itself, the def around it."""
        frames = self.frames(node, file)
        for frame in reversed(frames):
            if isinstance(frame.node, FUNCTION_NODES):
                return self.function_at(frame.node, file)
        return None

    def enclosing_class(self, node, file):
        for frame in reversed(self.frames(node, file)):
            if isinstance(frame.node, ast.ClassDef):
                return self.class_info(frame.node, file)
        return None

    def resolve(self, target, file, function=None):
        """Definition of a name or dotted text, or of a Name/Attribute node, as the code of the file means it. None: a
        local variable, a value without a definition, or an unknown name."""
        node = self.current(target, file) if isinstance(target, ast.AST) else None
        dotted = dotted_text(node) if node is not None else target
        if not dotted:
            return None
        head, _dot, rest = dotted.partition(".")
        frames = self.frames(node, file) if node is not None else []
        if not frames and function is not None:
            info = self.function_info(function, file)
            frames = self.frames(info.node.body[-1], file) if info is not None else []
        definition = self._local_definition(head, file, frames, node)
        if definition is False:
            return None
        if definition is None:
            definition = self.global_name(file, head) or self.builtin_definition(head)
        return self._walk(definition, rest)

    def _local_definition(self, name, file, frames, node=None):
        """Definition of a name bound in a function or class body; False: bound to a value; None: not bound there."""
        if node is not None and frames:
            around = self.around(frames, node)
            if comprehension_binding(around, name) is not None or lambda_parameter(around, name):
                return False
        for position in range(len(frames) - 1, 0, -1):
            frame = frames[position]
            is_class = isinstance(frame.node, ast.ClassDef)
            if is_class and position != len(frames) - 1:
                continue   # names of a class body are not seen from its methods
            scope = self.scope(frame.node)
            if name in scope.globals:
                return None
            if not scope.binds(name):
                continue
            kinds = {binding.kind for binding in scope.all_bindings(name)}
            if len(kinds) != 1 or not kinds <= {"import", "function", "class"}:
                return False
            found = [self.binding_definition(binding, file) for binding in scope.all_bindings(name)]
            if any(item is None for item in found) or len({item.key for item in found}) != 1:
                return False
            return found[0]
        return None

    def binding_definition(self, binding, file):
        if binding.kind == "import":
            statement, alias = binding.value, binding.alias
            if isinstance(statement, ast.ImportFrom):
                return self.imported(file, statement.module or "", alias.name, statement.level)
            module = alias.name if alias.asname else alias.name.split(".")[0]
            return self.imported(file, module, None, 0)
        info = self.function_at(binding.value, file)
        if info is None:
            return None
        return Definition(kind="class" if binding.kind == "class" else "function", name="{}.{}".format(
            self.module_of(file), info.qualname), file=file, line=info.line, qualname=info.qualname, _model=self)

    def resolved_name(self, dotted, file):
        """Full dotted name of a text, or the text itself when it is not known."""
        definition = self._global_dotted(file, dotted) if dotted else None
        name = definition.name if definition is not None else dotted
        return name[len("builtins."):] if name and name.startswith("builtins.") else name

    def decorator_name(self, node, file, function=None):
        dotted = dotted_text(node.func if isinstance(node, ast.Call) else node)
        if dotted is None:
            return None
        definition = self.resolve(dotted, file, function=function)
        name = definition.name if definition is not None else dotted
        return name[len("builtins."):] if name.startswith("builtins.") else name

    # ---- classes ----
    def resolve_bases(self, info, summary):
        texts = summary[1] if summary else None
        nodes = None
        if texts is None or None in texts:
            nodes = info.node.bases if info.node is not None else []
            texts = [None] * len(nodes)
        found = []
        for index, text in enumerate(texts):
            if text is not None:
                found.append(self._base_definition(text, info))
            else:
                found.extend(self._bases_of_expression(nodes[index], info))
        return [base for base in found if base is None or base.name not in NOT_BASES]

    def _base_definition(self, text, info):
        if info.outer is not None:
            definition = self.resolve(text, info.file, function=info.outer)
        else:
            definition = None
            if "." in info.qualname:   # a nested class sees the names of the class around it
                around = self.class_by_name(info.file, info.qualname.rsplit(".", 1)[0])
                head, _dot, rest = text.partition(".")
                nested = self.class_by_name(info.file, "{}.{}".format(around.qualname, head)) if around is not None else None
                if nested is not None and nested.key != info.key:
                    definition = self._walk(nested.definition, rest)
            definition = definition or self._global_dotted(info.file, text)
        if definition is not None and definition.name == info.name and definition.file == info.file:
            definition = self._import_before(info, text)
        if definition is None or definition.ambiguous:
            return None
        if definition.name in NOT_BASES:
            return definition
        if definition.kind == "constant":
            return self._class_of_constant(definition)
        return definition if definition.kind in ("class", "unknown") else None

    def leads_back(self, base, info):
        """The class found for a base is the class itself or stands on it: Python cannot build such a class, so a name means another one."""
        seen, pending = set(), [self.class_of_definition(base)]
        while pending:
            item = pending.pop()
            if not isinstance(item, ClassInfo) or item.key in seen:
                continue
            if item.key == info.key:
                return True
            seen.add(item.key)
            pending.extend(self.class_of_definition(other) for other in item.named_bases if other is not None)
        return False

    def _import_before(self, info, text):
        """class Permission(Permission): the base is what the module imported under the name before."""
        found = None
        for statement in self.tree(info.file).body if info.node is not None else ():
            if statement.lineno >= info.node.lineno:
                break
            for alias in statement.names if isinstance(statement, ast.ImportFrom) and not statement.level else ():
                if (alias.asname or alias.name) == text:
                    dotted = "{}.{}".format(statement.module, alias.name)
                    found = self.lookup(dotted) or self.external(dotted)
        return found

    def _class_of_constant(self, definition):
        """Base = declarative_base(), User = get_user_model(): the class behind a constant."""
        statement = definition.node
        value = getattr(statement, "value", None)
        if value is None:
            return None
        if definition.key in self._bases_seen:
            return None
        self._bases_seen[definition.key] = True
        try:
            if isinstance(value, ast.Call):
                found = self._bases_of_expression(value, None, definition.file)
                return found[0] if len(found) == 1 else None
            return None
        finally:
            del self._bases_seen[definition.key]

    def _bases_of_expression(self, node, info, file=None):
        """Definitions of the classes an expression in the bases stands for; [None] when it is not known."""
        file = file or info.file
        if isinstance(node, ast.Subscript):
            node = node.value
        text = dotted_text(node)
        if text is not None:
            return [self._base_definition(text, info) if info is not None else self._global_dotted(file, text)]
        if not isinstance(node, ast.Call):
            return [None]
        called = dotted_text(node.func)
        definition = self.resolve(node.func, file) if called else None
        name = definition.name if definition is not None else ""
        if name == "django.contrib.auth.get_user_model":
            user = self.django.user_model
            return [self.lookup(user) if user else self.external("django.contrib.auth.models.AbstractUser")]
        if last_part(name) == "with_metaclass":
            return [base for item in node.args[1:] for base in self._bases_of_expression(item, info, file)]
        if name in library.CLASS_FACTORIES:
            if any(item.arg == "cls" for item in node.keywords):   # declarative_base(cls=Shared): the class made has two bases
                return [None]
            return [self.external(library.CLASS_FACTORIES[name])]
        if isinstance(node.func, ast.Attribute) and node.func.attr == "from_queryset" and node.args:
            return self._bases_of_expression(node.func.value, info, file) + self._bases_of_expression(node.args[0], info, file)
        return [None]

    def is_subclass(self, info, dotted):
        """The class is, or inherits from, the class with this dotted name. True only when it is proven."""
        info = self._as_class(info)
        if info is None:
            return False
        dotted = library.canonical(dotted)
        items = info.mro if isinstance(info, ClassInfo) else external_mro(info)
        return any(item.name == dotted for item in items)

    def may_be_subclass(self, info, dotted):
        """is_subclass(), or a base is unknown and leaves it open."""
        info = self._as_class(info)
        if info is None:
            return True
        unknown = info.unknown_base if isinstance(info, ClassInfo) else not info.known
        return unknown or self.is_subclass(info, dotted)

    def _as_class(self, target):
        if isinstance(target, (ClassInfo, ExternalClass)):
            return target
        if isinstance(target, str):
            target = self.lookup(target)
        if isinstance(target, TypeInfo):
            target = target.definition or Definition(kind="class", name=target.name, external=target.name.split(".")[0])
        return self.class_of_definition(target) if target is not None else None

    @property
    def classes(self):
        """[ClassInfo] of all classes of the project outside functions."""
        return [self._class(file, qualname, entry[0]) for file in self.files
                for qualname, entry in self.project.summary(file)["c"].items()]

    def methods_of(self, classes, name):
        """(class, FunctionInfo) of the classes that have a method of that name themselves. Only their files are read, one after another: hundreds of
        classes may stand under one base."""
        classes = [item for item in classes if item.may_have(name)]
        for item, _file in zip(classes, self.passing([item.file for item in classes])):
            own = item.own_methods.get(name)
            if own is not None:
                yield item, own

    def subclasses(self, info, direct=False):
        """[ClassInfo] of the project below a class (ClassInfo or dotted name, also an external one), all levels."""
        if self._subclasses is None:
            self._subclasses = {}
            for item in self.classes:
                for base in item.bases:
                    if base is not None:
                        parent = self.class_of_definition(base)
                        if parent is not None:
                            self._subclasses.setdefault(class_key(parent), []).append(item)
        found_class = self._as_class(info)
        if found_class is None:
            return []
        found, seen, pending = [], set(), [class_key(found_class)]
        if isinstance(found_class, ExternalClass) and not direct:   # external classes in between: Model -> AbstractUser -> own
            pending += [name for name in self._subclasses if isinstance(name, str) and found_class.name in library.mro(name)]
        while pending:
            for item in self._subclasses.get(pending.pop(), ()):
                if item.key not in seen:
                    seen.add(item.key)
                    found.append(item)
                    if not direct:
                        pending.append(item.key)
        return found

    # ---- types and calls ----
    def type_of(self, node, file, function=None):
        """TypeInfo of an expression, None when it is not certain. function is only needed for a node without a position."""
        return self.types.type_of(node, file, function)

    def return_type(self, info):
        """TypeInfo a call of the function gives: annotated or read from its return statements."""
        return self.types.return_type(self.function_info(info))

    def resolve_call(self, call, file, function=None):
        """[FunctionInfo] of the project a call runs; [] when it is not known or outside the project."""
        return self.types.resolve_call(self.current(call, file), file, function)

    def overrides(self, info):
        """Methods of the bases a method replaces: FunctionInfo of the project, ExternalMethod of a library."""
        if info is None or info.cls is None:
            return []
        found = []
        for item in info.cls.mro[1:]:
            if isinstance(item, ClassInfo):
                if info.name in item.own_methods:
                    found.append(item.own_methods[info.name])
            elif info.name in item.members:
                found.append(ExternalMethod(name="{}.{}".format(item.name, info.name), cls=item))
        return found

    def calls_named(self, name, tests=True):
        """[CallSite] of every call of the project with this last name, or with the other name an import gives it; found by text first."""
        found = self._callers.get((name, tests))
        if found is None and (name, True) in self._callers:
            found = self._callers[name, tests] = [site for site in self._callers[name, True] if not is_test_path(site.file)]
        if found is None:
            found = self._callers[name, tests] = []
            names = {file: list(dict.fromkeys((name, *self.project.summary(file)["r"].get(name, ())))) for file in self.files_with(name) if tests or not is_test_path(file)}
            for file in self.passing([file for file in names if not self.called_names(file).isdisjoint(names[file])]):
                calls = self._named_nodes(file)[0]
                for called in names[file]:
                    found += [CallSite(file=file, line=node.lineno, node=node, model=self, function=self.enclosing_function(node, file)) for node in calls.get(called, ())]
        return found

    def called_names(self, file):
        """Names that stand before a parenthesis in the text of a file: what is not here is not called there. The file is not parsed for it."""
        found = self._called.get(file)
        if found is None:
            found = self._called[file] = frozenset(self.project.summary(file)["k"])
        return found

    def calls_in(self, file, name):
        """[ast.Call] of the calls with this last name in one file."""
        return self._named_nodes(file)[0].get(name, ())

    def _named_nodes(self, file):
        """({name: calls}, {name: assignments to that attribute of an object}) of a file, read once and kept with its tree."""
        tree = self.tree(file)
        if tree is None:
            return {}, {}
        if not hasattr(tree, "named_nodes"):
            calls, stores = tree.named_nodes = {}, {}
            for node in all_nodes(tree):
                if isinstance(node, ast.Call):
                    called = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", None)
                    calls.setdefault(called, []).append(node)
                elif isinstance(node, ASSIGNING_NODES):
                    for target, value, _annotation in assigned_parts(node):
                        if isinstance(target, ast.Attribute):
                            stores.setdefault(target.attr, []).append((target.value, value, placed(node)))
        return tree.named_nodes

    def stores_of(self, name, tests=True):
        """[(receiver node, value node or None, statement, file)] of the places that set the attribute on another object than self."""
        found = self._stores.get((name, tests))
        if found is None:
            found = self._stores[name, tests] = []
            for file in self.passing([file for file in self.files if name in self.project.summary(file)["o"] and (tests or not is_test_path(file))]):
                found += [(*store, file) for store in self._named_nodes(file)[1].get(name, ())]
        if self._forgotten:
            return [(*(self.at_hand(node, file) for node in nodes), file) for *nodes, file in found]
        return found

    def keeps_result(self, info):
        """No decorator of the function changes what a call of it gives."""
        return all(self.types.keeps_result(name, info) for name in info.decorators)

    def callers(self, info, tests=True):
        """[CallSite] of the calls that are proven to run the function; tests: also those in the code of tests."""
        info = self.function_info(info)
        if info is None:
            return []
        return [site for site in self.each_site(self._sites(info, tests)) if info.key in self._targets_of(site)]

    def _targets_of(self, site):
        """Keys of the functions a call site runs, resolved once: thirty models have a save(), and each of them asks about every .save() of the project."""
        place = site.file, place_of(site._node)
        if place not in self._targets:
            self._targets[place] = frozenset(target.key for target in self.resolve_call(site.node, site.file))
        return self._targets[place]

    def each_site(self, sites):
        """The call sites one after another; the tree of a file goes again after its last one, see passing()."""
        for file, group in itertools.groupby(sites, key=lambda site: site.file):
            for _file in self.passing([file]):
                yield from group

    def _names_of(self, info):
        """The names a call of the function has; a class name runs __init__, of a subclass too."""
        names = [info.name]
        if info.cls is not None and info.name == "__init__":
            names += [info.cls.short_name] + [item.short_name for item in self.subclasses(info.cls)]
        return list(dict.fromkeys(names))

    def _sites(self, info, tests):
        """Calls that may run the function by their text."""
        return [site for name in self._names_of(info) for site in self.calls_named(name, tests)]

    def possible_callers(self, info, tests=True):
        """callers() and the calls of the same name whose receiver is not known."""
        return list(self.each_possible_caller(info, tests))

    def each_possible_caller(self, info, tests=True, near=None):
        """possible_callers() one after another: whoever needs one does not pay for all. near: True for the calls of its own module, which
        reads no other file, False for those of the other modules."""
        info = self.function_info(info)
        if info is None:
            return
        if near:
            sites = [CallSite(file=info.file, line=node.lineno, node=node, model=self, function=self.enclosing_function(node, info.file))
                     for name in self._names_of(info) for node in self.calls_in(info.file, name)]
        else:
            sites = [site for site in self._sites(info, tests) if near is None or site.file != info.file]
        for site in self.each_site(sites):
            targets = self.resolve_call(site.node, site.file)
            if info in targets or not targets and self.types.callee_unknown(site.node, site.file):
                yield site


def copy_definition(definition):
    return Definition(**{name: getattr(definition, name) for name in Definition.__slots__})
