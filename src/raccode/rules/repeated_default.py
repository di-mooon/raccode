"""repeated_default.py - ALREADY_CHECKED/same-default: `x.get(key, d) if key in x else d` asks for the key twice: get() alone gives d for a missing key."""
from raccode.core import CHECK, sub_rule_of
from raccode.model.base import all_nodes
from raccode.shared import project_model
from raccode.syntax import ast


def check_repeated_default(file_path, changed_lines, findings):
    for line, message in repeated_defaults(project_model(), file_path):
        if line in changed_lines:
            findings.add(CHECK, file_path, line, "ALREADY_CHECKED", message, "write the call alone, without the condition", sub_rule=sub_rule_of("ALREADY_CHECKED", "same-default"))


def repeated_defaults(model, file_path):
    source = model.source(file_path)
    if " in " not in source or ".get(" not in source:
        return
    for node in all_nodes(model.tree(file_path) or ast.Module([], [])):
        value, other = two_values(node)
        if not is_plain_get(value) or not isinstance(node.test, ast.Compare) or len(node.test.ops) != 1 or not isinstance(node.test.ops[0], ast.In):
            continue
        key, owner = node.test.left, node.test.comparators[0]
        default = ast.unparse(value.args[1]) if len(value.args) == 2 else "None"
        if isinstance(key, ast.Constant) and key.value is not None and reads_the_same(key, value.args[0]) and reads_the_same(owner, value.func.value) and default == ast.unparse(other):
            yield node.lineno, "{} gives {} for a missing {!r} already: the condition around it is superfluous.".format(ast.unparse(value), default, key.value)


def two_values(node):
    """What `a if test else b` gives, or an if and its else that only assign one name or only return."""
    if isinstance(node, ast.IfExp):
        return node.body, node.orelse
    if not isinstance(node, ast.If) or len(node.body) != 1 or len(node.orelse) != 1:
        return None, None
    first, second = node.body[0], node.orelse[0]
    if isinstance(first, ast.Return) and isinstance(second, ast.Return) and second.value is not None:
        return first.value, second.value
    if isinstance(first, ast.Assign) and isinstance(second, ast.Assign) and len(first.targets) == len(second.targets) == 1 and reads_the_same(first.targets[0], second.targets[0]):
        return first.value, second.value
    return None, None


def is_plain_get(call):
    return isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == "get" and len(call.args) in (1, 2) and not call.keywords


def reads_the_same(first, second):
    return ast.unparse(first) == ast.unparse(second)
