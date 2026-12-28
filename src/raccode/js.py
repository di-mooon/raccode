"""Tokens, names and constants of JavaScript and TypeScript code."""
import functools
import re

MINIMUM_CONSTANT_TEXT_LENGTH = 3

JS_TOKEN_PATTERN = re.compile(r"""
    (?P<comment>//[^\n]*|/\*.*?\*/)
  | (?P<template>`(?:\\.|[^\\`])*`)
  | (?P<text>"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')
  | (?P<number>\b0[xX][0-9a-fA-F]+\b|\b\d[\d_]*(?:\.\d+)?(?:[eE][+-]?\d+)?\b)
  | (?P<name>[A-Za-z_$][\w$]*)
  | (?P<punctuation>=>|===|!==|==|!=|<=|>=|&&|\|\||\?\?|\?\.|\.\.\.|[{}()\[\];,.<>+\-*/%=!?:&|^~@#])
""", re.VERBOSE | re.DOTALL)
# Top-level declarations (column 0): (kind, pattern with the name in group 1 and the parameters in a later group)
JS_SYMBOL_PATTERNS = [
    ("def", re.compile(r"^(?:export\s+(?:default\s+)?)?(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)\s*\(([^)]*)")),
    ("def", re.compile(r"^(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*(?:async\s+)?"
                       r"(?:\(([^)]*)\)|([A-Za-z_$][\w$]*))\s*(?::[^=]+)?=>")),
    ("def", re.compile(r"^(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*(?:React\.)?(?:memo|forwardRef)\(")),
    ("class", re.compile(r"^(?:export\s+(?:default\s+)?)?(?:abstract\s+)?class\s+([A-Za-z_$][\w$]*)")),
]
JS_LITERAL = r"(-?\d+(?:\.\d+)?|'(?:[^'\\\n])*'|\"(?:[^\"\\\n])*\")"
JS_CONSTANT_PATTERN = re.compile(r"^(?:export\s+)?const\s+([A-Z][A-Z0-9_]*)\s*(?::[^=]+)?=\s*" + JS_LITERAL
                                 + r"\s*(?:as\s+const\s*)?;?\s*$")
JS_OBJECT_START_PATTERN = re.compile(r"^(?:export\s+)?(?:const\s+([A-Z][A-Za-z0-9_]*)\s*(?::[^=]+)?=\s*(?:Object\.freeze\()?\{"
                                     r"|(?:const\s+)?enum\s+([A-Z][A-Za-z0-9_]*)\s*\{)\s*$")
JS_MEMBER_PATTERN = re.compile(r"^\s*['\"]?([A-Za-z_$][\w$]*)['\"]?\s*[:=]\s*" + JS_LITERAL + r"\s*,?\s*$")

# One way of writing is normalised once here; the checks ask these helpers instead of reading the syntax themselves.

SCRIPT_NAME = r"[A-Za-z_$][\w$]*"
# import a, {b as c, d} from 'm'; import * as ns from 'm'; import type {T} from 'm'
SCRIPT_ESM_IMPORT_PATTERN = re.compile(
    r"\bimport\s+(?:type\s+)?((?:" + SCRIPT_NAME + r"\s*,?\s*)?(?:\{[^}]*\}|\*\s*as\s+" + SCRIPT_NAME + r")?)\s*from\s*"
    r"['\"]([^'\"]+)['\"]")
# const {a, b: c} = require('m'); const a = require('m'); const {a} = await import('m')
SCRIPT_CJS_IMPORT_PATTERN = re.compile(
    r"\b(?:const|let|var)\s+(\{[^}]*\}|" + SCRIPT_NAME + r")\s*=\s*(?:await\s+)?(?:require|import)\s*\(\s*['\"]([^'\"]+)['\"]")
# function fit(...), const fit = ..., let {fit, x} = ..., class Fit
SCRIPT_DECLARATION_PATTERN = re.compile(
    r"\b(?:function\s*\*?\s*(" + SCRIPT_NAME + r")|class\s+(" + SCRIPT_NAME + r")|(?:const|let|var)\s+(" + SCRIPT_NAME
    + r"|\{[^}=]*\}|\[[^\]=]*\]))")


def script_binding_names(pattern_text):
    """Local names of an import or destructuring pattern: 'a, {b as c, d: e, ...f}' -> a, c, e, f."""
    names = []
    for part in re.split(r"[,{}\[\]]", pattern_text):
        part = re.sub(r"^\s*(?:type\s+|\.\.\.|\*\s*as\s+)", "", part).split("=")[0].strip()
        part = re.split(r"\s+as\s+|\s*:\s*", part)[-1].strip()
        if re.fullmatch(SCRIPT_NAME, part):
            names.append(part)
    return names


def script_import_bindings(source_text):
    """Local name -> module of the ESM imports, require() and dynamic import() of a JavaScript/TypeScript file."""
    bindings = {}
    for pattern in (SCRIPT_ESM_IMPORT_PATTERN, SCRIPT_CJS_IMPORT_PATTERN):
        for match in pattern.finditer(source_text):
            for name in script_binding_names(match.group(1)):
                bindings[name] = match.group(2)
    return bindings


def script_declared_names(source_text):
    """Names the file declares itself: function, class, const/let/var (destructuring too)."""
    names = set()
    for match in SCRIPT_DECLARATION_PATTERN.finditer(source_text):
        for group in match.groups():
            if group:
                names.update(script_binding_names(group))
    return names


@functools.lru_cache(maxsize=256)
def script_name_origin(source_text, name):
    """Where a bare name of a script comes from: "global" (not bound in the file), "import:<module>" or "local"."""
    imported = script_import_bindings(source_text)
    if name in imported:
        return "import:" + imported[name]
    return "local" if name in script_declared_names(source_text) else "global"


@functools.lru_cache(maxsize=4)   # the checks of one file read its tokens one after another
def script_tokens(source_text):
    """(kind, text, line) of the code tokens; comments and import statements are left out."""
    raw_tokens, line_number, line_end = [], 1, source_text.find("\n")
    for token_match in JS_TOKEN_PATTERN.finditer(source_text):
        kind = token_match.lastgroup
        if kind == "comment":
            continue
        start = token_match.start()
        while -1 < line_end < start:
            line_number += 1
            line_end = source_text.find("\n", line_end + 1)
        raw_tokens.append((kind, token_match[token_match.lastindex], line_number))
    tokens, position = [], 0   # position: the first token that is not taken yet
    for index in [index for index, token in enumerate(raw_tokens) if token[1] == "import" and token[0] == "name"]:
        if index < position:
            continue
        tokens += raw_tokens[position:index]
        position = index
        is_statement_start = not tokens or tokens[-1][1] in (";", "}") or tokens[-1][2] < raw_tokens[index][2]
        if is_statement_start and index + 1 < len(raw_tokens) and raw_tokens[index + 1][1] not in ("(", "."):   # import('x') and import.meta are expressions
            position += 1
            while position < len(raw_tokens):   # skip to the module text: import x from 'y'; import 'y'
                if raw_tokens[position][0] == "text" and (raw_tokens[position - 1][1] in ("from", "import")):
                    break
                position += 1
            position += 1
            if position < len(raw_tokens) and raw_tokens[position][1] == ";":
                position += 1
    return tokens + raw_tokens[position:]


def parse_script_literal(text):
    if text[:1] in ("'", '"'):
        return text[1:-1]
    try:
        return float(text) if "." in text else int(text)
    except ValueError:
        return None


def script_literal(pattern_match):
    """(name, value) from a match of JS_CONSTANT_PATTERN or JS_MEMBER_PATTERN; None without a literal value."""
    if not pattern_match:
        return None
    value = parse_script_literal(pattern_match.group(2))
    return (pattern_match.group(1), value) if value is not None else None


def script_symbol(line):
    """(kind, name, signature) of a top-level function, component or class declared on the line, else None."""
    for kind, symbol_pattern in JS_SYMBOL_PATTERNS:
        symbol_match = symbol_pattern.match(line)
        if symbol_match and len(symbol_match.group(1)) >= MINIMUM_CONSTANT_TEXT_LENGTH:
            name = symbol_match.group(1)
            parameters = next((group for group in symbol_match.groups()[1:] if group), "")
            signature = name if kind == "class" else "{}({})".format(name, " ".join(parameters.split())[:80])
            return kind, name, signature
    return None


def script_type_declaration_indexes(tokens):
    """Indexes of the tokens of interface X { ... } and type X = ... declarations (props with their JSDoc)."""
    indexes = set()
    for index, (kind, text, line_number) in enumerate(tokens):
        if kind != "name" or text not in ("interface", "type") or index + 1 >= len(tokens) \
                or tokens[index + 1][0] != "name":
            continue
        previous = tokens[index - 1] if index else None
        if previous and not (previous[1] in (";", "}", "export", "declare") or previous[2] < line_number):
            continue
        end, depth, opened = index + 1, 0, False
        while end < len(tokens):
            token_text = tokens[end][1]
            if token_text in ("{", "(", "[", "<"):
                depth, opened = depth + 1, opened or token_text == "{"
            elif token_text in ("}", ")", "]", ">"):
                depth -= 1
                if depth == 0 and token_text == "}" and text == "interface":
                    break
            elif depth == 0 and (token_text == ";" or (text == "type" and opened and tokens[end][2] > tokens[end - 1][2])):
                end -= token_text != ";"
                break
            end += 1
        indexes.update(range(index, min(end, len(tokens) - 1) + 1))
    return indexes


def index_script_source(source_text):
    """What the index keeps for one JavaScript or TypeScript file: constants, names, windows of tokens."""
    entry = {"constants": [], "symbols": []}
    object_name, object_depth = None, 0
    for line_number, line in enumerate(source_text.split("\n"), start=1):
        if object_name:   # inside "const NAME = {" or "enum NAME {": members are constants NAME.MEMBER
            object_depth += line.count("{") - line.count("}")
            member = script_literal(JS_MEMBER_PATTERN.match(line)) if object_depth == 1 else None
            if member:
                entry["constants"].append(["{}.{}".format(object_name, member[0]), line_number, member[1]])
            object_name = object_name if object_depth > 0 else None
            continue
        object_match = JS_OBJECT_START_PATTERN.match(line)
        if object_match:
            object_name, object_depth = object_match.group(1) or object_match.group(2), 1
            continue
        constant = script_literal(JS_CONSTANT_PATTERN.match(line))
        symbol = None if constant else script_symbol(line)
        if constant:
            entry["constants"].append([constant[0], line_number, constant[1]])
        elif symbol:
            entry["symbols"].append([symbol[0], symbol[1], line_number, symbol[2], ""])
    return entry
