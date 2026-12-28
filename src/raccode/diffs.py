"""The one reading of a "git diff -U0": hunks(text) for the lines that changed, path_of(text) for the name of a file in a head; and
plain_names(command, output) for the lists of names that other commands of git print.

git writes a name with a quote, a backslash or a control sign in quotes ("b/a \\"b\\".py"), ends one with a space by a tab, and a line of a file
may look like a head ("-- note" that was removed is "--- note"): the lines of a hunk are counted, never looked at."""
import re
from collections import namedtuple

HEAD = re.compile(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
# old_path: None for a new file, path: None for a removed one; removed and added: the texts of the lines without their sign
Hunk = namedtuple("Hunk", "old_path path old_first old_count first count removed added")
# the settings of a person change how git writes the names, and add the lines between two changes that stand close
PREFIXES = ("--src-prefix=a/", "--dst-prefix=b/", "--inter-hunk-context=0")

QUOTED = r'"(?:[^"\\]|\\.)*"'
WHOLE_LINE = re.compile("^" + QUOTED + "$", re.MULTILINE)
BEFORE_A_NUMBER = re.compile("^" + QUOTED + r"(?=:\d+:)", re.MULTILINE)


PART_OF_NAME = re.compile(r"\\([0-7]{3}|.)|[^\\]+", re.DOTALL)
SIGNS = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13}


def unquoted(text):
    """a "b".py of "a \\"b\\".py"; with core.quotepath git writes every byte of another alphabet as a number."""
    if not (len(text) > 1 and text.startswith('"') and text.endswith('"')):
        return text
    content = b""
    for part in PART_OF_NAME.finditer(text[1:-1]):
        sign = part.group(1)
        content += part.group().encode("utf-8", "replace") if sign is None else bytes([int(sign, 8) & 255]) if len(sign) == 3 \
            else bytes([SIGNS[sign]]) if sign in SIGNS else sign.encode("utf-8", "replace")
    return content.decode("utf-8", "replace")


def plain_names(command, output):
    """The output of git ls-files, git diff --name-only and git grep -l or -n without the quotes around a name; one with a line break stays as it is."""
    if not output.startswith('"') and '\n"' not in output or command[0] != "git":
        return output
    asked = [word for word in ("ls-files", "ls-tree", "grep", "diff") if word in command]
    options = command[command.index(asked[0]) + 1:] if asked else []
    options = options[:min(options.index(word) if word in options else len(options) for word in ("-e", "--"))]
    letters = {letter for option in options if re.fullmatch(r"-[A-Za-z]+", option) for letter in option}
    if "z" in letters or not asked or asked[0] == "diff" and "--name-only" not in options:
        return output
    pattern = WHOLE_LINE if asked[0] != "grep" or "l" in letters else BEFORE_A_NUMBER if "n" in letters and "h" not in letters else None
    return pattern.sub(lambda found: found.group() if "\n" in unquoted(found.group()) else unquoted(found.group()), output) if pattern is not None else output


def batch_contents(answer, count):
    """The contents in the answer of git cat-file --batch, bytes, None for one that is missing."""
    position = 0
    for _item in range(count):
        end = answer.find(b"\n", position)
        head = answer[position:end].split() if end >= 0 else []
        if len(head) != 3 or not head[2].isdigit():   # "... missing"
            position = end + 1
            yield None
            continue
        yield answer[end + 1:end + 1 + int(head[2])]
        position = end + 2 + int(head[2])


def path_of(text):
    """The path of "a/<path>" or "b/<path>" as git wrote it behind "--- " or "+++ "; None for /dev/null."""
    text = unquoted(text.rstrip("\t\r"))
    return text[2:] if text.startswith(("a/", "b/")) else None


def hunks(diff_output):
    """[Hunk] of a diff without lines of context, in its order."""
    lines, position, old_path, path, found = diff_output.split("\n"), 0, None, None, []
    while position < len(lines):
        line = lines[position]
        position += 1
        head = HEAD.match(line) if line.startswith("@@ ") else None
        if head is None:
            if line.startswith("diff --git "):
                old_path = path = None
            elif line.startswith("--- "):
                old_path = path_of(line[4:])
            elif line.startswith("+++ "):
                path = path_of(line[4:])
            continue
        old_first, old_count, first, count = (int(number) if number else 1 for number in head.groups())
        sides = []
        for size in (old_count, count):
            sides.append([text[1:] for text in lines[position:position + size]])
            position += size
            if lines[position:position + 1] and lines[position].startswith("\\"):   # \ No newline at end of file
                position += 1
        found.append(Hunk(old_path, path, old_first, old_count, first, count, *sides))
    return found
