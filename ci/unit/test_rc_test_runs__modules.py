"""The guard of the runs works with its own Python modules. Here a script walks everything it can reach: every module is its own or is named in own.SHARED
with a reason. A list kept by hand can miss a module."""
import ast
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import load_modules   # noqa: F401 the sources of this clone

from raccode.test_runs import inside, own

HERE = os.path.dirname(own.__file__)
FILES = ("inside.py", "own.py", "databases.py", "loading.py", "kernel.py")
# modules that the guard loads to put its functions into them, or only before the tests
CHANGED = {"io", "_imp", "_signal", "_socket", "builtins", "sqlite3", "_sqlite3", "dbm", "subprocess", "socket", "multiprocessing", "tempfile", "signal", "shutil", "pytest", "ctypes", "_posixshmem", "resource",
           "msvcrt", "winreg", "_winapi", "django", "psycopg", "psycopg2", "pymysql", "MySQLdb", "asyncpg", "pg8000", "xdist", "psutil", "_dbm", "_gdbm", "_posixsubprocess", "faulthandler", "asyncio", "syslog"}
WALK = """
import json, sys, types
sys.path.insert(0, {folder!r})
import inside
guard = [inside] + [inside.load_beside(name) for name in ("databases", "loading", "kernel")]
own = dict(inside.OWN.Modules.own)
# own.py itself works only before the tests
mine = {{id(module) for module in [*guard, inside.OWN, *own.values()]}}
copied = {{name for name in own if name in inside.OWN.NAMES}}
names = {{id(module): name for name, module in {{**sys.modules, **inside.SHARED}}.items() if isinstance(module, types.ModuleType)}}
found = {{}}
for module in [*guard, *(module for name, module in own.items() if name not in copied)]:
    for name, value in list(vars(module).items()):
        if name.startswith("__") and name != "__builtins__" or name == "SHARED":
            continue
        if isinstance(value, types.ModuleType):
            if id(value) not in mine:
                found.setdefault(names.get(id(value), value.__name__), module.__name__ + "." + name)
        elif isinstance(value, (types.FunctionType, type)):
            home = value.__module__
            code = getattr(value, "__globals__", None)
            if home in own and (code is None or code is vars(own[home]) or any(code is vars(one) for one in guard)) or any(home == one.__name__ for one in guard):
                continue
            found.setdefault(str(home), module.__name__ + "." + name)
print(json.dumps(found))
"""


def is_known(name):
    first = name.partition(".")[0]
    return own.is_again(name) or name in own.NAMES or first in own.SHARED


class ModulesTest(unittest.TestCase):
    def test_every_module_is_its_own_or_named(self):
        done = subprocess.run([sys.executable, "-c", WALK.format(folder=HERE)], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        found = json.loads(done.stdout)
        self.assertEqual({name: place for name, place in found.items() if not is_known(name) or name in own.NAMES}, {})

    def test_every_import_statement(self):
        unknown = {}
        for file in FILES:
            for node in ast.walk(ast.parse(Path(HERE, file).read_text(encoding="utf-8"))):
                for name in [alias.name for alias in node.names] if isinstance(node, ast.Import) else [node.module] if isinstance(node, ast.ImportFrom) else []:
                    if not is_known(name) and name.partition(".")[0] not in CHANGED:
                        unknown.setdefault(name, "{}:{}".format(file, node.lineno))
        self.assertEqual(unknown, {})

    def test_the_guard_leaves_the_modules_of_the_tests(self):
        """No module of the tests got a module of the guard, and none is loaded twice."""
        code = ("import sys, types\nsys.path.insert(0, {!r})\nimport inside\nown = {{id(module) for module in inside.OWN.Modules.own.values()}}\n"
                "print([name + '.' + key for name, module in sys.modules.items() if name != 'inside' for key, value in vars(module).items() if id(value) in own])").format(HERE)
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
        self.assertEqual((done.stdout.strip(), done.stderr), ("[]", ""))


class RegressionsTest(unittest.TestCase):
    def test_a_python_behind_a_link(self):
        """Python in Windows is often behind a link: the DLLs folder stays among the folders of Python itself."""
        with tempfile.TemporaryDirectory() as place:
            place = os.path.realpath(place)
            real, link = os.path.join(place, "3.13.1"), os.path.join(place, "current")
            for name in ("DLLs", "Lib"):
                os.makedirs(os.path.join(real, name))
            try:
                os.symlink(real, link, target_is_directory=True)
            except OSError:   # Windows without the right to make links
                self.skipTest("links")
            for one, other in ((real, link), (link, real), (link, link)):
                for name in ("DLLs", "Lib", os.path.join("Lib", "lib-dynload")):
                    self.assertTrue(inside.Places.is_of_python(os.path.join(one, name), os.path.join(other, "Lib"), other), (one, other, name))
            self.assertFalse(inside.Places.is_of_python(os.path.join(real, "Lib", "site-packages"), os.path.join(link, "Lib"), link))
            self.assertFalse(inside.Places.is_of_python(place, os.path.join(link, "Lib"), link))

    def test_a_python_in_a_folder_named_packages(self):
        with tempfile.TemporaryDirectory() as place:
            prefix = os.path.join(os.path.realpath(place), "my-packages", "python")
            library = os.path.join(prefix, "lib", "python3")
            for name, expected in (("", True), ("lib-dynload", True), ("site-packages", False), (os.path.join("site-packages", "win32"), False)):
                self.assertIs(inside.Places.is_of_python(os.path.join(library, name) if name else library, library, prefix), expected, name)

    def test_a_folder_that_is_no_text(self):
        """sys.path.append(Path(...)) in .pth: Python does not look into such a folder, the guard does not fail on it."""
        code = ("import os, pathlib, sys\nsys.path.insert(0, {!r})\nsys.path += [pathlib.Path(os.getcwd()), pathlib.Path('site-packages'), None]\nimport inside\nplaces = inside.Places()\n"
                "places.add_packages()\nassert all(isinstance(place, str) for place in sys.path)\nplaces.open(os.getcwd())\nprint(len([place for place in sys.path if not isinstance(place, str)]))").format(HERE)
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
        self.assertEqual((done.stdout.strip(), done.stderr), ("3", ""))

    def test_the_library_of_python_on_pythonpath(self):
        """The folder of Python itself or its copy in PYTHONPATH: the modules into which the guard put its functions stay; signal.py of the project replaces them."""
        code = ("import sys\nsys.path.insert(0, {!r})\nimport inside, signal, sqlite3\nplaces = inside.Places()\nplaces.at_start = {{'os', 'sys'}}\nfor module in (signal, sqlite3):\n"
                "    module.mark = 1\nfor folder in sys.argv[1:]:\n    places.give_way([folder])\n    print([hasattr(sys.modules.get(name), 'mark') for name in ('signal', 'sqlite3')])").format(HERE)
        with tempfile.TemporaryDirectory() as place:
            library = os.path.dirname(os.__file__)
            copy, project, link = os.path.join(place, "copy"), os.path.join(place, "project"), os.path.join(place, "link")
            for folder, names in {copy: ("os.py", "signal.py", "sqlite3/__init__.py"), project: ("signal.py",), link: ()}.items():
                for name in names:
                    Path(folder, name).parent.mkdir(parents=True, exist_ok=True)
                    Path(folder, name).write_text("", encoding="utf-8")
            Path(link).mkdir()
            folders = [library, copy, link, project]
            try:
                os.symlink(os.path.join(library, "signal.py"), os.path.join(link, "signal.py"))   # the same file under another path
            except OSError:
                folders.remove(link)
            done = subprocess.run([sys.executable, "-c", code, *folders], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.stderr, "")
        self.assertEqual(done.stdout.splitlines(), ["[True, True]"] * (len(folders) - 1) + ["[False, True]"])

    def test_a_blocked_driver_stays_blocked(self):
        """A driver of an unknown version is in a folder of PYTHONPATH: the guard forbids it, and the project does not load it."""
        code = ("import sys\nsys.path.insert(0, {!r})\nimport inside\nplaces = inside.Places()\nsys.path.insert(0, sys.argv[1])\nimport driver.low\nsys.modules['driver'] = None\n"
                "places.give_way(sys.argv[1:])\ntry:\n    import driver\n    print('loaded')\nexcept ImportError:\n    print('blocked')").format(HERE)
        with tempfile.TemporaryDirectory() as place:
            os.mkdir(os.path.join(place, "driver"))
            for name in ("__init__.py", "low.py"):
                Path(place, "driver", name).write_text("", encoding="utf-8")
            done = subprocess.run([sys.executable, "-c", code, place], capture_output=True, text=True, timeout=60)
        self.assertEqual((done.stdout.strip(), done.stderr), ("blocked", ""))

    def test_the_library_of_python_in_a_zip(self):
        import zipfile
        code = "import sys\nsys.path.insert(0, {!r})\nimport inside, signal\nplaces = inside.Places()\nplaces.at_start = {{'os', 'sys'}}\nplaces.give_way(sys.argv[1:])\nprint('signal' in sys.modules)".format(HERE)
        with tempfile.TemporaryDirectory() as place:
            for name in ("library.zip", "project.zip"):
                with zipfile.ZipFile(os.path.join(place, name), "w") as archive:
                    archive.writestr("signal.py", "")
                    if name == "library.zip":
                        archive.writestr("os.py", "")
            found = [subprocess.run([sys.executable, "-c", code, os.path.join(place, name)], capture_output=True, text=True, timeout=60).stdout.strip() for name in ("library.zip", "project.zip")]
        self.assertEqual(found, ["True", "False"])


GUARDED = """
import importlib, importlib.util, os, sys, tempfile
sys.path.insert(0, {folder!r})
import inside
base = os.path.realpath(sys.argv[1])
os.mkdir(os.path.join(base, "t"))
tempfile.tempdir = os.path.join(base, "t")
job = dict(network=False, guard={is_guard}, appended=[], may_load=[], root=base, database="rc_x", database_key="", database_files=os.path.join(base, "db"), servers=[], known_sql=[],
           results=os.path.join(base, "own", "r"))
os.mkdir(os.path.join(base, "own"))
results = inside.Results(job["results"])
watch = inside.Watch(results, job)
sys.addaudithook(watch.hook)
"""


@unittest.skipUnless(hasattr(sys, "addaudithook"), "Python 3.8")
class LoadedAnewTest(unittest.TestCase):
    """The functions of the guard are in compiled modules: a module that a test loads again gets them, and so does its copy in the project."""

    def run_guarded(self, code, is_guard=True, **files):
        with tempfile.TemporaryDirectory() as place:
            for name, text in files.items():
                Path(place, name + ".py").write_text(text, encoding="utf-8")
            done = subprocess.run([sys.executable, "-c", GUARDED.format(folder=HERE, is_guard=is_guard) + code, place], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        return done.stdout.splitlines()

    def test_every_way_to_load_a_module_again(self):
        code = """
import socket as sockets
def by_path(name):
    spec = importlib.util.spec_from_file_location("one_more", importlib.import_module(name).__file__)
    module = sys.modules["one_more"] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
def again(name, *names):
    for one in (name, *names):
        sys.modules.pop(one, None)
    return importlib.import_module(name)
receiver = sockets.socket(sockets.AF_INET, sockets.SOCK_DGRAM)
inside._socket.socket.bind(receiver, ("127.0.0.1", 0))
watch.sockets.clear()   # a server of somebody else
receiver.settimeout(0.2)
def send(module):
    sender = module.socket(2, 2)
    sender.connect(receiver.getsockname())
    sender.send(b"x")
def kill(module):
    module.pidfd_send_signal(-1, 0)
for name, act in [("socket", send)] + [("signal", kill)] * hasattr(importlib.import_module("signal"), "pidfd_send_signal"):
    for way in (importlib.import_module, by_path, lambda name: importlib.reload(importlib.import_module(name)), again, lambda name: again(name, "_" + name)):
        try:
            act(way(name))
            print("done")
        except inside.RefusedByGuard as error:
            pass
        except inside.RealNetworkCall as error:
            pass
try:
    print(receiver.recv(9))
except OSError:
    print("nothing came")
"""
        self.assertEqual(self.run_guarded(code), ["nothing came"])

    def test_every_replaced_function_is_there_after_a_new_load(self):
        code = """
lost = []
for name, functions in watch.no_events.placed.items():
    old = sys.modules.pop(name, None)
    if old is None or name in ("posix", "nt", "_io"):   # they have more names, and are asked below
        sys.modules.update({name: old} if old else {})
        continue
    new = importlib.import_module(name)
    lost += [name + "." + key for key, function in functions.items() if hasattr(new, key) and getattr(new, key) is not function]
system = os.name
sys.modules.pop(system)
new = importlib.import_module(system)
lost += [system + "." + key for key, function in watch.no_events.placed[system].items() if getattr(new, key) is not function]
print(lost, len(watch.no_events.placed) > 4)
"""
        self.assertEqual(self.run_guarded(code), ["[] True"])

    def test_a_socket_is_of_the_kind_of_the_compiled_module(self):
        code = """
import _socket, importlib, socket
one = socket.socket()
fresh = importlib.reload(socket).socket()
print(isinstance(one, _socket.socket), isinstance(one, socket.SocketType), isinstance(fresh, _socket.socket), socket.SocketType is _socket.SocketType,
      issubclass(socket.socket, _socket.socket), isinstance(1, _socket.socket), isinstance(one, socket.socket))
"""
        self.assertEqual(self.run_guarded(code), ["True True True True True False False"])

    def test_a_compiled_module_of_a_library_stays_as_it_is(self):
        """A library's own _sqlite3 (pysqlite3 is made so) does not get the functions that are in _sqlite3 of Python itself."""
        code = '''
import _imp, os, types
import _socket, _sqlite3
def load(name, file):
    module = types.ModuleType(name)
    module.connect = module.socket = "its own"
    if file:
        module.__file__ = file
    _imp.exec_dynamic(module)
    return module.connect, module.socket
own = os.path.join(os.path.dirname(os.path.abspath(sys.argv[1])), "_sqlite3.so")
print(load("library._sqlite3", own), load("_sqlite3", own), load("library._socket", own))
print(load("_sqlite3", getattr(_sqlite3, "__file__", None)) == (_sqlite3.connect, "its own"), load("_socket", getattr(_socket, "__file__", None)) == ("its own", _socket.socket))
'''
        self.assertEqual(self.run_guarded(code), ["('its own', 'its own') " * 2 + "('its own', 'its own')", "True True"])

    def test_a_driver_loaded_anew_is_refused(self):
        code = """
sys.path.insert(0, base)
import driver
watch.driver_files.add(driver.__file__)
import driver
for way in (lambda: importlib.reload(driver), lambda: (sys.modules.pop("driver"), importlib.import_module("driver"))):
    try:
        way()
        print("loaded")
    except inside.RefusedByGuard as error:
        print("anew" in str(error))
"""
        self.assertEqual(self.run_guarded(code, driver="A = 1\n"), ["True", "True"])

    def test_a_test_that_closes_the_file_of_the_results(self):
        code = """
os.close(results.file)
with open(os.path.join(base, "log"), "a") as log:
    log.write("x")
print(sum('"appends"' in line for line in open(job["results"])))
"""
        self.assertEqual(self.run_guarded(code, is_guard=False), ["1"])


if __name__ == "__main__":
    unittest.main()
