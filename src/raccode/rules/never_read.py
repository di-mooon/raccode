"""A local collection that is filled and a local counter that is counted, and nobody reads them.

    for one in filled_never_read(tree): ...     # Idle(name, line, function, kind, writes)
    is_read_by_a_comment(one, source.splitlines())     # the line that reads it is commented out

A linter stops at the first append: `calls.append(x)` and `count += 1` are a read of the name for it."""
import bisect
import re
import textwrap
import warnings
from collections import namedtuple

from raccode.flow.api import FUNCTIONS as FUNCTION_KINDS, last_name as end_of_name
from raccode.syntax import ast

Idle = namedtuple("Idle", "name line function kind writes works")      # works: a line that fills it also calls something
FILLING = {"append", "appendleft", "add", "extend", "extendleft", "insert", "update", "setdefault", "clear", "remove", "discard", "sort", "reverse"}
CALLS_WITHOUT_EFFECT = {"str", "int", "float", "bool", "len", "list", "dict", "set", "tuple", "format", "join", "strip", "lower", "upper", "split", "get", "keys", "values", "items", "copy"}
MAKERS = {"list", "dict", "set", "defaultdict", "OrderedDict", "Counter", "deque"}
OUTER_COPIES = MAKERS | {"sorted", "fromkeys"}      # a new outer level, the elements are those of the argument
MADE_WHOLE = {"sum", "abs", "round", "isoformat", "strftime", "any", "all", "count", "str", "int", "float", "bool", "len", "format", "join", "strip", "lower", "upper", "split", "deepcopy", "loads", "range"}
HOLDS = re.compile(r"(?i)_*keep_?alives?$")      # the list is there so that the objects in it are not freed
HOLDS_BY_COMMENT = re.compile(r"(?i)\bweak(?:ly|[- ]?ref)|\bgarbage[- ]?collect|\bstrong ref|\bkeep\w*(?: (?:the|a|an|its|it|them|this|these|those|all|every|each|objects?|sockets?|tasks?|callbacks?|buffers?|references?|refs?))* alive\b"
                              r"|\bkeep\w*\b.*\breferences?\b.*\b(?:gc|alive|(?:garbage|not|never|be|being|get|gets) (?:collected|freed|destroyed))\b")
CLOCKS = {"perf_counter", "perf_counter_ns", "process_time", "process_time_ns", "monotonic", "monotonic_ns", "default_timer", "time", "time_ns"}
MISSING = {"KeyError", "ValueError", "LookupError"}      # what remove() of an element that is not there gives
ANY_ERROR = {"Exception", "BaseException"}
ANY = object()      # a key that is not written as a constant
LONG_COMMENT = 300      # a line of a drawing or of data, no code
# A line that fills a collection or counts: rows.append(x), rows[key] = x, count += 1, del rows[key]
WRITES = re.compile(r"\.\s*(?:{})\s*\(|\]\s*=(?!=)|\]\s*:[^\n]*=|[\w\])]\s*(?:[-+/%&|^@*]|//|\*\*|<<|>>)=|\bdel\b".format("|".join(sorted(FILLING))))


def may_fill(source):
    """By the text alone: a file without such a line has nothing to tell, and its tree need not be read."""
    return WRITES.search(source) is not None


def _kind(value):
    if isinstance(value, (ast.List, ast.Dict, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp)):
        return "collection"
    if isinstance(value, ast.Call) and isinstance(value.func, (ast.Name, ast.Attribute)) and end_of_name(value) in MAKERS and (
            isinstance(value.func, ast.Name) or getattr(value.func.value, "id", "") == "collections"):
        return "collection"
    if isinstance(value, ast.Constant) and isinstance(value.value, (int, float, str)) and not isinstance(value.value, bool):
        return "counter"
    return ""


def filled_never_read(tree, lines=None):
    """lines: only of the functions that have one of these lines."""
    found, sorted_lines = [], sorted(lines) if lines is not None else ()
    for function in ast.walk(tree):
        if isinstance(function, FUNCTION_KINDS) and (lines is None or bisect.bisect_left(sorted_lines, function.lineno) < bisect.bisect_right(sorted_lines, function.end_lineno)):
            found += _of_function(function)
    return found


def _of_function(function):
    made, writes, read, parent, works, inside, put, lists = {}, {}, set(), {}, set(), {}, {}, set()
    nodes = list(ast.walk(function))
    if not any(isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None and _kind(node.value) for node in nodes):
        return []
    for node in nodes:
        for child in ast.iter_child_nodes(node):
            parent[id(child)] = node
    outside = {name for node in nodes if isinstance(node, (ast.Global, ast.Nonlocal)) for name in node.names}
    outside |= {one.arg for one in nodes if isinstance(one, ast.arg)}
    if any(isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("locals", "vars", "exec", "eval") for node in nodes):
        return []
    for node in nodes:
        if not isinstance(node, ast.Name) or node.id in outside:
            continue
        above = parent[id(node)]
        if isinstance(above, (ast.Assign, ast.AnnAssign)) and isinstance(node.ctx, ast.Store) and _scope(node, parent) is function:
            kind = _kind(above.value) if above.value is not None and (isinstance(above, ast.AnnAssign) or len(above.targets) == 1) else ""
            if kind and made.get(node.id, (kind,))[0] == kind:
                made.setdefault(node.id, (kind, node.lineno))
                if isinstance(above.value, (ast.List, ast.Set)) or isinstance(above.value, ast.Call) and end_of_name(above.value) in ("list", "set", "deque"):
                    lists.add(node.id)
                put.setdefault(node.id, []).extend(((key,), value) for key, value in _elements(above.value))
            else:
                read.add(node.id)
        elif isinstance(above, ast.AugAssign) and above.target is node or _is_filling(node, above, parent) and not _is_asked(above, parent):
            writes.setdefault(node.id, []).append(node.lineno)
            changed, given = _written(node, parent)
            put.setdefault(node.id, []).extend(given)
            if changed:
                inside.setdefault(node.id, []).append(changed)
            if _calls(node, parent):
                works.add(node.id)
        else:
            read.add(node.id)
    read |= {name for name, places in inside.items() if name in made and name not in read and any(_is_held(path, value, place, nodes, parent) for place in places for path, value in put[name])}
    return [Idle(name, line, function, kind, writes[name], name in works) for name, (kind, line) in made.items() if name in writes and name not in read and not (name in lists and HOLDS.match(name))]


def _written(node, parent):
    """(way, [(way, value)]): the element a line changes and what it puts where; a way is the keys from the collection on.
    rows[1]["price"] = x: ((1,), [((1, "price"), x)])    rows.append(x): ((), [((ANY,), x)])"""
    way, above = [], parent[id(node)]
    while isinstance(above, ast.Subscript) and above.value is node:
        way.append(above.slice.value if isinstance(above.slice, ast.Constant) else ANY)
        node, above = above, parent[id(above)]
    way = tuple(way)
    if isinstance(above, ast.Attribute):
        call = parent[id(above)]
        if above.attr in ("update", "extend", "extendleft"):
            values = [element for one in call.args for element in _elements(one)] + [(one.arg or ANY, one.value) for one in call.keywords]
        else:
            place = {"append": 0, "appendleft": 0, "add": 0, "insert": 1, "setdefault": 1}.get(above.attr)
            values = [] if place is None else [(ANY, value) for value in call.args[place:place + 1]]
        return way, [(way + (key,), value) for key, value in values]
    if isinstance(above, ast.AugAssign):      # rows += others; a counter in the collection is no object
        return way[:-1], [(way + (key,), value) for key, value in _elements(above.value)] if isinstance(above.op, (ast.Add, ast.BitOr)) else []
    if isinstance(above, (ast.Assign, ast.AnnAssign)) and above.value is not None:
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice):
            return way[:-1], [(way[:-1] + (key,), value) for key, value in _elements(above.value)]
        return way[:-1], [(way, above.value if isinstance(above, ast.AnnAssign) or len(above.targets) == 1 else above)]      # a = b[1] = {}: a holds it too
    return way[:-1], []


def _elements(value):
    """[(key, value)] a new collection is made of; one that is not made here holds elements of others."""
    if isinstance(value, (ast.List, ast.Set, ast.Tuple)):
        return [(ANY, item) for item in value.elts]
    if isinstance(value, ast.Dict):
        return [(key.value if isinstance(key, ast.Constant) else ANY, item) for key, item in zip(value.keys, value.values)]
    if isinstance(value, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
        return [(ANY, value.elt)]
    if isinstance(value, ast.DictComp):
        return [(ANY, value.value)]
    if isinstance(value, ast.BinOp):
        parts = []
        while isinstance(value, ast.BinOp):      # a long sum is nested as deep as it is long
            parts.append(value.right)
            value = value.left
        return [element for part in [value, *parts] if not isinstance(part, ast.BinOp) for element in _elements(part)]
    if isinstance(value, ast.Call) and end_of_name(value) == "fromkeys":
        return [(ANY, one) for one in value.args[1:2]]
    if isinstance(value, ast.Call) and end_of_name(value) in OUTER_COPIES:
        if end_of_name(value) == "defaultdict":      # it makes the elements itself, but for lambda: common
            return [(ANY, one.body) for one in value.args[:1] if isinstance(one, ast.Lambda)] + [element for one in value.args[1:] for element in _elements(one)]
        return [element for one in value.args for element in _elements(one)] + [(one.arg or ANY, one.value) for one in value.keywords]
    return [] if _is_without_parts(value) else [(ANY, value)]


def _is_without_parts(value):
    """A value that nothing can be put into, or that a call has just made with all its parts."""
    return isinstance(value, (ast.Constant, ast.JoinedStr, ast.Compare, ast.UnaryOp, ast.Lambda)) or isinstance(value, ast.Call) and end_of_name(value) in MADE_WHOLE


def _is_held(path, value, place, nodes, parent):
    """by_id["a"]["price"] = 1 with by_id = {row.id: row for row in rows}: the object changed there was put in here, and somebody else holds it."""
    return len(path) <= len(place) and _may_meet(path, place) and not _is_new(value, place[len(path):], nodes, parent)


def _may_meet(path, place):
    return all(here is ANY or there is ANY or here == there for here, there in zip(path, place))


def _is_new(value, way, nodes, parent, seen=frozenset()):
    """The object at the end of the way was made on this line."""
    if _is_without_parts(value):
        return True
    if isinstance(value, ast.IfExp):
        return _is_new(value.body, way, nodes, parent, seen) and _is_new(value.orelse, way, nodes, parent, seen)
    if isinstance(value, ast.Name):      # entry = {}; entry["n"] = 1; by_id[key] = entry, and nothing else asks for entry
        return value.id not in seen and _is_own_name(value.id, way, nodes, parent, seen | {value.id})
    if isinstance(value, ast.Subscript) and isinstance(value.slice, ast.Slice):      # rows[:]: a new list with the old elements
        return not way
    if isinstance(value, ast.Call) and end_of_name(value) not in OUTER_COPIES:
        return not way and (end_of_name(value) == "copy" or end_of_name(value)[:1].isupper())      # Order(): new itself, its parts may be given
    if not isinstance(value, (ast.List, ast.Dict, ast.Set, ast.Tuple, ast.ListComp, ast.DictComp, ast.SetComp, ast.BinOp, ast.Call)):
        return False
    return not way or all(_is_new(item, way[1:], nodes, parent, seen) for key, item in _elements(value) if _may_meet((key,), way))


def _is_own_name(name, way, nodes, parent, seen):
    """The name gets only new objects, and one line hands it over; the other lines fill it."""
    handed, put = 0, []
    if any(isinstance(node, (ast.Global, ast.Nonlocal)) and name in node.names or isinstance(node, ast.arg) and node.arg == name for node in nodes):
        return False
    for node in nodes:
        if not isinstance(node, ast.Name) or node.id != name:
            continue
        above = parent[id(node)]
        if isinstance(node.ctx, ast.Store) and not isinstance(above, ast.AugAssign):
            if not isinstance(above, (ast.Assign, ast.AnnAssign)) or isinstance(above, ast.Assign) and len(above.targets) != 1:
                return False
            put += [((), above.value)] if above.value is not None else []
        elif isinstance(above, ast.AugAssign) and above.target is node or _is_filling(node, above, parent):
            put += _written(node, parent)[1]
        else:
            handed += 1
    return handed == 1 and bool(put) and not any(_is_held(path, value, way, nodes, parent) if path else not _is_new(value, way, nodes, parent, seen) for path, value in put)


def _calls(node, parent):
    """rows.append(save(row)): the line does more than to fill the list."""
    statement = node
    while not isinstance(statement, ast.stmt):
        statement = parent[id(statement)]
    own = next((one for one in ast.walk(statement) if isinstance(one, ast.Call) and any(part is node for part in ast.walk(one.func))), None)
    return any(isinstance(one, (ast.Call, ast.Await)) and one is not own and end_of_name(one) not in CALLS_WITHOUT_EFFECT for one in ast.walk(statement))


def _is_asked(above, parent):
    """left.remove(name) in a try whose other ways are the answer to "was it there?"; rows.sort() between two looks at the clock."""
    if not isinstance(above, ast.Attribute) or above.attr not in ("remove", "sort"):
        return False
    statement = parent[id(parent[id(above)])]      # the call stands alone: _is_filling
    around = parent[id(statement)]
    block = next((part for _, part in ast.iter_fields(around) if isinstance(part, list) and any(one is statement for one in part)), [])
    place = next((number for number, one in enumerate(block) if one is statement), 0)
    if above.attr == "sort":
        return 0 < place < len(block) - 1 and all(any(isinstance(one, ast.Call) and end_of_name(one) in CLOCKS for one in ast.walk(beside)) for beside in (block[place - 1], block[place + 1]))
    if not isinstance(around, ast.Try) or block is not around.body:
        return False
    errors = MISSING | ANY_ERROR if len(block) == 1 else MISSING      # beside other calls a wide except is about them
    caught = [handler for handler in around.handlers if handler.type is None and len(block) == 1 or handler.type is not None and any(
        isinstance(one, ast.Name) and one.id in errors for one in ast.walk(handler.type))]
    return bool(caught) and (bool(around.orelse) or place < len(block) - 1 or not all(isinstance(one, ast.Pass) for handler in caught for one in handler.body))


def is_held_by_a_comment(one, lines):
    """# signals hold receivers weakly, so keep a reference to each: over the line that makes or fills the collection, or at its end."""
    if one.kind != "collection":
        return False
    for number in {one.line, *one.writes}:
        if number > len(lines):
            continue
        texts, above = [lines[number - 1].partition("#")[2]], number - 2
        while above >= 0 and lines[above].lstrip().startswith("#"):
            texts.insert(0, lines[above].strip("# \t"))
            above -= 1
        if HOLDS_BY_COMMENT.search(" ".join(texts)):
            return True
    return False


def is_read_by_a_comment(one, lines):
    """# print(rows): the line that reads it is commented out for now, so the author knows. Words about it are no code: # rows (all), # TODO: rows."""
    word = re.compile(r"\b{}\b".format(re.escape(one.name)))
    end = one.function.end_lineno
    while end < len(lines) and re.match(r"\s*$|\s{%d,}#" % (one.function.col_offset + 1), lines[end]):   # comments after the last statement
        end += 1
    in_text = {line for node in ast.walk(one.function) if isinstance(node, (ast.Constant, ast.JoinedStr)) and node.end_lineno > node.lineno for line in range(node.lineno, node.end_lineno + 1)}
    texts, block = [], []
    for line in ["" if number in in_text else lines[number - 1] for number in range(one.function.lineno, end + 1)] + [""]:
        if line.lstrip().startswith("#"):
            block.append(line.lstrip()[1:])
        else:      # the lines of a comment may be one call: # print(  #     rows)
            texts, block = texts + ["\n".join(block)], []
        texts.append(line.partition("#")[2].strip("# \t"))
    return any(word.search(text) and _is_reading_code(textwrap.dedent(text).strip(), one.name) for text in texts)


def _is_reading_code(text, name):
    if len(text) > LONG_COMMENT or re.search(r"\w \(", re.sub(r"\b(?:if|elif|while|in|not|and|or|return|assert|yield|await|for) \(", "(", text)):      # rows (all of them)
        return False
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(re.sub(r"^elif\b", "if", text) + (" pass" if text.endswith(":") else ""))
    except (SyntaxError, ValueError, MemoryError, RecursionError):
        return False
    parent = {id(child): node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    for statement in tree.body:
        if isinstance(statement, ast.AnnAssign) or isinstance(statement, ast.Expr) and not isinstance(statement.value, (ast.Call, ast.Await, ast.Yield)):
            continue      # a word, a list of words, TODO: rows
        if isinstance(statement, ast.Assign) and any(isinstance(node, ast.Name) and node.id == name for target in statement.targets for node in ast.walk(target)):
            continue      # count = count + 1
        if isinstance(statement, ast.AugAssign) and any(isinstance(node, ast.Name) and node.id == name for node in ast.walk(statement.target)):
            continue      # count += step(count)
        if isinstance(statement, ast.Expr) and any(isinstance(node, ast.Name) and node.id == name and _is_filling(node, parent[id(node)], parent) for node in ast.walk(statement)):
            continue      # rows.append(len(rows))
        if any(isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Load) and not (isinstance(parent[id(node)], ast.Call) and parent[id(node)].func is node)
               and not _is_filling(node, parent[id(node)], parent) for node in ast.walk(statement)):
            return True
    return False


def _scope(node, parent):
    while not isinstance(node, FUNCTION_KINDS + (ast.Lambda, ast.ClassDef)):
        node = parent.get(id(node))
        if node is None:
            return None
    return node


def _is_filling(node, above, parent):
    """names.append(x), names[key] = x, names[key] += 1, names[key].append(x): the result of the whole goes nowhere."""
    while isinstance(above, (ast.Attribute, ast.Subscript)) and above.value is node:
        node, above = above, parent[id(above)]
        if isinstance(node, ast.Subscript) and isinstance(node.ctx, (ast.Store, ast.Del)):
            return isinstance(above, (ast.Assign, ast.AugAssign, ast.AnnAssign, ast.Delete))
        if isinstance(node, ast.Attribute):
            return isinstance(above, ast.Call) and above.func is node and node.attr in FILLING and isinstance(parent[id(above)], ast.Expr)
    return False
