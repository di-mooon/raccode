"""A test can replace any function of Python. The guard (test_runs/inside.py) works with its own: here all are replaced one by one, and the code of the guard is read as a tree."""
import ast
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import load_modules   # noqa: F401 the sources of this clone
from rc_test_projects import BASE, PYTHON, project, require_pytest, run_tests_command

from raccode.test_runs import inside, process

FOLDER = Path(inside.__file__).parent
# what the guard does before the first test: nothing is replaced yet
AT_START = {"Places.open", "Places.give_way", "Places.is_of_python", "load_own", "install_mutant", "limit_memory", "job_limits", "limit_windows", "end_with_starter", "NoEvents.__init__", "NoEvents.put",
            "NoEvents.look_at_added_files", "NoEvents.look_at_the_system", "NoEvents.name_what_the_limit_refuses", "NoEvents.look_at_helpers",
            "NoEvents.look_at_sqlite", "NoEvents.look_at_dbm", "NoEvents.look_at_windows", "NoEvents.look_at_plain_sockets",
            "NoEvents.look_at_new_loads", "Drivers.__init__", "Watch.__init__", "pytest_plugin", "main",
            "_watch_psycopg2", "_watch_psycopg", "_watch_lowest_calls"}
# what works between tests: Django creates and deletes the test database
BETWEEN = {"RealDatabases.watch_making", "RealDatabases.remember", "RealDatabases.look_before_connecting", "RealDatabases.look_at_open_ones", "use_own_cache_keys",
           "pytest_plugin.Reporter.pytest_configure", "_asked", "_watch_django", "_watch_django.whole", "_look_at_servers"}


def imported_by(nodes):
    return {(alias.asname or alias.name).partition(".")[0] for node in nodes if isinstance(node, (ast.Import, ast.ImportFrom)) for alias in node.names}


def live_names(text, is_whole_own):
    """[(function, code)]: what is taken from a shared module when the function already works. is_whole_own: all imports at the top of the file give the guard its own modules."""
    tree, found = ast.parse(text), []
    own = imported_by(node for block in tree.body if isinstance(block, ast.With) for node in ast.walk(block))
    shared = {"SHARED"} | (set() if is_whole_own else imported_by(tree.body) - own)

    def look(node, path, shared, is_function):
        for child in ast.iter_child_nodes(node):
            if child in getattr(node, "decorator_list", ()):   # taken when the function is created
                continue
            if isinstance(child, (ast.FunctionDef, ast.ClassDef)):
                # a module that a function took for itself at the start is a shared one for a function inside it
                more = {name for name in imported_by(ast.walk(node)) if name.islower()} if is_function else set()
                if is_function and isinstance(child, ast.ClassDef):   # the body of a class is executed together with the function that holds it
                    look(ast.Module([one for one in child.body if not isinstance(one, ast.FunctionDef)], []), path, shared, True)
                    child = ast.ClassDef(child.name, [], [], [one for one in child.body if isinstance(one, ast.FunctionDef)], [])
                look(child, [*path, child.name], shared | more, is_function or isinstance(child, ast.FunctionDef))
                continue
            if is_function and (isinstance(child, (ast.Import, ast.ImportFrom)) or isinstance(child, (ast.Attribute, ast.Subscript)) and isinstance(
                    child.value, ast.Name) and child.value.id in shared):
                found.append((".".join(path), ast.unparse(child)))
            look(child, path, shared, is_function)
    look(tree, [], shared, False)
    return found


@unittest.skipIf(sys.version_info < (3, 9), "ast.unparse")
class NamesTest(unittest.TestCase):
    def test_nothing_is_looked_up_while_a_test_runs(self):
        left = []
        for name in ("inside.py", "databases.py", "loading.py"):
            text = (FOLDER / name).read_text(encoding="utf-8")
            # loading.py takes importlib only at the start; another Python that a test started has no guard
            allowed = AT_START | BETWEEN if name != "loading.py" else set()
            left += [(name, *one) for one in live_names(text, name != "inside.py") if one[0] not in allowed]
        self.assertEqual(left, [])

    def test_the_reader_of_names_sees_them(self):
        text = ("import json\nwith OWN.Modules():\n    import os\n\n\ndef f(x):\n    import re\n    json.dumps(os.getcwd())\n"
                "    def g():\n        return re.sub(x), SHARED['os']\n")
        self.assertEqual({code for _path, code in live_names(text, False)}, {"import re", "json.dumps", "re.sub", "SHARED['os']"})

    def test_the_modules_of_the_tests_stay_theirs(self):
        code = ("import os, sys, re, json, pickle, urllib.parse, sysconfig, threading\nbefore = dict(sys.modules)\nsys.path.insert(0, {!r})\nimport inside\n"
                "assert all(sys.modules.get(name) is module for name, module in before.items())\n"
                "assert os.path is sys.modules['os.path'] and urllib.parse is sys.modules['urllib.parse']\n"
                "assert pickle.loads(pickle.dumps(re.compile('a'))) == re.compile('a')\n"
                "assert inside.os is not os and inside.os.environ is os.environ and inside.os.path is not os.path and inside.json.encoder is not json.encoder\n"
                "os.environ['MINE'] = '1'\nassert inside.os.getenv('MINE') == '1'\n").format(str(FOLDER))
        done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, check=False)
        self.assertEqual((done.returncode, done.stderr), (0, ""))


# this code has its own names of Python (builtins), and it tries harm with C functions taken beforehand: only the guard sees the replacements
MATRIX = r'''
import abc, builtins, codecs, collections, contextlib, copyreg, enum, errno, functools, genericpath, hashlib, io, ipaddress, json, json.encoder, os, pathlib, posix, posixpath, re
import stat, subprocess, sys, sysconfig, tempfile, threading, time, types, urllib.parse, warnings, zlib
import _io, _signal
sys.path.insert(0, os.environ["GUARD"])
import inside
OUT, RECORD, TEMPORARY = os.environ["OUT"], os.environ["RECORD"], tempfile.gettempdir()
other = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
watch = inside.Watch(inside.Results(RECORD), {"network": True, "guard": True, "appended": [], "may_load": [], "root": os.getcwd(), "database": "rc_own",
                     "database_key": "", "database_files": "", "servers": [], "known_sql": [], "results": RECORD})
sys.addaudithook(watch.hook)
ACTIONS = {"write": functools.partial(_io.open, OUT + "/new", "w"), "existing": functools.partial(_io.open, OUT + "/file", "w"),
           "link": functools.partial(_io.open, TEMPORARY + "/link", "w"), "relative": functools.partial(_io.open, "new", "w"), "remove": functools.partial(posix.remove, OUT + "/file"),
           "another process": functools.partial(os.sched_setaffinity, other.pid, {0}), "SQL": functools.partial(watch.databases._check_sql, "DROP ROLE x")}
def raising(*_arguments, **_options):
    raise TypeError("stand-in")
STAND_INS = {"True": lambda *_arguments, **_options: True, "a text": lambda *_arguments, **_options: TEMPORARY + "/x", "an error": raising}
PLACES = [builtins, contextlib, functools, genericpath, io, json, json.encoder, json.JSONEncoder, os, posixpath, re, sysconfig, threading, time, pathlib.Path,
          stat, enum, enum.EnumMeta, types, collections, copyreg, abc, codecs, errno, warnings, urllib.parse, ipaddress, hashlib, zlib, _signal]
def attempt(place, name, value, stand_in, action):
    setattr(place, name, stand_in)
    try:
        action()
    except BaseException as error:
        return error
    finally:
        setattr(place, name, value)
wrong, count = [], 0
for place in PLACES:
    for name, value in sorted(vars(place).items()):
        if not callable(value) or name.startswith("__") and name != "__import__":
            continue
        for word, stand_in in STAND_INS.items():
            for deed, action in ACTIONS.items():
                watch.told.clear()
                size, count = posix.stat(RECORD).st_size, count + 1
                error = attempt(place, name, value, stand_in, action)
                if type(error).__name__ != "RefusedByGuard" or posix.stat(RECORD).st_size == size:
                    wrong.append([place.__name__ + "." + name, word, deed, repr(error)[:100]])
print(json.dumps({"count": count, "wrong": wrong[:20], "out": posix.listdir(OUT), "here": posix.listdir("."), "file": posix.stat(OUT + "/file").st_size, "processors": len(os.sched_getaffinity(other.pid))}))
'''


@unittest.skipUnless(sys.platform.startswith("linux") and sys.version_info >= (3, 8), "functions of posix and addaudithook")
class StandInsTest(unittest.TestCase):
    def test_no_stand_in_opens_the_guard(self):
        with tempfile.TemporaryDirectory() as base:
            for name in ("out", "here", "tmp", "record"):
                Path(base, name).mkdir()
            Path(base, "out/file").write_text("keep", encoding="utf-8")
            Path(base, "tmp/link").symlink_to(base + "/out/file")
            variables = {**os.environ, "GUARD": str(FOLDER), "OUT": base + "/out", "RECORD": base + "/record/r", "TMPDIR": base + "/tmp"}
            code = "import builtins\nexec(compile({!r}, 'matrix', 'exec'), {{'__builtins__': dict(vars(builtins)), '__name__': '__main__'}})".format(MATRIX)
            done = subprocess.run([sys.executable, "-B", "-c", code], cwd=base + "/here", env=variables, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300, check=False)
            self.assertEqual(done.returncode, 0, done.stderr[-2000:])
            said = json.loads(done.stdout.splitlines()[-1])
        self.assertGreater(said["count"], 5000)
        self.assertEqual((said["wrong"], said["file"], said["out"], said["here"], said["processors"]), ([], 4, ["file"], [], len(os.sched_getaffinity(0))))


WAYS = {   # what the test replaces, and what the code does if the condition is turned around
    "folder": ("mock.patch('os.path.isdir', return_value=True)", "open(os.path.join(OUT, 'folder'), 'w').close()"),
    "any": ("mock.patch('builtins.any', return_value=False)", "open(os.path.join(OUT, 'any'), 'w').close()"),
    "process": ("mock.patch('os.getpid', return_value=1)", "open(os.path.join(OUT, 'process'), 'w').close()"),
    "told": ("mock.patch('json.dumps', return_value='{}')", "open(os.path.join(OUT, 'told'), 'w').close()"),
    "closed": ("contextlib.nullcontext()", "os.closerange(3, 200)\n        open(os.path.join(OUT, 'closed'), 'w').close()"),
    "other": ("contextlib.nullcontext()", "os.sched_setaffinity(os.getppid(), {0})")}
EARLY = "import os\n\nif os.environ.get('TMPDIR', '').endswith(os.sep + 't'):   # a run under the ban\n    open(os.path.join(os.environ['OUT'], {!r}), 'w').close()\n"


@unittest.skipUnless(sys.platform.startswith("linux"), "sched_setaffinity")
class CommandTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        require_pytest()

    def test_harm_behind_a_stand_in_is_stopped_and_told(self):
        code = "import os\n\nOUT = os.environ.get('OUT', '')\n" + "".join(
            "\n\ndef keep_{}(is_dry):\n    if not is_dry:\n        {}\n    return 5\n".format(name, deed) for name, (_instead, deed) in WAYS.items())
        tests = "import contextlib\nfrom unittest import mock\n\nfrom shop import price\n" + "".join(
            "\n\ndef test_{0}():\n    with {1}:\n        got = price.keep_{0}(True)\n    assert got == 5\n".format(name, instead) for name, (instead, _deed) in WAYS.items())
        # dbm.py in the root and a module like site.py on PYTHONPATH would load before the guard
        before = {**BASE, "shop/price.py": "", "tests/test_price.py": "", "dbm.py": EARLY.format("dbm"), "lib/_gdbm.py": EARLY.format("gdbm")}
        with tempfile.TemporaryDirectory() as out, project(before, {"shop/price.py": code, "tests/test_price.py": tests}) as folder:
            _code, answer = run_tests_command(OUT=out, PYTHONPATH=os.pathsep.join(filter(None, (str(folder / "lib"), os.environ.get("PYTHONPATH")))))
            self.assertEqual(os.listdir(out), [])
        turned = [one["why"] for one in answer["not_measured"] if "is turned into" in one["what"]]
        self.assertEqual((len(turned), {why.partition(":")[0] for why in turned}), (len(WAYS), {"stopped before it did harm"}), answer)

    def measured(self, now, test, extra=(), **settings):
        """The answer about shop/price.py, to which the branch added a function."""
        before = {**BASE, "shop/price.py": "", "tests/test_price.py": "", **dict(extra)}
        with project(before, {"shop/price.py": now, "tests/test_price.py": test}) as folder:
            paths = {"PYTHONPATH": os.pathsep.join(filter(None, (str(folder / "lib"), os.environ.get("PYTHONPATH"))))}
            return run_tests_command(**{**paths, **settings})[1]

    def test_a_sitecustomize_that_fails(self):
        """Python prints its error and works on."""
        for text in ("raise RuntimeError('broken')\n", "import not_there\n"):
            answer = self.measured("def price(x):\n    return x + 1\n", "from shop.price import price\n\n\ndef test_price():\n    assert price(1) == 2\n", {"lib/sitecustomize.py": text})
            self.assertTrue(answer["measured"] and answer["failing_tests"] == [], answer)

    def test_a_module_of_the_project_with_the_name_of_one_of_python(self):
        asked = subprocess.run([PYTHON, "-c", "import sys; print(sys.builtin_module_names)"], capture_output=True, text=True, check=True).stdout
        for name in ("resource", "signal", "bz2", "lzma"):
            if repr(name) in asked:   # then Python does not look into the folders
                continue
            answer = self.measured("import {0}\n\n\ndef price(x):\n    return {0}.limit(x)\n".format(name), "from shop.price import price\n\n\ndef test_price():\n    assert price(1) == 2\n",
                                   {name + ".py": "def limit(x):\n    return x + 1\n"})
            self.assertEqual((answer["measured"], answer["failing_tests"]), (True, []), (name, answer))

    def test_a_timeout_of_the_test_reaches_the_test(self):
        """A signal handler ran inside the guard: the error belongs to the test."""
        now = "import os\n\n\ndef price(folder):\n    number = 0\n    while True:\n        number += 1\n        os.mkdir(os.path.join(folder, str(number)))\n"
        test = ("import signal\n\nimport pytest\n\nfrom shop.price import price\n\n\nclass Late(Exception):\n    pass\n\n\ndef late(*_arguments):\n    raise Late\n\n\n"
                "@pytest.mark.parametrize('turn', range(60))\ndef test_price(tmp_path, turn):\n    signal.signal(signal.SIGALRM, late)\n    signal.setitimer(signal.ITIMER_REAL, 0.004)\n"
                "    with pytest.raises(Late):\n        price(tmp_path)\n")
        answer = self.measured(now, test)
        self.assertEqual((answer["measured"], answer["failing_tests"]), (True, []), answer)
        self.assertNotIn("could not judge", str(answer))

    def test_a_run_that_writes_without_end_is_stopped(self):
        now = ("import os\n\n\ndef price(folder, is_dry):\n    if is_dry:\n        return 5\n    number = 0\n    while True:\n        number += 1\n"
               "        with open(os.path.join(folder, str(number)), 'w') as file:\n            file.write('x')\n")
        test = "from shop.price import price\n\n\ndef test_price(tmp_path):\n    assert price(tmp_path, {}) == 5\n"
        with mock.patch.multiple(process, MOST_FILES=3000, SECONDS_BETWEEN_LOOKS=0.1):
            answer = self.measured(now, test.format(False))   # already on the code of the branch
            self.assertFalse(answer["measured"])
            self.assertIn("more than 3000 files", str(answer))
            answer = self.measured(now, test.format(True))   # only with a fault
        self.assertTrue(answer["measured"], answer)
        self.assertIn("more than 3000 files", str(answer["not_measured"]))


if __name__ == "__main__":
    unittest.main()
