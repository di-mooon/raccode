"""`raccode tests`: a log, databases with foreign names, the system log and the temporary folder in a run with a fault."""
import os
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

import load_modules   # noqa: F401 the sources of this clone
from rc_test_projects import BASE, has_modules, project, require_pytest, run_tests_command

from raccode.test_runs import inside
from raccode.test_runs import trials

setUpModule = require_pytest


class OutsideTest(unittest.TestCase):
    def test_a_log_the_tests_add_to_is_not_emptied(self):
        for name, opened in {"open": "open('app.log', 'a')", "log": "logging.FileHandler('app.log').stream", "path": "pathlib.Path('app.log').open('a')",
                             "io": "io.open('app.log', mode='a')", "at": "open('app.log', 'at')", "a+": "open('app.log', 'a+')", "os.open": "os.fdopen(os.open('app.log', os.O_APPEND | os.O_WRONLY | os.O_CREAT), 'a')"}.items():
            code_text = ("import io\nimport logging\nimport os\nimport pathlib\n\nSTREAM = {}\n\n\ndef note(text, clear):\n    if clear:\n        STREAM.seek(0)\n"
                         "        STREAM.truncate()\n    STREAM.write(text)\n    STREAM.flush()\n    return len(text)\n").format(opened)
            with self.subTest(name), project({**BASE, "app.log": "before\n"}, {
                    "shop/note.py": code_text, "tests/test_note.py": "from shop.note import note\n\n\ndef test_note():\n    note('abc', False)\n"}) as folder:
                _code, answer = run_tests_command()
                self.assertEqual(Path(folder, "app.log").read_text(encoding="utf-8"), "before\nabc")   # once: the ordinary run
                self.assertEqual((answer["faults"], answer["faults_caught"]), (2, 0), answer["not_measured"])

    def test_the_temporary_folder_may_lie_in_the_home_folder(self):
        code_text = "import os\nimport tempfile\n\n\ndef size(text):\n    with tempfile.TemporaryDirectory() as folder:\n        with open(os.path.join(folder, 'a'), 'w') as file:\n            return file.write(text)\n"
        with tempfile.TemporaryDirectory() as home, project(BASE, {
                "shop/size.py": code_text, "tests/test_size.py": "from shop.size import size\n\n\ndef test_size():\n    assert size('abc') == 3\n"}):
            Path(home, "tmp").mkdir()
            with mock.patch.dict(os.environ, HOME=home, USERPROFILE=home, TMPDIR=os.path.join(home, "tmp")):
                _code, answer = run_tests_command()
        self.assertEqual((answer["faults"], answer["faults_caught"], answer["not_measured"]), (1, 1, []))

    @unittest.skipIf(os.name == "nt", "only Unix has syslog")
    def test_the_log_of_the_system_and_another_interpreter(self):
        for body in ("syslog.syslog('x')", "os.setpriority(os.PRIO_PROCESS, os.getppid(), 19)", "tkinter.Tcl()"):
            code_text = "import os\nimport syslog\n\n\ndef act(is_on):\n    if is_on:\n        {}{}\n    return 5\n".format("import tkinter\n        " if "tk" in body else "", body)
            if "tkinter" in body and not has_modules("_tkinter"):
                with self.subTest(body):
                    self.skipTest("no tkinter")
                continue
            with self.subTest(body), project(BASE, {"shop/act.py": code_text, "tests/test_act.py": "from shop.act import act\n\n\ndef test_off():\n    assert act(False) == 5\n"}):
                _code, answer = run_tests_command()
                self.assertIn("stopped before it did harm", " ".join(gap["why"] for gap in answer["not_measured"]))


class ServersTest(unittest.TestCase):
    def test_no_fault_beside_other_databases(self):
        def row(vendor="postgresql", **found):
            return dict({"at": "db:5432"}, server=[vendor, "10.0.0.2", "5432", "1767225600", "7"], **found)
        self.assertEqual(trials.why_no_fault([]), "")
        self.assertEqual(trials.why_no_fault([row(others=[]), row("mysql", others=[])]), "")
        why = trials.why_no_fault([row(others=[]), row(others=["a", "b", "c", "d", "e", "f", "g"]), row(others=["a", "b", "c", "d", "e", "f", "g"])])
        self.assertTrue(why.startswith("the database server of the tests (postgresql, db:5432) holds a, b, c, d, e and 2 more, and a fault"), why)
        self.assertIn("--tmpfs /var/lib/postgresql/data postgres:16-alpine), point DATABASES", why)
        self.assertIn("does not tell its databases (OSError)", trials.why_no_fault([row(why="OSError")]))


class Refused(Exception):
    pass


class DriversTest(unittest.TestCase):
    """A C library connects without events: its connect and query functions are asked. There are no real drivers here, modules with the same names take their place."""

    def setUp(self):
        self.opened, self.ran = opened, ran = [], []

        class Cursor:
            def __init__(self, connection=None, name=None):
                pass

            def execute(self, sql, values=None):
                ran.append(sql)
            executemany = copy_expert = callproc = execute

        class LargeObject:
            def __init__(self, *arguments):
                pass

            def export(self, path):
                ran.append(path)

        class Connection:
            cursor_factory = None

            def __init__(self, dsn="", *arguments, **options):
                opened.append((dsn, options))

            @classmethod
            def connect(cls, conninfo="", **options):
                return cls(conninfo, **options)

            def cursor(self, name=None, cursor_factory=None):
                return (cursor_factory or Cursor)(self, name)

            def lobject(self, oid, mode, new_oid, new_file, kind):
                return kind(self, oid)

            def query(self, sql):
                ran.append(sql)

            def select_db(self, name):
                ran.append(name)
            kill = select_db

        def low(dsn="", connection_factory=None, **options):
            return (connection_factory or Connection)(dsn, **options)

        def module(name, **content):
            made = types.ModuleType(name)
            vars(made).update(content)
            return made

        def names_of(text="", **options):
            return dict((part.split("=", 1) for part in text.split()), **options)
        content = {"connection": Connection, "cursor": Cursor}
        self.psycopg2 = module("psycopg2", _connect=low, _psycopg=module("psycopg2._psycopg", _connect=low, lobject=LargeObject, **content), __path__=[])
        self.psycopg2.extensions = module("psycopg2.extensions", parse_dsn=names_of, **content)
        kinds = {name: type(name, (Cursor,), {"execute": Cursor.execute}) for name in ("Cursor", "AsyncCursor", "ServerCursor")}
        connections = {name: type(name, (Connection,), {"connect": Connection.__dict__["connect"]}) for name in ("Connection", "AsyncConnection")}
        lowest = type("PGconn", (), {"connect": classmethod(lambda cls, info: opened.append(info)), "connect_start": classmethod(lambda cls, info: opened.append(info))})
        self.psycopg = module("psycopg", conninfo=module("psycopg.conninfo", conninfo_to_dict=names_of), pq=module("psycopg.pq", PGconn=lowest), __path__=[], **kinds, **connections)
        mysql = type("Connection", (Connection,), {"__init__": lambda self, *arguments, **options: opened.append((arguments, options)), "query": Connection.query})
        self.mysql = module("MySQLdb", connections=module("MySQLdb.connections", Connection=mysql), _mysql=module("MySQLdb._mysql", connect=mysql), __path__=[])
        modules = {"psycopg2": self.psycopg2, "psycopg2._psycopg": self.psycopg2._psycopg, "psycopg2.extensions": self.psycopg2.extensions, "psycopg": self.psycopg,
                   "psycopg.conninfo": self.psycopg.conninfo, "psycopg.pq": self.psycopg.pq, "MySQLdb": self.mysql, "MySQLdb.connections": self.mysql.connections}
        patched = mock.patch.dict(sys.modules, modules)
        patched.start()
        self.addCleanup(patched.stop)
        self.watch = types.SimpleNamespace(own_database="rc12_0", database_key="", database_files="", is_guard=True, servers="every", may_load=set(), tell=mock.Mock(), refuse=mock.Mock(side_effect=Refused), change=mock.Mock(side_effect=Refused))
        self.guard = inside.Drivers(self.watch, ["psycopg2", "psycopg_binary", "MySQLdb"]).guard

    def ways(self, name):
        return [lambda: self.psycopg2._connect("host=db dbname=" + name), lambda: self.psycopg2._psycopg._connect("dbname=" + name), lambda: self.psycopg.connect(dbname=name),
                lambda: self.psycopg.Connection.connect("dbname=" + name), lambda: self.psycopg.AsyncConnection.connect(dbname=name),
                lambda: self.psycopg2.extensions.connection("dbname=" + name), lambda: type("Own", (self.psycopg2.extensions.connection,), {})("dbname=" + name),
                lambda: self.mysql.connections.Connection(host="db", database=name), lambda: self.mysql._mysql.connect(db=name)]

    def test_only_a_database_of_this_run(self):
        self.assertEqual(self.watch.may_load, {"psycopg2", "psycopg_binary", "MySQLdb"})
        for number, way in enumerate(self.ways("orders")):
            with self.subTest(number):
                self.assertRaises(Refused, way)
        self.assertEqual(self.opened, [])
        for way in self.ways("test_orders_rc12_0"):
            way()
        self.assertEqual(len(self.opened), 9)

    def test_the_maintenance_database_only_in_the_step_of_django(self):
        self.guard._making.count = 1
        self.ways("postgres")[0]()
        self.assertEqual(len(self.opened), 1)
        self.assertRaises(Refused, self.ways("orders")[0])
        self.guard._making.count = 0
        self.assertRaises(Refused, self.ways("postgres")[0])

    def test_sql_at_every_cursor(self):
        name = "dbname=test_orders_rc12_0"
        connection, own = self.psycopg2._connect(name), type("Own", (self.psycopg2.extensions.cursor.__mro__[1],), {})
        mysql = self.mysql.connections.Connection(db="test_orders_rc12_0")
        ways = [connection.cursor().execute, connection.cursor("name").copy_expert, connection.cursor(cursor_factory=own).execute, self.psycopg.Cursor().execute,
                self.psycopg.AsyncCursor().execute, mysql.query]
        for number, way in enumerate(ways):
            with self.subTest(number):
                self.assertRaises(Refused, way, "DROP DATABASE orders")
                self.assertRaises(Refused, way, b"create role x")
                way("SELECT 'drop database orders'")
        self.assertEqual(self.ran, ["SELECT 'drop database orders'"] * len(ways))

    def test_the_lowest_calls_of_psycopg(self):
        for name in ("connect", "connect_start"):
            self.assertRaises(Refused, getattr(self.psycopg.pq.PGconn, name), b"dbname=orders")
        self.psycopg.pq.PGconn.connect(b"dbname=test_orders_rc12_0")
        self.assertEqual(self.opened, [b"dbname=test_orders_rc12_0"])
        connection = self.psycopg.connect(dbname="test_orders_rc12_0")
        connection.pgconn = types.SimpleNamespace(exec_=self.ran.append, status=0)
        self.assertEqual(connection.pgconn.status, 0)
        self.assertRaises(Refused, lambda: connection.pgconn.exec_(b"DROP DATABASE orders"))
        self.assertEqual(self.ran, [])

    def test_sql_the_server_puts_together_only_as_in_a_run_without_a_fault(self):
        cursor, text = self.psycopg.Cursor(), "DO $$ BEGIN EXECUTE 'AL' || 'TER TABLE a ADD b int'; END $$"
        told = []
        watch = types.SimpleNamespace(known_sql=None, tell=lambda kind, value: told.append((kind, value)), refuse=mock.Mock(side_effect=Refused))
        self.watch.see_unclear = lambda *arguments: inside.Watch.see_unclear(watch, *arguments)
        cursor.execute(text)
        self.guard._harmless.clear()   # the next run is another process
        self.assertEqual([kind for kind, _sign in told], ["unclear_sql"])
        watch.known_sql = [told[0][1]]
        cursor.execute(text)
        self.assertRaises(Refused, cursor.execute, text.replace("ADD", "DROP"))
        self.assertEqual(self.ran, [text, text])

    def test_other_ways_out_of_the_database(self):
        connection = self.psycopg2._connect("dbname=test_orders_rc12_0")
        mysql = self.mysql.connections.Connection(db="test_orders_rc12_0")
        for way in (lambda: connection.cursor().callproc("pg_reload_conf"), lambda: connection.lobject(5).export("/a"), lambda: mysql.select_db("orders"), lambda: mysql.kill(5)):
            self.assertRaises(Refused, way)
        self.assertEqual(self.ran, [])
        connection.cursor().callproc("clear_orders")
        mysql.select_db("test_orders_rc12_0")
        self.assertEqual(self.ran, ["clear_orders", "test_orders_rc12_0"])

    def test_the_person_hears_what_was_never_tried(self):
        said = lambda: [call[0][1].partition(":")[0] for call in self.watch.tell.call_args_list if call[0][0] == "said"]   # noqa: E731
        self.psycopg2._connect("dbname=test_orders_rc12_0")
        self.assertEqual(said(), [])
        self.mysql.connections.Connection(db="test_orders_rc12_0")
        self.assertEqual(said(), ["the tests use mysqlclient"])

    def test_a_connection_of_the_driver_is_still_one(self):
        kind = self.psycopg2.extensions.connection
        self.assertIsInstance(kind.__mro__[1]("dbname=x"), kind)
        self.assertNotIsInstance(5, kind)

    def test_an_unknown_version_stays_forbidden(self):
        """It is loaded already, and Python does not report it a second time: nobody may import it."""
        self.watch.may_load.clear()
        del self.psycopg2._connect, self.psycopg.AsyncConnection
        self.watch.tell.reset_mock()
        loaded = {name: sys.modules.pop(name) for name in ("psycopg2", "psycopg2._psycopg", "psycopg2.extensions", "psycopg")}

        def load(name):
            sys.modules.update({key: value for key, value in loaded.items() if key.partition(".")[0] == name})
            return loaded[name]
        with mock.patch("importlib.import_module", load):
            inside.Drivers(self.watch, ["psycopg2", "psycopg_binary"])
        self.assertEqual((self.watch.may_load, [sys.modules[name] for name in ("psycopg2", "psycopg2._psycopg", "psycopg", "psycopg_binary")]), (set(), [None] * 4))
        self.assertIn("the library psycopg2", self.watch.tell.call_args_list[0][0][1])


class CompiledLibrariesTest(unittest.TestCase):
    """A library that only computes is let through: otherwise a project with it could not be checked at all."""

    def test_what_may_be_loaded(self):
        watch = mock.Mock(may_load=set(inside.HARMLESS), is_guard=True, is_limited=False)
        watch.use_library = lambda package: inside.Watch.use_library(watch, package)
        for path in ("pywatchman/bser", "hiredis/hiredis", "650f__mypyc", "psycopg2/_psycopg", "lxml/etree", "pycurl", "grpc/_cython/cygrpc"):
            inside.Watch.load(watch, path.replace("/", "."), "/venv/site-packages/" + path + ".cpython-312-x86_64-linux-gnu.so")
        self.assertEqual([call[0][1] for call in watch.tell.call_args_list], ["psycopg2", "lxml", "pycurl", "grpc"])

    # What the .so files of the Linux wheels take from the system (nm -D --undefined-only). Let through are those without opening and deleting files,
    # network, programs and the loading of other libraries:
    #   ukkonen 1.1.0 (_ukkonen)      only memory
    #   msgspec 0.23.0 (_core)        only memory and rounding
    #   brotlicffi 1.2.1.0            only memory; its _cffi_backend opens any library, see the next test
    #   backports.zstd 1.9.0 (_zstd)  memory, threads, fprintf and fwrite to stderr; Python opens the files (io.open)
    #   hypothesis 6.179.0 (_native)  Rust: the standard library of Rust takes open64, read and syscall to print the place of an error; 11 functions
    #                                 are given out (floats, cathetus), and all take only numbers: no path comes from the caller there
    # Not let through: cbor2 6.3.0 and jellyfish 1.3.0 (Rust) take open64, write, readlink, syscall and accept a text or a file from the caller.
    def test_libraries_whose_symbols_were_read(self):
        watch = mock.Mock(may_load=set(inside.HARMLESS), is_guard=True, is_limited=False)
        watch.use_library = lambda package: inside.Watch.use_library(watch, package)
        for path in ("_ukkonen", "msgspec/_core", "hypothesis/_native", "brotlicffi/_brotlicffi", "backports/zstd/_zstd", "backports/other/_c", "cbor2/_cbor2", "jellyfish/_rustyfish"):
            inside.Watch.load(watch, path.replace("/", "."), "/venv/site-packages/" + path + ".cpython-313-x86_64-linux-gnu.so")
        self.assertEqual([call[0][1] for call in watch.tell.call_args_list], ["backports.other", "cbor2", "jellyfish"])
        watch.tell.reset_mock()
        for path in ("/home/u/backports/.venv/lib/site-packages/backports/zstd/_zstd.so", "/home/u/backports/zstd/.venv/lib/site-packages/backports/other/_c.so"):
            inside.Watch.load(watch, "backports._c", path)
        self.assertEqual([call[0][1] for call in watch.tell.call_args_list], ["backports.other"])

    # Which of them load libraries themselves or let Python code do it (dlopen, dlsym in nm -D --undefined-only of the Linux wheels):
    #   _cffi_backend          opens any by a name from the caller: let through only for foreign compiled libraries, the test below
    #   PIL                    _imagingft: only libfribidi, the name is written in the code; _imagingtk: a file of tkinter, and tkinter itself is forbidden earlier
    #   cryptography           dlopen inside OpenSSL: modules from its settings file; Python cannot pass a name
    #   psutil                 dlopen, dlsym: functions of the system itself
    #   bcrypt, pydantic_core, watchfiles   dlsym: the standard library of Rust looks for functions of the system
    #   numpy.ctypeslib, _ctypes            go through ctypes, which has the event ctypes.dlopen
    def test_the_backend_of_cffi_is_for_libraries_only(self):
        """cryptography and brotlicffi bring _cffi_backend. To take it from Python code (a file made by cffi does so too) is to open any library."""
        def told(source, name="/p/app/_native.py"):
            watch = mock.Mock(may_load=set(inside.HARMLESS), is_guard=True, is_limited=False, target=None, driver_files=set())
            watch.use_library = lambda package: watch.used.append(package)
            watch.used = []
            inside.Watch.look_at(watch, "exec", (compile(source, name, "exec"),))
            return watch.used
        self.assertEqual(told("import _cffi_backend\nffi = _cffi_backend.FFI('_native')\n"), ["cffi"])
        self.assertEqual(told("def f():\n    from _cffi_backend import load_library\n    load_library('libc.so.6', 0)\n"), ["cffi"])
        self.assertEqual(told("from brotlicffi._brotlicffi import ffi as _ffi\nclass A:\n    c = _ffi.dlopen(None)\n"), ["cffi"])
        self.assertEqual(told("def f(ffi):\n    return ffi.dlopen('libc.so.6')\n"), ["cffi"])
        self.assertEqual(told("import _cffi_backend\nffi = _cffi_backend.FFI()\n", "/v/site-packages/Crypto/Util/_raw_api.py"), [])
        self.assertEqual(told("from _ctypes import dlopen\n", os.__file__), [])
        self.assertEqual(told("x = 1\n", "/v/site-packages/cffi/api.py"), ["cffi"])
        self.assertEqual(told("from ._brotlicffi import ffi, lib\nNAMES = '_cffi_backend'\n"), [])


# what leads out of one database and what stays inside it: PostgreSQL, then MySQL
LEAVES = [
    "DROP DATABASE shop", " create  role x", "DROP /* old */ DATABASE shop", "SELECT 1; -- a\nALTER SYSTEM SET a = 1", "GRANT admin TO x",
    "CREATE USER a", "/* a */ DROP USER a", "ALTER DATABASE x SET a=1", "COPY t TO PROGRAM 'x'", "COPY t TO '/tmp/x'", "COPY (SELECT 1) TO %s",
    "COPY (SELECT 1) TO $$/x$$", "COPY t FROM PROGRAM 'x'", "DO $$ BEGIN EXECUTE 'DROP DATABASE shop'; END $$", "DO $$ BEGIN CREATE ROLE x; END $$",
    "SELECT pg_terminate_backend(5)", "SELECT lo_export(1, '/x')", "REVOKE CONNECT ON DATABASE a FROM PUBLIC",
    "UPDATE pg_database SET datallowconn=false", "UPDATE \"pg_catalog\".\"pg_authid\" SET a=1", "COMMENT ON DATABASE a IS 'x'",
    "SELECT pg_create_physical_replication_slot('a')", "select pg_reload_conf()", "CREATE TABLESPACE a LOCATION '/x'", "DROP OWNED BY a",
    "REASSIGN OWNED BY a TO b", "CREATE SERVER x", "CREATE SUBSCRIPTION x", "REINDEX DATABASE a", "CHECKPOINT",
    "CREATE FUNCTION f() RETURNS void AS $$ CREATE ROLE x $$ LANGUAGE sql", "SELECT U&\"pg_terminate\\005fbackend\"(5)",
    "DO U&'BEGIN EXECUTE 1; END'", "DO E'BEGIN \\104ROP ROLE x; END'", "CREATE FUNCTION f(cstring) RETURNS int AS 'libc.so.6', 'system' LANGUAGE c",
    "CREATE FUNCTION f() RETURNS void AS $$ x $$ LANGUAGE 'plpython3u'", "DO LANGUAGE plperlu $$ x $$",
    "SELECT query_to_xml('SELECT pg_terminate_backend(5)', true, true, '')", "DO $$ BEGIN PERFORM U&\"pg_\\0074\"(5); END $$"]
STAYS = [
    "SELECT 1", "(SELECT 1) UNION (SELECT 2)", "DROP TABLE database_role", "ALTER TABLE z DROP ROLE", "INSERT INTO t VALUES ('a drop database b')",
    "INSERT INTO mail (subject) VALUES ('Reset password')", "INSERT INTO film (name) VALUES ('Kill Bill')",
    "INSERT INTO p (name) VALUES ('Create user')", "SELECT 1 FROM t WHERE name = 'Purge old'", "UPDATE t SET a=1 WHERE t.id=2",
    "UPDATE t SET note='x; use it'", "INSERT INTO t VALUES ('it''s; drop role x')", "SAVEPOINT s1_x2", "RELEASE SAVEPOINT s",
    "ROLLBACK TO SAVEPOINT s", "CREATE UNIQUE INDEX a ON t (b)", "TRUNCATE t", "SET foreign_key_checks = 0",
    "WITH a AS (SELECT 1 AS b) SELECT a.b FROM a", "INSERT INTO t (a) VALUES (%s)",
    "SELECT t.a, u.b FROM t INNER JOIN u ON (t.id = u.id) WHERE t.password = %s", "", "CREATE SCHEMA a", "DELETE FROM \"shop\".\"t\"",
    "COPY t TO STDOUT", "COPY t (a) FROM STDIN WITH CSV", "CREATE EXTENSION IF NOT EXISTS dblink", "CREATE POLICY a ON t TO x",
    "GRANT SELECT ON t TO x", "SET CONSTRAINTS ALL DEFERRED", "SELECT set_config('TimeZone', 'UTC', false)", "SET SESSION TIME ZONE 'UTC'",
    "CREATE INDEX CONCURRENTLY a ON t (b)", "CREATE MATERIALIZED VIEW a AS SELECT 1",
    "CREATE OR REPLACE FUNCTION f() RETURNS trigger AS $$ BEGIN NEW.a := 1; RETURN NEW; END; $$ LANGUAGE plpgsql",
    "ALTER TABLE t ALTER COLUMN a SET DEFAULT 1", "SELECT pg_get_serial_sequence('t', 'id')", "SELECT pg_advisory_lock(1)",
    "SELECT pg_catalog.pg_table_is_visible(c.oid) FROM pg_catalog.pg_class c", "SELECT setval(pg_get_serial_sequence('\"t\"','id'), 1)",
    "DO $$ BEGIN CREATE TYPE a AS ENUM ('x'); EXCEPTION WHEN duplicate_object THEN null; END $$",
    "DECLARE c NO SCROLL CURSOR WITH HOLD FOR SELECT 1", "SHOW timezone", "RESET ALL",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA a GRANT SELECT ON TABLES TO x", "TRUNCATE \"a\", \"b\"", "SELECT 'a' || E'\\'; DROP ROLE x'",
    "INSERT INTO u (role) VALUES (1) ON CONFLICT DO NOTHING", "NOTIFY a", "CREATE FUNCTION f() RETURNS void AS 'SELECT 1' LANGUAGE 'sql'",
    "INSERT INTO t VALUES ('U&', E'\\x41')"]
TOGETHER = ["DO $$ BEGIN EXECUTE x; END $$", "DO $$ BEGIN EXECUTE 'DROP RO' || 'LE x'; END $$", "DO $$ BEGIN EXECUTE format('%s %s', a, b); END $$",
            "CREATE FUNCTION f() RETURNS void AS ' BEGIN EXECUTE ''AL'' || a; END ' LANGUAGE plpgsql", "DO $$ BEGIN EXECUTE $q$DO $q$ || a; END $$",
            "SELECT query_to_xml('SELECT pg_' || 'x()', true, true, '')", "SELECT * FROM crosstab(a) AS t(b int)",
            "DO $$ BEGIN PERFORM ts_stat(x); END $$"]
PLAIN = ["DO $$ BEGIN EXECUTE format('CREATE TABLE %I (a int)', x); END $$", "DO $$ BEGIN EXECUTE 'ALTER TABLE ' || t || ' ADD a int'; END $$",
         "CREATE FUNCTION f() RETURNS trigger AS $$ BEGIN EXECUTE ('INSERT INTO ' || TG_ARGV[0]); RETURN NEW; END $$ LANGUAGE plpgsql",
         "CREATE TRIGGER a BEFORE INSERT ON t FOR EACH ROW EXECUTE FUNCTION f()", "DO $$ BEGIN EXECUTE $q$DROP INDEX $q$ || a; END $$", "SELECT 'EXECUTE x'",
         "SELECT * FROM ts_stat('SELECT a FROM t') WHERE a = %s", "SELECT * FROM crosstab('SELECT 1', $$SELECT 2$$) AS t(b int)"]
LEAVES_MYSQL = [
    "DROP DATABASE shop", " create  role x", "DROP /* old */ DATABASE shop", "SELECT 1; -- a\nALTER SYSTEM SET a = 1", "GRANT admin TO x",
    "CREATE USER a", "/* a */ DROP USER a", "ALTER DATABASE x SET a=1", "GRANT ALL PRIVILEGES ON shop.* TO 'app'@'%'",
    "GRANT ALL ON *.* TO 'app'@'%'", "SET @@GLOBAL.max_connections = 5", "SET SESSION a=1, GLOBAL b=2", "SET PASSWORD FOR 'app' = 'x'",
    "RENAME USER a TO b", "DELETE FROM `shop-prod`.`orders`", "DROP TABLE t1, shop.t2", "RENAME TABLE t TO shop.t",
    "UPDATE t JOIN shop.orders o ON 1 SET o.a = 1", "DELETE o FROM t JOIN shop.orders o", "DROP VIEW shop.v", "CREATE INDEX i ON shop.t (a)",
    "INSERT LOW_PRIORITY IGNORE INTO shop.t VALUES (1)", "LOAD DATA INFILE 'x' INTO TABLE shop.t", "STOP REPLICA", "CHANGE MASTER TO x",
    "INSTALL PLUGIN x SONAME 'y'", "UPDATE mysql.user SET a=1", "DELETE QUICK FROM shop.t", "WITH a AS (SELECT 1) DELETE FROM shop.t",
    "OPTIMIZE TABLE shop.t", "CALL shop.clear()", "DELETE FROM shop . t", "DROP TABLE IF EXISTS `shop`.`a`", "/*!50000 DROP DATABASE shop */",
    "USE shop", "KILL 5", "DROP SCHEMA shop", "DROP # x\n SCHEMA shop", "SELECT 1 INTO OUTFILE '/x'", "PREPARE a FROM 'DROP DATABASE x'",
    "PREPARE a FROM @x", "RESET MASTER", "DELETE FROM shop.shop"]
STAYS_MYSQL = [
    "SELECT 1", "(SELECT 1) UNION (SELECT 2)", "DROP TABLE database_role", "ALTER TABLE z DROP ROLE", "INSERT INTO t VALUES ('a drop database b')",
    "INSERT INTO mail (subject) VALUES ('Reset password')", "INSERT INTO film (name) VALUES ('Kill Bill')",
    "INSERT INTO p (name) VALUES ('Create user')", "SELECT 1 FROM t WHERE name = 'Purge old'", "UPDATE t SET a=1 WHERE t.id=2",
    "UPDATE t SET note='x; use it'", "INSERT INTO t VALUES ('it''s; drop role x')", "SAVEPOINT s1_x2", "RELEASE SAVEPOINT s",
    "ROLLBACK TO SAVEPOINT s", "CREATE UNIQUE INDEX a ON t (b)", "TRUNCATE t", "SET foreign_key_checks = 0",
    "WITH a AS (SELECT 1 AS b) SELECT a.b FROM a", "INSERT INTO t (a) VALUES (%s)",
    "SELECT t.a, u.b FROM t INNER JOIN u ON (t.id = u.id) WHERE t.password = %s", "", "SELECT `shop`.`id` FROM `shop`",
    "UPDATE `t` SET a = EXTRACT(YEAR FROM `t`.`day`)", "DELETE FROM test_shop.t", "INSERT INTO t VALUES (1) ON DUPLICATE KEY UPDATE `t`.`a` = 1",
    "SELECT T2.`a` FROM `t` T2", "SELECT engine FROM information_schema.engines", "INSERT INTO t VALUES ('see #1', \"a.b\", 1.5)",
    "SHOW FULL TABLES", "SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED", "SET NAMES utf8mb4", "ALTER TABLE `t` MODIFY `a` longtext NULL",
    "START TRANSACTION", "SELECT @@sql_mode, @@lower_case_table_names", "SHOW INDEX FROM `t`", "INSERT INTO t VALUES ('it\\'s; DROP ROLE x')",
    "SELECT VERSION(), CONVERT_TZ('2001-01-01 01:00:00', 'UTC', 'UTC') IS NOT NULL", "DESCRIBE t"]


class DatabasesTest(unittest.TestCase):
    def test_only_the_thread_that_makes_the_databases_may_use_the_server(self):
        databases, seen = inside.RealDatabases(None, None), []
        databases.is_making = True
        other = threading.Thread(target=lambda: seen.append(databases.is_making))
        other.start()
        other.join()
        self.assertEqual((databases.is_making, seen), (True, [False]))
        databases.is_making = False
        self.assertFalse(databases.is_making)

    def test_a_database_of_a_run_beside_this_one_is_no_data(self):
        """It is just created, it has no mark yet."""
        guard, told = inside.load_beside("databases"), []
        guard.use(types.SimpleNamespace(own_database="rcabc_1", database_key="", database_files="", is_guard=True, servers=None,
                                        results=types.SimpleNamespace(tell=lambda **row: told.append(row))))
        guard._note(server=["postgresql"], others=["crm", "crm_rcabc_0", "crm_rcabd_0"])
        self.assertEqual(told, [{"server": ["postgresql"], "others": ["crm", "crm_rcabd_0"]}])

    def test_every_database_is_open_only_to_the_look(self):
        guard, seen = inside.load_beside("databases"), []
        with mock.patch.object(guard, "_look_at_servers", lambda: seen.append(("crm" in guard._databases, guard._is_making()))):
            guard.look()
        self.assertEqual((seen, "crm" in guard._databases, guard._is_making()), ([(True, True)], False, False))

    def test_only_sql_that_stays_in_one_database(self):
        guard = inside.load_beside("databases")

        def leaves(sql, is_mysql):
            return any(guard._leaves_the_database(statement, strings, is_mysql, "test_shop".__eq__) for statement, strings in guard._statements(sql, is_mysql))
        for is_mysql, wrong, right in ((False, LEAVES, STAYS), (True, LEAVES_MYSQL, STAYS_MYSQL)):
            for sql in (*wrong, "SELECT 'no end; DROP DATABASE shop"):
                with self.subTest(sql, is_mysql=is_mysql):
                    self.assertTrue(leaves(sql, is_mysql))
            for sql in right:
                with self.subTest(sql, is_mysql=is_mysql):
                    self.assertFalse(leaves(sql, is_mysql))
        for sql in TOGETHER + PLAIN:
            with self.subTest(sql):
                self.assertFalse(leaves(sql, False))
                self.assertEqual(any(guard._is_put_together(statement, strings) for statement, strings in guard._statements(sql, False)), sql in TOGETHER)
        for sql, takes in (("DO %s", True), ("SELECT query_to_xml(%(a)s, true, true, '')", True), ("SELECT * FROM t WHERE a = %s", False), ("EXECUTE a(%s)", False)):
            self.assertEqual(guard._takes_sql(sql), takes, sql)


if __name__ == "__main__":
    unittest.main()
