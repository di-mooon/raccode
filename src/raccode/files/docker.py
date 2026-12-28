"""Dockerfile and .dockerignore readers of review_checks.
Python 3.10+, standard library only.

    from raccode.files.docker import read_dockerfile, read_dockerignore
    dockerfile = read_dockerfile(text)      # .stages, .global_arguments, .instructions
    ignore = read_dockerignore(text)        # ignore.excludes("app/.env")
"""
import json
import re

from raccode.files.shell import read_shell

INSTRUCTION = re.compile(r"[ \t]*([A-Za-z]+)(?:[ \t]+|\Z)")
FLAG = re.compile(r"--([a-z][a-z-]*)(?:=((?:\"[^\"]*\"|'[^']*'|\\.|[^\s\\\"'])*))?(?:\s+|\Z)")
DIRECTIVE = re.compile(r"#\s*([a-zA-Z][\w-]*)\s*=\s*(.*?)\s*\Z")
HEREDOC = re.compile(r"(?<![<\w])(\d*)<<(-?)(['\"]?)([A-Za-z_][\w.]*)\3")
WORD = re.compile(r"(?:\"(?:\\.|[^\"\\])*\"|'[^']*'|\\.|[^\s\"'\\]|\\)+", re.DOTALL)
KNOWN_INSTRUCTIONS = frozenset((
    "FROM", "RUN", "CMD", "LABEL", "MAINTAINER", "EXPOSE", "ENV", "ADD", "COPY", "ENTRYPOINT", "VOLUME", "USER", "WORKDIR",
    "ARG", "ONBUILD", "STOPSIGNAL", "HEALTHCHECK", "SHELL"))
HEREDOC_INSTRUCTIONS = ("RUN", "COPY", "ADD")
JSON_INSTRUCTIONS = ("RUN", "CMD", "ENTRYPOINT", "SHELL", "COPY", "ADD", "VOLUME", "HEALTHCHECK")
VARIABLE = re.compile(r"\\\$|\$(?:([A-Za-z_]\w*)|\{([A-Za-z_]\w*)(?:(:?[-+?]|[#%/])([^}]*))?\})")
MAXIMUM_EXPANSIONS = 8


class DockerfileError(Exception):
    def __init__(self, line, reason):
        super().__init__(f"line {line}: {reason}")
        self.line = line
        self.reason = reason


class Heredoc:
    __slots__ = ("name", "expands", "first_line", "lines")

    def __init__(self, name, expands, first_line, lines):
        self.name = name
        self.expands = expands
        self.first_line = first_line
        self.lines = lines


class Instruction:
    """name: in capitals; flags: [(name, value)]; arguments: the list of the JSON form, else None; pieces: [(line, text)]
    of the text after the flags, one for each line of the file, without the continuation marks and comments."""

    __slots__ = ("name", "line", "end_line", "flags", "arguments", "pieces", "heredocs", "stage")

    def __init__(self, name, line):
        self.name = name
        self.line = line
        self.end_line = line
        self.flags = []
        self.arguments = None
        self.pieces = []
        self.heredocs = []
        self.stage = None

    def __repr__(self):
        return f"{self.name}({self.line}: {self.text[:60]!r})"

    @property
    def text(self):
        return " ".join(text.strip() for _line, text in self.pieces if text.strip())

    def flag(self, name):
        return next((value for flag, value in self.flags if flag == name), None)

    def words(self):
        """[(line, text without quotes, raw text)] of the shell-like form (COPY, ENV, ARG, EXPOSE...)."""
        found = []
        for line, text in self.pieces:
            for match in WORD.finditer(text):
                found.append((line, _unquoted(match.group()), match.group()))
        return found

    def script(self):
        """The commands of a RUN, CMD or ENTRYPOINT in the shell form; None for the JSON form."""
        if self.arguments is not None:
            return None
        body = next((h for h in self.heredocs if not self.text.replace(f"<<{h.name}", "").strip(" -<'\"")
                     or re.fullmatch(r"<<-?['\"]?\w+['\"]?", self.text)), None)
        if body is not None:
            return read_shell("\n".join(body.lines), body.first_line)
        lines = {}
        for line, text in self.pieces:
            lines[line] = text
        last = max(lines, default=self.line)
        first = min(lines, default=self.line)
        # a continued line is one line for the shell: the break is written as an escaped one to keep the numbers
        text = "\\\n".join(lines.get(number, "") for number in range(first, last + 1))
        for heredoc in self.heredocs:
            text += "\n" + "\n".join(heredoc.lines + [heredoc.name])
        return read_shell(text, first)


class Stage:
    __slots__ = ("index", "name", "base", "line", "instructions", "platform")

    def __init__(self, index, name, base, line, platform):
        self.index = index
        self.name = name
        self.base = base
        self.line = line
        self.platform = platform
        self.instructions = []

    def __repr__(self):
        return f"Stage({self.index}, {self.name!r}, {self.base!r})"

    def of(self, *names):
        return [instruction for instruction in self.instructions if instruction.name in names]

    def declared_arguments(self):
        """{name: (line, default or None)} of the ARG instructions of this stage."""
        return declared_arguments(self.instructions)

    def environment(self):
        """{name: (line, value as written)} of the ENV instructions of this stage, the last one wins."""
        found = {}
        for instruction in self.of("ENV"):
            for name, value, line in environment_pairs(instruction):
                found[name] = (line, value)
        return found


class Dockerfile:
    def __init__(self, instructions, escape):
        self.instructions = instructions
        self.escape = escape
        self.stages = []
        self.before_first_stage = []
        for instruction in instructions:
            if instruction.name == "FROM":
                words = [text for _line, text, _raw in instruction.words()]
                base = words[0] if words else ""
                name = words[2] if len(words) >= 3 and words[1].upper() == "AS" else ""
                self.stages.append(Stage(len(self.stages), name, base, instruction.line, instruction.flag("platform") or ""))
            if self.stages:
                self.stages[-1].instructions.append(instruction)
                instruction.stage = self.stages[-1]
            else:
                self.before_first_stage.append(instruction)

    @property
    def global_arguments(self):
        return declared_arguments(self.before_first_stage)

    def stage(self, name):
        """The stage of a FROM ... AS name, or of its number; None for an outside image."""
        for stage in self.stages:
            if stage.name and stage.name.lower() == name.lower():
                return stage
        if name.isdigit() and int(name) < len(self.stages):
            return self.stages[int(name)]
        return None

    def base_stage(self, stage):
        """The earlier stage this stage is built on, None for an outside image."""
        base = self.expand_global(stage.base)
        found = next((s for s in self.stages[:stage.index] if s.name and s.name.lower() == base.lower()), None)
        return found

    def chain(self, stage):
        """The stage and the stages it is built on, itself first."""
        found = []
        while stage is not None and stage not in found:
            found.append(stage)
            stage = self.base_stage(stage)
        return found

    def base_image(self, stage):
        """(image as written after the global ARG defaults, line) at the bottom of the chain of the stage."""
        bottom = self.chain(stage)[-1]
        return self.expand_global(bottom.base), bottom.line

    def expand_global(self, text):
        return expand(text, {name: default for name, (_line, default) in self.global_arguments.items()
                             if default is not None})

    def variables(self, stage):
        """{name: value} of the ARG defaults and ENV values the stage has at its end."""
        known = {}
        global_arguments = self.global_arguments
        for part in reversed(self.chain(stage)):
            for instruction in part.instructions:
                if instruction.name == "ARG":
                    for name, default, _line in argument_pairs(instruction):
                        if default is None:
                            default = global_arguments.get(name, (0, None))[1]
                        if default is not None:
                            known[name] = expand(default, known)
                elif instruction.name == "ENV":
                    for name, value, _line in environment_pairs(instruction):
                        known[name] = expand(value, known)
        return known


def expand(text, variables):
    """The text with $NAME and ${NAME:-default} replaced by known values; an unknown variable stays as written."""
    def value_of(match):
        name = match.group(1) or match.group(2)
        if name is None:
            return match.group()
        operator, rest = match.group(3) or "", match.group(4) or ""
        if operator in (":-", "-") and not variables.get(name):
            return rest
        if operator in (":+", "+"):
            return rest if variables.get(name) else ""
        return variables[name] if variables.get(name) is not None and operator not in ("#", "%", "/") else match.group()

    for _round in range(MAXIMUM_EXPANSIONS):
        expanded = VARIABLE.sub(value_of, text)
        if expanded == text:
            break
        text = expanded
    return text


def declared_arguments(instructions):
    found = {}
    for instruction in instructions:
        if instruction.name == "ARG":
            for name, default, line in argument_pairs(instruction):
                found[name] = (line, default)
    return found


def argument_pairs(instruction):
    """[(name, default or None, line)] of an ARG instruction."""
    found = []
    for line, text, _raw in instruction.words():
        name, equals, default = text.partition("=")
        if re.fullmatch(r"[A-Za-z_]\w*", name):
            found.append((name, default if equals else None, line))
    return found


def environment_pairs(instruction):
    """[(name, value, line)] of ENV NAME=value ... and of the old form ENV NAME value."""
    words = instruction.words()
    if not words:
        return []
    if "=" not in words[0][2]:
        value = instruction.text[len(words[0][2]):].strip()
        return [(words[0][1], value, words[0][0])]
    found = []
    for line, text, _raw in words:
        name, equals, value = text.partition("=")
        if equals and re.fullmatch(r"[A-Za-z_][\w.-]*", name):
            found.append((name, value, line))
    return found


def _unquoted(raw):
    result = []
    position = 0
    quote = ""
    while position < len(raw):
        character = raw[position]
        if character == "\\" and quote != "'" and position + 1 < len(raw):
            if quote and raw[position + 1] not in '"\\$':
                result.append(character)
            result.append(raw[position + 1])
            position += 2
            continue
        if character in "'\"" and (not quote or quote == character):
            quote = "" if quote else character
        else:
            result.append(character)
        position += 1
    return "".join(result)


def read_dockerfile(text):
    """The instructions and stages of a Dockerfile; DockerfileError for a text that is not one (a template)."""
    lines = text.removeprefix("\ufeff").replace("\r\n", "\n").split("\n")
    escape = "\\"
    for line in lines:   # parser directives stand before everything else
        match = DIRECTIVE.match(line.strip())
        if not match:
            break
        if match.group(1).lower() == "escape" and match.group(2) in ("\\", "`"):
            escape = match.group(2)
    continued = re.compile(re.escape(escape) + r"[ \t]*\Z")
    instructions = []
    index = 0
    while index < len(lines):
        stripped = lines[index].strip()
        if not stripped or stripped.startswith("#"):
            index += 1
            continue
        match = INSTRUCTION.match(lines[index])
        name = match.group(1).upper() if match else ""
        if name not in KNOWN_INSTRUCTIONS:
            raise DockerfileError(index + 1, "a template" if stripped.startswith(("{", "%", "@", "<"))
                                  else f"unknown instruction {stripped.split()[0][:30]!r}")
        instruction = Instruction(name, index + 1)
        text_start = match.end()
        while True:   # the lines of one instruction
            line = lines[index][text_start:]
            text_start = 0
            is_comment = index + 1 > instruction.line and line.strip().startswith("#")
            is_blank = index + 1 > instruction.line and not line.strip()
            has_more = bool(continued.search(line))
            if not is_comment and not is_blank:
                instruction.pieces.append((index + 1, continued.sub("", line) if has_more else line))
            instruction.end_line = index + 1
            index += 1
            if index >= len(lines) or not (has_more or is_comment or is_blank):
                break
        _take_flags(instruction)
        if name in HEREDOC_INSTRUCTIONS:
            for heredoc in HEREDOC.finditer(" ".join(piece for _line, piece in instruction.pieces)):
                first_line = index + 1
                body = []
                while index < len(lines):
                    line = lines[index]
                    index += 1
                    if (line.lstrip("\t") if heredoc.group(2) else line).rstrip() == heredoc.group(4):
                        break
                    body.append(line)
                else:
                    raise DockerfileError(instruction.line, f"the heredoc {heredoc.group(4)} is not closed")
                instruction.heredocs.append(Heredoc(heredoc.group(4), not heredoc.group(3), first_line, body))
                instruction.end_line = index
        if name in JSON_INSTRUCTIONS:
            _take_json(instruction)
        instructions.append(instruction)
    dockerfile = Dockerfile(instructions, escape)
    if not dockerfile.stages:
        raise DockerfileError(1, "no FROM instruction")
    return dockerfile


def _take_flags(instruction):
    """Move --name=value from the start of the text into flags."""
    while instruction.pieces:
        line, text = instruction.pieces[0]
        text = text.lstrip()
        if not text:
            instruction.pieces.pop(0)
            continue
        match = FLAG.match(text)
        if not match or instruction.name in ("CMD", "ENTRYPOINT", "LABEL", "ENV", "ARG"):
            return
        instruction.flags.append((match.group(1), _unquoted(match.group(2) or "")))
        instruction.pieces[0] = (line, text[match.end():])


def _take_json(instruction):
    text = instruction.text
    if instruction.name == "HEALTHCHECK":
        match = re.match(r"CMD\s+", text)
        text = text[match.end():] if match else ""
    if text.startswith("["):
        try:
            value = json.loads(text)
        except ValueError:
            return
        if isinstance(value, list) and all(isinstance(item, str) for item in value):
            instruction.arguments = value


class DockerIgnore:
    """Patterns of a .dockerignore: the last pattern that matches decides, "!" brings a path back."""

    def __init__(self, patterns):
        self.patterns = patterns   # [(line, is_exception, compiled)]

    def decision(self, path):
        """(line of the pattern that decides, the path is excluded); (0, False) when no pattern matches."""
        parts = path.strip("/").split("/")
        parents = ["/".join(parts[:count]) for count in range(1, len(parts) + 1)]
        line, excluded = 0, False
        for pattern_line, is_exception, pattern in self.patterns:
            if any(pattern.fullmatch(parent) for parent in parents):
                line, excluded = pattern_line, not is_exception
        return line, excluded

    def excludes(self, path):
        return self.decision(path)[1]


def read_dockerignore(text):
    patterns = []
    for number, line in enumerate(text.removeprefix("\ufeff").splitlines(), 1):
        if line.startswith("#") or not line.strip():
            continue
        pattern = line.strip()
        is_exception = pattern.startswith("!")
        pattern = re.sub(r"/{2,}", "/", pattern.lstrip("!").strip()).removeprefix("./").strip("/")
        if pattern in ("", "."):
            if pattern == "." or is_exception:
                continue
            continue
        patterns.append((number, is_exception, re.compile(ignore_pattern(pattern))))
    return DockerIgnore(patterns)


def character_class(text):
    """The regular expression of the inside of [...]: a range with the wrong order names nothing, [user-id] is not an error."""
    negated = text[:1] in ("!", "^")
    rest = text[1:] if negated else text
    parts = []
    while rest:
        if len(rest) > 2 and rest[1] == "-":
            if rest[0] <= rest[2]:
                parts.append(f"{re.escape(rest[0])}-{re.escape(rest[2])}")
            rest = rest[3:]
        else:
            parts.append(re.escape(rest[0]))
            rest = rest[1:]
    if not parts:
        return "[^/]" if negated else "(?!)"
    return f"[{'^/' if negated else ''}{''.join(parts)}]"


def ignore_pattern(pattern):
    """The rules of Go filepath.Match plus ** (any number of folders)."""
    result = []
    position = 0
    while position < len(pattern):
        character = pattern[position]
        if pattern.startswith("**/", position):
            result.append("(?:.*/)?")
            position += 3
            continue
        if pattern.startswith("**", position):
            result.append(".*")
            position += 2
            continue
        if character == "*":
            result.append("[^/]*")
        elif character == "?":
            result.append("[^/]")
        elif character == "[" and "]" in pattern[position + 2:]:
            end = pattern.index("]", position + 2)
            result.append(character_class(pattern[position + 1:end]))
            position = end
        elif character == "\\" and position + 1 < len(pattern):
            position += 1
            result.append(re.escape(pattern[position]))
        else:
            result.append(re.escape(character))
        position += 1
    return "".join(result)
