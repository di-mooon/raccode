"""The curl calls of a shell script: which of them can hang forever, and which end with an error on an HTTP error.
Standard library only; the commands come from files/shell.py.

    calls = read_curl_calls(text)     # None when the script cannot be read (an open quote, an open block)
    calls.endless                     # {line}: --retry or a polling loop, and nothing limits the time of the attempt
    calls.failing                     # {line}: every curl of the line has --fail, also from an array or a variable
    calls.unread                      # {line}: a text inside the script (a manifest, a page) that is no shell
"""
import functools
import posixpath
import re
import shlex
from collections import namedtuple

from raccode.files.shell import read_shell

CurlCalls = namedtuple("CurlCalls", "endless failing unread")

SHELLS = frozenset(("sh", "bash", "dash", "zsh", "ksh", "ash"))
# commands that start the command after them, with their options that take a value
WRAPPERS = {"sudo": ("-u", "-g", "-h", "-p", "-C", "-r", "-t"), "doas": ("-u",), "command": (), "builtin": (), "exec": ("-a",), "time": ("-f", "-o"),
            "nohup": (), "env": ("-u", "-C"), "nice": ("-n",), "ionice": ("-c", "-n"), "stdbuf": ("-i", "-o", "-e"), "setsid": (),
            "sshpass": ("-p", "-f", "-d", "-P")}
TIMEOUTS = {"timeout": ("-k", "-s"), "gtimeout": ("-k", "-s")}
# options of ssh with a value: the host is the first word after them
SSH_VALUES = frozenset("BbcDEeFIiJLlmOopQRSWw")
CONTAINER_TOOLS = frozenset(("docker", "podman", "nerdctl", "docker-compose", "podman-compose", "kubectl", "oc"))
INSIDE_CONTAINER = SHELLS | {"curl"} | set(TIMEOUTS)
DECLARATIONS = frozenset(("local", "declare", "typeset", "readonly", "export"))
LOOPS = ("while", "until", "for")
VALUE_LETTERS = frozenset("AbcCdDeEFHKmoPQrtTuUwxXyYz")   # short options of curl with a value: -XPOST has no -P, -O, -S, -T
# long options without a value: the word after another long option is its value
LONG_FLAGS = frozenset(("--fail", "--fail-with-body", "--silent", "--show-error", "--location", "--location-trusted", "--insecure", "--compressed",
                        "--head", "--include", "--verbose", "--globoff", "--ipv4", "--ipv6", "--remote-name", "--remote-name-all",
                        "--remote-header-name", "--create-dirs", "--no-progress-meter", "--progress-bar", "--no-buffer", "--retry-connrefused",
                        "--retry-all-errors", "--http1.1", "--http2", "--http3", "--tlsv1.2", "--tlsv1.3", "--netrc", "--basic", "--digest",
                        "--anyauth", "--get", "--ssl-reqd", "--path-as-is", "--parallel", "--append"))
WHOLE_SUBSTITUTION = re.compile(r"(?:\$\(|`)\s*(\w+)\s*[)`]\Z")   # curl $(curl_opts) "$url"
WHOLE_VARIABLE = re.compile(r"\"?\$(?:([A-Za-z_]\w*|[@*1-9])|\{([A-Za-z_]\w*|[@*1-9])(\[[@*]\])?(?::?([-+=])([^}]*))?\})\"?\Z")
ALL_ARGUMENTS = re.compile(r"\$(?:[@*]|\{[@*](?::[^}]*)?\})")
SET_OR_EMPTY = re.compile(r"\$\{(\w+)(\[[@*]\]):?\+\"?\$\{\1\2\}\"?\}")   # ${args[@]+"${args[@]}"}: the array, for set -u
ASSIGNED = re.compile(r"([A-Za-z_]\w*)(\+?=)(.*)\Z", re.DOTALL)
# CURL_OPTS, EXTRA_ARGS, curlflags: a name that holds options. TARGET is no such name
OPTIONS_NAME = re.compile(r"(?:\A|_|curl)(?:opt|option|arg|argument|flag|param)s?(?:_|\d|\Z)", re.IGNORECASE)
# the loop looks after the process it waits for and ends when that dies; the health of a container says nothing about it
WATCHES = re.compile(r"\bkill\s+-0\b|\bps\s+-p\b|\bpgrep\b|\b(?:docker|podman)\s+(?:container\s+)?inspect\b.*\bState\b(?!\.Health)")
CONFIGURED = re.compile(r"(?:>|\btee\s).*\.curlrc\b")
UNKNOWN = "--unknown-options"   # stands for options nobody sees in the script
MAXIMUM_DEPTH = 5               # variables in variables, functions that call functions, scripts in scripts


class Call:
    """A command of the script or of a script inside it. outer: the call that starts the inner script; words: the program
    and its arguments without sudo, timeout and the like; is_limited: timeout stands before it; is_argument: a function
    of the script runs these words of the outer call (retry curl ...)."""

    __slots__ = ("command", "outer", "words", "is_limited", "is_wrapped", "is_argument")

    def __init__(self, command, outer, words=None):
        self.command = command
        self.outer = outer
        start, self.is_limited = program_of(command.words if words is None else words)
        self.words = (command.words if words is None else words)[start:]
        self.is_wrapped = start > 0
        self.is_argument = words is not None

    @property
    def name(self):
        return program_name(self.words[0].text) if self.words else ""

    @property
    def arguments(self):
        return self.words[1:]

    @property
    def function(self):
        return next((block.name for block in reversed(self.command.blocks) if block.kind == "function"), "")

    @property
    def text(self):
        return " ".join(word.text for word in self.words)

    def loops(self):
        """The loops that repeat the command, the outer one first: inside a function only its own ones."""
        blocks = self.command.blocks
        start = max((index for index, block in enumerate(blocks) if block.kind == "function"), default=0)
        found = [block for block in blocks[start:] if block.kind in LOOPS]
        is_header = self.command.parent is None and [block.kind for block in blocks[-2:]] == ["for", "substitution"]
        return found[:-1] if is_header else found   # for tag in $(curl ...): once


def program_name(text):
    """The name without its folder; an image curlimages/curl:8.5.0 runs curl."""
    name = posixpath.basename(text)
    return "curl" if name.startswith(("curl:", "curl@")) else name


def program_of(words):
    """(position of the program that runs, timeout limits it); the number of the words without a program."""
    position, is_limited = 0, False
    while position < len(words):
        name = posixpath.basename(words[position].text)
        if name in CONTAINER_TOOLS and any(word.text in ("exec", "run") for word in words[position:position + 6]):
            texts = [word.text for word in words]
            places = [texts.index("--", position) + 1] if "--" in texts[position:] else range(position + 2, len(words))   # kubectl exec pod -- curl
            inner = next((index for index in places if index < len(words) and program_name(texts[index]) in INSIDE_CONTAINER), None)
            if inner is None:
                return position, is_limited
            position = inner   # docker exec web curl ...
            continue
        takes_value = WRAPPERS.get(name) if name in WRAPPERS else TIMEOUTS.get(name)
        if takes_value is None:
            return position, is_limited
        position += 1
        if name == "command" and words[position:] and re.fullmatch(r"-p?[vV]", words[position].text):
            return len(words), is_limited   # it only asks for the program
        while position < len(words) and (words[position].text.startswith("-") or name == "env" and "=" in words[position].text):
            position += 2 if words[position].text in takes_value else 1
        if name in TIMEOUTS:
            is_limited = True
            position += 1   # the time
    return position, is_limited


def read_curl_calls(text):
    if "curl" not in text:
        return CurlCalls(set(), set(), set())
    text = text.replace("\r\n", "\n")
    script = read_shell(text)
    has_configuration = ".curlrc" in text and any(CONFIGURED.search(line) for line in text.split("\n") if ".curlrc" in line)
    return _Curl(script, has_configuration).result() if script.is_complete else None


class _Curl:
    def __init__(self, script, has_configuration):
        self.calls = []
        self.values = {}       # {name: [Word of a value]}
        self.read_names = set()   # names that read or a loop sets: addresses, files
        self.set_words = []    # set -- ...
        self.started = set()   # variables that hold a script something runs
        self.unread = set()
        self.known_options = {}
        self.add_script(script, None, 0)
        self.add_scripts_of_variables()
        self.functions = {}
        for call in self.calls:
            if call.function:
                self.functions.setdefault(call.function, []).append(call)
        self.callers = {}
        for call in self.calls:
            if call.name in self.functions:
                self.callers.setdefault(call.name, []).append(call)
        self.sleeping, self.watching = self.loops_that_sleep()
        self.is_configured = has_configuration and self.has_configured_limit()

    # -- reading -------------------------------------------------------------------------------------------------------

    def add_script(self, script, outer, depth):
        self.read_names.update(block.name for block in script.blocks if block.kind == "for" and block.name)
        for command in script.commands:
            call = Call(command, outer)
            self.calls.append(call)
            for name, value in command.assignments:
                self.values.setdefault(name, []).append(value)
            if call.name in DECLARATIONS:
                for word in call.arguments:
                    match = ASSIGNED.match(word.raw)
                    if match:
                        self.values.setdefault(match.group(1), []).append(Text(match.group(3), word.line))
            elif call.name == "read":
                self.read_names.update(word.text for word in call.arguments)
            elif call.name == "set" and any(word.text == "--" for word in call.arguments):
                self.set_words.extend(call.arguments[[word.text for word in call.arguments].index("--") + 1:])
            if depth < MAXIMUM_DEPTH:
                for text, line, is_run in self.inner_texts(call):
                    self.add_text(text, line, call if is_run else None, depth + 1)

    def add_text(self, text, line, outer, depth):
        if "curl" not in text and not (outer is not None and re.search(r"\w", text)):
            return
        inner = read_shell(text, line)
        if inner.is_complete:
            self.add_script(inner, outer, depth)
        elif "curl" in text:
            self.unread.update(range(line, line + text.count("\n") + 1))

    def inner_texts(self, call):
        """[(text, its line, this command runs it)]: bash -c '...', ssh host '...', eval '...', a here-document."""
        words = call.words
        texts = [word.text for word in words]
        command = call.command
        found = []
        shell = next((index for index, word in enumerate(texts) if posixpath.basename(word) in SHELLS), None)
        if call.name in ("su", "runuser") and "-c" in texts[:-1]:
            found.extend(self.texts_of(words[texts.index("-c") + 1]))
        elif shell is not None:
            position = command_text_position(texts, shell + 1)
            if position is not None:
                found.extend(self.texts_of(words[position]))
        elif call.name in ("ssh", "eval"):
            run = words[1:] if call.name == "eval" else remote_words(words)
            if len(run) == 1:
                found.extend(self.texts_of(run[0]))
            elif run:
                found.append((" ".join(word.text for word in run), run[0].line))
        found = [(text, line, True) for text, line in found]
        if call.name in ("echo", "printf") and writes_file(command):
            found.extend((word.text, word.line, False) for word in words[1:] if "\n" in word.text)
        is_shell = shell is not None or call.name == "ssh"
        is_printed = call.name == "cat" and not writes_file(command) and command.after != "|" and not command.inside("substitution")
        for document in () if is_printed else command.heredocs:
            text = "\n".join(document.lines)
            found.append((re.sub(r"\\([$`\\])", r"\1", text) if document.expands else text, document.first_line, is_shell))
        return found

    def texts_of(self, word):
        """[(text, line)] of the script in a word, also bash -c "$script" with the value the script gives the variable."""
        match = WHOLE_VARIABLE.match(word.raw)
        name = match and (match.group(1) or match.group(2))
        if not name:
            return [(word.text, word.line)]
        self.started.add(name)
        return [(unquoted(value.raw), value.line) for value in self.values.get(name, ())]

    def add_scripts_of_variables(self):
        """script='for ...': nothing here says who runs it."""
        for name, values in list(self.values.items()):
            for value in values:
                if name not in self.started and "\n" in value.raw and "curl" in value.raw and value.raw[0] in "\"'":
                    self.add_text(unquoted(value.raw), value.line, None, 1)

    # -- answer --------------------------------------------------------------------------------------------------------

    def result(self):
        endless, open_lines, lines = set(), set(), set()
        curls = list(self.curls())
        inside = [(call, words) for call, words in curls if call.function == "curl"]
        has_own_curl = bool(inside) and all(self.is_limited(call, words) for call, words in inside)   # curl() { command curl -m 5 "$@"; }
        has_own_fail = bool(inside) and all(has_fail(words) for _call, words in inside)
        for call, words in curls:
            is_own = call.function != "curl" and not call.is_wrapped
            if has_option(words, "V", ("--version", "--help")):
                continue
            line = call.words[0].line
            lines.add(line)
            if not has_fail(words) and not (has_own_fail and is_own):
                open_lines.add(line)
            if self.is_configured or has_own_curl and is_own or self.is_limited(call, words):
                continue
            is_given = has_all_arguments(call) and self.is_limited_by_callers(call, set())
            if not is_given and (does_retry(words) or self.is_polled(call, has_all_arguments(call), set())):
                endless.add(line)
        return CurlCalls(endless, lines - open_lines, self.unread)

    def curls(self):
        """(call, words curl gets): curl itself, $CURL with the value "curl -s", and retry curl ... when the function
        retry runs its arguments."""
        for call in self.calls:
            if call.name == "curl":
                yield call, self.options(call.arguments)
                continue
            match = WHOLE_VARIABLE.match(call.words[0].raw) if call.words else None
            if match:
                for value in self.values.get(match.group(1) or match.group(2), ()):
                    words = value_words(value.raw)
                    if words and (words[0].text == "curl" or re.fullmatch(r"\$\{\w+:?[-=]curl\}", words[0].text)):   # ${CURL:-curl}
                        yield call, self.options([*words[1:], *call.arguments])
            elif call.name in self.functions:
                position = next((index for index, word in enumerate(call.arguments) if word.text == "curl"), None)
                runners = [one for one in self.functions[call.name] if one.words and ALL_ARGUMENTS.search(one.words[0].raw)]
                if position is not None and any(not one.is_limited for one in runners):
                    for one in runners:
                        inner = Call(one.command, call, call.arguments[position:])
                        yield inner, self.options(inner.arguments)

    # -- limits --------------------------------------------------------------------------------------------------------

    @staticmethod
    def is_timed(call):
        while call is not None:
            if call.is_limited:
                return True
            call = call.outer
        return False

    def is_limited(self, call, words):
        return self.is_timed(call) or has_option(words, "mKy", ("--max-time", "--config", "--speed-time", UNKNOWN))

    def is_limited_by_callers(self, call, seen):
        """get() { curl -fsS "$@"; }: every caller gives the limit; for the script itself set -- or its user does."""
        if not call.function:
            return call.outer is None and (not self.set_words or self.is_limited(call, self.options(self.set_words)))
        callers = [one for one in self.callers.get(call.function, ()) if one.function not in seen]
        seen.add(call.function)
        return bool(callers) and all(
            self.is_limited(one, self.options(one.arguments)) or has_all_arguments(one) and self.is_limited_by_callers(one, seen)
            for one in callers)

    def has_configured_limit(self):
        """The script writes a .curlrc, and one of its commands prints max-time."""
        return any(re.search(r"(?:\A|\s|\\n)-{0,2}max-time\b", text) for call in self.calls if call.name != "curl"
                   for text in call.command.texts() + [line for document in call.command.heredocs for line in document.lines])

    # -- options -------------------------------------------------------------------------------------------------------

    def options(self, words, seen=()):
        """The words curl gets, with the values of the variables and arrays that stand alone in a word. A variable that
        holds no options stays in its place: it is the value of the option before it."""
        found = []
        for word in words:
            raw = SET_OR_EMPTY.sub(r"${\1\2}", word.raw)
            match = WHOLE_VARIABLE.match(raw)
            if match is None:
                substitution = WHOLE_SUBSTITUTION.match(raw)
                found.append(UNKNOWN if substitution and OPTIONS_NAME.search(substitution.group(1)) else word.text)
                continue
            given = split_words(match.group(5)) if match.group(4) is not None else []   # ${OPTS:---max-time 5}
            if seen:   # opts=${2:-"--max-time 5 -sf"}: $opts is split without its quotes
                given = [part for text in given for part in split_words(text)]
            is_one_word = raw.startswith('"') and match.group(3) is None and not seen   # "$url_param" cannot hold two options
            given += self.options_of_variable(match.group(1) or match.group(2), match.group(3) is not None, len(words) == 1, seen, is_one_word)
            found.extend(given or [word.text])
        return found

    def options_of_variable(self, name, is_array, is_alone, seen, is_one_word):
        """[] when the variable holds no options: an address, a file, a header."""
        if name in "@*":
            return self.options(self.set_words, (*seen, name)) if self.set_words and name not in seen else []
        values = self.values.get(name, ())
        if name in seen:   # OPTS="$OPTS -v"; without another value the first part comes from outside
            return [] if any(not names_itself(name, value) for value in values) else [UNKNOWN]
        if name in "123456789" or not values:
            # opts="$1", or a name nobody sets: the options come from outside. for arg in "$@" gives one address
            is_named = OPTIONS_NAME.search(name) is not None and not is_one_word and (is_array or name not in self.read_names)
            return [UNKNOWN] if is_named or is_alone and any(map(OPTIONS_NAME.search, seen)) else []
        key = (name, is_array)
        if key not in self.known_options or seen:
            found = []
            for value in values if len(seen) < MAXIMUM_DEPTH else ():
                inner = self.options(value_words(value.raw), (*seen, name))
                first = next((word for word in inner if not word.startswith("$")), "")   # more="$base -L"
                if is_array or OPTIONS_NAME.search(name) or first.startswith("-"):
                    found.extend(inner)
            if seen:
                return found
            self.known_options[key] = found
        return self.known_options[key]

    # -- loops ---------------------------------------------------------------------------------------------------------

    def loops_that_sleep(self):
        """(loops that sleep, loops that look after the process they wait for): the ids of their blocks."""
        sleeping, watching = set(), set()
        sleepers = {call.function for call in self.calls if call.name in ("sleep", "usleep") and call.function and not call.loops()} | {"sleep", "usleep"}
        watchers = {call.function for call in self.calls if call.function and WATCHES.search(call.text)}
        for call in self.calls:
            for names, pattern, blocks in ((sleepers, None, sleeping), (watchers, WATCHES, watching)):
                if call.name in names or pattern is not None and pattern.search(call.text):
                    one = call
                    while one is not None:   # the loop around bash -c '...; sleep 1'
                        blocks.update(id(block) for block in one.command.blocks if block.kind in LOOPS)
                        one = one.outer
        return sleeping, watching

    def is_polled(self, call, passes_arguments, seen):
        """The call runs again and again in a loop that sleeps, also through functions and inner scripts. seen: the
        functions this question has already looked at."""
        if self.is_timed(call):
            return False
        polling = [block for block in call.loops() if id(block) in self.sleeping]
        if polling:
            return id(polling[-1]) not in self.watching
        if call.is_argument:   # the other callers of retry have other words
            return self.is_polled(call.outer, False, seen)
        function = call.function
        if not function:
            return call.outer is not None and self.is_polled(call.outer, False, seen)
        if (function, passes_arguments) in seen:
            return False
        seen.add((function, passes_arguments))
        return any(self.is_polled(caller, passes_arguments and has_all_arguments(caller), seen) for caller in self.callers.get(function, ())
                   if caller.function != function
                   and not (passes_arguments and self.is_limited(caller, self.options(caller.arguments))))


class Text:
    """A word of a value without its command."""

    __slots__ = ("raw", "text", "line")

    def __init__(self, raw, line=0):
        self.raw = self.text = raw
        self.line = line


def command_text_position(texts, position):
    """bash -euo pipefail -c -- '...': the position of the text after the options; None without -c."""
    has_text = False
    while position < len(texts) and re.match(r"[-+]", texts[position]):
        option = texts[position]
        position += 1
        if option == "--":
            break
        if not option.startswith("--"):
            has_text = has_text or option.startswith("-") and "c" in option
            position += option[-1] in "oO"
    return position if has_text and position < len(texts) else None


def remote_words(words):
    """The command of ssh: what stands after the options and the host."""
    position = 1
    while position < len(words) and words[position].text.startswith("-"):
        position += 2 if words[position].text[-1] in SSH_VALUES and len(words[position].text) == 2 else 1
    return words[position + 1:]


def writes_file(command):
    return any(operator.endswith(">") or operator == ">|" for operator, word in command.redirects if word.text != "/dev/null")


def has_all_arguments(call):
    return any(ALL_ARGUMENTS.search(word.raw) for word in call.arguments)


def names_itself(name, value):
    return any(match and name in match.groups()[:2] for match in map(WHOLE_VARIABLE.match, (word.raw for word in value_words(value.raw))))


def unquoted(raw):
    if len(raw) > 1 and raw[0] == raw[-1] and raw[0] in "\"'":
        return raw[1:-1] if raw[0] == "'" else re.sub(r"\\([$`\"\\])", r"\1", raw[1:-1])
    return raw


@functools.lru_cache(maxsize=4096)
def value_words(raw):
    """The words of a value: the elements of (...), or the text in quotes split like the shell splits $NAME."""
    if raw.startswith("("):
        return tuple(word for command in own_commands(": " + raw[1:-1].replace("\n", "\n: ")) for word in command.words if word.raw != ":")
    text = raw[1:-1].replace('\\"', '"') if len(raw) > 1 and raw[0] == raw[-1] and raw[0] in "\"'" else raw
    if "$" in text or "`" in text:
        return tuple(word for command in own_commands(": " + text) for word in command.words[1:])
    return tuple(map(Text, split_words(text)))


def own_commands(text):
    """Without the commands inside $( ): their words are no words of the value."""
    return [command for command in read_shell(text).commands if command.parent is None and not command.inside("substitution")]


def split_words(text):
    try:
        return shlex.split(text)
    except ValueError:   # an open quote
        return text.split()


def does_retry(words):
    """--retry 5, not --retry 0."""
    return any(word.startswith("--retry=") and word != "--retry=0" or word == "--retry" and words[index + 1:index + 2] != ["0"]
               for index, word in enumerate(words))


def has_fail(words):
    return has_option(words, "f", ("--fail", "--fail-with-body"))


def has_option(words, letters, names):
    """One of the short letters or the long names is among the options."""
    position = 0
    while position < len(words):
        word = words[position]
        position += 1
        if word.startswith("--"):
            if word.split("=")[0] in names:
                return True
            if "=" not in word and word not in LONG_FLAGS and words[position:position + 1] == [UNKNOWN]:
                position += 1   # --data $PARAMS
        elif word.startswith("-"):
            for index, letter in enumerate(word[1:]):
                if letter in letters:
                    return True
                if letter in VALUE_LETTERS:
                    position += index == len(word) - 2   # its value is the next word
                    break
    return False
