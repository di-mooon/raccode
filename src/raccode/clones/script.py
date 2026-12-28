"""JavaScript and TypeScript front end of the search of copies: functions, methods, components and hooks of a file as
statement trees (a module of clones/api.py). Needs the packages tree-sitter, tree-sitter-javascript and
tree-sitter-typescript.

Run by clones/api.py for the script files of a project.

The words of the tree are those of the Python front end (clones/python.py), so the normal form, the value graph and the
common template are the same code. What JavaScript writes in its own way is said in these words: rows.push(x) is
append, rows.map(x => x.id) is a comprehension, rows.some(...) is any(...), a?.b is a.b, a ?? b is a choice, a callback
with a body is a nested function that stands before its statement.
"""
import collections
import functools
import importlib
import re

from raccode.clones.tree import (
    COMPARISONS, EMPTY, NONE, Node, NormalForm, Step, Unit, choice, compared, glued_text, joined, mentions, negated,
)

NEVER_TEMPORARY = 2   # counted as written twice: a parameter, a caught error, the name of a nested function
SCRIPT_ENDINGS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts")
FUNCTIONS = {"function_declaration", "generator_function_declaration", "function_expression", "generator_function",
             "arrow_function", "method_definition"}
SAID_FUNCTIONS = {"function_declaration", "generator_function_declaration"}
CLASSES = {"class_declaration", "abstract_class_declaration", "class"}
NAMES = {"identifier", "member_expression"}
WRAPPED = {"parenthesized_expression", "await_expression", "as_expression", "satisfies_expression", "non_null_expression",
           "type_assertion", "jsx_expression", "computed_property_name"}   # the same value as the expression inside
BINARY = {"+": "Add", "-": "Sub", "*": "Mult", "/": "Div", "%": "Mod", "**": "Pow", "&": "BitAnd", "|": "BitOr",
          "^": "BitXor", "<<": "LShift", ">>": "RShift", ">>>": "URShift"}
DEFAULTED = {"assignment_pattern", "object_assignment_pattern"}
LOOPS = {"for_statement", "for_in_statement", "while_statement", "do_statement"}
WRAPPER = re.compile(r"memo|forwardRef|observer|useCallback|debounce|throttle|with[A-Z]\w*")   # they return the function they got
WRITTEN_BY = {"variable_declarator": "name", "for_in_statement": "left", "catch_clause": "parameter",
              "function_declaration": "name", "generator_function_declaration": "name", "class_declaration": "name"}
NO_EFFECT = {"identifier", "undefined", "null", "true", "false", "number", "string", "member_expression", "this"}
COMPARED = {"===": "Eq", "==": "Eq", "!==": "NotEq", "!=": "NotEq", "<": "Lt", "<=": "LtE", ">": "Gt", ">=": "GtE",
            "in": "In"}
SEARCHES = {"some": "any", "every": "all"}
NAMED_BY = {"variable_declarator": "name", "public_field_definition": "name", "field_definition": "property",
            "pair": "key", "assignment_expression": "left"}
DRAWING = re.compile(r"svg$|\w*(Svg|SvgIcon|IconWrapper)$")
STYLE_MAKER = re.compile(r"(styled|css|keyframes|(make|create|use)\w*Styles?|createGlobalStyle|cva|tv|defineStyle\w*|defineRecipe)$")
KEPT_VALUES = ("identifier", "this", "null", "undefined", "true", "false", "number", "string")
MADE_BY_A_BUILD = re.compile(rb"""^Object\.defineProperty\(exports, ["']__esModule["']|^(?:var|const) __(?:commonJS|webpack_modules__|defProp|awaiter) = """, re.MULTILINE)
NUMBERED_NAME = re.compile(rb"^(?:async )?(?:function|const|var|let|class) (\w+\$\d+)\b", re.MULTILINE)
HOOK_NAME = re.compile(r"use[A-Z]\w*$")   # not useEffect(), a function given to that hook


PACKAGES = ("tree_sitter", "tree_sitter_javascript", "tree_sitter_typescript")


@functools.lru_cache(maxsize=None)
def missing_packages():
    """Those that JavaScript and TypeScript cannot be read without. Imported, not only looked for: a file made for another
    Python or a Windows library that is not there shows only then."""
    missing = []
    for name in PACKAGES:
        try:
            importlib.import_module(name)
        except ModuleNotFoundError:
            missing.append(name)
        except ImportError as error:
            missing.append("{} (it is there and cannot start: {})".format(name, " ".join(str(error).split())[:120]))
    return missing


def parsers():
    """File ending -> parser of its grammar; made once, on the first script file."""
    if not PARSERS:
        import tree_sitter
        import tree_sitter_javascript
        import tree_sitter_typescript
        plain, typed, markup = (tree_sitter.Parser(tree_sitter.Language(grammar)) for grammar in (
            tree_sitter_javascript.language(), tree_sitter_typescript.language_typescript(),
            tree_sitter_typescript.language_tsx()))
        PARSERS.update({ending: markup if ending == ".tsx" else typed if "t" in ending else plain
                        for ending in SCRIPT_ENDINGS})
    return PARSERS


PARSERS = {}


def parse_script(path, source):
    """source: bytes. A file the grammar reads only in part is read too: the functions around the gap are whole."""
    return parsers()["." + path.rsplit(".", 1)[-1]].parse(source)


def text_of(node):
    return node.text.decode("utf-8", "replace")


def line_of(node):
    return node.start_point[0] + 1


def inner_nodes(node):
    return [kid for kid in node.named_children if kid.type != "comment"]


def field(node, name):
    return node.child_by_field_name(name)


def has_word(node, word):
    """async, *, get: words of the grammar without a field of their own."""
    return any(kid.type == word for kid in node.children)


def is_plain_read(value):
    """a.b.c: read twice it is the same, load(a).b is not."""
    while value.kind == "attr":
        value = value.kids[0]
    return value.kind in ("local", "global")


def array_items(node):
    """Items of an array or of its pattern by position, None for a hole: const [, setOpen] = useState(false)."""
    items, last = [], None
    for kid in node.children:
        if kid.type == ",":
            items.append(last)
            last = None
        elif kid.is_named and kid.type != "comment":
            last = kid
    return [*items, last] if last is not None else items


def targets_of(pattern):
    """The names and places a pattern writes."""
    if pattern.type in DEFAULTED:
        return targets_of(field(pattern, "left"))
    if pattern.type == "pair_pattern":
        return targets_of(field(pattern, "value"))
    if pattern.type in ("object_pattern", "array_pattern", "rest_pattern"):
        return [target for item in inner_nodes(pattern) for target in targets_of(item)]
    return [pattern]


def rest_target(pattern):
    """The rest of {password, ...user} is a user without the password."""
    keys = [field(item, "key") if item.type == "pair_pattern" else field(item, "left") if item.type in DEFAULTED else item
            for item in inner_nodes(pattern)]
    rest = next((item for item in inner_nodes(pattern) if item.type == "rest_pattern"), None)
    left_out = sorted(key_text(key) for key, item in zip(keys, inner_nodes(pattern)) if item is not rest)
    return rest, [Node("const", repr(key), (), line_of(pattern)) for key in left_out]


def has_default(pattern):
    return pattern.type in DEFAULTED or any(map(has_default, pattern.named_children))


def is_row_of_names(pattern):
    """[key, value]: the same as a tuple of names."""
    return pattern.type == "array_pattern" and all(
        item is not None and item.type == "identifier" for item in array_items(pattern))


def given_parameters(function):
    """[(pattern, default)] of a function."""
    single, listed = field(function, "parameter"), field(function, "parameters")
    if single is not None:
        return [(single, None)]
    found = []
    for parameter in inner_nodes(listed) if listed is not None else ():
        pattern, default = parameter, None
        if parameter.type in ("required_parameter", "optional_parameter"):
            pattern, default = field(parameter, "pattern"), field(parameter, "value")
        elif parameter.type == "assignment_pattern":
            pattern, default = field(parameter, "left"), field(parameter, "right")
        if pattern is not None and pattern.type != "this":
            found.append((pattern, default))
    return found


def names_written_in(function):
    """Names a function declares: in its body they are not those of the function around it. A function inside it has its
    own."""
    names, pending = {text_of(target) for pattern, _ in given_parameters(function) for target in targets_of(pattern)}, \
        [field(function, "body")]
    while pending:
        node = pending.pop()
        pattern = field(node, WRITTEN_BY[node.type]) if node.type in WRITTEN_BY else None
        if pattern is not None:
            names.update(text_of(target) for target in targets_of(pattern))
        if node.type not in FUNCTIONS:
            pending.extend(node.named_children)
    return names


def is_called_by_name(function):
    """Who calls it writes the names of the fields: a component, const save = ({id}) => ..., also inside memo(...) and
    others that only wrap a function. A function given to rows.map(), to then() or as {onSuccess: ...} gets a row."""
    place, holder = function.parent, function
    while place.type in WRAPPED or place.type in ("pair", "object"):
        place, holder = place.parent, place
    if place.type == "assignment_expression":
        return field(place, "left").type == "identifier"   # window.onmessage = ({data}) => ... is given an event
    if place.type != "arguments":
        return True
    called = field(place.parent, "function")
    return called is not None and holder.type != "object" \
        and WRAPPER.fullmatch(text_of(called).rsplit(".", 1)[-1]) is not None


def is_left(statement):
    """The code after this statement of a switch is not reached from it."""
    if statement.type in ("break_statement", "return_statement", "throw_statement", "continue_statement"):
        return True
    if statement.type == "statement_block":
        return bool(inner_nodes(statement)) and is_left(inner_nodes(statement)[-1])
    if statement.type == "if_statement" and field(statement, "alternative") is not None:
        return is_left(field(statement, "consequence")) and is_left(inner_nodes(field(statement, "alternative"))[-1])
    if statement.type == "try_statement" and field(statement, "handler") is not None:
        return is_left(field(statement, "body")) and is_left(field(field(statement, "handler"), "body"))
    return False


def returns_from_a_loop(node, in_loop=False):
    """A return that ends more than one turn of the loop around the function."""
    return any(kid.type == "return_statement" and in_loop or returns_from_a_loop(kid, in_loop or kid.type in LOOPS)
               for kid in node.named_children if kid.type not in FUNCTIONS)


def unwrapped(node):
    while node.type in WRAPPED:
        kids = inner_nodes(node)
        if not kids:
            break
        node = kids[-1] if node.type == "type_assertion" else kids[0]
    return node


# ---- which functions a file has ----
def iterate_functions(root):
    """(function, qualified name, class name, is nested in a function) of every function with a name, and of every
    function given to a call: router.get("/x", async (req, res) => {...}) is called router.get(/x)."""
    pending = [(root, "", "", False)]
    while pending:
        node, prefix, owner, is_nested = pending.pop()
        for child in reversed(node.named_children):
            kind = child.type
            if kind in FUNCTIONS:
                name = function_name(child)
                if name:
                    yield child, prefix + name, owner if in_class(child) else "", is_nested
                pending.append((child, prefix + (name + "." if name else ""), "", True))
            elif kind in CLASSES:
                name = class_name(child)
                pending.append((child, prefix + (name + "." if name else ""), name, is_nested))
            else:
                pending.append((child, prefix, owner, is_nested))


def in_class(function):
    return function.type == "method_definition" and function.parent.type == "class_body" \
        or function.parent.type in ("public_field_definition", "field_definition")


def class_name(node):
    """class A {}, const A = class {}, export default class {}"""
    own = field(node, "name")
    if own is None and node.parent.type == "variable_declarator":
        own = field(node.parent, "name")
    return text_of(own) if own is not None else "default" if node.parent.type == "export_statement" else ""


def function_marks(function, name):
    """The marks of the Python front end. async: it awaits, so a function that does not cannot do its work (a function
    inside it that awaits does not count: a component is not async because a handler is); super: it calls the method it
    overrides; decorated: a call of it does more than its body."""
    marks, pending = set(), [field(function, "body")]
    while pending:
        node = pending.pop()
        if node.type in FUNCTIONS:
            continue
        pending.extend(node.named_children)
        if node.type == "await_expression" or node.type == "for_in_statement" and has_word(node, "await"):
            marks.add("async")
        elif node.type == "call_expression":
            called = field(node, "function")
            if called.type == "super" and name == "constructor" or called.type == "member_expression" \
                    and field(called, "object").type == "super" and text_of(field(called, "property")) == name:
                marks.add("super")
    before = function.prev_named_sibling
    while before is not None and before.type == "comment":
        before = before.prev_named_sibling
    if has_word(function, "decorator") or before is not None and before.type == "decorator":
        marks.add("decorated")
    return marks


def function_name(function):
    own = field(function, "name")
    if own is not None:
        return key_text(own)
    place, called = function.parent, ""
    while place is not None:
        if place.type == "arguments":   # memo(forwardRef((props) => ...)), useCallback(() => ..., [])
            call = place.parent
            called = called or call_words(call, place)
            place = call.parent
        elif place.type in WRAPPED:
            place = place.parent
        else:
            break
    if place is None:
        return called
    if place.type in NAMED_BY:
        target = field(place, NAMED_BY[place.type])
        if target is not None and target.type not in ("object_pattern", "array_pattern"):
            name = key_text(target)
            if called and place.type == "assignment_expression":
                return called
            return re.sub(r"^(module\.)?exports\.|^.*\.prototype\.", "", name)
    if place.type == "export_statement" and not called:
        return "default"
    return called


def call_words(call, arguments):
    function = field(call, "function")
    if function is None:
        return ""
    first = next(iter(inner_nodes(arguments)), None)
    words = string_value(first) if first is not None and first.type == "string" else ""
    return "{}({})".format(chain_words(function), words)


def chain_words(node):
    """api.list().then of api.list({page}).then: the names of a chain of calls without what they are given."""
    node = unwrapped(node)
    if node.type == "member_expression":
        before = chain_words(field(node, "object"))
        words = "{}.{}".format(before, text_of(field(node, "property"))) if before else text_of(field(node, "property"))
        return words if len(words) <= 60 else text_of(field(node, "property"))
    if node.type == "call_expression":
        return chain_words(field(node, "function")) + "()"
    return text_of(node) if node.type in ("identifier", "this", "super", "import") else ""


def key_text(node):
    return string_value(node) if node.type == "string" else text_of(node)


def string_value(node):
    return "".join(text_of(kid) for kid in node.named_children)


def units_of(syntax_tree, file_path):
    """Units of every function of the file, in the order of their lines."""
    units = []
    for function, name, owner, is_nested in sorted(iterate_functions(syntax_tree.root_node),
                                                   key=lambda found: found[0].start_byte):
        if field(function, "body") is None or function.end_byte - function.start_byte < 60:
            continue   # an overload, or too short to be compared
        if is_style(function) or is_drawing(function) or only_keeps_what_it_gets(function):
            continue
        try:
            form = FunctionForm(function)
        except RecursionError:   # generated code: thousands of nested expressions
            continue
        last = name.rsplit(".", 1)[-1]
        kind = "method" if owner else "hook" if HOOK_NAME.match(last) else \
            "component" if last[:1].isupper() and form.has_markup else "function"
        units.append(Unit(name, file_path, line_of(function), function.end_point[0] + 1, kind, owner,
                          functools.partial(content_of, form, function, last), is_nested))
    return units


def is_drawing(function):
    """A component that is one <svg>: an icon has a file of its own, and only its paths say what it is."""
    body = field(function, "body")
    for node in inner_nodes(body) if body.type == "statement_block" else [body]:
        if node.type == "return_statement" and inner_nodes(node):
            node = inner_nodes(node)[0]
        while node is not None:   # <span><svg>...</svg></span>
            if node.type == "parenthesized_expression" and inner_nodes(node):
                node = inner_nodes(node)[0]
                continue
            if node.type not in ("jsx_element", "jsx_self_closing_element"):
                break
            opened = node.named_children[0] if node.type == "jsx_element" else node
            name = field(opened, "name")
            if name is not None and DRAWING.match(text_of(name)):
                return not any(True for _ in iterate_functions(body))   # with a handler it does more than draw
            inside = [kid for kid in inner_nodes(node) if kid.type in ("jsx_element", "jsx_self_closing_element")]
            node = inside[0] if len(inside) == 1 else None
    return False


def only_keeps_what_it_gets(function):
    """constructor(api, log) { super(api); this.api = api; this.rows = []; }: every class starts so, there is no work to share."""
    if function.type != "method_definition" or text_of(field(function, "name")) != "constructor":
        return False
    for statement in inner_nodes(field(function, "body")):
        inside = inner_nodes(statement) if statement.type == "expression_statement" else []
        kept = inside[0] if len(inside) == 1 else None
        if kept is None or kept.type not in ("assignment_expression", "call_expression"):
            return False
        if kept.type == "call_expression":
            if field(kept, "function").type != "super":
                return False
            continue
        to, value = field(kept, "left"), unwrapped(field(kept, "right"))
        while value.type == "member_expression":   # this.url = options.url
            value = field(value, "object")
        if to.type != "member_expression" or field(to, "object").type != "this" or value.type not in KEPT_VALUES \
                and not (value.type in ("object", "array") and not inner_nodes(value)):
            return False
    return True


def is_style(function):
    """styled(Button)(({theme}) => ({...})), makeStyles(() => ({...})): how a thing looks, not what it does."""
    call = function.parent.parent if function.parent.type == "arguments" else None
    while call is not None and call.type == "call_expression":
        call = field(call, "function")
        call = field(call, "object") if call.type == "member_expression" else call
        if call.type == "identifier" and STYLE_MAKER.match(text_of(call)):
            return True
    return False


def content_of(form, function, name):
    return form.parameters, form.steps, functools.partial(function_marks, function, name)


def classes_of(syntax_tree):
    """[name, line, end line, names of the bases as written] of every class with a name."""
    classes, pending = [], [syntax_tree.root_node]
    while pending:
        node = pending.pop()
        pending.extend(node.named_children)
        name = class_name(node) if node.type in CLASSES else ""
        if name:
            bases = [base for part in inner_nodes(node) if part.type == "class_heritage" for base in base_nodes(part)]
            classes.append([name, line_of(node), node.end_point[0] + 1, [text_of(base) for base in bases]])
    return sorted(classes, key=lambda found: found[1])


def base_nodes(heritage):
    """class A extends B<T> implements C: only B, an interface has no code to share."""
    for part in inner_nodes(heritage):
        if part.type == "extends_clause":   # TypeScript
            yield from (value for value in part.children_by_field_name("value") if value.type in NAMES)
        elif part.type in NAMES:   # JavaScript
            yield part


def is_same(own, other):
    """The same value with the same variables: the key of a node leaves their names out."""
    return own.key == other.key and own.value == other.value and all(map(is_same, own.kids, other.kids))


def without_bool(test):
    if test.kind == "call" and test.value == "!!":
        return without_bool(test.kids[1])
    if test.kind in ("and", "or"):
        return joined(test.kind, [without_bool(kid) for kid in test.kids], test.line)
    return negated(without_bool(test.kids[0])) if test.kind == "not" else test


# What the exits mean at a place: a return goes on with the next row (the function of forEach), a break leaves a switch,
# the steps a continue still does (the i++ of a for), the labels of the loops around it, the nearest one last.
Exits = collections.namedtuple("Exits", "return_goes_on in_switch before_continue labels")
PLAIN_EXITS = Exits(False, False, (), ())


class FunctionForm:
    """parameters and steps (the normal form) of one function."""

    def __init__(self, function):
        self.loads, self.stores, self.locals = collections.Counter(), collections.Counter(), {"this"}
        self.has_markup, self.waiting, self.made_names = False, [], 0
        self.fields = {}   # name -> what it reads, inside of ({id}) => ...: id is a field of the row
        self.exits = PLAIN_EXITS
        self.collect_names(function)
        self.locals.update(self.stores)
        self.stores["this"] = NEVER_TEMPORARY
        self.parameters, before = self.parameter_list(function, is_called_by_name(function))
        self.steps = NormalForm([*before, *self.body_of(function)], self.loads, self.stores).steps

    def collect_names(self, function):
        """Reads and writes of every name: a name in a declaration, a parameter or a pattern is a write."""
        pending = [(function, "")]
        while pending:
            node, role = pending.pop()
            kind = node.type
            if kind == "identifier":
                name = text_of(node)
                if role:
                    self.stores[name] += NEVER_TEMPORARY if role == "parameter" else 1
                else:
                    self.loads[name] += 1
            elif kind == "shorthand_property_identifier":
                self.loads[text_of(node)] += 1
            elif kind == "shorthand_property_identifier_pattern":
                self.stores[text_of(node)] += NEVER_TEMPORARY if role == "parameter" else 1
            elif kind == "type_annotation" or kind == "type_arguments" or kind == "type_parameters":
                continue
            else:
                for position, kid in enumerate(node.children):
                    if kid.is_named and kid.type != "comment":
                        pending.append((kid, self.name_role(node, position, role)))

    @staticmethod
    def name_role(node, position, role):
        """What the names under this child are: "" read, "name" written, "parameter" written and never temporary."""
        kind, place = node.type, node.field_name_for_child(position)
        if kind == "variable_declarator":
            return "name" if place == "name" else ""
        if kind in ("formal_parameters", "required_parameter", "optional_parameter"):
            return "" if place in ("value", "decorator") else "parameter"
        if kind in FUNCTIONS:
            return "parameter" if place in ("name", "parameter") else ""
        if kind == "catch_clause":
            return "parameter" if place == "parameter" else ""
        if kind == "for_in_statement":
            return "name" if place == "left" else ""
        if kind in ("object_pattern", "array_pattern", "rest_pattern"):
            return role
        if kind == "pair_pattern":
            return role if place == "value" else ""
        if kind in ("assignment_pattern", "object_assignment_pattern"):
            return role if place == "left" else ""
        if kind in ("class_declaration", "class"):
            return "parameter" if place == "name" else ""
        return ""

    # ---- names and patterns ----
    def local(self, name, line):
        return Node("local", name, (), line)

    def name(self, name, line):
        if name == "undefined":
            return Node("const", "None", (), line)
        if name in self.fields:
            return self.fields[name]
        return Node("local" if name in self.locals else "global", name, (), line)

    def made_name(self, line, reads):
        """A name for a value the source gives no name to: never one a person could write."""
        self.made_names += 1
        name = "#{}".format(self.made_names)
        self.locals.add(name)
        self.loads[name], self.stores[name] = reads, 1
        return self.local(name, line)

    def parameter_list(self, function, by_name=False):
        """(names, steps before the body). by_name: the fields of a pattern are parameters, see is_called_by_name; else
        they are fields of its data: ({id}) => ... reads id of the row."""
        names, before, outer = [], [], self.waiting
        self.waiting = []
        for pattern, default in given_parameters(function):
            line = line_of(pattern)
            if pattern.type == "rest_pattern" and inner_nodes(pattern)[0].type == "identifier":
                own = self.local(text_of(inner_nodes(pattern)[0]), line)
                names.append(own.value)
                made = [Step("rest", "", (own,), line)]
            elif pattern.type == "identifier":
                own, made = self.local(text_of(pattern), line), []
                names.append(own.value)
            elif by_name and pattern.type == "object_pattern":
                fields = [text_of(target) for target in targets_of(pattern)]
                names.extend(fields)
                own, made = Node("tuple", "", [self.local(name, line) for name in fields], line), self.default_steps(pattern)
            else:
                own = self.made_name(line, len(targets_of(pattern)))
                names.append(own.value)
                self.stores[own.value] = NEVER_TEMPORARY
                made = self.fields_as_steps(pattern, own)
            if default is not None:
                made = [Step("default", "", (own, self.expression(default)), line), *made]
            before.extend((*self.taken(), *made))
        self.waiting = outer
        return names, before

    def default_steps(self, pattern):
        """A step for every name of a pattern with a default: ({size = 10}) says as much as (size = 10)."""
        if pattern.type == "pair_pattern":
            return self.default_steps(field(pattern, "value"))
        if pattern.type not in DEFAULTED:
            rest, left_out = rest_target(pattern) if pattern.type == "object_pattern" else (None, ())
            steps = [step for item in inner_nodes(pattern) if item is not rest for step in self.default_steps(item)]
            if rest is not None:
                target = self.local(text_of(inner_nodes(rest)[0]), line_of(rest))
                steps.append(Step("rest", "", (target, *left_out), line_of(rest)))
            return steps
        left, line = field(pattern, "left"), line_of(pattern)
        names = [self.local(text_of(target), line) for target in targets_of(left)]
        target = names[0] if len(names) == 1 else Node("tuple", "", names, line)
        return [Step("default", "", (target, self.expression(field(pattern, "right"))), line), *self.default_steps(left)]

    def fields_as_steps(self, pattern, row):
        """id = row.id for every name of the pattern of a parameter: a name written once, not a parameter any more."""
        for target in targets_of(pattern):
            self.stores[text_of(target)] -= NEVER_TEMPORARY - 1
        return [Step("assign", "", part, line_of(pattern)) for part in self.pattern_parts(pattern, row)]

    def row(self, pattern, is_parameter):
        """(target of a loop, steps at the start of its body)"""
        line = line_of(pattern)
        if is_row_of_names(pattern):
            return Node("tuple", "", [self.local(text_of(item), line) for item in inner_nodes(pattern)], line), []
        if pattern.type not in ("object_pattern", "array_pattern"):
            return self.target(pattern), []
        row = self.made_name(line, len(targets_of(pattern)))
        if is_parameter:
            return row, self.fields_as_steps(pattern, row)
        return row, [Step("assign", "", part, line) for part in self.pattern_parts(pattern, row)]

    def pattern_parts(self, pattern, value):
        """[(target, value)] of a pattern: const {id, name: title} = row is id = row.id and title = row.name."""
        kind, line = pattern.type, line_of(pattern)
        if kind in ("identifier", "shorthand_property_identifier_pattern"):
            return [(self.local(text_of(pattern), line), value)]
        if kind in ("assignment_pattern", "object_assignment_pattern"):
            default = self.expression(field(pattern, "right"))
            return self.pattern_parts(field(pattern, "left"), joined("coalesce", (value, default), line))
        if kind == "rest_pattern":
            return self.pattern_parts(inner_nodes(pattern)[0], value)
        if kind == "pair_pattern":
            return self.pattern_parts(field(pattern, "value"), self.member(value, field(pattern, "key")))
        parts = []
        if kind == "object_pattern":
            rest, left_out = rest_target(pattern)
            for item in inner_nodes(pattern):
                inner = value if item is not rest else Node("rest", "", (value, *left_out), line)
                named = field(item, "left") if item.type == "object_assignment_pattern" else item
                if named.type == "shorthand_property_identifier_pattern":
                    inner = Node("attr", text_of(named), (value,), line)
                parts.extend(self.pattern_parts(item, inner))
            return parts
        if kind == "array_pattern":
            for position, item in enumerate(array_items(pattern)):
                if item is not None:
                    place = Node("const", str(position), (), line)
                    kind = "rest" if item.type == "rest_pattern" else "item"
                    parts.extend(self.pattern_parts(item, Node(kind, "", (value, place), line)))
            return parts
        return [(self.expression(pattern), value)]   # this.x, rows[0]: an assignment to a place

    def member(self, value, key):
        line = line_of(key)
        if key.type == "computed_property_name":
            return Node("item", "", (value, self.expression(key)), line)
        name = key_text(key)
        return Node("attr", "append()" if name == "append" else name, (value,), line)   # append says push, see of_call

    def assigned(self, pattern, value_node, line, end_line):
        """Steps of target = value for every kind of target."""
        value = self.expression(value_node)
        if pattern.type == "array_pattern" and all(item is None or item.type == "identifier" for item in array_items(pattern)):
            names = [EMPTY if item is None else self.local(text_of(item), line) for item in array_items(pattern)]
            return [Step("assign", "", (Node("tuple", "", names, line), value), line, (), end_line)]   # [open, setOpen]
        if pattern.type not in ("object_pattern", "array_pattern"):
            return [Step("assign", "", (self.target(pattern), value), line, (), end_line)]
        steps, count = [], len(targets_of(pattern))
        if (count > 1 or has_default(pattern)) and not is_plain_read(value):
            whole = self.made_name(line, max(count, 2))   # a value read more than once: not a temporary name
            steps.append(Step("assign", "", (whole, value), line, (), end_line))
            value = whole
        steps.extend(Step("assign", "", part, line, (), end_line) for part in self.pattern_parts(pattern, value))
        return steps or [Step("do", "", (value,), line, (), end_line)]

    def target(self, node):
        node = unwrapped(node)
        if node.type == "identifier":
            return self.name(text_of(node), line_of(node))
        return self.expression(node)

    # ---- expressions ----
    def expression(self, node):
        if node is None:
            return EMPTY
        node = unwrapped(node)
        method = self.EXPRESSIONS.get(node.type)
        if method is not None:
            return method(self, node)
        kids = self.expressions(inner_nodes(node))
        return Node(node.type, "" if kids else text_of(node), kids, line_of(node))   # import.meta, #field

    def expressions(self, nodes):
        return [self.expression(node) for node in nodes]

    def of_identifier(self, node):
        return self.name(text_of(node), line_of(node))

    def of_word(self, node):
        value = {"true": "True", "false": "False"}.get(node.type, "None")
        return Node("const", value, (), line_of(node))

    def of_this(self, node):
        return self.name("this", line_of(node))

    def of_super(self, node):
        return Node("global", "super", (), line_of(node))

    def of_string(self, node):
        return Node("const", repr(string_value(node)), (), line_of(node))

    def of_number(self, node):
        return Node("const", text_of(node), (), line_of(node))

    def of_template(self, node):
        parts = [text_of(kid) if kid.type != "template_substitution" else self.expression(inner_nodes(kid)[0])
                 for kid in node.named_children if kid.type != "template_substitution" or inner_nodes(kid)]
        if all(isinstance(part, str) for part in parts):
            return Node("const", repr("".join(parts)), (), line_of(node))
        return glued_text(parts, line_of(node))

    def of_member(self, node):
        return self.member(self.expression(field(node, "object")), field(node, "property"))

    def of_item(self, node):
        return Node("item", "", (self.expression(field(node, "object")), self.expression(field(node, "index"))),
                    line_of(node))

    def of_array(self, node):
        return Node("list", "", [EMPTY if item is None else self.expression(item) for item in array_items(node)], line_of(node))

    def of_spread(self, node):
        return Node("star", "", self.expressions(inner_nodes(node)), line_of(node))

    def of_object(self, node):
        pairs = []
        for item in inner_nodes(node):
            line = line_of(item)
            if item.type == "spread_element":
                key, value = EMPTY, self.expression(inner_nodes(item)[0])
            elif item.type == "shorthand_property_identifier":
                name = text_of(item)
                key, value = Node("const", repr(name), (), line), self.name(name, line)
            elif item.type == "method_definition":
                kind = "get " if has_word(item, "get") else "set " if has_word(item, "set") else ""
                key, value = Node("const", repr(kind + key_text(field(item, "name"))), (), line), self.of_function(item)
            elif item.type == "pair":
                key_node = field(item, "key")
                key = self.expression(key_node) if key_node.type == "computed_property_name" \
                    else Node("const", repr(key_text(key_node)), (), line)
                value = self.expression(field(item, "value"))
            else:
                continue
            pairs.append(Node("pair", "", (key, value), line))
        return Node("dict", "", pairs, line_of(node))

    def of_ternary(self, node):
        made = choice(self.test(field(node, "condition")), self.expression(field(node, "consequence")),
                      self.expression(field(node, "alternative")), line_of(node))
        test, chosen, other = made.kids if made.kind == "choice" else (EMPTY, EMPTY, EMPTY)
        if test.kind == "Eq" and test.kids[1].key == NONE.key and is_same(test.kids[0], other):   # a == null ? b : a
            return joined("coalesce", (other, chosen), line_of(node))
        return made

    def test(self, node):
        """if (!!a) asks what if (a) asks."""
        return without_bool(self.expression(node))

    def of_unary(self, node):
        operator, inner, line = text_of(field(node, "operator")), unwrapped(field(node, "argument")), line_of(node)
        if operator == "!" and inner.type == "unary_expression" and text_of(field(inner, "operator")) == "!":
            operand = self.expression(field(inner, "argument"))
            return operand if operand.kind in COMPARISONS or operand.kind == "not" \
                else Node("call", "!!", (Node("global", "bool", (), line), operand), line)
        operand = self.expression(inner)
        if operator == "!":
            return negated(operand)
        if operator == "-" and operand.kind == "const":
            return Node("const", "-" + operand.value, (), line)
        if operator == "void" and operand.kind == "const":
            return Node("const", "None", (), line)
        return Node("unary", {"-": "USub", "+": "UAdd", "~": "Invert"}.get(operator, operator), (operand,), line)

    def of_update(self, node):
        operator = text_of(field(node, "operator"))
        is_after = node.children[0].type not in ("++", "--")   # rows[i++] reads i, rows[++i] the next one
        return Node("unary", operator + " after" if is_after else operator, (self.expression(field(node, "argument")),),
                    line_of(node))

    def of_yield(self, node):
        return Node("yield", "*" if has_word(node, "*") else "", self.expressions(inner_nodes(node)), line_of(node))

    def of_binary(self, node):
        operator, line = text_of(field(node, "operator")), line_of(node)
        if operator == "+":
            return self.added(node, line)
        left, right = self.expression(field(node, "left")), self.expression(field(node, "right"))
        if operator in ("&&", "||"):
            return joined("and" if operator == "&&" else "or", (left, right), line)
        if operator == "??":   # one node for a chain: written as a choice each link would hold the ones before it twice
            return joined("coalesce", (left, right), line)
        if operator in COMPARED:
            return compared(COMPARED[operator], left, right, line)
        if operator == "instanceof":
            return Node("call", "", (Node("global", "isinstance", (), line), left, right), line)
        return Node("binary", BINARY.get(operator, operator), (left, right), line)

    def added(self, node, line):
        """a + "x" + b is one text with values, a + b a sum. From the left: a + b + "x" adds before it writes."""
        operands, current = [], node
        while current.type == "binary_expression" and text_of(field(current, "operator")) == "+":
            operands.append(field(current, "right"))
            current = unwrapped(field(current, "left"))
        operands = [unwrapped(operand) for operand in (current, *reversed(operands))]
        texts = [position for position, operand in enumerate(operands) if operand.type in ("string", "template_string")]
        numbers = operands[:texts[0]] if texts else operands
        parts = [string_value(operand) if operand.type == "string" else self.expression(operand) for operand in operands]
        if len(numbers) > 1:
            total = parts[0]
            for part in parts[1:len(numbers)]:
                total = Node("binary", "Add", (total, part), line)
            parts[:len(numbers)] = [total]
        return glued_text(parts, line) if texts else parts[0]

    def of_sequence(self, node):
        return Node("tuple", "", self.expressions(inner_nodes(node)), line_of(node))

    def of_assignment(self, node):
        return Node("walrus", "", (self.target(field(node, "left")), self.expression(field(node, "right"))), line_of(node))

    def of_augmented(self, node):
        operator, target = text_of(field(node, "operator"))[:-1], self.target(field(node, "left"))
        value = Node("binary", BINARY.get(operator, operator), (target, self.expression(field(node, "right"))), line_of(node))
        return Node("walrus", "", (target, value), line_of(node))

    def of_new(self, node):
        arguments = field(node, "arguments")
        return Node("call", "new", (self.expression(field(node, "constructor")),
                                 *self.expressions(inner_nodes(arguments) if arguments is not None else ())),
                    line_of(node))

    def of_call(self, node):
        function, arguments, line = unwrapped(field(node, "function")), field(node, "arguments"), line_of(node)
        if arguments.type == "template_string":   # sql`...`
            return Node("call", "", (self.expression(function), self.expression(arguments)), line)
        given = inner_nodes(arguments)
        if function.type == "member_expression" and given:
            name = text_of(field(function, "property"))
            made = self.comprehension(name, function, given, line) if len(given) == 1 else None
            if made is not None:
                return made
            if name == "push" and len(given) == 1 and given[0].type != "spread_element":
                return Node("call", "", (Node("attr", "append", (self.expression(field(function, "object")),), line),
                                         self.expression(given[0])), line)
        return Node("call", "", (self.expression(function), *self.expressions(given)), line)

    def comprehension(self, name, function, given, line):
        """rows.filter(f).map(g), rows.some(f), rows.find(f) with a function written in place of f."""
        if name not in ("map", "filter", "find", "flatMap", *SEARCHES):
            return None
        patterns, body = self.short_function(given[0])
        if body is None or len(patterns) != 1:
            return None
        rows = self.expression(field(function, "object"))
        (element,), value = self.with_parameters(patterns, body, is_row_of_names(patterns[0]))
        value = without_bool(value) if name in ("filter", "find", *SEARCHES) else value
        conditions = value.kids if value.kind == "and" else (value,)
        if name in ("map", "flatMap"):
            conditions = ()
            if rows.kind == "comp" and rows.kids[0].kind == element.kind == "local" and len(rows.kids) == 2 \
                    and rows.kids[1].kids[0].kind == "local" and rows.kids[1].kids[0].value == rows.kids[0].value:
                clause = rows.kids[1]   # the rows were filtered before: one comprehension with a condition
                conditions = [renamed(kid, rows.kids[0].value, element.value) for kid in clause.kids[2:]]
                rows = clause.kids[1]
            made = Node("comp", "list", (value, Node("gen", "", (element, rows, *conditions), line)), line)
            return made if name == "map" else Node("call", "", (Node("attr", "flat", (made,), line),), line)
        if name == "some":
            return self.search_call("any", value, Node("gen", "", (element, rows), line), line)
        if name == "every":
            return self.search_call("all", value, Node("gen", "", (element, rows), line), line)
        clause = Node("gen", "", (element, rows, *conditions), line)
        if name == "filter":
            return Node("comp", "list", (element, clause), line)
        return Node("call", "", (Node("global", "next", (), line), Node("comp", "", (element, clause), line), NONE), line)

    @staticmethod
    def search_call(name, value, clause, line):
        return Node("call", "", (Node("global", name, (), line), Node("comp", "", (value, clause), line)), line)

    @staticmethod
    def short_function(node):
        """(patterns of the parameters, returned expression) of a function that only returns a value, else ((), None)."""
        node = unwrapped(node)
        if node.type not in ("arrow_function", "function_expression", "method_definition"):
            return (), None
        body, given = field(node, "body"), given_parameters(node)
        if any(default is not None or pattern.type == "rest_pattern" for pattern, default in given):
            return (), None
        if body.type == "statement_block":
            statements = inner_nodes(body)
            if len(statements) != 1 or statements[0].type != "return_statement" or not inner_nodes(statements[0]):
                return (), None
            body = inner_nodes(statements[0])[0]
        return [pattern for pattern, _ in given], body

    def with_parameters(self, patterns, body, as_tuple=False):
        """(parameters, value) of a function that only returns a value; a field of a pattern is read from its row."""
        parameters, fields, names = [], {}, set()
        for pattern in patterns:
            line, targets = line_of(pattern), [text_of(target) for target in targets_of(pattern)]
            names.update(targets)
            if pattern.type == "identifier":
                parameters.append(self.local(targets[0], line))
            elif as_tuple:
                parameters.append(Node("tuple", "", [self.local(name, line) for name in targets], line))
            else:
                row = self.made_name(line, len(targets))
                parameters.append(row)
                fields.update((target.value, value) for target, value in self.pattern_parts(pattern, row))
        outer = self.fields
        self.fields = {**{name: value for name, value in outer.items() if name not in names}, **fields}
        value, self.fields = self.expression(body), outer
        return parameters, value

    def of_function(self, node):
        """A function as a value: an expression body is a lambda, a body with statements a nested function that is
        defined before the statement it stands in."""
        line, (patterns, body) = line_of(node), self.short_function(node)
        if body is not None:
            parameters, value = self.with_parameters(patterns, body)
            return Node("lambda", "", (*parameters, value), line)
        name = self.made_name(line, 1)
        self.stores[name.value] = NEVER_TEMPORARY
        self.waiting.append(self.nested(node, name))
        return name

    def nested(self, function, name):
        outer = self.fields
        if outer:
            own = names_written_in(function)
            self.fields = {field_name: value for field_name, value in outer.items() if field_name not in own}
        names, before = self.parameter_list(function)
        steps, line = [*before, *self.body_of(function)], line_of(function)
        self.fields = outer
        return Step("def", "", (name, Node("tuple", "", [self.local(one, line) for one in names], line)), line,
                    (("def", steps),), function.end_point[0] + 1)

    def of_class(self, node):
        """Its methods are units of their own; here it is one value that is equal only to the same text."""
        return Node("class", "", (Node("const", repr(" ".join(text_of(node).split())), (), line_of(node)),), line_of(node))

    # ---- markup ----
    def of_element(self, node):
        self.has_markup = True
        head = field(node, "open_tag") if node.type == "jsx_element" else node
        line, kids = line_of(node), self.attributes(head)
        for item in inner_nodes(node) if node.type == "jsx_element" else ():
            if item.type in ("jsx_text", "html_character_reference"):
                words = " ".join(text_of(item).split())
                if words:
                    kids.append(Node("const", repr(words), (), line_of(item)))
            elif item.type.startswith("jsx_") and item.type not in ("jsx_opening_element", "jsx_closing_element") \
                    and (item.type != "jsx_expression" or inner_nodes(item)):
                kids.append(self.expression(item))
        tag, before = self.tag(head, line)
        return Node("element", tag, (*before, *kids), line)

    def attributes(self, head):
        """The attributes of a tag. Their order says nothing."""
        kids = []
        for item in inner_nodes(head):
            if item.type == "jsx_attribute":
                parts = inner_nodes(item)
                value = self.expression(parts[1]) if len(parts) > 1 else Node("const", "True", (), line_of(item))
                kids.append(Node("kw", text_of(parts[0]), (value,), line_of(item)))
            elif item.type == "jsx_expression":
                kids.append(self.expression(item))
        return sorted(kids, key=lambda kid: kid.value) if all(kid.kind == "kw" for kid in kids) else kids

    def tag(self, head, line):
        """(text of the tag, a node for a tag that is a value: <Icon/>, Icon is a parameter)"""
        name = field(head, "name")
        if name is not None and name.type == "identifier" and text_of(name)[:1].isupper() and text_of(name) in self.locals:
            return "", (self.name(text_of(name), line),)
        return text_of(name) if name is not None else "", ()

    # ---- markup a function returns: its elements are statements under each other, so that a part of it is found too ----
    def markup(self, node):
        """The steps of what this expression shows, None when it is no markup: an element with its children as a block,
        {isOpen && <Menu/>} is an if, {rows.map(row => <Row/>)} a loop."""
        node = unwrapped(node)
        if node.type in ("jsx_element", "jsx_self_closing_element"):
            return self.element_steps(node)
        if node.type == "ternary_expression":
            chosen, rejected = field(node, "consequence"), field(node, "alternative")
            if is_markup(chosen) or is_markup(rejected):
                return self.shown_if(node, field(node, "condition"), chosen, rejected)
        elif node.type == "binary_expression" and text_of(field(node, "operator")) == "&&" and is_markup(field(node, "right")):
            return self.shown_if(node, field(node, "left"), field(node, "right"), None)
        elif node.type == "call_expression" and is_markup(node):
            return self.shown_rows(node)
        return None

    def shown(self, node):
        """The same for a branch or a child, which may show no markup but a value."""
        if node is None or unwrapped(node).type in ("null", "undefined", "false"):
            return []
        steps = self.markup(node)
        if steps is not None:
            return steps
        value = self.expression(node)
        return [*self.taken(), Step("show", "", (value,), line_of(node), (), node.end_point[0] + 1)]

    def shown_if(self, node, condition, chosen, rejected):
        test = self.test(condition)
        before = self.taken()
        return [*before, self.step(node, "if", (test,), (("then", self.shown(chosen)), ("else", self.shown(rejected))))]

    def shown_rows(self, node):
        """rows.map((row, index) => <Row/>), its function may have statements before the return."""
        rows = self.expression(field(field(node, "function"), "object"))
        before, callback = self.taken(), unwrapped(inner_nodes(field(node, "arguments"))[0])
        outer = self.fields
        self.fields = {name: value for name, value in outer.items() if name not in names_written_in(callback)}
        targets, inside = [], []
        for pattern, _ in given_parameters(callback):
            target, more = self.row(pattern, True)
            targets.append(target)
            inside.extend(more)
        body, line = field(callback, "body"), line_of(node)
        inside.extend(self.inner(PLAIN_EXITS._replace(return_goes_on=True), inner_nodes(body))
                      if body.type == "statement_block" else self.shown(body))
        self.fields = outer
        target = targets[0] if len(targets) == 1 else Node("tuple", "", targets[::-1], line)
        if len(targets) > 1:   # with the position it is a loop over enumerate(rows), as each_loop makes it
            rows = Node("call", "", (Node("global", "enumerate", (), line), rows), line)
        return [*before, self.step(node, "for", (target, rows), (("loop", inside), ("after", [])))]

    def element_steps(self, node):
        self.has_markup = True
        outer, self.waiting = self.waiting, []
        head, line, children = field(node, "open_tag") if node.type == "jsx_element" else node, line_of(node), []
        tag, own = self.tag(head, line)
        kids = (*own, *self.attributes(head))
        before = self.taken()
        for item in inner_nodes(node) if node.type == "jsx_element" else ():
            if item.type in ("jsx_text", "html_character_reference"):
                words = " ".join(text_of(item).split())
                if words:
                    children.append(Step("show", "", (Node("const", repr(words), (), line_of(item)),), line_of(item), (), item.end_point[0] + 1))
            elif item.type == "jsx_expression":
                children.extend(self.shown(inner_nodes(item)[0]) if inner_nodes(item) else ())
            elif item.type in ("jsx_element", "jsx_self_closing_element"):
                children.extend(self.element_steps(item))
        self.waiting = outer
        if not tag and not kids:   # <>...</> shows its children
            return [*before, *children]
        return [*before, self.step(node, "element", kids, (("children", children),) if children else (), tag)]

    EXPRESSIONS = {
        "identifier": of_identifier, "undefined": of_word, "true": of_word, "false": of_word, "null": of_word,
        "this": of_this, "super": of_super, "string": of_string, "number": of_number, "regex": of_number,
        "template_string": of_template, "member_expression": of_member, "subscript_expression": of_item, "array": of_array,
        "spread_element": of_spread, "object": of_object, "ternary_expression": of_ternary, "unary_expression": of_unary,
        "update_expression": of_update, "binary_expression": of_binary, "sequence_expression": of_sequence,
        "assignment_expression": of_assignment, "augmented_assignment_expression": of_augmented,
        "yield_expression": of_yield, "new_expression": of_new, "call_expression": of_call,
        "arrow_function": of_function, "function_expression": of_function, "generator_function": of_function,
        "class": of_class, "jsx_element": of_element, "jsx_self_closing_element": of_element,
    }

    # ---- statements ----
    def body_of(self, function):
        body = field(function, "body")
        if body.type == "statement_block":
            return self.inner(PLAIN_EXITS, inner_nodes(body))
        outer, self.waiting = self.waiting, []
        steps = self.markup(body)
        if steps is not None:
            self.waiting = outer
            return steps
        value = self.expression(body)
        before, self.waiting = self.waiting, outer
        return [*before, Step("return", "", (value,), line_of(body), (), body.end_point[0] + 1)]

    def inner(self, exits, statements):
        """The block of these statements, in which the exits have this meaning."""
        outer, self.exits = self.exits, exits
        steps, self.exits = self.block(statements), outer
        return steps

    def taken(self):
        """The nested functions met in the last expression."""
        waiting, self.waiting = self.waiting, []
        return waiting

    def block(self, statements):
        steps, outer = [], self.waiting
        self.waiting = []
        for statement in statements:
            made = self.statement(statement)
            steps.extend(self.taken())
            steps.extend(made)
        self.waiting = outer
        return steps

    def inner_block(self, node):
        if node is None:
            return []
        if node.type == "else_clause":
            node = inner_nodes(node)[0]
        return self.block(inner_nodes(node) if node.type == "statement_block" else [node])

    def loop_body(self, node, before_continue=()):
        outer, label = self.exits, node.parent.parent
        label = text_of(field(label, "label")) if label.type == "labeled_statement" else ""
        self.exits = PLAIN_EXITS._replace(before_continue=before_continue, labels=(*outer.labels, label))
        steps, self.exits = self.inner_block(node), outer
        return steps

    def statement(self, node):
        method = self.STATEMENTS.get(node.type)
        if method is not None:
            return method(self, node)
        return [self.step(node, node.type, self.expressions(inner_nodes(node)))]

    @staticmethod
    def step(node, kind, kids=(), blocks=(), value=""):
        return Step(kind, value, kids, line_of(node), blocks, node.end_point[0] + 1)

    def do_nothing(self, node):
        return []

    def do_expression(self, node):
        inner = unwrapped(inner_nodes(node)[0]) if inner_nodes(node) else None
        if inner is None or inner.type == "string":   # "use strict"
            return []
        return self.effect(inner, node)

    def effect(self, inner, node):
        """Steps of an expression whose value nobody reads."""
        line, end_line = line_of(node), node.end_point[0] + 1
        if inner.type == "assignment_expression":
            left, right = field(inner, "left"), field(inner, "right")
            value = unwrapped(right)
            if value.type == "binary_expression" and text_of(field(value, "operator")) in BINARY \
                    and text_of(field(value, "left")) == text_of(left):   # total = total + x is total += x
                if left.type == "identifier":
                    self.loads[text_of(left)] -= 1
                return [self.step(node, "augment", (self.target(left), self.expression(field(value, "right"))), (),
                                  BINARY[text_of(field(value, "operator"))])]
            if left.type == "identifier":
                self.loads[text_of(left)] -= 1
                self.stores[text_of(left)] += 1
            return self.assigned(left, right, line, end_line)
        if inner.type == "augmented_assignment_expression":
            operator = text_of(field(inner, "operator"))[:-1]
            left = field(inner, "left")
            if left.type == "identifier":
                self.stores[text_of(left)] += 1
            return [self.step(node, "augment", (self.target(left), self.expression(field(inner, "right"))), (),
                              BINARY.get(operator, operator))]
        if inner.type == "update_expression":
            left = field(inner, "argument")
            if left.type == "identifier":
                self.stores[text_of(left)] += 1
            return [self.step(node, "augment", (self.target(left), Node("const", "1", (), line)), (),
                              "Add" if text_of(field(inner, "operator")) == "++" else "Sub")]
        if inner.type == "unary_expression" and text_of(field(inner, "operator")) == "void":   # void load()
            return self.effect(unwrapped(field(inner, "argument")), node)
        if inner.type == "sequence_expression":
            return [step for kid in inner_nodes(inner) for step in self.effect(unwrapped(kid), node)]
        if inner.type == "binary_expression" and text_of(field(inner, "operator")) == "&&":   # ready && start()
            return [self.step(node, "if", (self.test(field(inner, "left")),), (
                ("then", self.effect_block(field(inner, "right"), node)), ("else", [])))]
        if inner.type == "ternary_expression":
            return [self.step(node, "if", (self.test(field(inner, "condition")),), (
                ("then", self.effect_block(field(inner, "consequence"), node)),
                ("else", self.effect_block(field(inner, "alternative"), node))))]
        if inner.type == "call_expression":
            loop = self.each_loop(inner, node)
            if loop is not None:
                return loop
        return [self.step(node, "do", (self.expression(inner),))]

    def effect_block(self, expression, node):
        outer, self.waiting = self.waiting, []
        steps = self.effect(unwrapped(expression), node)
        steps = [*self.taken(), *steps]
        self.waiting = outer
        return steps

    def each_loop(self, call, node):
        """rows.forEach(row => {...}) is for (const row of rows) {...}; its return goes on with the next row. With the
        position as the second parameter it is a loop over enumerate(rows)."""
        function, given = unwrapped(field(call, "function")), inner_nodes(field(call, "arguments"))
        if function.type != "member_expression" or text_of(field(function, "property")) != "forEach" or len(given) != 1:
            return None
        callback = unwrapped(given[0])
        if callback.type not in ("arrow_function", "function_expression") or has_word(callback, "async"):
            return None   # a loop waits for each row, forEach starts all of them
        parameters, body, line = given_parameters(callback), field(callback, "body"), line_of(node)
        if len(parameters) not in (1, 2) or returns_from_a_loop(body) or any(
                default is not None or pattern.type == "rest_pattern" for pattern, default in parameters):
            return None
        rows = self.expression(field(function, "object"))
        target, before = self.row(parameters[0][0], True)
        if len(parameters) == 2:
            position, more = self.row(parameters[1][0], True)
            target, before = Node("tuple", "", (position, target), line), [*before, *more]
            rows = Node("call", "", (Node("global", "enumerate", (), line), rows), line)
        steps = self.inner(PLAIN_EXITS._replace(return_goes_on=True), inner_nodes(body)) \
            if body.type == "statement_block" else self.effect_block(body, node)
        return [self.step(node, "for", (target, rows), (("loop", [*before, *steps]), ("after", [])))]

    def do_declaration(self, node):
        steps = []
        for item in inner_nodes(node):
            if item.type != "variable_declarator" or field(item, "value") is None:
                continue
            target, value = field(item, "name"), unwrapped(field(item, "value"))
            if target.type == "identifier" and value.type in ("arrow_function", "function_expression") \
                    and self.short_function(value)[1] is None:
                name = text_of(target)
                self.stores[name] = NEVER_TEMPORARY
                steps.append(self.nested(value, self.local(name, line_of(item))))
                continue
            made = self.assigned(target, value, line_of(item), item.end_point[0] + 1)
            steps.extend((*self.taken(), *made))
        return steps

    def do_function(self, node):
        return [self.nested(node, self.local(text_of(field(node, "name")), line_of(node)))]

    def do_class(self, node):
        """A class or an enum inside a function."""
        return [self.step(node, "class", (Node("const", repr(" ".join(text_of(node).split())), (), line_of(node)),), (),
                          text_of(field(node, "name")))]

    def do_return(self, node):
        value = next(iter(inner_nodes(node)), None)
        steps = self.markup(value) if value is not None else None
        if steps is not None:
            return [*steps, self.step(node, "continue" if self.exits.return_goes_on else "return")]
        if self.exits.return_goes_on:   # forEach drops the value, the call in it is done
            has_effect = value is not None and unwrapped(value).type not in NO_EFFECT
            return [*(self.effect(unwrapped(value), node) if has_effect else ()), self.step(node, "continue")]
        if value is None or unwrapped(value).type in ("null", "undefined"):
            return [self.step(node, "return")]
        return [self.step(node, "return", (self.expression(value),))]

    def do_throw(self, node):
        return [self.step(node, "raise", self.expressions(inner_nodes(node)))]

    def loops_left(self, node):
        """0 for the nearest loop, 1 for the one around it; "a block" for a label that is not on a loop."""
        label = text_of(field(node, "label"))
        inside = [position for position, own in enumerate(reversed(self.exits.labels)) if own == label]
        return inside[0] if inside else "a block"

    def do_break(self, node):
        """A break that does not leave the nearest loop is another statement than break."""
        if inner_nodes(node):
            loops = self.loops_left(node)
            return [self.step(node, "jump", value="break {}".format(loops)) if loops else self.step(node, "break")]
        return [self.step(node, "jump", value="switch") if self.exits.in_switch else self.step(node, "break")]

    def do_continue(self, node):
        loops = self.loops_left(node) if inner_nodes(node) else 0
        if loops:
            return [self.step(node, "jump", value="continue {}".format(loops))]
        return [*self.exits.before_continue, self.step(node, "continue")]

    def do_block(self, node):
        return self.block(inner_nodes(node))

    def do_label(self, node):
        body = field(node, "body")
        return self.statement(body) if body.type in LOOPS else \
            [self.step(node, "labeled", (), (("labeled", self.inner_block(body)),))]

    def do_if(self, node):
        test = self.test(field(node, "condition"))
        return [self.step(node, "if", (test,), (("then", self.inner_block(field(node, "consequence"))),
                                                ("else", self.inner_block(field(node, "alternative")))))]

    def do_while(self, node):
        test = self.test(field(node, "condition"))
        return [self.step(node, "while", (test,), (("loop", self.loop_body(field(node, "body"))), ("after", [])),
                          "do" if node.type == "do_statement" else "")]

    def do_for(self, node):
        """for (start; test; next) body is start, while (test) { body; next }; a continue in the body does next too."""
        first, test, after = (field(node, name) for name in ("initializer", "condition", "increment"))
        steps = [] if first is None or first.type == "empty_statement" else self.statement(first) \
            if first.type in self.STATEMENTS else self.effect(unwrapped(first), first)
        if test is not None and test.type == "expression_statement":
            test = next(iter(inner_nodes(test)), None)
        test = Node("const", "True", (), line_of(node)) if test is None or test.type == "empty_statement" \
            else self.test(test)
        following = self.effect_block(after, after) if after is not None else []
        body = [*self.loop_body(field(node, "body"), tuple(following)), *following]
        return [*steps, self.step(node, "while", (test,), (("loop", body), ("after", [])))]

    def do_for_in(self, node):
        left, rows, line = field(node, "left"), self.expression(field(node, "right")), line_of(node)
        if text_of(field(node, "operator")) == "in":
            rows = Node("call", "", (Node("global", "keys", (), line), rows), line)
        target, before = self.row(left, False)
        body = [*before, *self.loop_body(field(node, "body"))]
        return [self.step(node, "for", (target, rows), (("loop", body), ("after", [])))]

    def do_switch(self, node):
        """A chain of if: cases that fall through to one body are one test."""
        subject, groups, tests = self.expression(field(node, "value")), [], []
        cases = inner_nodes(field(node, "body"))
        for case in cases:
            line = line_of(case)
            value = field(case, "value")
            if value is None:
                tests = [None]
            elif tests != [None]:
                tests.append(compared("Eq", subject, self.expression(value), line))
            statements = [kid for position, kid in enumerate(case.children)
                          if case.field_name_for_child(position) == "body" and kid.type != "comment"]
            if len(statements) == 1 and statements[0].type == "statement_block":
                statements = inner_nodes(statements[0])
            if not statements:
                continue
            is_plain_break = statements[-1].type == "break_statement" and not inner_nodes(statements[-1])
            body = self.inner(self.exits._replace(in_switch=True), statements[:-1] if is_plain_break else statements)
            if case != cases[-1] and not is_left(statements[-1]):   # the next case runs too
                body = [*body, Step("jump", "next case", (), line)]
            groups.append((tests, body, line))
            tests = []
        if tests and tests != [None] and any(other == [None] for other, _, _ in groups):
            groups.append((tests, [], line_of(node)))   # an empty last case: nothing is done, not what default does
        rejected = next((body for tests, body, _ in groups if tests == [None]), [])
        for tests, body, line in reversed(groups):
            if tests != [None]:
                rejected = [Step("if", "", (joined("or", tests, line),), line, (("then", body), ("else", rejected)),
                                 node.end_point[0] + 1)]
        return rejected

    def do_try(self, node):
        handlers, handler, last = [], field(node, "handler"), field(node, "finalizer")
        if handler is not None:
            name = field(handler, "parameter")
            names, before = [], []
            if name is not None and (name.type != "identifier" or self.loads[text_of(name)]):
                error, before = self.row(name, True)
                names = [error]
            body = [*before, *self.inner_block(field(handler, "body"))]
            handlers = [self.step(handler, "except", (EMPTY, *names), (("except", body),))]
        finals = [self.step(last, "finally", (), (("finally", self.inner_block(field(last, "body"))),))] \
            if last is not None else []
        return [self.step(node, "try", (), (("try", self.inner_block(field(node, "body"))), ("handlers", handlers),
                                            ("last", finals)))]

    STATEMENTS = {
        "expression_statement": do_expression, "lexical_declaration": do_declaration, "variable_declaration": do_declaration,
        "function_declaration": do_function, "generator_function_declaration": do_function, "class_declaration": do_class,
        "return_statement": do_return, "throw_statement": do_throw, "break_statement": do_break,
        "continue_statement": do_continue, "statement_block": do_block, "labeled_statement": do_label, "if_statement": do_if,
        "while_statement": do_while, "do_statement": do_while, "for_statement": do_for, "for_in_statement": do_for_in,
        "switch_statement": do_switch, "try_statement": do_try, "empty_statement": do_nothing, "comment": do_nothing,
        "type_alias_declaration": do_nothing, "interface_declaration": do_nothing, "enum_declaration": do_class,
        "import_statement": do_nothing, "ambient_declaration": do_nothing, "function_signature": do_nothing,
        "debugger_statement": do_nothing,
    }


def is_markup(node):
    """Does the expression show markup: an element, a choice of them, rows.map(row => <Row/>)?"""
    node = unwrapped(node)
    if node.type in ("jsx_element", "jsx_self_closing_element"):
        return True
    if node.type == "ternary_expression":
        return is_markup(field(node, "consequence")) or is_markup(field(node, "alternative"))
    if node.type == "binary_expression":
        return text_of(field(node, "operator")) == "&&" and is_markup(field(node, "right"))
    if node.type != "call_expression":
        return False
    called, given = unwrapped(field(node, "function")), inner_nodes(field(node, "arguments"))
    if called.type != "member_expression" or text_of(field(called, "property")) != "map" or len(given) != 1:
        return False
    callback = unwrapped(given[0])
    if callback.type not in ("arrow_function", "function_expression") or len(given_parameters(callback)) not in (1, 2) \
            or any(default is not None or pattern.type == "rest_pattern" for pattern, default in given_parameters(callback)):
        return False
    body = field(callback, "body")
    if body.type != "statement_block":
        return is_markup(body)
    return not returns_from_a_loop(body) and any(
        kid.type == "return_statement" and inner_nodes(kid) and is_markup(inner_nodes(kid)[0]) for kid in inner_nodes(body))


def renamed(node, old, new):
    if node.kind == "local":
        return Node("local", new, (), node.line) if node.value == old else node
    return Node(node.kind, node.value, [renamed(kid, old, new) for kid in node.kids], node.line) \
        if mentions(node, old) else node


def is_made_by_a_tool(source):
    """A bundle or a minified file: lines longer than a person writes, or the words of a compiler and a bundler: helpers they
    add, names they number because two modules had the same one (merge$1)."""
    return len(source) > 5000 and len(source) / (source.count(b"\n") + 1) > 300 or MADE_BY_A_BUILD.search(source) is not None \
        or len(set(NUMBERED_NAME.findall(source))) >= 3
