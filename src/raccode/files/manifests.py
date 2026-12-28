"""Readers of review_checks for package.json, pyproject.toml, requirements files, lock files, .env files, Makefiles and
nginx configs. Python 3.10+, needs PyYAML.

JSON and TOML give the Node of files/yaml.py: every key and value has its line. The standard tomllib is not used: it
exists only since Python 3.11 and does not tell the lines.
"""
import json
import re

from raccode.files.yaml import MAPPING, SCALAR, SEQUENCE, Node


class ManifestError(Exception):
    def __init__(self, line, reason):
        super().__init__(f"line {line}: {reason}")
        self.line = line
        self.reason = reason


# -- JSON --------------------------------------------------------------------------------------------------------------

JSON_SPACE = re.compile(r"(?:[ \t\r\n]+|//[^\n]*|/\*.*?\*/)*", re.DOTALL)
JSON_WORD = re.compile(r"-?\d[\d.eE+-]*|true|false|null")


def read_json(text):
    """The Node of a JSON text; // and /* */ comments and a comma before a closing bracket (tsconfig) are allowed."""
    reader = _JsonReader(text.removeprefix("\ufeff"))
    node = reader.value(0)
    if reader.position < len(reader.text):
        reader.fail("text after the value")
    return node


class _JsonReader:
    def __init__(self, text):
        self.text = text
        self.position = 0
        self.line = 1
        self.skip_space()

    def fail(self, reason):
        raise ManifestError(self.line, reason)

    def skip_space(self):
        end = JSON_SPACE.match(self.text, self.position).end()
        self.line += self.text.count("\n", self.position, end)
        self.position = end

    def character(self):
        if self.position >= len(self.text):
            self.fail("the text ends too early")
        return self.text[self.position]

    def string(self):
        try:
            value, end = json.decoder.scanstring(self.text, self.position + 1, False)
        except ValueError:
            self.fail("a string is not closed")
        node = Node(SCALAR, self.line, value, '"')
        self.line += self.text.count("\n", self.position, end)
        self.position = end
        self.skip_space()
        return node

    def value(self, depth):
        if depth > 100:
            self.fail("nested too deep")
        character = self.character()
        if character == '"':
            return self.string()
        if character in "[{":
            return self.collection(character == "{", depth)
        match = JSON_WORD.match(self.text, self.position)
        if not match:
            self.fail(f"no value starts with {character!r}")
        node = Node(SCALAR, self.line, match.group())
        self.position = match.end()
        self.skip_space()
        return node

    def collection(self, is_mapping, depth):
        node = Node(MAPPING if is_mapping else SEQUENCE, self.line)
        closing = "}" if is_mapping else "]"
        self.position += 1
        self.skip_space()
        while self.character() != closing:
            if is_mapping:
                if self.character() != '"':
                    self.fail("a key is not in quotes")
                key = self.string()
                if self.character() != ":":
                    self.fail("no colon after a key")
                self.position += 1
                self.skip_space()
                node.own_pairs.append((key, self.value(depth + 1)))
            else:
                node.items.append(self.value(depth + 1))
            if self.character() == ",":
                self.position += 1
                self.skip_space()
            elif self.character() != closing:
                self.fail("no comma between two items")
        self.position += 1
        self.skip_space()
        return node


# -- TOML --------------------------------------------------------------------------------------------------------------

TOML_BARE_KEY = re.compile(r"[A-Za-z0-9_-]+")
TOML_ESCAPES = {"b": "\b", "t": "\t", "n": "\n", "f": "\f", "r": "\r", '"': '"', "\\": "\\", "e": "\x1b"}
TOML_WORD = re.compile(r"[^\s,\]}#=]+(?: \d\d:[^\s,\]}#]+)?")


def read_toml(text):
    """The Node of a TOML text; numbers, dates and booleans keep their written form."""
    return _TomlReader(text.removeprefix("\ufeff").replace("\r\n", "\n")).read()


class _TomlReader:
    def __init__(self, text):
        self.text = text
        self.position = 0
        self.line = 1

    def fail(self, reason):
        raise ManifestError(self.line, reason)

    def peek(self):
        return self.text[self.position:self.position + 1]

    def skip(self, over_lines):
        """Move over spaces and comments, over line breaks too when over_lines."""
        while self.position < len(self.text):
            character = self.text[self.position]
            if character == "#":
                end = self.text.find("\n", self.position)
                self.position = end if end >= 0 else len(self.text)
            elif character in " \t" or (over_lines and character == "\n"):
                self.line += character == "\n"
                self.position += 1
            else:
                return

    def read(self):
        root = Node(MAPPING, 1)
        table = root
        while True:
            self.skip(True)
            if self.position >= len(self.text):
                return root
            if self.peek() == "[":
                is_array = self.text.startswith("[[", self.position)
                self.position += 2 if is_array else 1
                keys = self.dotted_key()
                closing = "]]" if is_array else "]"
                if not self.text.startswith(closing, self.position):
                    self.fail("a table header is not closed")
                self.position += len(closing)
                table = self.table(root, keys, is_array)
            else:
                self.pair(table)
            self.skip(False)
            if self.peek() not in ("", "\n"):
                self.fail("text after a value")

    def dotted_key(self):
        keys = []
        while True:
            self.skip(False)
            line = self.line
            if self.peek() in ("'", '"') and self.peek():
                key = self.string()
            else:
                match = TOML_BARE_KEY.match(self.text, self.position)
                if not match:
                    self.fail("no key here")
                self.position = match.end()
                key = Node(SCALAR, line, match.group())
            keys.append(key)
            self.skip(False)
            if self.peek() != ".":
                return keys
            self.position += 1

    def child(self, node, key):
        """The table under the key, made when it is missing; of an array of tables the last one."""
        found = next((value for own_key, value in node.own_pairs if own_key.text == key.text), None)
        if found is None:
            found = Node(MAPPING, key.line)
            node.own_pairs.append((key, found))
        if found.kind == SEQUENCE and found.items:
            found = found.items[-1]
        if found.kind != MAPPING:
            self.fail(f"the key {key.text} has a value already")
        return found

    def table(self, root, keys, is_array):
        node = root
        for key in keys[:-1]:
            node = self.child(node, key)
        if not is_array:
            return self.child(node, keys[-1])
        array = next((value for key, value in node.own_pairs if key.text == keys[-1].text), None)
        if array is None:
            array = Node(SEQUENCE, keys[-1].line)
            node.own_pairs.append((keys[-1], array))
        if array.kind != SEQUENCE:
            self.fail(f"the key {keys[-1].text} has a value already")
        array.items.append(Node(MAPPING, keys[-1].line))
        return array.items[-1]

    def pair(self, table):
        keys = self.dotted_key()
        if self.peek() != "=":
            self.fail("no = after a key")
        self.position += 1
        self.skip(False)
        for key in keys[:-1]:
            table = self.child(table, key)
        if any(key.text == keys[-1].text for key, _value in table.own_pairs):
            self.fail(f"the key {keys[-1].text} is there twice")
        table.own_pairs.append((keys[-1], self.value()))

    def value(self):
        character = self.peek()
        if character in ("'", '"') and character:
            return self.string()
        if character == "[":
            node = Node(SEQUENCE, self.line)
            self.position += 1
            self.skip(True)
            while self.peek() != "]":
                node.items.append(self.value())
                self.skip(True)
                if self.peek() == ",":
                    self.position += 1
                    self.skip(True)
                elif self.peek() != "]":
                    self.fail("an array is not closed")
            self.position += 1
            return node
        if character == "{":
            node = Node(MAPPING, self.line)
            self.position += 1
            self.skip(True)
            while self.peek() != "}":
                self.pair(node)
                self.skip(True)
                if self.peek() == ",":
                    self.position += 1
                    self.skip(True)
                elif self.peek() != "}":
                    self.fail("an inline table is not closed")
            self.position += 1
            return node
        match = TOML_WORD.match(self.text, self.position)
        if not match:
            self.fail("no value here")
        self.position = match.end()
        return Node(SCALAR, self.line, match.group())

    def string(self):
        quote = self.peek()
        node = Node(SCALAR, self.line, style=quote)
        is_long = self.text.startswith(quote * 3, self.position)
        delimiter = quote * 3 if is_long else quote
        self.position += len(delimiter)
        if is_long and self.peek() == "\n":
            self.position += 1
            self.line += 1
        parts = []
        while not self.text.startswith(delimiter, self.position):
            character = self.peek()
            if not character or (character == "\n" and not is_long):
                self.fail("a string is not closed")
            if character == "\\" and quote == '"':
                parts.append(self.escape(is_long))
                continue
            self.line += character == "\n"
            parts.append(character)
            self.position += 1
        self.position += len(delimiter)
        while is_long and self.peek() == quote:   # """a"""" ends with a quote of its own
            parts.append(quote)
            self.position += 1
        node.text = "".join(parts)
        return node

    def escape(self, is_long):
        letter = self.text[self.position + 1:self.position + 2]
        if letter in ("u", "U", "x"):
            length = {"u": 4, "U": 8, "x": 2}[letter]
            digits = self.text[self.position + 2:self.position + 2 + length]
            try:
                value = chr(int(digits, 16))
            except (ValueError, OverflowError):
                self.fail("a wrong escape")
            self.position += 2 + length
            return value
        if letter in TOML_ESCAPES and letter:
            self.position += 2
            return TOML_ESCAPES[letter]
        match = re.compile(r"\\[ \t]*\n[ \t\n]*").match(self.text, self.position)
        if is_long and match:
            self.line += match.group().count("\n")
            self.position = match.end()
            return ""
        self.fail("a wrong escape")
        return ""


# -- Python requirements -----------------------------------------------------------------------------------------------

REQUIREMENT = re.compile(r"([A-Za-z0-9][\w.-]*)\s*(\[[^\]]*\])?\s*(@\s*\S+|\(?[^;#]*)")
VCS_URL = re.compile(r"(?:-e\s+|--editable[ =])?\s*(?:[A-Za-z0-9][\w.-]*(?:\[[^\]]*\])?\s*@\s*)?"
                     r"((?:git|hg|svn|bzr)\+[a-z+]+:/?/?[^\s;#]+)(?:#(\S*))?")
VERSION_PART = re.compile(r"(===|==|~=|!=|<=|>=|<|>|\^|~)\s*([\w.*+!-]+)")


class Requirement:
    """One dependency: name in the normal form of PyPI, extras, specifier as written, marker, url."""

    __slots__ = ("name", "extras", "specifier", "marker", "url", "line", "written_name", "comment")

    def __init__(self, name, line, extras=(), specifier="", marker="", url="", comment=""):
        self.name = normal_name(name)
        self.written_name = name
        self.line = line
        self.extras = tuple(extras)
        self.specifier = specifier
        self.marker = marker
        self.url = url
        self.comment = comment

    def __repr__(self):
        return f"Requirement({self.name}{self.specifier}, line {self.line})"

    def versions(self):
        """[(operator, version)] of the specifier."""
        return VERSION_PART.findall(self.specifier)

    def pinned(self):
        """The version of ==1.2.3, else ""."""
        parts = self.versions()
        if len(parts) == 1 and parts[0][0] in ("==", "===") and "*" not in parts[0][1]:
            return parts[0][1]
        return ""


def normal_name(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def parse_requirement(text, line):
    """A dependency of PEP 508 or of a requirements line; None for text that is not one."""
    text, _hash, comment = text.partition(" #")
    text = text.strip()
    vcs = VCS_URL.match(text)
    if vcs:
        name = re.match(r"([A-Za-z0-9][\w.-]*)(?:\[[^\]]*\])?\s*@", text)
        egg = re.search(r"egg=([\w.-]+)", vcs.group(2) or "")
        shown = name.group(1) if name else egg.group(1) if egg else ""
        shown = shown or re.sub(r"\.git\Z", "", re.sub(r"@[^/@]*\Z", "", vcs.group(1)).rstrip("/").rsplit("/", 1)[-1])
        return Requirement(shown, line, url=vcs.group(1), comment=comment.strip())
    link = re.match(r"https?://\S+", text)
    if link:
        file_name = link.group().split("#")[0].rsplit("/", 1)[-1]
        return Requirement(re.split(r"-\d|\.(?:tar|zip|whl)\b", file_name)[0] or file_name, line, url=link.group(),
                           comment=comment.strip())
    match = REQUIREMENT.match(text)
    if not match or not match.group(1):
        return None
    rest = match.group(3).strip()
    marker = text[match.end():].lstrip(" ;").strip()
    url = ""
    if rest.startswith("@"):
        url, rest = rest[1:].strip(), ""
    rest = re.split(r"\s--", rest)[0].strip(" ()")
    if rest and not VERSION_PART.match(rest):
        return None
    extras = [normal_name(part) for part in (match.group(2) or "").strip("[]").split(",") if part.strip()]
    return Requirement(match.group(1), line, extras, rest, marker, url, comment.strip())


class RequirementsFile:
    def __init__(self):
        self.requirements = []
        self.includes = []      # (line, path) of -r
        self.constraints = []   # (line, path) of -c
        self.has_hashes = False
        self.unread = []        # (line, text)


def read_requirements(text):
    found = RequirementsFile()
    lines = text.removeprefix("\ufeff").splitlines()
    index = 0
    while index < len(lines):
        number = index + 1
        line = lines[index]
        while line.rstrip().endswith("\\") and index + 1 < len(lines):
            index += 1
            line = line.rstrip()[:-1] + " " + lines[index].strip()
        index += 1
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        found.has_hashes = found.has_hashes or "--hash=" in stripped
        option = re.match(r"(-r|--requirement|-c|--constraint)[ =]?\s*(\S+)", stripped)
        if option:
            (found.includes if option.group(1) in ("-r", "--requirement") else found.constraints).append(
                (number, option.group(2)))
            continue
        if stripped.startswith("-") and not stripped.startswith(("-e", "--editable")):
            continue
        if re.match(r"(?:-e\s*|--editable[ =]\s*)?(?:\.{0,2}/|\.(?:\[|\Z|\s)|file:|[\w./-]+/[\w./-]*(?:\s|\Z))", stripped):
            continue   # a local path
        requirement = parse_requirement(stripped, number)
        if requirement is None:
            found.unread.append((number, stripped))
        else:
            found.requirements.append(requirement)
    return found


# -- .env --------------------------------------------------------------------------------------------------------------

ENV_LINE = re.compile(r"[ \t]*(#?)[ \t]*(?:export[ \t]+)?([A-Za-z_][\w.]*)[ \t]*=(.*)")


class EnvVariable:
    __slots__ = ("name", "value", "line", "commented")

    def __init__(self, name, value, line, commented):
        self.name = name
        self.value = value
        self.line = line
        self.commented = commented


def read_env(text):
    """Variables of a .env file; a line like "# NAME=value" is one that is only named (commented = True)."""
    found = []
    for number, line in enumerate(text.removeprefix("\ufeff").splitlines(), 1):
        match = ENV_LINE.match(line)
        if match:
            value = match.group(3).strip()
            if value[:1] in ("'", '"') and value[:1] and value.find(value[0], 1) > 0:
                value = value[1:value.find(value[0], 1)]
            else:
                value = re.split(r"\s#", value)[0].strip()
            found.append(EnvVariable(match.group(2), value, number, bool(match.group(1))))
    return found


# -- Makefile ----------------------------------------------------------------------------------------------------------

MAKE_TARGET = re.compile(r"((?:[^\s:=#$(){}]|\$[({][^)}]*[)}])(?:[^:=#]|\$[({][^)}]*[)}])*?)[ \t]*(::?)(?![=:])[ \t]*(.*)")
MAKE_VARIABLE = re.compile(r"(?:export[ \t]+|override[ \t]+)*([\w.-]+)[ \t]*(\?=|:::?=|\+=|!=|=)[ \t]*(.*)")


class MakeTarget:
    __slots__ = ("name", "line", "prerequisites", "recipe")

    def __init__(self, name, line, prerequisites):
        self.name = name
        self.line = line
        self.prerequisites = prerequisites
        self.recipe = []   # (line, text without the tab and the @ - + marks)


class Makefile:
    def __init__(self):
        self.targets = []
        self.variables = {}
        self.has_include = False
        self.phony = set()

    def names(self):
        return {target.name for target in self.targets}

    def has_pattern(self):
        return any("%" in target.name or "$" in target.name for target in self.targets)


def read_makefile(text):
    found = Makefile()
    current = []
    lines = text.removeprefix("\ufeff").splitlines()
    index = 0
    while index < len(lines):
        number = index + 1
        line = lines[index]
        index += 1
        if line.startswith("\t"):
            while lines[index - 1].rstrip().endswith("\\") and index < len(lines):
                line = line.rstrip() + "\n" + lines[index].removeprefix("\t")
                index += 1
            for target in current:
                target.recipe.append((number, line[1:].lstrip("@-+ \t")))
            continue
        while lines[index - 1].rstrip().endswith("\\") and index < len(lines):
            line = line.rstrip()[:-1] + " " + lines[index].strip()
            index += 1
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if re.match(r"-?s?include\b", stripped):
            found.has_include = True
            continue
        if re.match(r"(ifeq|ifneq|ifdef|ifndef|else|endif|define|endef|export|unexport|vpath)\b", stripped):
            if stripped.startswith("define"):
                while index < len(lines) and not lines[index].strip().startswith("endef"):
                    index += 1
            continue
        variable = MAKE_VARIABLE.match(stripped)
        if variable:
            found.variables[variable.group(1)] = variable.group(3)
            current = []
            continue
        target = MAKE_TARGET.match(stripped)
        if target:
            rest, _semicolon, inline = target.group(3).partition(";")
            rest = rest.split("##")[0].split(" #")[0]
            current = [MakeTarget(name, number, rest.split()) for name in target.group(1).split()]
            if target.group(1).strip() == ".PHONY":
                found.phony.update(rest.split())
                current = []
                continue
            if inline.strip():
                for one in current:
                    one.recipe.append((number, inline.strip()))
            found.targets.extend(current)
    return found


# -- nginx -------------------------------------------------------------------------------------------------------------

NGINX_TOKEN = re.compile(r"\s+|#[^\n]*|[;{}]|\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|(?:\\.|\$\{[^}]*\}|[^\s;{}\"'#\\]|(?<=\S)#)+")


class Directive:
    __slots__ = ("name", "arguments", "line", "children", "parent")

    def __init__(self, words, line, parent):
        self.name = words[0]
        self.arguments = words[1:]
        self.line = line
        self.children = []
        self.parent = parent

    def __repr__(self):
        return f"{self.name}({self.arguments}, line {self.line})"

    def walk(self):
        yield self
        for child in self.children:
            yield from child.walk()


def read_nginx(text):
    """The top directives of an nginx config; a block directive has children. ManifestError for a template."""
    if re.search(r"\{%|\{\{", text):
        raise ManifestError(text[:re.search(r"\{%|\{\{", text).start()].count("\n") + 1, "a template")
    root = Directive(["main"], 1, None)
    current = root
    words = []
    line = words_line = 1
    position = 0
    while position < len(text):
        match = NGINX_TOKEN.match(text, position)
        if not match:
            raise ManifestError(line, f"unexpected text {text[position:position + 20]!r}")
        token = match.group()
        position = match.end()
        if token == ";" or token == "{":
            if not words:
                raise ManifestError(line, f"{token} without a directive")
            directive = Directive(words, words_line, current)
            current.children.append(directive)
            if token == "{":
                current = directive
            words = []
        elif token == "}":
            if words or current.parent is None:
                raise ManifestError(line, "a closing brace out of place")
            current = current.parent
        elif not token.isspace() and token[0] != "#":
            if not words:
                words_line = line
            words.append(token[1:-1] if token[0] in "'\"" else token)
        line += token.count("\n")
    if words or current is not root:
        raise ManifestError(line, "a block or a directive is not closed")
    return root.children
