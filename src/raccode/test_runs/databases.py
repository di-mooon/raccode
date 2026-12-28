"""What a run of the tests may do with a server of databases. Runs in the Python of the checked project; inside.py loads it by its path.

In every run the test database Django makes gets a name of this run (_rc...) and a mark on the server: one without the mark is never used or
dropped, whatever name the settings give. A run with a fault connects only to such databases, and through the drivers and through Django passes
only SQL whose kind is known to stay in one database; the rest is refused and named. Django makes and drops the test database itself, and only
that one step may use the server. Not seen: what a function or a trigger does that is in the database already, SQL of a connection_created handler while Django
makes the test database, other databases in rare SQL of MySQL. So no fault runs beside other databases: a run without one lists them first (look),
and right before a test database is made the server says again which one it is. SQL that the server puts together itself passes in a run with a
fault only when a run without one had the same text (Watch.see_unclear): migrations have it in both.
"""
import contextvars
import functools
import hashlib
import os
import re
import sys
import threading
import zlib


class Names(set):
    """The databases a run may use; every one while it looks what the servers hold."""
    is_looking = False

    def __contains__(self, name):
        return self.is_looking or super().__contains__(name)


from_run = None   # the Watch of inside.py
_databases = Names()   # names (sqlite: files) of the test databases Django makes in this process
_made = {}   # {id(connection of Django): [(the connection, its settings right after a test database was made)]}
_making = threading.local()   # .count: this thread makes or drops them now, through the maintenance database of the server
_connecting = contextvars.ContextVar("database_connecting", default=False)
_environ, _exists, _fsdecode = os.environ, os.path.exists, os.fsdecode
RefusedConnection = None   # refuse() has one kind of error
_TEST_NAME = re.compile("(?!)")   # use() puts the ending of this run here
_OWN_ENDING = _KEY = ""   # _KEY: what the marks on the test databases of this folder are made of
_FILES = ""   # the folder of the test databases that are files: none lies in the project
FILE_ENDINGS = ("", "-journal", "-wal", "-shm")   # what SQLite makes for one database
_IS_GUARD = False   # a run with a fault, or one that prepares it
_IS_LOOK, _look_and_end = False, None   # look() below asks inside a run that makes its own databases afterwards
_OF_CREATION = ("create_test_db", "destroy_test_db", "clone_test_db", "_create_test_db", "_destroy_test_db")
_KEEPS = True   # the names stay the same: the next run drops what one that was killed has left
_SERVERS, _MAY_SHARE = [], False   # [[vendor, what _server_of tells]] that a run without a fault has seen; or a person allowed every server


def use(watch):
    """Before the drivers are loaded."""
    global from_run, _TEST_NAME, _OWN_ENDING, _KEY, _FILES, _IS_GUARD, _SERVERS, _MAY_SHARE
    _SERVERS, _MAY_SHARE = watch.servers or [], watch.servers is None or watch.servers == "every"
    from_run, _OWN_ENDING, _KEY, _FILES, _IS_GUARD = watch, "_" + watch.own_database, watch.database_key, watch.database_files, watch.is_guard
    _TEST_NAME = re.compile(re.escape(watch.own_database))


def look():
    """Tells what else the servers in the settings of Django hold, before the test databases are made."""
    _making.count, _databases.is_looking = 1, True
    try:
        _look_at_servers()
    finally:
        _making.count, _databases.is_looking = 0, False


def _refuse(what, _error=None):
    try:
        from_run.refuse(what)
    except Exception as error:
        error.is_refusal = True
        raise


def _note(**row):
    if "others" in row:   # a run beside this one may have made its database and not marked it yet
        row["others"] = [name for name in row["others"] if _OWN_ENDING.rpartition("_")[0] + "_" not in name]
    from_run.results.tell(**row)


def _say(text):
    from_run.tell("said", text)


def _own_error_is_no_proof(function):
    # What fails in this check itself says nothing about the code under test: it must not count as noticed by a test.
    @functools.wraps(function)
    def judged(*arguments, **options):
        try:
            return function(*arguments, **options)
        except Exception as error:
            if getattr(error, "is_refusal", False) or not _IS_GUARD:   # a plain run shows the error itself
                raise
            _refuse("what this check could not judge itself ({}: {})".format(type(error).__name__, " ".join(str(error).split())[:200]))
    return judged


def _say_untried(driver):
    _say("the tests use {}: what keeps a fault in its test database was only tried on stand-ins there, never on a real server. Give these tests "
         "a throw-away server.".format(driver))


def _place(path):
    return os.path.normcase(os.path.realpath(path))


def files_made(folder):
    """The test databases a backend of the project puts outside of this folder. Each has a note in it, from before it is made until it is gone."""
    made = set()
    for name in os.listdir(folder) if folder else ():
        if name.startswith("made_"):
            with open(os.path.join(folder, name), encoding="utf-8", errors="surrogateescape", newline="") as note:
                made.add(note.read())
    return made - {""}


def _note_of(place):
    return os.path.join(_FILES, "made_{:08x}{}".format(zlib.crc32(place.encode("utf-8", "replace")), _OWN_ENDING))


def _is_in_files(place):
    return bool(_FILES) and place.startswith(_place(_FILES) + os.sep)


def _is_beside(place):
    return any(_exists(place + ending) for ending in FILE_ENDINGS)


def _is_free(path):
    """No file of somebody: this command made it, or nothing has its name, nor that of a file SQLite puts beside it."""
    place = _place(path)
    return _is_in_files(place) or place in files_made(_FILES) or not os.path.islink(path) and not _is_beside(place)


def _add_file(path):
    place = _place(path)
    _databases.add(place)
    if _FILES and not _is_in_files(place):
        with open(_note_of(place), "w", encoding="utf-8", errors="surrogateescape", newline="") as note:
            note.write(place)


def _forget_file(path):
    place = _place(path)
    if _FILES and _exists(_note_of(place)) and not _is_beside(place):
        os.remove(_note_of(place))


def _change(path, is_link=True):
    from_run.change(path, is_name=is_link)


def _is_making():
    return getattr(_making, "count", 0) > 0


# SQL may reach out of the test database: to other databases, the users, settings, files and processes of the server. So only
# the kinds of statements that stay inside pass, not all but the known bad ones. Strings and comments are cut out first.
# The last part, "open", is a string or comment without an end: nobody can tell what is SQL then.
_PG_PARTS = re.compile(r"(?P<comment>--[^\n]*|/\*.*?\*/)|(?P<text>\b[eE]'(?:[^'\\]|\\.|'')*'|(?<!\b[eE])'(?:[^']|'')*'|\$(?P<tag>\w*)\$.*?\$(?P=tag)\$)"
                       r'|(?P<name>"(?:[^"]|"")*")|(?P<open>[\'"].*|/\*.*)', re.DOTALL)
_MYSQL_PARTS = re.compile(r"(?P<comment>--(?=\s|$)[^\n]*|#[^\n]*|/\*(?!!).*?\*/)|(?P<name>`(?:[^`]|``)*`)"
                          r"""|(?P<text>'(?:[^'\\]|\\.|'')*'|"(?:[^"\\]|\\.|"")*")|(?P<run>/\*!\d*|\*/)|(?P<open>['"`].*|/\*.*)""", re.DOTALL)
_INSIDE = re.compile(
    r"(?:\(\s*)*(?:(?:select|insert|update|delete|with|values|table|truncate|explain|analyze|analyse|vacuum|cluster|refresh|lock|unlock|savepoint|release"
    r"|rollback|begin|start\s+transaction|commit|end|abort|set|show|describe|desc|declare|fetch|close|move|prepare|execute|deallocate"
    r"|listen|unlisten|notify|discard|do|call|replace|optimize|check|checksum|repair|handler|merge|copy|load|grant|revoke|comment)\b|rename\s+table\b"
    r"|reindex\s+(?!.*\b(?:system|database)\b)|reset\s+(?:all|role|session|\w+(?:\.\w+)?\s*$)|set_config\b"
    r"|(?:create|drop|alter)\s+(?:(?:or\s+replace|temp|temporary|global|local|unlogged|unique|fulltext|spatial|materialized|recursive|constraint"
    r"|trusted|procedural|default|text\s+search|event)\s+)*(?:table|index|view|sequence|type|domain|function|procedure|routine|trigger|extension"
    r"|policy|rule|aggregate|operator|cast|collation|schema|statistics|language|conversion|transform|privileges|configuration|dictionary|parser"
    r"|template)\b)", re.IGNORECASE | re.DOTALL)
_OUTSIDE = [re.compile(text, re.IGNORECASE | re.DOTALL) for text in (
    r"^\(*\s*set\b.*(?:\b(?:global|persist|persist_only)\b|\bdefault\s+role\b)|^set\s+password\b",
    r"^copy\b(?!.*\b(?:to\s+stdout|from\s+stdin)\b)", r"^load\b(?!\s+data\s+(?:\w+\s+)?local\b)", r"\binto\s+(?:outfile|dumpfile)\b",
    r"^(?:grant|revoke)\b(?!.*\bon\b)", r"^(?:grant|revoke)\b.*\bon\s+(?:database|tablespace|parameter|foreign|language)\b",
    r"^comment\s+on\s+(?:database|role|tablespace|subscription|server)\b",
    # the catalog of the server, and functions of PostgreSQL that change more than this database
    r"\b(?:update|insert\s+into|delete\s+from|merge\s+into)\s+(?:only\s+)?(?:pg_catalog\s*\.\s*)?pg_\w+",
    r"\b(?:pg_(?:terminate|cancel|reload|rotate|promote|file|create|drop|copy|switch|start|stop|backup|replication|wal_re|stat_reset|log_|logical_emit"
    r"|import)\w*|lo_export|lo_import|dblink\w*)\s*\(")]
_IN_TEXT = re.compile(r"\b(?:create|drop|alter)\s+(?:database|role|user|group|tablespace|system|server|schema)\b|\b(?:drop|reassign)\s+owned\b"
                      r"|\bpg_(?:terminate|cancel|reload|file)\w*|\b(?:lo_export|dblink)|\b(?:to|from)\s+program\b|\b(?:grant|revoke)\s[^;]*\s(?:to|from)\s", re.IGNORECASE)
_PROGRAM = re.compile(r"(?:do|prepare|execute|(?:create\s+(?:or\s+replace\s+)?|alter\s+)(?:function|procedure|routine))\b", re.IGNORECASE)   # its strings are SQL
_WORD = r"(?:`(?:[^`]|``)*`|[A-Za-z_$][\w$]*)"
_QUALIFIED = re.compile(r"(?<![\w`$.@])({0})\s*\.\s*(?:{0}|\*)".format(_WORD))
_ALONE = re.compile(r"(?<![\w`$.@])({0})(?!\s*\.|[\w$`])".format(_WORD))
_READ_ONLY = {"information_schema", "performance_schema", "sys", "new", "old"}   # databases of MySQL itself; rows in a trigger


def _statements(sql, is_mysql):
    # [(a statement without comments and strings, its strings)]
    found = [["", []]]
    def cut(match):
        if not is_mysql and match.string[max(match.start() - 2, 0):match.start()].lower() == "u&":   # U&"d\\0061ta": nobody reads the name here
            return " ; a text in escapes"
        if match.group("name"):
            name = match.group("name")
            return name if is_mysql else name[1:-1] if re.match(r'"\w+"$', name) else "_name_"
        if match.group("text"):
            strings.append(match.group("text"))
            return " \0{}\0 ".format(len(strings) - 1)
        return " ; a string without an end" if match.group("open") else " "
    strings = []
    for part in (_MYSQL_PARTS if is_mysql else _PG_PARTS).sub(cut, sql).split(";"):
        numbers = [int(number) for number in re.findall("\0(\\d+)\0", part)]
        found.append([re.sub("\0\\d+\0", "''", part).strip(), [strings[number] for number in numbers]])
    return [(text, own) for text, own in found if text]


def _leaves_the_database(statement, strings, is_mysql, is_own):
    # is_own(name): a database of this run
    if not _INSIDE.match(statement) or any(pattern.search(statement) for pattern in _OUTSIDE):
        return True
    if (_PROGRAM.match(statement) or _RUNS_TEXT.search(statement)) and any(map(_IN_TEXT.search, strings)):
        return True
    if _PROGRAM.match(statement) and (any(re.search("[uU]&[\"']", text) for text in strings) or not is_mysql and _is_of_another_language(statement, strings)):
        return True
    if not is_mysql:
        return False
    if re.match(r"(?:grant|revoke|reset|(?:create|drop|alter)\s+schema)\b", statement, re.IGNORECASE) \
            or re.match(r"prepare\b.*\bfrom\s*@", statement, re.IGNORECASE | re.DOTALL):
        return True
    # shop.orders is a table of the database shop, unless shop is a table or an alias of this statement
    alone = {name.strip("`").lower() for name in _ALONE.findall(statement)}
    return any(name.strip("`").lower() not in alone | _READ_ONLY and not is_own(name.strip("`")) for name in _QUALIFIED.findall(statement))


def _is_of_another_language(statement, strings):
    """A function in C, Python or Perl does what it wants on the server. PostgreSQL takes the name of the language in quotes too."""
    found = re.search(r"\blanguage\s+(\w+|'')", statement, re.IGNORECASE)
    if any(re.match(r"[eE]'.*\\[0-7xuU]", text, re.DOTALL) for text in strings):   # signs written as numbers
        return True
    names = {text.strip("'").lower() for text in strings} if found and found.group(1) == "''" else {found.group(1).lower()} if found else {"sql"}
    return names.isdisjoint(("sql", "plpgsql"))


_EXECUTES = re.compile(r"\bexecute\b(?!\s+(?:function|procedure|on)\b)(?:\s*\(|\s*\b(?:format|concat)\s*\()*\s*(?:'((?:[^']|'')*)|\$(\w*)\$(.*?)\$\2\$)?", re.IGNORECASE | re.DOTALL)


_RUNS_TEXT = re.compile(r"\b(?:query_to_xml\w*|ts_stat|crosstab\w*|connectby|ts_rewrite)\s*\(\s*", re.IGNORECASE)   # functions that run SQL given as text
_TEXT_ALONE = re.compile(r"(?:''|'(?:[^']|'')*'|\$(\w*)\$.*?\$\1\$)\s*[,)]", re.DOTALL)
_PLACEHOLDER = re.compile(r"%(?:\(\w+\))?[sbt]\b")


def _is_text_alone(text):
    # what such a function gets is written out here
    return all(_TEXT_ALONE.match(text, found.end()) for found in _RUNS_TEXT.finditer(text))


def _takes_sql(statement):
    """The SQL to run comes beside this text, as a value."""
    return bool(_PLACEHOLDER.search(statement)) and (not _is_text_alone(statement) or bool(re.match(r"(?:do|create|prepare)\b", statement, re.IGNORECASE)))


def _is_put_together(statement, strings):
    """It runs SQL the server puts together, and the beginning of that does not say what kind it is."""
    if not _is_text_alone(statement):
        return True
    if not _PROGRAM.match(statement):
        return False
    if not all(map(_is_text_alone, strings)):
        return True
    for text in strings:
        for found in _EXECUTES.finditer(text[1:-1].replace("''", "'") if text.startswith("'") else text):
            begins = (found.group(1) or found.group(3) or "").strip() + " "
            if not _INSIDE.match(begins) or re.match(r"(?:do|execute|prepare|copy|grant|revoke|comment|call|load|set|reindex)\b", begins, re.IGNORECASE):
                return True
    return False


_harmless = set()   # SQL judged before: a test run repeats it


@_own_error_is_no_proof
def _check_sql(sql, cursor=None, is_mysql=False):
    if _is_making():   # the one step of Django that makes or drops the test database
        return
    try:
        if hasattr(sql, "as_string"):
            sql = sql.as_string(cursor)
    except Exception:
        pass
    text = bytes(sql).decode("utf-8", "replace") if isinstance(sql, (bytes, bytearray, memoryview)) else sql
    if not isinstance(text, str):   # a template of psycopg 3 and the like
        text = "".join(part if isinstance(part, str) else "x" for part in text) if hasattr(text, "interpolations") else str(text)
    if (text, is_mysql) in _harmless:
        return
    for statement, strings in _statements(text, is_mysql):
        if _leaves_the_database(statement, strings, is_mysql, lambda name: name in _databases or _TEST_NAME.search(name)):
            _refuse("SQL that is not known to stay in the test database: " + " ".join(statement.split())[:80])
        if not is_mysql and _takes_sql(statement):
            _refuse("SQL that comes as a value, where nobody has looked at it: " + " ".join(statement.split())[:80])
        if not is_mysql and _is_put_together(statement, strings):
            from_run.see_unclear(text, " ".join(statement.split())[:80])
    if len(text) < 5000 and len(_harmless) < 5000:
        _harmless.add((text, is_mysql))


def _first_of(arguments, options):
    # SQL may come under the name the driver gives it; without any the driver itself says so
    return arguments[0] if arguments else next((options[name] for name in ("query", "sql", "command", "operation", "procname") if name in options), "")


def _check_calls(kind, names, is_mysql=False):
    # names: methods of kind whose first argument is SQL; the first one must be there, else this version is not known
    getattr(kind, names[0])
    for name in names:
        function = kind.__dict__.get(name)
        if function is None:
            continue

        def checked(self, *arguments, _function=function, **options):
            _check_sql(_first_of(arguments, options), self, is_mysql)
            return _function(self, *arguments, **options)
        setattr(kind, name, functools.wraps(function)(checked))


@_own_error_is_no_proof
def _check_database(name):
    name = "" if name is None else _fsdecode(name) if isinstance(name, bytes) else str(name)
    if name in _databases or _is_making() and name in ("", "postgres", "template0", "template1"):
        return
    if not _TEST_NAME.search(name):
        _refuse("the database {}, which is not a test one".format(name or "(no name)"), RefusedConnection)
    if not _MAY_SHARE:   # nobody has looked what else its server holds
        _say("{} is on a database server that this check cannot look at first (only the one in the settings of Django): the tests that need it"
             " say nothing about a mutant. If no data on that server matters, a person sets the environment variable"
             " REVIEW_TESTS_SHARED_SERVER=yes.".format(name))
        _refuse("the database {} on a server this check has not looked at".format(name), RefusedConnection)


def _checked(connect, name_of):
    @functools.wraps(connect)
    def checked(*arguments, **options):
        try:
            name = name_of(*arguments, **options)
        except Exception:   # not to be told: not a test one
            name = "(unknown)"
        _check_database(name)
        token = _connecting.set(True)
        try:
            return connect(*arguments, **options)
        finally:
            _connecting.reset(token)
    return checked


def _same_kind(kind, content):
    # kind of the driver itself with these methods; what the driver makes without them is one of it too
    class Meta(type(kind)):
        def __instancecheck__(cls, value):
            return isinstance(value, kind) if cls is made else type.__instancecheck__(cls, value)
    made = Meta(kind.__name__, (kind,), dict(content, __module__=kind.__module__))
    return made


def _watch_psycopg2(module):
    from psycopg2 import _psycopg, extensions
    parse, plain_object = extensions.parse_dsn, _psycopg.lobject

    def name_of(dsn, *rest, **options):
        return parse(dsn).get("dbname")

    def connection_name(self, dsn, *rest, **options):
        return name_of(dsn)

    def checked_method(kind, name):
        function = getattr(kind, name)

        @functools.wraps(function)
        def checked(self, *arguments, **options):
            _check_sql(_first_of(arguments, options), self)
            return function(self, *arguments, **options)
        return checked

    def checked_cursor(kind):
        names = [name for name in ("execute", "executemany", "copy_expert") if hasattr(kind, name)]
        content = {name: checked_method(kind, name) for name in names}
        if hasattr(kind, "callproc"):
            def callproc(self, *arguments, **options):
                _check_sql("SELECT {}()".format(_first_of(arguments, options)), self)
                return kind.callproc(self, *arguments, **options)
            content["callproc"] = callproc
        return _same_kind(kind, content)

    def checked_objects(make):
        def lobject(self, oid=0, mode="", new_oid=0, new_file=None, lobject_factory=None):
            kind = lobject_factory or plain_object

            class LargeObject(kind):
                def export(self, path):
                    _change(path, is_link=False)
                    return super().export(path)
            return make(self, oid, mode, new_oid, new_file, LargeObject)
        return lobject
    cursors = {}

    def checked_connection(kind):
        make = kind.cursor

        def cursor(self, name=None, cursor_factory=None, *rest, **options):
            factory = cursor_factory or self.cursor_factory or kinds["cursor"]
            if isinstance(factory, type) and not issubclass(factory, kinds["cursor"]):   # C code, taken before this check
                factory = cursors.setdefault(factory, checked_cursor(factory))
            return make(self, name, factory, *rest, **options)
        content = {"__init__": _checked(kind.__init__, connection_name), "cursor": cursor}
        if hasattr(kind, "lobject"):
            content["lobject"] = checked_objects(kind.lobject)
        return _same_kind(kind, content)
    _psycopg.connection.cursor, _psycopg.cursor.execute   # else another version than known here
    kinds = {"cursor": checked_cursor(_psycopg.cursor), "connection": checked_connection(_psycopg.connection)}
    if hasattr(_psycopg, "ReplicationConnection"):
        kinds["ReplicationConnection"] = checked_connection(_psycopg.ReplicationConnection)
    for name, kind in kinds.items():
        for place in (_psycopg, extensions):
            if hasattr(place, name):
                setattr(place, name, kind)
    connect = module._connect

    def connect_checked(dsn, connection_factory=None, *rest, **options):
        return connect(dsn, connection_factory or kinds["connection"], *rest, **options)
    module._connect = _psycopg._connect = _checked(connect_checked, name_of)


def _watch_psycopg(module):
    from psycopg.conninfo import conninfo_to_dict

    def name_of(cls, conninfo="", **options):
        known = ("autocommit", "prepare_threshold", "context", "row_factory", "cursor_factory")
        return conninfo_to_dict(conninfo, **{key: value for key, value in options.items() if key not in known}).get("dbname")
    for cls in (module.Connection, module.AsyncConnection):
        cls.connect = classmethod(_checked(cls.__dict__["connect"].__func__, name_of))
    module.connect = module.Connection.connect
    names = ("execute", "executemany", "stream", "copy")
    for name in ("Cursor", "AsyncCursor", "ServerCursor", "AsyncServerCursor"):
        kind = getattr(module, name) if "Server" not in name else getattr(module, name, None)
        if kind is not None:
            _check_calls(kind, names)
    _watch_lowest_calls(module)


def _watch_lowest_calls(module):
    # psycopg.pq is C code: its class gives way to one that looks at the name first, and who calls exec_ of a connection is not let to it
    from psycopg import conninfo, pq
    parse = conninfo.conninfo_to_dict

    def name_of(cls, info=b"", *rest):
        return parse(info.decode()).get("dbname")
    pq.PGconn = _same_kind(pq.PGconn, {name: classmethod(_checked(lambda cls, *arguments, _made=getattr(pq.PGconn, name): _made(*arguments), name_of))
                                       for name in ("connect", "connect_start")})
    runs = {"exec_", "exec_params", "exec_prepared", "send_query", "send_query_params", "send_prepare", "prepare"}

    def read(self):
        caller = sys._getframe(1)
        if not caller.f_globals.get("__name__", "").startswith("psycopg") and runs.intersection(caller.f_code.co_names):
            _refuse("SQL through the lowest calls of psycopg")
        return self.__dict__["pgconn"]

    def write(self, value):
        self.__dict__["pgconn"] = value
    for cls in (module.Connection, module.AsyncConnection):
        cls.pgconn = property(read, write)


def _watch_other_doors(cls):
    # MySQL: calls that do what USE, KILL and SHUTDOWN do
    def checked(name, function, position):
        @functools.wraps(function)
        def door(self, *arguments, **options):
            if position is None:
                _refuse("{} of the database server".format(name))
            chosen = arguments[position] if len(arguments) > position else options.get("db", options.get("database"))
            if chosen is not None:
                _check_database(chosen)
            return function(self, *arguments, **options)
        return door
    for name, position in (("select_db", 0), ("change_user", 2), ("kill", None), ("shutdown", None)):
        if hasattr(cls, name):
            setattr(cls, name, checked(name, getattr(cls, name), position))


def _watch_mysqlclient(module):
    cls = module.connections.Connection
    cls.__init__ = _checked(cls.__init__, lambda self, *rest, **options: _say_untried("mysqlclient") or options.get("database")
                            or options.get("db") or (rest[3] if len(rest) > 3 else None))
    _check_calls(cls, ("query",), is_mysql=True)
    _watch_other_doors(cls)


# what tells a server from every other one, in its own words: whatever way led to it (settings, variables, files of the client
# library, a name that points somewhere else now), these stay the same
_IDENTITY = {
    "postgresql": ("SELECT host(inet_server_addr()), current_setting('port'), extract(epoch from pg_postmaster_start_time())::text",
                   "SELECT system_identifier::text FROM pg_control_system()"),   # not every server lets everybody read it
    "mysql": ("SELECT @@hostname, @@port, @@socket, @@datadir",)}
_IS_THERE = {   # the name of a database: a row when it exists, true when it has this mark
    "postgresql": "SELECT shobj_description(oid, 'pg_database') = %s FROM pg_database WHERE datname = %s",
    "mysql": "SELECT (SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = schema_name AND table_name = %s)"
             " FROM information_schema.schemata WHERE schema_name = %s"}
_PUT_MARK = {"postgresql": "COMMENT ON DATABASE {} IS '{}'", "mysql": "CREATE TABLE {}.{} (id INT)"}
# only the owner may: a connection_created handler or the options of the connection may have taken a role before Django made it
_OWNER = "SELECT quote_ident(pg_get_userbyid(datdba)) FROM pg_database WHERE datname = %s AND pg_get_userbyid(datdba) <> current_user"


def _mark_of(name):
    # On the server, at a database a run made: only such a one is used and dropped again. It holds for this name only, for a
    # copy takes the tables along, and nothing but this work tree can make it.
    return "reviewtests_" + hashlib.sha256((_KEY + "\0" + name).encode("utf-8", "replace")).hexdigest()[:40]


def _asked(connection, ask, database=None):
    # ask(cursor) in the maintenance database, as _nodb_cursor of Django, but with the driver itself: pytest-django lets Django
    # ask nothing here. A user without the maintenance database gets in through the one of the settings.
    from django.db.backends.base.base import NO_DB_ALIAS
    for name in (database,) if database else (None, connection.settings_dict["NAME"]):
        opened = None
        try:
            other = type(connection)(dict(connection.settings_dict, NAME=name), alias=NO_DB_ALIAS)
            opened = other.get_new_connection(other.get_connection_params())
            break
        except Exception:
            if name is not None:
                raise
    try:
        cursor, role = opened.cursor(), (connection.settings_dict.get("OPTIONS") or {}).get("assume_role")
        if role:   # what Django makes belongs to it
            cursor.execute("SET ROLE " + connection.ops.quote_name(role))
        answer = ask(cursor)
        opened.commit()
        return answer
    finally:
        opened.close()


def _rows(cursor, sql, *values):
    cursor.execute(sql, values or None)
    return cursor.fetchall()


def _server_of(cursor, vendor):
    first, *more = _IDENTITY[vendor]
    if more:   # the driver may commit every statement by itself
        cursor.execute("BEGIN")
    said = list(_rows(cursor, first)[0])
    for sql in more:
        cursor.execute("SAVEPOINT reviewtests_identity")
        try:
            said += _rows(cursor, sql)[0]
        except Exception:
            cursor.execute("ROLLBACK TO SAVEPOINT reviewtests_identity")
    return [vendor, *(str("" if part is None else part) for part in said)]


def _place_of(connection):   # for a person to read
    settings = connection.settings_dict
    options = settings.get("OPTIONS") or {}
    return ":".join(str(part) for part in (options.get("service") or options.get("read_default_file") or options.get("host") or settings.get("HOST"),
                                           options.get("port") or settings.get("PORT")) if part)


def _is_of_the_run(name):   # the name of a copy has an ending more
    return any(name == own or name.startswith(own + "_") for own in _databases)


def _watch_copies(module):   # each server has its own step for a copy, which drops what has the name of the copy
    kind = sys.modules[module].DatabaseCreation
    copy = kind._clone_test_db

    def _clone_test_db(self, *arguments, **options):
        if _IS_LOOK:
            _look_and_end()
        name = str(self.connection.settings_dict.get("NAME"))
        if not _is_of_the_run(name):
            _refuse("_clone_test_db without clone_test_db: the copy of the database {}, which is not a test one".format(name))
        return copy(self, *arguments, **options)
    kind._clone_test_db, kind._steps_of_reviewtests = _clone_test_db, True


def _is_step_watched(module):
    kind = getattr(sys.modules.get(module), "DatabaseCreation", None)
    return kind is None or hasattr(kind, "_steps_of_reviewtests")


def _watch_files(module):   # SQLite has steps of its own for all three, and each removes a file
    kind = sys.modules[module].DatabaseCreation

    def is_in_memory(name):
        return not name or ":memory:" in name or "mode=memory" in name

    def watch(step, name_of):
        real = getattr(kind, step)

        def checked(self, *arguments, **options):
            if _IS_LOOK:
                _look_and_end()
            name = str(name_of(self, *arguments, **options) or "")
            if not is_in_memory(name) and _OWN_ENDING not in name and _place(name) not in _databases:   # a copy has its number before the ending
                _refuse("{} of the file {}, which is not a test database of this run".format(step, name))
            if step == "_clone_test_db":   # one in memory too: for other processes Django writes it to a file with a name of its own
                copy = str(self.get_test_db_clone_settings(arguments[0] if arguments else options["suffix"])["NAME"])
                if not is_in_memory(copy):
                    if not _is_free(copy):
                        _refuse("a copy of the test database over the file {}, which this run did not make: remove it if it is left from a stopped run".format(copy))
                    _add_file(copy)
            result = real(self, *arguments, **options)
            if step == "_destroy_test_db" and not is_in_memory(name):
                _forget_file(name)
            return result
        setattr(kind, step, checked)
    watch("_create_test_db", lambda self, *_, **__: self._get_test_db_name())
    # the name of the copy is made of this one
    watch("_clone_test_db", lambda self, *_, **__: self.connection.settings_dict.get("NAME"))
    watch("_destroy_test_db", lambda self, test_database_name, *_, **__: test_database_name)
    kind._steps_of_reviewtests = True


def _watch_django():
    try:
        from django.db.backends.base.creation import BaseDatabaseCreation
    except ImportError:   # not installed: no test databases
        return
    if hasattr(BaseDatabaseCreation, "_of_reviewtests"):
        return
    create, destroy, clone, create_only, destroy_only = (getattr(real, "_before_reviewtests", real)   # AT_START may have put its own there
                              for real in (getattr(BaseDatabaseCreation, name) for name in _OF_CREATION))

    @_own_error_is_no_proof
    def lost(error):
        if isinstance(error, SystemExit):   # so Django ends when it cannot make the database
            raise RuntimeError("Django could not make the test database") from error
        raise error

    def whole(step, *arguments, **options):
        # a server that does not answer is no test that noticed the fault; other errors may come from a connection_created handler
        from django.db.utils import InterfaceError, OperationalError
        try:
            return step(*arguments, **options)
        except (SystemExit, OSError, InterfaceError, OperationalError) as error:
            return lost(error)

    def making(creation, name, then=lambda: None, through=None):
        # the step of Django that makes or drops the database itself, once: migrations and signals run after it, and they are
        # code of the project
        step = getattr(creation, name)
        if through:
            step = functools.partial(through, step)

        def once(*arguments, **options):
            creation.__dict__.pop(name, None)
            _making.count = getattr(_making, "count", 0) + 1
            try:
                made = step(*arguments, **options)
            except BaseException:   # Django ends the run with what the server said, which does not tell whose name it is
                if name == "_create_test_db" and not _IS_GUARD:
                    print("raccode: the test database of this run has the name {}, for a run uses none that it did not make."
                          " The user of the database needs the right to make databases.".format(creation._get_test_db_name()), file=sys.stderr)
                raise
            finally:
                _making.count -= 1
            then()
            return made
        setattr(creation, name, once)

    @_own_error_is_no_proof
    def own_name(creation, is_kept, number):
        # The settings may take the name of the test database from the changed code, and Django drops what has this name
        # already. So the ending of this run always is put to it, also to a name that looks like one of a run.
        name, is_file = str(creation._get_test_db_name()), creation.connection.vendor == "sqlite"
        if is_file and (":memory:" in name or "mode=memory" in name):
            return name
        test, ending = creation.connection.settings_dict.setdefault("TEST", {}), _OWN_ENDING
        if not (is_kept or is_file or _environ.get("TOX_PARALLEL_ENV")):   # nobody looks for it later: no database can have this name yet
            ending += os.urandom(4).hex()
        ending += "x{}".format(number) if number > 1 else ""
        if not is_file and len(name.encode("utf-8")) + len(ending) > 60:   # a server cuts long names off, two would become one
            name = "{}_{:08x}".format(name.encode("utf-8")[:20].decode("utf-8", "ignore"), zlib.crc32(name.encode("utf-8")))
        if is_file and _FILES:   # two databases may have one name in two folders
            name = os.path.join(_FILES, "{:08x}_{}".format(zlib.crc32(_place(name).encode("utf-8", "replace")), os.path.basename(name)))
        test["NAME"] = name + ending
        return str(creation._get_test_db_name())

    @_own_error_is_no_proof
    def check_server(connection, name):
        # asked right before Django makes the database: the server itself says which one it is and what it holds. False: somebody has
        # a database of this name
        vendor = connection.vendor
        if vendor == "sqlite":
            return ":memory:" in name or "mode=memory" in name or _is_free(name)
        if vendor not in _IDENTITY and (_MAY_SHARE or not _IS_GUARD):
            return True
        if vendor not in _IDENTITY:   # the look saw another one, or it would have ended the check
            _refuse("a test database on a server of a kind this check does not know ({})".format(vendor))
        _making.count = getattr(_making, "count", 0) + 1
        try:
            server, there = _asked(connection, lambda cursor: (_server_of(cursor, vendor), _rows(cursor, _IS_THERE[vendor], _mark_of(name), name)))
        finally:
            _making.count -= 1
        if _IS_GUARD and not _MAY_SHARE and server not in _SERVERS:
            _say("the tests use a database server ({}) that the first look did not see, or it was started again since. Name the settings where"
                 " pytest reads them before the tests (DJANGO_SETTINGS_MODULE in pytest.ini), or a person sets the environment variable"
                 " REVIEW_TESTS_SHARED_SERVER=yes.".format(_place_of(connection) or "of this machine"))
            _refuse("a test database on a server this check has not looked at")
        return not there or bool(there[0][0])

    @_own_error_is_no_proof
    def put_mark(connection, name):
        if connection.vendor in _PUT_MARK:
            _making.count = getattr(_making, "count", 0) + 1
            mark = _mark_of(name)

            def put(cursor):
                for owner, in _rows(cursor, _OWNER, name) if connection.vendor == "postgresql" else ():
                    cursor.execute("SET ROLE " + owner)
                cursor.execute(_PUT_MARK[connection.vendor].format(connection.ops.quote_name(name), mark))
            try:
                if not _asked(connection, lambda cursor: _rows(cursor, _IS_THERE[connection.vendor], mark, name))[0][0]:
                    _asked(connection, put)
            finally:
                _making.count -= 1

    def is_test_body():   # Django and pytest-django make and drop them before and after it
        return _environ.get("PYTEST_CURRENT_TEST", "").endswith(" (call)")

    def create_test_db(self, *arguments, **options):
        if _IS_GUARD and is_test_body():
            _refuse("the making of a test database by the code under test")
        settings = self.connection.settings_dict
        asked = settings.setdefault("TEST", {}).get("NAME")
        for number in range(1, 20):   # one without the mark is not touched: a run that was killed before it put the mark left it
            settings["TEST"]["NAME"] = asked
            name = own_name(self, options.get("keepdb") or _KEEPS, number)
            if check_server(self.connection, name):
                break
        else:
            _refuse("the use of the database {} and of those before it, which are there already and have no mark of raccode: a person drops"
                    " them when nobody needs them".format(name))
        is_file = self.connection.vendor == "sqlite" and ":memory:" not in name and "mode=memory" not in name
        (_add_file if is_file else _databases.add)(name)
        making(self, "_create_test_db", lambda: put_mark(self.connection, name), whole if _IS_GUARD else None)
        made = create(self, *arguments, **options)
        _made.setdefault(id(self.connection), []).append((self.connection, dict(settings, TEST=dict(settings["TEST"]))))
        return made

    def destroy_test_db(self, *arguments, **options):
        # Django drops the database whose name the connection has now, and a test may have put another one there
        made = _made.get(id(self.connection)) or [(self.connection, None)]
        connection, settings = made[-1]
        if _IS_GUARD and is_test_body() or settings is None:
            _refuse("the removal of the database {} by the code under test".format(self.connection.settings_dict.get("NAME")))
        left = str(connection.settings_dict.get("NAME"))
        if left != str(settings.get("NAME")):
            _note(refused="the removal of the database {}, whose name the code left on the connection".format(left), test="")
        connection.settings_dict.clear()
        connection.settings_dict.update(settings)
        name = str(settings.get("NAME"))
        if name not in _databases and _place(name) not in _databases:
            _refuse("the removal of the database {}, which is not a test one".format(name))
        making(self, "_destroy_test_db")
        is_clone = (arguments[3] if len(arguments) > 3 else options.get("suffix")) is not None
        result = destroy(self, *arguments, **options)
        if len(made) > 1 and not is_clone:   # a test made one of its own in between: the one of the run comes next
            made.pop()
            connection.settings_dict["TEST"] = dict(made[-1][1]["TEST"])
        return result

    def clone_test_db(self, *arguments, **options):
        # Django drops what has the name of the copy already
        name = str(self.connection.settings_dict.get("NAME"))
        if name not in _databases and not check_server(self.connection, name):   # another process of the run may have made it
            _refuse("the copy of the database {}, which has no mark of raccode".format(name))
        _databases.add(name)
        return clone(self, *arguments, **options)

    def _create_test_db(self, *arguments, **options):
        name = str(self._get_test_db_name())
        if _is_of_the_run(name):
            return create_only(self, *arguments, **options)
        # a backend or a runner of the project calls it without create_test_db: under the name of the settings
        if self.connection.vendor not in _IDENTITY or not check_server(self.connection, name):
            _refuse("_create_test_db without create_test_db: it drops the database {}, which has no mark of raccode".format(name))
        _databases.add(name)
        made = create_only(self, *arguments, **options)
        put_mark(self.connection, name)
        return made

    def _destroy_test_db(self, name, *arguments, **options):
        if not _is_of_the_run(str(name)):
            _refuse("the removal of the database {}, which is not a test one".format(name))
        return destroy_only(self, name, *arguments, **options)
    BaseDatabaseCreation._of_reviewtests = True
    for name, own in zip(_OF_CREATION, (create_test_db, destroy_test_db, clone_test_db, _create_test_db, _destroy_test_db)):
        setattr(BaseDatabaseCreation, name, own)


_LISTING = {   # with the mark of a run
    "postgresql": "SELECT datname, shobj_description(oid, 'pg_database') FROM pg_database WHERE NOT datistemplate",
    "mysql": "SELECT schema_name, (SELECT MIN(table_name) FROM information_schema.tables WHERE table_schema = schema_name AND table_name LIKE"
             " 'reviewtests!_%' ESCAPE '!') FROM information_schema.schemata"}
_OF_THE_SERVER = {"mysql": {"mysql", "information_schema", "performance_schema", "sys"}}
# PostgreSQL: a row when anybody made anything in this database. What the server brings has a number below 16384. Indexes, row and
# array types come with their table or type; the schemas pg_... are those of temporary tables. An extension brings its objects along.
_CONTENT = """SELECT 1 FROM (SELECT 'pg_class'::regclass AS kind, oid FROM pg_class WHERE relkind IN ('r', 'p', 'm', 'f', 'S', 'v', 'c')
    UNION ALL SELECT 'pg_proc'::regclass, oid FROM pg_proc
    UNION ALL SELECT 'pg_type'::regclass, oid FROM pg_type WHERE typtype IN ('b', 'd', 'e', 'r') AND typcategory <> 'A'
    UNION ALL SELECT 'pg_namespace'::regclass, oid FROM pg_namespace WHERE nspname NOT LIKE 'pg!_%' ESCAPE '!'
        AND oid NOT IN (SELECT extnamespace FROM pg_extension)) AS made
WHERE oid >= 16384 AND NOT EXISTS (SELECT 1 FROM pg_depend WHERE classid = made.kind AND objid = made.oid AND deptype = 'e')
UNION ALL SELECT 1 FROM pg_largeobject_metadata
LIMIT 1"""


# the tables of the extensions that hold rows of people (jobs of a scheduler), with the condition that leaves out the rows an
# extension brings: what pg_dump saves
_OF_PEOPLE = """SELECT c.oid::regclass::text, config.condition FROM pg_extension,
    unnest(extconfig, extcondition) AS config(oid, condition) JOIN pg_class c ON c.oid = config.oid WHERE c.relkind IN ('r', 'p')"""


def _is_empty(connection, name):
    def nobody_made_anything(cursor):
        return _rows(cursor, "SELECT current_database()") == [(name,)] and not _rows(cursor, _CONTENT) and not any(
            _rows(cursor, "SELECT 1 FROM {} {} LIMIT 1".format(table, condition or "")) for table, condition in _rows(cursor, _OF_PEOPLE))
    try:   # of MySQL nobody can tell: it shows a user only the tables this user may read
        return connection.vendor == "postgresql" and _asked(connection, nobody_made_anything, name)
    except Exception:   # it counts as data
        return False


def _look_at_servers():
    # {alias: what else its server holds}; before any fault, so the settings and the signals of the project are as they are
    from django.db import connections

    def look(cursor):
        server, found = _server_of(cursor, vendor), _rows(cursor, _LISTING[vendor])
        # without those a run of this work tree made: a fault in the settings may have given them any name
        return server, {str(name) for name, *mark in found if mark != [_mark_of(str(name))]} - _OF_THE_SERVER.get(vendor, set())
    real = {str(connections[alias].settings_dict.get("NAME")) for alias in connections}
    for alias in connections:
        connection = connections[alias]
        vendor, settings = connection.vendor, connection.settings_dict
        if vendor == "sqlite" or not settings.get("NAME") and vendor not in _LISTING:   # a file; the empty default of Django
            continue
        if vendor not in _LISTING:
            _note(server=[vendor], at=_place_of(connection), why="this check does not know its servers")
            continue
        try:
            server, names = _asked(connection, look)
        except Exception as error:
            _note(server=[vendor], at=_place_of(connection), why=type(error).__name__)
            continue
        # Every database is data but test_..., the start Django gives, and those nobody made anything in. A name from TEST of the
        # settings is no proof, the change may have put it there.
        others = sorted(name for name in names if name in real or not name.startswith("test_"))
        full = [name for name in others[:20] if not _is_empty(connection, name)]
        _note(server=server, at=_place_of(connection), others=full + others[20:])
