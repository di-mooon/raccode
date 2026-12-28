"""The queries of one loop are one finding: whoever loads the rows before the loop reads all its queries at once and repairs them together.

join_queries(findings)   joins the findings of N_PLUS_ONE, QUERY_IN_LOOP and SAVE_IN_LOOP whose innermost loop is the same. The first one names the others, and the queries of
the loop that are no finding of their own (a value of its own for each row, a lookup that names the missing one): the reader decides about the loop as a whole. A comment that turns
one query off (noqa) has done so before: this one is not named, the others stay."""
import collections

from raccode.core import BLOCKING, Finding, finding_rule_id, is_allowed_at, read_text, sub_rule_ids
from raccode.shapes import QUERY_MANAGERS
from raccode.syntax import ast, attribute_chain, parse_python

LOOP_QUERY_CODES = {"N_PLUS_ONE", "QUERY_IN_LOOP", "SAVE_IN_LOOP"}
LOOP_STATEMENTS = (ast.For, ast.AsyncFor, ast.While)
OWN_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
ASKS_AT_ONCE = {name for word in ("aggregate", "bulk_create", "bulk_update", "count", "create", "delete", "earliest", "exists", "first", "get", "get_or_create", "in_bulk", "last", "latest",
                                  "update", "update_or_create") for name in (word, "a" + word)}   # filter() alone asks nothing yet
QUERIES_IN_WORDS = 8   # of the further ones only the lines
FIXES_IN_WORDS = 3


def join_queries(findings):
    by_file = collections.defaultdict(list)
    for finding in findings.findings:
        if finding[3] in LOOP_QUERY_CODES and finding[1].endswith(".py"):
            by_file[finding[1]].append(finding)
    said, gone = {}, set()
    for path, found in by_file.items():
        tree = parse_python(read_text(path))
        loops = [node for node in ast.walk(tree) if isinstance(node, LOOP_STATEMENTS)] if tree is not None else []
        groups = collections.defaultdict(list)
        for finding in found:
            around = [loop for loop in loops if loop.body[0].lineno <= finding[2] <= loop.end_lineno]
            if around:
                groups[id(max(around, key=lambda loop: loop.lineno))].append(finding)
        told = {finding[2] for finding in found}
        for loop in loops:
            if id(loop) in groups:
                first, *others = sorted(groups[id(loop)], key=lambda finding: (finding[0] != BLOCKING, finding[2]))
                said[id(first)] = with_other_queries(first, others, loop, told)
                gone.update(map(id, others))
    findings.findings = [said.get(id(finding), finding) for finding in findings.findings if id(finding) not in gone]


def with_other_queries(first, others, loop, told):
    named = [(finding[2], "{}{}".format(finding[4].partition(" inside ")[0].replace("database query ", ""), " ({})".format(finding_rule_id(finding)) if finding_rule_id(finding) != finding_rule_id(first) else ""))
             for finding in others]
    asked = {"QUERY_IN_LOOP", *("QUERY_IN_LOOP/" + sub_rule for sub_rule in sub_rule_ids("QUERY_IN_LOOP"))}
    named += [(line, text) for line, text in queries_in_steps(loop) if line not in told and not is_allowed_at(first[1], line, asked)]
    if not named:
        return first
    named.sort()
    words = ["line {} {}".format(*one) for one in named[:QUERIES_IN_WORDS]]
    if named[QUERIES_IN_WORDS:]:
        words.append("lines " + ", ".join(str(line) for line, _ in named[QUERIES_IN_WORDS:]))
    fixes = list(dict.fromkeys(finding[5] for finding in (first, *others)))
    return Finding((*first[:4], "{} More queries of the loop of line {}: {}.".format(first[4], loop.lineno, ", ".join(words)), "; ".join(fixes[:FIXES_IN_WORDS])),
                   first.sub_rule, first.strength, first.copied)


def queries_in_steps(loop):
    """(line, text) of the calls Model.objects...get() a step of the loop makes, those of a loop inside it too."""
    found, pending = {}, [*loop.body, *([loop.test] if isinstance(loop, ast.While) else [])]
    while pending:
        node = pending.pop()
        if isinstance(node, OWN_SCOPES):
            continue
        chain = attribute_chain(node) if isinstance(node, ast.Call) else ()
        if len(chain) > 2 and chain[1] in QUERY_MANAGERS and chain[0][:1].isupper() and chain[-1] in ASKS_AT_ONCE:
            found[node.lineno] = ".".join(chain)
            pending += [*node.args, *(word.value for word in node.keywords)]
        else:
            pending += ast.iter_child_nodes(node)
    return found.items()
