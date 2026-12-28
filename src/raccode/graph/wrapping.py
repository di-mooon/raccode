"""What a decorator does with the function it gets (a module of graph/): calls it, gives it back, or keeps it for others.

@register("menu") puts the function into a list and somebody calls it from there without its name. The text of the decorator is read
when a question needs it: few definitions of a project are decorators, and a build does not pay for them."""
import ast

HARMLESS = {"wraps", "update_wrapper", "signature", "iscoroutinefunction", "isgeneratorfunction", "isasyncgenfunction", "callable", "isinstance",
            "getdoc", "getsource", "repr", "str", "id", "len", "hasattr", "getattr"}   # look at a function, do not keep it


def parameter_of(function, in_class):
    """The parameter that gets the decorated function."""
    names = [argument.arg for argument in function.args.posonlyargs + function.args.args]
    static = any(getattr(item, "id", None) == "staticmethod" for item in function.decorator_list)
    names = names[1:] if in_class and not static else names
    return names[0] if names else None


def keeps(function, name):
    """Is the parameter used in another way than fn(...), return fn, wraps(fn), fn.__name__?"""
    allowed = set()
    for node in ast.walk(function):
        if node.__class__ is ast.Call:
            allowed.add(id(node.func))
            called = getattr(node.func, "attr", None) or getattr(node.func, "id", None)
            if called in HARMLESS:
                allowed.update(id(item) for item in node.args + [keyword.value for keyword in node.keywords])
        elif node.__class__ is ast.Return and node.value is not None:
            allowed.add(id(node.value))
        elif node.__class__ is ast.Attribute and node.ctx.__class__ is ast.Load:
            allowed.add(id(node.value))
        elif node.__class__ is ast.Compare:
            allowed.update(id(item) for item in [node.left] + node.comparators)
    return any(node.__class__ is ast.Name and node.id == name and node.ctx.__class__ is ast.Load and id(node) not in allowed for node in ast.walk(function))


def own_returns(function):
    """Values of its return statements, not of those of the functions inside."""
    found, waiting = [], list(function.body)
    while waiting:
        node = waiting.pop()
        if node.__class__ is ast.Return and node.value is not None:
            found.append(node.value)
        elif node.__class__ not in (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda):
            waiting.extend(ast.iter_child_nodes(node))
    return found


def returned_functions(function):
    """Functions defined inside that are given back, alone or inside a call: return decorate; return wraps(fn)(inner)."""
    inside = {node.name: node for node in ast.walk(function) if node.__class__ in (ast.FunctionDef, ast.AsyncFunctionDef) and node is not function}
    names = {item.id for value in own_returns(function) for item in ast.walk(value) if item.__class__ is ast.Name}
    return [inside[name] for name in names if name in inside]


def keeps_what_it_gets(path, line, called):
    """The decorator defined at the line: does it hand the function on? called: it is written @name(...). True when it is not known."""
    try:
        with open(path, "rb") as handle:
            tree = ast.parse(handle.read())
    except (OSError, SyntaxError, ValueError, RecursionError):
        return True
    methods = {id(item) for node in ast.walk(tree) if node.__class__ is ast.ClassDef for item in node.body}
    function = next((node for node in ast.walk(tree) if node.__class__ in (ast.FunctionDef, ast.AsyncFunctionDef) and node.lineno == line), None)
    if function is None:   # a class, or the file was edited
        return True
    in_class = id(function) in methods
    getters = [(item, parameter_of(item, False)) for item in returned_functions(function)] if called else [(function, parameter_of(function, in_class))]
    first = parameter_of(function, in_class)
    if called and first and any(getattr(value, "id", None) == first for value in own_returns(function)):
        getters.append((function, first))   # works with and without brackets
    return not getters or any(name is None or keeps(item, name) for item, name in getters)
