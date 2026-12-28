"""Runs in the Python of the checked project, one process for one run of pytest: python inside.py <job.json>.

Only the standard library, nothing of this package, and no syntax newer than Python 3.7. The job (process.py writes it) says which tests run,
which module is compiled from a changed text, and the limits. What happened goes line by line as JSON into the results file, so a run that was
stopped has told what it did until then. No file of the project is changed.
"""
import gc
import os
import sys


class Places:
    """Until the guard is on, nothing of the project is imported: not a dbm.py that has the name of a module of Python, nor one it does not have here
    (syslog on Windows). PYTHONPATH is kept from this process for that (python_path of the job); .pth files bring folders and finders of their own."""

    def __init__(self):
        self.path, self.finders = sys.path[:], sys.meta_path[:]
        here = os.path.realpath(os.path.dirname(os.path.abspath(__file__)))
        if self.path and os.path.realpath(self.path[0]) == here:   # the modules beside this file are not modules of the project
            del self.path[0]
        self.at_start = {name.partition(".")[0] for name in sys.modules}.union(sys.builtin_module_names)
        self.of_python = [place for place in self.path if self.is_of_python(place, os.path.dirname(os.__file__), sys.base_prefix)]
        sys.path[:] = self.of_python
        sys.meta_path[:] = [finder for finder in self.finders if getattr(finder, "__module__", "").startswith(("_frozen_importlib", "importlib"))]

    @staticmethod
    def is_of_python(place, library, prefix):
        """prefix: of Python itself; on Windows compiled modules lie in its DLLs, or beside python.exe. It may be the name of a link."""
        if not isinstance(place, str):   # a Path: Python looks into no such folder
            return False
        real, library, prefix = (os.path.normcase(os.path.realpath(path)) for path in (place, library, prefix))
        inner = (library + os.sep, os.path.join(prefix, os.path.normcase("DLLs")) + os.sep)
        return (real + os.sep).startswith(inner) and "-packages" not in real[len(library):] or os.name == "nt" and real == prefix

    def give_way(self, folders):
        """A resource.py of the project comes before the module of Python, as it does without the guard, which has loaded that already. A folder that
        is a library of Python itself, this one or a copy, changes nothing: the modules the guard has put its functions into would be loaded anew."""
        folders = [folder for folder in folders if getattr(importlib.machinery.PathFinder.find_spec("os", [folder]), "loader", None) is None]   # it may be a zip
        blocked = {name for name, module in sys.modules.items() if module is None}   # a driver nobody may load, see Drivers
        for name in {name.partition(".")[0] for name in sys.modules} - self.at_start - blocked:
            spec = importlib.machinery.PathFinder.find_spec(name, folders)
            known = getattr(sys.modules.get(name), "__file__", None)
            if spec is not None and spec.loader is not None and not (known and spec.origin and os.path.realpath(known) == os.path.realpath(spec.origin)):
                for loaded in [loaded for loaded in sys.modules if (loaded + ".").startswith(name + ".")]:
                    del sys.modules[loaded]

    def add_packages(self):
        """For the drivers of databases, which are loaded before the tests."""
        sys.path[:] = self.of_python + [place for place in self.path if isinstance(place, str) and os.path.basename(place) in ("site-packages", "dist-packages")]

    def open(self, python_path):
        """As python -m pytest has them."""
        added = [os.path.abspath(place) for place in (python_path or "").split(os.pathsep)] if python_path else []
        sys.path[:] = [os.getcwd(), *added, *self.path]
        sys.meta_path[:] = [finder for finder in sys.meta_path if finder not in self.finders] + self.finders   # that of install_mutant is there already
        self.give_way([os.getcwd(), *added])
        if python_path is None:
            return
        os.environ["PYTHONPATH"] = python_path
        spec = importlib.machinery.PathFinder.find_spec("sitecustomize", added) if added else None
        if spec is not None and spec.loader is not None:   # Python would have run it at its start
            module = sys.modules["sitecustomize"] = importlib.util.module_from_spec(spec)
            try:
                spec.loader.exec_module(module)
            except Exception as error:   # as Python does
                sys.modules.pop("sitecustomize", None)
                print("Error in sitecustomize: {}: {}".format(type(error).__name__, error), file=sys.stderr)


if __name__ == "__main__":
    gc.disable()   # while the guard loads: nothing of that is garbage
    PLACES = Places()

import importlib.machinery  # noqa: E402 see Places
import importlib.util  # noqa: E402


def load_own():
    spec = importlib.util.spec_from_file_location("review_checks_own", os.path.join(os.path.dirname(os.path.abspath(__file__)), "own.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


OWN = load_own()
SHARED = dict(sys.modules)   # the modules the tests see: the guard puts its own functions there
__builtins__ = OWN.BUILTINS   # for every function from here on
with OWN.Modules():   # these names are the guard's alone: see own.py
    import functools
    import hashlib
    import ipaddress
    import json
    import os
    import re
    import sys
    import sysconfig
    import threading
    import time
    import urllib.parse

    import _signal
    import _socket
    try:
        import fcntl
    except ImportError:   # Windows
        fcntl = None
# freezegun and time-machine put other clocks in place of the usual ones
clock = functools.partial(time.clock_gettime, time.CLOCK_MONOTONIC) if hasattr(time, "CLOCK_MONOTONIC") else time.monotonic
STARTED = clock()
LOST = 71   # the exit code when something was seen and could not be told


def is_of_a_signal(error):
    """The handler of a signal raised it, in the middle of the guard: the error is the test's own, a timeout for example."""
    codes = []
    for number in range(1, _signal.NSIG):
        try:
            handler = _signal.getsignal(number)
        except ValueError:   # Windows has few
            continue
        if callable(handler):
            handler = handler.func if type(handler) is functools.partial else handler
            codes.append(getattr(getattr(handler, "__func__", handler), "__code__", None) or getattr(getattr(type(handler), "__call__", None), "__code__", None))
    step = error.__traceback__
    while step is not None:
        if any(step.tb_frame.f_code is code for code in codes):
            return True
        step = step.tb_next
    return False


class Results:
    """One line for each row, with its number: a row that is missing is noticed. What cannot be told ends the process, for nobody may judge by the rest."""

    def __init__(self, path):
        self.path, self.process, self.count, self.waiting = os.path.abspath(path), os.getpid(), 0, []
        self.lock = threading.RLock()
        self.open()

    def open(self):
        self.file = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0), 0o600)
        self.sign = self.sign_of_file()

    def sign_of_file(self):
        found = os.fstat(self.file)
        return found.st_dev, found.st_ino

    def is_open(self):
        try:
            return self.sign_of_file() == self.sign
        except OSError:   # closed by a test, as a program does that goes into the background
            return False

    def tell(self, **row):
        if os.getpid() != self.process:   # a fork of a test
            return
        with self.lock:
            self.count += 1
            row["number"] = self.count
            self.waiting.append(row)   # an error of a test that came to the end of the stack or of the memory: the next call writes it
            try:
                while self.waiting:
                    row = self.waiting.pop(0)
                    line = (json.dumps(row) + "\n").encode("ascii")
                    if not self.is_open():
                        self.open()
                    os.write(self.file, line)
            except BaseException as error:
                self.waiting.append(row)   # one that was written after all is there twice, with one number
                if not isinstance(error, Exception) or isinstance(error, (RecursionError, MemoryError)) or is_of_a_signal(error):
                    raise
                os._exit(LOST)


# ---- the changed module ----
def install_mutant(target, source_path, results, watch):
    """The module whose file is target gets the code of source_path when it is imported; its file stays as it is."""
    source_loader = importlib.machinery.SourceFileLoader
    wanted = os.path.normcase(os.path.realpath(target))
    stem = os.path.splitext(os.path.basename(target))[0]
    last_name = os.path.basename(os.path.dirname(target)) if stem == "__init__" else stem

    class MutantLoader(source_loader):
        def get_code(self, fullname):
            with open(source_path, encoding="utf-8", newline="") as source:
                code = compile(source.read(), self.path, "exec", dont_inherit=True)
            watch.mutant_code = code
            results.tell(loaded=fullname)
            return code

    class MutantFinder:
        is_asking = False

        def find_spec(self, name, path=None, target=None):
            if self.is_asking or name.rpartition(".")[2] != last_name:
                return None
            self.is_asking = True   # a finder may ask the others
            try:
                for finder in sys.meta_path:
                    find = getattr(finder, "find_spec", None)
                    spec = find(name, path, target) if find is not None and finder is not self else None
                    if spec is not None:
                        break
                else:
                    return None
            finally:
                self.is_asking = False
            if type(spec.loader) is source_loader and spec.origin \
                    and os.path.normcase(os.path.realpath(spec.origin)) == wanted:
                spec.loader = MutantLoader(name, spec.origin)
                return spec
            return None   # the finder that knows it answers again
    sys.meta_path.insert(0, MutantFinder())


# ---- limits ----
def limit_memory(size):
    """Whether this process and those it starts get no more. Linux: its data; Windows: a job object. Other systems have no limit that holds."""
    if sys.platform.startswith("linux"):
        import resource
        soft, hard = resource.getrlimit(resource.RLIMIT_DATA)
        limits = [size] + [value for value in (soft, hard) if value != resource.RLIM_INFINITY]
        resource.setrlimit(resource.RLIMIT_DATA, (min(limits), hard))
        return True
    return os.name == "nt" and limit_windows(size)


JOBS = []   # the handle lives as long as the process
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
JOB_OBJECT_LIMIT_PROCESS_MEMORY, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x100, 0x2000


def job_limits(size):
    import ctypes

    class BasicLimits(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64), ("LimitFlags", ctypes.c_uint32),
                    ("MinimumWorkingSetSize", ctypes.c_size_t), ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", ctypes.c_uint32),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", ctypes.c_uint32), ("SchedulingClass", ctypes.c_uint32)]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", BasicLimits), ("IoInfo", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]
    limits = ExtendedLimits()
    limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_PROCESS_MEMORY | JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    limits.ProcessMemoryLimit = size
    return limits


def limit_windows(size):
    """The job ends with this process, and what the tests started ends with the job."""
    import ctypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = ctypes.c_void_p
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
    kernel.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    kernel.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        return False
    JOBS.append(job)
    limits = job_limits(size)
    return bool(kernel.SetInformationJobObject(job, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits), ctypes.sizeof(limits))
                and kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess()))


def end_with_starter():
    """Linux: this process is ended when the one that started it is gone."""
    if sys.platform.startswith("linux"):
        try:
            import ctypes
            ctypes.CDLL(None).prctl(1, 9)   # PR_SET_PDEATHSIG, SIGKILL
        except (OSError, AttributeError, ImportError):
            pass


# ---- what the tests do outside of their process ----
class RealNetworkCall(ConnectionRefusedError):
    """For the code under test: as without a network."""


LOCAL_NAMES = (".localhost", ".localdomain", ".local", ".internal", ".test", ".invalid", ".example", ".lan", ".home.arpa")


def is_outside(host):
    """An address of the internet; names without a dot and the reserved ones belong to this machine or its network."""
    if isinstance(host, (bytes, bytearray)):
        host = bytes(host).decode("ascii", "replace")
    if not isinstance(host, str) or not host:
        return False
    host = host.lower().strip("[].")
    try:
        return ipaddress.ip_address(host.split("%")[0]).is_global
    except ValueError:
        return "." in host and not host.endswith(LOCAL_NAMES)


def is_this_machine(host):
    return isinstance(host, str) and (host in ("localhost", "::1", "", "0.0.0.0", "::") or host.startswith("127."))


# compiled packages that compute, or read and write through Python only. Of any other nobody can say what it does to files and servers
HARMLESS = frozenset("""coverage yaml _yaml pywatchman wcwidth _rcssmin _rjsmin markupsafe greenlet PIL numpy orjson ujson simplejson msgpack pydantic_core cryptography _cffi_backend bcrypt
_argon2_cffi_bindings nacl charset_normalizer chardet tomli multidict yarl frozenlist propcache aiohttp httptools websockets wrapt regex rpds
tree_sitter tree_sitter_python tree_sitter_javascript tree_sitter_typescript zstandard brotli _brotli brotlicffi _ukkonen msgspec hypothesis backports.zstd google sqlalchemy jiter tiktoken Levenshtein rapidfuzz
asgiref mypyc _time_machine time_machine bitarray blake3 xxhash mmh3 immutables lazy_object_proxy zope kiwisolver
bson pymongo pvectorc snowflake editdistance pandas shapely fastavro cwcwidth hiredis maxminddb tornado nh3 mjml librt libcst watchfiles Crypto""".split()
                     + ["psutil"] * (os.name != "nt"))   # there its compiled part stops processes itself, elsewhere os.kill does and is seen
DJANGO_DRIVERS = {"psycopg2": "psycopg2", "psycopg_binary": "psycopg", "psycopg_c": "psycopg", "MySQLdb": "MySQLdb"}   # compiled part: package; see Drivers
LOADS_ITS_OWN = ("Crypto", "trio")   # their Python code opens libraries whose names stand in it: those of the package, those of Windows
WRITING = os.O_WRONLY | os.O_RDWR | os.O_TRUNC | os.O_CREAT
REAL, NORMAL, JOIN, SPLIT, HERE = os.path.realpath, os.path.normcase, os.path.join, os.path.split, os.getcwd
KIND, NAME, PEER = _socket.socket.type.__get__, _socket.socket.getsockname, _socket.socket.getpeername
IS_FILE, IS_FOLDER, EXISTS, READ_LINK = os.path.isfile, os.path.isdir, os.path.lexists, getattr(os, "readlink", None)
# event: [(position of the path, position of the open folder it belongs to)]. The first ones change the name itself, not what a link of it leads to
NAME_CHANGES = {"os.remove": [(0, 1)], "os.rmdir": [(0, 1)], "os.mkdir": [(0, 2)], "os.rename": [(0, 2), (1, 3)], "os.link": [(0, 2), (1, 3)],
                "os.symlink": [(1, 2)], "shutil.rmtree": [(0, 1)], "_winapi.CreateJunction": [(1, 9)]}
FILE_CHANGES = {"os.truncate": [(0, 9)], "os.chmod": [(0, 2)], "os.chown": [(0, 3)], "os.utime": [(0, 3)], "os.chflags": [(0, 9)], "os.lchflags": [(0, 9)],
                "os.setxattr": [(0, 9)], "os.removexattr": [(0, 9)]}
PRETENDED = {"os.chmod", "os.chown", "os.utime"}   # done by name only under the limit: DONE_NOTHING in kernel.py
UNDER_LIMIT = ", which the kernel refuses where a compiled library may go past this guard"
STARTS = {"os.fork", "os.forkpty", "os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.startfile", "os.startfile/2", "pty.spawn", "_winapi.CreateProcess"}
REGISTRY = {"winreg.SetValue", "winreg.DeleteKey", "winreg.DeleteValue", "winreg.CreateKey", "winreg.LoadKey"}


def place_of(path):
    return REAL(path if os.path.isabs(path) else JOIN(HERE(), path))   # the folder of the process may be gone


def entry_of(path):
    """The name itself, not what a link of that name leads to."""
    folder, name = SPLIT(path.rstrip(os.sep))
    return JOIN(place_of(folder or "."), name) if name not in ("", ".", "..") else place_of(path)


def in_folder(path, folder):
    """The path as a system call sees it that names an open folder beside it."""
    path = os.fsdecode(path)
    if not isinstance(folder, int) or folder < 0 or os.path.isabs(path):
        return path
    try:
        return JOIN(READ_LINK("/proc/self/fd/{}".format(folder)), path)
    except OSError:
        return JOIN(fcntl.fcntl(folder, fcntl.F_GETPATH, bytes(1024)).rstrip(b"\0").decode(), path)   # macOS


def at(arguments, position):
    return arguments[position] if len(arguments) > position else -1


def is_adding(mode):
    return isinstance(mode, str) and "a" in mode and not set(mode) - set("abt+")


def is_datagram(connection):
    return int(KIND(connection)) & 15 == 2


ANEW = "a driver of a database loaded anew, which then does not ask here"


class NoEvents:
    """Calls that change something without an event of their own: they are replaced by ones that ask the watch first."""

    def __init__(self, watch):
        self.watch, self.placed = watch, {}
        import _signal
        import signal
        import socket
        for name in ("send", "sendall", "sendmsg"):
            if hasattr(socket.socket, name):
                setattr(socket.socket, name, self.sending(getattr(socket.socket, name)))
        self.os, self.has_seen_psutil = SHARED["os"], False
        for name in ("mkfifo", "mknod"):
            if hasattr(os, name):
                self.put(name, self.making(getattr(os, name)))
        if hasattr(signal, "pidfd_send_signal"):
            signal.pidfd_send_signal = self.refusing("a signal to another process")
            self.place(_signal, "pidfd_send_signal", signal.pidfd_send_signal)
        if self.os.open in self.os.supports_dir_fd:
            self.put("open", self.opening(self.os.open))
            self.os.supports_dir_fd.add(self.os.open)
        try:
            import _posixshmem
            self.look_at_shared_memory(_posixshmem)
        except ImportError:   # Windows
            pass
        self.look_at_helpers()
        if watch.is_limited:
            self.name_what_the_limit_refuses()
        self.look_at_sqlite()
        self.look_at_dbm()
        self.look_at_added_files()
        self.look_at_the_system()
        if os.name == "nt":
            self.look_at_windows()
        self.look_at_plain_sockets()
        self.look_at_new_loads()

    def place(self, module, name, function):
        """Into a compiled module: whatever is made of it later has the function too, also a copy of signal.py or of socket.py in the project."""
        setattr(module, name, function)
        self.placed.setdefault(self.origin(module), {})[name] = function

    @staticmethod
    def origin(module):
        """The file it came from, for one without a file its name in Python. A library may bring a compiled module of the same name (_sqlite3): that one
        stays as it is."""
        path, spec = getattr(module, "__file__", None), getattr(module, "__spec__", None)
        return os.path.normcase(os.path.realpath(path)) if path else getattr(spec, "name", module.__name__)

    def look_at_plain_sockets(self):
        import _socket
        import socket
        plain = _socket.socket

        class Kind(type):   # the sockets that are there already are of this kind too
            def __instancecheck__(cls, value):
                return isinstance(value, plain) if cls is kind else type.__instancecheck__(cls, value)

            def __subclasscheck__(cls, other):
                return issubclass(other, plain) if cls is kind else type.__subclasscheck__(cls, other)
        kind = Kind("socket", (plain,), {"__slots__": (), "__module__": "_socket", "__doc__": _socket.socket.__doc__,
                                                  **{name: vars(socket.socket)[name] for name in ("send", "sendall", "sendmsg") if name in vars(socket.socket)}})
        for name in ("socket", "SocketType"):
            self.place(_socket, name, kind)
        socket.SocketType = kind

    def look_at_new_loads(self):
        """A test may load a compiled module once more, which then is as Python made it."""
        import _imp

        def after(function):
            def run(module):
                if getattr(module, "__file__", None) in self.watch.driver_files:
                    self.watch.refuse(ANEW)
                found = function(module)
                for name, ours in self.placed.get(self.origin(module), {}).items():
                    if hasattr(module, name):
                        setattr(module, name, ours)
                return found
            return run
        for name in ("exec_builtin", "exec_dynamic"):
            if hasattr(_imp, name):
                setattr(_imp, name, after(getattr(_imp, name)))

    def put(self, name, function):
        """In place of a function of the system, which is there under two names."""
        setattr(self.os, name, function)
        self.place(SHARED[os.name], name, function)

    def look_at_added_files(self):
        """A file the plain run adds lines to (a log) stays as it is, the lines go to a file of this run: what is open for adding can also be cut."""
        import builtins
        import io

        class Open:   # an object, not a function: a class that keeps open as its attribute must not turn it into a method
            def __init__(self, watch, function):
                self.watch, self.function = watch, function
                functools.update_wrapper(self, function)

            def __call__(self, file, mode="r", *rest, **options):
                return self.function(self.watch.place_to_add(file) if is_adding(mode) else file, mode, *rest, **options)
        builtins.open = io.open = Open(self.watch, io.open)
        self.place(SHARED["_io"], "open", io.open)
        pathlib = sys.modules.get("pathlib")
        if hasattr(getattr(pathlib, "_NormalAccessor", None), "open"):   # Python 3.10
            pathlib._NormalAccessor.open = staticmethod(io.open)
        open_low = self.os.open

        @functools.wraps(open_low)
        def checked(path, flags, *rest, **options):
            if flags & os.O_APPEND and not flags & os.O_TRUNC and options.get("dir_fd") is None:
                path = self.watch.place_to_add(path)
            return open_low(path, flags, *rest, **options)
        if open_low in self.os.supports_dir_fd:
            self.os.supports_dir_fd.add(checked)
        self.put("open", checked)

    def look_at_the_system(self):
        """The log of the system, other processes, and a second interpreter in this one, which has no guard."""
        try:
            import syslog
            self.place(syslog, "syslog", self.refusing("a line in the log of the system"))
        except ImportError:   # Windows
            pass
        if hasattr(os, "setpriority"):
            change = os.setpriority

            def checked(which, who, priority):
                if which != os.PRIO_PROCESS or who not in (0, self.watch.process):
                    self.watch.refuse("a change of another process")
                return change(which, who, priority)
            self.put("setpriority", checked)
        for name in ("sched_setaffinity", "sched_setscheduler", "sched_setparam", "setpgid"):
            if hasattr(os, name):
                self.put(name, self.of_this_process(getattr(os, name)))
        for name in ("_xxsubinterpreters", "_interpreters"):
            try:
                self.place(importlib.import_module(name), "create", self.refusing("another interpreter"))
            except ImportError:
                continue

    def of_this_process(self, function):
        """The number of a process comes first."""
        @functools.wraps(function)
        def checked(process, *arguments, **options):
            if process not in (0, self.watch.process):
                self.watch.refuse("a change of another process")
            return function(process, *arguments, **options)
        return checked

    def look_at_psutil(self):
        """Its compiled part changes the priority, the processors and the limits of any process."""
        self.has_seen_psutil = True
        for module in [module for name, module in list(sys.modules.items()) if name.startswith("psutil._psutil_")]:
            for name in dir(module):
                if name.endswith("_set") or name in ("setpriority", "linux_prlimit"):
                    self.place(module, name, self.of_this_process(getattr(module, name)))

    def sending(self, send):
        @functools.wraps(send)
        def checked(connection, *arguments, **options):
            if is_datagram(connection):   # one that is connected sends without an event
                try:
                    peer = PEER(connection)
                except OSError:   # not connected: the event of sendto and sendmsg tells the address
                    peer = None
                if peer:   # the other end of a socketpair has no name
                    self.watch.reach(peer)
            return send(connection, *arguments, **options)
        return checked

    def making(self, function):
        @functools.wraps(function)
        def checked(*arguments, **options):
            self.watch.change(arguments[0] if arguments else options["path"], options.get("dir_fd"), is_name=True)
            return function(*arguments, **options)
        return checked

    def refusing(self, what):
        def checked(*_arguments, **_options):
            self.watch.refuse(what)
        return checked

    def of_a_file(self, function):
        look = self.os.stat

        @functools.wraps(function)
        def checked(path, *arguments, **options):
            look(path, **{name: value for name, value in options.items() if name in ("dir_fd", "follow_symlinks") and not isinstance(path, int)})
            return function(path, *arguments, **options)
        for known in (self.os.supports_dir_fd, self.os.supports_fd, self.os.supports_follow_symlinks):   # shutil asks these
            if function in known:
                known.add(checked)
        return checked

    def opening(self, function):
        @functools.wraps(function)
        def checked(path, flags, mode=0o777, *, dir_fd=None):   # the event does not name the folder
            if dir_fd is not None and flags & WRITING:
                self.watch.change(path, dir_fd)
            return function(path, flags, mode) if dir_fd is None else function(path, flags, mode, dir_fd=dir_fd)
        return checked

    def name_what_the_limit_refuses(self):
        """These fail under kernel.py, and here it is known in which test."""
        import socket
        for name in ("chmod", "chown", "utime"):   # the kernel does not look whether the file is there; Path.touch makes it only after an error
            self.put(name, self.of_a_file(getattr(self.os, name)))
        if hasattr(socket.socket, "sendmsg"):
            socket.socket.sendmsg = self.refusing("sendmsg" + UNDER_LIMIT)
        try:
            import multiprocessing.synchronize
            multiprocessing.synchronize.SemLock.__init__ = self.refusing("a lock between processes" + UNDER_LIMIT)
            import _posixshmem
            self.place(_posixshmem, "shm_open", self.refusing("shared memory" + UNDER_LIMIT))
        except ImportError:
            pass

    def look_at_shared_memory(self, module):
        """Only the pieces this process made may be written to and removed."""
        make, remove = module.shm_open, module.shm_unlink

        def checked_open(path, flags, *arguments, **options):
            if flags & os.O_CREAT and flags & os.O_EXCL:
                found = make(path, flags, *arguments, **options)
                self.watch.own_memory.add("/dev/shm/" + path.strip("/"))
                return found
            if flags & (WRITING | os.O_RDWR) and "/dev/shm/" + path.strip("/") not in self.watch.own_memory:
                self.watch.refuse("a change of the shared memory " + path)
            return make(path, flags, *arguments, **options)

        def checked_remove(path):
            if "/dev/shm/" + path.strip("/") not in self.watch.own_memory:
                self.watch.refuse("the removal of the shared memory " + path)
            return remove(path)
        self.place(module, "shm_open", checked_open)
        self.place(module, "shm_unlink", checked_remove)

    def look_at_helpers(self):
        """The helper processes of multiprocessing start without an event."""
        try:
            import _posixsubprocess
        except ImportError:   # Windows
            return
        start = _posixsubprocess.fork_exec

        def checked(command, *rest):
            # the one that only counts shared memory does no harm
            if not any(str(word).startswith("from multiprocessing.resource_tracker import main") for word in command):
                self.watch.refuse("the start of another process")
            return start(command, *rest)
        self.place(_posixsubprocess, "fork_exec", checked)

    def look_at_sqlite(self):
        """ATTACH and VACUUM INTO open one more file."""
        try:
            import sqlite3
        except ImportError:
            return
        connect, self.watch.checked_sqlite = sqlite3.connect, threading.local()

        def authorize(is_address, action, name, *_rest):
            try:
                if action == 24 and name is None:   # SQLITE_ATTACH of a parameter: SQLite does not tell the name
                    self.watch.refuse("ATTACH of a database whose name is not in the text of the SQL")
                if action == 24 and name:
                    (self.watch.open_sqlite if is_address else self.watch.change)(name)
            except OSError:
                return 1   # SQLITE_DENY
            return 0

        @functools.wraps(connect)
        def checked(*arguments, **options):
            path, is_address = arguments[0] if arguments else options.get("database", ""), bool(arguments[7] if len(arguments) > 7 else options.get("uri"))
            if isinstance(path, (str, bytes)) and os.fsdecode(path).startswith("file:") and not is_address:
                self.watch.change(path)   # not an address: a file of that name
            self.watch.checked_sqlite.runs = True
            try:
                connection = connect(*arguments, **options)
            finally:
                self.watch.checked_sqlite.runs = False
            if hasattr(connection, "set_authorizer"):
                connection.set_authorizer(functools.partial(authorize, is_address))
            return connection
        sqlite3.connect = sqlite3.dbapi2.connect = checked
        import _sqlite3
        self.place(_sqlite3, "connect", checked)

    def look_at_dbm(self):
        import importlib
        for name in ("_dbm", "_gdbm", "dbm.ndbm", "dbm.gnu"):
            try:
                module = importlib.import_module(name)
            except ImportError:
                continue

            def checked(path, flag="r", *rest, open_file=module.open):
                if not str(flag).startswith("r"):
                    self.watch.change(path)
                return open_file(path, flag, *rest)
            self.place(module, "open", checked)

    def look_at_windows(self):
        import _winapi
        copy = getattr(_winapi, "CopyFile2", None)
        if copy is not None:   # shutil.copy2 since Python 3.12
            def checked(source, target, *arguments, **options):
                self.watch.change(target)
                return copy(source, target, *arguments, **options)
            self.place(_winapi, "CopyFile2", checked)
        import asyncio.windows_events
        self.look_at_proactor(asyncio.windows_events.IocpProactor)

    def look_at_proactor(self, proactor):
        """This event loop connects without the event of socket."""
        connect, send = proactor.connect, getattr(proactor, "sendto", None)

        def checked_connect(loop, connection, address):
            self.watch.reach(address)
            return connect(loop, connection, address)
        proactor.connect = checked_connect
        if send is not None:
            def checked_send(loop, connection, data, flags=0, addr=None):
                if addr is not None:
                    self.watch.reach(addr)
                return send(loop, connection, data, flags, addr)
            proactor.sendto = checked_send


def load_beside(name):
    """A module of the guard beside this file: this folder is not on sys.path, its modules are not modules of the project."""
    return OWN.load("review_checks_" + name, os.path.join(os.path.dirname(os.path.abspath(__file__)), name + ".py"))


class Drivers:
    """The compiled drivers of databases connect without an event. So they are loaded before the tests, and their calls ask first: see databases.py."""

    def __init__(self, watch, packages):
        import importlib
        self.guard = load_beside("databases")
        self.guard.use(watch)
        looks = {"psycopg2": self.guard._watch_psycopg2, "psycopg": self.guard._watch_psycopg, "MySQLdb": self.guard._watch_mysqlclient}
        for package in packages:
            before = set(sys.modules)
            try:
                looks[DJANGO_DRIVERS[package]](importlib.import_module(DJANGO_DRIVERS[package]))
                watch.may_load.add(package)
                watch.driver_files.update(module.__file__ for name, module in list(sys.modules.items()) if name.partition(".")[0] in (package, DJANGO_DRIVERS[package]) and getattr(module, "__file__", None))
            except (ImportError, AttributeError, TypeError):   # another version than known here: nobody may import it, Python keeps compiled code loaded
                for name in {package, DJANGO_DRIVERS[package]} | {name for name in set(sys.modules) - before if name.partition(".")[0] in (package, DJANGO_DRIVERS[package])}:
                    sys.modules[name] = None
                watch.tell("refused", "the library {}: this version is not known, so nobody can see what it does".format(DJANGO_DRIVERS[package]))


class Watch:
    """What the tests do outside of their process.

    The plain run is not held up, but for the internet: it does what the tests of the project always do. A run with a fault, and the runs without
    one that prepare it, are guarded: a fault goes where the code guards itself (`if not dry_run`). So everything that lasts longer than the
    process is refused before it happens: a change of files outside the temporary folder, another program, a server that is not of this
    process. A test that needs one of them fails there and judges no fault. A line added to a file the plain run adds to goes to a file of this run."""

    def __init__(self, results, job):
        import multiprocessing.process
        import tempfile
        self.results, self.is_network_allowed, self.is_guard = results, job["network"], job["guard"]
        self.appended = set(job["appended"])
        self.may_load = set(HARMLESS) | {"lxml"}.intersection(job["may_load"])   # see Project.names_lxml
        self.root, self.temporary = os.path.realpath(job["root"]), os.path.realpath(tempfile.gettempdir())
        self.own_database, self.database_key, self.database_files, self.servers = job["database"], job["database_key"], job["database_files"], job["servers"]
        self.target = os.path.realpath(job["mutant"]["target"]) if job.get("mutant") else ""
        self.known_sql = job.get("known_sql")   # None: SQL the server puts together may run and is told; else only what is in it
        self.told, self.process, self.sockets, self.checked_sqlite = set(), os.getpid(), [], None
        self.is_limited = bool(job.get("limit"))   # the kernel holds this process: see kernel.py
        self.running = ""   # the test, not from the environment where pytest names it: a test may have cleared that
        self.own_memory, self.added = set(), {}
        self.mutant_code, self.driver_files = None, set()
        start = multiprocessing.process.BaseProcess.start

        def tell_and_start(process):   # a function, not a method of this class: it must get the process
            self.tell("starts_python", True)
            if self.is_guard:
                self.refuse("the start of another Python")
            return start(process)
        multiprocessing.process.BaseProcess.start = tell_and_start
        self.home, self.own_folder = place_of(os.path.expanduser("~")), SPLIT(place_of(job["results"]))[0]
        try:
            import ctypes.util   # noqa: F401 the import itself opens the C library (that of ctypes.util since Python 3.14), which counts as use of it later on
        except ImportError:
            pass
        if self.is_guard:
            self.no_events = NoEvents(self)
            self.databases = Drivers(self, [package for package in job["may_load"] if package in DJANGO_DRIVERS]).guard
        else:
            self.databases = load_beside("databases")
            self.databases.use(self)

    def current_test(self):
        return self.running

    def tell(self, kind, value):
        if (kind, value, self.current_test()) not in self.told:
            self.results.tell(**{kind: value, "test": self.current_test()})
            self.told.add((kind, value, self.current_test()))   # afterwards: a signal may come in between, and twice is better than never

    def see_unclear(self, text, begins):
        """SQL the server puts together itself: nobody can read here what it will be, but the same text ran in a run that harms nobody."""
        sign = hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:16]
        if self.known_sql is None:
            self.tell("unclear_sql", sign)
        elif sign not in self.known_sql:
            self.refuse("SQL the server puts together itself, with a text the tests do not run otherwise: " + begins)

    def refuse(self, what):
        self.tell("refused", what)
        if what.endswith(UNDER_LIMIT):   # the test may catch it and go on: nobody sees what would have come after it
            self.tell("pretended", what[:-len(UNDER_LIMIT)])
        raise RefusedByGuard("raccode: {}: {}".format("refused in a run that tries faults" if self.is_guard else "no run of the tests may do this", what))

    def hook(self, event, arguments):
        try:
            self.look_at(event, arguments)
        except (OSError, ValueError, RecursionError, MemoryError):   # a refusal; or a path no call can use, which fails there in the same way
            raise
        except Exception as error:
            if not self.is_guard or is_of_a_signal(error):   # what was asked for does not happen in either case
                raise
            self.refuse("what this guard could not judge itself, {} ({}: {})".format(event, type(error).__name__, error))

    def look_at(self, event, arguments):
        if not self.is_guard and os.getpid() != self.process:
            return
        if event == "open":
            path, mode, flags = arguments
            is_changing = any(sign in mode for sign in "awx+") if isinstance(mode, str) else bool((flags or 0) & WRITING)
            if is_changing and not (isinstance(path, (str, bytes)) and IS_FOLDER(path)):   # a folder: a file without a name in it (O_TMPFILE)
                if not isinstance(path, int):   # an open file was looked at when it was opened
                    self.change(path, is_append=is_adding(mode) or bool((flags or 0) & os.O_APPEND and not (flags or 0) & os.O_TRUNC))
        elif event in NAME_CHANGES or event in FILE_CHANGES:
            if self.is_limited and event in PRETENDED:
                self.tell("pretended", event)
            if event == "os.mkdir" and IS_FOLDER(in_folder(arguments[0], at(arguments, 2))):
                return
            for position, folder in NAME_CHANGES.get(event) or FILE_CHANGES[event]:
                self.change(arguments[position], at(arguments, folder), is_name=event in NAME_CHANGES)
        elif event == "sqlite3.connect":
            self.open_sqlite(arguments[0])
        elif event == "sqlite3.connect/handle" and self.is_guard:
            if not getattr(self.checked_sqlite, "runs", False):
                self.refuse("sqlite3.Connection without sqlite3.connect: nobody sees what it attaches")
        elif event in REGISTRY and self.is_guard:
            self.refuse("a change of the Windows registry")
        elif event == "subprocess.Popen":
            self.start(arguments)
        elif event in STARTS:
            self.tell("starts_python", True)
            if self.is_guard:
                self.refuse("the start of another process")
        elif event == "resource.prlimit" and self.is_guard and arguments[0] not in (0, self.process):
            self.refuse("a change of another process")
        elif event == "sys.remote_exec" and self.is_guard:
            self.refuse("code in another process")
        elif event == "fcntl.ioctl" and self.is_guard and arguments[1] == 0x5412:   # TIOCSTI: as if a person had typed it
            self.refuse("input into a terminal")
        elif event in ("os.kill", "os.killpg") and self.is_guard and arguments[0] != self.process:
            self.refuse("a signal to another process")
        elif event == "import" and arguments[0] == "_tkinter" and self.is_guard:   # it may be built into Python, without a file
            self.refuse("Tcl, which can go past this guard")
        elif event == "import" and arguments[1]:
            self.load(arguments[0], arguments[1])
        elif event == "ctypes.dlopen" and arguments[0]:
            self.load(os.path.basename(str(arguments[0])), str(arguments[0]))
        elif event == "ctypes.dlopen":   # CDLL(None): every function of the C library
            self.use_library("ctypes")
        elif event == "exec" and getattr(arguments[0], "co_name", "") == "<module>":
            code = arguments[0]
            if code.co_filename in self.driver_files:
                self.refuse(ANEW)
            if code.co_filename.replace(os.sep, "/").endswith("cffi/api.py") or opens_libraries(code) and package_of(code.co_filename) not in LOADS_ITS_OWN \
                    and not is_of_python(code.co_filename):   # any library by its name
                self.use_library("cffi")
            elif self.target and code is not self.mutant_code and os.path.realpath(code.co_filename) == self.target:
                self.tell("other_way", True)
        elif event == "socket.bind":
            if self.is_guard and isinstance(arguments[1], (str, bytes)) and os.fsdecode(arguments[1])[:1] not in ("", "\0"):   # it makes a file
                self.change(arguments[1], is_name=True)
            self.sockets.append(arguments[0])
        elif event in ("socket.getaddrinfo", "socket.gethostbyname", "socket.connect", "socket.sendto", "socket.sendmsg"):
            self.connect(event, arguments)

    def place_to_add(self, path):
        """Where the lines go that the test adds to this file."""
        if isinstance(path, int) or not self.appended:
            return path
        place = place_of(os.fsdecode(path))
        if place not in self.appended:
            return path
        return self.added.setdefault(place, JOIN(self.own_folder, "added-{}".format(len(self.added))))

    def change(self, path, folder=-1, is_name=False, is_append=False):
        if isinstance(path, int):   # an open file, perhaps opened only to be read
            path = in_folder("", path).rstrip("/") if os.name != "nt" else ""
            if not os.path.isabs(path):   # a pipe, a socket
                return
        path = in_folder(path, folder)
        path = entry_of(path) if is_name else place_of(path)
        if is_append and not self.is_guard and not path.startswith(self.own_folder + os.sep):   # not the file this row goes to
            self.tell("appends", path)
        if not self.is_guard:
            return
        is_kept = NORMAL(path + os.sep).startswith((NORMAL(self.root) + os.sep, NORMAL(self.home) + os.sep))
        name = SPLIT(path)[1]
        if path in self.own_memory or path.startswith(self.own_folder + os.sep) or not is_kept and path.startswith(self.temporary + os.sep) or self.own_database in name or \
                path.startswith("/dev/") and EXISTS(path) and not IS_FILE(path) and not IS_FOLDER(path):   # a device
            return
        self.refuse("a change of " + path)

    def open_sqlite(self, path):
        """The file behind a name or an address (file:...) of SQLite; nothing for a database in memory or one that is only read."""
        path = os.fsdecode(path)
        if path.startswith("file:"):
            parts = urllib.parse.urlsplit(path)
            if [value for name, value in urllib.parse.parse_qsl(parts.query) if name == "mode"] in (["memory"], ["ro"]):
                return
            path = urllib.parse.unquote(parts.path)
            path = path[1:] if path[:1] == "/" and path[2:3] == ":" else path   # /C:/...
        if path not in ("", ":memory:"):
            self.change(path)

    def start(self, arguments):
        command = arguments[1]
        words = [command] if isinstance(command, (str, bytes, os.PathLike)) else list(command)[:4]
        words = [os.fsdecode(word) for word in [arguments[0]] + words if isinstance(word, (str, bytes, os.PathLike))]
        names = [os.path.basename(word).lower() for word in words]
        if any("python" in name or name in ("py", "py.exe") for name in names):
            self.tell("starts_python", True)
        if self.is_guard:
            self.refuse("the start of " + (names[0] if names else "a program"))

    def load(self, name, path):
        """A compiled library from outside of the standard library: it opens files and connections past the events seen here."""
        file = os.path.basename(path).lower()
        if not file.endswith((".pyd", ".dll", ".dylib")) and ".so" not in file or is_of_python(path):
            return
        package = package_of(path) or name.partition(".")[0]
        if package == "backports":   # one folder for libraries of many authors
            package = ".".join([package, *os.path.realpath(path).replace(os.sep, "/").rpartition("-packages/backports/")[2].split("/")[:1]])
        if not package.endswith("__mypyc"):   # Python code compiled by mypyc calls the same functions as before
            self.use_library(package)

    def use_library(self, package):
        if package not in self.may_load and not self.is_limited:
            self.tell("library", package)
            if self.is_guard:
                self.refuse("the library {}, which can go past this guard".format(package))

    def is_own_server(self, address):
        for sock in self.sockets:
            try:
                own = NAME(sock)
            except (OSError, ValueError):   # closed
                continue
            if own == address or isinstance(own, tuple) and isinstance(address, tuple) and own[1] == address[1] and (
                    is_same_place(own[0], address[0])):
                return True
        return False

    def connect(self, event, arguments):
        is_socket = event in ("socket.connect", "socket.sendto", "socket.sendmsg")
        address = arguments[1] if is_socket else None
        if is_socket and address is None:   # sendmsg on a connected socket: see NoEvents
            return
        is_udp_connect = event == "socket.connect" and is_datagram(arguments[0])   # sends nothing: how a program learns its own address
        host = address[0] if isinstance(address, tuple) else arguments[0] if not is_socket else None
        if not self.is_network_allowed and not is_udp_connect and is_outside(host):
            self.tell("network", str(host))
            raise RealNetworkCall("a call to {} was cancelled: tests run without the internet here (tests-network)".format(host))
        if self.is_limited and is_socket:
            self.refuse("a connection, also to a server the test started" + UNDER_LIMIT)
        if self.is_guard and is_socket and not is_udp_connect:
            self.reach(address)
        if is_socket and is_datagram(arguments[0]):
            self.sockets.append(arguments[0])   # it has a port now, where the answer goes

    def reach(self, address):
        if not self.is_own_server(address):
            self.tell("refused", "a connection to {}".format(address))
            raise RealNetworkCall("raccode: refused in a run that tries faults: a connection to {}".format(address))


def is_same_place(own, host):
    """Another program may have the same port at another address of this machine; a server at one of `everywhere` answers at each of them."""
    everywhere = ("", "0.0.0.0", "::")
    return own == host or is_this_machine(host) and (own in everywhere or host in ("localhost", *everywhere) and own in ("127.0.0.1", "::1"))


class RefusedByGuard(PermissionError):
    """For the code under test: as without the right to do it."""


LIBRARY = tuple(os.path.normcase(os.path.realpath(place)) + os.sep for place in (
    sysconfig.get_path("platstdlib"), sysconfig.get_path("stdlib"), os.path.join(sys.base_prefix, "DLLs")))


def is_of_python(path):
    folder = os.path.normcase(os.path.realpath(path))
    if "site-packages" in folder or "dist-packages" in folder:
        return False
    return folder.startswith(LIBRARY)


def opens_libraries(code):
    """Python code that takes the backend of cffi itself, as a file made by cffi does, or calls dlopen of any object. A compiled package that brings the backend
    for its own functions (cryptography) has no such code. Not seen: a name written as text (getattr, importlib.import_module)."""
    return not {"_cffi_backend", "dlopen"}.isdisjoint(code.co_names) or any(opens_libraries(part) for part in code.co_consts if isinstance(part, type(code)))


def package_of(path):
    """site-packages/<package>/..., or the name of a module that stands alone."""
    parts = os.path.realpath(path).replace(os.sep, "/").split("/")
    for place in ("site-packages", "dist-packages"):
        if place in parts[:-1]:
            return parts[parts.index(place) + 1].partition(".")[0]
    return ""


# ---- databases ----
class RealDatabases:
    """Ends the process before the first query goes to a database that is not a test one: a project may turn the making of test databases off
    (its own django_db_setup), or bring Django up without them."""

    def __init__(self, results, watch):
        self.results, self.watch, self.names, self.makes_them = results, watch, None, None

    @property
    def is_making(self):
        """While Django makes the test databases or removes them, and only for the thread that does it."""
        return self.makes_them == threading.get_ident()

    @is_making.setter
    def is_making(self, value):
        self.makes_them = threading.get_ident() if value else None

    def watch_making(self):
        try:
            from django.db.backends.base.creation import BaseDatabaseCreation
        except ImportError:   # something of the tests stands in for Django
            return
        self.watch.databases._watch_django()
        create = BaseDatabaseCreation.create_test_db

        @functools.wraps(create)
        def create_test_db(creation, *arguments, **options):
            self.remember()
            was_making, self.is_making = self.is_making, True
            try:
                return create(creation, *arguments, **options)
            finally:
                self.is_making = was_making
        BaseDatabaseCreation.create_test_db = create_test_db

    def remember(self):
        """Before the test databases are made: those write their names over these."""
        if self.names is not None or "django.conf" not in sys.modules or "django" not in sys.modules:
            return
        try:
            from django.conf import settings
            from django.db.backends.signals import connection_created
            if not settings.configured:
                return
            self.names = {alias: str(database.get("NAME") or "") for alias, database in settings.DATABASES.items()}
        except Exception:   # not configured: this is no Django project
            return
        connection_created.connect(self.look, weak=False)
        if self.watch.is_guard:
            self.look_before_connecting()

    def look_before_connecting(self):
        """In a run with a fault only the databases this run made: neither another alias, nor another name under the same one."""
        from django.db.backends.base.base import NO_DB_ALIAS, BaseDatabaseWrapper
        connect, guard = BaseDatabaseWrapper.connect, self.watch.databases

        @functools.wraps(connect)
        def checked(connection):
            name = str(connection.settings_dict.get("NAME") or "")
            # sqlite: see open_sqlite
            if connection.vendor != "sqlite" and self.watch.own_database not in name and not (guard._is_making() and connection.alias == NO_DB_ALIAS):
                self.watch.refuse("a connection to the database {!r}, which is not of this run".format(name))
            return connect(connection)
        BaseDatabaseWrapper.connect = checked
        if self.watch.servers is None:   # no fault yet: what else is there
            guard.look()

    def look(self, connection, **_others):
        name = str(connection.settings_dict.get("NAME") or "")
        if not self.is_making and name and name == self.names.get(connection.alias) and ":memory:" not in name and "mode=memory" not in name:
            self.results.tell(real_database=name)
            os._exit(70)

    def look_at_open_ones(self):
        if self.names is None:
            return
        from django.db import connections
        for alias in connections:
            if connections[alias].connection is not None:
                self.look(connections[alias])


def use_own_cache_keys(prefix):
    if "django" not in sys.modules:
        return
    try:
        from django.conf import settings
        from django.test.utils import override_settings
        caches = settings.CACHES
    except Exception:   # not configured: this is no Django project
        return
    override_settings(CACHES={alias: dict(options, KEY_PREFIX=prefix + str(options.get("KEY_PREFIX", ""))) for alias, options in caches.items()}).enable()


# ---- pytest ----
def value_sign(value, depth=0):
    """What kind of case a value is: 5 and 7 are one, 0 and -1 are not; "ab" and "cd" are one, "" and "a-b" are not."""
    if value is None or isinstance(value, bool):
        return repr(value)
    if isinstance(value, int):
        return "int {}".format(value if -1 <= value <= 1 else "+" if value > 0 else "-")
    if isinstance(value, float):
        return "float {}".format(value if value != value or value in (0, float("inf"), float("-inf")) else ("+" if value > 0 else "-") + str(value == int(value)))
    if isinstance(value, (str, bytes)):
        text = value if isinstance(value, str) else value.decode("latin-1")
        signs = {"a" if sign.islower() else "A" if sign.isupper() else "0" if sign.isdigit() else sign for sign in text[:2000]}
        return "{} {} {}".format(type(value).__name__, "1" if len(text) == 1 else "+" if text else "", "".join(sorted(signs)))
    if depth > 3:
        return type(value).__name__
    if isinstance(value, dict):
        return "dict " + repr(sorted((repr(key), value_sign(item, depth + 1)) for key, item in list(value.items())[:50]))
    if isinstance(value, (list, tuple, set, frozenset)):
        return "{} {} {}".format(type(value).__name__, min(len(value), 2), sorted({value_sign(item, depth + 1) for item in list(value)[:50]}))
    name = getattr(value, "__qualname__", None)
    return name if isinstance(name, str) else object_sign(value)


def object_sign(value):
    """repr without the address: two objects that look alike."""
    try:
        text = re.sub(r"0x[0-9a-fA-F]+", "", repr(value))[:500]
    except Exception:
        text = ""
    return "{} {}".format(type(value).__name__, text)


# where a run leaves its reports, by the names of the options: those of a run with a fault are no reports of the project
REPORTS = {"xmlpath": None, "htmlpath": None, "allure_report_dir": None, "json_report": False, "json_report_file": None, "report_log": None, "log_file": None}


def fixtures_of(item):
    """Where the fixtures of a test are defined: one name may mean another one in each folder or class."""
    found = set()
    for name, definitions in getattr(getattr(item, "_fixtureinfo", None), "name2fixturedefs", {}).items():
        code = getattr(definitions[-1].func, "__code__", None) if definitions else None
        if code is not None and os.path.basename(os.path.dirname(code.co_filename)) != "_pytest" and not name.startswith("_"):
            found.add("{} {}:{}".format(name, code.co_filename, code.co_firstlineno))
    return sorted(found)


def atoms_of(value, depth=0):
    """The texts and numbers in a value of parametrize."""
    if isinstance(value, (str, bytes)):
        return [value[:200] if isinstance(value, str) else repr(value[:200])]
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return [value if value == value else "nan"]
    if depth < 4 and isinstance(value, dict):
        return [atom for pair in list(value.items())[:50] for part in pair for atom in atoms_of(part, depth + 1)]
    if depth < 4 and isinstance(value, (list, tuple, set, frozenset)):
        return [atom for part in list(value)[:50] for atom in atoms_of(part, depth + 1)]
    inner = getattr(value, "value", None)   # a member of an Enum
    return atoms_of(inner, depth + 1) if depth < 4 and isinstance(inner, (str, int, float)) else []


def tell_bad_conftests(manager, results):
    """One conftest.py that does not load ends pytest: which one, and why."""
    load = getattr(manager, "_importconftest", None)
    if load is None:
        return

    def checked(path, *arguments, **options):
        try:
            return load(path, *arguments, **options)
        except BaseException as error:   # also the end of the program
            cause = getattr(error, "cause", None) or (getattr(error, "excinfo", None) or (None, None))[1] or error
            results.tell(bad_conftest=str(path), why="{}: {}".format(type(cause).__name__, cause)[-1500:])
            raise
    manager._importconftest = checked


def pytest_plugin(job, results, watch):
    import pytest
    databases = RealDatabases(results, watch)
    # from here on: a plugin of pytest.ini or a conftest.py may bring Django up and make the databases itself when it is imported
    loading = load_beside("loading")
    loading.watch_all(databases.watch_making, lambda: watch.databases, watch.refuse)
    if watch.is_guard:
        loading.WhenImported("psutil", watch.no_events.look_at_psutil, lambda: watch.no_events.has_seen_psutil)
    os.environ["PYTHONPATH"] = os.pathsep.join(filter(None, (job["start_folder"], os.environ.get("PYTHONPATH"))))   # for the Pythons the tests start

    class Reporter:
        def __init__(self):
            self.runner = self.databases = None
            self.databases_of_django = databases
            self.is_stopped = False
            self.root = os.getcwd()

        @pytest.hookimpl(tryfirst=True)
        def pytest_load_initial_conftests(self, early_config):
            tell_bad_conftests(early_config.pluginmanager, results)
            if hasattr(early_config.known_args_namespace, "cov_report"):
                early_config.known_args_namespace.cov_report = {}

        @pytest.hookimpl(tryfirst=True)
        def pytest_configure(self, config):
            for name, value in REPORTS.items():
                if hasattr(config.option, name):
                    setattr(config.option, name, value)
            self.root = str(getattr(config, "rootpath", None) or config.rootdir)
            if job.get("django_settings") and job["own_runner"]:   # Django without pytest-django: what manage.py test does before the tests
                import django
                from django.conf import settings
                from django.test.utils import get_runner
                django.setup()
                databases.remember()
                self.runner = get_runner(settings)(verbosity=0, interactive=False)
                self.runner.setup_test_environment()
                databases.is_making = True
                self.databases = self.runner.setup_databases()
                self.names_of_databases = [(made[0], made[0].settings_dict["NAME"]) for made in self.databases]
                databases.is_making = False
                databases.look_at_open_ones()

        def pytest_unconfigure(self, config):
            if self.databases is not None:
                databases.is_making = True
                for connection, name in self.names_of_databases:   # Django removes the one that is named there now: a test may have put another name
                    connection.settings_dict["NAME"] = name
                self.runner.teardown_databases(self.databases)
                databases.is_making = False   # the names of the project are back now, and threads and atexit still run
                self.runner.teardown_test_environment()

        @pytest.hookimpl(hookwrapper=True)
        def pytest_fixture_setup(self, fixturedef, request):
            is_setup = fixturedef.argname == "django_db_setup" and "django" in sys.modules
            if is_setup:
                databases.remember()
                databases.is_making = True
            outcome = yield
            if is_setup and outcome.excinfo is None:
                results.tell(made=True)
            if is_setup:
                databases.is_making = False
                databases.look_at_open_ones()

        def pytest_deselected(self, items):
            for item in items:
                results.tell(deselected=item.nodeid.partition("[")[0])

        def pytest_collectreport(self, report):
            if report.failed:
                results.tell(not_loaded=os.path.join(self.root, report.nodeid.partition("::")[0]), why=str(report.longrepr)[-1500:])

        def pytest_collection_finish(self, session):
            databases.remember()
            for item in session.items:
                case = getattr(item, "callspec", None)
                row = "[{}]".format(case.id) if case is not None else ""
                name = item.nodeid.partition("::")[2]
                if row and name.endswith(row):
                    name = name[:-len(row)]
                else:
                    row = ""
                signs = {str(key): value_sign(value) for key, value in case.params.items()} if case is not None and job.get("rows") else {}
                atoms = atoms_of(list(case.params.values())) if signs else []
                results.tell(item=item.nodeid, file=str(getattr(item, "path", None) or item.fspath), name=name, row=row, signs=signs, atoms=atoms,
                             fixtures=fixtures_of(item) if job.get("rows") else [])

        def pytest_runtest_logreport(self, report):
            if report.failed:
                results.tell(failed=report.nodeid, why=str(report.longrepr)[-1500:] if job.get("rows") else "")
            elif report.skipped and report.when != "teardown":
                results.tell(skipped=report.nodeid)
            if report.when == "teardown":
                results.tell(ended=report.nodeid)

        @pytest.hookimpl(tryfirst=True)
        def pytest_sessionfinish(self):
            watch.running = ""

        @pytest.hookimpl(tryfirst=True)
        def pytest_runtest_protocol(self, item, nextitem):
            if self.is_stopped or clock() - STARTED > job["seconds"]:
                if not self.is_stopped:
                    self.is_stopped = True
                    results.tell(stopped=item.nodeid)
                return True   # passed over; stopping the session would lose the coverage of what has run
            results.tell(starts=item.nodeid, at=round(clock() - STARTED, 3))
            watch.running = item.nodeid
            return None

    class LastConfigured:
        @pytest.hookimpl(trylast=True)
        def pytest_configure(self, config):
            use_own_cache_keys(job["database"] + ":")
            databases.remember()
    return [Reporter(), LastConfigured()]


def main():
    with open(sys.argv[1], encoding="utf-8") as handle:
        job = json.load(handle)
    end_with_starter()
    results = Results(job["results"])
    SHARED["sys"].dont_write_bytecode = True
    if job.get("memory"):
        try:
            results.tell(memory=limit_memory(job["memory"]))
        except (ImportError, OSError, ValueError, AttributeError):
            results.tell(memory=False)
    if job.get("limit"):   # before anything of the project loads
        kernel = load_beside("kernel")
        try:
            kernel.limit(job["limit"]["folders"], job["limit"]["victim"])
        except kernel.NoLimit as error:
            results.tell(no_limit=str(error))
            return 0
    PLACES.add_packages()
    watch = Watch(results, job)
    if job.get("mutant"):
        install_mutant(job["mutant"]["target"], job["mutant"]["source"], results, watch)
    if hasattr(sys, "addaudithook"):   # Python 3.8
        sys.addaudithook(watch.hook)
    elif job["guard"]:
        results.tell(no_guard=True)
        return 0
    gc.enable()   # before the code of the project, which may want it off
    PLACES.open(job["python_path"])
    if job.get("django_settings"):
        os.environ.setdefault("DJANGO_SETTINGS_MODULE", job["django_settings"])
    # settings of a Django project may look for the test command: a fast password hasher, mail that is not sent
    SHARED["sys"].argv = ["manage.py", "test"] if job.get("is_django") else ["pytest"]
    import pytest
    plugins = pytest_plugin(job, results, watch)
    code = pytest.main(job["arguments"], plugins=plugins)
    results.tell(exit=int(code), is_django=plugins[0].databases_of_django.names is not None, seconds=round(clock() - STARTED, 3))
    return int(code)


if __name__ == "__main__":
    sys.exit(main())
