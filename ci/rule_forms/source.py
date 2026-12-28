"""A Python file as text plus syntax tree: edits at the positions of nodes keep comments and layout of everything else.

A finding is a line. After an edit the same finding may stand on another line: Text.apply() returns the new text and the
lines on which it may stand now (the line itself moved, and every line of the replaced places)."""
import ast
import builtins
import keyword
from collections import namedtuple

FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
SCOPES = FUNCTIONS + (ast.ClassDef, ast.Lambda)
COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
LOOPS = (ast.For, ast.AsyncFor, ast.While)
SUSPENDS = (ast.Await, ast.Yield, ast.YieldFrom)
BUILTINS = set(dir(builtins))

# is_place=False: the edit follows from the change (an import, a renamed use), the finding does not move there
Edit = namedtuple("Edit", "start end text is_place", defaults=(True,))


class NotApplicable(Exception):
    """The transformation has nothing to change here, or its meaning would not surely stay."""


def need(condition):
    if not condition:
        raise NotApplicable


def is_word(byte):
    return byte.isalnum() or byte == b"_"


class Text:
    """Source text with its tree. Offsets are bytes, as in ast."""

    def __init__(self, text):
        self.text = text
        self.data = text.encode("utf-8")
        self.tree = ast.parse(text)
        self.line_starts = [0]
        for index, byte in enumerate(self.data):
            if byte == 10:
                self.line_starts.append(index + 1)
        self.parents = {}
        for node in ast.walk(self.tree):
            for child in ast.iter_child_nodes(node):
                self.parents[child] = node

    # positions
    def offset(self, line, column):
        return self.line_starts[line - 1] + column

    def start(self, node):
        first = min([node] + list(getattr(node, "decorator_list", [])), key=lambda item: item.lineno)
        if first is not node:   # the @ stands before the decorator
            return self.data.rindex(b"@", 0, self.offset(first.lineno, first.col_offset))
        return self.offset(node.lineno, node.col_offset)

    def end(self, node):
        return self.offset(node.end_lineno, node.end_col_offset)

    def of(self, node):
        return self.data[self.start(node):self.end(node)].decode("utf-8")

    def between(self, start, end):
        return self.data[start:end].decode("utf-8")

    def line_of(self, offset):
        low, high = 0, len(self.line_starts)
        while high - low > 1:
            middle = (low + high) // 2
            if self.line_starts[middle] <= offset:
                low = middle
            else:
                high = middle
        return low + 1

    def line_start(self, node):
        """Offset of the line the statement begins on; the statement has to be the first thing there."""
        start = self.start(node)
        begin = self.line_starts[self.line_of(start) - 1]
        need(not self.between(begin, start).strip())
        return begin

    def line_end(self, node):
        """Offset after the line break of the last line of a statement."""
        end = self.data.find(b"\n", self.end(node))
        rest = self.between(self.end(node), end if end >= 0 else len(self.data)).strip()
        need(not rest or rest.startswith("#"))
        return len(self.data) if end < 0 else end + 1

    def indent(self, node):
        return self.between(self.line_start(node), self.start(node))

    # structure
    def ancestors(self, node):
        while node in self.parents:
            node = self.parents[node]
            yield node

    def function_of(self, node):
        return next((item for item in self.ancestors(node) if isinstance(item, FUNCTIONS)), None)

    def scope_of(self, node):
        """The function, class, lambda, comprehension or module whose names the node sees first."""
        return next((item for item in self.ancestors(node) if isinstance(item, SCOPES + COMPREHENSIONS + (ast.Module,))), None)

    def is_in_debug_text(self, node):
        """Inside f"{node=}": the text of the code is part of the result."""
        for item in [node] + list(self.ancestors(node)):
            if isinstance(item, ast.FormattedValue):
                after = self.data[self.end(item.value):].lstrip()
                if after[:1] == b"=" and after[1:2] != b"=":
                    return True
        return False

    def is_in_f_string(self, node):
        return any(isinstance(item, ast.JoinedStr) for item in self.ancestors(node))

    def outer_span(self, node, begin, end):
        """(start, end) of an expression with the parentheses around it, inside of [begin, end)."""
        first, last = self.start(node), self.end(node)
        while True:
            left, right = first - 1, last
            while left >= begin and self.data[left] in b" \t\n":
                left -= 1
            while right < end and self.data[right] in b" \t\n":
                right += 1
            if left < begin or right >= end or self.data[left:left + 1] != b"(" or self.data[right:right + 1] != b")":
                return first, last
            first, last = left, right + 1

    def class_of(self, node):
        """The class whose body holds the function of the node or the node itself."""
        for item in self.ancestors(node):
            if isinstance(item, ast.ClassDef):
                return item
            if isinstance(item, FUNCTIONS) and not isinstance(self.parents.get(item), ast.ClassDef):
                return None
        return None

    def top_level(self, node):
        """The statement of the module that holds the node."""
        while not isinstance(self.parents.get(node), ast.Module):
            node = self.parents[node]
        return node

    def block_of(self, statement):
        """(list of statements, index) that holds the statement."""
        parent = self.parents[statement]
        for name in ("body", "orelse", "finalbody"):
            block = getattr(parent, name, None)
            if isinstance(block, list) and statement in block:
                return block, block.index(statement)
        raise NotApplicable

    def statement_at(self, line):
        """The innermost statement whose own lines (a compound one: its header) hold the line."""
        found = None
        for node in ast.walk(self.tree):
            if not isinstance(node, (ast.stmt, ast.ExceptHandler, ast.match_case)):
                continue
            if isinstance(node, ast.match_case):
                continue
            first = min([node.lineno] + [item.lineno for item in getattr(node, "decorator_list", [])])
            last = node.end_lineno
            body = getattr(node, "body", None) or getattr(node, "cases", None)
            if isinstance(body, list) and body:
                head = body[0].pattern if isinstance(body[0], ast.match_case) else body[0]
                last = max(first, min([head.lineno] + [d.lineno for d in getattr(head, "decorator_list", [])]) - 1)
            if first <= line <= last and (found is None or first >= found.lineno):
                found = node
        return found

    def has_multiline_text(self, start, end):
        """A string over several lines inside the region: another indentation would change it."""
        for node in ast.walk(self.tree):
            if isinstance(node, (ast.Constant, ast.JoinedStr)) and node.lineno != node.end_lineno:
                if self.offset(node.lineno, node.col_offset) < end and self.end(node) > start:
                    if b"\n" in self.data[self.offset(node.lineno, node.col_offset):self.end(node)]:
                        return True
        return False

    def reindented(self, start, end, old, new):
        """The lines of a region with another indentation."""
        need(not self.has_multiline_text(start, end))
        lines = []
        for line in self.between(start, end).split("\n"):
            need(not line.strip() or line.startswith(old))
            lines.append(new + line[len(old):] if line.strip() else line)
        return "\n".join(lines)

    # edits
    def apply(self, edits, lines=()):
        """(new text, {lines of the new text where a finding of these lines may stand now})."""
        ordered = sorted(edits, key=lambda item: (item.start, item.end))
        for left, right in zip(ordered, ordered[1:]):
            need(left.end <= right.start)
        pieces, position, moved, places = [], 0, [], []
        length = 0
        for edit in ordered:
            before = self.data[edit.start - 1:edit.start]
            if is_word(before) and is_word(edit.text[:1].encode()) and not is_word(self.data[edit.start:edit.start + 1]):   # "in[a, b]"
                edit = edit._replace(text=" " + edit.text)
            kept = self.data[position:edit.start]
            pieces.append(kept)
            length += len(kept)
            new = edit.text.encode("utf-8")
            moved.append((edit, length, len(new)))
            if edit.is_place:
                places.append((length, length + len(new)))
            pieces.append(new)
            length += len(new)
            position = edit.end
        pieces.append(self.data[position:])
        data = b"".join(pieces)
        text = data.decode("utf-8")
        if text == self.text:
            raise NotApplicable
        new_lines = set()

        def number(offset):
            return data.count(b"\n", 0, offset) + 1

        for line in lines:
            begin = self.line_starts[line - 1]
            while begin < len(self.data) and self.data[begin] in b" \t":
                begin += 1
            shift, inside = 0, False
            for edit, new_start, new_length in moved:
                if edit.start <= begin < edit.end:
                    inside = True
                    if not edit.is_place:   # moved with another indentation: the same words, else the first line
                        wanted = self.text.split("\n")[line - 1].strip()
                        first = number(new_start)
                        same = [first + index for index, item in enumerate(edit.text.split("\n")) if item.strip() == wanted]
                        new_lines.update(same or [first])
                if edit.end <= begin:
                    shift = new_start + new_length - edit.end
            if not inside:
                new_lines.add(number(begin + shift))
        for begin, end in places:
            new_lines.update(range(number(begin), number(max(begin, end - 1)) + 1))
        return text, new_lines


# names
def is_load(node):
    return isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)


def bound_names(target):
    return {node.id for node in ast.walk(target) if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del))}


def own_nodes(function):
    """Nodes of a function without the bodies of nested functions, classes, lambdas and comprehensions."""
    stack = list(getattr(function, "body", [])) if not isinstance(function, ast.Lambda) else [function.body]
    while stack:
        node = stack.pop()
        yield node
        if isinstance(node, SCOPES):
            stack.extend(getattr(node, "decorator_list", []))
            continue
        if isinstance(node, COMPREHENSIONS):
            stack.append(node.generators[0].iter)
            continue
        stack.extend(ast.iter_child_nodes(node))


def parameters(function):
    given = function.args
    names = [item.arg for item in given.posonlyargs + given.args]
    if given.vararg:
        names.append(given.vararg.arg)
    names += [item.arg for item in given.kwonlyargs]
    if given.kwarg:
        names.append(given.kwarg.arg)
    return names


def stored_names(nodes):
    """Every name these nodes (of one scope) bind: targets, definitions, imports, handlers, patterns."""
    names = set()
    for node in nodes:
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            names.add(node.id)
        elif isinstance(node, FUNCTIONS + (ast.ClassDef,)):
            names.add(node.name)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names.update((item.asname or item.name.split(".")[0]) for item in node.names)
        elif isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and node.name:
            names.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            names.add(node.rest)
        elif isinstance(node, COMPREHENSIONS):   # a walrus in a comprehension binds in the function
            names.update(item.target.id for item in ast.walk(node) if isinstance(item, ast.NamedExpr))
    return names


def outer_names(function):
    """Names that a global or nonlocal statement of the function or of a function in it reaches."""
    return {name for node in ast.walk(function) if isinstance(node, (ast.Global, ast.Nonlocal)) for name in node.names}


def local_names(function):
    """Parameters and every name the function binds itself."""
    own = list(own_nodes(function))
    outside = {name for node in own if isinstance(node, (ast.Global, ast.Nonlocal)) for name in node.names}
    return (set(parameters(function)) | stored_names(own)) - outside


def _free_loads(node, hidden, found):
    """Collects (position, name) of the names a node takes from around it; hidden: names of the scopes inside."""
    if isinstance(node, ast.Name):
        if isinstance(node.ctx, ast.Load) and node.id not in hidden:
            found.append((node.lineno, node.col_offset, node.id))
    elif isinstance(node, COMPREHENSIONS):
        _free_loads(node.generators[0].iter, hidden, found)
        inner = hidden | {name for generator in node.generators for name in bound_names(generator.target)}
        for number, generator in enumerate(node.generators):
            for part in ([generator.iter] if number else []) + generator.ifs:
                _free_loads(part, inner, found)
        for part in [node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt]:
            _free_loads(part, inner, found)
    elif isinstance(node, FUNCTIONS + (ast.Lambda,)):
        given = node.args
        around = given.defaults + [item for item in given.kw_defaults if item] + getattr(node, "decorator_list", [])
        around += [item.annotation for item in given.posonlyargs + given.args + given.kwonlyargs + [given.vararg, given.kwarg] if item and item.annotation]
        around += [node.returns] if getattr(node, "returns", None) else []
        for part in around:
            _free_loads(part, hidden, found)
        for part in node.body if isinstance(node.body, list) else [node.body]:
            _free_loads(part, hidden | local_names(node), found)
    elif isinstance(node, ast.ClassDef):
        for part in node.decorator_list + node.bases + node.keywords:
            _free_loads(part, hidden, found)
        for part in node.body:
            _free_loads(part, hidden, found)
    else:
        for part in ast.iter_child_nodes(node):
            _free_loads(part, hidden, found)


def free_names(node):
    """Names an expression or a list of statements takes from around it, in the order of the text."""
    found = []
    for root in node if isinstance(node, list) else [node]:
        _free_loads(root, set(), found)
    return list(dict.fromkeys(name for _, _, name in sorted(found)))


def all_words(text):
    """Every identifier of a file: a new name must be none of them."""
    words = set()
    for node in ast.walk(text.tree):
        for field in ("id", "name", "arg", "attr", "asname", "module"):
            value = getattr(node, field, None)
            if isinstance(value, str):
                words.update(value.split("."))
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            words.update(node.names)
    return words


def fresh_name(text, *wanted):
    words = all_words(text) | BUILTINS | set(keyword.kwlist)
    for name in wanted:
        if name not in words:
            return name
    number = 2
    while "{}_{}".format(wanted[0], number) in words:
        number += 1
    return "{}_{}".format(wanted[0], number)


def needs_parentheses(node):
    return not isinstance(node, (ast.Name, ast.Attribute, ast.Call, ast.Subscript, ast.Constant, ast.List, ast.Dict, ast.Set,
                                 ast.ListComp, ast.DictComp, ast.SetComp, ast.JoinedStr, ast.GeneratorExp))


def parses(source):
    try:
        ast.parse(source)
    except SyntaxError:
        return False
    return True


def wrapped(text, node):
    """The text of an expression as it can stand behind "x = ": in parentheses when it lost its own."""
    source = text.of(node)
    return source if parses("x = " + source) else "(" + source + ")"


def grouped(text, node):
    """The text of an expression as it can stand inside another one: next to an operator, as one argument."""
    source = text.of(node)
    if needs_parentheses(node) or not parses("x = " + source) or isinstance(node, ast.Constant) and not parses("x = ({}).a".format(source)):
        return "(" + source + ")"
    return source


def item_of(text, node):
    """The text of an expression as one argument, one item, one side of "if ... else"."""
    source = text.of(node)
    if isinstance(node, ast.Tuple) and source.startswith("{"):
        source = source[1:-1]   # f"{a, b}" before Python 3.12: the place of the tuple is that of the braces
    loose = (ast.Tuple, ast.NamedExpr, ast.Lambda, ast.IfExp, ast.Yield, ast.YieldFrom)
    return "(" + source + ")" if isinstance(node, loose) or not parses("x = " + source) else source


def has_calls(node):
    return any(isinstance(item, (ast.Call, ast.NamedExpr) + SUSPENDS) for item in ast.walk(node))
