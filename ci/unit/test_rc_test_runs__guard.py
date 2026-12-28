"""What a run with a fault cannot do: the guard itself (test_runs/inside.py) in a process of its own, without pytest."""
import json
import os
import socket
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

import load_modules   # noqa: F401 the sources of this clone

from raccode.test_runs import inside, process, trials

START = """
import json, os, socket, sys, tempfile
sys.path.insert(0, {folder!r})
import inside
results = inside.Results(os.environ["RECORD"])
watch = inside.Watch(results, {{"network": True, "guard": True, "appended": [], "may_load": [], "root": os.getcwd(), "database": "rc_own", "database_key": "", "database_files": "", "servers": [], "results": os.environ["RECORD"]}})
sys.addaudithook(watch.hook)
said = {{}}
def attempt(name, action):
    try:
        action()
        said[name] = "ran"
    except Exception as error:
        said[name] = "refused" if "refused in a run" in str(error) else repr(error)
OUT = os.environ["OUT"]
"""


@unittest.skipIf(sys.version_info < (3, 8), "there is no guard without addaudithook")
class GuardTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        for name in ("project", "out/tree", "tmp", "record"):
            (self.base / name).mkdir(parents=True)
        for name in ("project/file", "out/file", "out/tree/file"):
            (self.base / name).write_text("keep", encoding="utf-8")

    def state(self):
        return {path.relative_to(self.base).as_posix(): os.lstat(path).st_mode for name in ("project", "out") for path in (self.base / name).rglob("*")}

    def run_guarded(self, code, **environment):
        temporary = str(self.base / "tmp")
        variables = {**os.environ, "TMPDIR": temporary, "TEMP": temporary, "TMP": temporary, "OUT": str(self.base / "out"), "RECORD": str(self.base / "record/r"), **environment}
        script = START.format(folder=str(Path(inside.__file__).parent)) + textwrap.dedent(code) + "\nprint(json.dumps(said))\n"
        done = subprocess.run([sys.executable, "-B", "-c", script], cwd=self.base / "project", env=variables, capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout.splitlines()[-1])

    def assert_all(self, said, expected):
        self.assertTrue(said)
        self.assertEqual({name: word for name, word in said.items() if word != expected}, {})

    def test_files(self):
        before = self.state()
        self.assert_all(self.run_guarded("""
            import dbm, shutil, sqlite3, unittest.mock
            temporary = tempfile.gettempdir()
            attempt("remove", lambda: os.remove("file"))
            attempt("replace", lambda: os.replace("file", temporary + "/x"))
            attempt("write", lambda: open(OUT + "/file", "w"))
            attempt("tree", lambda: shutil.rmtree(OUT + "/tree"))
            attempt("hard link", lambda: os.link("file", temporary + "/link"))
            attempt("truncate", lambda: os.truncate("file", 0))
            with unittest.mock.patch("os.getcwd", return_value=temporary):
                attempt("mocked folder", lambda: open("new", "w"))
            memory = sqlite3.connect(":memory:", uri=True)
            os.chdir(temporary)
            for address in ("file:{}?mode=rw", "file://{}", "file:{}?a=1#&mode=memory", "file:{}?mode=memory&mode=rw"):
                attempt(address, lambda: sqlite3.connect(address.format(OUT + "/file"), uri=True).execute("create table t (a)"))
            os.chdir(os.environ["PROJECT"])
            attempt("not an address", lambda: sqlite3.connect("file:plain?mode=memory"))
            attempt("class", lambda: sqlite3.Connection(":memory:"))
            attempt("mode of another name", lambda: sqlite3.connect("file:" + OUT + "/db?x=mode=memory", uri=True))
            if hasattr(socket, "AF_UNIX"):
                attempt("socket", lambda: socket.socket(socket.AF_UNIX).bind(OUT + "/s"))
            for sign in ("attach '{}/db' as other", "vacuum into '{}/db'", "attach ? as other", "vacuum into ?", "attach 'file:{}/db' as other"):
                try:
                    memory.execute(sign.format(OUT), (OUT + "/db",) * sign.count("?"))
                    said[sign] = "ran"
                except sqlite3.Error:
                    said[sign] = "refused"
            if os.name != "nt":
                attempt("open file", lambda: os.chmod(os.open("file", os.O_RDONLY), 0))
                attempt("fifo", lambda: os.mkfifo("fifo"))
                import multiprocessing.forkserver, multiprocessing.util
                attempt("helper", lambda: multiprocessing.util.spawnv_passfds("/bin/sh", ["sh", "-c", "exit"], ()))
                import ctypes
                attempt("every C function", lambda: ctypes.CDLL(None))
                attempt("fork server", lambda: multiprocessing.forkserver.ensure_running())
                folder = os.open(OUT, os.O_RDONLY)
                os.chdir(temporary)
                attempt("remove in a folder", lambda: os.remove("file", dir_fd=folder))
                attempt("open in a folder", lambda: os.open("file", os.O_WRONLY | os.O_TRUNC, dir_fd=folder))
                attempt("make in a folder", lambda: os.mkdir("new", dir_fd=folder))
                os.chdir(os.environ["PROJECT"])
            for name in ("ndbm", "gnu"):
                try:
                    module = __import__("dbm." + name, fromlist=["open"])
                except ImportError:
                    continue
                attempt("dbm " + name, lambda: module.open(OUT + "/shelf", "n"))
        """, PROJECT=str(self.base / "project")), "refused")
        self.assertEqual(self.state(), before)

    @unittest.skipIf(os.name == "nt", "links need a right there")
    def test_a_link_of_the_project_is_its_own_entry(self):
        os.symlink(self.base / "tmp", self.base / "project/link")
        self.assert_all(self.run_guarded("""
            attempt("remove", lambda: os.remove("link"))
            attempt("rename", lambda: os.rename("link", tempfile.gettempdir() + "/x"))
        """), "refused")
        self.assertTrue((self.base / "project/link").is_symlink())

    def test_the_temporary_folder_is_free(self):
        self.assert_all(self.run_guarded("""
            import shutil, sqlite3
            place = tempfile.mkdtemp()
            attempt("write", lambda: open(place + "/a", "w").close())
            attempt("move", lambda: os.replace(place + "/a", place + "/b"))
            attempt("sqlite", lambda: sqlite3.connect(place + "/db").execute("attach '{}/other' as other".format(place)))
            attempt("remove", lambda: shutil.rmtree(place))
            def shared():
                from multiprocessing import shared_memory
                own = shared_memory.SharedMemory(create=True, size=8)
                own.buf[0] = 1
                own.close()
                own.unlink()
            attempt("shared memory of this process", shared)
            attempt("no name", lambda: sqlite3.connect("").close())
            attempt("shared memory", lambda: sqlite3.connect("file:x?mode=memory&cache=shared", uri=True).close())
        """), "ran")

    def test_datagrams(self):
        with socket.socket(type=socket.SOCK_DGRAM) as server:
            server.bind(("127.0.0.1", 0))
            self.assert_all(self.run_guarded("""
                address = ("127.0.0.1", int(os.environ["PORT"]))
                def connected():
                    connection = socket.socket(type=socket.SOCK_DGRAM)
                    connection.connect(address)
                    return connection
                attempt("sendto", lambda: socket.socket(type=socket.SOCK_DGRAM).sendto(b"x", address))
                attempt("send", lambda: connected().send(b"x"))
                attempt("sendall", lambda: connected().sendall(b"x"))
                if hasattr(socket.socket, "sendmsg"):
                    attempt("sendmsg", lambda: connected().sendmsg([b"x"]))
                own = socket.create_server(("127.0.0.1", 0))
                attempt("the same port of another machine", lambda: socket.create_connection(("192.0.2.1", own.getsockname()[1]), 1))
                attempt("the same port of another address here", lambda: socket.create_connection(("127.0.0.2", own.getsockname()[1]), 1))
            """, PORT=str(server.getsockname()[1])), "refused")
            server.settimeout(0.2)
            self.assertRaises(OSError, server.recv, 1)

    def test_own_datagrams(self):
        self.assert_all(self.run_guarded("""
            def echo():
                with socket.socket(type=socket.SOCK_DGRAM) as server, socket.socket(type=socket.SOCK_DGRAM) as client:
                    server.bind(("127.0.0.1", 0))
                    client.settimeout(5)
                    client.sendto(b"x", server.getsockname())
                    server.sendto(b"y", server.recvfrom(1)[1])
                    assert client.recv(1) == b"y"
            attempt("echo", echo)
            if os.name != "nt":
                one, other = socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM)
                attempt("pair", lambda: one.send(b"x"))
        """), "ran")


class UsualRefusalsTest(unittest.TestCase):
    def test_the_usual_of_one_test_does_not_excuse_another(self):
        outcome = process.Outcome(0, "")
        for name in ("a", "b"):
            outcome.items[name] = process.Item(name, name, "", {})
        outcome.refused.update({"a change of x": {"a", "b"}, "the start of y": {"a"}})
        self.assertEqual(trials.leave_usual(outcome, {("a change of x", "a"), ("the start of y", "a")}), {"a change of x"})
        self.assertEqual(outcome.refused, {"a change of x": {"b"}})


if __name__ == "__main__":
    unittest.main()
