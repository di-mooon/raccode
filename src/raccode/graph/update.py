"""The graph after an edit: which files changed, what of the other files that touches, and the entry point for everybody who asks."""
import contextlib
import json
import marshal
import os
import sqlite3
import struct
import time
import zlib

from raccode.graph import store
from raccode.graph.query import Graph
from raccode.graph.record import IMPORT, RECORD, UNKNOWN, identity, symbol_of

RETRY = 300        # seconds before an engine that failed is asked again
MANY_FILES = 200   # so many edited files are another branch: a whole build costs less
QUICK_FILES = 4   # more files at once are a checkout, not an edit
FEW_FILES = 20   # so many files that wait for a full reading leave an answer at once of use
REFRESH_PAUSE = 120   # seconds
ROUNDS = 3   # a changed type changes the types of its users, those of theirs, ...


class State:
    """fresh: the graph is that of the files on disk. stale: paths whose answers are old, or [] when nothing is known about them.
    late: there is no answer at once, refresh() has to come first."""

    def __init__(self, graph, fresh, stale=(), problem=None, late=False):
        self.graph, self.fresh, self.stale, self.problem, self.late = graph, fresh, list(stale), problem, late


BY_FOLDER = os.name == "nt"


def states(root, paths, by_folder=BY_FOLDER):
    """{path: (size, time)} of the files that are there. by_folder: Windows tells them with the list of a folder, and one question for
    each of thousands of files is slow there."""
    found = {}
    if by_folder:
        folders = {}
        for path in paths:
            folder, _slash, name = path.rpartition("/")
            folders.setdefault(folder, {})[name] = path
        for folder, names in folders.items():
            with contextlib.suppress(OSError), os.scandir(root + "/" + folder) as entries:
                for entry in entries:
                    if entry.name in names:
                        status = entry.stat()
                        found[names[entry.name]] = status.st_size, status.st_mtime_ns
        return found
    stat = os.stat
    for path in paths:
        with contextlib.suppress(OSError):
            status = stat(root + "/" + path)
            found[path] = status.st_size, status.st_mtime_ns
    return found


def changed_files(connection, root):
    """(changed or new paths, deleted paths, times of the folders when one changed) by size and time; git is asked for new files only
    when a folder changed."""
    changed, deleted = [], []
    known = {path: (size, moment) for path, size, moment in connection.execute("SELECT path, size, time FROM file WHERE live=1")}
    found = states(root, known)
    for path, state in known.items():
        now = found.get(path)
        if now is None:
            deleted.append(path)
            continue
        if now != state:
            changed.append(path)
    if BY_FOLDER and changed:   # the list of a folder may tell an older time than the file itself
        now = states(root, changed, by_folder=False)
        changed = [path for path in changed if now.get(path) != known[path]]
    moments, stat = json.loads(meta(connection, "folders") or "{}"), os.stat
    try:
        same = all(stat(root + "/" + folder).st_mtime_ns == moment for folder, moment in moments.items())
    except OSError:
        same = False
    if same:
        return changed, deleted, None
    from raccode.graph.build import project_files
    files, templates, now = project_files(root)
    changed += [path for path in files + templates if path not in known]
    return changed, deleted, now if now != moments else None


def facts_of(connection, path):
    row = connection.execute("SELECT id, facts, digest FROM file WHERE path=? AND live=1", (path,)).fetchone()
    if row is None:
        return None, None, None
    return row[0], marshal.loads(zlib.decompress(row[1])) if row[1] else None, row[2]


def meta(connection, key):
    row = connection.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row[0] if row else None


def problems(connection):
    """What the graph does not know: of all files, or of those read last."""
    return meta(connection, "problem") or meta(connection, "trouble")


def is_untyped(connection):
    """The graph has names only and it is time to try again: an engine appeared, or it failed some time ago."""
    if not meta(connection, "problem"):
        return False
    from raccode.graph import engine
    mark = engine.mark()
    return bool(mark) and (mark != meta(connection, "engine") or is_due(connection, "built"))


def is_due(connection, key):
    return abs(time.time() - float(meta(connection, key) or 0)) > RETRY


def set_meta(connection, key, value):
    connection.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (key, value))


def read_quickly(connection, root, changed, note):
    """The edited files without a full report of the engine. They stay on the list for the next full reading."""
    from raccode.graph import build, engine, links
    starts, packages, version = json.loads(meta(connection, "starts")), json.loads(meta(connection, "packages")), meta(connection, "python")
    others = {dotted: path for path, dotted in connection.execute("SELECT path, module FROM file WHERE live=1 AND module IS NOT NULL")}
    world = build.World({}, {}, others)
    behind = set(json.loads(meta(connection, "behind") or "[]"))
    runs, silent, quickly = {}, [], set(json.loads(meta(connection, "quickly") or "[]"))
    try:
        for path in changed:
            for process, _folder in runs.values():   # one engine at a time
                if process.poll() is None:
                    process.kill()
                    process.wait()
            if path.endswith(".py"):   # it works while the file is read
                with contextlib.suppress(engine.EngineError, OSError):
                    runs[path] = engine.start_quick(root, path, starts, packages, version)
            source = build.read_file(root, path)
            if source is None:
                continue
            old_number, old, mark = facts_of(connection, path)
            size, moment, sum_of_text, text = source
            reader = build.read_facts(path, text) if sum_of_text != mark else None
            if reader is None:   # the same text, or broken in the middle of an edit
                keep_old(connection, path, source, old_number, sum_of_text != mark)
                continue

            def ask(path=path):
                if path not in runs:
                    silent.append(path)
                    return {}
                with open(os.path.join(root, path), "rb") as handle:
                    content = handle.read()
                try:
                    return engine.references(*runs[path], content)
                except (engine.EngineError, OSError, ValueError):
                    silent.append(path)
                    return {}

            number = next_number(connection)
            before = {name: json.loads(data or "{}") for name, data in connection.execute("SELECT qual, data FROM node WHERE file=?", (old_number,))}
            posts, rest = build.join_quickly(path, number, reader, world, ask, old, text, before)
            note("joined " + path)
            classes = quick_classes(connection, path, reader, links.Names(path, reader, None, world), old_number)
            put(connection, number, path, source, reader, posts, classes, rest, world.name_of(path), build, links)
            behind.add(path)
            quickly.add(path)
    finally:
        for process, folder in runs.values():
            if process.poll() is None:
                process.kill()
                process.wait()
            engine.clean(folder)
    if behind:
        set_meta(connection, "behind", json.dumps(sorted(behind)))
        set_meta(connection, "quickly", json.dumps(sorted(quickly)))   # they say themselves which of their places are possible
    set_meta(connection, "trouble", "types of the edited files are not known: the engine gave no answer" if silent else None)
    note("saved")


def quick_classes(connection, path, reader, names, old_number):
    """Rows for save_classes(): a class with the same bases keeps its order, that of another is made from the orders of its bases."""
    before = {row[0]: json.loads(row[1] or "{}").get("b") for row in connection.execute("SELECT id, data FROM node WHERE file=? AND kind='class'", (old_number,))}
    rows = []
    for definition in reader.definitions:
        if definition[0] != "class":
            continue
        symbol, bases = symbol_of(path, definition[2]), definition[7]["b"]
        row = connection.execute("SELECT unknown, bases, mro FROM cls WHERE id=?", (identity(symbol),)).fetchone()
        if row is not None and before.get(identity(symbol)) == bases:
            rows.append((symbol, row[0] == 1, unpack(row[1]), unpack(row[2])[1:]))
            continue
        found = [names.static(base) if base else None for base in bases]
        numbers = [identity(base) for base in found if base]
        rows.append((symbol, len(numbers) < len(bases), numbers, merge_orders(0, [order_in(connection, number) for number in numbers], numbers)[1:]))
    return rows


def unpack(data):
    return list(struct.unpack("<{}q".format(len(data) // 8), data))


def order_in(connection, number):
    row = connection.execute("SELECT mro FROM cls WHERE id=?", (number,)).fetchone()
    return unpack(row[0]) if row else [number]


def repair(connection, root, changed, note=None):
    """Bring the changed files up to date inside an open transaction. Returns the paths that were read again."""
    from raccode.graph import build, engine, links   # heavy: only when something changed
    note = note or (lambda text: None)
    starts, packages, version = json.loads(meta(connection, "starts")), json.loads(meta(connection, "packages")), meta(connection, "python")
    waiting, done, problem = [], set(), None   # a file read twice in one repair would never end: two modules that import each other
    behind = json.loads(meta(connection, "behind") or "[]")
    set_meta(connection, "behind", "[]")
    set_meta(connection, "quickly", "[]")
    for path in dict.fromkeys(list(changed) + behind):
        source = build.read_file(root, path)
        if source is None:
            continue
        _number, _facts, digest = facts_of(connection, path)
        if digest == source[2] and path not in behind:   # a checkout changed the time, not the text
            mark_broken(connection, path, False)
            connection.execute("UPDATE file SET size=?, time=? WHERE path=? AND live=1", (source[0], source[1], path))
        else:
            waiting.append(path)
    known = {row[0] for row in connection.execute("SELECT path FROM file WHERE live=1")} | set(waiting)
    note("read")
    for _round in range(ROUNDS):
        if not waiting:
            break
        report, folder = None, None
        try:
            try:
                python = [path for path in waiting if path.endswith(".py")]
                if python:
                    process, folder = engine.run(root, (), starts, packages, version, python)
                    report = engine.finish(process, folder, root, known, engine.FILE_LIMIT)
            except (engine.EngineError, OSError, ValueError) as error:
                problem = "types of the edited files are not known: {}".format(error)
            note("engine")
            others = {dotted: path for path, dotted in connection.execute("SELECT path, module FROM file WHERE live=1 AND module IS NOT NULL")}
            world = build.World(report.modules if report else {}, build.LazyNames(report) if report else {}, others)
            touched = set()
            for path in waiting:
                touched |= replace(connection, root, path, world, report, build, links)
                done.add(path)
            note("joined")
        finally:
            if folder:
                engine.clean(folder)
        waiting = sorted(touched - done)
        if len(waiting) > build.AROUND:
            break
    add_behind(connection, waiting)   # the state says that they are old, the next question goes on with them
    if problem and engine.program() and not meta(connection, "problem"):   # it may have been the load of the machine
        set_meta(connection, "behind", json.dumps(sorted({path for path in done if path.endswith(".py")} | set(json.loads(meta(connection, "behind"))))))
        set_meta(connection, "tried", str(time.time()))
    set_meta(connection, "trouble", problem)
    return done


def add_behind(connection, paths):
    """Files to read again: a definition they name is gone, or a module they import has appeared."""
    if paths:
        set_meta(connection, "behind", json.dumps(sorted(set(json.loads(meta(connection, "behind") or "[]")) | set(paths))))


def users_of_file(connection, path):
    number, facts, _digest = facts_of(connection, path)
    if number is None:
        return set()
    names = {row[0] for row in connection.execute("SELECT qual FROM node WHERE file=? AND qual<>''", (number,))}
    names.update(facts[2]["interface"] if facts else ())
    importers = connection.execute("SELECT DISTINCT path FROM link JOIN file ON file.id=link.file WHERE dst=? AND kind='import' AND live=1", (identity(symbol_of(path, "")),))
    return (users_of(connection, path, names) | {row[0] for row in importers}) - {path}


def waiting_for(connection, new):
    """Files that import a module which was not there and whose file is new now."""
    if not new:
        return set()
    names = {"." + (path[:-12] if path.endswith("/__init__.py") else path[:-3]).replace("/", ".") for path in new if path.endswith(".py")}
    found = set()
    for module, path in connection.execute("SELECT note, path FROM link JOIN file ON file.id=link.file WHERE kind='absent' AND live=1"):
        if any(name.endswith(("." + module, "." + module.rpartition(".")[0])) for name in names):
            found.add(path)
    return found


def drop_classes(connection, numbers):
    """Classes that are gone: nobody is above them any more. A class below them keeps its order, its file is read again when it changes."""
    for number in numbers:
        if connection.execute("SELECT 1 FROM cls WHERE id=?", (number,)).fetchone() is None:
            connection.execute("DELETE FROM sub WHERE cls=?", (number,))


def forget(connection, path):
    """The file has no rows any more, its number is dead. Returns the numbers of its classes: who is above them is still in the table."""
    number, facts, _digest = facts_of(connection, path)
    if number is None:
        return []
    if facts:   # its own segment, when it had one: segment 0 is shared and stays
        connection.executemany("DELETE FROM post WHERE name=? AND seg=?", [(name, number) for name, _blob in facts[0]])
    connection.execute("UPDATE file SET live=0, facts=NULL WHERE id=?", (number,))
    connection.execute("DELETE FROM node WHERE file=?", (number,))
    connection.execute("DELETE FROM link WHERE file=?", (number,))
    connection.execute("DELETE FROM look WHERE file=?", (number,))
    classes = [row[0] for row in connection.execute("SELECT id FROM cls WHERE file=?", (number,))]
    connection.execute("DELETE FROM cls WHERE file=?", (number,))
    return classes


def replace(connection, root, path, world, report, build, links):
    """Read one file again. Returns the paths whose records may mean something else now."""
    source = build.read_file(root, path)
    if source is None:
        mark_broken(connection, path, os.path.exists(os.path.join(root, path)))
        return set()
    old_number, old, _digest = facts_of(connection, path)
    before = old[2]["interface"] if old else {}
    old_names = set(old[2]["last"]) if old else set()
    size, moment, _digest, text = source
    number = next_number(connection)
    reader = build.read_facts(path, text)
    if reader is None:   # broken in the middle of an edit: what was known before stays, and the state says so
        keep_old(connection, path, source, old_number, True)
        return set()
    posts, classes, rest = build.join_file(path, number, reader, world, report.folder if report else None, report.files.get(path, ()) if report else (), text,
                                           report.misfits.get(path, ()) if report else ())
    classes = [(symbol, own, [identity(base) for base in bases],
                list(dict.fromkeys([identity(base) for base in order] + [item for other in others for item in order_in(connection, identity(other))])))
               for symbol, own, bases, order, others in classes]
    after = rest["interface"]
    names = set(rest["names"])
    moved = {name for name in before.keys() | after.keys() if before.get(name) != after.get(name)} | (old_names ^ names)
    users = users_of(connection, path, moved) | users_of_meaning(connection, path, moved, before, after)
    put(connection, number, path, source, reader, posts, classes, rest, world.name_of(path), build, links)
    return users - {path}


def users_of_meaning(connection, path, moved, before, after):
    """Files for which the edit changes what a name means though they have no record of it: import app; app.make() after another
    «from .fast import make» in app/__init__.py."""
    found = importers(connection, path, not any(isinstance(table.get(name), str) for name in moved for table in (before, after))) if moved else set()
    classes = {identity(symbol_of(path, name[2:])) for name in moved if name.startswith("*<")}
    if classes:   # another type argument of a base: whatever is asked of an object of the class
        family = {row[0] for number in classes for row in connection.execute("SELECT cls FROM sub WHERE base=?", (number,))} | classes
        numbers = {record[0] for (data,) in connection.execute("SELECT data FROM post") for record in RECORD.iter_unpack(data) if record[7] in family}
        found.update(row[0] for row in connection.execute("SELECT path, id FROM file WHERE live=1") if row[1] in numbers)
    for name in moved:   # a decorator with another result: the users of what it decorates
        for qualified, other in connection.execute("SELECT node.qual, file.path FROM link JOIN node ON node.id=link.dst JOIN file ON file.id=node.file"
                                                   " WHERE link.kind='wraps' AND link.src=? AND file.live=1", (identity(symbol_of(path, name)),)).fetchall():
            found |= {other} | users_of(connection, other, {qualified})
    return found


def importers(connection, path, by_star=False):
    """Files that import the module, and those that get its names from one that takes them with a star. by_star: only through a star."""
    found, waiting = set(), [(path, by_star)]
    while waiting:
        item, only = waiting.pop()
        for other, note in connection.execute("SELECT DISTINCT path, note FROM link JOIN file ON file.id=link.file WHERE dst=? AND kind='import' AND live=1",
                                              (identity(symbol_of(item, "")),)).fetchall():
            if other not in found and (note or not only):
                found.add(other)
                if note:
                    waiting.append((other, False))
    return found


def keep_old(connection, path, source, number, is_broken):
    """The rows of the file stay, its size and time are the new ones. number: None for a file that is new."""
    size, moment, _digest, _text = source
    if number is None:
        connection.execute("INSERT INTO file VALUES(?,?,?,?,?,?,1,?)", (next_number(connection), path, size, moment, None, None, None))
    else:
        connection.execute("UPDATE file SET size=?, time=? WHERE id=?", (size, moment, number))
    mark_broken(connection, path, is_broken)


def mark_broken(connection, path, is_broken):
    before = broken(connection)
    after = sorted(set(before) | {path} if is_broken else set(before) - {path})
    if after != before:
        set_meta(connection, "broken", json.dumps(after))


def broken(connection):
    """Files with a syntax error now: their answers are those from before it."""
    return json.loads(meta(connection, "broken") or "[]")


def next_number(connection):
    number = int(meta(connection, "next"))
    set_meta(connection, "next", number + 1)
    return number


def put(connection, number, path, source, reader, posts, classes, rest, module, build, links):
    """The rows of one file under its new number, the old ones go away."""
    size, moment, digest, _text = source
    gone = forget(connection, path)
    mark_broken(connection, path, False)
    connection.execute("INSERT INTO file VALUES(?,?,?,?,?,?,1,?)", (number, path, size, moment, digest, module, build.pack_facts(reader, posts, rest)))
    connection.executemany("INSERT INTO node VALUES(?,?,?,?,?,?,?,?,?,?)", build.node_rows(path, number, reader))
    connection.executemany("INSERT INTO post VALUES(?,?,?)", [(name, number, blob) for name, blob in posts])
    connection.executemany("INSERT INTO link VALUES(?,?,?,?,?,?,?)", list(links.rows_of(number, path, rest)))
    connection.executemany("INSERT INTO look VALUES(?,?,?,?,?,?)", links.lookups_of(number, path, rest))
    save_classes(connection, number, classes, build)
    drop_classes(connection, gone)


def users_of(connection, path, names):
    """Files with a record that may mean one of the definitions, before or after the edit. An import gives the name on: the files that
    import it from there are users too."""
    paths = {row[0]: row[1] for row in connection.execute("SELECT id, path FROM file WHERE live=1")}
    numbers = set()
    for name in names:
        symbol = identity(symbol_of(path, name))
        owner = identity(symbol_of(path, name.rpartition(".")[0])) if "." in name else 0
        family = {row[0] for row in connection.execute("SELECT cls FROM sub WHERE base=?", (owner,))} if owner else set()
        short = name.rpartition(".")[2]
        records = [record for (data,) in connection.execute("SELECT data FROM post WHERE name=?", (short,)) for record in RECORD.iter_unpack(data) if record[0] in paths]
        imported = [(record[0], record[6]) for record in records if record[3] == IMPORT]
        meant = carried(symbol, short, imported, paths)
        numbers.update(file for file, target in imported if target in meant)
        for file, _line, _column, _kind, flags, _scope, target, receiver in records:
            if target in meant or receiver in family or flags & UNKNOWN and not receiver and not target:
                numbers.add(file)
    return {paths[number] for number in numbers}


def carried(symbol, short, imported, paths):
    """The symbol and the names under which other modules have it: {number}. imported: [(file, what it imports)] of the name."""
    meant, size = {symbol}, 0
    while size != len(meant):
        size = len(meant)
        meant.update(identity(symbol_of(paths[file], short)) for file, target in imported if target in meant)
    return meant


def save_classes(connection, number, rows, build):
    """rows: (symbol, unknown, numbers of the bases, numbers of the order without itself). Classes of the file, and the classes of other files below them: their order of classes follows."""
    orders = {}

    def order_of(identifier):
        if identifier not in orders:
            orders[identifier] = order_in(connection, identifier)
        return orders[identifier]

    for symbol, own, bases, order in rows:
        identifier = identity(symbol)
        numbers = [identifier] + list(order)
        old = {row[0] for row in connection.execute("SELECT base FROM sub WHERE cls=?", (identifier,))}
        was = unknown_in(connection, identifier)
        unknown = 1 if own else inherited(connection, numbers)
        connection.execute("INSERT OR REPLACE INTO cls VALUES(?,?,?,?,?,?)", (identifier, number, symbol, unknown, struct.pack("<{}q".format(len(bases)), *bases), struct.pack("<{}q".format(len(numbers)), *numbers)))
        orders[identifier] = numbers
        connection.execute("DELETE FROM sub WHERE cls=?", (identifier,))
        connection.executemany("INSERT OR REPLACE INTO sub VALUES(?,?)", [(base, identifier) for base in numbers])
        if old and old != set(numbers) or bool(was) != bool(unknown):
            for (child, data) in connection.execute("SELECT id, bases FROM cls WHERE id IN (SELECT cls FROM sub WHERE base=?) AND id<>?", (identifier, identifier)).fetchall():
                parents = unpack(data)
                merged = merge_orders(child, [order_of(parent) for parent in parents], parents)
                orders[child] = merged
                state = 1 if unknown_in(connection, child) == 1 else inherited(connection, merged)
                connection.execute("UPDATE cls SET mro=?, unknown=? WHERE id=?", (struct.pack("<{}q".format(len(merged)), *merged), state, child))
                connection.execute("DELETE FROM sub WHERE cls=?", (child,))
                connection.executemany("INSERT OR REPLACE INTO sub VALUES(?,?)", [(base, child) for base in merged])


def unknown_in(connection, number):
    row = connection.execute("SELECT unknown FROM cls WHERE id=?", (number,)).fetchone()
    return row[0] if row else 0


def inherited(connection, order):
    """2 when a class above has a base that is not known."""
    return 2 if any(unknown_in(connection, base) == 1 for base in order[1:]) else 0


def merge_orders(child, orders, parents):
    """The order Python gives a class (C3); on a conflict the plain one after another."""
    lists, result = [list(order) for order in orders] + [list(parents)], [child]
    while any(lists):
        for items in lists:
            if items and not any(items[0] in other[1:] for other in lists):
                head = items[0]
                break
        else:
            return result + [item for item in dict.fromkeys(item for items in lists for item in items) if item not in result]
        result.append(head)
        lists = [items[1:] if items and items[0] == head else items for items in lists]
    return result


def load(root, path=None, wait=0.0, refresh=True, create=True, note=None, quick=False, at_once=False):
    """open_state(); a file that is damaged somewhere in the middle is made again."""
    try:
        return open_state(root, path, wait, refresh, create, note, quick, at_once)
    except sqlite3.OperationalError:   # locked, a full disk: the file is as it was
        raise
    except sqlite3.DatabaseError:
        path = path or store.place_of(root)
        if not store.remove(path):
            return State(None, False, problem="the graph file is damaged and in use, remove it: " + path)
        return open_state(root, path, wait, refresh, create, note, quick, at_once)


def ask(root, question, path=None, **options):
    """(question(graph), state). The start reads a few pages only: a page that is damaged elsewhere shows itself in a question. Then the
    file is made again and the question asked once more."""
    state = load(root, path, **options)
    try:
        return question(state.graph) if state.graph is not None else None, state
    except sqlite3.OperationalError:
        raise
    except sqlite3.DatabaseError:
        state.graph.connection.close()
        path = path or store.place_of(root)
        if not store.remove(path):
            return None, State(None, False, problem="the graph file is damaged and in use, remove it: " + path)
        state = load(root, path, **options)
        return question(state.graph) if state.graph is not None else None, state


def open_state(root, path, wait, refresh, create, note, quick, at_once=False):
    """The graph of a working tree, up to date when that is possible now. Another process that writes at the same moment is waited for
    `wait` seconds, then the old state is given and marked.
    quick: right after an edit. The changed lines are read without full types: their places are possible, not certain, the files stand
    in `stale` until somebody loads the graph without quick.
    at_once: quick, and no graph (State.late) where even that takes long: there is none yet, a checkout changed many files, many wait for
    a full reading. refresh() makes it ready for the next question."""
    quick, create = quick or at_once, create and not at_once
    path = path or store.place_of(root)
    if path is None:
        return State(None, False, problem="not a git working tree")
    if not os.path.exists(path) and not create:
        return State(None, False, problem="there is no graph yet", late=True)
    try:
        connection = store.connect(path, wait)
    except sqlite3.OperationalError as error:
        return State(None, False, problem=store.CANNOT_WRITE.format(error))
    try:
        ready = store.is_ready(connection)
    except sqlite3.OperationalError:   # locked by a first build
        ready = False
    except sqlite3.DatabaseError:      # not a database any more: the file is ours and can be made again
        connection.close()
        if not store.remove(path):
            return State(None, False, problem="the graph file is damaged and in use, remove it: " + path)
        connection, ready = store.connect(path, wait), False
    if not ready or refresh and is_untyped(connection):
        if at_once or not ready and not create:
            connection.close()
            return State(None, False, problem="there is no graph yet", late=True)
        store.use_log(connection)
        refused = store.begin(connection)
        if refused and ready:
            return State(Graph(connection, root), False, problem=refused)
        if refused:
            connection.close()
            return State(None, False, problem=refused)
        if store.is_ready(connection) and not is_untyped(connection):   # built while this process waited
            connection.execute("ROLLBACK")
        else:
            whole(connection, root, note)
            return state_now(connection, root, [])
    if not refresh:
        return State(Graph(connection, root), False)
    version = connection.execute("PRAGMA data_version").fetchone()
    changed, deleted, folders = changed_files(connection, root)
    behind = json.loads(meta(connection, "behind") or "[]")
    if at_once and (len(changed) + len(deleted) > QUICK_FILES or len(behind) > FEW_FILES):
        connection.close()
        return State(None, False, problem="{} files changed since the graph was read".format(max(len(changed) + len(deleted), len(behind))), late=True)
    rests = quick or not behind or meta(connection, "trouble") and not is_due(connection, "tried")   # nothing to read, or the engine has just failed on it
    if not changed and not deleted and folders is None and rests:
        return state_now(connection, root, behind)
    refused = store.begin(connection)
    if refused and at_once and changed + deleted:   # the lines of these files have moved, the graph has the old numbers
        connection.close()
        return State(None, False, problem=refused, late=True)
    if refused:
        return State(Graph(connection, root), False, changed + deleted, refused)
    try:
        if connection.execute("PRAGMA data_version").fetchone() != version:   # another process may have done it
            changed, deleted, folders = changed_files(connection, root)
        if len(changed) > MANY_FILES or not quick and len(json.loads(meta(connection, "behind") or "[]")) > MANY_FILES:   # another branch, or a class most files use
            whole(connection, root, note)
            return state_now(connection, root, [])
        around = set()
        for item in deleted:
            mark_broken(connection, item, False)
            around |= users_of_file(connection, item)
        for item in deleted:
            drop_classes(connection, forget(connection, item))
        around |= waiting_for(connection, [path for path in changed if facts_of(connection, path)[0] is None])
        add_behind(connection, around - set(deleted) - set(changed))
        if quick and 0 < len(changed) <= QUICK_FILES:
            read_quickly(connection, root, changed, note or (lambda text: None))
        elif changed or json.loads(meta(connection, "behind") or "[]") and not quick:
            repair(connection, root, changed, note)
        if folders is not None:
            set_meta(connection, "folders", json.dumps(folders))
        connection.execute("COMMIT")
    except BaseException:
        if connection.in_transaction:
            connection.execute("ROLLBACK")
        raise
    return state_now(connection, root, json.loads(meta(connection, "behind") or "[]"))


def state_now(connection, root, behind):
    never = {path for path in broken(connection) if facts_of(connection, path)[1] is None}   # nothing older to answer from
    stale = sorted(set(behind) | set(broken(connection)) - never)
    text = "; ".join(filter(None, (problems(connection), "not read, a syntax error or no access: " + ", ".join(sorted(never)[:5]) if never else None)))
    graph = Graph(connection, root)
    graph.doubtful = (set(behind) - set(json.loads(meta(connection, "quickly") or "[]"))).union(*(importers(connection, path) for path in behind))
    return State(graph, not stale, stale, text or None)


def whole(connection, root, note=None):
    """The first build, or a new one, inside the transaction that begin() opened."""
    from raccode.graph import build
    try:
        build.build(root, connection, note)
        connection.execute("COMMIT")
    except BaseException:
        connection.execute("ROLLBACK")
        raise


def rebuild(root, path=None, wait=0.0, note=None):
    path = path or store.place_of(root)
    try:
        connection = store.connect(path, wait)
    except sqlite3.OperationalError as error:
        return State(None, False, problem=store.CANNOT_WRITE.format(error))
    refused = store.begin(connection)
    if refused:
        connection.close()
        return State(None, False, problem=refused)
    started = time.perf_counter()
    whole(connection, root, note)
    if note:
        note("whole build {:.2f} s".format(time.perf_counter() - started))
    return state_now(connection, root, [])


def refresh(root):
    """The full reading in a process of its own that nobody waits for: people and tests come first, one at a time for a working tree, and
    after a failure not again at every question. The exit code."""
    from raccode import prepare
    mark = store.place_of(root) + ".reading"
    with contextlib.suppress(OSError):
        if time.time() - os.path.getmtime(mark) < REFRESH_PAUSE:   # it is at work, or it was killed a moment ago
            return 0
    prepare.end_in_time(prepare.LIFE_SECONDS)
    if hasattr(os, "nice"):
        os.nice(prepare.LOW_PRIORITY)
    with open(mark, "w", encoding="ascii"):
        pass
    for _round in range(ROUNDS):   # a class most files use: the first round names them, the second reads them
        state = load(root)
        if state.graph is None:
            return 1
        if state.fresh:
            break
        state.graph.connection.close()
    state.graph.connection.close()
    os.chdir(root)
    from raccode.clones import api   # related.py asks it for functions with the same rare names
    api.project_indexes(api.default_cache_path(), with_left_out=False)
    os.remove(mark)
    return 0
