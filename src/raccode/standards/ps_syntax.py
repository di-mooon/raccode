"""Reader of PowerShell syntax: the tree of a script, so that the rules ask what a command, a parameter or a string is
and do not search the text.

    from raccode.standards.ps_syntax import read_script
    script = read_script(text)
    script.commands            # every command call, those inside $( ), script blocks and strings included
    script.functions           # functions, filters, methods of classes, configurations
    script.parameters          # the param block of the script itself

It reads the two modes of the language: expressions ($x.Length -gt 3) and command arguments (Copy-Item $x -Force).
Nothing is run or expanded. Text it cannot read is skipped by one character and counted in script.problems: a rule still
gets the rest of the file. Kinds of nodes and their fields are listed at Node.
"""
import bisect
import functools
import re

SCRIPTS_KEPT = 256
MAX_NESTING = 120   # deeper than any script a person writes: a guard against the recursion limit
SINGLE_QUOTES = "'\u2018\u2019\u201a\u201b"
DOUBLE_QUOTES = "\"\u201c\u201d\u201e"
DASHES = "-\u2013\u2014\u2015"
SPACES = re.compile(r"(?:[ \t\f\v\xa0\ufeff]+|`\n|<#(?:.*?#>|.*\Z)|#[^\n]*)+", re.S)
SPACES_AND_LINES = re.compile(r"(?:[ \t\f\v\xa0\ufeff\n]+|`\n|<#(?:.*?#>|.*\Z)|#[^\n]*)+", re.S)
SEPARATORS = re.compile(r"(?:[ \t\f\v\xa0\ufeff\n;]+|`\n|<#(?:.*?#>|.*\Z)|#[^\n]*)+", re.S)
VARIABLE = re.compile(r"\$(?:\{((?:[^}`]|`.)+)\}|((?:\w+:(?!:)(?=[\w?]))?[\w?]+|[$^]))")
VARIABLE_IN_STRING = re.compile(r"\$(?:\{((?:[^}`]|`.)+)\}|((?:\w+:(?!:)(?=\w))?\w+|[$^?]))")
SPLAT = re.compile(r"@((?:\w+:)?\w+)")
NUMBER = re.compile(r"(?:0[xX][0-9a-fA-F]+|(?:\d+(?:\.(?!\.)\d*)?|\.\d+)(?:[eE][+-]?\d+)?)(?:[uU]?[lLsSyYdDnN]|[uU])?(?:[kKmMgGtTpP][bB])?(?![\w])")
OPERATOR_WORD = re.compile("[" + DASHES + r"]((?:[ic]?(?:eq|ne|gt|ge|lt|le|like|notlike|match|notmatch|contains|notcontains|in|notin|replace|split))"
                           r"|and|or|xor|band|bor|bxor|shl|shr|f|join|is|isnot|as)(?![\w-])", re.I)
UNARY_WORD = re.compile("[" + DASHES + r"](not|bnot|join|[ic]?split)(?![\w-])", re.I)
SIGN_OPERATOR = re.compile(r"\.\.|\?\?(?!=)|\+(?!=|\+)|[-\u2013\u2014](?!=|[-\u2013\u2014])|\*(?!=)|/(?!=)|%(?!=)")
ASSIGNMENT = re.compile(r"\?\?=|[-+*/%]?=")
PARAMETER = re.compile("[" + DASHES + r"]([A-Za-z_?][^\s{}();,|&.\[:'\"$`]*)(:?)")
NATIVE_OPTION = re.compile("[" + DASHES + "]{2}[A-Za-z]")
REDIRECTION = re.compile(r"([1-6*]?)(>>?)(&[12])?|<")
BARE_TEXT = re.compile(r"[^\s'\"\u2018\u2019\u201a\u201b\u201c\u201d\u201e$`(){};,|&<>]+")
WORD = re.compile(r"[A-Za-z_][\w-]*")
FUNCTION_NAME = re.compile(r"[^\s(){};,|&'\"$]+")
STRING_TEXT = re.compile("[^`$" + DOUBLE_QUOTES + "]+")
HERE_TEXT = re.compile(r"[^`$\n]+")
SINGLE_STRING = re.compile("[" + SINGLE_QUOTES + "]((?:[^" + SINGLE_QUOTES + "]|[" + SINGLE_QUOTES + "]{2})*)[" + SINGLE_QUOTES + "]")
HERE_START = re.compile("@([" + SINGLE_QUOTES + DOUBLE_QUOTES + r"])[ \t]*\n")
LABEL = re.compile(r":\w+")
MEMBER_NAME = re.compile(r"\w+")
TYPE_NAME = re.compile(r"\[\s*([\w.+`]+)")
BLOCK_NAMES = {"begin", "process", "end", "dynamicparam", "clean"}
FUNCTION_WORDS = {"function", "filter", "workflow", "configuration"}
FLOW_WORDS = {"return", "throw", "exit", "break", "continue"}
STATEMENT_WORDS = FUNCTION_WORDS | FLOW_WORDS | {"if", "foreach", "for", "while", "do", "switch", "try", "trap", "param", "class", "enum", "using"}


class Node:
    """A place of the tree. kind and its own fields (None when not named here):

    script      body, parameters
    function    name, word (function, filter, workflow, configuration, method), parameters, body
    parameter   name, types, attributes, value (the default)
    attribute   name, items (positional values), named {name: value or None}
    block       items (statements)
    if          items [(condition, block)], other (the else block)
    loop        word (foreach, for, while, do, until), name (the loop variable), value (what it goes over, the condition), body
    switch      value, items [(condition or None for default, block)], word (its options)
    try         body, items [(types, block)], other (the finally block)
    assign      target, word (=, +=, ...), value (a statement)
    pipeline    items (commands and expressions); word: && or || before it
    command     name (lower case, None when it is a value), target (the node of the name), items (arguments in order: parameter
                names as "option" nodes, values, redirections), word (& or . before it)
    option      name (lower case, without the dash), value (after a colon)
    redirect    word (>, >>, 2>&1 ...), value
    flow        word (return, throw, exit, break, continue), value
    string      text, word (single, double, here-single, here-double, bare), items (variables and $( ) inside)
    variable    name (lower case, without the scope), word (the scope: env, script, global, using ... or "")
    scriptblock body, parameters
    paren       items (statements); word: ( , $( or @(
    hash        items [(key node, value statement)]
    member      value (the object), name (lower case or None), word (. or ::), items (call arguments, None for a property)
    index       value, items
    type        name (lower case)
    cast        name (lower case type), value
    binary      items (operands), names (operators in lower case, without the dash)
    unary       word, value
    array       items
    number      text
    """

    __slots__ = ("kind", "start", "end", "line", "last_line", "name", "word", "value", "items", "body", "other", "target", "parameters", "attributes",
                 "types", "named", "names", "text", "parent", "inner")

    def __init__(self, kind, start, **fields):
        self.kind = kind
        self.start = start
        self.end = start
        self.line = self.last_line = 0
        self.name = self.word = self.value = self.items = self.body = self.other = self.target = self.parameters = self.attributes = None
        self.types = self.named = self.names = self.text = self.parent = None
        self.inner = ()
        for name, value in fields.items():
            setattr(self, name, value)

    def __repr__(self):
        return f"<{self.kind} {self.name or self.word or self.text or ''} line {self.line}>"

    def walk(self):
        """The node and everything inside it, in the order of the text."""
        waiting = [self]
        while waiting:
            node = waiting.pop()
            yield node
            waiting.extend(reversed(node.inner))

    def parents(self):
        node = self.parent
        while node is not None:
            yield node
            node = node.parent


def nodes_in(value):
    if isinstance(value, Node):
        yield value
    elif isinstance(value, (list, tuple)):
        for part in value:
            yield from nodes_in(part)
    elif isinstance(value, dict):
        for part in value.values():
            yield from nodes_in(part)


class Script:
    """The tree of one file and the lists the rules ask for."""

    def __init__(self, text):
        self.text = text.replace("\r\n", "\n").replace("\r", "\n")
        self.lines = self.text.split("\n")
        self._line_starts = [0]
        for line in self.lines[:-1]:
            self._line_starts.append(self._line_starts[-1] + len(line) + 1)
        reader = Reader(self.text)
        self.root = reader.read()
        self.problems = reader.problems
        self.nodes = []
        self._connect()
        self.parameters = self.root.parameters or []
        self.commands = [node for node in self.nodes if node.kind == "command"]
        self.functions = [node for node in self.nodes if node.kind == "function"]

    def line_of(self, position):
        return bisect.bisect_right(self._line_starts, position)

    def _connect(self):
        waiting = [self.root]
        while waiting:
            node = waiting.pop()
            self.nodes.append(node)
            node.line = self.line_of(node.start)
            node.last_line = self.line_of(max(node.start, node.end - 1))
            inner = []
            for field in (node.parameters, node.attributes, node.target, node.value, node.items, node.named, node.body, node.other):
                if field is not None:
                    inner.extend(nodes_in(field))
            inner.sort(key=lambda part: part.start)
            node.inner = inner
            for part in inner:
                part.parent = node
            waiting.extend(reversed(inner))

    def source(self, node):
        return self.text[node.start:node.end]


@functools.lru_cache(maxsize=SCRIPTS_KEPT)
def read_script(text):
    return Script(text)


class Reader:
    def __init__(self, text):
        self.text = text
        self.size = len(text)
        self.position = 0
        self.problems = 0
        self.depth = 0

    # ----- places -----

    def peek(self, length=1):
        return self.text[self.position:self.position + length]

    def skip(self, pattern=SPACES):
        found = pattern.match(self.text, self.position)
        if found:
            self.position = found.end()

    def take(self, text):
        if self.text.startswith(text, self.position):
            self.position += len(text)
            return True
        return False

    def match(self, pattern):
        found = pattern.match(self.text, self.position)
        if found:
            self.position = found.end()
        return found

    def word_here(self):
        """The keyword or name at this place in lower case, "" when a longer name goes on (foreach-object, if.exe)."""
        found = WORD.match(self.text, self.position)
        if not found or self.text[found.end():found.end() + 1] in ("\\", ".", ":", "/"):
            return ""
        return found.group().lower()

    def close(self, node):
        node.end = min(self.position, self.size)   # a mark cut off by the end of the file is counted as whole
        return node

    def stray(self):
        """A character the reader does not understand here: go over it."""
        self.problems += 1
        self.position += 1

    # ----- statements -----

    def read(self):
        root = Node("script", 0)
        root.parameters, root.body = self.block_content(None)
        return self.close(root)

    def block_content(self, closing):
        """(parameters, block) up to the closing character (None: the end of the text), which is taken."""
        block = Node("block", self.position, items=[])
        parameters = None
        attributes = []
        self.depth += 1
        while True:
            self.skip(SEPARATORS)
            if self.position >= self.size:
                break
            if closing and self.peek() == closing:
                break
            word = self.word_here()
            if word == "param" and self.after_word(word) == "(":
                self.position += len(word)
                self.skip(SPACES_AND_LINES)
                parameters = (parameters or []) + self.parameter_list()
                if parameters and attributes:
                    parameters[0].named = {name: value for attribute in attributes for name, value in (attribute.named or {}).items()}
                continue
            if word in BLOCK_NAMES and self.after_word(word) == "{":
                self.position += len(word)
                self.skip(SPACES_AND_LINES)
                block.items.append(self.braces())
                continue
            before = self.position
            if self.peek() == "[" and parameters is None:
                attribute = self.block_attribute()
                if attribute:
                    attributes.append(attribute)
                    continue
            statement = self.statement()
            if statement is not None:
                block.items.append(statement)
            if self.position == before:
                self.stray()
        self.depth -= 1
        block.end = min(self.position, self.size)
        if closing:
            self.take(closing)
        return parameters, block

    def after_word(self, word):
        """The first character after the keyword, over spaces and lines."""
        found = SPACES_AND_LINES.match(self.text, self.position + len(word))
        at = found.end() if found else self.position + len(word)
        return self.text[at:at + 1]

    def block_attribute(self):
        """[CmdletBinding(...)] or [OutputType(...)] before a param block; None when it is an expression ([Net.X]::Y)."""
        start = self.position
        attribute = self.attribute()
        if isinstance(attribute, Node) and attribute.kind == "attribute":
            self.skip(SPACES_AND_LINES)
            if self.peek() in "[$" and self.peek() == "[" or self.word_here() == "param":
                return attribute
        self.position = start
        return None

    def braces(self):
        """A { block }; an empty block when there is no brace."""
        if not self.take("{"):
            self.problems += 1
            return Node("block", self.position, items=[])
        return self.block_content("}")[1]

    def next_braces(self):
        self.skip(SPACES_AND_LINES)
        return self.braces()

    def statement(self):
        if self.depth > MAX_NESTING:
            self.position = self.size
            self.problems += 1
            return None
        label = LABEL.match(self.text, self.position)
        if label:
            self.position = label.end()
            self.skip(SPACES_AND_LINES)
        word = self.word_here()
        if word in STATEMENT_WORDS and self.after_word(word) != "=":
            read = getattr(self, "read_" + ("function" if word in FUNCTION_WORDS else "flow" if word in FLOW_WORDS else word))
            return read(word)
        return self.pipeline_chain()

    def read_function(self, word):
        node = Node("function", self.position, word=word)
        self.position += len(word)
        self.skip(SPACES_AND_LINES)
        found = self.match(FUNCTION_NAME)
        if not found:   # a command with this name
            self.position = node.start
            return self.pipeline_chain()
        node.name = re.sub(r"^(?:global|script|local|private):", "", found.group(), flags=re.I)
        node.parameters = []
        self.skip(SPACES_AND_LINES)
        if self.peek() == "(":
            node.parameters = self.parameter_list()
            self.skip(SPACES_AND_LINES)
        if self.take("{"):
            inner, node.body = self.block_content("}")
            node.parameters += inner or []
        else:
            node.body = Node("block", self.position, items=[])
            self.problems += 1
        return self.close(node)

    def read_flow(self, word):
        node = Node("flow", self.position, word=word)
        self.position += len(word)
        self.skip()
        if word in ("break", "continue"):   # the name of a loop may follow, not a command
            self.match(WORD)
        elif self.position < self.size and self.peek() not in "\n;})|&":
            node.value = self.pipeline_chain()
        return self.close(node)

    def condition(self):
        """( pipeline ) of if, while, switch."""
        self.skip(SPACES_AND_LINES)
        if self.peek() != "(":
            self.problems += 1
            return None
        return self.parentheses("(")

    def read_if(self, word):
        node = Node("if", self.position, items=[])
        self.position += len(word)
        node.items.append((self.condition(), self.next_braces()))
        while True:
            before = self.position
            self.skip(SPACES_AND_LINES)
            following = self.word_here()
            if following == "elseif":
                self.position += len(following)
                node.items.append((self.condition(), self.next_braces()))
            elif following == "else":
                self.position += len(following)
                node.other = self.next_braces()
                break
            else:
                self.position = before
                break
        return self.close(node)

    def read_foreach(self, word):
        node = Node("loop", self.position, word="foreach")
        self.position += len(word)
        self.skip(SPACES_AND_LINES)
        while self.peek() in DASHES and self.match(PARAMETER):   # foreach -parallel -throttlelimit 5 of a workflow
            self.skip(SPACES_AND_LINES)
            self.match(NUMBER)
            self.skip(SPACES_AND_LINES)
        if not self.take("("):
            self.position = node.start
            return self.pipeline_chain(as_command=True)
        self.skip(SPACES_AND_LINES)
        while self.peek() == "[":
            self.attribute()
            self.skip(SPACES_AND_LINES)
        found = self.match(VARIABLE)
        node.name = plain_name(found)[0] if found else None
        self.skip(SPACES_AND_LINES)
        if self.word_here() == "in":
            self.position += 2
            self.skip(SPACES_AND_LINES)
            node.value = self.statement()
        self.skip(SPACES_AND_LINES)
        self.expect(")")
        node.body = self.next_braces()
        return self.close(node)

    def expect(self, text):
        """Goes to the closing character when something unread stands before it on the way."""
        while self.position < self.size and not self.take(text):
            if self.peek() in "{}":
                self.problems += 1
                return
            self.stray()

    def read_for(self, word):
        node = Node("loop", self.position, word="for", items=[])
        self.position += len(word)
        self.skip(SPACES_AND_LINES)
        if self.take("("):
            while self.position < self.size:
                self.skip(SEPARATORS)
                if self.take(")"):
                    break
                before = self.position
                part = self.statement()
                if part is not None:
                    node.items.append(part)
                if self.position == before:
                    self.stray()
        node.body = self.next_braces()
        return self.close(node)

    def read_while(self, word):
        node = Node("loop", self.position, word="while")
        self.position += len(word)
        node.value = self.condition()
        node.body = self.next_braces()
        return self.close(node)

    def read_do(self, word):
        node = Node("loop", self.position, word="do")
        self.position += len(word)
        node.body = self.next_braces()
        self.skip(SPACES_AND_LINES)
        following = self.word_here()
        if following in ("while", "until"):
            self.position += len(following)
            node.word = "do" if following == "while" else "until"
            node.value = self.condition()
        return self.close(node)

    def read_switch(self, word):
        node = Node("switch", self.position, items=[], word="")
        self.position += len(word)
        self.skip(SPACES_AND_LINES)
        while self.peek() in DASHES:
            found = self.match(PARAMETER)
            if not found:
                break
            node.word += " " + found.group(1).lower()
            self.skip(SPACES_AND_LINES)
            if "file".startswith(found.group(1).lower()):
                node.value = self.argument()
                self.skip(SPACES_AND_LINES)
        if self.peek() == "(":
            node.value = self.parentheses("(")
        self.skip(SPACES_AND_LINES)
        if not self.take("{"):
            self.problems += 1
            return self.close(node)
        self.depth += 1
        while self.position < self.size:
            self.skip(SEPARATORS)
            if self.take("}"):
                break
            before = self.position
            if self.word_here() == "default" and self.after_word("default") == "{":
                self.position += len("default")
                case = None
            else:
                case = self.scriptblock() if self.peek() == "{" else self.argument()
            self.skip(SPACES_AND_LINES)
            if self.peek() == "{":
                node.items.append((case, self.braces()))
            if self.position == before:
                self.stray()
        self.depth -= 1
        return self.close(node)

    def read_try(self, word):
        node = Node("try", self.position, items=[])
        self.position += len(word)
        node.body = self.next_braces()
        while True:
            before = self.position
            self.skip(SPACES_AND_LINES)
            following = self.word_here()
            if following == "catch":
                self.position += len(following)
                types = []
                self.skip(SPACES_AND_LINES)
                while self.peek() in "[,":
                    if not self.take(","):
                        types.append(self.type_name())
                    self.skip(SPACES_AND_LINES)
                node.items.append((types, self.braces()))
            elif following == "finally":
                self.position += len(following)
                node.other = self.next_braces()
            else:
                self.position = before
                break
        return self.close(node)

    def read_trap(self, word):
        node = Node("try", self.position, items=[], word="trap")
        self.position += len(word)
        self.skip(SPACES_AND_LINES)
        types = [self.type_name()] if self.peek() == "[" else []
        node.items.append((types, self.next_braces()))
        return self.close(node)

    def read_param(self, _word):
        return self.pipeline_chain(as_command=True)

    def read_using(self, _word):
        """using module X, using namespace Y: one line, no call."""
        node = Node("flow", self.position, word="using")
        end = self.text.find("\n", self.position)
        self.position = self.size if end < 0 else end
        return self.close(node)

    def read_enum(self, word):
        node = Node("block", self.position, items=[])
        self.position += len(word)
        end = self.text.find("}", self.position)
        self.position = self.size if end < 0 else end + 1
        return self.close(node)

    def read_class(self, _word):
        node = Node("block", self.position, items=[], word="class")
        opening = self.text.find("{", self.position)
        if opening < 0:
            self.stray()
            return self.close(node)
        self.position = opening + 1
        self.depth += 1
        while self.position < self.size:
            self.skip(SEPARATORS)
            if self.take("}"):
                break
            before = self.position
            member = self.class_member()
            if member is not None:
                node.items.append(member)
            if self.position == before:
                self.stray()
        self.depth -= 1
        return self.close(node)

    def class_member(self):
        start = self.position
        while True:
            self.skip(SPACES_AND_LINES)
            if self.peek() == "[":
                self.attribute()
            elif self.word_here() in ("static", "hidden"):
                self.position += len(self.word_here())
            else:
                break
        found = self.match(VARIABLE)
        if found:
            name, scope = plain_name(found)
            self.skip()
            if self.take("="):
                self.skip(SPACES_AND_LINES)
                node = Node("assign", start, target=Node("variable", start, name=name, word=scope), word="=", value=self.statement())
                return self.close(node)
            return None
        found = self.match(WORD)
        if not found:
            return None
        node = Node("function", start, word="method", name=found.group(), parameters=[])
        self.skip(SPACES_AND_LINES)
        if self.peek() == "(":
            node.parameters = self.parameter_list()
        self.skip(SPACES_AND_LINES)
        if self.take(":"):   # : base($x)
            self.skip(SPACES_AND_LINES)
            self.match(WORD)
            if self.peek() == "(":
                self.parentheses("(")
        node.body = self.next_braces()
        return self.close(node)

    # ----- parameters and attributes -----

    def parameter_list(self):
        """( [attributes] $name = default, ... ), taken with its parentheses."""
        parameters, attributes, types = [], [], []
        self.take("(")
        self.depth += 1
        start = None
        while self.position < self.size:
            self.skip(SPACES_AND_LINES)
            start = self.position if start is None else start
            if self.take(")"):
                break
            if self.take(","):
                attributes, types, start = [], [], None
                continue
            if self.peek() == "[":
                part = self.attribute()
                if isinstance(part, Node):
                    attributes.append(part)
                else:
                    types.append(part)
                continue
            found = self.match(VARIABLE)
            if not found:
                self.stray()
                continue
            node = Node("parameter", start, name=plain_name(found)[0], text=(found.group(1) or found.group(2)), types=types, attributes=attributes)
            self.skip(SPACES_AND_LINES)
            if self.take("="):
                self.skip(SPACES_AND_LINES)
                node.value = self.expression(no_comma=True)
            parameters.append(self.close(node))
        self.depth -= 1
        return parameters

    def attribute(self):
        """[Name(values, Name = value)] as a node, a type like [string] or [Net.Mail.MailAddress[]] as its name."""
        start = self.position
        found = TYPE_NAME.match(self.text, self.position)
        if not found:
            return self.type_name()
        self.position = found.end()
        self.skip(SPACES_AND_LINES)
        if self.peek() != "(":
            self.position = start
            return self.type_name()
        node = Node("attribute", start, name=found.group(1).lower(), items=[], named={})
        self.position += 1
        while self.position < self.size:
            self.skip(SPACES_AND_LINES)
            if self.take(")"):
                break
            if self.take(","):
                continue
            before = self.position
            named = re.compile(r"(\w+)\s*(=?)").match(self.text, self.position)
            if named and self.peek().isalpha():
                self.position = named.end()
                value = None
                if named.group(2):
                    self.skip(SPACES_AND_LINES)
                    value = self.expression(no_comma=True)
                node.named[named.group(1).lower()] = value
            else:
                value = self.expression(no_comma=True)
                if value is not None:
                    node.items.append(value)
            if self.position == before:
                self.stray()
        self.skip(SPACES_AND_LINES)
        self.expect("]")
        return self.close(node)

    def type_name(self):
        """The name inside [ ], with nested brackets, in lower case; the brackets are taken."""
        level, start = 0, self.position
        while self.position < self.size:
            character = self.peek()
            self.position += 1
            if character == "[":
                level += 1
            elif character == "]":
                level -= 1
                if level == 0:
                    break
            elif character == "\n":
                self.problems += 1
                break
        return re.sub(r"\s+", "", self.text[start + 1:self.position - 1]).lower()

    # ----- pipelines and commands -----

    def pipeline_chain(self, as_command=False):
        """A pipeline, an assignment, or pipelines joined by && and ||."""
        start = self.position
        first = self.pipeline(as_command)
        if first is None or first.kind == "assign":
            return first
        chain = None
        while True:
            before = self.position
            self.skip()
            operator = self.peek(2)
            if operator not in ("&&", "||"):
                self.position = before
                if self.peek() == "&" or self.text[self.position:self.position + 2].lstrip()[:1] == "&":   # & at the end: a background job
                    self.skip()
                    self.take("&")
                break
            self.position += 2
            self.skip(SPACES_AND_LINES)
            following = self.statement() if self.word_here() in FLOW_WORDS else self.pipeline()
            if following is None:
                break
            if following.kind != "pipeline":
                following = self.close(Node("pipeline", following.start, items=[following]))
            following.word = operator
            chain = chain or Node("block", start, items=[first], word="chain")
            chain.items.append(following)
        return self.close(chain) if chain else first

    def pipeline(self, as_command=False):
        node = Node("pipeline", self.position, items=[])
        first = None if as_command else self.expression_start()
        if first is not None:
            self.skip()
            operator = self.match(ASSIGNMENT)
            if operator:
                self.skip(SPACES_AND_LINES)
                return self.close(Node("assign", node.start, target=first, word=operator.group(), value=self.statement()))
            redirections = self.redirections()
            node.items.append(first)
            node.items.extend(redirections)
        else:
            command = self.command()
            if command is None:
                return None
            node.items.append(command)
        while True:
            before = self.position
            self.skip()
            if self.peek() == "\n":   # PowerShell 7: the next line may start with |
                self.skip(SPACES_AND_LINES)
                if self.peek() != "|" or self.peek(2) == "||":
                    self.position = before
                    break
            if self.peek() != "|" or self.peek(2) == "||":
                self.position = before
                break
            self.position += 1
            self.skip(SPACES_AND_LINES)
            part = self.expression_start() or self.command()
            if part is None:
                break
            node.items.append(part)
        return self.close(node)

    def redirections(self):
        found = []
        while True:
            self.skip()
            redirect = self.redirect()
            if redirect is None:
                return found
            found.append(redirect)

    def redirect(self):
        match = REDIRECTION.match(self.text, self.position)
        if not match:
            return None
        node = Node("redirect", self.position, word=match.group())
        self.position = match.end()
        if not match.group(3):
            self.skip()
            node.value = self.argument()
        return self.close(node)

    def expression_start(self):
        """The expression a statement starts with; None when a command starts here."""
        character = self.peek()
        if character == "" or character in "\n;)}|&":
            return None
        if character in "$@([{,!+" + SINGLE_QUOTES + DOUBLE_QUOTES:
            return self.expression()
        if character in DASHES and (UNARY_WORD.match(self.text, self.position) or self.text[self.position + 1:self.position + 2] in "-$(." or self.text[self.position + 1:self.position + 2].isdigit()):
            return self.expression()
        if (character.isdigit() or character == "." and self.text[self.position + 1:self.position + 2].isdigit()) and NUMBER.match(self.text, self.position):
            return self.expression()
        return None

    def command(self):
        node = Node("command", self.position, items=[], word="")
        character = self.peek()
        if character in "&." and character and (self.text[self.position + 1:self.position + 2] in " \t\n`$('\"{\u201c\u2018"):
            node.word = character
            self.position += 1
            self.skip(SPACES_AND_LINES)
        target = self.scriptblock() if self.peek() == "{" else self.argument(is_name=True)
        if target is None:
            return None
        node.target = target
        if target.kind == "string" and not target.items:
            node.name = target.text.lower()
        while True:
            self.skip()
            character = self.peek()
            if character == "" or character in "\n;|)}":
                break
            if character == "&":
                break
            if self.peek(3) == "--%":   # the rest of the line goes to the program as it is
                end = re.compile(r"[^\n|]*").match(self.text, self.position).end()
                node.items.append(Node("string", self.position, text=self.text[self.position + 3:end].strip(), word="bare", items=[], end=end))
                self.position = end
                continue
            before = self.position
            redirect = self.redirect()
            if redirect is not None:
                node.items.append(redirect)
                continue
            option = PARAMETER.match(self.text, self.position)
            if option and not NATIVE_OPTION.match(self.text, self.position):
                self.position = option.end()
                part = Node("option", before, name=option.group(1).lower(), text=option.group(1))
                if option.group(2):
                    self.skip()
                    part.value = self.argument()
                node.items.append(self.close(part))
                continue
            argument = self.argument()
            if argument is not None:
                node.items.append(argument)
            if self.position == before:
                self.stray()
        node.end = min(self.position, self.size)
        while node.end > node.start and self.text[node.end - 1] in " \t`\n":
            node.end -= 1
        return node

    def argument(self, is_name=False):
        """One argument of a command, a list a, b, c as an array."""
        first = self.one_argument(is_name)
        if first is None or is_name:
            return first
        items = [first]
        while True:
            before = self.position
            self.skip()
            if not self.take(","):
                self.position = before
                break
            self.skip(SPACES_AND_LINES)
            following = self.one_argument(False)
            if following is None:
                break
            items.append(following)
        if len(items) == 1:
            return first
        return self.close(Node("array", first.start, items=items))

    def one_argument(self, is_name):
        start = self.position
        character = self.peek()
        if character == "" or character in "\n;)}|&,<>":
            return None
        if character == "{":
            return self.scriptblock()
        if character == "@":
            if self.peek(2) in ("@(", "@{") or HERE_START.match(self.text, start):
                return self.postfix(self.primary())
            splat = self.match(SPLAT)
            if splat:
                return self.close(Node("variable", start, name=splat.group(1).split(":")[-1].lower(), word="splat"))
        if character == "(" or self.peek(2) == "$(":
            node = self.postfix(self.primary(), is_argument=True)
            return node if not self.goes_on() else self.bare(start)
        if character == "$" or character in SINGLE_QUOTES + DOUBLE_QUOTES:
            node = self.primary()
            if node is not None:
                if node.kind == "variable" or not is_name:
                    node = self.postfix(node, is_argument=True)
                if not self.goes_on():
                    return node
        elif character == "[" and not is_name:
            pass   # an argument [int] is text
        return self.bare(start)

    def goes_on(self):
        """The word is not finished: $env:TEMP\\name, "a"b."""
        return self.position < self.size and self.peek() not in " \t\n\f\v\xa0;(){}|&,<>`" or self.peek() == "`" and self.peek(2) != "`\n"

    def bare(self, start):
        """Unquoted text with variables, $( ) and quoted parts in it."""
        self.position = start
        node = Node("string", start, word="bare", items=[])
        parts = []
        while self.position < self.size:
            character = self.peek()
            if character == "`":
                if self.peek(2) == "`\n":
                    break
                parts.append(self.text[self.position + 1:self.position + 2])
                self.position += 2
                continue
            if character == "$":
                before = self.position
                inner = self.primary()
                if inner is None:
                    parts.append("$")
                    self.position = before + 1
                    continue
                node.items.append(inner)
                parts.append(self.text[before:self.position])
                continue
            if character in SINGLE_QUOTES + DOUBLE_QUOTES:
                inner = self.string()
                parts.append(inner.text)
                node.items.extend(inner.items)
                continue
            found = self.match(BARE_TEXT)
            if not found:
                break
            parts.append(found.group())
        if self.position == start:
            return None
        node.text = "".join(parts)
        return self.close(node)

    # ----- expressions -----

    def expression(self, no_comma=False):
        """Operands and operators as one flat list: the rules ask which values take part, not which is counted first."""
        start = self.position
        self.depth += 1
        operands, names = [], []
        first = self.array(no_comma)
        while first is not None:
            operands.append(first)
            before = self.position
            self.skip()
            word = OPERATOR_WORD.match(self.text, self.position)
            sign = None if word else SIGN_OPERATOR.match(self.text, self.position)
            if word:
                self.position = word.end()
                names.append(word.group(1).lower())
            elif sign:
                self.position = sign.end()
                names.append(sign.group())
            elif self.peek() == "?" and self.peek(2) not in ("??", "?.", "?["):   # a ? b : c
                self.position += 1
                names.append("?")
            elif self.peek() == ":" and "?" in names and self.peek(2) != "::":
                self.position += 1
                names.append(":")
            else:
                self.position = before
                break
            self.skip(SPACES_AND_LINES)
            first = self.array(no_comma)
        self.depth -= 1
        if not operands:
            return None
        if not names:
            return operands[0]
        return self.close(Node("binary", start, items=operands, names=names))

    def array(self, no_comma):
        start = self.position
        if self.peek() == "," and not no_comma:   # ,$x: an array of one
            self.position += 1
            self.skip(SPACES_AND_LINES)
            inner = self.unary()
            return self.close(Node("array", start, items=[inner] if inner is not None else []))
        first = self.unary()
        if first is None or no_comma:
            return first
        items = [first]
        while True:
            before = self.position
            self.skip()
            if not self.take(","):
                self.position = before
                break
            self.skip(SPACES_AND_LINES)
            following = self.unary()
            if following is None:
                break
            items.append(following)
        return first if len(items) == 1 else self.close(Node("array", start, items=items))

    def unary(self):
        start = self.position
        if self.depth > MAX_NESTING:
            return None
        found = self.match(UNARY_WORD)
        word = found.group(1).lower() if found else None
        if not word:
            for sign in ("++", "--", "!", "+", "-", "\u2013"):
                if self.peek() != "" and self.take(sign):
                    word = sign
                    break
        if word:
            self.skip(SPACES_AND_LINES)
            self.depth += 1
            value = self.array(no_comma=word not in ("join", "split", "isplit", "csplit"))
            self.depth -= 1
            return self.close(Node("unary", start, word=word, value=value))
        if self.peek() == "[":
            return self.type_or_cast()
        return self.postfix(self.primary())

    def type_or_cast(self):
        start = self.position
        name = self.attribute()
        if isinstance(name, Node):   # [ValidateSet('a')] $x = ...
            name = name.name
        if self.peek(2) == "::":
            return self.postfix(self.close(Node("type", start, name=name)))
        before = self.position
        self.skip()
        following = self.peek()
        if following and following in "$@([{-+!" + SINGLE_QUOTES + DOUBLE_QUOTES + "0123456789." and not OPERATOR_WORD.match(self.text, self.position):
            self.depth += 1
            value = self.unary()
            self.depth -= 1
            if value is not None:
                return self.close(Node("cast", start, name=name, value=value))
        self.position = before
        return self.postfix(self.close(Node("type", start, name=name)))

    def primary(self):
        start = self.position
        character = self.peek()
        if character == "":
            return None
        if character == "$":
            if self.peek(2) == "$(":
                return self.parentheses("$(")
            found = self.match(VARIABLE)
            if not found:
                return None
            name, scope = plain_name(found)
            return self.close(Node("variable", start, name=name, word=scope))
        if character in SINGLE_QUOTES + DOUBLE_QUOTES:
            return self.string()
        if character == "(":
            return self.parentheses("(")
        if character == "{":
            return self.scriptblock()
        if character == "@":
            if self.peek(2) == "@(":
                return self.parentheses("@(")
            if self.peek(2) == "@{":
                return self.hash()
            if HERE_START.match(self.text, start):
                return self.here_string()
            splat = self.match(SPLAT)
            return self.close(Node("variable", start, name=splat.group(1).split(":")[-1].lower(), word="splat")) if splat else None
        found = self.match(NUMBER)
        if found:
            return self.close(Node("number", start, text=found.group()))
        return None

    def postfix(self, node, is_argument=False):
        """.Name, ::Name, [index], (call), ++ after a value."""
        while node is not None and self.position < self.size:
            start = self.position
            if self.peek(2) in ("?.", "?["):
                self.position += 1
            if self.peek(2) == "::" or self.peek() == "." and self.peek(2) != "..":
                word = "::" if self.peek(2) == "::" else "."
                self.position += len(word)
                if not is_argument:
                    self.skip(SPACES_AND_LINES)
                member = Node("member", node.start, value=node, word=word)
                found = self.match(MEMBER_NAME)
                if found:
                    member.name = found.group().lower()
                elif self.peek() in SINGLE_QUOTES + DOUBLE_QUOTES + "$(" and self.peek():
                    target = self.primary()
                    member.target = target
                    member.name = target.text.lower() if target is not None and target.kind == "string" and not target.items else None
                else:
                    self.position = start
                    return node
                if self.peek() == "(":
                    member.items = self.call_arguments()
                elif self.peek() == "{" and member.name in ("where", "foreach"):
                    member.items = [self.scriptblock()]
                node = self.close(member)
            elif self.peek() == "[" and not (node.kind == "type" and self.peek(2) == "[]"):
                self.position += 1
                self.skip(SPACES_AND_LINES)
                index = self.expression()
                self.skip(SPACES_AND_LINES)
                if not self.take("]"):
                    if is_argument:   # a pattern in an unquoted path: $folder[0-9]*
                        self.position = start
                        return node
                    self.expect("]")
                node = self.close(Node("index", node.start, value=node, items=[index] if index is not None else []))
            elif self.peek(2) in ("++", "--") and not is_argument:
                word = self.peek(2)
                self.position += 2
                node = self.close(Node("unary", node.start, word=word, value=node))
            else:
                self.position = start
                break
        return node

    def call_arguments(self):
        items = []
        self.take("(")
        self.depth += 1
        while self.position < self.size:
            self.skip(SPACES_AND_LINES)
            if self.take(")"):
                break
            if self.take(","):
                continue
            before = self.position
            value = self.expression(no_comma=True)
            if value is not None:
                items.append(value)
            if self.position == before:
                if self.peek() in "{}":
                    self.problems += 1
                    break
                self.stray()
        self.depth -= 1
        return items

    def parentheses(self, opening):
        node = Node("paren", self.position, word=opening)
        self.position += len(opening)
        _, block = self.block_content(")")
        node.items = block.items
        return self.close(node)

    def scriptblock(self):
        node = Node("scriptblock", self.position)
        self.take("{")
        node.parameters, node.body = self.block_content("}")
        return self.close(node)

    def hash(self):
        node = Node("hash", self.position, items=[])
        self.position += 2
        self.depth += 1
        while self.position < self.size:
            self.skip(SEPARATORS)
            if self.take("}"):
                break
            before = self.position
            found = self.match(re.compile(r"[A-Za-z_][\w.-]*"))
            if found:
                key = self.close(Node("string", before, text=found.group(), word="bare", items=[]))
            else:
                key = self.unary()
            self.skip(SPACES_AND_LINES)
            if self.take("="):
                self.skip(SPACES_AND_LINES)
                node.items.append((key, self.statement()))
            if self.position == before:
                self.stray()
        self.depth -= 1
        return self.close(node)

    # ----- strings -----

    def string(self):
        start = self.position
        if self.peek() in SINGLE_QUOTES:
            found = self.match(SINGLE_STRING)
            if not found:
                self.problems += 1
                end = self.text.find("\n", start)
                self.position = self.size if end < 0 else end
                return self.close(Node("string", start, text=self.text[start + 1:self.position], word="single", items=[]))
            return self.close(Node("string", start, text=re.sub("([" + SINGLE_QUOTES + "])[" + SINGLE_QUOTES + "]", r"\1", found.group(1)), word="single", items=[]))
        self.position += 1
        node = Node("string", start, word="double", items=[])
        parts = []
        while self.position < self.size:
            character = self.peek()
            if character in DOUBLE_QUOTES:
                self.position += 1
                if self.peek() and self.peek() in DOUBLE_QUOTES:
                    parts.append('"')
                    self.position += 1
                    continue
                node.text = "".join(parts)
                return self.close(node)
            self.string_part(node, parts, STRING_TEXT)
        self.problems += 1
        node.text = "".join(parts)
        return self.close(node)

    def string_part(self, node, parts, plain):
        """Text, an escaped character, a variable or $( ) inside an expandable string."""
        before = self.position
        character = self.peek()
        if character == "`":
            escaped = self.text[before + 1:before + 2]
            parts.append({"n": "\n", "t": "\t", "r": "\r", "0": "\0"}.get(escaped, escaped))
            self.position += 2
            return
        if character == "$":
            if self.peek(2) == "$(":
                node.items.append(self.parentheses("$("))
                parts.append(self.text[before:self.position])
                return
            found = self.match(VARIABLE_IN_STRING)
            if found:
                name, scope = plain_name(found)
                node.items.append(self.close(Node("variable", before, name=name, word=scope)))
                parts.append(found.group())
                return
        found = self.match(plain)
        if found:
            parts.append(found.group())
        else:
            parts.append(character)
            self.position += 1

    def here_string(self):
        found = HERE_START.match(self.text, self.position)
        node = Node("string", self.position, items=[])
        is_single = found.group(1) in SINGLE_QUOTES
        node.word = "here-single" if is_single else "here-double"
        self.position = found.end()
        closing = re.compile("\n[" + (SINGLE_QUOTES if is_single else DOUBLE_QUOTES) + "]@")
        parts = []
        if is_single:
            end = closing.search(self.text, found.end() - 1)
            node.text = self.text[found.end():max(found.end(), end.start())] if end else self.text[found.end():]
            self.position = end.end() if end else self.size
            self.problems += 0 if end else 1
            return self.close(node)
        self.position -= 1   # the line end before the first line: the closing mark may follow at once
        while self.position < self.size:
            end = closing.match(self.text, self.position)
            if end:
                self.position = end.end()
                node.text = "".join(parts)[1:]
                return self.close(node)
            self.string_part(node, parts, HERE_TEXT)
        self.problems += 1
        node.text = "".join(parts)[1:]
        return self.close(node)


def plain_name(found):
    """(name in lower case, scope in lower case or "") of a matched variable."""
    whole = (found.group(1) or found.group(2)).lower()
    scope, colon, name = whole.partition(":")
    return (name, scope) if colon and name else (whole, "")
