"""One edited file read in a fraction of a second, for the check right after an edit.

The full report of the engine solves everything the file imports. Here the functions whose text did not change keep what the engine
said about them, moved to their new lines. For the rest the engine is asked for a report without solved types of the other modules: it
names the definition behind a name, and does not say whether the type is known in full. So such a place is possible, never certain,
until the next full reading."""
import bisect
import hashlib
import re

from raccode.graph.record import BARE, DECORATOR, IMPORT, OUTSIDE, PARTIAL, RECORD, UNKNOWN, VARIABLE, short_name, symbol_of
from raccode.graph.resolve import Joiner

WORD = re.compile(r"\w+")
WRITTEN = re.compile(r"\.(\w+)[ \t]*(?::[^=\n]+)?=(?!=)")   # self.state = Idle()
GIVES = re.compile(r"^\s*(?:return|yield)\b\s*\S|\byield\b", re.M)
NAMED = re.compile(r"\bdef\s+(\w+)")


def digest(text):
    return hashlib.blake2b(text.encode("utf-8", "surrogatepass"), digest_size=8).digest()


def units(text, definitions):
    """([(first line, last line, digest)] of the outermost functions, [(line, digest)] of the lines between them)."""
    lines = text.split("\n")
    functions, end = [], 0
    for kind, _name, _qualified, line, _column, last, _parent, _data in sorted((row for row in definitions if row[0] in ("function", "method")), key=lambda row: row[3]):
        if line > end:
            functions.append((line, last, digest("\n".join(lines[line - 1:last]))))
            end = last
    inside = set()
    for first, last, _digest in functions:
        inside.update(range(first, last + 1))
    return functions, [(number, digest(line)) for number, line in enumerate(lines, 1) if number not in inside]


class Kept:
    """Which lines of the old text stand unchanged in the new one."""

    def __init__(self, old, new, text):
        lines = text.split("\n")
        self.functions, self.lines = [], {}      # [(old first, old last, shift)], {old line: new line}
        changed = set()                           # words of the changed parts: what names them may mean something else
        frame_old, frame_new = old[1], new[1]
        start = 0
        while start < min(len(frame_old), len(frame_new)) and frame_old[start][1] == frame_new[start][1]:
            self.lines[frame_old[start][0]] = frame_new[start][0]
            start += 1
        end = 0
        while end < min(len(frame_old), len(frame_new)) - start and frame_old[-1 - end][1] == frame_new[-1 - end][1]:
            self.lines[frame_old[-1 - end][0]] = frame_new[-1 - end][0]
            end += 1
        for number, _digest in frame_new[start:len(frame_new) - end]:
            changed.update(WORD.findall(lines[number - 1]))
            if lines[number - 1].lstrip().startswith("class "):   # super() goes to other bases now
                changed.add("super")
        waiting = {}
        for first, last, mark in old[0]:
            waiting.setdefault(mark, []).append((first, last))
        same = []
        for first, last, mark in new[0]:
            if waiting.get(mark):
                before = waiting[mark].pop(0)
                same.append((before[0], before[1], first - before[0]))
            else:
                changed.update(WORD.findall(lines[first - 1])[:3])   # def name: its result may have another type now
                # an attribute that a changed function sets may hold another type
                changed.update(WRITTEN.findall("\n".join(lines[first - 1:last])))
        changed -= {"def", "async", "self", "cls", "class", "import", "from", "None", "True", "False", "return", "if", "else", "for", "in", "and", "or", "not"}
        texts = {row: "\n".join(lines[row[0] + row[2] - 1:row[1] + row[2]]) for row in same}
        words = {row: set(WORD.findall(text)) for row, text in texts.items()}
        going = True
        while going:   # what names a changed function may give on another type itself
            going = False
            for row in [row for row in words if words[row] & changed]:
                text, going = texts[row], True
                del words[row]
                if "->" not in text.split(":\n", 1)[0] and GIVES.search(text):
                    changed.update(NAMED.findall(text)[:1])
                changed.update(name for line in text.split("\n") if changed.intersection(WORD.findall(line)) for name in WRITTEN.findall(line))
        self.functions = list(words)
        self.functions.sort()
        self.starts = [first for first, _last, _shift in self.functions]
        self.new = {number for first, last, shift in self.functions for number in range(first + shift, last + shift + 1)}
        self.new.update(self.lines.values())

    def line(self, number):
        """The new number of an old line or None."""
        position = bisect.bisect_right(self.starts, number) - 1
        if position >= 0:
            _first, last, shift = self.functions[position]
            if number <= last:
                return number + shift
        return self.lines.get(number)


class QuickJoiner(Joiner):
    """references: {(line, column): [dotted names]} of the quick report."""

    def __init__(self, path, number, reader, world, references, kept):
        self.references = references
        places = reader.places
        reader.places = [place for place in places if place[2] not in kept.new]
        try:
            super().__init__(path, number, reader, world, None, None)
        finally:
            reader.places = places

    def symbols(self, place):
        """(symbols in the project, some name is outside, answered)"""
        found, outside = [], False
        names = self.references.get((place[2], place[3]), ())
        for name in names:
            symbol = self.world.class_of_dotted(name.replace(".<locals>", ""))
            if symbol:
                found.append(symbol)
            else:
                outside = True
        return found, outside, bool(names)

    def bare(self, place):
        if place[1] != IMPORT:
            found, outside, answered = self.symbols(place)
            for symbol in found:
                self.add(short_name(symbol), place, BARE | (DECORATOR if place[8] == "decorator" else 0) | (VARIABLE if place[5][0] == 0 else 0), symbol)
            if found or outside and answered:
                return
        super().bare(place)

    def attribute(self, place):
        found, outside, _answered = self.symbols(place)
        flags = DECORATOR if place[8] == "decorator" else 0
        for symbol in found:
            path, _mark, qualified = symbol.partition("::")
            owner = qualified.rpartition(".")[0]
            self.add(short_name(symbol), place, flags | (PARTIAL if owner else 0), symbol, symbol_of(path, owner) if owner else None)
        if found:
            return
        if outside:   # a method of a library that a class of the project may replace
            self.add(place[0], place, flags | PARTIAL | OUTSIDE)
        elif place[8] in ("super", "self"):
            super().attribute(place)
        else:
            self.add(place[0], place, flags | UNKNOWN)


def carry(old, reader, kept, number, joiner):
    """Adds the records of the unchanged lines to those of the joiner. old: (posts, dynamic, rest) of the file before the edit."""
    posts, _dynamic, rest = old
    index = {}
    for position, definition in enumerate(reader.definitions):
        index.setdefault(definition[2], position)
    names = rest["names"]
    for name, blob in posts:
        for record in RECORD.iter_unpack(blob):
            line = kept.line(record[1]) if record[3] != IMPORT else None   # imports are read again: graph/links.py
            scope = index.get(names[record[5]]) if line is not None else None
            if scope is None:
                continue
            target = joiner.out.get(name)
            if target is None:
                target = joiner.out[name] = bytearray()
            target += RECORD.pack(number, line, record[2], record[3], record[4], scope, record[6], record[7])
    for text, line, column, scope, model, method in rest["lookups"]:
        moved, place = kept.line(line), index.get(names[scope])
        if moved is not None and place is not None:
            joiner.lookups.append((text, moved, column, place, model, method))
    for method, line, column, scope, task in rest["sent"]:
        moved, place = kept.line(line), index.get(names[scope])
        if moved is not None and place is not None:
            joiner.sent.append((method, moved, column, place, task))
