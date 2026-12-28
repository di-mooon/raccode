"""An interface or a type of a script with the same fields as another one of the project: the compiler takes both, and a field
added to one of them is missing in the other."""
import collections
import functools
import posixpath
import re

from raccode.clones.api import ScriptFiles
from raccode.clones.report import are_deployed_apart, are_two_versions
from raccode.clones.script_code import are_shipped_apart
from raccode.core import CHECK, is_excluded, is_silent_rule, is_skipped_path, read_text
from raccode.js import script_import_bindings
from raccode.script_modules import script_modules

MOST_STEPS = 5   # a default export that is imported from another module
LEAST_PARTS = 5   # two short types are equal by chance; Record<string, number> says more than one part
TYPE_PATTERN = re.compile(r"^(export\s+)?(?:default\s+)?(?:declare\s+)?(?:interface\s+(\w+)([^{};=]*)|type\s+(\w+)\s*=\s*)\{", re.MULTILINE)
TEXT_OR_REMARK_PATTERN = re.compile(r"""("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')|//[^\n]*|/\*.*?\*/""", re.DOTALL)
GOES_ON_PATTERN = re.compile(r"\s*[&|\[]")   # type A = {...} & B
QUOTED_PATTERN = re.compile(r"""(["'])((?:\\.|(?!\1)[^\\\n])*)\1|(`)((?:\\.|[^`\\])*)`""", re.DOTALL)   # only a template goes over a line
TYPE_NAME_PATTERN = re.compile(r"(?<![\w.$])([A-Za-z_$][\w$]*)(?![\w$]|\s*\??\s*(?::|(?:<[^<>()]*>\s*)?\())")   # before a colon or a bracket it is the name of a field, a method or a parameter
DEFAULT_TYPE_PATTERN = re.compile(r"^\s*export\s+default\s+(?:abstract\s+)?(?:(?:interface|class|enum)\s+)?([A-Za-z_$][\w$]*)", re.MULTILINE)
IMPORTED_NAMES_PATTERN = re.compile(r"\{([^{}]*)\}\s*from\b")
WORDS_OF_THE_LANGUAGE = frozenset("""any asserts bigint boolean extends false in infer is keyof never new null number object readonly string symbol this true typeof undefined
    unique unknown void""".split())
DeclaredType = collections.namedtuple("DeclaredType", "file name line end_line fields is_exported")


def goes_on(text, begun, position):
    """The field is not at its end with this line: state: | "open" | "closed", one part in a line."""
    return text[begun:position].rstrip().endswith((":", "|", "&", "=>", "?")) or text[position:].lstrip().startswith(("|", "&", "=>", "?", ":"))


def without_remarks(text):
    return TEXT_OR_REMARK_PATTERN.sub(lambda found: found[1] or "\n" * found[0].count("\n"), text.replace("\r\n", "\n"))


def without_texts(text):
    """The same places, but a bracket or a sign in a text is none: op: "<" | "{"."""
    return QUOTED_PATTERN.sub(lambda found: found[0][0] + "_" * (len(found[0]) - 2) + found[0][0], text)


def cut_at(text, signs):
    """The parts of the text between these signs, those inside of a bracket left out."""
    plain, depth, begun, parts = without_texts(text), 0, 0, []
    for place, letter in enumerate(plain):
        if not depth and letter in signs:
            parts.append(text[begun:place])
            begun = place + 1
        depth += (letter in "{([<") - (letter in "})]" or letter == ">" and plain[place - 1:place] != "=")
    return [*parts, text[begun:]]


def normal_type(text):
    """"b" | "a" is "a" | "b", also inside of Array<...>; a function or a condition binds the parts in another way and stays as it is."""
    text = text.strip()
    if len(cut_at(text, "=?")) > 1:
        return text
    parts = [part for part in cut_at(text, "|") if part.strip()]
    if len(parts) > 1:
        return " | ".join(sorted(map(normal_type, parts)))
    parts = [part for part in cut_at(text, "&") if part.strip()]
    if len(parts) > 1:
        return " & ".join(sorted(map(normal_type, parts)))
    inner = re.fullmatch(r"([|&]?\s*[\w$.]+)\s*<(.*)>", text)
    if inner is None or len(cut_at(text, ">")) > 1:
        return text
    return "{}<{}>".format(inner[1].lstrip("|& "), ", ".join(map(normal_type, cut_at(inner[2], ","))))


def normal_field(field):
    """state: "b" | "a" is state: "a" | "b"; the order of the parts says nothing."""
    name, *rest = cut_at(field, ":")
    return "{}: {}".format(name.rstrip(), normal_type(field[len(name) + 1:])) if rest else field


def types_in(path, text):
    """[DeclaredType] of the interfaces and object types a module declares; fields: their texts, the order says nothing."""
    text = without_remarks(text)
    found, starts = [], list(TYPE_PATTERN.finditer(text))
    for start, after in zip(starts, [*(one.start() for one in starts[1:]), len(text)]):
        plain = " " * start.end() + without_texts(text[start.end():after])   # an apostrophe before the type opens no text in it
        fields, parts, depth, angles, begun, position = [], 0, 1, 0, start.end(), start.end()
        part = begun
        while depth and position < len(plain):
            letter = plain[position]
            depth += (letter in "{([") - (letter in "})]")
            if depth == 1 and letter in "<>" and plain[position - 1] != "=":   # Record<string, number>, not =>
                angles = max(0, angles + (1 if letter == "<" else -1))
            if not depth or depth == 1 and letter in ";,\n":
                parts += not text[part:position].isspace() and part < position
                part = position + 1
            if not depth or depth == 1 and not angles and letter in ";,\n" and not (letter == "\n" and goes_on(plain, begun, position)):
                fields.append(normal_field(" ".join(text[begun:position].split())))
                begun = position + 1
            position += 1
        fields = sorted(filter(None, fields))
        if not depth and parts >= LEAST_PARTS and not GOES_ON_PATTERN.match(text, position):
            line = text.count("\n", 0, start.start()) + 1
            found.append(DeclaredType(path, start[2] or start[4], line, line + text.count("\n", start.start(), position),
                                      (" ".join((start[3] or "").split()), *fields), bool(start[1])))
    return found


@functools.lru_cache(maxsize=1)
def project_types():
    """Fields -> [DeclaredType] of the whole project."""
    found = collections.defaultdict(list)
    for path in sorted(script_modules().files):
        if path.endswith((".ts", ".tsx", ".mts", ".cts")) and not path.endswith(".d.ts") and not ScriptFiles.leaves_out(path) \
                and not is_skipped_path(path) and not is_excluded(path):
            for one in types_in(path, read_text(path) or ""):
                found[one.fields].append(one)
    return found


@functools.lru_cache(maxsize=16)
def names_of_imports(text):
    """{name in this file: (module, name there)} of a text without remarks."""
    renamed = {}
    for found in IMPORTED_NAMES_PATTERN.finditer(text):
        for part in found[1].split(","):
            names = re.sub(r"^\s*type\s+(?!as\b)", "", part).split(" as ")
            renamed[names[-1].strip()] = names[0].strip()
    return {name: (module, renamed.get(name, "default")) for name, module in script_import_bindings(text).items()}


def home_of_type(path, name, depth=0):
    """Where a type a field names is declared: (file or library, name); None: a type of the language or of all modules."""
    text = without_remarks(read_text(path) or "")
    if name == "default":
        named = DEFAULT_TYPE_PATTERN.search(text)
        return named and home_of_type(path, named[1], depth) or (path, name)
    if re.search(r"^\s*(?:export\s+)?(?:default\s+)?(?:declare\s+)?(?:abstract\s+)?(?:const\s+)?(?:interface|type|class|enum)\s+{}(?![\w$])".format(re.escape(name)),
                 text, re.MULTILINE):
        return path, name
    module, exported = names_of_imports(text).get(name, (None, name))
    if module is None:
        return None
    home, there = script_modules().home_of(path, module, exported)
    if home is not None and there == "default" and depth < MOST_STEPS:
        return home_of_type(home, there, depth + 1)
    return home or (posixpath.normpath(posixpath.join(posixpath.dirname(path), module)) if module.startswith(".") else module), there


def other_types_of(own, other):
    """The names in the fields that stand for one type in the one file and for another type in the other file."""
    if own.file == other.file:
        return []
    text = "\n".join(QUOTED_PATTERN.sub("", field) for field in own.fields)
    names = set(TYPE_NAME_PATTERN.findall(text)) - WORDS_OF_THE_LANGUAGE - ({own.name} if own.name == other.name else set())
    return sorted(name for name in names if are_other_types(name, own, other, text))


def are_other_types(name, own, other, text):
    homes = home_of_type(own.file, name), home_of_type(other.file, name)
    if homes[0] == homes[1]:
        return False
    library = next((home for home in homes if home is not None), None) if None in homes else None
    # React.ReactNode without an import: a library may give its name to all modules
    return library is None or library[0] in script_modules().files or re.search(r"(?<![\w.$]){}(?!\s*\.)(?![\w$])".format(re.escape(name)), text) is not None


def are_kept_on_purpose(own, other):
    """The props of two components are what each of them takes: equal today, they are free to go apart."""
    return own.name.endswith("Props") and other.name.endswith("Props") or are_two_versions(own.file, other.file) or are_deployed_apart(own.file, other.file) or are_shipped_apart(own, other)


def check_same_types(file_path, source_text, read_base, changed_lines, findings):
    """A type the branch writes with the very fields of another one. read_base(path): the text before the branch, "" for a new file."""
    if is_silent_rule("DUPLICATE_FUNCTION/same-script-type") or not file_path.endswith((".ts", ".tsx", ".mts", ".cts")) or ScriptFiles.leaves_out(file_path):
        return
    written = [one for one in types_in(file_path, source_text) if not changed_lines.isdisjoint(range(one.line, one.end_line + 1))]
    known = {one.fields for one in types_in(file_path, read_base(file_path) or "")} if written else ()
    for own in written:
        others = [] if own.fields in known else [
            other for other in project_types().get(own.fields, ()) if (other.file, other.line) != (own.file, own.line) and not are_kept_on_purpose(own, other)]
        old = [other for other in others if other.file != file_path and own.fields in {one.fields for one in types_in(other.file, read_base(other.file) or "")}]
        if not others or not old and (own.file, own.line) < min((other.file, other.line) for other in others):
            continue   # both are new: told at the second one
        other = (old or others)[0]
        unlike = ", ".join(other_types_of(own, other))
        findings.add(CHECK, file_path, own.line, "DUPLICATE_FUNCTION",
                     "the type {} has the same {} fields as {} ({}:{}){}{}: a field added to one of them is missing in the other.".format(
                         own.name, len(own.fields) - 1, other.name, other.file, other.line, " and {} more".format(len(others) - 1) if others[1:] else "",
                         ", but {} there {}".format(unlike, "is another type" if ", " not in unlike else "are other types") if unlike else ""),
                     ("compare {} first; when they mean the same, ".format(unlike) if unlike else "") + advice_for_types(own, other), sub_rule="same-script-type")


def advice_for_types(own, other):
    if own.file == other.file:
        return "keep one of the two types and use it in both places"
    if script_modules().may_import(own.file, other.file):
        return "delete {} and import {} from {}{}".format(own.name, other.name, other.file, "" if other.is_exported else " (export it there)")
    place = script_modules().common_place(own.file, other.file, "function")
    return "declare the type once {} and import it in both files".format("in {}/".format(place) if place else "in a module both files may import")
