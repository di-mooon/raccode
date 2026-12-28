"""What the search of copies asks of the source of a JavaScript or TypeScript function (a module of clones/api.py):
its statements word for word, its blocks, what a name of its module stands for, where one function for two places
could live. For Python the same questions are answered by clones/literal.py, blocks.py, meaning.py and report.py."""
import collections
import functools
import re

from raccode.clones import script
from raccode.clones.script import field, inner_nodes, line_of, text_of, unwrapped
from raccode.script_modules import ENTRY_PATTERN, parted, script_modules

KEPT_TREES = 256
Lines = collections.namedtuple("Lines", "lineno end_lineno")
# the same value as the expression inside, or nothing at run time
TYPES_ONLY = {"comment", "type_annotation", "type_arguments", "type_parameters", "interface_declaration",
              "type_alias_declaration", "empty_statement", "accessibility_modifier", "override_modifier"}
QUIET_WORDS = {";", ",", "(", ")", "{", "}", "[", "]", "<", ">", "/>", "</", "\"", "'", "`", "${", ":", "=>", "const", "let", "var"}
# parts of a node that are no work of their own: Python's tree has no node for them
UNCOUNTED = {"arguments", "statement_block", "jsx_opening_element", "jsx_closing_element", "formal_parameters", "jsx_expression",
             "variable_declarator", "property_identifier", "string_fragment", "template_substitution", "else_clause",
             "expression_statement", "required_parameter", "optional_parameter", "jsx_attribute", "object_pattern", "array_pattern",
             "shorthand_property_identifier_pattern", "switch_body", "escape_sequence", "regex_pattern", "regex_flags"}
COMPOUND = {"if_statement", "for_statement", "for_in_statement", "while_statement", "do_statement", "try_statement",
            "switch_statement", "jsx_element"}
FRAMEWORK_HOOK = re.compile(r"use[A-Z]\w*$")
STYLE_ATTRIBUTE = re.compile(r"(style|sx|css|\w*[cC]lassName|classes|classNames|styles)$")   # how a thing looks is no work
# the configuration of a build, a file each package has of its own
BUILD_FILE_PATTERN = re.compile(r"(?:^|/)(?:esbuild|webpack|rollup|vite|vitest|jest|babel|eslint|tailwind|gulpfile|tsup|next)[\w.-]*\.[cm]?[jt]s$|\.config\.[cm]?[jt]s$")
PLAIN_MODULE_PATTERN = re.compile(r"\.[mc]js$")   # run as it is, it cannot import a file that is compiled
DEPRECATED_PATTERN = re.compile(r"@deprecated\b")
DEFINED = {"function_declaration": "name", "generator_function_declaration": "name", "class_declaration": "name",
           "abstract_class_declaration": "name", "enum_declaration": "name", "variable_declarator": "name"}
MINIMUM_FUNCTION_NODES = 15
MINIMUM_RUN_NODES = 35
RUN_STATEMENTS = 3


def declared_names(function):
    """Names the function or a function inside it gives a value to."""
    names, pending = set(), [function]
    while pending:
        node = pending.pop()
        if node.type in script.FUNCTIONS:
            names.update(text_of(target) for pattern, _ in script.given_parameters(node) for target in script.targets_of(pattern))
        pattern = field(node, script.WRITTEN_BY[node.type]) if node.type in script.WRITTEN_BY else None
        if pattern is not None:
            names.update(text_of(target) for target in script.targets_of(pattern))
        pending.extend(node.named_children)
    return names


def is_wiring(statement):
    """const {t} = useTranslation(), const [open, setOpen] = useState(false), const {id, name} = props: a component takes
    what it needs. Every component starts with such lines; they are no work to move out."""
    if statement.type != "lexical_declaration":
        return False
    for item in inner_nodes(statement):
        value = field(item, "value") if item.type == "variable_declarator" else None
        value = unwrapped(value) if value is not None else None
        if value is None or value.type in ("identifier", "member_expression", "this"):
            continue
        called = field(value, "function") if value.type == "call_expression" else None
        if called is None or not FRAMEWORK_HOOK.search(text_of(called)) or any(
                unwrapped(given).type in script.FUNCTIONS or unwrapped(given).type == "object" and has_function(given)
                for given in inner_nodes(field(value, "arguments"))):
            return False
    return True


def has_function(node):
    return node.type in script.FUNCTIONS or any(map(has_function, node.named_children))


def is_shown_as_written(node):
    """Markup of tags, texts and written-out attributes only."""
    if node.type in ("string", "number", "jsx_text", "true", "false", "comment", "html_character_reference"):
        return True
    if node.type in ("identifier", "member_expression", "property_identifier"):
        return node.parent.type != "jsx_expression"   # the name of a tag or of an attribute
    return node.type.startswith("jsx_") and all(map(is_shown_as_written, node.named_children))


def is_guard(statement):
    """if (!user) return null: a test of an argument with a written-out answer."""
    if statement.type != "if_statement" or field(statement, "alternative") is not None:
        return False
    body = field(statement, "consequence")
    body = inner_nodes(body)[0] if body.type == "statement_block" and len(inner_nodes(body)) == 1 else body
    if body.type != "return_statement":
        return False
    return not inner_nodes(body) or unwrapped(inner_nodes(body)[0]).type in (
        "null", "undefined", "true", "false", "string", "number", "identifier", "jsx_self_closing_element")


class ScriptCode:
    """One version of a file."""

    def __init__(self, path, source):
        self.path, self.root = path, script.parse_script(path, source).root_node
        self.texts, self.meanings, self.lines = {}, {}, {}
        self.functions = {(line_of(function), name): function for function, name, _, _ in script.iterate_functions(self.root)}

    # ---- names of the module ----
    @functools.cached_property
    def names(self):
        """Name -> ("import", module as written, name there) or ("own", node) for what stands at the top of the file."""
        found = {}
        for statement in self.root.named_children:
            if statement.type == "import_statement":
                self.imported(statement, found)
                continue
            if statement.type == "export_statement":
                statement = field(statement, "declaration") or statement
            for node in inner_nodes(statement) if statement.type in ("lexical_declaration", "variable_declaration") else [statement]:
                if node.type in DEFINED:
                    for target in script.targets_of(field(node, DEFINED[node.type])):
                        found[text_of(target)] = ("own", node)
        return found

    @staticmethod
    def imported(statement, found):
        source = field(statement, "source")
        module, clause = script.string_value(source) if source is not None else "", next(
            (kid for kid in statement.named_children if kid.type == "import_clause"), None)
        for part in inner_nodes(clause) if clause is not None else ():
            if part.type == "identifier":
                found[text_of(part)] = ("import", module, "default")
            elif part.type == "namespace_import":
                found[text_of(inner_nodes(part)[0])] = ("import", module, "*")
            for item in inner_nodes(part) if part.type == "named_imports" else ():
                if field(item, "name") is None:
                    continue   # a piece the parser could not read
                name = text_of(field(item, "name"))
                found[text_of(field(item, "alias") or field(item, "name"))] = ("import", module, name)

    def meaning(self, name, depth=0):
        """A text, equal for two names of two modules that stand for the same thing."""
        if name not in self.meanings:
            self.meanings[name] = name   # two helpers that call each other
            self.meanings[name] = self.found_meaning(name, depth)
        return self.meanings[name]

    def found_meaning(self, name, depth):
        found = self.names.get(name)
        if found is None:
            return name
        if found[0] == "import":
            _, module, exported = found
            home = script_modules().home_of(self.path, module, exported)
            return "{}#{}".format(home[0] or module, home[1])
        node = found[1]
        if node.type == "variable_declarator" and field(node, "value") is None:
            return self.path + "#" + name   # let cache: each module keeps its own state in it
        if "class" in node.type or depth > 2:
            return self.path + "#" + name
        text, _ = Shapes(self, node, depth + 1).shape_of(field(node, "value") if node.type == "variable_declarator" else node)
        return "own:" + str(hash(text))

    # ---- one function ----
    def body(self, line, name):
        """The statements of a function, None when it is not there."""
        function = self.functions.get((line, name))
        body = field(function, "body") if function is not None else None
        if body is None:
            return None
        return statements_of(body) if body.type == "statement_block" else [unwrapped(body)]

    def literal_texts(self, line, name):
        """clones/literal.py, texts_of."""
        if (line, name) not in self.texts:
            body = self.body(line, name)
            try:
                self.texts[line, name] = ("", {}) if not body else self.made_texts(self.functions[line, name], body)
            except RecursionError:
                self.texts[line, name] = "", {}
        return self.texts[line, name]

    def made_texts(self, function, body):
        shapes, runs = Shapes(self, function), {}
        for statement in body:
            shapes.shape_of(statement)
        for statements in statement_lists(body):
            for start, statement in enumerate(statements):
                for length in (1, RUN_STATEMENTS) if statement.type in COMPOUND else (RUN_STATEMENTS,):
                    run = statements[start:start + length]
                    if len(run) == length and sum(shapes.known(item)[1] for item in run) >= MINIMUM_RUN_NODES \
                            and not all(map(is_guard, run)):
                        runs.setdefault("|".join(shapes.known(item)[0] for item in run), []).append(
                            (line_of(run[0]), run[-1].end_point[0] + 1))
        whole = ""
        if sum(shapes.known(item)[1] for item in body) >= MINIMUM_FUNCTION_NODES:
            places = {}
            whole = "|".join(shapes.known(item)[0] for item in body) + "#" + ",".join(
                str(places.setdefault(name, len(places))) for name in shapes.names)
        return whole, runs

    def blocks(self, line, name):
        """The lists of statements of a function as lines, for clones/blocks.py."""
        if (line, name) not in self.lines:
            body = self.body(line, name)
            self.lines[line, name] = None if body is None else [
                list(dict.fromkeys(Lines(line_of(item), item.end_point[0] + 1) for item in items)) for items in statement_lists(body)]
        return self.lines[line, name]

    def is_deprecated(self, line, name):
        """@deprecated in the comment of the function or of the class around it."""
        node = self.functions.get((line, name))
        while node is not None and node.type != "program":
            before = node.prev_named_sibling
            if before is not None and before.type == "comment" and DEPRECATED_PATTERN.search(text_of(before)):
                return True
            node = node.parent
        return False

    def is_exported(self, line, name):
        """Can another file import the function: export function a, export const a, export default a, export {a}?"""
        node = self.functions.get((line, name))
        while node is not None and node.type not in ("program", "statement_block"):
            if node.type == "export_statement":
                return True
            node = node.parent
        return node is not None and node.type == "program" and name in self.exported_names

    @functools.cached_property
    def exported_names(self):
        names = set()
        for statement in self.root.named_children:
            if statement.type == "export_statement" and field(statement, "source") is None:
                value = field(statement, "value")
                names.update([text_of(value)] if value is not None and value.type == "identifier" else [])
                for clause in statement.named_children:
                    names.update(text_of(field(item, "name")) for item in inner_nodes(clause)
                                 if clause.type == "export_clause" and field(item, "name") is not None)
        return names


class Shapes:
    """Text and work of each statement of a function: a name the function declares is "_", a name of the module what it stands
    for. names: the own names in the order of their use, so that a swap of two variables is seen."""

    def __init__(self, code, function, depth=0):
        self.code, self.depth, self.local_names, self.names, self.by_statement = code, depth, declared_names(function), [], {}

    def shape_of(self, node):
        """(text, size)"""
        shape = self.by_statement[node.id] = self.made_shape(node)
        return shape

    def known(self, node):
        """A statement under a part the text leaves out, an annotation or a piece the parser could not read, has no shape yet."""
        return self.by_statement.get(node.id) or self.shape_of(node)

    def made_shape(self, node):
        kind = node.type
        if kind in script.WRAPPED and kind != "jsx_expression" and inner_nodes(node):
            return self.shape_of(unwrapped(node)) if kind != "await_expression" else self.wrapped("await", self.shape_of(inner_nodes(node)[0]))
        if kind in ("identifier", "shorthand_property_identifier", "shorthand_property_identifier_pattern", "this", "undefined"):
            return self.name_shape(kind, text_of(node))
        if kind in ("string", "number", "regex", "null", "true", "false"):
            return "'" + script.string_value(node) if kind == "string" else text_of(node), 1
        if kind == "jsx_text":
            words = " ".join(text_of(node).split())
            return "words:" + words if words else "", 1 if words else 0
        is_style = kind == "jsx_attribute" and STYLE_ATTRIBUTE.match(text_of(node.named_children[0])) is not None
        texts, size, is_static = [], 0 if kind in UNCOUNTED else 1, kind.startswith("jsx_")
        for kid in node.children:
            if kid.type in TYPES_ONLY:
                continue
            if not kid.is_named:
                if kid.type not in QUIET_WORDS:
                    texts.append(kid.type)
                continue
            if kid.type in ("property_identifier", "string_fragment", "statement_identifier", "private_property_identifier", "escape_sequence"):
                texts.append("." + text_of(kid))
                continue
            text, more = self.shape_of(kid)
            if text:
                texts.append(text)
            size += more
        if is_style or is_static and is_shown_as_written(node):
            size = 0   # <Skeleton height="24px"/>: markup without a value of the program is no work, however long it is
        return "{}({})".format(kind, ",".join(texts)), 0 if is_wiring(node) else size

    @staticmethod
    def wrapped(word, shape):
        return "{}({})".format(word, shape[0]), shape[1]

    def name_shape(self, kind, name):
        if name in self.local_names and kind != "undefined":
            self.names.append(name)
            return ("_" if kind == "identifier" else "_:" + name), 1   # {name} is a field of this name too
        return "N:" + (self.code.meaning(name, self.depth) if self.depth < 3 else name), 1


def statements_of(block):
    return [kid for kid in inner_nodes(block) if kid.type not in TYPES_ONLY]


def statement_lists(body):
    """The list and every list of statements inside it, not those of functions with a body. The children of an element are
    statements under each other too."""
    yield body
    pending = list(body)
    while pending:
        node = pending.pop()
        if node.type == "statement_block" or node.type in ("switch_case", "switch_default"):
            inside = [kid for kid in statements_of(node) if kid != field(node, "value")]
        elif node.type == "jsx_element":
            inside = [kid for kid in inner_nodes(node) if kid.type not in ("jsx_opening_element", "jsx_closing_element")
                      and (kid.type != "jsx_text" or text_of(kid).strip())]
        else:
            inside = []
        if inside:
            yield inside
        elif node.type != "jsx_element" and (node.type in ("return_statement", "jsx_expression", "arrow_function", "binary_expression",
                                                           "parenthesized_expression", "ternary_expression")):
            root = [kid for kid in inner_nodes(node) if kid.type in ("jsx_element", "jsx_self_closing_element")]
            if root:
                yield root
        pending.extend(kid for kid in node.named_children
                       if kid.type not in script.FUNCTIONS or script.is_markup(field(kid, "body") or kid))


@functools.lru_cache(maxsize=KEPT_TREES)
def code_of(path):
    try:
        with open(path, "rb") as source_file:
            return ScriptCode(path, source_file.read())
    except (OSError, ValueError):
        return ScriptCode(path, b"")


@functools.lru_cache(maxsize=8192)
def texts_of_script(path, line, name):
    return code_of(path).literal_texts(line, name)


# ---- names that mean something else in the other module ----
def bound_names(own, other, names):
    """The names both functions read that stand for something else in the module of the other one."""
    codes = [code_of(entry.file) for entry in (own, other)]
    return [name for name in names if codes[0].meaning(name) != codes[1].meaning(name)]


# ---- where one function for both could live ----
def kind_of_work(own, region=None):
    """"component" when the lines show markup, "hook" when they call one, else "function"."""
    if region is None and own.kind in ("component", "hook"):
        return own.kind
    first, last = region.own_lines if region is not None else (own.line, own.end_line)
    node, kinds = code_of(own.file).functions.get((own.line, own.name)), set()
    pending = [node] if node is not None else []
    while pending:
        node = pending.pop()
        if line_of(node) > last or node.end_point[0] + 1 < first:
            continue
        if first <= line_of(node) <= last:
            if node.type in ("jsx_element", "jsx_self_closing_element"):
                kinds.add("component")
            elif node.type == "call_expression" and FRAMEWORK_HOOK.search(text_of(field(node, "function"))):
                kinds.add("hook")
        pending.extend(node.named_children)
    return "component" if "component" in kinds else "hook" if "hook" in kinds else "function"


def is_importable(own, other):
    """Can the file of own import the other function as it is, by the way the imports of the project go?"""
    return not other.is_nested and other.kind != "method" and not ENTRY_PATTERN.search(other.file) \
        and code_of(other.file).is_exported(other.line, other.name) and script_modules().may_import(own.file, other.file)


def needed_files(entry, region):
    """The files of the project the lines take a name from: one function for them needs these too."""
    code, found = code_of(entry.file), set()
    pending = [code.functions.get((entry.line, entry.name))]
    first, last = region.own_lines if region is not None else (entry.line, entry.end_line)
    while pending:
        node = pending.pop()
        if node is None or line_of(node) > last or node.end_point[0] + 1 < first or node.type in TYPES_ONLY:
            continue
        if node.type == "identifier" and first <= line_of(node) <= last:
            meant = code.names.get(text_of(node))
            if meant is not None and meant[0] == "import":
                found.add(script_modules().home_of(entry.file, *meant[1:])[0])
        pending.extend(node.named_children)
    return frozenset(found - {None})


def are_shipped_apart(own, other):
    """Two programs of one repository that share nothing: each has its package.json, or one has none, and no file of the
    one side is imported by the other or by both."""
    modules = script_modules()
    if any(PLAIN_MODULE_PATTERN.search(one.file) and another.file.endswith((".ts", ".tsx")) for one, another in ((own, other), (other, own))):
        return True
    folders = [modules.package_folder(entry.file) for entry in (own, other)]
    if folders[0] == folders[1]:
        return False
    if all(BUILD_FILE_PATTERN.search(entry.file) for entry in (own, other)) or modules.are_mirrored(own.file, other.file):
        return True
    if all(map(modules.is_published, folders)) and not modules.imported_between(*folders) and not modules.imported_between(*reversed(folders)):
        return True   # two libraries: one of them would get a dependency its users have to install
    _, own_step, other_step = parted(own.file, other.file)
    return not modules.imported_between(own_step, other_step) and not modules.imported_between(other_step, own_step) \
        and not any(modules.common_place(own.file, other.file, kind) for kind in ("function", "component", "hook"))


def script_advice(own, other, holes, region=None, is_helper=False):
    """What to do. region: only these lines are the same; is_helper: they are all of the other function."""
    kind = kind_of_work(own, region)
    parameter = "" if not holes else " with a prop for what differs" if kind == "component" else " with a parameter for what differs"
    use = "use it" if kind == "component" else "call it"
    if (region is None or is_helper) and (own.file == other.file and not other.is_nested and other.kind != "method" or is_importable(own, other)):
        return "{} {} from {}{}".format("use" if kind == "component" else "call", other.short_name, other.file,
                                        "" if not holes else ", " + parameter.strip()) if own.file != other.file else \
            "keep {}{} and {} in both places".format(other.short_name, parameter, use)
    if own.file == other.file:
        if own.kind == other.kind == "method" and own.owner == other.owner:
            return "make one method{} and call it in both places".format(parameter)
        return "make one {} of this file{} and {} in both places".format(kind, parameter, use)
    place = script_modules().common_place(own.file, other.file, kind, needed_files(own, region))
    where = "in {}/, both files may import from there".format(place) if place else \
        "in a module both files may import"
    return "make one {}{} {}".format(kind, parameter, where)
