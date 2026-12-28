"""YAML for the rules of files/api.py: the nodes PyYAML composes, with the line of every key and value.

    from raccode.files.yaml import read_yaml, YamlError
    documents = read_yaml(text)      # one Node for each document of the file

The values stay text: "on", "3.10" and "0755" are what the file says, not what YAML 1.1 makes of them. What is not YAML
(a Jinja or Go template, a tab in the indentation) and a key that is a collection raise YamlError with the line: a rule
never works on a guess.
"""
import re

import yaml

MAPPING = "mapping"
SEQUENCE = "sequence"
SCALAR = "scalar"
MERGE_KEY = "<<"
NULL_WORDS = frozenset(("", "~", "null", "Null", "NULL"))
TRUE_WORDS = frozenset(("true", "True", "TRUE", "yes", "Yes", "YES", "on", "On", "ON"))
FALSE_WORDS = frozenset(("false", "False", "FALSE", "no", "No", "NO", "off", "Off", "OFF"))
MAXIMUM_DEPTH = 60
# YAML 1.1 and so PyYAML end a line at these too, an editor and git do not
OTHER_LINE_ENDS = re.compile("[\x85\u2028\u2029]")
LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)   # the C reader is about ten times faster, not every wheel has it
TEMPLATE_REASON = "a template, it is YAML only after it is filled in"
TEMPLATE_MARK = re.compile(r"\{\{.*?\}\}|\{%.*?%\}", re.DOTALL)


class YamlError(Exception):
    """The text is not YAML this reader knows; .line is the line it stopped at."""

    def __init__(self, line, reason):
        super().__init__(f"line {line}: {reason}")
        self.line = line
        self.reason = reason


class Node:
    """One value of the document. kind: MAPPING (pairs), SEQUENCE (items) or SCALAR (text). style of a scalar: "" plain,
    "'" and '"' quoted, "|" and ">" block. text_lines of a block scalar: (line number, text) of its lines as written."""

    __slots__ = ("kind", "line", "own_pairs", "items", "text", "style", "tag", "text_lines")

    def __init__(self, kind, line, text="", style=""):
        self.kind = kind
        self.line = line
        self.own_pairs = []
        self.items = []
        self.text = text
        self.style = style
        self.tag = ""
        self.text_lines = []

    def __repr__(self):
        content = {MAPPING: self.own_pairs, SEQUENCE: self.items}.get(self.kind, self.text)
        return f"Node({self.kind}, line {self.line}, {content!r})"

    @property
    def is_mapping(self):
        return self.kind == MAPPING

    @property
    def is_sequence(self):
        return self.kind == SEQUENCE

    @property
    def is_scalar(self):
        return self.kind == SCALAR

    @property
    def is_custom(self):
        """The value has a tag of the program that reads the file (!reference, !vault): it is not what is written here."""
        return self.tag.startswith("!")

    @property
    def is_null(self):
        return self.kind == SCALAR and not self.style and self.text in NULL_WORDS and self.tag != "tag:yaml.org,2002:str"

    @property
    def is_true(self):
        return self.kind == SCALAR and not self.style and self.text in TRUE_WORDS

    @property
    def is_false(self):
        return self.kind == SCALAR and not self.style and self.text in FALSE_WORDS

    def pairs(self):
        """(key node, value node) of the mapping: its own pairs and the pairs merged with <<, own ones win."""
        if self.kind != MAPPING:
            return []
        found = {}
        for key, value in self.own_pairs:
            if key.text != MERGE_KEY or key.style:
                found[key.text] = (key, value)
        for key, value in self.own_pairs:
            if key.text == MERGE_KEY and not key.style:
                for source in value.items if value.kind == SEQUENCE else [value]:
                    for merged_key, merged_value in source.pairs():
                        found.setdefault(merged_key.text, (merged_key, merged_value))
        return list(found.values())

    def keys(self):
        return [key.text for key, _value in self.pairs()]

    def get(self, name):
        """The value node of a key, None without the key."""
        for key, value in self.pairs():
            if key.text == name:
                return value
        return None

    def key_node(self, name):
        for key, _value in self.pairs():
            if key.text == name:
                return key
        return None

    def path(self, *names):
        """node.path("deploy", "resources") - None as soon as one key is missing."""
        node = self
        for name in names:
            node = node.get(name) if node is not None else None
        return node

    def scalar(self, name, default=""):
        """The text of a scalar value of the key; default without the key, with a null or with a collection."""
        value = self.get(name)
        return value.text if value is not None and value.is_scalar and not value.is_null else default

    def strings(self):
        """The texts of a list of scalars or of one scalar: `needs: build` and `needs: [build]` are the same."""
        if self.kind == SEQUENCE:
            return [item.text for item in self.items if item.is_scalar and not item.is_null]
        return [self.text] if self.kind == SCALAR and not self.is_null else []

    def walk(self):
        """This node and every node below it (an alias is visited where it is used)."""
        stack = [self]
        while stack:
            node = stack.pop()
            yield node
            stack.extend(reversed(node.items))
            for key, value in reversed(node.own_pairs):
                stack.append(value)
                stack.append(key)

    def plain(self):
        """The value as Python data (scalars as text, null as None): for comparisons and tests."""
        if self.kind == MAPPING:
            return {key.text: value.plain() for key, value in self.pairs()}
        if self.kind == SEQUENCE:
            return [item.plain() for item in self.items]
        return None if self.is_null else self.text


def compose(text):
    """compose_all. The loader without C refuses a tab between a value and its comment, the one with C takes it as a space."""
    while True:
        try:
            return list(yaml.compose_all(text, Loader=LOADER))
        except yaml.scanner.ScannerError as error:
            place = error.problem_mark.index if error.problem_mark else 0
            line_start = text.rfind("\n", 0, place) + 1
            if text[place:place + 1] != "\t" or not text[line_start:place].strip():
                raise
            text = text[:place] + " " + text[place + 1:]


def read_yaml(text):
    """The documents of the text as a list of Node; a document without content is left out."""
    text = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    text = OTHER_LINE_ENDS.sub(" ", text)
    lines = text.split("\n")
    try:
        composed = compose(text)
    except yaml.MarkedYAMLError as error:
        mark = error.problem_mark or error.context_mark
        reason = TEMPLATE_REASON if TEMPLATE_MARK.search(text) else error.problem or error.context or "not YAML"
        raise YamlError(mark.line + 1 if mark else 1, reason) from error
    except (yaml.YAMLError, RecursionError, ValueError, OverflowError) as error:
        raise YamlError(1, str(error).split("\n", maxsplit=1)[0]) from error
    return [_converted(node, lines, {}, 0) for node in composed
            if node is not None and not (isinstance(node, yaml.ScalarNode) and not node.style and not node.value)]


def _converted(source, lines, known, depth):
    """The Node of a PyYAML node. known: the nodes by id, an alias is the same object as its anchor."""
    if id(source) in known:
        if known[id(source)] is None:
            raise YamlError(source.start_mark.line + 1, "an alias inside its own anchor")
        return known[id(source)]
    line = source.start_mark.line + 1
    if depth > MAXIMUM_DEPTH:
        raise YamlError(line, "too many levels")
    known[id(source)] = None
    if isinstance(source, yaml.ScalarNode):
        node = Node(SCALAR, line, source.value, source.style or "")
        if node.style in ("|", ">"):
            node.text_lines = _block_lines(source, lines)
    elif isinstance(source, yaml.SequenceNode):
        node = Node(SEQUENCE, line)
        node.items = [_converted(item, lines, known, depth + 1) for item in source.value]
    else:
        node = Node(MAPPING, line)
        for key, value in source.value:
            if not isinstance(key, yaml.ScalarNode):
                raise YamlError(key.start_mark.line + 1, TEMPLATE_REASON if TEMPLATE_MARK.search("\n".join(lines)) else "a key that is a collection")
            node.own_pairs.append((_converted(key, lines, known, depth + 1), _converted(value, lines, known, depth + 1)))
    if node.kind != SCALAR and source.value and lines[line - 1][source.start_mark.column:][:1] in ("&", "!"):
        node.line = (node.items or [pair[0] for pair in node.own_pairs])[0].line   # PyYAML starts it at the anchor
    node.tag = source.tag or ""
    known[id(source)] = node
    return node


def _block_lines(source, lines):
    """(line number, text without the indentation) of the lines of a block scalar, as they are written."""
    first = source.start_mark.line + 1
    last = source.end_mark.line + (1 if source.end_mark.column else 0)
    body = lines[first:last]
    while body and not body[-1].strip(" "):
        body.pop()
    indents = [len(text) - len(text.lstrip(" ")) for text in body if text.strip(" ")]
    indent = min(indents, default=0)
    return [(first + number + 1, text[indent:]) for number, text in enumerate(body)]
