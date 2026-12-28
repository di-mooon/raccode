"""What a component or a function of a frontend is offered and never given: a prop no place that shows it passes, an argument
no call has. The compiler and the linters see one file; whether anybody passes the value only the callers say."""
import collections
import re

from raccode.clones import script
from raccode.clones.script import field, inner_nodes, line_of, text_of, unwrapped
from raccode.clones.script_code import TYPES_ONLY, code_of
from raccode.core import CHECK, is_silent_rule
from raccode.facts import TEST_HELP_PATTERN, is_published_package_export
from raccode.script_modules import ENTRY_PATTERN, script_modules

STATE_OF_CONTROL = re.compile(r"(is)?(disabled|hidden|loading|readonly|required|open|visible|checked|selected|active|error)$", re.IGNORECASE)   # every control offers them
GIVEN_BY_REACT = {"children", "key", "ref", "className", "style", "id", "sx", "as", "asChild"}   # a component set offers them to all
LEAST_CALLERS = 2   # one caller: the prop may wait for the next one
MOST_CALLING_FILES = 400   # callers in more files are not read
HANDED_ON = None   # the function goes somewhere its callers cannot be seen
Use = collections.namedtuple("Use", "kind line names count")   # "shown" with these props, "called" with so many arguments
Offer = collections.namedtuple("Offer", "name line place default")


def uses_in(code, local_name):
    """[Use] of a name in a file, HANDED_ON when it is handed on: as a value, with a spread, in a list of routes."""
    uses, pending = [], [code.root]
    while pending:
        node = pending.pop()
        if node.type in TYPES_ONLY or node.type == "import_statement":
            continue
        pending.extend(node.named_children)
        if node.type != "identifier" or text_of(node) != local_name:
            continue
        place = node.parent
        if place.type in ("jsx_opening_element", "jsx_self_closing_element"):
            props = [kid for kid in inner_nodes(place) if kid.type in ("jsx_attribute", "jsx_expression")]
            if any(kid.type == "jsx_expression" for kid in props):
                return HANDED_ON   # {...props}
            uses.append(Use("shown", line_of(place), frozenset(text_of(inner_nodes(kid)[0]) for kid in props), 0))
        elif place.type == "call_expression" and field(place, "function") == node:
            given = inner_nodes(field(place, "arguments"))
            if any(kid.type == "spread_element" for kid in given):
                return HANDED_ON
            first = unwrapped(given[0]) if given else None
            names = frozenset(script.key_text(field(item, "key")) if item.type == "pair" else text_of(item)
                              for item in inner_nodes(first)) if first is not None and first.type == "object" else None
            if first is not None and first.type == "object" and any(item.type == "spread_element" for item in inner_nodes(first)):
                names = None
            uses.append(Use("called", line_of(place), names, len(given)))
        elif place.type in ("jsx_closing_element", "export_specifier") or place.type in script.WRITTEN_BY and \
                field(place, script.WRITTEN_BY[place.type]) == node or place.type == "assignment_expression" \
                and text_of(field(place, "left")).endswith("displayName"):
            continue
        elif place.type == "member_expression" and text_of(field(place, "property")) == "displayName":
            continue
        elif place.type == "export_statement":   # export default Name
            continue
        else:
            return HANDED_ON
    return uses


def uses_of(path, name, names_outside):
    """[(file, Use)] of a function in the whole project. names_outside: the names it is exported under."""
    own = uses_in(code_of(path), name)
    if own is HANDED_ON:
        return HANDED_ON
    found, modules = [(path, use) for use in own], script_modules()
    if not names_outside:
        return found
    importers = modules.all_importers(path)
    if len(importers) > MOST_CALLING_FILES or modules.is_loaded_later(path):
        return HANDED_ON
    for importer in sorted(importers):
        code = code_of(importer)
        for local_name, meant in code.names.items():
            if meant[0] != "import":
                continue
            home, exported = modules.home_of(importer, *meant[1:])
            if home == path and exported == "*":
                return HANDED_ON
            if home == path and exported in names_outside:
                uses = uses_in(code, local_name)
                if uses is HANDED_ON:
                    return HANDED_ON
                found.extend((importer, use) for use in uses)
    return found


def outside_names(code, function, name):
    """The names other files import the function by."""
    names, node = set(), function
    if name in code.exported_names:
        names.update((name, "default"))
    while node is not None and node.type not in ("program", "statement_block"):
        if node.type == "export_statement":
            names.add("default" if any(kid.type == "default" for kid in node.children) else name)
        node = node.parent
    return names


def offers_of(function):
    """(props or fields of the first argument, arguments) a caller may leave out: they have a default, or their type says so."""
    fields, listed = [], []
    for place, parameter in enumerate(inner_nodes(field(function, "parameters")) if field(function, "parameters") is not None else ()):
        pattern = field(parameter, "pattern") or (field(parameter, "left") if parameter.type == "assignment_pattern" else parameter)
        default = field(parameter, "value") or (field(parameter, "right") if parameter.type == "assignment_pattern" else None)
        if pattern.type == "identifier" and place and (default is not None or parameter.type == "optional_parameter"):
            listed.append(Offer(text_of(pattern), line_of(pattern), place, default))
        if pattern.type != "object_pattern" or place or any(item.type == "rest_pattern" for item in inner_nodes(pattern)):
            continue   # {size = 4, ...props}: a dressed element of a component set, it offers what the element has
        for item in inner_nodes(pattern):
            if item.type == "object_assignment_pattern":
                fields.append(Offer(text_of(field(item, "left")), line_of(item), 0, field(item, "right")))
            elif item.type == "pair_pattern" and field(item, "value").type == "assignment_pattern":
                fields.append(Offer(script.key_text(field(item, "key")), line_of(item), 0, field(field(item, "value"), "right")))
    return fields, listed


def is_dead_switch(offer, function):
    """Is the value only a choice between two ways, one of which is never taken? A size, a text or a time with a default is a
    named setting, and options handed on to a library are the way the hooks of a project look."""
    default = unwrapped(offer.default) if offer.default is not None else None
    if STATE_OF_CONTROL.match(offer.name) or default is not None and default.type not in ("true", "false", "null", "undefined") \
            and not (default.type in ("object", "array") and not inner_nodes(default)):
        return False
    pending = [field(function, "body")]
    while pending:
        node = pending.pop()
        if node.type == "identifier" and text_of(node) == offer.name and is_tested_for_a_value(node):
            return True
        pending.extend(node.named_children)
    return False


def is_tested_for_a_value(node):
    """if (x), x ? a : b, x && a, !x, x ?? a, x === null ? a : b"""
    while True:
        parent = node.parent
        if parent.type == "unary_expression" and text_of(field(parent, "operator")) == "!":
            return True
        if parent.type in ("if_statement", "ternary_expression"):
            return field(parent, "condition") == node
        if parent.type == "binary_expression":
            if text_of(field(parent, "operator")) in ("&&", "||", "??") and field(parent, "left") == node:
                return True
        elif parent.type not in ("unary_expression", "parenthesized_expression"):
            return False
        node = parent


def check_offers_nobody_takes(file_path, changed_lines, findings):
    """A default in the pattern of a component, or an argument with a default, that no caller ever replaces."""
    if script.missing_packages() or TEST_HELP_PATTERN.search(file_path) or ENTRY_PATTERN.search(file_path) \
            or is_published_package_export(file_path):
        return   # the report tells once that the packages are not there
    code = code_of(file_path)
    for (line, name), function in sorted(code.functions.items()):
        holder = function.parent
        while holder is not None and holder.type not in ("program", "statement_block", "class_body", "arguments", "pair", "object"):
            holder = holder.parent
        if holder is None or holder.type != "program" or "." in name:
            continue
        fields, listed = offers_of(function)
        if is_silent_rule("OPTION_NEVER_PASSED/script-argument"):
            listed = []
        fields = [offer for offer in fields if offer.line in changed_lines and offer.name not in GIVEN_BY_REACT
                  and not offer.name.startswith(("data-", "aria-")) and is_dead_switch(offer, function)]
        listed = [offer for offer in listed if offer.line in changed_lines and is_dead_switch(offer, function)]
        if not fields and not listed:
            continue
        if script_modules().is_offered(file_path):   # asked last: it reads the imports of the whole project
            return
        uses = uses_of(file_path, name, outside_names(code, function, name))
        if uses is HANDED_ON or len(uses) < LEAST_CALLERS:
            continue
        shown = [use for _, use in uses if use.kind == "shown"]
        if shown and len(shown) == len(uses):
            add_offers(findings, file_path, name, [
                offer for offer in fields if not any(offer.name in use.names for use in shown)], uses, "prop")
        elif not shown:
            if all(use.names is not None or not use.count for _, use in uses):
                add_offers(findings, file_path, name, [offer for offer in fields if not any(
                    use.names and offer.name in use.names for _, use in uses)], uses, "option")
            add_offers(findings, file_path, name, [
                offer for offer in listed if not any(use.count > offer.place for _, use in uses)], uses, "argument")


def add_offers(findings, file_path, name, offers, uses, word):
    if not offers:
        return
    shown = ", ".join("{} (always {})".format(offer.name, " ".join(text_of(offer.default).split())[:40] if offer.default is not None else "undefined")
                      for offer in offers)
    many = "s"[:len(offers) > 1]
    message = "nobody passes the {}{} {} of {}: none of the {} places that {} it does ({}{}).".format(
        word, many, shown, name, len(uses), "show" if word == "prop" else "call",
        ", ".join("{}:{}".format(path, use.line) for path, use in uses[:2]), ", ..." if len(uses) > 2 else "")
    fix = "delete the {}{} and write the value where it is read, or pass it where it was meant to differ".format(word, many)
    if word == "prop":
        findings.add(CHECK, file_path, offers[0].line, "OPTION_NEVER_PASSED", message, fix, sub_rule="script-prop")
    else:
        findings.add(CHECK, file_path, offers[0].line, "OPTION_NEVER_PASSED", message, fix, sub_rule="script-argument")
