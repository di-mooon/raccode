"""A variable of a function is read at a place no way leads to that gives it a value: UnboundLocalError as soon as the line runs.

    if request.method == "POST":
        found = search(request.POST)
        return show(found)
    return show(found)        # only the branch that has left the function gave it a value

Speaks only when not one way brings a value. A variable that is given on some ways only is a matter of taste, and pylint names it. A name the module has
too is left to pyflakes (F823), an annotation to the type checkers: Python does not evaluate those of variables."""
import ast

from raccode.flow.api import FUNCTIONS, FlowTooLarge
from raccode.flow.project import Engine
from raccode.model.base import all_nodes, dotted_text, is_test_path, last_part
from raccode.names.closed import MISSING, Answer
from raccode.names.queries import Hit

SCOPES = (*FUNCTIONS, ast.ClassDef, ast.Lambda)
COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
KNOWS = {"NameError", "UnboundLocalError"}
BLOCKS = ("body", "orelse", "finalbody", "handlers", "cases")


class LocalNames:
    def __init__(self, offers):
        self.model = offers.model
        self._engine = None

    def find(self, file):
        tree = self.model.tree(file)
        if tree is None or is_test_path(file):
            return
        for function in all_nodes(tree):
            if isinstance(function, FUNCTIONS):
                names = names_to_ask(function) - set(self.model.project.summary(file)["n"])
                if names:
                    yield from self._unset(function, names, file)

    def _unset(self, function, names, file):
        if self._engine is None:
            self._engine = Engine(self.model)
        module = self._engine.module(file)
        try:
            flow = module.flow(function) if id(function) in module.nodes else None
        except FlowTooLarge:
            return
        if flow is None:
            return
        table, told = flow.name_table(), set()
        for node in sorted(module.scope_nodes(function, ast.Name), key=lambda item: (item.lineno, item.col_offset)):
            name = node.id
            if name not in names or name in told or not isinstance(node.ctx, ast.Load) or name not in table.by_name or name in flow.open_names() or flow.is_late(node):
                continue
            if any(definition.kind != "delete" for definition in flow.definitions(node)) or not flow.units_of(node) or not flow.reachable(node) or is_beside(module, node, function):
                continue
            told.add(name)
            given = [definition.node for definition in table.definitions if definition.name == name and definition.kind not in ("delete", "except")]
            if any(is_given_above(module, one, node) for one in given):
                yield Hit(sub_rule="local-name", file=file, line=node.lineno, name=name, because=[one.lineno for one in given if one is not None],
                          answer=Answer(state=MISSING, part=name, owner=function.name + "()", kind="variable"))


def is_given_above(module, given, node):
    """A line above gives the name a value, on another way. Without one a linter names the place: pyflakes reads from top to bottom (F821), pylint takes
    nothing of a try body for given in its handlers (E0601)."""
    if given is None or given.lineno >= node.lineno:
        return False
    statement, above = given, node
    while statement is not None and not isinstance(statement, ast.stmt):
        statement = module.parent.get(id(statement))
    while above is not None:
        if above is statement and not isinstance(above, (*SCOPES, ast.For, ast.AsyncFor, ast.With, ast.AsyncWith)):
            return False
        handler, above = above, module.parent.get(id(above))
        if isinstance(above, ast.Try) and isinstance(handler, ast.ExceptHandler) and any(statement is item or is_below(module, statement, item) for item in above.body):
            return False
    return True


def is_below(module, node, above):
    while node is not None and node is not above:
        node = module.parent.get(id(node))
    return node is above


def is_beside(module, node, function):
    """The name stands where Python does not read it, or where the code expects it to be missing: an annotation, except A, e: of Python 2, try ... except NameError."""
    child, above = node, module.parent.get(id(node))
    while above is not None and child is not function:
        if isinstance(above, ast.AnnAssign) and child is above.annotation or isinstance(above, ast.arg) or isinstance(above, FUNCTIONS) and child is above.returns:
            return True
        if isinstance(above, ast.ExceptHandler) and child is above.type and isinstance(child, ast.Tuple):
            return True
        if isinstance(above, ast.Try) and any(child is item for item in above.body) and any(
                last_part(dotted_text(item) or "?") in KNOWS for handler in above.handlers if handler.type is not None
                for item in (handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type])):
            return True
        if isinstance(above, ast.IfExp) and isinstance(above.test, ast.Constant):
            return True
        child, above = above, module.parent.get(id(above))
    return False


def names_to_ask(function):
    """Names of the function read at a place without a value given in a block around it before: a small part of all, the flow is built for those only."""
    asked, given = set(), set()
    _read_block(function.body, frozenset(), asked, given)
    return asked & given - {parameter.arg for parameter in (*function.args.posonlyargs, *function.args.args, *function.args.kwonlyargs, function.args.vararg, function.args.kwarg) if parameter is not None}


def _read_block(block, before, asked, given):
    """before: the names that have a value for sure when the block starts."""
    before = set(before)
    for statement in block:
        if isinstance(statement, SCOPES):
            before.add(statement.name)
            given.add(statement.name)
            continue
        inner = [getattr(statement, field) for field in BLOCKS if getattr(statement, field, None)]
        nested = {id(item) for part in inner for item in part}
        loads, stores = set(), set()
        pending = [child for child in ast.iter_child_nodes(statement) if id(child) not in nested]
        while pending:
            node = pending.pop()
            if isinstance(node, ast.Name):
                (loads if isinstance(node.ctx, ast.Load) else stores).add(node.id)
            elif isinstance(node, ast.alias):
                stores.add(node.asname or node.name.partition(".")[0])
            elif isinstance(node, SCOPES):
                continue
            pending.extend(ast.iter_child_nodes(node))
        asked |= loads - before
        given |= stores
        if isinstance(statement, ast.Delete):
            before -= stores
            asked |= stores
        for part in inner:
            for item in part:
                if isinstance(item, ast.ExceptHandler) or type(item).__name__ == "match_case":
                    own = {item.name} if isinstance(item, ast.ExceptHandler) and item.name else {
                        node.name for node in ast.walk(item.pattern) if getattr(node, "name", None)} | {node.rest for node in ast.walk(item.pattern) if getattr(node, "rest", None)} if hasattr(item, "pattern") else set()
                    given |= own
                    if isinstance(item, ast.ExceptHandler) and item.type is not None:
                        asked |= {node.id for node in ast.walk(item.type) if isinstance(node, ast.Name)} - before
                    _read_block(item.body, before | own, asked, given)
            if not isinstance(part[0], ast.ExceptHandler) and type(part[0]).__name__ != "match_case":
                _read_block(part, before | stores, asked, given)
        if not inner or isinstance(statement, (ast.With, ast.AsyncWith)):
            before |= stores
