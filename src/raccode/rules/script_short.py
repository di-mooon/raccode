"""A short function of JavaScript or TypeScript written again under the same name: the search of copies (clones/) leaves out what is too small to
judge by its size, here the name says that the two are one thing."""
import collections
import functools
import posixpath
import re

from raccode.clones.api import ScriptFiles
from raccode.clones.proven import VENDORED_PATTERN, equal_tail
from raccode.clones import report, script, script_proven
from raccode.clones.script import field, is_drawing, is_style, missing_packages, text_of
from raccode.clones.script_code import TYPES_ONLY, Shapes, are_shipped_apart, code_of, declared_names, is_importable, script_advice
from raccode.clones.script_proven import MODULE_PATTERN, SNIPPET_PATTERN
from raccode.clones.worth import OLD_PATTERN, SAMPLE_PATTERN
from raccode.core import CHECK, PLAIN_GREP, is_excluded, is_script_code_file, is_silent_rule, is_skipped_path, is_test_file, read_text, run_process
from raccode.facts import TEST_HELP_PATTERN
from raccode.rules.copies import is_copy_between_apps
from raccode.rules.script_members import is_not_written_here
from raccode.script_conventions import is_loaded_by_framework
from raccode.script_modules import script_modules
from raccode.script_unused import is_part_of_component_set, registry_files

SHORT_COPY = "DUPLICATE_FUNCTION/short-script-copy"
FUNCTION_STATEMENTS = ("function_declaration", "generator_function_declaration")
LEAST_LETTERS = 60   # of the code without spaces
LEAST_SIZE, LEAST_KNOWN, SIZE_ENOUGH = 10, 2, 40
DECLARED_FORMS = (r"^(export +)?(default +)?(async +)?function *\*? *[A-Za-z_$][A-Za-z0-9_$]*"
            r"|^(export +)?(const|let|var) +[A-Za-z_$][A-Za-z0-9_$]* *(:[^=]*(=>[^=]*)?)?= *(async\b *)?(function\b|\(|<|[A-Za-z_$][A-Za-z0-9_$]* *=>|(React\.)?(memo|useCallback|forwardRef)\()")
DECLARED_NAME_PATTERN = re.compile(r"(?m)^(?:export +)?(?:default +)?(?:async +)?(?:function *\*?|const|let|var) *([A-Za-z_$][\w$]*)")
FRAMEWORK_ASKS = re.compile(r"get(ServerSide|Static)Props$|getStaticPaths$|getInitialProps$|map(State|Dispatch)ToProps$|generate(Metadata|StaticParams|Viewport)$|(clientL|l)oader$|(clientA|a)ction$|default$")
APART_PATTERN = re.compile(r"(^|/)bench(es|marks?)?/|\.bench\.|(^|/)ai-elements/")   # measured one by one; the parts the command of that component set writes
MADE_BY_PROTOC = re.compile(r"^export const protobufPackage = ", re.MULTILINE)
VERSION_PATTERN = re.compile(r"(?:^|(?<=[a-z])(?=V)|(?<=[-_./]))[vV]\d+(?:[-_.]\d+)*(?![A-Za-z0-9])")
NESTED_PATTERN = re.compile(r"(?m)^[ \t]+(?:async +)?(?:function +\*?|const +)([A-Za-z_$][\w$]*) *(?:=|\(|<)")


class Short(collections.namedtuple("Short", "file name short_name line end_line kind is_nested node")):
    """A function as script_advice() wants it"""
    owner = ""


@functools.lru_cache(maxsize=1)
def files_of_function():
    """{name of a function at the top of a module: [files]}, those of two files or more"""
    found = collections.defaultdict(set)
    _, output, _ = run_process([*PLAIN_GREP, "--untracked", "-e", DECLARED_FORMS, "--", *("*" + ending for ending in ScriptFiles.endings)])
    for row in output.split("\n"):
        path, _, code = row.partition("\0")
        name = DECLARED_NAME_PATTERN.match(code)
        if name:
            found[name[1]].add(path)
    return {name: sorted(files) for name, files in found.items() if len(files) > 1}


@functools.lru_cache(maxsize=4096)
def is_searched(path):
    if not is_script_code_file(path) or path.endswith(".d.ts") or ScriptFiles.leaves_out(path) or is_skipped_path(path) or is_excluded(path):
        return False
    if any(pattern.search(path) for pattern in (SAMPLE_PATTERN, SNIPPET_PATTERN, OLD_PATTERN, VENDORED_PATTERN, APART_PATTERN)):
        return False
    return not is_not_written_here(path) and path not in registry_files() and not is_part_of_component_set(path) and not MADE_BY_PROTOC.search((read_text(path) or "")[:3000])


@functools.lru_cache(maxsize=512)
def shorts_of(path):
    """{name: [Short]} of the functions of a file"""
    found, code = collections.defaultdict(list), code_of(path)
    for (line, name), function in sorted(code.functions.items(), key=lambda one: one[0]):
        last = name.rsplit(".", 1)[-1]
        if not re.fullmatch(r"[A-Za-z_$][\w$]*", last) or function.type == "method_definition" or field(function, "body") is None \
                or is_style(function) or is_drawing(function) or FRAMEWORK_ASKS.match(last) \
                or function.type not in FUNCTION_STATEMENTS and function.parent.type != "variable_declarator":   # const rows = list.map((row) => ...) is no function rows
            continue
        holder = function.parent
        while holder.type not in ("program", "statement_block") and holder.type not in script.FUNCTIONS:
            holder = holder.parent
        found[last].append(Short(path, name, last, line, function.end_point[0] + 1, "component" if last[:1].isupper() else "function", holder.type != "program", function))
    return found


def text_of_function(short):
    """(the code without types, comments and layout, with what a name of the module stands for; the order of its own names), its size"""
    shapes = Shapes(code_of(short.file), short.node)
    parameters = field(short.node, "parameters") or field(short.node, "parameter")
    parts = [shapes.shape_of(part) for part in (parameters, field(short.node, "body")) if part is not None]
    return (("async " if any(kid.type == "async" for kid in short.node.children) else "") + "|".join(text for text, _ in parts), tuple(shapes.names)), sum(size for _, size in parts)


@functools.lru_cache(maxsize=None)
def digests_of(path):
    """{name: hashes of the texts} of the functions at the top of a file whose names another file has too: the trees of all files are too much to keep, and to make again."""
    return {name: {hash(text_of_function(short)[0]) for short in shorts if not short.is_nested} for name, shorts in shorts_of(path).items() if name in files_of_function()}


def letters_in(short):
    return len(re.sub(r"\s", "", text_of(short.node)))


# ---- what a function knows of its project ----
# members of the language, of the browser and of Node, whatever object has them
STANDARD_MEMBERS = set("""length name message stack code cause errors size prototype constructor toString valueOf toJSON hasOwnProperty call apply bind
at concat copyWithin entries every fill filter find findIndex findLast findLastIndex flat flatMap forEach from fromEntries includes indexOf isArray join keys lastIndexOf map of pop push
reduce reduceRight reverse shift slice some sort splice toReversed toSorted toSpliced unshift values with get set has add delete clear assign create defineProperty freeze is seal
charAt charCodeAt codePointAt endsWith localeCompare match matchAll normalize padEnd padStart repeat replace replaceAll search split startsWith substring substr toLowerCase
toLocaleLowerCase toLocaleUpperCase toUpperCase trim trimEnd trimStart raw exec test source flags lastIndex index groups
abs acos asin atan atan2 cbrt ceil cos exp floor hypot log log10 log2 max min pow random round sign sin sqrt tan trunc PI E EPSILON MAX_SAFE_INTEGER MIN_SAFE_INTEGER MAX_VALUE
isFinite isInteger isNaN isSafeInteger parseFloat parseInt toFixed toPrecision toLocaleString format formatToParts
now getDate getDay getFullYear getHours getMilliseconds getMinutes getMonth getSeconds getTime getTimezoneOffset setDate setFullYear setHours setMilliseconds setMinutes setMonth setSeconds setTime
toISOString toDateString toLocaleDateString toLocaleTimeString toTimeString toUTCString UTC parse stringify
then catch finally all allSettled race any resolve reject next return throw done value current
document window location href origin pathname hash host hostname protocol port search searchParams append toBlob body head headers status ok json text blob arrayBuffer formData signal aborted abort
target currentTarget key type checked files preventDefault stopPropagation addEventListener removeEventListener dispatchEvent detail
querySelector querySelectorAll getElementById createElement appendChild removeChild remove closest contains classList toggle style textContent innerText innerHTML outerHTML tagName nodeName
getAttribute setAttribute removeAttribute hasAttribute dataset parentElement parentNode children childNodes firstChild lastChild nextSibling previousSibling focus blur click select
getBoundingClientRect top left right bottom width height clientWidth clientHeight clientX clientY offsetWidth offsetHeight offsetTop offsetLeft scrollTop scrollLeft scrollHeight scrollWidth scrollTo scrollIntoView
innerWidth innerHeight devicePixelRatio matchMedia matches requestAnimationFrame cancelAnimationFrame localStorage sessionStorage getItem setItem removeItem navigator clipboard writeText readText userAgent crypto randomUUID getRandomValues randomBytes subtle digest
debug error info warn log exit env argv stdout stderr write end on off once emit pipe exports default props children className""".split())
TYPE_WORDS = {"string", "number", "boolean", "object", "function", "undefined", "symbol", "bigint", "null", "true", "false", "utf8", "utf-8", "hex", "base64", "use client", "use strict", "en-US", "default"}
USUAL_NUMBERS = {"0", "1", "2", "10", "100", "1000", "60", "24", "3600", "1024", "16", "255"}


def knowledge(short):
    """What the function knows of its project and no idiom of the language has: texts, numbers and patterns of its own, fields of the data, names of the project."""
    code, found, pending = code_of(short.file), set(), [field(short.node, "body")]
    own = declared_names(short.node)
    while pending:
        node = pending.pop()
        if node.type in TYPES_ONLY:
            continue
        if node.type == "jsx_attribute":   # its name is the word of another component, a text there is mostly style
            pending.extend(kid for kid in node.named_children if kid.type == "jsx_expression")
            continue
        pending.extend(node.named_children)
        text = text_of(node)
        if node.type in ("string_fragment", "jsx_text"):
            found.update([text.strip()] if len(re.findall(r"\w", text)) > 1 and text.strip() not in TYPE_WORDS and not text.startswith("[object ") else ())
        elif node.type == "regex" or node.type == "number" and text not in USUAL_NUMBERS:
            found.add(text)
        elif node.type in ("property_identifier", "shorthand_property_identifier", "shorthand_property_identifier_pattern") and text not in STANDARD_MEMBERS:
            found.add("." + text)
        elif node.type == "identifier" and text not in own and text != short.short_name and text in code.names:
            origin = code.names[text]
            if origin[0] == "own" or script_modules().home_of(short.file, *origin[1:])[0] is not None:
                found.add(text)
    return found


def is_tied_to_outer(short):
    """Does a function inside another one read a name of that one? Then it can be no function of the module."""
    around, holder = set(), short.node.parent
    while holder is not None:
        if holder.type in script.FUNCTIONS:
            around |= declared_names(holder)
        holder = holder.parent
    own, pending = declared_names(short.node), [short.node]
    while pending:
        node = pending.pop()
        if node.type == "this" or node.type in ("identifier", "shorthand_property_identifier") and text_of(node) in around - own - {short.short_name}:
            return True
        pending.extend(kid for kid in node.named_children if kid.type not in TYPES_ONLY)
    return False


# ---- the check ----
def is_started_alone(path):
    return not script_modules().all_importers(path) and not is_loaded_by_framework(path) and not script_modules().is_folder_of_routes(posixpath.dirname(path))


def is_only_for_tests(path):
    importers = script_modules().all_importers(path)
    return not is_loaded_by_framework(path) and bool(importers) and all(is_test_file(importer) or TEST_HELP_PATTERN.search(importer) for importer in importers)


def are_free_to_differ(own, other):
    """Two places nobody would join: the reasons of the search of copies, and two programs of one file each that share no module yet."""
    if own.file == other.file:
        return False
    files = own.file, other.file
    folders = [script_modules().package_folder(path) for path in files]
    if set(VERSION_PATTERN.findall(own.file)) != set(VERSION_PATTERN.findall(other.file)):   # flow.ts and flow.v2.ts, Details/ and DetailsV4/: one of them is on its way out
        return True
    if folders[0] != folders[1] and not is_importable(own, other) and not is_importable(other, own):
        return True   # one package would have to offer a small function to another one first
    return report.are_two_versions(*files) or report.is_intended_copy(*files) or report.are_deployed_apart(*files) or is_copy_between_apps(*files) \
        or are_shipped_apart(own, other) or script_proven.are_plugins(*files) and not is_loaded_by_framework(own.file) or equal_tail(*files) > 1 or script_proven.is_wanted(own) or script_proven.is_wanted(other) \
        or not all(MODULE_PATTERN.search(read_text(path) or "") for path in files) \
        or any(map(is_only_for_tests, files)) or all(map(is_started_alone, files)) and script_modules().imports(own.file).isdisjoint(script_modules().imports(other.file))


def knows_the_project(short, size):
    """An idiom of the language (sleep, isObject) says nothing of the project: nobody changes it, and a second one does no harm."""
    return letters_in(short) >= LEAST_LETTERS and (size >= SIZE_ENOUGH or size >= LEAST_SIZE and len(knowledge(short)) >= LEAST_KNOWN)


def equal_to(own, text):
    """The other places of a function"""
    if own.is_nested:
        return [] if is_tied_to_outer(own) else [other for other in shorts_of(own.file)[own.short_name] if other.line != own.line and text_of_function(other)[0] == text and not is_tied_to_outer(other)]
    equal = [path for path in files_of_function().get(own.short_name, ()) if path != own.file and is_searched(path) and hash(text) in digests_of(path).get(own.short_name, ())]
    return [other for path in equal for other in shorts_of(path)[own.short_name]
            if not other.is_nested and text_of_function(other)[0] == text and not are_free_to_differ(own, other)]


def check_short_copies(paths, changed_lines_by_file, read_base, findings):
    """A function the branch wrote although another file has it under the same name. read_base(path): the text before the branch, "" for a new file."""
    if is_silent_rule(SHORT_COPY) or missing_packages():
        return
    told = {(finding[1], finding[2]) for finding in findings.findings if finding[3].startswith("DUPLICATE_")}
    for path in filter(is_searched, paths):
        text, changed = read_text(path) or "", changed_lines_by_file.get(path, ())
        inner = collections.Counter(NESTED_PATTERN.findall(text))
        if not any(count > 1 for count in inner.values()) and files_of_function().keys().isdisjoint(DECLARED_NAME_PATTERN.findall(text)):
            continue
        for own in [short for name, shorts in shorts_of(path).items() if name in files_of_function() or inner[name] > 1 for short in shorts]:
            lines = range(own.line, own.end_line + 1)
            if not any(line in changed for line in lines) or any((path, line) in told for line in lines) or text_of(own.node) in (read_base(path) or ""):
                continue
            shape, size = text_of_function(own)
            others = equal_to(own, shape) if knows_the_project(own, size) else []
            old = [other for other in others if other.file != path and text_of(other.node) in (read_base(other.file) or "")]
            before = [other for other in others if (other.file, other.line) < (path, own.line)]
            if old or len(before) == 1:   # all are new: told at the second one
                report_short(own, sorted(others, key=lambda other: (other not in old, other.file, other.line)), findings)


def report_short(own, others, findings):
    places = ", ".join("{}:{}".format(other.file, other.line) for other in others[:3]) + (" and {} more".format(len(others) - 3) if others[3:] else "")
    importable = next((other for other in others if is_importable(own, other)), others[0])
    findings.add(CHECK, own.file, own.line, "DUPLICATE_FUNCTION", "{} has the same code as {}: a change of one is easily forgotten in the other{}.".format(
        own.short_name, places, "s" if others[1:] else ""), script_advice(own, importable, ()), sub_rule="short-script-copy")
