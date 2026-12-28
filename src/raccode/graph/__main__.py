"""python -m raccode.graph <question> <name> [--root FOLDER]: short answers about the code of the project."""
import collections
import gc
import os
import sqlite3
import sys

from raccode.graph import engine, store, update
from raccode.graph.query import CERTAIN, COMPLETE, KIND_NAMES, is_test
from raccode.runtime import stay_offline

NO_ENGINE = 5      # exit code
FEW_TESTS = 12     # so many are never too many to list
FEW_GROUPS = 6     # classes with certain tests, when most tests of the project may run the definition
NAMES = 8          # of one class in one line
QUESTIONS = ("find", "callers", "callees", "uses", "readers", "writers", "subclasses", "tests", "copies", "neighbours", "path")
HELP = """raccode graph <question> <definition> [options]

definition: a name, Class.method, app.models.Order, path/file.py::Class.method or path/file.py:120
questions:
  find        definitions with this name
  callers     who calls it (class: who makes objects, property: who reads it)
  callees     what it calls
  uses        every place that means it
  readers     who reads a field, attribute, constant
  writers     who sets it
  subclasses  classes below a class
  tests       tests that run it or may run it
  copies      functions that do the same work, whole or in part
  neighbours  one step around it: what it uses, what uses it
  path A B    how A leads to B through calls, routes, signals, templates
  build       build the graph again
  refresh     read the edited files in full, in the background: for a program that does not wait
  json TEXT|- the questions of another program, see programs.py: JSON in, JSON out
options:
  --root FOLDER   a folder inside the working tree (default: the current one)
  --limit N       at most N places (default 40)
  --tests         list the places in the tests too (default: a count per file, the code of the project comes first)
  --old           answer from the graph as it lies on disk, do not look for edited files
  --quick         right after an edit: the changed lines are read without full types, their places are «possible»
  --times         show how long the steps took
Exit code: 0 an answer, 1 no such definition, 2 wrong arguments, 3 no graph can be made here, 5 an answer without types: the type engine is not
installed (the package was installed without its dependencies), the first line holds the command that installs it, nearly every place is «possible».
Linux: measured. Windows: not tried on Windows, its paths, locks and file names are only simulated in the tests.
A line with «possible» is a place where the type of the object is not known; «not complete» lists what may hide more places."""


def option(arguments, name, default=None):
    if name in arguments:
        position = arguments.index(name)
        value = arguments[position + 1] if position + 1 < len(arguments) else default
        del arguments[position:position + 2]
        return value
    return default


def flag(arguments, name):
    if name in arguments:
        arguments.remove(name)
        return True
    return False


def show_place(place):
    kind = "" if place.kind == 0 else " " + KIND_NAMES[place.kind]
    note = "" if place.state == CERTAIN and not place.reason else " (possible: {})".format(place.reason) if place.state != CERTAIN else " ({})".format(place.reason)
    return "  {}:{}{} in {}{}".format(place.path, place.line, kind, place.scope.qual or "the module", note)


def per_file(paths, most=8):
    """"tests/test_a.py 12, tests/test_b.py 3 and 4 more files": the files with the most places first."""
    counts = sorted(collections.Counter(paths).items(), key=lambda item: (-item[1], item[0]))
    return ", ".join("{} {}".format(path, count) for path, count in counts[:most]) + (" and {} more files".format(len(counts) - most) if len(counts) > most else "")


def show(answer, limit, with_tests=False):
    """The code of the project first, the certain places before the possible ones; places in tests as a count, a model pays for every line."""
    print("{} {}  {}:{}".format(answer.node.kind, answer.node.qual or answer.node.name, answer.node.path, answer.node.line))
    apart = not with_tests and not is_test(answer.node.path)
    tests = [place for place in answer.places if is_test(place.path)]
    places = sorted((place for place in answer.places if not apart or not is_test(place.path)), key=lambda place: (is_test(place.path), place.state != CERTAIN))
    for place in places[:limit]:
        print(show_place(place))
    if len(places) > limit:
        print("  ... {} more (--limit): {}".format(len(places) - limit, per_file([place.path for place in places[limit:]])))
    if apart and tests:
        print("  in tests {} places (--tests lists them): {}".format(len(tests), per_file([place.path for place in tests])))
    print("  {} places, {}".format(len(answer.places), COMPLETE if answer.complete else "not complete:"))
    for reason, places in answer.hidden:
        places = sorted(places, key=lambda place: is_test(place.path))
        print("    {}{}".format(reason, ": " + ", ".join("{}:{}".format(place.path, place.line) for place in places[:6]) if places else "")
              + (" and {} more".format(len(places) - 6) if len(places) > 6 else ""))
    if answer.limits:
        print("  not seen here: {} places take any attribute of any object by a name made at run time, like {}:{}".format(
            len(answer.limits), answer.limits[0].path, answer.limits[0].line))
    if answer.outside:
        print("  from outside: " + "; ".join(answer.outside))


def show_tests(reach, node, limit):
    """At most limit lines: the certain tests by class, the nearest first; the others as a count per file. A list of half the project
    helps nobody to choose: then only the certain ones and that sentence."""
    found, hidden = reach.ranked_tests(node)
    total, reasons = reach.count_of_tests(), list(hidden)[:4]
    many = len(found) > FEW_TESTS and len(found) * 3 > total
    certain = [row for row in found if row[1] == CERTAIN]
    likely, nearest = [], {}   # found begins with the nearest: a test many steps away seldom runs the definition
    for test, state, steps in found:
        if state != CERTAIN:
            likely.append(test.path)
            nearest.setdefault(test.path, steps)
    room = max(1, limit - len(reasons) - 5)   # the lines around the lists
    groups = {}
    for test, _state, steps in certain:
        groups.setdefault((steps, "::".join(filter(None, (test.path, test.qual.rpartition(".")[0])))), []).append(test.name)
    shown = list(groups.items())[:FEW_GROUPS if many else room if not likely else max(1, room * 2 // 3)]
    if certain:
        print("  reach it by certain calls, {} tests, the nearest first:".format(len(certain)))
    for (steps, place), names in shown:
        print("  {}{}: {}{}".format(place, "" if steps == 1 else " (through {} more)".format(steps - 1), ", ".join(names[:NAMES]),
                                    " and {} more".format(len(names) - NAMES) if len(names) > NAMES else ""))
    if len(groups) > len(shown):
        print("  ... {} more classes, further away".format(len(groups) - len(shown)))
    if many:
        print("  {} of {} tests of the project may run it: too many to choose from, run the whole set".format(len(found), total))
    elif likely:
        print("  may run it, {} tests, the nearest files first:".format(len(likely)))
        counts = sorted(collections.Counter(likely).items(), key=lambda item: (nearest[item[0]], -item[1], item[0]))
        lines = room - len(shown)
        for path, count in counts[:lines]:
            print("  {}: {}".format(path, count))
        if len(counts) > lines:
            print("  ... {} more files".format(len(counts) - lines))
    print("  {} tests, {}".format(len(found), "not all of them may be here:" if hidden else "these are all"))
    for reason in reasons:
        print("    " + reason)


def ways(graph, question, nodes, limit):
    from raccode.graph.reach import Reach   # the other questions do not pay for it
    reach = Reach(graph)
    if question == "tests":
        show_tests(reach, nodes[0], limit)
    elif question == "neighbours":
        text, _classes = graph.returns(nodes[0])
        if text:
            print("returns: " + text)
        makers = graph.returned_by(nodes[0]) if nodes[0].kind == "class" else []
        if makers:
            print("returned by:")
            for node in makers[:limit]:
                print("  {}  {}".format(node.symbol, node.data.get("t")))
        print("used by:")
        for node, state, why in sorted(reach.users(nodes[0])[0], key=lambda user: (is_test(user[0].path), user[1] != CERTAIN))[:limit]:
            print("  {}{}".format(node.symbol, " ({})".format(", ".join(part for part in (state if state != CERTAIN else "", why) if part)) if why or state != CERTAIN else ""))
        print("uses:")
        targets = {item.symbol: why for _name, _record, found in graph.callees(nodes[0]) for item, why in found}
        for symbol, why in list(targets.items())[:limit]:
            print("  {}{}".format(symbol, " (possible: {})".format(why) if why else ""))
    else:
        steps = reach.path(nodes[0], nodes[1])
        if steps is None:
            print("no way from {} to {} is known".format(nodes[0].symbol, nodes[1].symbol))
            return 1
        for node, why in steps:
            print("  {}:{} {}{}".format(node.path, node.line, node.qual or node.name, "  -> " + why if why else ""))
    return 0


def main(arguments):
    kept = list(arguments)
    try:
        return run(arguments)
    except sqlite3.OperationalError:
        raise
    except sqlite3.DatabaseError as error:   # a page of the file is damaged: update.ask() does the same for callers in Python
        gc.collect()   # closes the connection of the failed question: Windows keeps an open file
        root = store.repository(option(list(kept), "--root", os.getcwd()))
        if not store.remove(store.place_of(root)):
            print("the graph file is damaged ({}) and in use".format(error))
            return 3
        return run(kept)


def run(arguments):
    if arguments[:1] in (["-h"], ["--help"]):
        print(HELP)
        return 0
    limit = option(arguments, "--limit", "40")
    limit = int(limit) if limit.isascii() and limit.isdigit() else 40
    folder = option(arguments, "--root", os.getcwd())
    note = (lambda text: print("  " + text, file=sys.stderr)) if flag(arguments, "--times") else None
    old, quick, with_tests = flag(arguments, "--old"), flag(arguments, "--quick"), flag(arguments, "--tests")
    root = store.repository(folder)
    if not arguments or arguments[0] in ("-h", "--help") or root is None:
        print(HELP if root is not None else "{} is not inside a git working tree".format(folder))
        return 0 if arguments and root is not None else 2
    if arguments[0] == "refresh":
        return update.refresh(root)
    if arguments[0] == "json":
        from raccode.graph.programs import answer_json
        return answer_json(root, arguments[1:])
    question, names = arguments[0], [name.encode("utf-8", "replace").decode() for name in arguments[1:]]   # bytes that are not UTF-8
    if question == "build":
        state = update.rebuild(root, note=note)
    else:
        state = update.load(root, wait=1.0, refresh=not old, note=note, quick=quick)
    if state.graph is None:
        print(state.problem)
        return 3
    if state.problem:
        print(state.problem)
    if not state.fresh and not old:
        print("old answer for: " + (", ".join(state.stale[:8]) or "files edited meanwhile"))
    code = 0 if question == "build" else answer(state, question, names, limit, with_tests)
    return NO_ENGINE if code == 0 and not old and engine.missing() else code


def answer(state, question, names, limit, with_tests):
    if len(names) != (2 if question == "path" else 1) or question not in QUESTIONS:
        print(HELP)
        return 2
    nodes = []
    for name in names:
        found = state.graph.find(name)
        if not found:
            print("no definition {} in the project".format(name))
            return 1
        if question == "find" or len(found) > 1:
            for node in found[:limit]:
                print("{}  {}".format(node.kind, node.symbol if node.qual else node.path) + "  line {}".format(node.line))
            if question != "find":
                print("{} definitions fit: name one of them".format(len(found)))
            return 0
        nodes.append(found[0])
    node = nodes[0]
    if question == "copies":
        from raccode.graph.copies import copies
        found = copies(state.graph, node)
        for copy in found[:limit]:
            print("  {}:{}-{} {}  {:.0%} of it, {} differences".format(copy.node.path, *copy.lines, copy.node.qual, copy.share, copy.differences))
        print("  {} copies".format(len(found)))
        return 0
    if question in ("tests", "neighbours", "path"):
        return ways(state.graph, question, nodes, limit)
    if question == "callees":
        for name, record, targets in state.graph.callees(node)[:limit]:
            print("  {}:{} {} -> {}".format(node.path, record[1], name, ", ".join(item.symbol + (" (possible: {})".format(why) if why else "") for item, why in targets[:4])
                                            or "not known"))
    elif question == "subclasses":
        below, unknown = state.graph.subclasses(node)
        for item in below:
            print("  {}  {}:{}".format(item.qual, item.path, item.line))
        print("  {} classes{}".format(len(below), "; the bases of {} classes of the project are not known".format(len(unknown)) if unknown else ", complete"))
    else:
        show(getattr(state.graph, question)(node), limit, with_tests)
    return 0


if __name__ == "__main__":
    stay_offline()
    for stream in (sys.stdout, sys.stderr):   # Windows prints in the code page of the console otherwise
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1:]))
