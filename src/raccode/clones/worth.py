"""Is a likely copy worth a change of the code (a module of clones/api.py)? A careful reviewer asks for one
when the two share work of their own, not the frame every view, command or handler of the project has. No single number tells
the two apart, so many weak facts are added up with fixed weights. The weights are fitted on findings that were read twice, in
projects of many kinds. Only Python functions and parts of them: nothing else was read."""
import ast
import difflib
import math
import os
import re

from raccode.clones.index import SHAPES, WORDS
from raccode.clones.match import different_places
from raccode.clones.python import iterate_units
from raccode.clones.report import CORE
from raccode.clones.shape import all_nodes, shape_of, words_of_heads
from raccode.clones.tree import flat_heads

LEAST_FUNCTIONS = 100   # in a smaller project it says nothing how many functions have a statement
# From this sum a finding is told. Read blind on projects the weights were not fitted on: about 64 of 100 told ones are worth
# a change (57 without weights), seven of ten that are worth one are told, and about eight of ten where a forgotten copy does
# real harm. A stricter limit loses more of those than it gains. The rest is counted in a Note (--weak).
# None: every likely copy is told, the two cuts are off too
USUAL_WEIGHT = 0.9   # of a pair nothing weighs: a small project, a class
WORTH = -0.4684
LEAST_STATEMENTS, LEAST_NODES = 4, 30   # work that is worth a function for both: this many statements, or so many parts of expressions
# fact: (is it a count, which grows by its logarithm; mean, spread, weight)
FACTS = {
    "work_rare": (True, 2.1001, 1.5264, 0.0918),
    "template_share": (False, -0.4812, 0.3261, 0.3509),
    "work_kept": (True, 3.6616, 0.6231, 0.1901),
    "lin_whole_int": (False, 0.6888, 0.2026, 0.2392),
    "text_ratio": (False, 0.4991, 0.2319, 0.2887),
    "share": (False, 0.5918, 0.3065, -0.0503),
    "saved": (True, 3.6400, 0.4669, 0.2395),
    "work_nodes": (True, 3.3663, 0.9613, -0.0590),
    "decision_density": (False, 0.0235, 0.0335, 0.0752),
    "w_query": (False, 0.1882, 0.2878, 0.0481),
    "w_declare": (False, 0.0389, 0.1595, -0.1142),
    "literal_share": (False, -0.2011, 0.1368, 0.0554),
    "hole_step": (True, -0.3596, 0.5790, 0.2823),
    "hole_expr": (True, -0.1188, 0.2940, 0.1441),
    "hook": (False, -0.2626, 0.4400, 0.3097),
    "n_log": (False, 0.2150, 0.6389, -0.0851),
    "rest_nodes": (True, -3.6221, 1.8003, 0.0702),
    "lines": (True, 2.4071, 0.6130, 0.0213),
    "gain_ratio": (True, 0.3125, 0.5171, 0.2112),
    "glue": (False, -0.5813, 0.3180, 0.0941),
    "thin": (False, -0.1932, 0.3948, 0.1612),
    "script_one": (False, -0.0408, 0.1979, 0.0198),
    "params_per_statement": (True, -0.5589, 0.3180, 0.1851),
    "part_of_function": (False, 0.5455, 0.2975, -0.2146),
    "interface_short": (False, -0.0884, 0.2839, 0.1959),
    "conditions_kept": (True, 0.6600, 0.5997, 0.1527),
    "sample_path": (False, -0.0490, 0.2158, 0.2513),
    "async_twin": (False, -0.0041, 0.0638, 0.2227),
    "advice_call": (False, -0.0272, 0.1627, -0.0468),
    "scripts": (False, -0.0367, 0.1881, 0.1974),
    "yields": (False, -0.0095, 0.0971, -0.0919),
}
DECLARE = {"add_argument", "add_option", "add_parser", "add_mutually_exclusive_group", "add_argument_group"}
LOG = {"debug", "info", "warning", "warn", "error", "exception", "log", "print", "echo"}
QUERY = {"filter", "exclude", "get", "objects", "annotate", "aggregate", "select_related", "prefetch_related", "order_by",
         "values", "values_list", "get_or_create", "update_or_create", "create", "query", "execute", "session", "select",
         "where", "join", "first", "exists", "count"}
LITERAL = {"const", "words", "text", "kw", "pair", "dict", "list", "tuple", "set"}
DECIDE = {"Eq", "NotEq", "Lt", "LtE", "In", "NotIn", "Is", "IsNot", "and", "or", "not", "choice"}
STATEMENTS = {"do", "assign", "return", "if", "for", "while", "with", "try", "raise", "augment"}
# a function with one of these decides something, else it only hands over, builds or declares
CHOICES = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.IfExp, ast.BoolOp, ast.Compare, ast.comprehension,
           ast.Match, *([ast.TryStar] if hasattr(ast, "TryStar") else []))
# how much a node of a statement says about the work of a function, by what the statement does
WORK = {"decide": 1.5, "query": 1.5, "compute": 1.2, "call": 1, "loop": 1, "raise": 1.2, "return": .7, "frame": .4, "copy": .4,
        "log": .2, "declare": .1}
SAMPLE_PATTERN = re.compile(
    r"(^|/)(samples?|examples?|demos?|tutorials?|test_?utils?|testing|testutils?|fixtures?|benchmarks?|playground)(/|_)"
    r"|(^|/)(smoke|sample|example|demo)_[^/]*$|[-_](samples?|examples?)/|Sample\.py$", re.IGNORECASE)
OLD_PATTERN = re.compile(r"(^|/)(deprecated|legacy)(/|_|\.)")
PUT_AWAY_PATTERN = re.compile(r"(?:^|.*/)(?:\w*_)?(?:archived?|unused(?:_\w+)?)(?=/)", re.IGNORECASE)
COROUTINE_PATTERN = re.compile(r"^\s*async def", re.MULTILINE)


def is_put_away(path):
    """Code nobody keeps any more: below a folder unused..., or archive that is no package (a package of that name is a part of
    the program that archives something)."""
    folder = PUT_AWAY_PATTERN.match(path)
    return folder is not None and ("unused" in folder[0].rpartition("/")[2].lower() or not os.path.exists(os.path.join(folder[0], "__init__.py")))


FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def called_names(node):
    return [inner.kids[0].value for inner in all_nodes(node)
            if inner.kind == "call" and inner.kids and inner.kids[0].kind in ("attr", "global")]


def kind_of(node):
    """What a statement does for its function."""
    inside, called = list(all_nodes(node)), {name.lower() for name in called_names(node)}
    if called & DECLARE:
        return "declare"
    if node.kind == "do" and called & LOG:
        return "log"
    known = {"raise": "raise", "if": "decide", "while": "decide", "for": "loop", "with": "frame", "try": "frame",
             "except": "frame", "handler": "frame"}.get(node.kind)
    if known:
        return known
    if node.kind != "return" and not called and len(inside) <= 6:
        return "copy"
    if len(inside) >= 8 and sum(inner.kind in LITERAL for inner in inside) / len(inside) > .6:
        return "declare"
    if called & QUERY or any(inner.kind == "attr" and inner.value == "objects" for inner in inside):
        return "query"
    return "return" if node.kind == "return" else "call" if called else "compute"


class Shared:
    """A statement both functions have: what it does, its size, the places that differ, whether it is the same without its
    literals, and how many functions of the project have it."""

    def __init__(self, index, own, other, holes, kind):
        shape = shape_of(own)
        self.kind, self.size, self.holes = kind, own.size, holes
        self.is_equal, self.functions = shape == shape_of(other), index.count_of(SHAPES, shape)
        self.own, self.called = own, set(called_names(own)) & set(called_names(other))


def is_little_work(statements):
    """Too little for a function of both: the call of a shared one is no less to read. self.kp = kp is no work, it only puts a value somewhere."""
    nodes = [node for item in statements for node in ast.walk(item)]
    works = [node for node in nodes if isinstance(node, ast.stmt) and not (
        isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(node.value, (ast.Name, ast.Attribute, ast.Constant, type(None))))]
    return len(works) < LEAST_STATEMENTS and sum(isinstance(node, (ast.stmt, ast.expr)) for node in nodes) < LEAST_NODES


class Side:
    """What stands in the lines a finding tells of one function, and what a shared function for them would be given and
    give back."""

    def __init__(self, entry, lines):
        self.text = CORE.read_text(entry.file) or ""
        self.rows = self.text.split("\n")
        tree = CORE.parsed_repository_file(entry.file)
        self.function, owner = next(((node, owner) for node, name, owner, _ in iterate_units(tree)
                                     if name == entry.name and first_line(node) == entry.line), (None, None)) \
            if tree is not None else (None, None)
        self.has_owner, self.has_base, self.body = owner is not None, owner is not None and bool(owner.bases), []
        if self.function is None:
            return
        self.collect(self.function.body[1:] if ast.get_docstring(self.function) is not None else self.function.body,
                     *(lines or (self.function.lineno, self.function.end_lineno)))
        if self.body:
            self.measure()

    def collect(self, block, first, last):
        for statement in block:
            if first <= statement.lineno and statement.end_lineno <= last:
                self.body.append(statement)
                continue
            for part in ("body", "orelse", "finalbody"):
                self.collect(getattr(statement, part, ()), first, last)
            for handler in getattr(statement, "handlers", ()):
                self.collect(handler.body, first, last)

    def measure(self):
        first, last = min(node.lineno for node in self.body), max(node.end_lineno for node in self.body)
        arguments, kept, loaded, written = self.function.args, set(), set(), set()
        for statement in self.function.body:
            kept |= names_in(statement, ast.Store)
        kept |= {argument.arg for argument in (*arguments.args, *arguments.kwonlyargs, *arguments.posonlyargs)}
        for statement in self.body:
            loaded |= (names_in(statement, ast.Load) & kept) - written
            written |= names_in(statement, ast.Store)
        read_after = {node.id for node in ast.walk(self.function) if isinstance(node, ast.Name)
                      and isinstance(node.ctx, ast.Load) and node.lineno > last}
        self.inputs, self.outputs = len(loaded - {"self", "cls"}), len(written & read_after)
        is_end = isinstance(self.body[-1], (ast.Return, ast.Raise)) or last >= self.function.end_lineno
        self.leaves_early = not is_end and has_exit(self.body)
        self.code_lines = sum(bool(row.strip()) and not row.strip().startswith("#") for row in self.rows[first - 1:last])
        self.all_lines = sum(bool(row.strip()) for row in self.rows[self.function.lineno - 1:self.function.end_lineno])
        inside = [node for statement in self.body for node in own_nodes(statement)]
        self.statements = sum(isinstance(node, ast.stmt) for node in inside)
        self.has_yield = any(isinstance(node, (ast.Yield, ast.YieldFrom)) for node in inside)


def first_line(function):
    return min([function.lineno, *[decorator.lineno for decorator in function.decorator_list]])


def own_nodes(statement):
    """The nodes of a statement without what is inside of a nested function."""
    pending = [statement]
    while pending:
        node = pending.pop()
        yield node
        if node is statement or not isinstance(node, (*FUNCTIONS, ast.Lambda)):
            pending.extend(ast.iter_child_nodes(node))


def names_in(statement, context):
    return {node.id for node in own_nodes(statement) if isinstance(node, ast.Name) and isinstance(node.ctx, context)}


def has_exit(block, is_in_loop=False):
    """A return, or a break or continue of a loop around the block: a call cannot do that for its caller."""
    for statement in block:
        if isinstance(statement, ast.Return) or isinstance(statement, (ast.Continue, ast.Break)) and not is_in_loop:
            return True
        if isinstance(statement, (*FUNCTIONS, ast.ClassDef)):
            continue
        is_loop = is_in_loop or isinstance(statement, (ast.For, ast.While, ast.AsyncFor))
        if any(has_exit(getattr(statement, part, ()), is_loop) for part in ("body", "orelse", "finalbody")) \
                or any(has_exit(handler.body, is_loop) for handler in getattr(statement, "handlers", ())):
            return True
    return False


def larger(hole):
    return max(0 if node is None else node.size for node in (hole.own, hole.other))


def is_step_place(hole):
    """One of the two has a statement here, the other one has nothing."""
    node = hole.own or hole.other
    return (hole.own is None or hole.other is None) and node.kind in STATEMENTS


def is_expression_place(hole):
    """More than a name, a constant or a text differs."""
    own, other = hole.own, hole.other
    return own is not None and other is not None and (own.size > 2 or other.size > 2) \
        and "words" not in (own.kind, other.kind) and not own.kind == other.kind == "text"


def common_words(index, own, other):
    """Weighted share of the names and constants both functions have: a rare one counts more."""
    functions = index.function_count
    own_words, other_words = (words_of_heads(flat_heads(index.steps(entry))) for entry in (own, other))

    def weight(words):
        return sum(math.log((functions + 1) / (index.count_of(WORDS, word) + 1)) for word in sorted(words))
    return 2 * weight(own_words & other_words) / max(weight(own_words) + weight(other_words), 1e-9)


def facts_of(index, finding, match, is_whole, side_type=Side, kind_of_statement=kind_of, work=None):
    """name -> number for the finding, None when its code is not found. match: the template of its two functions, compared
    from anew: a pair that waits for the report has let go of its statements. More is better, so what speaks against a
    change is below zero."""
    own, other, region = finding.pair.own, finding.pair.other, match.region
    told = match.whole if is_whole else region
    work = work or WORK
    sides = [side_type(entry, None if is_whole else lines)
             for entry, lines in ((own, finding.lines), (other, finding.other_lines))]
    if not all(side.body for side in sides):
        return None
    shared = []
    for same in match.same:
        node = match.own_heads[same.own_index].node
        if is_whole or told.own_lines[0] <= node.line <= told.own_lines[1]:
            shared.append(Shared(index, node, match.other_heads[same.other_index].node, same.holes, kind_of_statement(node)))
    if not shared:
        return None
    copies, holes = len(finding.copies), different_places(told.holes)
    size = sum(statement.size for statement in shared)
    inside = [node for statement in shared for node in all_nodes(statement.own)]

    def share_of(*kinds):
        return sum(statement.size for statement in shared if statement.kind in kinds) / size
    decisions = sum(node.kind in DECIDE for node in inside)
    helpers = sum(0 < index.name_count(name) <= 3 for statement in shared for name in statement.called)
    lines, statements = min(side.code_lines for side in sides), min(side.statements for side in sides)
    parameters = max(side.inputs for side in sides) + len(holes)
    call_cost = 1 + parameters / 4 + max(max(side.outputs for side in sides) - 1, 0) / 2 \
        + 2 * any(side.leaves_early for side in sides)
    texts = ["\n".join(side.rows[entry.line - 1:entry.end_line]) for side, entry in zip(sides, (own, other))]
    rows = [[row.strip() for row in text.split("\n") if row.strip()] for text in texts]
    scripts = ["__main__" in side.text for side in sides] if own.file != other.file else [False, False]
    is_same_name = own.short_name == other.short_name
    is_interface = is_same_name and sides[0].has_base and sides[1].has_owner
    return {
        "work_rare": sum(work[one.kind] * one.size for one in shared if one.is_equal and one.functions <= 3 + copies),
        "template_share": -sum(one.size for one in shared if one.functions >= 4 + copies) / size,
        "work_kept": sum(work[one.kind] * max(one.size - 2 * sum(map(larger, one.holes)), 0) for one in shared),
        "lin_whole_int": common_words(index, own, other),
        "text_ratio": difflib.SequenceMatcher(None, *rows, autojunk=False).ratio(),
        "share": min(region.own_share, region.other_share),
        "saved": told.saved,
        "work_nodes": size * share_of("decide", "query", "call", "compute", "loop", "raise"),
        "decision_density": decisions / len(inside),
        "w_query": share_of("query"),
        "w_declare": share_of("declare"),
        "literal_share": -sum(node.kind in LITERAL for node in inside) / len(inside),
        "hole_step": -sum(map(is_step_place, holes)),
        "hole_expr": -sum(map(is_expression_place, holes)),
        "hook": -float(is_same_name and index.name_count(own.short_name) >= 4),
        "n_log": sum(one.kind == "log" for one in shared),
        "rest_nodes": -(own.nodes * (1 - region.own_share) + other.nodes * (1 - region.other_share)),
        "lines": lines,
        "gain_ratio": ((1 + copies) * lines - (2 + copies) * call_cost - 2) / max(lines, 1),
        "glue": -share_of("call", "return", "copy", "log", "frame"),
        "thin": -float(lines <= 8 and helpers >= 1 and decisions <= 1),
        "script_one": -float(any(scripts)),
        "params_per_statement": -parameters / max(statements, 1),
        "part_of_function": min(side.code_lines / max(side.all_lines, 1) for side in sides),
        "interface_short": -float(is_interface and lines <= 6),
        "conditions_kept": sum(one.kind in ("decide", "raise", "loop") and not one.holes for one in shared),
        "sample_path": -float(any(SAMPLE_PATTERN.search(entry.file) for entry in (own, other))),
        "async_twin": -float(len({bool(COROUTINE_PATTERN.search(text)) for text in texts}) > 1),
        "advice_call": -float(finding.fix.startswith("call ")),
        "scripts": -float(all(scripts)),
        "yields": -float(sides[0].has_yield)}


def worth_of(facts, weights=FACTS):
    """The weighted sum: how far each fact is from its mean, in spreads."""
    total = 0.0
    for name, (is_count, mean, spread, weight) in weights.items():
        value = facts[name]
        if is_count:
            value = math.copysign(math.log1p(abs(value)), value)
        total += (value - mean) / spread * weight
    return total


def equal_decisions(index, finding, match):
    """How many tests, loops and raises stand in both without a place that differs."""
    facts = finding.facts or match.region and facts_of(index, finding, match, finding.code != "DUPLICATE_BLOCK")
    return facts["conditions_kept"] if facts else 0


def strength_of(weight, decisions):
    """The order of the likely copies in the report: the equal decisions and the weight count alike."""
    return math.log1p(decisions) + (USUAL_WEIGHT if weight is None else weight)


def is_same_rule(finding, match):
    """Two whole functions without one place that differs, and they decide something: one rule kept twice, however short. The
    weights are for doubtful pairs. Equal bodies that only call, build or declare are mostly hooks, so they are weighed."""
    region = match.region
    if finding.code == "DUPLICATE_BLOCK" or region is None or region.holes or match.whole.holes \
            or min(region.own_share, region.other_share) < 1:
        return False
    return any(isinstance(node, CHOICES) for statement in Side(finding.pair.own, None).body if not is_log(statement)
               for node in ast.walk(statement))


def is_log(statement):
    call = getattr(statement, "value", None)
    return isinstance(statement, ast.Expr) and isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) \
        and call.func.attr in LOG


def weight_of(index, finding, match, is_whole):
    """How far the sum of the facts is above the limit, None when nothing is weighed. Below zero: a frame, a hook, a sample:
    what is alike is not work anybody would join. Two entry points and what is left in an old folder are never told."""
    own, other = finding.pair.own, finding.pair.other
    if WORTH is None:
        return None
    if "main" in (own.name, other.name) or OLD_PATTERN.search(own.file) or OLD_PATTERN.search(other.file) \
            or is_put_away(own.file) or is_put_away(other.file):
        return -math.inf
    if index.function_count < LEAST_FUNCTIONS or match.region is None:
        return None
    finding.facts = facts_of(index, finding, match, is_whole)
    return None if finding.facts is None else worth_of(finding.facts) - WORTH
