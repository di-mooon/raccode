"""What a helper of the project does with a value on its way into the log.

    given_back(call, file)           ids of the arguments that the result of a helper carries whole: "prefix_" + token"""
import ast

from raccode.model import base
from raccode.shared import node_in_model, project_model


def given_back(call, file):
    """ids of the arguments of a call that the helper of the project puts whole into what it returns."""
    model = project_model()
    own = node_in_model(call, file)
    targets = model.resolve_call(own, file) if own is not None else []
    if len(targets) != 1 or targets[0].name == "__init__":
        return set()
    carried = carried_parameters(targets[0])
    names = [item.name for item in targets[0].parameters if item.name not in ("self", "cls")]
    return {id(argument) for name, argument in zip(names, call.args) if name in carried} | {
        id(word.value) for word in call.keywords if word.arg in carried}


def carried_parameters(function):
    names, found = {item.name for item in function.parameters}, set()
    for statement in base.own_nodes(function.node):
        if isinstance(statement, ast.Return) and statement.value is not None:
            pending = [statement.value]
            while pending:
                node = pending.pop()
                if isinstance(node, ast.Name) and node.id in names:
                    found.add(node.id)
                elif isinstance(node, (ast.BinOp, ast.JoinedStr, ast.FormattedValue)):
                    pending += [item for item in ast.iter_child_nodes(node) if isinstance(item, ast.expr)]
                elif isinstance(node, ast.Call) and base.last_part(base.dotted_text(node.func) or "format") in ("format", "str", "join"):
                    pending += node.args + [word.value for word in node.keywords]
    return found
