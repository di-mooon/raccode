"""The graph on disk: one SQLite file in the git folder of the working tree.

Tables: file, node (definitions), cls and sub (classes: order of base classes, who is below whom), post (records of all places by name),
link (relations that are no names in the code: route to view, signal to receiver, import), look (paths of database queries by part), meta.
post keeps one blob per name and segment. Segment 0 is the first build, each edited file adds a segment of its own and gets a new number,
records with the old number are dead. So an edit writes the names of one file and nothing else."""
import contextlib
import os
import sqlite3

VERSION = 7
SCHEMA = """
CREATE TABLE meta(key TEXT PRIMARY KEY, value) WITHOUT ROWID;
CREATE TABLE file(id INTEGER PRIMARY KEY, path TEXT, size INTEGER, time INTEGER, digest TEXT, module TEXT, live INTEGER, facts BLOB);
CREATE TABLE node(id INTEGER, file INTEGER, name TEXT, qual TEXT, kind TEXT, line INTEGER, col INTEGER, last INTEGER, parent INTEGER, data TEXT);
CREATE TABLE cls(id INTEGER PRIMARY KEY, file INTEGER, symbol TEXT, unknown INTEGER, bases BLOB, mro BLOB);
CREATE TABLE sub(base INTEGER, cls INTEGER, PRIMARY KEY(base, cls)) WITHOUT ROWID;
CREATE TABLE post(name TEXT, seg INTEGER, data BLOB, PRIMARY KEY(name, seg)) WITHOUT ROWID;
CREATE TABLE link(kind TEXT, src INTEGER, dst INTEGER, file INTEGER, line INTEGER, state INTEGER, note TEXT);
CREATE TABLE look(part TEXT, file INTEGER, line INTEGER, scope INTEGER, model INTEGER, text TEXT);
"""
INDEXES = """
CREATE INDEX file_path ON file(path);
CREATE INDEX node_id ON node(id);
CREATE INDEX node_name ON node(name);
CREATE INDEX node_file ON node(file);
CREATE INDEX link_src ON link(src, kind);
CREATE INDEX link_dst ON link(dst, kind);
CREATE INDEX link_file ON link(file);
CREATE INDEX look_part ON look(part);
CREATE INDEX look_file ON look(file);
"""
TABLES = ("meta", "file", "node", "cls", "sub", "post", "link", "look")


def git_folder(root):
    """The git folder of this working tree, read without starting git: a query has no time for a process."""
    path = os.path.join(root, ".git")
    if os.path.isdir(path):
        return path
    try:
        with open(path, encoding="utf-8") as handle:
            line = handle.read().strip()
    except OSError:
        return None
    return os.path.normpath(os.path.join(root, line[7:].strip())) if line.startswith("gitdir:") else None


def repository(folder):
    """The nearest folder upwards with a .git."""
    folder = os.path.abspath(folder)
    while not os.path.exists(os.path.join(folder, ".git")):
        parent = os.path.dirname(folder)
        if parent == folder:
            return None
        folder = parent
    return folder


def place_of(root):
    folder = git_folder(root)
    return os.path.join(folder, "review-graph.db") if folder else None


CANNOT_WRITE = "the graph cannot be written: {}"


def connect(path, wait=0.0):
    """The write-ahead log lets questions read the old state while another process writes: nobody replaces or renames the file, which
    Windows forbids while somebody has it open. The log needs no flush at the end of a transaction: after a power cut the last edit may
    be missing, then the sizes and times of the files say so."""
    connection = sqlite3.connect(path, timeout=wait, isolation_level=None)
    connection.execute("PRAGMA mmap_size=268435456")
    return connection


def use_log(connection):
    """Once for the file, it is remembered in it. A drive that cannot do it (a network drive) keeps the ordinary journal."""
    with contextlib.suppress(sqlite3.OperationalError):
        connection.execute("PRAGMA journal_mode=WAL")


def is_ready(connection):
    try:
        row = connection.execute("SELECT value FROM meta WHERE key='version'").fetchone()
    except sqlite3.OperationalError as error:
        if "locked" in str(error):
            raise
        return False
    return row is not None and row[0] == VERSION


def begin(connection):
    """Take the right to write; the text says why it was not given, None when it was. The lock is that of SQLite (fcntl, LockFileEx on
    Windows): the system takes it away when the process ends, however it ends."""
    connection.execute("PRAGMA synchronous=NORMAL")
    connection.execute("PRAGMA cache_spill=OFF")   # no reader has to wait before the end of the transaction
    try:
        connection.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError as error:
        return "another process writes the graph" if "locked" in str(error) else CANNOT_WRITE.format(error)
    return None


def remove(path):
    """The file with its log. False: a program holds it open, on Windows it stays then."""
    try:
        for name in (path + "-wal", path + "-shm", path):
            if os.path.exists(name):
                os.remove(name)
    except OSError:
        return False
    return True


def create(connection):
    """Empty tables inside the running transaction; what was there before goes away with it."""
    for table in TABLES:
        connection.execute("DROP TABLE IF EXISTS " + table)
    for statement in SCHEMA.split(";"):
        if statement.strip():
            connection.execute(statement)


def add_indexes(connection):
    for statement in INDEXES.split(";"):
        if statement.strip():
            connection.execute(statement)
