"""One place of the code as 32 bytes, and the number that stands for a definition. Imported by every question: nothing heavy here."""
import struct
from hashlib import blake2b

RECORD = struct.Struct("<IIHBBIqq")   # file, line, column, kind, flags, scope, target, receiver
# kinds of a place
CALL, READ, WRITE, UPDATE, DELETE, KEYWORD, IMPORT, STRING, BASE, ANNOTATION, IMPLICIT, TEMPLATE, ATTRIBUTE_TEXT, PARAMETER = range(14)
KIND_NAMES = ("call", "read", "write", "update", "delete", "keyword", "import", "text", "base class", "annotation", "implicit call", "template",
              "attribute named by a text", "parameter")
# flags
PARTIAL = 1      # the type is known in part: Order | Unknown
UNKNOWN = 2      # nothing is known about the object or the name
SUPER = 4        # super().save(): the next class after the receiver
EXACT = 8        # the class itself is named, no subclass can stand there: Order.close(order)
VARIABLE = 16    # called through a variable that holds the function
DECORATOR = 32
OUTSIDE = 64     # the engine names a definition outside of the project
BARE = 128       # a name without a dot before it
MASK = (1 << 63) - 1
_known = {}


def identity(symbol):
    """64 bits that stand for a name: made without asking anybody, the same in every process."""
    number = _known.get(symbol)
    if number is None:
        number = _known[symbol] = int.from_bytes(blake2b(symbol.encode("utf-8", "surrogatepass"), digest_size=8).digest(), "little") & MASK
    return number


def symbol_of(path, qualified):
    return path + "::" + qualified


def short_name(symbol):
    return symbol.rpartition("::")[2].rpartition(".")[2]


ANY_MODULE = "types.ModuleType"   # a module, and nobody knows which
