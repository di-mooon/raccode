"""What two similar functions are for (a module of clones/api.py): the same frame around opposite work, or a
list of declarations, is nothing to share, however many lines look alike. Only for likely copies: equal statements are told."""
import ast
import re

from raccode.clones.report import CORE
from raccode.shapes import collect_local_names

# Words of two names that say the functions undo each other. put and get are not here: both can be the same request
OPPOSITE_WORDS = frozenset(map(frozenset, (
    ("add", "remove"), ("add", "delete"), ("add", "discard"), ("append", "remove"), ("create", "delete"), ("create", "destroy"),
    ("insert", "delete"), ("save", "delete"), ("set", "clear"), ("set", "unset"), ("archive", "unarchive"), ("record", "unrecord"),
    ("enable", "disable"), ("activate", "deactivate"), ("open", "close"), ("start", "stop"), ("lock", "unlock"),
    ("push", "pop"), ("subscribe", "unsubscribe"), ("register", "unregister"), ("approve", "reject"), ("accept", "reject"),
    ("accept", "decline"), ("accept", "refuse"), ("allow", "deny"), ("store", "retrieve"), ("show", "hide"), ("encode", "decode"),
    ("encrypt", "decrypt"), ("import", "export"), ("load", "dump"), ("grant", "revoke"), ("attach", "detach"), ("assign", "unassign"),
    ("publish", "unpublish"), ("link", "unlink"), ("increase", "decrease"), ("join", "leave"), ("install", "uninstall"),
    ("block", "unblock"), ("follow", "unfollow"), ("mount", "unmount"), ("connect", "disconnect"), ("ban", "unban"),
    ("mute", "unmute"), ("pin", "unpin"), ("freeze", "unfreeze"), ("pause", "resume"))))
# Opposite functions with so many equal nodes for each place that differs are one function with an argument
SHARED_OF_A_PLACE = 15
OPTION_METHODS = ("add_argument", "add_option", "add_argument_group", "add_mutually_exclusive_group")   # argparse, optparse
LITERALS = (ast.List, ast.Dict, ast.Tuple, ast.Set)


def words_of(name):
    return {word for word in re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name).lower().split("_") if word}


def are_opposite_names(name, other_name):
    words, others = words_of(name), words_of(other_name)
    return any(frozenset((word, other)) in OPPOSITE_WORDS for word in words - others for other in others - words)


def differs_for_opposites(saved, hole_count):
    return saved < SHARED_OF_A_PLACE * hole_count


def undoes_the_other(own, other, region):
    """add() and remove(): what they have in common is the way to the one statement that matters. Only the names of the two
    functions and of their classes count: a call of set_x here and clear_y there says nothing about what they are for."""
    return differs_for_opposites(region.saved, len(region.holes)) and (
        are_opposite_names(own.short_name, other.short_name) or are_opposite_names(own.owner or "", other.owner or ""))


def statements_in(entry, lines):
    """The outermost statements of the function that stand whole in these lines."""
    tree = CORE.parsed_repository_file(entry.file) if entry.file.endswith(".py") else None
    function = CORE.function_node_at(tree, entry.line, entry.name) if tree is not None else None
    found, pending = [], [] if function is None else list(CORE.body_without_docstring(function))
    while pending:
        statement = pending.pop()
        if lines[0] <= statement.lineno and statement.end_lineno <= lines[1]:
            found.append(statement)
        elif statement.lineno <= lines[1] and lines[0] <= statement.end_lineno:
            for part in ("body", "orelse", "finalbody"):
                pending.extend(getattr(statement, part, ()))
            for part in (*getattr(statement, "handlers", ()), *getattr(statement, "cases", ())):
                pending.extend(part.body)
    return found


def only_declares(own, other, region):
    """parser.add_argument("--day", type=int) line by line, or a list of parameters that is returned as it is written: data
    in the shape its library asks for. Two of them that differ are two lists."""
    if not region.holes:
        return False
    for entry, lines in ((own, region.own_lines), (other, region.other_lines)):
        statements = statements_in(entry, lines)
        if not statements:
            return False
        local_names = collect_local_names(CORE.function_node_at(CORE.parsed_repository_file(entry.file), entry.line, entry.name))
        if not all(is_declaration(statement, local_names) for statement in statements):
            return False
    return True


def is_declaration(statement, local_names):
    if isinstance(statement, ast.Return):
        value = statement.value
        while isinstance(value, ast.BinOp) and isinstance(value.op, ast.Add) and (
                is_asked_of_own_class(value.left) or is_written_as_data(value.left, local_names)):
            value = value.right   # the parameters of the base class + [the own ones]
        return isinstance(value, LITERALS) and is_written_as_data(value, local_names)
    call = statement.value if isinstance(statement, ast.Expr) else None
    return isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr in OPTION_METHODS


def is_asked_of_own_class(node):
    """self.common_parameters(view), super().parameters(view)"""
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute) or node.keywords:
        return False
    owner = node.func.value
    is_own = isinstance(owner, ast.Name) and owner.id in ("self", "cls") \
        or isinstance(owner, ast.Call) and isinstance(owner.func, ast.Name) and owner.func.id == "super"
    return is_own and all(isinstance(argument, ast.Name) for argument in node.args)


def is_written_as_data(node, local_names):
    """Constants, names of the module, and lists, dicts and calls made of them: it reads nothing the function was given."""
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return all(is_written_as_data(item, local_names) for item in node.elts)
    if isinstance(node, ast.Dict):
        return all(is_written_as_data(value, local_names) for value in node.values)
    if isinstance(node, ast.Call):
        return all(is_written_as_data(value, local_names)
                   for value in (node.func, *node.args, *(keyword.value for keyword in node.keywords)))
    if isinstance(node, ast.Attribute):
        return is_written_as_data(node.value, local_names)
    return isinstance(node, ast.Constant) or isinstance(node, ast.Name) and node.id not in local_names
