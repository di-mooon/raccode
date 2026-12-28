"""What else has to change when two copies are joined as the advice says (a module of clones/api.py): a return among the shared
lines ends the shared function only, and self.__name has another name in a base class. It adds words to the advice, no finding."""
import ast

from raccode.clones.proven import RETURNS_EARLY
from raccode.clones.report import CORE
from raccode.clones.risks import function_of, joined
from raccode.clones.script_worth import ScriptSide
from raccode.clones.tree import Step
from raccode.clones.worth import Side, own_nodes

NESTED = ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef
JOINS = ("move ", "make ", "call ")   # the others say to delete one, to leave both or to rename
RETURNS = "; some of these lines return from {0}: there the caller has to check the result and return as well, else the code after the call goes on"
OWN_NAMES_OF_A_CLASS = "; {} {} used by methods that stay too, and in another class Python gives {} another name: move those methods as well, or write one underscore"


def add_steps(findings):
    for finding in findings:
        if finding.fix.startswith(JOINS):
            finding.fix += note_on_returns(finding) + note_on_private_names(finding)


def note_on_returns(finding):
    """if not name: return redirect(...) among lines after which the function goes on."""
    own, other, match = finding.pair.own, finding.pair.other, finding.pair.match
    if finding.doubt == RETURNS_EARLY:   # the message says it
        return ""
    if finding.code == "DUPLICATE_BLOCK" and match is not None and match.region is not None:
        callers = [(own, match.region.own_lines), (other, match.region.other_lines)]
        if finding.fix.startswith("call "):   # one of the two is the function that is called
            callers = callers[1:] if finding.fix.startswith("call {} in ".format(own.short_name)) else callers[:1]
        names = [entry.short_name for entry, lines in callers if returns_early(entry, lines)]
    elif finding.code == "DUPLICATE_FUNCTION" and finding.sub_rule != "module-copy" and match is not None and "equal lines" in finding.fix:
        names = [entry.short_name for entry, spans in (
            (own, [(hole.own.line, hole.own.end_line) for hole in match.holes if hole.other is None and isinstance(hole.own, Step)]),
            (other, [(hole.other.line, hole.other.end_line) for hole in match.holes if hole.own is None and isinstance(hole.other, Step)])) if returns_before(entry, spans)]
    else:
        return ""
    return RETURNS.format("both functions" if len(names) == 2 else names[0]) if names else ""


def returns_before(entry, spans):
    """Of two whole functions the equal lines go: a return among them stands before lines (spans) that stay with this function."""
    function = function_of(entry) if spans else None
    last = max(first for first, _ in spans) if spans else 0
    return function is not None and any(isinstance(node, ast.Return) and node.lineno < last and not any(
        first <= node.lineno <= end for first, end in spans) for statement in function.body if not isinstance(statement, NESTED) for node in own_nodes(statement))


def returns_early(entry, lines):
    if not entry.file.endswith(".py"):
        side = ScriptSide(entry, lines)
        return bool(side.body) and side.leaves_early and side.body[-1].type != "return_statement"
    side = Side(entry, lines)
    return bool(side.body) and side.leaves_early and any(isinstance(node, ast.Return) for statement in side.body if not isinstance(statement, NESTED) for node in own_nodes(statement))


def note_on_private_names(finding):
    """__init__ goes to a base class and writes self.__message, the property that stays reads it: Base__message there, Report__message here."""
    if not ("base class" in finding.fix or "mixin" in finding.fix):
        return ""
    moved = {}   # (file, line of the class) -> (the class, the lines that go)
    for pair in finding.parts:
        for entry in (pair.own, pair.other):
            node = class_around(entry) if entry.kind == "method" else None
            if node is not None:
                moved.setdefault((entry.file, node.lineno), (node, []))[1].append((entry.line, entry.end_line))
    names = set()
    for node, spans in moved.values():
        gone, left = set(), set()
        for part in ast.walk(node):
            if isinstance(part, ast.Attribute) and part.attr.startswith("__") and not part.attr.endswith("__"):
                (gone if any(first <= part.lineno <= last for first, last in spans) else left).add(part.attr)
            elif isinstance(part, (ast.FunctionDef, ast.AsyncFunctionDef)) and part.name.startswith("__") and not part.name.endswith("__"):
                (gone if any(first <= part.lineno <= last for first, last in spans) else left).add(part.name)
        names |= gone & left
    if not names:
        return ""
    return OWN_NAMES_OF_A_CLASS.format(joined(["self." + name for name in sorted(names)]), "are" if len(names) > 1 else "is", "them" if len(names) > 1 else "it")


def class_around(entry):
    tree = CORE.parsed_repository_file(entry.file) if entry.file.endswith(".py") else None
    around = [node for node in ast.walk(tree) if isinstance(node, ast.ClassDef) and node.lineno < entry.line <= node.end_lineno] if tree is not None else []
    return max(around, key=lambda node: node.lineno, default=None)
