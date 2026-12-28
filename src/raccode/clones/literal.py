"""The strict measure of a copy (a module of clones/api.py): the same statements in a row, where only names
of variables and layout differ. Such copies are the surest ones, all others are told as likely ones (rule likely-copy)."""
import ast
import hashlib

from raccode.clones.report import CORE, are_deployed_apart, is_intended_copy, is_short_idiom
from raccode.clones.script_code import texts_of_script
from raccode.shapes import COMPOUND_STATEMENT_TYPES, collect_local_names

MINIMUM_FUNCTION_NODES = 15
MINIMUM_RUN_NODES = 35   # of three statements, or of one that holds others
RUN_STATEMENTS = 3
MINIMUM_LINES = 4   # two or three dense lines are an idiom, no logic to move out
SKIPPED_FIELDS = {"ctx", "type_comment", "kind"}


class Shapes:
    """Text and size of each statement of a function. A local name is "_" in the text; names: the local names in the order
    of their use, so that a swap of two variables is seen."""

    def __init__(self, function):
        self.local_names, self.names, self.by_statement = collect_local_names(function), [], {}
        for statement in CORE.body_without_docstring(function):
            self.shape_of(statement)

    def shape_of(self, node):
        if isinstance(node, list):
            shapes = [self.shape_of(item) for item in node]
            return "[{}]".format(",".join(text for text, _ in shapes)), sum(size for _, size in shapes)
        if not isinstance(node, ast.AST):
            return repr(node), 0
        if isinstance(node, (ast.Name, ast.arg)):
            name = node.id if isinstance(node, ast.Name) else node.arg
            if isinstance(node, ast.Name) and name not in self.local_names:
                return "N:" + name, 1
            self.names.append(name)
            return "_", 1
        shapes = [self.shape_of(value) for field, value in ast.iter_fields(node)
                  if field not in SKIPPED_FIELDS and value is not None]
        text, size = "{}({})".format(type(node).__name__, ",".join(text for text, _ in shapes)), 1 + sum(
            size for _, size in shapes)
        if isinstance(node, ast.stmt):
            self.by_statement[node] = (text, size)
        return text, size


def statement_lists(body):
    """The list and every list of statements inside it, not those of inner functions and classes."""
    pending = [body]
    while pending:
        statements = pending.pop()
        yield statements
        for statement in statements:
            if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            for part in ("body", "orelse", "finalbody"):
                if getattr(statement, part, None):
                    pending.append(getattr(statement, part))
            for part in (*getattr(statement, "handlers", ()), *getattr(statement, "cases", ())):
                pending.append(part.body)


def texts_of(file_path, line, name):
    """(mark of the text of the whole body, "" for a small one; mark of a run of statements -> [(first line, last line)])."""
    if not file_path.endswith(".py"):
        return texts_of_script(file_path, line, name)
    notes = CORE.notes_of_file(file_path)   # asked for many pairs of one function, long after its tree has gone
    found = notes.get(("literal", line, name))
    if found is None:
        found = notes["literal", line, name] = texts_in(CORE.parsed_repository_file(file_path), line, name)
    return found


def texts_in(tree, line, name):
    if tree is None:
        return "", {}
    known = tree.__dict__.setdefault("literal_texts", {})
    if (line, name) not in known:
        function = CORE.function_node_at(tree, line, name)
        known[line, name] = ("", {}) if function is None else made_texts(function)
    return known[line, name]


def short_mark(text):
    """Stands for a text that is only compared: the texts of all functions are several times the code."""
    return hashlib.blake2b(text.encode("utf-8", "surrogatepass"), digest_size=16).digest()


def made_texts(function):
    body = [item for item in CORE.body_without_docstring(function) if not isinstance(item, (ast.Import, ast.ImportFrom))]
    try:
        shapes = Shapes(function)
    except RecursionError:
        return "", {}
    runs = {}
    for statements in statement_lists(body):
        for start, statement in enumerate(statements):
            for length in (1, RUN_STATEMENTS) if isinstance(statement, COMPOUND_STATEMENT_TYPES) else (RUN_STATEMENTS,):
                run = statements[start:start + length]
                if len(run) == length and sum(shapes.by_statement[item][1] for item in run) >= MINIMUM_RUN_NODES \
                        and not all(map(is_input_guard, run)):
                    runs.setdefault(short_mark("|".join(shapes.by_statement[item][0] for item in run)), []).append(
                        (run[0].lineno, run[-1].end_lineno))
    whole = ""
    if sum(shapes.by_statement[item][1] for item in body) >= MINIMUM_FUNCTION_NODES:
        places = {}
        whole = short_mark("|".join(shapes.by_statement[item][0] for item in body) + "#" + ",".join(
            str(places.setdefault(name, len(places))) for name in shapes.names))
    return whole, runs


def is_written_out(node):
    """'text', 3, None, {"error": "a pattern is required"}: no name in it."""
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, ast.Dict):
        return all(key is None or is_written_out(key) for key in node.keys) and all(map(is_written_out, node.values))
    return isinstance(node, (ast.List, ast.Tuple, ast.Set)) and all(map(is_written_out, node.elts))


def is_input_guard(statement):
    """if not pattern: return {"error": "a pattern is required"}: a check of an argument with a written-out answer. The
    ones a handler starts with are no work to move into a function."""
    if not isinstance(statement, ast.If) or statement.orelse or len(statement.body) != 1 \
            or not isinstance(statement.body[0], (ast.Return, ast.Raise)):
        return False
    if any(isinstance(node, ast.Await) or isinstance(node, ast.Call) and (node.args or node.keywords)
           for node in ast.walk(statement.test)):
        return False
    answer = statement.body[0].value if isinstance(statement.body[0], ast.Return) else statement.body[0].exc
    return answer is None or is_written_out(answer) or isinstance(answer, ast.Call) and all(
        map(is_written_out, (*answer.args, *(keyword.value for keyword in answer.keywords))))


def equal_places(own, other):
    """[(lines, lines of the other function)] of every run of statements both have, from the top. A run that is there more
    than once: the first with the first, the second with the second; one side has more of them: the rest is left out."""
    own_runs, other_runs = texts_of(own.file, own.line, own.name)[1], texts_of(other.file, other.line, other.name)[1]
    return sorted(place for text in own_runs.keys() & other_runs.keys() for place in zip(own_runs[text], other_runs[text]))


def has_equal_run(own, other):
    """Can equal_places find anything?"""
    own_runs, other_runs = texts_of(own.file, own.line, own.name)[1], texts_of(other.file, other.line, other.name)[1]
    return not own_runs.keys().isdisjoint(other_runs)


def hull_of(places):
    return tuple((min(lines[side][0] for lines in places), max(lines[side][1] for lines in places)) for side in (0, 1))


def overlap(place, other_place):
    """Have two places (lines, lines of the other function) lines in common on both sides?"""
    return all(lines[0] <= others[1] and others[0] <= lines[1] for lines, others in zip(place, other_place))


def is_long_enough(place):
    """(lines, lines of the other function): are they more than an idiom on both sides?"""
    return min(last - first + 1 for first, last in place) >= MINIMUM_LINES


def equal_pieces(places):
    """[(lines, lines of the other function)] of the pieces long enough to be told, the longest first: runs that overlap on
    both sides are one piece."""
    pieces = []
    for place in places:
        piece = next((piece for piece in pieces if overlap(place, hull_of(piece))), None)
        if piece is None:
            pieces.append([place])
        else:
            piece.append(place)
    return sorted(filter(is_long_enough, map(hull_of, pieces)), key=lambda place: place[0][0] - place[0][1])


def is_sure_when_copied(entry):
    """Is the function long enough for equal_pieces to tell a copy of it?"""
    lines = [item for places in texts_of(entry.file, entry.line, entry.name)[1].values() for item in places]
    return bool(lines) and is_long_enough((hull_of([(item, item) for item in lines])[0],) * 2)


def is_same_text(own, other):
    """Are the bodies of two functions the same but for names of variables, and no idiom of a framework?"""
    return have_same_body(own, other) and not is_intended_copy(own.file, other.file) \
        and not are_deployed_apart(own.file, other.file) and not is_bound(own, other) \
        and (not own.file.endswith(".py") or not is_short_idiom(own, other))


def have_same_body(own, other):
    whole = texts_of(own.file, own.line, own.name)[0]
    return whole != "" and whole == texts_of(other.file, other.line, other.name)[0]


def is_bound(own, other):
    """The same body, but each stands where its framework or its module wants it (CORE.is_module_bound_copy)."""
    if not own.file.endswith(".py"):
        return False
    tree = CORE.parsed_repository_file(own.file)
    return CORE.is_module_bound_copy(
        own.file, CORE.function_node_at(tree, own.line, own.name), tree, other.file, other.name, other.line)


def equal_texts(own_texts, other_texts):
    """What two functions have word for word: the texts of runs of statements, and of the whole body."""
    (own_whole, own_runs), (other_whole, other_runs) = own_texts, other_texts
    return {*own_runs.keys() & other_runs.keys(), *([own_whole] if own_whole and own_whole == other_whole else [])}


def literal_pieces(own, other):
    """([(lines, lines of the other function)] of the same statements in a row, enough of them for a function of their own,
    the longest first; are they whole). Not whole: each piece is short, this is from the first to the last of them. The same
    for (other, own): the level of a pair does not hang on which of the two is asked about."""
    if is_intended_copy(own.file, other.file) or are_deployed_apart(own.file, other.file) \
            or have_same_body(own, other) and is_bound(own, other):
        return [], False
    places = equal_places(own, other)
    pieces = equal_pieces(places)
    span = [hull_of(places)] if places and is_long_enough(hull_of(places)) else []
    return [lines for lines in pieces or span
            if not own.file.endswith(".py") or not CORE.is_module_option_declaration(own.file, own.name, *lines[0])], bool(pieces)
