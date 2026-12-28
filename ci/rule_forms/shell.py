"""The curl call of a shell script written in other ways and repaired.

A call is cut into words; the spelling of the options, their order around the address and the lines may change, nothing
else. Every changed call is read again: the same options with the same values have to come out (same_call). A script of a
project is never run; "bash -n" reads the result where bash is there."""
import re
import shutil
import subprocess
from collections import namedtuple

from rule_forms.case import Variant
from rule_forms.source import NotApplicable, need

Word = namedtuple("Word", "start end text")
LONG = {"f": "--fail", "s": "--silent", "S": "--show-error", "L": "--location", "o": "--output", "O": "--remote-name", "X": "--request",
        "H": "--header", "d": "--data", "u": "--user", "k": "--insecure", "i": "--include", "I": "--head", "w": "--write-out", "v": "--verbose",
        "A": "--user-agent", "F": "--form", "T": "--upload-file", "m": "--max-time", "b": "--cookie", "c": "--cookie-jar"}
SHORT = {name: letter for letter, name in LONG.items()}
WITH_VALUE = set("oXHduwAFTmbc")
LONG_WITH_VALUE = {LONG[letter] for letter in WITH_VALUE} | {
    "--retry", "--retry-delay", "--retry-max-time", "--connect-timeout", "--data-raw", "--data-binary", "--data-urlencode", "--url", "--cacert",
    "--cert", "--key", "--proxy", "--resolve", "--range", "--max-redirs", "--limit-rate", "--oauth2-bearer", "--unix-socket", "--json"}
CURL = re.compile(r"(?<![\w./$-])curl(?=[ \t])")
REDIRECT = re.compile(r"\d*(?:>>|>|<)(?:&\d|&-)?")


def closing(text, position):
    """The place behind a quoted text, "$(...)" or "${...}" that starts at the position."""
    if text[position] == "'":
        return text.index("'", position + 1) + 1
    if text[position] == '"':
        position += 1
        while text[position] != '"':
            position = closing(text, position) if text.startswith(("$(", "${"), position) else position + (2 if text[position] == "\\" else 1)
        return position + 1
    ends = {"(": ")", "{": "}"}[text[position + 1]]
    position += 2
    while text[position] != ends:
        is_nested = text[position] in "'\"" or text.startswith(("$(", "${"), position)
        position = closing(text, position) if is_nested else position + (2 if text[position] == "\\" else 1)
    return position + 1


def words_of(text, position):
    """The words of a simple command, its own word first; it ends at an unquoted | & ; ) or at the end of the line."""
    words, start = [], None
    while True:
        letter = text[position:position + 1]
        is_break = text.startswith("\\\n", position)
        is_joined = letter == "&" and position and text[position - 1] in "<>"   # 2>&1
        if letter in ("", " ", "\t", "\n", "|", ";", ")", "&") and not is_joined or is_break:
            if start is not None:
                words.append(Word(start, position, text[start:position]))
                start = None
            if is_break:
                position += 2
            elif letter in (" ", "\t"):
                position += 1
            else:
                return words
            continue
        start = position if start is None else start
        if letter in "'\"" or text.startswith(("$(", "${"), position):
            position = closing(text, position)
        elif letter == "`":
            raise NotApplicable
        else:
            position += 2 if letter == "\\" else 1


def options_of(words):
    """[(first index, index behind, long name, value or None)] of the words behind "curl"; an address has the name ""."""
    found, index = [], 1
    while index < len(words):
        text, start = words[index].text, index
        index += 1
        if REDIRECT.match(text):
            index += bool(REDIRECT.fullmatch(text)) and "&" not in text
            found.append((start, index, "redirect", " ".join(word.text for word in words[start:index])))
        elif text.startswith("--"):
            value = None
            if text in LONG_WITH_VALUE:
                need(index < len(words))
                value, index = words[index].text, index + 1
            found.append((start, index, text, value))
        elif re.fullmatch(r"-[a-zA-Z].*", text, re.S):
            position = 1
            while position < len(text):
                letter = text[position]
                need(letter in LONG)
                position += 1
                if letter in WITH_VALUE:
                    value = text[position:]
                    if not value:
                        need(index < len(words))
                        value, index = words[index].text, index + 1
                    found.append((start, index, LONG[letter], value))
                    break
                found.append((start, index, LONG[letter], None))
        else:
            found.append((start, index, "", text))
    return found


def same_call(first, second):
    """The same options with the same values, the same address, in any order of different options."""
    def meaning(words):
        return sorted((name, value or "") for _, _, name, value in options_of(words))
    return meaning(first) == meaning(second)


class ShellCase:
    """The curl call on the line of a finding."""
    said = ""

    def __init__(self, files, path, line):
        self.files, self.path, self.line, self.text = files, path, line, files[path]
        self.starts = [0] + [match.end() for match in re.finditer("\n", self.text)]
        need(0 < line <= len(self.starts))
        start = self.starts[line - 1]
        end = start
        while True:   # a line that ends with a backslash goes on
            end = self.text.find("\n", end)
            end = len(self.text) if end < 0 else end
            if end == len(self.text) or self.text[end - 1] != "\\":
                break
            end += 1
        match = CURL.search(self.text, start, end)
        need(match is not None)
        before = self.text[start:match.start()]
        need(before.count('"') % 2 == 0 or "$(" in before)   # the word in a quoted text runs nothing
        self.line_start, self.start = start, match.start()
        try:
            self.words = words_of(self.text, self.start)
            self.options = options_of(self.words)
        except (IndexError, ValueError):
            raise NotApplicable from None
        need(len(self.words) > 1)
        self.end = self.words[-1].end
        self.indent = re.match(r"[ \t]*", self.text[start:]).group(0)

    def variant(self, name, call, before="", is_same=True):
        """The call written anew; before: whole lines in front of the line of the call."""
        need("\n" not in self.text[self.line_start:self.start] or not before)
        if is_same:
            need(same_call(self.words, words_of(call, 0)))
        return self.whole(name, self.text[:self.line_start] + before + self.text[self.line_start:self.start] + call + self.text[self.end:],
                          self.line + before.count("\n"), call.count("\n"))

    def whole(self, name, text, line, more=0):
        need(text != self.text)
        if shutil.which("bash"):
            done = subprocess.run(["bash", "-n"], input=text, capture_output=True, text=True, encoding="utf-8")
            if done.returncode:
                raise SyntaxError("{}: {}".format(name, done.stderr[-200:]))
        return Variant(name, {self.path: text}, {self.path: set(range(line, line + more + 1))})

    def spelled(self, spell):
        """The call with every option written by spell(name, value) -> text; addresses and redirects stay."""
        return " ".join(["curl"] + [spell(name, value) if name.startswith("--") else value for _, _, name, value in self.options])


# ---------- the same call ----------

def with_value(name, value):
    return name if value is None else "{} {}".format(name, value)


def long_options(case):
    return case.variant("curl: long options", case.spelled(with_value))


def short_options(case):
    return case.variant("curl: short options", case.spelled(lambda name, value: with_value("-" + SHORT[name] if name in SHORT else name, value)))


def joined_flags(case):
    """-f -s -S -> -fsS"""
    flags = "".join(SHORT[name] for _, _, name, value in case.options if value is None and name in SHORT)
    need(len(flags) > 1)
    rest = [with_value(name, value) if name.startswith("--") else value for _, _, name, value in case.options if value is not None or name not in SHORT]
    return case.variant("curl: short flags in one word", " ".join(["curl", "-" + flags] + rest))


def one_option_a_line(case):
    parts = [case.text[case.words[first].start:case.words[last - 1].end] for first, last, _, _ in
             sorted({(first, last, "", "") for first, last, _, _ in case.options})]
    need(len(parts) > 1)
    return case.variant("curl: one option a line", ("curl " + " \\\n{}  ".format(case.indent).join(parts)))


def address_first(case):
    addresses = [value for _, _, name, value in case.options if name == ""]
    rest = [with_value(name, value) if name.startswith("--") else value for _, _, name, value in case.options if name != ""]
    need(len(addresses) == 1 and rest)
    return case.variant("curl: the address first", " ".join(["curl"] + addresses + rest))


def options_in_an_array(case):
    options = [with_value(name, value) for _, _, name, value in case.options if name.startswith("--")]
    rest = [value for _, _, name, value in case.options if not name.startswith("--")]
    need(options and "curl_options" not in case.text)
    return case.variant("curl: options in an array", " ".join(["curl", '"${curl_options[@]}"'] + rest),
                        "{}curl_options=({})\n".format(case.indent, " ".join(options)), False)


def address_in_a_variable(case):
    addresses = [(first, value) for first, _, name, value in case.options if name == ""]
    need(len(addresses) == 1 and "address" not in case.text and re.match(r"[\"']?(?:https?:|\$)", addresses[0][1]))
    word = case.words[addresses[0][0]]
    call = case.text[case.start:word.start] + '"$address"' + case.text[word.end:case.end]
    return case.variant("curl: the address in a variable", call, "{}address={}\n".format(case.indent, addresses[0][1]), False)


def without_aliases(case):
    return case.variant("curl: command curl", "command " + case.text[case.start:case.end], is_same=False)


def line_changed(name, pattern, new):
    """A line of the loop around the call written in another way."""
    def change(case):
        found = [match for match in re.finditer(pattern, case.text, re.M) if match.start() < case.start]
        need(found)
        text = case.text[:found[-1].start()] + found[-1].expand(new).replace("((_ = 1; _ ", "((number = 1; number ").replace("; _++", "; number++") \
            + case.text[found[-1].end():]
        return case.whole(name, text, case.line + new.count(r"\n"))
    change.__name__ = name
    return change


LOOP = r"^([ \t]*)for (\w+) in (?:\$\(seq (?:1 )?(\d+)\)|\{1\.\.(\d+)\});? *(?:\n[ \t]*)?do\b"
SAME = {
    "sh-long-options": long_options, "sh-short-options": short_options, "sh-joined-flags": joined_flags, "sh-lines": one_option_a_line,
    "sh-address-first": address_first, "sh-options-array": options_in_an_array, "sh-address-variable": address_in_a_variable,
    "sh-command": without_aliases,
    "sh-do-on-its-line": line_changed("loop: do on its own line", r"^([ \t]*)((?:for|while|until)\b[^\n]*[^\n; ]); *do$", r"\1\2\n\1do"),
    "sh-counting-loop": line_changed("loop: for ((...))", LOOP, r"\1for ((\2 = 1; \2 <= \3\4; \2++)); do"),
    "sh-while-colon": line_changed("loop: while :", r"\bwhile true\b", "while :"),
}


# ---------- the repairs ----------

def limited(name, option, before=""):
    def change(case):
        call = case.text[case.start:case.end]
        return case.variant(name, "curl {}{}".format(option, call[4:]), case.indent + before + "\n" if before else "", False)
    return change


def by_timeout(case):
    return case.variant("timeout 30 curl", "timeout 30 " + case.text[case.start:case.end], is_same=False)


def limit_in_the_array(case):
    variant = options_in_an_array(case)
    text = variant.files[case.path].replace("curl_options=(", "curl_options=(--max-time 30 ", 1)
    return case.whole("--max-time in the array of the options", text, case.line + 1)


def by_a_function(case):
    need("fetch" not in case.text and case.text.startswith("#!"))
    head = case.text.index("\n") + 1
    new = 'fetch() {\n  curl --max-time 30 "$@"\n}\n'
    text = case.text[:head] + new + case.text[head:case.start] + "fetch" + case.text[case.start + 4:]
    variant = case.whole("a function with --max-time", text, case.line + 3)
    variant.places[case.path].add(3)
    return variant


REPAIRS = {
    "SH_CURL_FLAGS/no-max-time": {
        "max_time": limited("--max-time 30", "--max-time 30"), "short": limited("-m 30", "-m 30"), "glued": limited("-m30", "-m30"),
        "variable": limited("--max-time from a variable", '--max-time "$limit"', "limit=30"),
        "timeout": by_timeout, "array": limit_in_the_array, "function": by_a_function},
    "SH_CURL_FLAGS/no-fail": {
        "fail": limited("--fail", "--fail"), "short": limited("-f", "-f"), "body": limited("--fail-with-body", "--fail-with-body")},
}
