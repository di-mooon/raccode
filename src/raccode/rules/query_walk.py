"""query_walk.py - the functions of the project that run when a method runs."""
import ast

MAX_FUNCTIONS = 200   # on the way from one method


class Reached:
    """A function the walk came to. cls: the class whose methods self means; is_repeated: it runs for each row of a loop."""
    def __init__(self, function, cls, is_repeated):
        self.function, self.cls, self.is_repeated = function, cls, is_repeated

    @property
    def key(self):
        return self.function.key, self.is_repeated


def callees(facts, reached):
    """[Reached] of the project functions a function names or calls. A function given away (map(self.one, rows)) may run for each row."""
    function, found = reached.function, []
    for node in body_nodes(function):
        targets = []
        if isinstance(node, ast.Call):
            targets = [(item, item.cls) for item in facts.model.resolve_call(node, function.file)]
        elif is_own_name(node) and reached.cls is not None:
            method = reached.cls.methods.get(node.attr)
            targets = [(method, reached.cls)] if method is not None else []
        elif isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Load):
            definition = facts.model.resolve(node, function.file)
            info = facts.model.function_info(definition) if definition is not None and definition.kind == "function" else None
            targets = [(info, info.cls)] if info is not None else []
        if not targets:
            continue
        parent = facts.parent(node, function.file)
        is_given_away = not isinstance(node, ast.Call) and not (isinstance(parent, ast.Call) and parent.func is node)
        is_repeated = reached.is_repeated or is_given_away and isinstance(parent, (ast.Call, ast.keyword)) or bool(facts.loops(node, function.file))
        found += [Reached(item, cls, is_repeated) for item, cls in targets if getattr(item, "node", None) is not None]
    return found


def walk(facts, starts):
    """Every Reached function from the starts; None as the last one when there are too many."""
    waiting, seen = list(starts), set()
    while waiting:
        reached = waiting.pop()
        if reached.key in seen:
            continue
        seen.add(reached.key)
        if len(seen) > MAX_FUNCTIONS:
            yield None
            return
        yield reached
        waiting += callees(facts, reached)


def body_nodes(function):
    """The nodes of a def without its decorators: they name the serializer for the docs."""
    body = function.node.body if isinstance(function.node.body, list) else [function.node.body]
    return [node for statement in body for node in ast.walk(statement)]


def is_own_name(node):
    return isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in ("self", "cls")
