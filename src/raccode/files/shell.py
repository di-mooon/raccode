"""Shell reader of review_checks: the commands of a script, of a RUN instruction and of a CI step.
Python 3.10+, standard library only.

    from raccode.files.shell import read_shell
    script = read_shell(text, first_line=12)
    script.commands      # simple commands in the order of the text, those inside $( ) included

It splits the text into simple commands with their words, assignments, redirects, the operator before and after, and
the blocks (if, for, while, until, case, function, subshell, substitution) around them. It does not run or expand
anything: a word that contains an expansion has static = False.
"""
import functools
import re

SCRIPTS_KEPT = 4096
OPERATORS = ("&&", "||", ";;&", ";;", ";&", "|&", ";", "|", "&", "\n")
REDIRECT = re.compile(r"(\d*|&)(<<<|<<-|<<|<>|>>|>\||>&|<&|&>>|&>|>|<)")
ASSIGNMENT = re.compile(r"([A-Za-z_]\w*)(\[[^\]]*\])?(\+?=)")
VARIABLE = re.compile(r"\$(?:([A-Za-z_]\w*)|\{([#!]?)([A-Za-z_]\w*)([^}]*)\})")
OPENING_WORDS = {"if": "if", "while": "while", "until": "until", "for": "for", "select": "for", "case": "case"}
CLOSING_WORDS = {"fi": "if", "done": "loop", "esac": "case"}
MIDDLE_WORDS = ("then", "else", "elif", "do")
LOOPS = ("while", "until", "for")
HEREDOC_START = re.compile(r"<<(-?)(?!<)[ \t]*(['\"]?)([\w.-]+)\2")
WORD_END = " \t\n;|&()<>"


class Word:
    """raw: as written; text: without quotes; static: no variable, substitution or CI expression in it;
    glob: an unquoted * or ? the shell expands; quoted: some part is in quotes."""

    __slots__ = ("raw", "text", "line", "static", "glob", "quoted")

    def __init__(self, raw, text, line, static, glob, quoted):
        self.raw = raw
        self.text = text
        self.line = line
        self.static = static
        self.glob = glob
        self.quoted = quoted

    def __repr__(self):
        return f"Word({self.raw!r})"


class Block:
    """An open compound command: kind if, while, until, for, case, function, subshell, group, substitution.
    part: condition or body of an if and of a loop."""

    __slots__ = ("kind", "line", "part", "branch", "name", "end_line", "words", "closing")

    def __init__(self, kind, line, part="body", name=""):
        self.kind = kind
        self.line = line
        self.part = part
        self.branch = 0
        self.name = name
        self.end_line = 0
        self.words = []
        self.closing = "}"

    def __repr__(self):
        return f"Block({self.kind}, {self.line})"


class Command:
    """One simple command. before / after: the operator on each side ("" at the start of the text)."""

    __slots__ = ("words", "assignments", "redirects", "line", "end_line", "before", "after", "blocks", "parts",
                 "negated", "heredocs", "parent")

    def __init__(self, line, before, blocks, parts):
        self.words = []
        self.assignments = []   # (name, Word of the value)
        self.redirects = []     # (operator, Word)
        self.heredocs = []      # Heredoc
        self.line = line
        self.end_line = line
        self.before = before
        self.after = ""
        self.blocks = blocks    # tuple of Block, the outer one first
        self.parts = parts      # the part ("condition", "body") of each block this command is in
        self.negated = False
        self.parent = None      # the command whose word holds the $( ) this command is in

    @property
    def name(self):
        return self.words[0].text if self.words and self.words[0].static else ""

    @property
    def arguments(self):
        return self.words[1:]

    def texts(self):
        return [word.text for word in self.words]

    def in_condition(self):
        """The status of the command is read: `if cmd`, `while cmd`, `cmd && x`, `cmd || x`, `! cmd`."""
        return (self.negated or self.after in ("&&", "||")
                or any(part == "condition" for part in self.parts))

    def inside(self, *kinds):
        return any(block.kind in kinds for block in self.blocks)

    def __repr__(self):
        return f"Command({self.line}: {' '.join(word.raw for word in self.words)})"


class Heredoc:
    __slots__ = ("delimiter", "expands", "first_line", "lines")

    def __init__(self, delimiter, expands, first_line, lines):
        self.delimiter = delimiter
        self.expands = expands
        self.first_line = first_line
        self.lines = lines


class Script:
    def __init__(self, commands, blocks, is_complete, text, first_line):
        self.commands = commands
        self.blocks = blocks
        self.is_complete = is_complete   # False: a quote or a block is not closed, the end of the text is a guess
        self.text = text
        self.first_line = first_line

    def functions(self):
        return {block.name for block in self.blocks if block.kind == "function"}

    def assigned_names(self):
        """Names the script gives a value: assignments, read, for, export, local, declare, printf -v, mapfile."""
        names = set()
        for command in self.commands:
            names.update(name for name, _value in command.assignments)
            names.update(names_set_by_command(command))
        for block in self.blocks:
            if block.kind == "for" and block.name:
                names.add(block.name)
        return names


def names_set_by_command(command):
    texts = command.texts()
    if not texts:
        return set()
    name = texts[0]
    if name in ("export", "local", "declare", "typeset", "readonly"):
        return {match.group(1) for text in texts[1:] for match in [ASSIGNMENT.match(text)] if match}
    if name in ("read", "mapfile", "readarray", "getopts"):
        return {text for text in texts[1:] if re.fullmatch(r"[A-Za-z_]\w*", text)}
    if name == "printf" and texts[1:2] == ["-v"]:
        return set(texts[2:3])
    return set()


# [ -f x ] || exit 1: the script names a file it cannot work without
STOPS_WITHOUT_IT = r"[^\n;]*\|\|\s*(?:(?:exit|return)\s+[1-9]|die|fail|error|\{[^}]*\b(?:exit|return)\s+[1-9])"
TIMED_COMMAND = re.compile(r"[ \t]*(?:\w+[ \t]+)?\{|[ \t]*[A-Za-z_./]\S*")
CASE_START = re.compile(r"case\s+(?:\"[^\"\n]*\"|'[^'\n]*'|[^\s\"';])+\s+in\b")   # one character a round: a word a round would be split in every possible way
CASE_END = re.compile(r"esac\b")


def end_of_quote(text, start, has_escapes):
    """The position of the quote that closes the one at start, -1 without one."""
    end = start + 1
    while end < len(text) and text[end] != text[start]:
        end += 2 if text[end] == "\\" and has_escapes else 1
    return end if end < len(text) else -1


def variables_in(raw):
    """(name, operator after the name) of every variable the shell expands in the text: single quotes are skipped.
    ${NAME:-default} gives ("NAME", ":-default"), $NAME gives ("NAME", "")."""
    found = []
    position = 0
    in_double = False
    while position < len(raw):
        character = raw[position]
        if character == "\\":
            position += 2
            continue
        if character == '"':
            in_double = not in_double
        elif character == "'" and not in_double:
            end = end_of_quote(raw, position, raw[position - 1:position] == "$")
            if end < 0:
                return found
            position = end + 1
            continue
        elif raw.startswith("${{", position):
            end = raw.find("}}", position)
            position = end + 2 if end >= 0 else len(raw)
            continue
        elif character == "$":
            match = VARIABLE.match(raw, position)
            if match:
                rest = match.group(4) or ""
                found.append((match.group(1) or match.group(3), rest))
                found.extend(variables_in(rest))
                position = match.end()
                continue
        position += 1
    return found


@functools.lru_cache(maxsize=SCRIPTS_KEPT)
def read_shell(text, first_line=1):
    """The commands of the text; first_line: the number of its first line in the file. Nobody changes a Script: the rules read the same one for
    the branch and for its base."""
    reader = _Reader(text, first_line)
    reader.read()
    return Script(reader.commands, reader.all_blocks, reader.is_complete and not reader.blocks, text, first_line)


class _Reader:
    def __init__(self, text, first_line, blocks=(), parent=None):
        self.text = text
        self.position = 0
        self.line = first_line
        self.commands = []
        self.blocks = list(blocks)
        self.outer = len(self.blocks)
        self.all_blocks = []
        self.is_complete = True
        self.pending_heredocs = []
        self.parent = parent
        self.command = None
        self.before = ""
        self.case_pattern = False
        self.negated = False
        self.in_header = False

    # -- commands ------------------------------------------------------------------------------------------------------

    def read(self):
        text = self.text
        while self.position < len(text):
            character = text[self.position]
            if character in " \t\r":
                self.position += 1
            elif text.startswith("\\\n", self.position):
                self.position += 2
                self.line += 1
            elif text.startswith("\\\r\n", self.position):
                self.position += 3
                self.line += 1
            elif character == "#" and self.at_word_start():
                end = text.find("\n", self.position)
                self.position = end if end >= 0 else len(text)
            elif self.case_pattern and character != "\n":
                self.read_case_pattern()
            elif self.read_operator():
                continue
            elif character == "(":
                self.open_parenthesis()
            elif character == ")":
                self.position += 1
                self.end_command(")")
                self.close_block("subshell", "function)")
            elif text.startswith(("<(", ">("), self.position):   # process substitution is a word
                self.take_word(self.read_word())
            elif self.read_redirect():
                continue
            else:
                self.take_word(self.read_word())
        self.end_command("")
        if len(self.blocks) > self.outer:
            self.is_complete = False

    def at_word_start(self):
        return self.position == 0 or self.text[self.position - 1] in " \t\n;|&()"

    def read_operator(self):
        for operator in OPERATORS:
            if self.text.startswith(operator, self.position):
                if operator == "&" and self.text.startswith("&>", self.position):
                    return False
                self.position += len(operator)
                self.end_command(operator)
                if operator == "\n":
                    self.line += 1
                    if self.pending_heredocs:
                        self.read_heredocs()
                if operator in (";;", ";&", ";;&") and self.blocks and self.blocks[-1].kind == "case":
                    self.case_pattern = True
                    self.blocks[-1].branch += 1
                return True
        return False

    def end_command(self, operator):
        command = self.command
        self.command = None
        if command is not None and (command.words or command.assignments or command.redirects):
            command.after = operator if operator != "\n" else ";"
            command.end_line = self.line
            self.commands.append(command)
            self.before = command.after
        elif operator not in ("\n", ""):
            self.before = operator
        elif operator == "\n" and self.before not in ("&&", "||", "|", "|&"):
            self.before = ";"
        self.negated = False if operator else self.negated

    def current(self):
        if self.command is None:
            self.command = Command(self.line, self.before, tuple(self.blocks), tuple(b.part for b in self.blocks))
            self.command.parent = self.parent
            self.command.negated = self.negated
        return self.command

    def take_word(self, word):
        if self.command is None and self.take_keyword(word):
            return
        command = self.current()
        if not command.words:
            match = ASSIGNMENT.match(word.raw)
            if match:
                command.assignments.append((match.group(1), self.value_of(word, match.end())))
                return
        command.words.append(word)
        if len(command.words) == 1 and self.text.startswith("()", self.after_spaces()):
            self.command = None
            self.position = self.after_spaces() + 2
            self.open_block("function", name=word.text)
            self.function_body_follows()

    @staticmethod
    def value_of(word, start):
        raw = word.raw[start:]
        text = word.text[start:] if word.text[:start] == word.raw[:start] else raw
        return Word(raw, text, word.line, word.static, word.glob, word.quoted)

    def after_spaces(self):
        position = self.position
        while position < len(self.text) and self.text[position] in " \t":
            position += 1
        return position

    def function_body_follows(self):
        """name() { ...: the brace belongs to the function, no block of its own."""
        match = re.compile(r"[ \t\r\n]*[{(]").match(self.text, self.position)
        if match:
            self.line += match.group().count("\n")
            self.position = match.end()
            self.blocks[-1].closing = ")" if match.group()[-1] == "(" else "}"

    # -- blocks --------------------------------------------------------------------------------------------------------

    def open_block(self, kind, part="body", name=""):
        block = Block(kind, self.line, part, name)
        self.blocks.append(block)
        self.all_blocks.append(block)
        self.before = kind
        return block

    def close_block(self, *kinds):
        for index in range(len(self.blocks) - 1, self.outer - 1, -1):
            block = self.blocks[index]
            if (block.kind + block.closing.strip("}") if block.kind == "function" else block.kind) in kinds:
                for block in self.blocks[index:]:
                    block.end_line = self.line
                del self.blocks[index:]
                self.before = ";"
                return True
        self.is_complete = False
        return False

    def take_keyword(self, word):
        """The word opens, divides or closes a compound command."""
        raw = word.raw
        if raw == "!":
            self.negated = True
            return True
        if raw in ("time", "coproc"):   # time { ...; }, coproc NAME { ...; }: only the words of the shell, not the program time -v
            match = TIMED_COMMAND.match(self.text, self.position)
            if match and (raw == "time" or match.group().rstrip().endswith("{")):
                self.position = match.end() - len(match.group().split()[-1])
            return match is not None
        if raw == "function":
            self.position = self.after_spaces()
            name = self.read_word()
            match = re.compile(r"[ \t]*\(\)").match(self.text, self.position)
            if match:
                self.position = match.end()
            self.open_block("function", name=name.text)
            self.function_body_follows()
            return True
        if raw in OPENING_WORDS:
            kind = OPENING_WORDS[raw]
            block = self.open_block(kind, "condition" if kind in ("if", "while", "until") else "body")
            if kind in ("for", "case"):
                self.in_header = True
                self.read_header(block)
                self.in_header = False
            return True
        if raw in MIDDLE_WORDS and self.blocks:
            block = next((b for b in reversed(self.blocks) if b.kind in ("if",) + LOOPS), None)
            if block is not None:
                block.part = "condition" if raw == "elif" else "body"
                block.branch += raw in ("else", "elif")
                self.before = raw
                return True
        if raw in CLOSING_WORDS:
            kind = CLOSING_WORDS[raw]
            self.close_block(*(LOOPS if kind == "loop" else (kind,)))
            self.case_pattern = False
            return True
        if raw == "{":
            self.open_block("group")
            return True
        if raw == "}":
            self.close_block("group", "function")
            return True
        return False

    def read_header(self, block):
        """for NAME in words; / case word in"""
        while self.position < len(self.text) and self.text[self.position] not in ";\n":
            if self.text[self.position] in " \t":
                self.position += 1
                continue
            if self.text.startswith("((", self.position):
                end = self.text.find("))", self.position)
                self.position = end + 2 if end >= 0 else len(self.text)
                continue
            before = self.position
            word = self.read_word()
            if self.position == before:
                self.position += 1
                continue
            if block.kind == "case" and word.raw == "in":
                self.case_pattern = True
                return
            block.words.append(word)
        if block.kind == "for" and block.words:
            block.name = block.words[0].text
            block.words = block.words[2:] if len(block.words) > 1 and block.words[1].raw == "in" else []

    def read_case_pattern(self):
        """The pattern of a case branch up to its ), or esac."""
        match = re.compile(r"esac\b").match(self.text, self.position)
        if match:
            self.position = match.end()
            self.case_pattern = False
            self.close_block("case")
            return
        if self.text[self.position] == "(":
            self.position += 1
        while self.position < len(self.text) and self.text[self.position] not in ")\n":
            before = self.position
            if self.text[self.position] in " \t|":
                self.position += 1
                continue
            self.in_header = True
            self.read_word()
            self.in_header = False
            if self.position == before:
                self.position += 1
        if self.position < len(self.text) and self.text[self.position] == ")":
            self.position += 1
            self.case_pattern = False
            self.before = ";"

    def open_parenthesis(self):
        if self.text.startswith("((", self.position) and self.command is None:
            start, line, was_complete = self.position, self.line, self.is_complete
            raw = self.read_group("(", ")")
            if raw.endswith("))"):
                self.current().words.append(Word(raw, raw, line, "$" not in raw, False, False))
                return
            self.position, self.line, self.is_complete = start, line, was_complete
        self.position += 1
        self.end_command("(")
        self.open_block("subshell")

    # -- words ---------------------------------------------------------------------------------------------------------

    def read_redirect(self):
        match = REDIRECT.match(self.text, self.position)
        if not match:
            return False
        operator = match.group()
        self.position = match.end()
        while self.position < len(self.text) and self.text[self.position] in " \t":
            self.position += 1
        word = self.read_word()
        command = self.current()
        command.redirects.append((operator, word))
        if operator.lstrip("0123456789") in ("<<", "<<-"):
            self.pending_heredocs.append((command, word, operator.endswith("-")))
        return True

    def read_heredocs(self):
        for command, word, strips_tabs in self.pending_heredocs:
            lines = []
            first_line = self.line
            closed = False
            while self.position < len(self.text):
                end = self.text.find("\n", self.position)
                end = len(self.text) if end < 0 else end
                line = self.text[self.position:end].rstrip("\r")
                self.position = min(end + 1, len(self.text))
                self.line += 1
                if (line.lstrip("\t") if strips_tabs else line) == word.text:
                    closed = True
                    break
                lines.append(line)
            self.is_complete = self.is_complete and closed
            command.heredocs.append(Heredoc(word.text, not word.quoted and "\\" not in word.raw, first_line, lines))
        self.pending_heredocs = []

    def read_word(self):
        text = self.text
        start = self.position
        line = self.line
        parts = []
        static = True
        glob = quoted = False
        while self.position < len(text):
            character = text[self.position]
            if character == "\\":
                if text.startswith("\\\n", self.position) or text.startswith("\\\r\n", self.position):
                    self.position += 2 if text[self.position + 1] == "\n" else 3
                    self.line += 1
                    continue
                parts.append(text[self.position + 1:self.position + 2])
                self.position += 2
            elif character == "'" or text.startswith("$'", self.position):
                is_escaped = character == "$"   # $'it\'s'
                self.position += is_escaped
                end = end_of_quote(text, self.position, is_escaped)
                if end < 0:
                    self.is_complete = False
                    end = len(text)
                parts.append(text[self.position + 1:end])
                self.line += text.count("\n", self.position, end)
                self.position = min(end + 1, len(text))
                quoted = True
            elif character == '"':
                quoted = True
                static = self.read_double_quoted(parts) and static
            elif character in "$`":
                static = self.read_expansion(parts) and static
            elif character in WORD_END:
                if character in "<>" and text.startswith("(", self.position + 1):   # process substitution <(...)
                    self.position += 1
                    line_inside = self.line
                    inner = self.read_group("(", ")")
                    parts.append(character + inner)
                    self.nested(inner[1:-1], line_inside)
                    static = False
                    continue
                if character == "(" and parts and parts[-1:] == ["="]:   # NAME=( array )
                    parts.append(self.read_group("(", ")"))
                    continue
                if character == "(" and parts and parts[-1] in "?*+@!" and self.position > start:   # extglob
                    parts.append(self.read_group("(", ")"))
                    glob = True
                    continue
                break
            else:
                glob = glob or character in "*?"
                parts.append(character)
                self.position += 1
        if self.position == start and self.position < len(text) and text[self.position] in "()":
            self.position += 1
        raw = text[start:self.position].replace("\\\r\n", "").replace("\\\n", "")
        return Word(raw, "".join(parts), line, static, glob, quoted)

    def read_double_quoted(self, parts):
        text = self.text
        self.position += 1
        static = True
        while self.position < len(text):
            character = text[self.position]
            if character == '"':
                self.position += 1
                return static
            if character == "\\":
                if text[self.position + 1:self.position + 2] == "\n":
                    self.line += 1
                elif text[self.position + 1:self.position + 2] in '"\\$`':
                    parts.append(text[self.position + 1:self.position + 2])
                else:
                    parts.append(text[self.position:self.position + 2])
                self.position += 2
            elif character in "$`":
                static = self.read_expansion(parts) and static
            else:
                self.line += character == "\n"
                parts.append(character)
                self.position += 1
        self.is_complete = False
        return static

    def read_expansion(self, parts):
        """$NAME, ${...}, $(...), $((...)), `...`, ${{ ... }}; False when it expands to something."""
        text = self.text
        start = self.position
        if text.startswith("${{", start):
            end = text.find("}}", start)
            self.position = end + 2 if end >= 0 else len(text)
        elif text.startswith("$((", start):
            self.position += 1
            self.read_group("(", ")")
        elif text.startswith("$(", start):
            self.position += 1
            line = self.line
            inner = self.read_group("(", ")")
            self.nested(inner[1:-1], line)
        elif text.startswith("${", start):
            self.position += 1
            line = self.line
            inner = self.read_group("{", "}")
            if "$(" in inner or "`" in inner:
                self.read_default(inner, line)
        elif text[start] == "`":
            end = start + 1
            while end < len(text) and text[end] != "`":
                end += 2 if text[end] == "\\" else 1
            self.is_complete = self.is_complete and end < len(text)
            line = self.line
            self.line += text.count("\n", start, end)
            self.position = min(end + 1, len(text))
            self.nested(text[start + 1:end], line)
        else:
            match = re.compile(r"\$([A-Za-z_]\w*|[0-9@*#?$!-])").match(text, start)
            if not match:
                parts.append("$")
                self.position += 1
                return True
            self.position = match.end()
        parts.append(text[start:self.position])
        return False

    def read_default(self, inner, line):
        """${NAME:-$(command)}: the commands inside the braces run too."""
        reader = _Reader(inner, line, self.blocks)
        reader.command = self.command if self.in_header else self.current()
        position = 0
        while (match := re.compile(r"\\.|[$`]", re.DOTALL).search(inner, position)) is not None:
            position = match.end()
            if match.group() in "$`":
                reader.position, reader.line = match.start(), line + inner.count("\n", 0, match.start())
                reader.read_expansion([])
                position = max(position, reader.position)
        self.commands.extend(reader.commands)
        self.all_blocks.extend(reader.all_blocks)

    def nested(self, inner, line):
        parent = self.command if self.in_header else self.current()
        block = Block("substitution", line)
        reader = _Reader(inner, line, self.blocks + [block], parent)
        reader.outer = len(reader.blocks)
        reader.read()
        self.commands.extend(reader.commands)
        self.all_blocks.append(block)
        self.all_blocks.extend(reader.all_blocks)

    def skip_heredocs(self, heredocs):
        """Move from the line break behind the command over the bodies of its heredocs."""
        for match in heredocs:
            while self.position < len(self.text):
                self.line += 1
                end = self.text.find("\n", self.position + 1)
                end = len(self.text) if end < 0 else end
                body_line = self.text[self.position + 1:end].rstrip("\r")
                self.position = end
                if (body_line.lstrip("\t") if match.group(1) else body_line) == match.group(3):
                    break

    def read_group(self, opening, closing):
        """Text from the opening bracket to its closing one, quotes and nested brackets inside are skipped."""
        text = self.text
        start = self.position
        depth = 0
        heredocs = []
        cases = []   # the depth of each case that is open: the ) of its patterns closes nothing
        while self.position < len(text):
            character = text[self.position]
            if opening == "(" and character in "ce" and text[self.position - 1] in " \t\n;|&(" and text[start:start + 2] != "((":
                match = CASE_START.match(text, self.position) or cases and CASE_END.match(text, self.position)
                if match:
                    if character == "c":
                        cases.append(depth)
                    else:
                        cases.pop()
                    self.line += match.group().count("\n")
                    self.position = match.end()
                    continue
            if character == closing and cases and cases[-1] == depth:
                self.position += 1
                continue
            if character == "\\":
                self.line += text[self.position + 1:self.position + 2] == "\n"
                self.position += 2
                continue
            if character == "<" and opening == "(" and text[start:start + 2] != "((":
                match = HEREDOC_START.match(text, self.position)
                if match:
                    heredocs.append(match)
                    self.position = match.end()
                    continue
            if character == "\n" and heredocs:
                self.skip_heredocs(heredocs)
                heredocs = []
                continue
            if character in "'\"" and not (character == "'" and opening == "{"):
                end = end_of_quote(text, self.position, character == '"' or text[self.position - 1] == "$")
                end = len(text) if end < 0 else end
                self.line += text.count("\n", self.position, min(end, len(text)))
                self.position = end + 1
                continue
            if character == "#" and opening == "(" and text[self.position - 1] in " \t\n" and text[start:start + 2] != "((":
                end = text.find("\n", self.position)
                self.position = end if end >= 0 else len(text)
                continue
            self.line += character == "\n"
            depth += (character == opening) - (character == closing)
            self.position += 1
            if depth == 0:
                return text[start:self.position]
        self.position = min(self.position, len(text))
        self.is_complete = False
        return text[start:self.position]
