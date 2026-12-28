"""Is a likely copy of JavaScript or TypeScript code worth a change (a module of clones/api.py)? The facts are
those of clones/worth.py and some of components: markup, hooks, state. The weights are their own: what is work in a view of a
server is not what is work in a component."""
import math
import re

from raccode.clones import script
from raccode.clones.report import CORE
from raccode.clones.script import line_of, text_of
from raccode.clones.script_code import FRAMEWORK_HOOK, TYPES_ONLY, code_of, statement_lists
from raccode.clones.shape import all_nodes
from raccode.clones.worth import (
    DECIDE, LITERAL, LOG, OLD_PATTERN, WORK, called_names, facts_of, worth_of,
)

SCRIPT_QUERY = {"fetch", "axios", "get", "post", "put", "patch", "delete", "request", "findmany", "findfirst", "findunique",
                "query", "mutate", "mutateasync", "invalidatequeries", "select", "where", "from", "insert", "update", "execute"}
STATE_HOOKS = re.compile(r"use(State|Ref|Translations?|Router|Navigate|Params|SearchParams|Location|Theme|Context|Dispatch|Selector|"
                         r"Toast|Intl|Locale|Form|Pathname|Session|User|Styles|Id|T|[A-Z]\w*Context|[A-Z]\w*Store)$")
SCRIPT_WORK = {**WORK, "markup": .4, "text": .1, "state": .1, "hook": .7, "handler": .7}
# From this sum a finding is told. Read blind on projects the weights were not fitted on: 50 to 70 of 100 told ones are worth a
# change (50 without weights), and four of ten that are worth one are told; the rest is counted in a Note (--weak).
# None: every likely copy is told
SCRIPT_WORTH = 0.8477
# fact: (is it a count, which grows by its logarithm; mean, spread, weight)
SCRIPT_FACTS = {
    "places": (True, -1.3707, 0.9106, 0.2872),
    "work_nodes": (True, 2.8479, 1.5820, 0.2203),
    "params_per_statement": (True, -0.6996, 0.5138, 0.2027),
    "rest_nodes": (True, -4.5318, 1.7800, 0.1985),
    "saved": (True, 3.8937, 0.6228, 0.2107),
    "glue": (False, -0.3855, 0.3275, 0.1674),
    "gain_ratio": (True, 0.4254, 0.6423, 0.1567),
    "text_ratio": (False, 0.4864, 0.2451, 0.1589),
    "share": (False, 0.4958, 0.3164, 0.1628),
    "lin_whole_int": (False, 0.6326, 0.2276, 0.1412),
    "hole_step": (True, -0.4953, 0.6918, 0.1427),
    "work_rare": (True, 1.7035, 1.6083, 0.1303),
    "conditions_kept": (True, 0.5181, 0.6249, 0.1276),
    "decision_density": (False, 0.0262, 0.0387, 0.1228),
    "places_share": (True, -0.4402, 0.4296, 0.0931),
    "logic": (True, 3.3779, 1.2802, 0.0249),
}


def kind_of_script(node):
    """What a statement does for its function or component."""
    if node.kind == "element":
        return "markup"
    if node.kind == "show":
        return "text" if all(kid.kind in ("const", "words") for kid in node.kids) else "markup"
    called = called_names(node)
    if node.kind in ("assign", "do", "return") and any(map(FRAMEWORK_HOOK.match, called)):
        is_plain = all(STATE_HOOKS.match(name) for name in called) and node.size < 20
        return "state" if is_plain else "hook"
    if node.kind == "def":
        return "handler"
    known = {"raise": "raise", "if": "decide", "while": "decide", "for": "loop", "with": "frame", "try": "frame",
             "except": "frame", "handler": "frame"}.get(node.kind)
    if known:
        return known
    names, inside = {name.lower() for name in called}, list(all_nodes(node))
    if node.kind == "do" and names & LOG:
        return "log"
    if node.kind != "return" and not called and len(inside) <= 6:
        return "copy"
    if any(inner.kind in DECIDE for inner in inside):
        return "compute"
    if len(inside) >= 8 and sum(inner.kind in LITERAL for inner in inside) / len(inside) > .6:
        return "declare"
    if names & SCRIPT_QUERY:
        return "query"
    return "return" if node.kind == "return" else "call" if called else "compute"


def holds_code(element):
    """<Row onClick={save}> or <b>{total}</b>: not the plain markup around it."""
    kids = element.named_children
    tag = [kid for part in kids if part.type == "jsx_opening_element" for kid in part.named_children] if element.type == "jsx_element" else kids
    return any(kid.type == "jsx_expression" for kid in kids) or any(
        inner.type in ("jsx_expression", "jsx_element", "jsx_self_closing_element") for part in tag if part.type == "jsx_attribute" for inner in part.named_children)


class ScriptSide:
    """clones/worth.py, Side: of a function in JavaScript."""
    has_owner = has_base = has_yield = False

    def __init__(self, entry, lines):
        self.text = CORE.read_text(entry.file) or ""
        self.rows, code = self.text.split("\n"), code_of(entry.file)
        self.function, body = code.functions.get((entry.line, entry.name)), code.body(entry.line, entry.name)
        self.body = []
        if not body:
            return
        first, last = lines or (entry.line, entry.end_line)
        for statements in statement_lists(body):
            inside = [node for node in statements if first <= line_of(node) and node.end_point[0] + 1 <= last
                      and not any(kept.start_byte <= node.start_byte and node.end_byte <= kept.end_byte for kept in self.body)]
            self.body.extend(inside)
        if self.body:
            self.measure(entry)

    def measure(self, entry):
        first, last = min(map(line_of, self.body)), max(node.end_point[0] + 1 for node in self.body)
        reads, writes, self.statements, self.work, self.leaves_early = {}, {}, 0, 0, False
        pending = [(self.function, "", False)]
        while pending:
            node, role, is_inner = pending.pop()
            if node.type in TYPES_ONLY:
                continue
            place = first <= line_of(node) <= last
            if node.type.endswith(("_statement", "_declaration")) and place and node.type != "jsx_expression":
                self.statements += 1
                self.work += 1
                self.leaves_early |= node.type == "return_statement" and not is_inner and last < entry.end_line - 1
            elif node.type.startswith("jsx_") and node.type.endswith("element") and place:
                self.statements += node.type != "jsx_closing_element" and node.type != "jsx_opening_element"
                self.work += holds_code(node)
            if node.type in ("identifier", "shorthand_property_identifier", "shorthand_property_identifier_pattern"):
                (writes if role or node.type.endswith("pattern") else reads).setdefault(text_of(node), []).append(line_of(node))
            is_inner = is_inner or node.type in script.FUNCTIONS and node is not self.function
            pending.extend((kid, script.FunctionForm.name_role(node, position, role), is_inner)
                           for position, kid in enumerate(node.children) if kid.is_named)
        own = set(writes)
        self.inputs = len({name for name in own.intersection(reads) if any(first <= line <= last for line in reads[name])
                           and not any(first <= line <= last for line in writes[name])})
        self.outputs = len({name for name in own.intersection(reads) if any(first <= line <= last for line in writes[name])
                            and any(line > last for line in reads[name])})
        self.code_lines = sum(bool(row.strip()) and not row.strip().startswith(("//", "*", "/*")) for row in self.rows[first - 1:last])
        self.all_lines = sum(bool(row.strip()) for row in self.rows[entry.line - 1:entry.end_line]) or 1


def script_facts(index, finding, match, is_whole):
    facts = facts_of(index, finding, match, is_whole, ScriptSide, kind_of_script, SCRIPT_WORK)
    if facts is None:
        return None
    own, other, region = finding.pair.own, finding.pair.other, match.region
    told = match.whole if is_whole else region
    sizes, elements, handlers, lone, called, inside = {}, 0, 0, 0, set(), []
    for same in match.same:
        node = match.own_heads[same.own_index].node
        if is_whole or told.own_lines[0] <= node.line <= told.own_lines[1]:
            kind = kind_of_script(node)
            sizes[kind] = sizes.get(kind, 0) + node.size
            elements += node.kind == "element"
            handlers += node.kind == "def" or any(inner.kind == "lambda" for inner in all_nodes(node))
            lone += not same.holes
            called.update(called_names(node), called_names(match.other_heads[same.other_index].node))
            inside.extend(all_nodes(node))
    size = sum(sizes.values()) or 1
    logic = sum(sizes.get(kind, 0) for kind in ("decide", "query", "call", "compute", "loop", "raise", "return", "hook"))
    holes = [hole for hole in told.holes if hole.own is not None and hole.other is not None]
    values = [node.value for hole in holes for node in (hole.own, hole.other)]
    facts.update({
        "other_call": -sum(any(node.value in called or node.kind == "call" for node in (hole.own, hole.other)) for hole in holes),
        "other_place": -sum(isinstance(value, str) and "/" in value for value in values),
        "other_text": -sum(hole.own.kind in ("const", "words", "text") for hole in holes),
        "hole_size": -sum(max(hole.own.size, hole.other.size) for hole in holes) / size,
        "hole_block": -sum(node.size for hole in told.holes if hole.own is None or hole.other is None for node in (hole.own or hole.other,)) / size,
        "one_statement": -float(sum(sizes.get(kind, 0) > 0 for kind in sizes) == 1 and told.statements <= 1),
        "w_object": -sum(node.kind in ("dict", "pair", "const", "words", "text", "list") for node in inside) / max(len(inside), 1),
        "decisions": sum(node.kind in DECIDE for node in inside) + sum(node.kind in ("if", "for", "while", "raise", "try") for node in inside),
        "is_callback": -float(own.name.endswith(")") or other.name.endswith(")")),
        "is_whole": float(min(region.own_share, region.other_share) >= .75),
        "w_markup": -sizes.get("markup", 0) / size, "w_text": -sizes.get("text", 0) / size, "w_state": -sizes.get("state", 0) / size,
        "w_hook": sizes.get("hook", 0) / size, "logic": logic, "elements": elements, "handlers": handlers,
        "equal_statements": lone, "same_name": float(own.short_name == other.short_name),
        "same_file": float(own.file == other.file), "same_folder": float(own.file.rsplit("/", 1)[0] == other.file.rsplit("/", 1)[0]),
        "is_component": float("component" in (own.kind, other.kind)), "is_hook": -float("hook" in (own.kind, other.kind)),
        "nested": -float(own.is_nested), "places": -len(told.holes), "places_share": -len(told.holes) / max(told.statements, 1),
        "copies": len(finding.copies)})
    return facts


def script_weight(index, finding, match, is_whole):
    """clones/worth.py, weight_of."""
    if SCRIPT_WORTH is None:
        return None
    if any(OLD_PATTERN.search(entry.file) for entry in (finding.pair.own, finding.pair.other)):
        return -math.inf
    if match.region is None:
        return None
    facts = script_facts(index, finding, match, is_whole)
    return None if facts is None else worth_of(facts, SCRIPT_FACTS) - SCRIPT_WORTH
