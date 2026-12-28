"""First build of the graph in several processes.

The parent starts the engine and joins the results, the workers read the files. First they read the text, then, when the engine is
done, its report of the same files."""
import contextlib
import gc
import hashlib
import json
import marshal
import os
import re
import struct
import subprocess
import sys
import time
import traceback
import zlib

from raccode.graph import engine, links, store
from raccode.graph.facts import Reader
from raccode.graph.quick import Kept, QuickJoiner, carry, units
from raccode.graph.record import ANNOTATION, BASE, CALL, DELETE, READ, UPDATE, WRITE, identity, symbol_of
from raccode.graph.resolve import Joiner, World, names_of_module
from raccode.graph.templates import TemplateReader, is_template
from raccode.model.index import IMPORT_PATTERN, SKIPPED_FOLDERS, ModuleMap, decode, list_python_files, parse_text, run_git

WORKERS_LIMIT = engine.THREADS   # they work while the engine does, or after it
SMALL = 250          # files for one worker: a process costs 100-200 ms before it does anything
ENGINE_KINDS = {CALL, READ, WRITE, UPDATE, DELETE, BASE, ANNOTATION}
SETTLED = 2 * 10 ** 9   # a folder changed less than 2 seconds ago may change again within the same tick of its file system
HEADER_LINES = 12    # a class statement with one base on each line
DOTTED = re.compile(r"\w+(?:\.\w+)+")
AROUND = 200         # files whose facts an edit may change before a whole build is cheaper


class Sources:
    """The part of model.index.ProjectFiles that ModuleMap needs: files and what they import."""

    def __init__(self, files, imports):
        self.files, self.summaries = files, {path: {"m": imports.get(path, ())} for path in files}


def project_files(root):
    """(Python files, templates, {folder: its time}) that git knows or would take. The times are read before the files: a file made in
    between changes them, and the next question looks again."""
    started = time.time_ns()
    listed = run_git(root, ["ls-files", "-z", "--cached", "--others", "--exclude-standard"])
    paths = listed.split("\0") if listed is not None else list_python_files(root)
    folders, kept = {""}, set()
    for path in paths:   # all files: a folder of texts can get its first Python file
        folder = path.rpartition("/")[0]
        if folder not in folders:
            if SKIPPED_FOLDERS.intersection(folder.split("/")):
                continue
            while folder not in folders:
                folders.add(folder)
                folder = folder.rpartition("/")[0]
        if path:
            kept.add(path)
    times = {folder: moment if moment < started - SETTLED else 0 for folder, moment in folder_times(root, folders).items()}
    return sorted(path for path in kept if path.endswith(".py")), sorted(path for path in kept if is_template(path)), times


def folder_times(root, folders):
    found = {}
    for folder in folders:
        with contextlib.suppress(OSError):
            found[folder] = os.stat(root + "/" + folder).st_mtime_ns
    return found


def imported_modules(text):
    modules = set()
    for match in IMPORT_PATTERN.finditer(text):
        if match.group(1):
            modules.add(match.group(1))
        else:
            modules.update(part.split()[0] for part in match.group(2).split(",") if part.strip())
    return sorted(modules)


def starts_of(files, imports):
    """Folders the imports start from, the deepest first: a file gets the shortest name, and is not solved twice under two names."""
    modules = ModuleMap(Sources(files, imports))
    total = sum(modules.roots.values()) or 1
    folders = {root for root, weight in modules.roots.items() if weight >= max(2, total // 2000)}
    folders.add(())
    return ["/".join(folder) for folder in sorted(folders, key=lambda parts: (-len(parts), parts))]


# ---------- one file ----------

def read_file(root, path):
    """(size, time, digest, text) or None."""
    try:
        full = os.path.join(root, path)
        status = os.stat(full)
        with open(full, "rb") as handle:
            content = handle.read()
    except OSError:
        return None
    # git may give the same text other line ends on another machine or after a checkout
    return status.st_size, status.st_mtime_ns, hashlib.sha1(content.replace(b"\r\n", b"\n")).hexdigest(), decode(content)


def read_facts(path, text):
    if not path.endswith(".py"):
        return TemplateReader(path, text)
    tree = parse_text(text)
    if tree is None:
        return None
    try:
        return Reader(tree)
    except RecursionError:
        return None


def class_rows(path, module_id, definitions, reader, world, joiner):
    """[(symbol, unknown, [symbols of the bases], [symbols of the order], [bases one of which is taken])] of the classes of a file."""
    written = {}
    for definition in reader.definitions:
        if definition[0] == "class":
            written[definition[2]] = definition[7]
    rows = []
    names = world.names.get(module_id, ({}, {}))[0] if module_id is not None else {}
    for number, item in (definitions["class_definitions"] if definitions else {}).items():
        qualified = names.get(int(number), item["name"])
        data = written.pop(qualified, None)
        if data is None:
            continue   # made by a call: namedtuple("Point", ...)
        order = item.get("mro")
        solved = order.get("Resolved") if isinstance(order, dict) else None
        bases = [world.class_symbol(base) for base in item.get("bases") or ()]
        expected = [name for name in data["b"] if name not in ("object", "Generic", "Protocol", "typing.Generic", "typing.Protocol", "t.Generic")]
        unknown = solved is None or len(bases) < len(expected)
        others = one_of(qualified, bases, reader, joiner) if unknown else []
        rows.append((symbol_of(path, qualified), unknown, bases + others, [world.class_symbol(base) for base in solved or item.get("bases") or ()], others))
    for qualified, data in written.items():
        rows.append((symbol_of(path, qualified), bool(data["b"]), [], [], []))
    return rows


def one_of(qualified, known, reader, joiner):
    """Classes a base can be when it is imported in both branches of an if: the engine leaves such a base out of the order."""
    header = next((definition for definition in reader.definitions if definition[2] == qualified and definition[0] == "class"), None)
    found = []
    for name, kind, line, column, owner, how, key, _receiver, _note in reader.places if header else ():
        if kind == BASE and owner == header[6] and header[3] <= line <= header[3] + HEADER_LINES and line <= header[5]:
            place = "{0}:{1}-{0}:{2}".format(line, column + 1, column + 1 + len(name.encode())) if how is not None else key
            symbols, _exhaustive, itself, _text = joiner.classes(place)
            found += [symbol for symbol in symbols if itself and symbol not in known and symbol not in found]
    return found


def with_others(orders, others):
    """The orders of classes with all the bases that can stand in them. others: {symbol: [bases one of which is taken]}."""
    def whole(symbol, seen):
        result = []
        for item in [symbol] + orders.get(symbol, []):
            if item not in result:
                result.append(item)
            for other in others.get(item, ()):
                if other not in seen:
                    seen.add(other)
                    result += [below for below in whole(other, seen) if below not in result]
        return result

    return {symbol: whole(symbol, set())[1:] if any(item in others for item in [symbol] + order) else order for symbol, order in orders.items()}


def type_text(entry):
    return entry.get("string") if entry else None


def interface(definitions, names):
    """{qualified name: hash of what the other files can see of it}: signatures, bases, types of fields and constants. An edit that
    keeps them does not change what a place in another file means."""
    if definitions is None:
        return {}
    classes, functions = names
    seen = {}

    def note(name, value):
        seen.setdefault(name, []).append(repr(value))

    for key, item in definitions["function_definitions"].items():
        shape = [sorted(flag for flag in item if flag.startswith("is_")), len(item.get("decorator_callees") or ())]
        for signature in item.get("undecorated_signatures") or ():
            parameters = signature.get("parameters")
            listed = parameters.get("List") if isinstance(parameters, dict) else None
            shape.append([(kind, body.get("name"), type_text(body.get("annotation")), body.get("required"))
                          for parameter in listed or () for kind, body in parameter.items()] if listed is not None else str(parameters)[:40])
            shape.append(type_text(signature.get("return_annotation")))
        note(functions.get(key, item["name"]), shape)
    for number, item in definitions["class_definitions"].items():
        full = classes.get(int(number), item["name"])
        note(full, [base["module_name"] + "." + base["class_name"] for base in item.get("bases") or ()])
        for name, field in (item.get("fields") or {}).items():
            note(full + "." + name, type_text(field.get("type")))
    for name, item in definitions["global_variables"].items():
        note(name, type_text(item.get("type")))
    return {name: hashlib.blake2b("\n".join(sorted(value)).encode("utf-8", "surrogatepass"), digest_size=6).digest() for name, value in seen.items()}


def bindings(reader):
    """The names a module has from others: from shop.models import Order in app/__init__.py gives app.Order."""
    found = {}
    for module, name, alias, level, _line, owner in reader.imports:
        if owner == 0 and name:   # two sources of a name: a star after a star, try and except ImportError
            found[alias or name] = found.get(alias or name, "") + "{}.{}.{} ".format(level, module, name)
    found.update(reader.general)
    return found


def note_overrides(reader, definitions, world, module_id):
    """o in the data of a method: the method above that it replaces. One of a library is called by the library."""
    functions = (world.names.get(module_id) or ({}, {}))[1]
    above = {}
    for key, item in definitions["function_definitions"].items():
        base = item.get("overridden_base_method")
        if base:
            symbol, _name, inside = world.function(base)
            if symbol != "builtins.object.__init__":   # nobody but the language calls it
                above[functions.get(key, item["name"])] = symbol if inside else "library"
    for definition in reader.definitions:
        if definition[0] == "method" and definition[2] in above:
            definition[7]["o"] = above[definition[2]]


def note_results(path, reader, definitions, world, module_id):
    """t in the data of a function: the type it returns, as the engine writes it. The rows «returns» lead to the classes of the project in it."""
    functions = (world.names.get(module_id) or ({}, {}))[1]
    texts = {}
    for key, item in definitions["function_definitions"].items():
        name = functions.get(key, item["name"])
        for signature in item.get("undecorated_signatures") or ():
            text = type_text(signature.get("return_annotation"))
            if text and text not in ("None", "Unknown", "Any") and text not in texts.setdefault(name, []):
                texts[name].append(text)
    rows = []
    for definition in reader.definitions:
        if definition[0] in ("function", "method") and texts.get(definition[2]):
            text = definition[7]["t"] = " or ".join(texts[definition[2]])
            symbols = {world.class_of_dotted(word) for word in DOTTED.findall(text)}
            rows += [("returns", symbol_of(path, definition[2]), symbol, definition[3], "") for symbol in sorted(symbols - {None})]
    return rows


def keep_data(path, reader, kept, old_rows, before):
    """What only the full report knows of a definition, for the quick reading. before: {qualified name: data} of the last state.
    o stays while the bases of the class are the same, for a new method it is not known; t stays with an unchanged function."""
    now = {definition[2]: definition[7] for definition in reader.definitions}
    unchanged = {}
    for kind, _name, qualified, line, _column, _last, _parent, data in reader.definitions:
        was = before.get(qualified, {})
        if kind == "method":
            owner = qualified.rpartition(".")[0]
            if qualified not in before or before.get(owner, {}).get("b") != now.get(owner, {}).get("b"):
                data["o"] = "unread"
            elif "o" in was:
                data["o"] = was["o"]
        if kind in ("function", "method") and "t" in was and line in kept.new:
            data["t"] = was["t"]
            unchanged[symbol_of(path, qualified)] = line
    return [(kind, source, target, unchanged[source], note) for kind, source, target, _line, note in old_rows if kind == "returns" and source in unchanged]


def join_file(path, number, reader, world, folder, reports, text="", misfits=()):
    """Everything the store keeps of one file."""
    calls = types = definitions = module_id = None
    results = []
    for module_id, name in reports[:1]:
        calls = engine.read_part(folder, "call_graphs", name)["call_graphs"]
        types = engine.read_part(folder, "type_of_expressions", name)["functions"]
        definitions = engine.read_part(folder, "definitions", name)
        note_overrides(reader, definitions, world, module_id)
        results = note_results(path, reader, definitions, world, module_id)
    joiner = Joiner(path, number, reader, world, calls, types)
    classes = class_rows(path, module_id, definitions, reader, world, joiner)
    rest = links.read(path, reader, joiner, world)
    posts = [(name, bytes(blob)) for name, blob in joiner.out.items()]
    rest["rows"] += results + [("misfit", None, None, line, given + "\n" + expected) for line, given, expected in misfits]
    rest["interface"] = interface(definitions, world.names.get(module_id) or ({}, {}))
    for definition in reader.definitions if definitions else ():
        if definition[7].get("d") and definition[2] in rest["interface"]:   # the type of the report is that without the decorators
            rest["interface"][definition[2]] += repr(definition[7]["d"]).encode("utf-8", "surrogatepass")
    rest["interface"].update(bindings(reader))
    rest["units"], rest["last"] = units(text, reader.definitions), rest["names"]
    return posts, classes, rest


def join_quickly(path, number, reader, world, ask, old, text, before):
    """join_file() for one edited file without the full report. ask(): references of the quick one, waited for only when a changed
    line names something. old: what was kept of the file before the edit, or None; before: the data of its definitions."""
    now = units(text, reader.definitions)
    kept = Kept(old[2]["units"] if old else ((), ()), now, text)
    needed = any(place[2] not in kept.new and place[1] in ENGINE_KINDS for place in reader.places)
    joiner = QuickJoiner(path, number, reader, world, ask() if needed else {}, kept)
    if old:
        carry(old, reader, kept, number, joiner)
    results = keep_data(path, reader, kept, old[2]["rows"] if old else [], before)
    rest = links.read(path, reader, joiner, world)
    posts = [(name, bytes(blob)) for name, blob in joiner.out.items()]
    rest["rows"] += results
    # the next full reading compares with the last full one
    rest["units"], rest["interface"], rest["last"] = now, old[2]["interface"] if old else {}, old[2]["last"] if old else []
    if old:
        rest["rows"] += [(kind, source, target, kept.line(line), note) for kind, source, target, line, note in old[2]["rows"] if kind == "misfit" and kept.line(line)]
    return posts, rest


def pack_facts(reader, posts, rest):
    """Kept with the file: what it calls (posts by name), what an edit has to take back."""
    return zlib.compress(marshal.dumps((posts, reader.dynamic, rest)), 1)


def node_rows(path, number, reader):
    rows = []
    symbols = [identity(symbol_of(path, definition[2])) for definition in reader.definitions]
    for index, (kind, name, qualified, line, column, last, parent, data) in enumerate(reader.definitions):
        if index == 0:
            name = name or path.rsplit("/", 1)[-1][:-3]
        rows.append((symbols[index], number, name, qualified, kind, line, column, last, symbols[parent] if index else 0,
                     json.dumps(data, separators=(",", ":")) if data else None))
    return rows


# ---------- workers ----------

class Share:
    """The files of one worker. The steps follow each other, the parent has work between them."""

    def __init__(self, root, files):
        self.root, self.files, self.sources, self.readers, self.folder, self.reports, self.misfits = root, files, {}, {}, None, {}, {}

    def read(self):
        """{path: modules it imports}"""
        for _number, path in self.files:
            source = read_file(self.root, path)
            if source is not None:
                self.sources[path] = source
        return {path: imported_modules(source[3]) for path, source in self.sources.items() if path.endswith(".py")}

    def parse(self):
        for path, source in self.sources.items():
            self.readers[path] = read_facts(path, source[3])

    def names(self, folder, reports, misfits):
        """{module id: names of its classes and functions}"""
        self.folder, self.reports, self.misfits = folder, reports, misfits
        return {module_id: names_of_module(engine.read_part(folder, "definitions", name))
                for path, _source in self.sources.items() if self.readers.get(path) is not None for module_id, name in reports.get(path, ())}

    def join(self, modules, names):
        """({name: records}, rows of the tables file, node and cls, [(number, path, what links needs)])"""
        world, merged, rows, nodes, classes, rests = World(modules, names), {}, [], [], [], []
        for number, path in self.files:
            source, reader = self.sources.get(path), self.readers.pop(path, None)
            if source is None:
                continue
            if reader is None:
                rows.append((number, path) + source[:3] + (None,))
                continue
            posts, own, rest = join_file(path, number, reader, world, self.folder, self.reports.get(path, ()), source[3], self.misfits.get(path, ()))
            for name, blob in posts:
                merged.setdefault(name, []).append(blob)
            rows.append((number, path) + source[:3] + (pack_facts(reader, posts, rest),))
            nodes.extend(node_rows(path, number, reader))
            classes.extend((number,) + row for row in own)
            rests.append((number, path, rest))
        return {name: b"".join(blobs) for name, blobs in merged.items()}, rows, nodes, classes, rests


def send(stream, data):
    stream.write(struct.pack("<Q", len(data)))
    stream.write(data)
    stream.flush()


def receive(stream):
    head = stream.read(8)
    data = stream.read(struct.unpack("<Q", head)[0]) if len(head) == 8 else b"!the worker ended"
    if data[:1] == b"!":
        raise WorkerError(data[1:].decode("utf-8", "replace"))
    return marshal.loads(data)


def serve():
    """A worker process: the first message is its share, the others are the arguments of the steps."""
    gc.disable()
    sys.setrecursionlimit(6000)
    source, target = sys.stdin.buffer, sys.stdout.buffer
    try:
        share = Share(*receive(source))
        send(target, marshal.dumps(share.read()))
        share.parse()
        send(target, marshal.dumps(share.names(*receive(source))))
        send(target, marshal.dumps(share.join(*receive(source))))
    except Exception:   # the parent has to know the reason, a dead pipe tells nothing
        with contextlib.suppress(OSError):
            send(target, b"!" + traceback.format_exc().encode("utf-8", "replace"))


class Here:
    """One worker inside this process: for a small project the start of others costs more than the work."""

    def __init__(self, root, files):
        self.share = Share(root, files)
        self.imports = self.share.read
        self.parse = self.share.parse
        self.answer = None

    def ask(self, step, arguments, _data):
        self.answer = getattr(self.share, step)(*arguments)

    def result(self):
        return self.answer

    def stop(self):
        pass


class Away:
    """A worker process of its own. Started as a program and not with multiprocessing: the same way on every system, without a copy of
    the memory of this process, and the main module of the caller is not run again."""
    START = "import sys; sys.path.insert(0, {!r}); from raccode.graph.build import serve; serve()"

    def __init__(self, root, files):
        start = self.START.format(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
        self.process = subprocess.Popen([sys.executable, "-S", "-E", "-c", start], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL, **engine.NO_WINDOW)
        self.write(marshal.dumps((root, files)))

    def ask(self, _step, _arguments, data):
        self.write(data)

    def write(self, data):
        try:
            send(self.process.stdin, data)
        except OSError:
            pass   # it is dead: the next result() says so

    def imports(self):
        return receive(self.process.stdout)

    def parse(self):
        pass   # it goes on by itself

    def result(self):
        return receive(self.process.stdout)

    def stop(self):
        for stream in (self.process.stdin, self.process.stdout):
            with contextlib.suppress(OSError):
                stream.close()
        try:
            self.process.wait(5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()


def ask_all(team, step, *arguments):
    data = marshal.dumps(arguments)   # once: the same for all
    for worker in team:
        worker.ask(step, arguments, data)


class WorkerError(Exception):
    pass


class LazyNames(dict):
    """names_of_module of the modules of one report, each read when it is needed: an edit needs a few of a thousand."""

    def __init__(self, report):
        super().__init__()
        self.report, self.where = report, {number: name for modules in report.files.values() for number, name in modules}

    def get(self, number, default=None):
        if number not in self:
            name = self.where.get(number)
            self[number] = names_of_module(engine.read_part(self.report.folder, "definitions", name)) if name else None
        value = self[number]
        return default if value is None else value


def shares(files, sizes, count):
    """Files dealt out so that every worker has about the same number of bytes."""
    result = [[0, []] for _ in range(count)]
    for number, path in sorted(files, key=lambda item: -sizes.get(item[1], 0)):
        share = min(result, key=lambda item: item[0])
        share[0] += sizes.get(path, 0) + 2000
        share[1].append((number, path))
    return [share[1] for share in result if share[1]]


# ---------- the whole project ----------

def build(root, connection, note=None, workers=None):
    """Fill the empty tables of an open transaction. note(text): times of the steps. workers: how many processes, for measurements."""
    note = note or (lambda text: None)
    files, templates, folders = project_files(root)
    everything = files + templates
    numbers = {path: number for number, path in enumerate(everything, 1)}
    sizes = {}
    for path in everything:
        try:
            sizes[path] = os.path.getsize(os.path.join(root, path))
        except OSError:
            continue
    count = workers or max(1, min(WORKERS_LIMIT, len(files) // SMALL + 1))
    team, folder, report, problem = [], None, None, None
    try:
        for share in shares([(numbers[path], path) for path in everything], sizes, count):
            team.append((Here if count == 1 else Away)(root, share))
        imports = {}
        for worker in team:
            imports.update(worker.imports())
        starts = starts_of(files, imports)
        note("imports")
        packages, source = engine.installed_packages(root, sorted({start for start in starts if start}))
        version = engine.python_version(packages)
        engine.clean_left_over()
        try:
            process, folder = engine.run(root, files, starts, packages, version)
            for worker in team:
                worker.parse()
            report = engine.finish(process, folder, root, numbers)
        except (engine.EngineError, OSError, ValueError) as error:
            problem = "types are not known, names only: {}".format(error)
            if folder is None:
                for worker in team:
                    worker.parse()
        note("engine")
        mine = {path: report.files.get(path, ()) for path in files} if report else {}
        ask_all(team, "names", report.folder if report else None, mine, report.misfits if report else {})
        names = {}
        for worker in team:
            names.update(worker.result())
        modules = report.modules if report else names_without_engine(files, imports)
        ask_all(team, "join", modules, names)
        note("names")
        results = [worker.result() for worker in team]
        note("facts")
    finally:
        for worker in team:
            worker.stop()
        if folder:
            engine.clean(folder)
    save(connection, results, modules, note)
    read = {row[1] for result in results for row in result[1]}
    unreadable = [path for path in everything if path not in read and ("\ufffd" in path or os.path.exists(os.path.join(root, path)))]   # no access, a name that is not UTF-8
    meta = {"version": store.VERSION, "root": root, "starts": json.dumps(starts), "packages": json.dumps(packages), "packages_from": source,
            "python": version, "problem": problem, "engine": engine.mark(), "built": time.time(), "next": len(everything) + 1,
            "folders": json.dumps(folders), "broken": json.dumps(sorted([row[1] for result in results for row in result[1] if row[5] is None] + unreadable))}
    connection.executemany("INSERT INTO meta VALUES(?,?)", list(meta.items()))
    note("saved")


def names_without_engine(files, imports):
    names = ModuleMap(Sources(files, imports))
    return {number: (path, names.name_of(path)) for number, path in enumerate(files, 1)}


def pack_ids(symbols):
    ids = [identity(symbol) for symbol in symbols]
    return struct.pack("<{}q".format(len(ids)), *ids)


def save(connection, results, modules, note):
    store.create(connection)
    dotted = {path: name for path, name in modules.values() if path}
    posts, everything = {}, []
    for merged, rows, nodes, classes, rests in results:
        for name, blob in merged.items():
            posts.setdefault(name, []).append(blob)
        connection.executemany("INSERT INTO file VALUES(?,?,?,?,?,?,1,?)",
                               [row[:5] + (dotted.get(row[1]), row[5]) for row in rows])
        connection.executemany("INSERT INTO node VALUES(?,?,?,?,?,?,?,?,?,?)", nodes)
        everything.extend(rests)
    note("rows")
    save_classes(connection, [row for result in results for row in result[3]])
    note("classes")
    connection.executemany("INSERT INTO post VALUES(?,0,?)", [(name, b"".join(posts[name])) for name in sorted(posts)])
    note("posts")
    links.save(connection, everything)
    store.add_indexes(connection)


def save_classes(connection, rows):
    """rows: (file, symbol, unknown, bases, order). A class below a class with an unknown base has one too."""
    unknown = {row[1] for row in rows if row[2]}
    seen, records, below = set(), [], set()
    others = {row[1]: row[5] for row in rows if row[5]}
    orders = {row[1]: row[4] for row in reversed(rows)}   # of two classes with one name the first one counts
    orders = with_others(orders, others) if others else orders
    for number, symbol, own, bases, _order, _others in rows:
        if symbol in seen:
            continue
        seen.add(symbol)
        order = orders[symbol]
        number_of_class = identity(symbol)
        records.append((number_of_class, number, symbol, int(own or any(base in unknown for base in order)), pack_ids(bases), pack_ids([symbol] + order)))
        below.update((identity(base), number_of_class) for base in [symbol] + order)
    connection.executemany("INSERT OR REPLACE INTO cls VALUES(?,?,?,?,?,?)", records)
    connection.executemany("INSERT OR REPLACE INTO sub VALUES(?,?)", sorted(below))
