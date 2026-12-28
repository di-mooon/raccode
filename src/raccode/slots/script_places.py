"""What place of a JavaScript or TypeScript program a text stands in: the first argument of one function, a field of one type,
an attribute of one component. Two texts in one place mean the same kind of thing; two equal texts anywhere else do not."""
import collections
import functools
import re

from raccode.clones.script import (
    CLASSES, FUNCTIONS, WRAPPED, field, given_parameters, inner_nodes, key_text, line_of, parse_script, string_value, text_of, unwrapped,
)
from raccode.script_modules import script_modules

COMPARED = {"===", "!==", "==", "!="}
STORAGE = re.compile(r"^(?:window\.|globalThis\.)?(localStorage|sessionStorage)\.(?:getItem|setItem|removeItem)$")
DEEPEST = 4
Vocabulary = collections.namedtuple("Vocabulary", "file name kind members line end_line")   # members: name -> text; a single constant: {"": text}
Facts = collections.namedtuple("Facts", "places vocabularies unions alias_of exported declared top default_name imported tables")
Table = collections.namedtuple("Table", "name kind members line end_line")   # a union or an array: text -> text
Place = collections.namedtuple("Place", "slots value constant line is_key")   # value: a text written out, or constant: (file, name, member); is_key: the name of a field


class ScriptFile:
    """One module, read once: its places are kept, its tree is not."""

    def __init__(self, path, source):
        self.path, self.modules = path, script_modules()
        self.root = parse_script(path, source).root_node
        self.imported, self.top = {}, {}
        for statement in self.root.named_children:
            self.declare(statement)
        self.vocabularies = {name: found for name, node in self.top.items() for found in [self.vocabulary_of(name, node)] if found}
        self.types = {name: node for name, node in self.top.items() if node.type in ("interface_declaration", "type_alias_declaration")}
        self.fields = {name: self.fields_of(node) for name, node in self.types.items()}
        self.unions = {name: texts for name, node in self.types.items() if node.type == "type_alias_declaration"
                       for texts in [texts_of_union(field(node, "value"))] if texts}
        self.alias_of = {name: found for name, node in self.types.items() if node.type == "type_alias_declaration"
                         for found in [values_of(field(node, "value"))] if found}
        self.exported = self.exported_names()

    # ---- what the module declares ----
    def declare(self, statement):
        if statement.type == "import_statement":
            source = field(statement, "source")
            for clause in statement.named_children:
                if clause.type == "import_clause" and source is not None:
                    self.read_import(string_value(source), clause)
            return
        if statement.type == "export_statement":
            statement = field(statement, "declaration") or statement
        if statement.type in ("lexical_declaration", "variable_declaration"):
            for one in inner_nodes(statement):
                name = field(one, "name")
                if one.type == "variable_declarator" and name is not None and name.type == "identifier":
                    self.top[text_of(name)] = one
        elif field(statement, "name") is not None:
            self.top[text_of(field(statement, "name"))] = statement

    def read_import(self, module, clause):
        for part in inner_nodes(clause):
            if part.type == "identifier":
                self.imported[text_of(part)] = module, "default"
            elif part.type == "namespace_import":
                self.imported[text_of(inner_nodes(part)[0])] = module, "*"
            for item in inner_nodes(part) if part.type == "named_imports" else ():
                name = field(item, "name")
                if name is not None:
                    self.imported[text_of(field(item, "alias") or name)] = module, text_of(name)

    def exported_names(self):
        names = set()
        for statement in self.root.named_children:
            if statement.type == "export_statement" and field(statement, "source") is None:
                declared = field(statement, "declaration")
                if declared is not None:
                    names.update(text_of(field(one, "name")) for one in ([declared] if field(declared, "name") else inner_nodes(declared))
                                 if field(one, "name") is not None)
                for clause in statement.named_children:
                    if clause.type == "export_clause":
                        names.update(text_of(field(item, "name")) for item in inner_nodes(clause) if field(item, "name") is not None)
        return names

    def default_name(self):
        """The name of what export default hands on."""
        for statement in self.root.named_children:
            if statement.type == "export_statement" and any(kid.type == "default" for kid in statement.children):
                node = field(statement, "declaration") or field(statement, "value")
                while node is not None and node.type == "call_expression" and inner_nodes(field(node, "arguments")):
                    node = inner_nodes(field(node, "arguments"))[0]   # memo(Button)
                if node is not None:
                    return text_of(node) if node.type == "identifier" else text_of(field(node, "name")) if field(node, "name") is not None else None
        return None

    def vocabulary_of(self, name, node):
        if node.type == "enum_declaration":
            members = {key_text(field(item, "name")): plain_text(field(item, "value")) for item in inner_nodes(field(node, "body"))
                       if item.type == "enum_assignment"}
            return self.made(name, "enum", members, node, bool(members))
        if node.type != "variable_declarator" or not text_of(node.parent).startswith("const") or field(node, "value") is None:
            return None
        value = unwrapped(field(node, "value"))
        if value.type == "call_expression" and text_of(field(value, "function")) == "Object.freeze" and inner_nodes(field(value, "arguments")):
            value = unwrapped(inner_nodes(field(value, "arguments"))[0])
        if value.type == "object":
            members = {key_text(field(pair, "key")): plain_text(field(pair, "value")) if pair.type == "pair" else None
                       for pair in inner_nodes(value) if pair.type != "pair" or field(pair, "key") is not None and field(pair, "key").type != "computed_property_name"
                       if pair.type == "pair"}
            return self.made(name, "object", members, node, len(members) == len(inner_nodes(value)) and len(members) > 1)
        text = plain_text(value)
        return self.made(name, "text", {"": text}, node, True) if text is not None else None

    def made(self, name, kind, members, node, is_whole):
        if not is_whole or None in members.values():
            return None
        return Vocabulary(self.path, name, kind, members, line_of(node), node.end_point[0] + 1)

    def fields_of(self, node):
        body = field(node, "body") if node.type == "interface_declaration" else field(node, "value")
        return fields_in(body)

    def tables(self):
        """The sets of texts with a name: enums, objects of texts, unions and arrays."""
        found = [Table(*one[1:]) for one in self.vocabularies.values() if one.kind != "text"]
        found += [Table(name, "union", dict(zip(texts, texts)), line_of(self.types[name]), self.types[name].end_point[0] + 1) for name, texts in self.unions.items()]
        for name, node in self.top.items():
            value = unwrapped(field(node, "value")) if node.type == "variable_declarator" and field(node, "value") is not None else None
            if value is not None and value.type == "array":
                texts = [plain_text(item) for item in inner_nodes(value)]
                if texts and None not in texts:
                    found.append(Table(name, "array", dict(zip(texts, texts)), line_of(node), node.end_point[0] + 1))
        return found

    # ---- what a name stands for ----
    def home(self, name):
        """(file or library, name there) of a name of the module, None for a name nobody declares at the top."""
        if name in self.imported:
            module, exported = self.imported[name]
            file, there = self.modules.home_of(self.path, module, exported)
            return (file or module, there)
        return (self.path, name) if name in self.top else None

    def constant_at(self, node):
        """(file, name, member) of an expression that may be a constant."""
        if node.type == "identifier":
            home = self.home(text_of(node)) if not self.local(node) else None
            return (*home, "") if home else None
        if node.type in ("member_expression", "subscript_expression") and field(node, "object").type == "identifier":
            member = field(node, "property") if node.type == "member_expression" else field(node, "index")
            home = self.home(text_of(field(node, "object")))
            if home and home[1] != "*" and member is not None and member.type in ("property_identifier", "string") and not self.local(field(node, "object")):
                return (*home, key_text(member))
            if home and home[1] == "*" and member is not None and member.type == "property_identifier":
                return home[0], text_of(member), ""
        return None

    # ---- names inside functions ----
    def local(self, node):
        """(kind, node, key) of the declaration of a name inside the functions around it, None for a name of the module."""
        name, function = text_of(node), node.parent
        while function is not None:
            if function.type in FUNCTIONS:
                for position, (pattern, _) in enumerate(given_parameters(function)):
                    found = target_named(pattern, name)
                    if found is not None:
                        return "parameter", function, (position, *found)
            if function.type in ("statement_block", "switch_case", "for_in_statement"):
                for statement in function.named_children:
                    if statement.type in ("lexical_declaration", "variable_declaration"):
                        for one in inner_nodes(statement):
                            found = target_named(field(one, "name"), name) if one.type == "variable_declarator" else None
                            if found is not None:
                                return "variable", one, found
                    elif field(statement, "name") is not None and statement.type in FUNCTIONS | CLASSES and text_of(field(statement, "name")) == name:
                        return "function", statement, ()
            function = function.parent
        return None

    def function_id(self, function):
        """(file, name) of a function other code calls by its name at the top of the module."""
        place = function.parent
        if function.type in ("function_declaration", "generator_function_declaration") and field(function, "name") is not None:
            name = text_of(field(function, "name"))
            return (self.path, name) if self.top.get(name) is not None and self.top[name].id == function.id else (self.path, "%s@%d" % (name, line_of(function)))
        while place is not None and (place.type in WRAPPED or place.type in ("arguments", "call_expression")):
            place = place.parent
        if place is not None and place.type == "variable_declarator" and field(place, "name").type == "identifier":
            name = text_of(field(place, "name"))
            return (self.path, name) if self.top.get(name) is not None and self.top[name].id == place.id else (self.path, "%s@%d" % (name, line_of(place)))
        return None

    def called(self, node):
        """The name of what a call runs: (file or library, words)."""
        node = unwrapped(node)
        if node.type == "identifier":
            local = self.local(node)
            if local is None:
                return self.home(text_of(node)) or ("", text_of(node))
            if local[0] == "function":
                return self.function_id(local[1])
            if local[0] == "variable" and not local[2] and field(local[1], "value") is not None and unwrapped(field(local[1], "value")).type in FUNCTIONS:
                return self.function_id(unwrapped(field(local[1], "value")))
            return None
        if node.type == "member_expression":
            text = re.sub(r"\s+", "", text_of(node))
            stored = STORAGE.match(text)
            if stored:
                return "", stored[1]
            first = node
            while first.type == "member_expression":
                first = field(first, "object")
            if first.type != "identifier" or "(" in text or "[" in text or self.local(first):
                return None
            home = self.home(text_of(first))
            rest = text[len(text_of(first)):]
            return (home[0], home[1] + rest) if home else ("", text)
        return None

    # ---- the place of a value ----
    def slots_of(self, node, depth=0):
        """The places a value goes to: [(kind, ...)]"""
        path, place = "", node.parent
        while place is not None:
            kind = place.type
            if kind in WRAPPED:
                if kind in ("as_expression", "satisfies_expression") and node.id == inner_nodes(place)[0].id and len(inner_nodes(place)) > 1:
                    named = self.type_slot(inner_nodes(place)[1], path)
                    if named:
                        return named
                node, place = place, place.parent
            elif kind == "ternary_expression" and node.id != field(place, "condition").id:
                node, place = place, place.parent
            elif kind == "binary_expression":
                word = next((kid.type for kid in place.children if not kid.is_named), "")
                if word in ("??", "||"):
                    if path == "" and node.id == field(place, "right").id:
                        known = self.read_slots(field(place, "left"), depth)   # status || 'open'
                        if known:
                            return known
                    node, place = place, place.parent
                elif word in COMPARED and path == "":
                    other = field(place, "left") if node.id == field(place, "right").id else field(place, "right")
                    return self.read_slots(other, depth)
                else:
                    return []
            elif kind == "switch_case" and field(place, "value") is not None and field(place, "value").id == node.id:
                holder = place.parent.parent
                return self.read_slots(unwrapped(field(holder, "value")), depth) if holder is not None and field(holder, "value") is not None else []
            elif kind == "pair" and field(place, "value") is not None and field(place, "value").id == node.id:
                key = field(place, "key")
                if key.type == "computed_property_name":
                    return []
                path = "." + key_text(key) + path
                node, place = place.parent, place.parent.parent
            elif kind == "array":
                path = "[]" + path
                node, place = place, place.parent
            elif kind == "arguments":
                called = self.called(field(place.parent, "function") or field(place.parent, "constructor") or place)
                position = next((index for index, kid in enumerate(inner_nodes(place)) if kid.id == node.id), None)
                return [("arg", *called, position, path)] if called and position is not None else []
            elif kind == "jsx_attribute":
                name = field(place.parent, "name")
                if name is None or not text_of(name)[:1].isupper():
                    return []
                home = self.called(name) if name.type in ("identifier", "member_expression") else None
                return [("jsx", *home, text_of(place.named_children[0]) + path)] if home else []
            elif kind == "variable_declarator":
                declared = field(place, "type")
                return self.type_slot(declared, path) if declared is not None else []
            elif kind == "assignment_expression" and field(place, "right").id == node.id and path == "":
                return self.read_slots(field(place, "left"), depth)
            elif kind in ("required_parameter", "optional_parameter", "assignment_pattern", "object_assignment_pattern") and path == "":
                pattern = field(place, "pattern") if kind.endswith("parameter") else field(place, "left")
                if pattern is None or pattern.type not in ("identifier", "shorthand_property_identifier_pattern"):
                    return []
                return self.read_slots(pattern, depth)
            elif kind == "return_statement" or kind == "arrow_function" and field(place, "body").id == node.id:
                function = place
                while function is not None and function.type not in FUNCTIONS:
                    function = function.parent
                if function is None:
                    return []
                declared = field(function, "return_type")
                known = self.type_slot(declared, path) if declared is not None else []
                name = self.function_id(function) if function.parent.type != "arguments" else None
                return known or ([("ret", *name, path)] if name else [])
            else:
                return []
        return []

    def read_slots(self, node, depth=0):
        """The places a value comes from that is read by this expression."""
        node = unwrapped(node)
        if depth > DEEPEST:
            return []
        if node.type in ("identifier", "shorthand_property_identifier_pattern", "shorthand_property_identifier"):
            local = self.local(node)
            if local is None:
                declared = self.top.get(text_of(node))
                return self.declared_slots(declared, (), depth) if declared is not None and declared.type == "variable_declarator" else []
            kind, holder, key = local
            if kind == "parameter":
                pattern = inner_parameter(holder, key[0])
                declared = field(pattern, "type") if pattern is not None else None
                path = "".join("." + part for part in key[1:])
                if declared is not None:
                    known = self.type_slot(declared, path)
                    if known:
                        return known
                name = self.function_id(holder)
                if name is None:
                    return []
                if name[1][:1].isupper() and key[0] == 0 and len(key) == 2:
                    return [("jsx", *name, key[1])]
                return [("arg", *name, key[0], path)]
            return self.declared_slots(holder, key, depth) if kind == "variable" else []
        if node.type == "member_expression":
            owner, name = unwrapped(field(node, "object")), text_of(field(node, "property"))
            found = [slot[:-1] + (slot[-1] + "." + name,) if slot[0] in ("arg", "ret", "jsx") else slot for slot in self.read_slots(owner, depth + 1)
                     if slot[0] in ("arg", "ret", "jsx")]
            typed = self.type_of(owner, depth + 1)
            known = self.type_slot(typed, "." + name, holder=self) if typed is not None else []
            return known or found or [("text", self.path, re.sub(r"\s+", "", text_of(node)))]
        if node.type == "call_expression":
            called = self.called(field(node, "function"))
            if not called:
                return []
            if called in (("", "localStorage"), ("", "sessionStorage")):
                return []
            return [("ret", *called, "")]
        return []

    def declared_slots(self, holder, key, depth):
        path = "".join("." + part for part in key)
        declared, value = field(holder, "type"), field(holder, "value")
        if declared is not None:
            known = self.type_slot(declared, path)
            if known:
                return known
        if value is None:
            return []
        value = unwrapped(value)
        if key[:1] == ("0",) and value.type == "call_expression" and text_of(field(value, "function")).rsplit(".", 1)[-1] == "useState":
            kinds = field(value, "type_arguments")
            known = self.type_slot(inner_nodes(kinds)[0], "") if kinds is not None and inner_nodes(kinds) else []
            return known or [("state", self.path, line_of(holder))]
        if value.type == "call_expression" or value.type in ("identifier", "member_expression") and key:
            return [slot[:-1] + (slot[-1] + path,) for slot in self.read_slots(value, depth + 1) if slot[0] in ("ret", "arg", "jsx")] or (
                [("state", self.path, line_of(holder), path)])
        return self.read_slots(value, depth + 1) or [("state", self.path, line_of(holder), path)]

    # ---- declared types ----
    def type_of(self, node, depth):
        """The node of the declared type of an expression: only what is written at its declaration."""
        node = unwrapped(node)
        if node.type != "identifier" or depth > DEEPEST:
            return None
        local = self.local(node)
        if local is None:
            declared = self.top.get(text_of(node))
            return field(declared, "type") if declared is not None and declared.type == "variable_declarator" else None
        kind, holder, key = local
        if kind == "parameter" and len(key) == 1:
            pattern = inner_parameter(holder, key[0])
            return field(pattern, "type") if pattern is not None else None
        return field(holder, "type") if kind == "variable" and not key else None

    def type_slot(self, node, path, holder=None):
        """[("type", file, name, path)] of a declared type, followed by the fields that name another type."""
        node = bare_type(node)
        if node is None:
            return []
        if node.type == "array_type":
            return self.type_slot(inner_nodes(node)[0], path[2:]) if path.startswith("[]") else []
        if node.type == "generic_type":
            name, given = text_of(field(node, "name")), field(node, "type_arguments")
            if name in ("Array", "ReadonlyArray") and path.startswith("[]"):
                return self.type_slot(inner_nodes(given)[0], path[2:])
            if name in ("Partial", "Readonly", "Required", "Promise", "NonNullable", "Omit", "Pick") and given is not None and inner_nodes(given):
                return self.type_slot(inner_nodes(given)[0], path)
            node = field(node, "name")
        if node.type == "object_type":
            step, rest = first_step(path)
            inner = fields_in(node).get(step)
            return self.type_slot(inner, rest) if inner is not None else []
        if node.type == "type_identifier":
            home = self.home(text_of(node))
            return [("type", *home, path)] if home else []
        return []

    def signatures(self):
        """(function, position, "" or ".field") -> (file, name) of the declared type of a parameter; ("", "string") for a plain one."""
        found = {}
        for name, node in self.top.items():
            function = node if node.type in FUNCTIONS else None
            if node.type == "variable_declarator" and field(node, "value") is not None:
                function = unwrapped(field(node, "value"))
                while function.type == "call_expression" and inner_nodes(field(function, "arguments") or function):   # memo(forwardRef(...))
                    function = unwrapped(inner_nodes(field(function, "arguments") or function)[0])
                declared = field(node, "type")
                if function.type not in FUNCTIONS:
                    continue
                given = [kid for kid in inner_nodes(declared)[0].named_children if kid.type == "type_arguments"] if declared is not None and inner_nodes(declared) and inner_nodes(declared)[0].type == "generic_type" else []
                if given:   # const Row: React.FC<Props> = ...
                    self.sign(found, name, 0, inner_nodes(given[0])[0])
            if function is not None:
                listed = field(function, "parameters")
                for position, item in enumerate(inner_nodes(listed) if listed is not None else ()):
                    if item.type in ("required_parameter", "optional_parameter") and field(item, "type") is not None:
                        self.sign(found, name, position, field(item, "type"))
        return found

    def sign(self, found, name, position, node):
        node = bare_type(node)
        if node is None:
            return
        for path, one in [("", node), *(("." + key, bare_type(kind)) for key, kind in fields_in(node).items())]:
            if one is None:
                continue
            slot = self.type_slot(one, "") if one.type in ("type_identifier", "generic_type") else []
            home = slot[0][1:3] if slot else ("", "string") if text_of(one) == "string" else ("", "union") if texts_of_union(one) else None
            if home:
                found[name, position, path] = home

    # ---- all places ----
    def places(self):
        """Every text written out and every name of a constant that has a place."""
        found, pending = [], [self.root]
        while pending:
            node = pending.pop()
            kind = node.type
            if kind in ("import_statement", "type_annotation", "interface_declaration", "type_alias_declaration", "enum_declaration", "type_arguments"):
                continue
            if kind == "string" or kind == "template_string" and not any(kid.type == "template_substitution" for kid in node.named_children):
                value = plain_text(node)
                if value:
                    found.append(Place(tuple(self.slots_of(node)), value, None, line_of(node), is_name_of_field(node)))
                continue
            constant = None
            if kind == "member_expression" or kind == "subscript_expression":
                constant = self.constant_at(node)
            elif kind == "identifier" and node.parent.type not in ("member_expression", "variable_declarator", "import_specifier", "function_declaration"):
                constant = self.constant_at(node)
            if constant is not None:
                slots = self.slots_of(node)
                if slots:
                    found.append(Place(tuple(slots), None, constant, line_of(node), False))
            pending.extend(reversed(node.named_children))
        return found


def is_name_of_field(node):
    """{"open": 1}, rows["open"], "open" in rows; an attribute <Tab name="open"> is left out with them"""
    parent = node.parent
    if parent.type == "binary_expression":
        return any(kid.type == "in" for kid in parent.children)
    return parent.type in ("subscript_expression", "jsx_attribute") or parent.type in ("pair", "pair_pattern") and field(parent, "key").id == node.id


def plain_text(node):
    """The text of a string without a gap, None for anything else."""
    node = unwrapped(node) if node is not None else None
    if node is None or node.type not in ("string", "template_string") or any(kid.type == "template_substitution" for kid in node.named_children):
        return None
    return string_value(node) if node.type == "string" else text_of(node)[1:-1]


def bare_type(node):
    while node is not None and (node.type in ("type_annotation", "parenthesized_type", "readonly_type") or node.type == "union_type"):
        kids = [kid for kid in inner_nodes(node) if text_of(kid) not in ("undefined", "null")]
        if node.type == "union_type" and len(kids) != 1:
            return node
        node = kids[-1] if kids else None
    return node


def fields_in(node):
    """Name -> type of the fields of an object type."""
    node = bare_type(node)
    if node is None or node.type not in ("object_type", "interface_body"):
        return {}
    return {key_text(field(item, "name")): field(item, "type") for item in inner_nodes(node)
            if item.type == "property_signature" and field(item, "name") is not None and field(item, "type") is not None}


def first_step(path):
    found = re.match(r"\.([^.\[]+)|\[\]", path)
    return (found[1] or "", path[found.end():]) if found else ("", "")


def texts_of_union(node):
    """The texts of 'a' | 'b' | 'c', None when something else is in it."""
    if node is None:
        return None
    texts, pending = [], [node]
    while pending:
        one = pending.pop()
        if one.type in ("union_type", "parenthesized_type"):
            pending.extend(reversed(inner_nodes(one)))
        elif one.type == "literal_type" and inner_nodes(one) and inner_nodes(one)[0].type == "string":
            texts.append(string_value(inner_nodes(one)[0]))
        elif text_of(one) not in ("undefined", "null"):
            return None
    return tuple(texts)


def values_of(node):
    """OBJECT of (typeof OBJECT)[keyof typeof OBJECT]"""
    found = re.fullmatch(r"\(?typeof\s+([\w$]+)\)?\s*\[\s*(?:keyof\s+typeof\s+\1|number)\s*\]", text_of(node).strip()) if node is not None else None
    return found[1] if found else None


def target_named(pattern, name, path=()):
    """The way to a name inside a pattern: () for x, ("status",) for {status}, ("0",) for [x]."""
    if pattern is None:
        return None
    if pattern.type in ("identifier", "shorthand_property_identifier_pattern"):
        return path if text_of(pattern) == name else None
    if pattern.type in ("assignment_pattern", "object_assignment_pattern"):
        left = field(pattern, "left")
        return target_named(left, name, path + ((text_of(left),) if left.type == "shorthand_property_identifier_pattern" else ()))
    if pattern.type == "object_pattern":
        for item in inner_nodes(pattern):
            if item.type == "pair_pattern":
                found = target_named(field(item, "value"), name, path + (key_text(field(item, "key")),))
            elif item.type == "shorthand_property_identifier_pattern":
                found = path + (name,) if text_of(item) == name else None
            elif item.type == "object_assignment_pattern":
                found = target_named(item, name, path)
            else:
                found = None
            if found is not None:
                return found
    if pattern.type == "array_pattern":
        for position, item in enumerate(inner_nodes(pattern)):
            found = target_named(item, name, path + (str(position),))
            if found is not None:
                return found
    return None


def inner_parameter(function, position):
    listed = field(function, "parameters")
    items = [item for item in inner_nodes(listed) if item.type in ("required_parameter", "optional_parameter", "assignment_pattern", "identifier")] if listed is not None else []
    return items[position] if position < len(items) else None


@functools.lru_cache(maxsize=None)
def file_facts(path):
    """What the module says, without its tree. declared: (type, ".field") and (function, position, "" or ".field") -> (file, name) of a type."""
    with open(path, "rb") as source:
        text = source.read()
    try:
        module = ScriptFile(path, text)
        places = module.places()
    except RecursionError:
        return Facts((), {}, {}, {}, set(), {}, frozenset(), None, frozenset(), ())
    # what a field or a parameter is declared with: (type, ".field") or (function, position, "" or ".field") -> (file, name)
    typed = module.signatures()
    for name, fields in module.fields.items():
        for key, node in fields.items():
            for slot in module.type_slot(node, ""):
                typed[name, "." + key] = slot[1:3]
    return Facts(tuple(places), module.vocabularies, module.unions, module.alias_of, module.exported, typed, frozenset(module.top), module.default_name(),
                 frozenset(module.imported), tuple(module.tables()))
