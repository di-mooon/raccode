"""One way to make a tree of the text of a Python file, for every part of the package."""
import ast
import mmap
import re

LAZY_IMPORT_PATTERN = re.compile(r"^lazy[ \t]+(?=(?:import|from)\b)", re.MULTILINE)

TREE_BYTES_PER_CHARACTER, LEAST_ROOM = 1000, 16 << 20   # a list of short numbers takes about half of it


LONG_NUMBER = re.compile(r"0[xXoObB][\da-fA-F_]{3500}")


class LongNumber(int):
    """Python does not write a number of more than 4300 digits as a decimal one, and ast.unparse asks for that: this one is written as it can be."""

    def __repr__(self):
        return hex(self)

    __str__ = __repr__


def is_long_number(value):
    """Neither str() nor json takes it."""
    return isinstance(value, int) and value.bit_length() > 14000


def parse_source(text):
    """Read as text the byte order mark at the start of a file is a syntax error. "lazy import json" (Python 3.15) is to every check the import it
    is: the word goes when this Python does not know it, the lines keep their numbers. Raises what ast.parse raises."""
    text = text.removeprefix("\ufeff")
    try:
        return with_written_numbers(ast.parse(text), text)
    except SyntaxError:
        plain = LAZY_IMPORT_PATTERN.sub("", text)
        if plain == text:
            raise
        return with_written_numbers(ast.parse(plain), text)


def with_written_numbers(tree, text):
    if LONG_NUMBER.search(text):
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and is_long_number(node.value):
                node.value = LongNumber(node.value)
    return tree


files_without_room = set()   # there was not enough memory for one of them: what other files use of it is not known, the report names them


def is_out_of_memory(source_text, error):
    """The parser says MemoryError for a text it finds too deep, too: with a message, or, an older Python, where there is room for its tree."""
    return not str(error) and not has_room(TREE_BYTES_PER_CHARACTER * len(source_text) + LEAST_ROOM)


def has_room(size=2 * LEAST_ROOM):
    """So much memory can still be asked for; it is not touched."""
    private = {"flags": mmap.MAP_PRIVATE} if hasattr(mmap, "MAP_PRIVATE") else {}   # a shared one is not memory of this process to the limits
    try:
        mmap.mmap(-1, size, **private).close()
    except (OSError, ValueError, MemoryError):
        return False
    return True


def read_in_room(path, read):
    """What read() returns; None where this one file is too big for the memory that is left, the report names it."""
    try:
        return read()
    except MemoryError:
        pass   # the parser has let go of what it had
    if not has_room():
        raise MemoryError   # it is not this file
    files_without_room.add(path)
    return None
