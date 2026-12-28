"""The conditions of a query with their side: filter(state=NEW) takes the rows that exclude(state=NEW) and filter(~Q(state=NEW)) leave out. Part of the
project model (model/api.py); only the call itself is read, so the index asks it too.

query_conditions(call)        [Condition] of filter(...), exclude(...), get(...), with those inside Q(...) and inside a query that is an argument"""
import ast
from collections import namedtuple

# keyword: the ast.keyword (state__in=[NEW, OLD]). is_left_out: the rows it fits are not among those of the query. is_alone: every row of the query keeps to it;
# not so for one side of Q(...) | Q(...), and for one of two conditions of the same exclude(), which leaves out only the rows both fit
Condition = namedtuple("Condition", "keyword is_left_out is_alone")
LEAVES_OUT = ("exclude",)


def query_conditions(call):
    is_left_out = isinstance(call.func, ast.Attribute) and call.func.attr in LEAVES_OUT
    return _of_call(call, is_left_out, True)


def _of_call(call, is_left_out, is_alone):
    keywords = [word for word in call.keywords if word.arg]
    parts = len(call.args) + len(call.keywords)
    is_alone = is_alone and not (is_left_out and parts > 1)
    found = [Condition(word, is_left_out, is_alone) for word in keywords]
    for argument in call.args:
        found += _of_argument(argument, is_left_out, is_alone)
    return found


def _of_argument(node, is_left_out, is_alone):
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.Invert, ast.Not)):
        return _of_argument(node.operand, not is_left_out, is_alone)
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.BitAnd, ast.BitOr)):   # not (a or b): neither of them
        is_alone = is_alone and isinstance(node.op, ast.BitOr) == is_left_out
        return _of_argument(node.left, is_left_out, is_alone) + _of_argument(node.right, is_left_out, is_alone)
    if isinstance(node, ast.Call):
        name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
        if name == "Q":
            return _of_call(node, is_left_out, is_alone)
        is_left_out = is_left_out != (name in LEAVES_OUT)   # Exists(Line.objects.filter(order=OuterRef("pk")).exclude(state=NEW))
        found = _of_argument(node.func.value, is_left_out != (name in LEAVES_OUT), False) if isinstance(node.func, ast.Attribute) else []
        for part in [*node.args, *(word.value for word in node.keywords)]:
            found += _of_argument(part, is_left_out, False)
        return found + [Condition(word, is_left_out, False) for word in node.keywords if word.arg]
    return [found for child in ast.iter_child_nodes(node) for found in _of_argument(child, is_left_out, False)]
