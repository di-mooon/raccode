"""Questions of other programs as one JSON text in, one JSON text out.

In: {"places": [name, ...], "related": [path/file.py:Class.method, ...]}, each optional. A name: Class.method, path/file.py:Class.method or a bare name.
Out: {"format": 1, "problem": text or "", "late": true when the graph has to be read first (update.refresh, nobody waits here),
"note": what the graph could not read, "stale": [paths], "places": {name: {"definitions": [...], "more": [...]}},
"any_attribute": [[path, line]] of getattr(object, name) that can reach every attribute of the project,
"related": {function: [[path, line, name, [signs]], ...] or null for what is no function},
"no_index": true when functions with the same rare names were not looked for}.
problem is set: nothing is answered, the caller goes its old way and shows the text. A definition: symbol, kind, path, line,
places [path, line, scope, certain, reason], hidden [reason, [[path, line], ...]] and complete. A place that may mean the definition is
always there: the caller decides what to show."""
import json
import os
import sqlite3
import sys

from raccode.graph import engine, store, update
from raccode.graph.query import CERTAIN, FUNCTION_KINDS, is_test

FORMAT = 1
WAIT = 0.2   # seconds for another process that writes the graph
MOST_DEFINITIONS = 8   # a name with more of them (name, status): their places say nothing about the one the reader means


def answer_json(root, arguments):
    text = sys.stdin.read() if arguments[:1] in ([], ["-"]) else arguments[0]
    print(json.dumps(answer(root, json.loads(text))))
    return 0


def answer(folder, questions):
    """Without the engine the graph knows names only: nearly every place would be a guess."""
    problem = engine.missing()
    if problem:
        return {"format": FORMAT, "problem": problem}

    def ask(graph):
        untyped = update.meta(graph.connection, "problem")   # the engine failed when the graph was built
        if untyped:
            return {"untyped": untyped}
        result = {"places": {name: places_of_name(graph, name) for name in questions.get("places", ())}}
        result["any_attribute"] = sorted({(place.path, place.line) for place in graph.limits_of(None)}) if questions.get("places") else []
        return dict(result, **related_functions(graph, questions["related"])) if questions.get("related") else result

    root = store.repository(folder)
    if root is None:
        return {"format": FORMAT, "problem": "not a git working tree"}
    try:
        found, state = update.ask(root, ask, wait=WAIT, at_once=True)
    except sqlite3.Error as error:
        return {"format": FORMAT, "problem": "the graph cannot be read: {}".format(error)}
    can_write = os.access(os.path.dirname(store.place_of(root)), os.W_OK)
    if found is None or "untyped" in found:
        problem = found["untyped"] if found else state.problem or "there is no graph"
        return {"format": FORMAT, "problem": problem if can_write else problem + ", the git folder cannot be written", "late": state.late and can_write}
    late = can_write and (not state.fresh or found.get("no_index", False))
    notes = [state.problem or "", "a partial clone without the old files: which functions changed together is not known" if found.pop("no_history", False) else ""]
    return dict(found, format=FORMAT, problem="", note="; ".join(filter(None, notes)), stale=state.stale, late=late)


def related_functions(graph, names):
    from raccode.graph.related import index_of_functions, is_history_cut, related
    index, result, cut = index_of_functions(graph.root), {}, False
    for name in names:
        nodes = [node for node in definitions(graph, name)[0] if node.kind in FUNCTION_KINDS]
        result[name] = [[item.path, item.line, item.qual, signs] for item, signs in related(graph, nodes[0], index)] if nodes else None
        cut = cut or bool(nodes) and is_history_cut(graph, nodes[0])
    return {"related": result, "no_index": index is None, "no_history": cut}


# ---------- places of a name ----------

def places_of_name(graph, name):
    found, more = definitions(graph, name)
    return {"definitions": [answer_of(graph, node) for node in found], "more": [[node.path, node.line, node.qual] for node in more]}


def definitions(graph, text):
    """([definitions], [definitions that are too many to answer])"""
    path, colon, qualified = text.removeprefix("./").partition(":")
    if colon and not qualified.startswith(":"):
        text = path + "::" + qualified
    found = graph.find(text) or inherited(graph, text)
    code = [node for node in found if not is_test(node.path) and "/migrations/" not in "/" + node.path]
    found = [node for node in code or found if node.kind not in ("module", "template")]
    return ([], found) if len(found) > MOST_DEFINITIONS else (found, [])


def inherited(graph, text):
    """Device.full_clean is written in a class above Device."""
    owner, _dot, name = text.rpartition(".")
    result = {}
    for item in graph.find(owner, ("class",)) if owner else ():
        order = graph.order(item.id)
        above = (graph.nodes("name=? AND parent=?", (name, number)) for number in (order[0] if order else ()))
        result.update((node.id, node) for node in next(filter(None, above), ()))
    return list(result.values())


def ways_of_a_field(graph, node):
    """How a field is read or written without its name after a dot: a form with every field, a row filled by position."""
    owner = graph.by_id(node.parent) if node.parent else None
    if owner is None or owner.kind != "class" or node.kind in FUNCTION_KINDS or node.kind == "class":
        return []
    return graph.fields_without_name(node, owner, False) + graph.fields_without_name(node, owner, True)


def answer_of(graph, node):
    result, places = graph.uses(node), {}
    for place in result.places:
        key, certain = (place.path, place.line), place.state == CERTAIN
        if key not in places or certain and not places[key][3]:
            places[key] = [place.path, place.line, place.scope.qual, certain, place.reason]
    reasons = {}
    for reason, found in result.hidden + ways_of_a_field(graph, node):
        reasons.setdefault(reason, set()).update((place.path, place.line) for place in found if not isinstance(place, str))
    hidden = [[reason, sorted(found - set(places))] for reason, found in reasons.items()]
    return {"symbol": node.symbol, "kind": node.kind, "path": node.path, "line": node.line, "name": node.name,
            "places": [places[key] for key in sorted(places)], "hidden": hidden, "complete": not reasons and not result.limits and all(place[3] for place in places.values()), "outside": result.outside}
