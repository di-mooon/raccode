"""Do two equal tests of two classes run on the same: what a method of a common base calls on self may be another one in each class."""
import ast
import posixpath

OBJECT = {"self", "cls", "super()", "type(self)", "self.__class__", "request.cls", "request.instance"}
TEST_CLASS_FRAME = ("setUp", "setUpClass", "setUpTestData", "setup_method", "setup_class", "asyncSetUp", "tearDown", "tearDownClass",
                    "teardown_method", "teardown_class", "asyncTearDown", "setup", "teardown")
# their methods call nothing of the class below them but its set up; what they read there is a plain attribute, and all of these are compared
LIBRARY_BASES = {"object", "TestCase", "AsyncTestCase", "IsolatedAsyncioTestCase", "SimpleTestCase", "TransactionTestCase", "LiveServerTestCase", "StaticLiveServerTestCase",
                 "APITestCase", "APISimpleTestCase", "APITransactionTestCase", "APILiveServerTestCase"}
LIBRARIES = {"unittest", "django", "rest_framework", "asynctest"}
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
MOST_BASES = 40


def asked_of_self(node):
    """(names the code asks of its object, whether it may ask for others: self is handed on, or a name is made while it runs)."""
    names, parents = set(), {child: part for part in ast.walk(node) for child in ast.iter_child_nodes(part)}
    is_open = False
    for part in ast.walk(node):
        if isinstance(part, ast.Attribute) and ast.unparse(part.value) in OBJECT or isinstance(part, ast.Attribute) and is_super(part.value):
            names.add(part.attr)
        elif isinstance(part, ast.Name) and part.id in ("self", "cls") and isinstance(part.ctx, ast.Load):
            above = parents.get(part)
            if isinstance(above, ast.Attribute) or isinstance(above, ast.Call) and getattr(above.func, "id", "") in ("super", "type", "isinstance", "id", "repr", "str"):
                continue
            if isinstance(above, ast.Call) and getattr(above.func, "id", "") in ("getattr", "hasattr", "setattr") and above.args[0] is part and len(above.args) > 1 and isinstance(above.args[1], ast.Constant):
                names.add(above.args[1].value)
            elif not is_call_of_a_base(above):
                is_open = True
    return frozenset(names), is_open


def is_super(node):
    """super(), super(TestShop, self)"""
    return isinstance(node, ast.Call) and getattr(node.func, "id", "") == "super"


def is_call_of_a_base(node):
    """TestCase.setUp(self): the name is asked for as a part of the set up."""
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in TEST_CLASS_FRAME


def defined_in(class_node, name):
    """The definitions of a name in the body of a class."""
    found = []
    for item in class_node.body:
        if isinstance(item, (*FUNCTIONS, ast.ClassDef)):
            if item.name == name:
                found.append(item)
        elif any(isinstance(part, ast.Name) and part.id == name and isinstance(part.ctx, ast.Store) for part in ast.walk(item)):
            found.append(item)
    return found


def helpers_of(class_node):
    """All of the body but the tests and the docstring."""
    return sorted(ast.dump(item) for item in class_node.body if not (isinstance(item, FUNCTIONS) and item.name.startswith("test"))
                  and not (isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant)) and not isinstance(item, ast.Pass))


def bases_of(project, module, class_node):
    """([class of the project above it, all the way up], whether each of the others is a plain one of a library)."""
    pending, found, are_plain = [(module, class_node)], [], True
    while pending and len(found) < MOST_BASES:
        module, node = pending.pop()
        for base in node.bases:
            place = class_named(project, module, ast.unparse(base))
            if place is None:
                name = ast.unparse(base)
                origin = module.imports.get(name.partition(".")[0], name)
                are_plain = are_plain and (name == "object" or name.rpartition(".")[2] in LIBRARY_BASES and origin.partition(".")[0] in LIBRARIES)
            elif all(place[1] is not known for known in found):
                found.append(place[1])
                pending.append(place)
    return found, are_plain and not pending


def class_named(project, module, name, left=8):
    """(module, class) a dotted name stands for in a file; None: it is not of the project, or cannot be found."""
    first, _, rest = name.partition(".")
    if not rest and isinstance(module.own.get(first), ast.ClassDef):
        return module, module.own[first]
    if first not in module.imports or not left:
        return None
    dotted = ".".join(filter(None, (module.imports[first], rest)))
    parts, root = dotted.split("."), project.root_of(module.path)
    for folder in dict.fromkeys(("", root, posixpath.join(root, "src"), "src", posixpath.dirname(module.path))):
        for end in ("/".join(parts[:-1]) + ".py", "/".join(parts[:-1]) + "/__init__.py"):
            path = posixpath.join(folder, end)
            if len(parts) > 1 and path != module.path and project.read(path) is not None:
                other = project.module(path)
                return class_named(project, other, parts[-1], left - 1) if other is not None else None
    return None


def asked_by_fixtures(project, module, names):
    """What the fixtures a test asks for read of its class: request.cls.url."""
    seen, pending, asked = set(), list(names), set()
    while pending:
        name = pending.pop()
        node = project.found(module, name)[1] if name not in seen else None
        seen.add(name)
        if isinstance(node, FUNCTIONS):
            asked |= asked_of_self(node)[0]
            pending.extend(argument.arg for argument in node.args.args)
    return asked


def waits_for_heirs(project, unit, class_node):
    """class PageMixin: view_name = None ... reverse(self.view_name): nobody runs the class itself, its heirs give the value, each its own."""
    empty = {name.id for item in class_node.body if isinstance(item, (ast.Assign, ast.AnnAssign)) and (item.value is None or isinstance(item.value, ast.Constant) and item.value.value is None)
             for name in (item.targets if isinstance(item, ast.Assign) else [item.target]) if isinstance(name, ast.Name)}
    if not empty or class_node.name.startswith("Test") or empty.isdisjoint(asked_of_self(unit.node)[0]):
        return False
    return not any(ast.unparse(base).rpartition(".")[2] in LIBRARY_BASES - {"object"} for node in (class_node, *bases_of(project, unit.module, class_node)[0]) for base in node.bases)


def run_on_one_class(project, own, other):
    """Every name the two tests reach on self, by way of the bases too, is defined alike in both classes. Where that cannot be told (a base that
    is not found and no plain one, self given to a function) all helpers of the two classes have to be equal. The bases themselves are equal already."""
    here, there = own.owner, other.owner
    if here is there or here is None or there is None:
        return True
    if waits_for_heirs(project, own, here):
        return False
    if helpers_of(here) == helpers_of(there):
        return True
    above, are_plain = bases_of(project, own.module, here)
    if not are_plain:
        return False
    names, is_open = asked_of_self(own.node)
    fixtures = {argument.arg for argument in own.node.args.args} - {"self", "cls"}
    pending = [*names, *TEST_CLASS_FRAME, *asked_by_fixtures(project, own.module, fixtures)]
    pending += [item.name for node in (here, there, *above) for item in node.body if isinstance(item, FUNCTIONS) and any("fixture" in ast.unparse(mark) for mark in item.decorator_list)]
    seen = set()
    while pending and not is_open:
        name = pending.pop()
        if name in seen:
            continue
        seen.add(name)
        found = defined_in(here, name)
        if [ast.dump(item) for item in found] != [ast.dump(item) for item in defined_in(there, name)]:
            return False
        for item in (*found, *(part for node in above for part in defined_in(node, name))):
            more, is_open_there = asked_of_self(item)
            is_open = is_open or is_open_there
            pending.extend(more)
    return not is_open
