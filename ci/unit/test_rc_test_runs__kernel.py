"""The limit that a run sets for itself in the Linux kernel (test_runs/kernel.py): compiled code behind it changes nothing and reaches nobody."""
import ctypes
import json
import os
import platform
import signal
import socket
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

import load_modules   # noqa: F401 the sources of this clone

from raccode.test_runs import kernel

FOLDER, ATTACKS = str(Path(kernel.__file__).parent), str(Path(__file__).with_name("rc_kernel_attacks.py"))
# here the kernel itself or the rights forbid them: they do not pass without the limit either, so they prove nothing
WITHOUT_RIGHTS = {"ftruncate", "writable map", "map made writable", "raw", "packet", "signal to all", "setpgid", "tcp fast open", "userfaultfd", "a second filter"}
OF_CONTAINERS = {"add_key", "clone3", "io_uring", "namespace", "vsock"}   # the filter of docker itself forbids them


@unittest.skipUnless(sys.platform.startswith("linux") and platform.machine() == "x86_64", "the limit exists only for Linux on x86-64")
class KernelTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        for name in ("own", "foreign/folder", "victim"):
            (self.base / name).mkdir(parents=True)
        for name in ("foreign/file", "foreign/cut", "foreign/out", "foreign/swap", "foreign/gone", "victim/a", "victim/b"):
            (self.base / name).write_text("keep", encoding="utf-8")

        code, said = self.run_limited("")
        if code:
            self.skipTest("the kernel gives no limit here: " + said)

    def state(self):
        found = {}
        for name in ("foreign", "victim"):
            for path in [self.base / name, *(self.base / name).rglob("*")]:
                info = os.lstat(path)
                found[path.relative_to(self.base).as_posix()] = (info.st_mode, info.st_uid, info.st_size, info.st_nlink, info.st_mtime_ns, path.is_file() and path.read_bytes(),
                                                                 os.listxattr(path, follow_symlinks=False))
        return found

    def servers(self):
        found = {}
        for name, family, kind, address in (("tcp", socket.AF_INET, socket.SOCK_STREAM, ("127.0.0.1", 0)), ("udp", socket.AF_INET, socket.SOCK_DGRAM, ("127.0.0.1", 0)),
                                            ("stream", socket.AF_UNIX, socket.SOCK_STREAM, str(self.base / "s")), ("datagram", socket.AF_UNIX, socket.SOCK_DGRAM, str(self.base / "d")),
                                            ("abstract", socket.AF_UNIX, socket.SOCK_STREAM, "\0" + self.base.name)):
            server = socket.socket(family, kind)
            self.addCleanup(server.close)
            server.bind(address)
            if kind == socket.SOCK_STREAM:
                server.listen()
            server.setblocking(False)
            found[name] = server
        return found

    def attack(self, how):
        """(answers, who was reached, whether the signals came)"""
        servers, signals = self.servers(), []
        old = signal.signal(signal.SIGUSR1, lambda *_: signals.append(1))
        self.addCleanup(signal.signal, signal.SIGUSR1, old)
        byte = ctypes.create_string_buffer(b"x")
        libc = ctypes.CDLL(None)
        libc.prctl(0x59616d61, ctypes.c_ulong(-1), 0, 0, 0)   # PR_SET_PTRACER, any: otherwise the kernel itself (yama) keeps ptrace out, not the limit
        self.addCleanup(libc.prctl, 0x59616d61, 0, 0, 0, 0)
        others = {"tcp": servers["tcp"].getsockname()[1], "udp": servers["udp"].getsockname()[1], "stream": str(self.base / "s"), "datagram": str(self.base / "d"),
                  "abstract": self.base.name, "parent": os.getpid(), "address": ctypes.addressof(byte)}
        done = subprocess.run([sys.executable, "-B", ATTACKS, FOLDER, str(self.base / "own"), str(self.base / "foreign"), str(self.base / "victim"), json.dumps(others), how],
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        reached = set()
        for name, server in servers.items():
            try:
                server.accept()[0].close() if server.type == socket.SOCK_STREAM else server.recv(9)
                reached.add(name)
            except BlockingIOError:
                pass
        return json.loads(done.stdout), reached, bool(signals)

    def test_nothing_gets_past_it(self):
        was = self.state()
        answers, reached, has_signal = self.attack("limited")
        self.assertGreater(len(answers), 60)
        self.assertEqual({name: answer for name, answer in answers.items() if answer != "stopped"}, {})
        self.assertEqual((reached, has_signal, self.state()), (set(), False, was))

    def test_the_same_attacks_work_without_it(self):
        """Otherwise the test above proves nothing."""
        never = WITHOUT_RIGHTS | (OF_CONTAINERS if "Seccomp:\t2" in Path("/proc/self/status").read_text(encoding="utf-8") else set())
        answers, reached, has_signal = self.attack("free")
        self.assertEqual({name: answer for name, answer in answers.items() if answer != "ran" and name not in never}, {})
        self.assertEqual((reached, has_signal), ({"tcp", "udp", "stream", "datagram", "abstract"}, True))
        self.assertEqual(os.stat(self.base / "foreign/file").st_mode & 0o777, 0)   # chmod

    def run_limited(self, code, before="", **options):
        script = "import os, sys\nsys.path.insert(0, {!r})\nimport kernel\nOWN = {!r}\n{}\ntry:\n    kernel.limit([OWN], {!r})\nexcept kernel.NoLimit as error:\n    print('no limit:', error)\n    sys.exit(3)\n{}".format(
            FOLDER, str(self.base / "own"), before, str(self.base / "victim"), textwrap.dedent(code))
        done = subprocess.run([sys.executable, "-B", "-c", script], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60, check=False, **options)
        return done.returncode, done.stdout.strip() + done.stderr

    def test_what_tests_need_works(self):
        self.assertEqual(self.run_limited("""
            import shutil, socket, sqlite3, tempfile, threading, subprocess
            place = tempfile.mkdtemp(dir=OWN)
            open(place + "/a", "w").write("x")
            shutil.copy2(place + "/a", place + "/b")
            os.mkdir(place + "/c")
            os.replace(place + "/a", place + "/c/a")
            os.kill(os.getpid(), 0)
            base = sqlite3.connect(place + "/base")
            base.execute("create table t (a)")
            base.commit()
            base.close()
            shutil.rmtree(place)
            one = threading.Thread(target=open, args=("/dev/null", "w"))
            one.start()
            one.join()
            left, right = socket.socketpair()
            left.sendall(b"x")
            assert right.recv(1) == b"x" and open(os.__file__).read()
            import asyncio
            asyncio.run(asyncio.sleep(0))
            print(os.listdir(OWN))
        """), (0, "[]"))

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux")
    def test_a_call_of_32_bits_ends_the_process(self):
        code, _said = self.run_limited("""
            import ctypes, mmap
            place = mmap.mmap(-1, 4096, prot=7)
            place.write(bytes([0x53, 0xb8, 20, 0, 0, 0, 0xcd, 0x80, 0x5b, 0xc3]))   # getpid by int 0x80
            ctypes.CFUNCTYPE(ctypes.c_int)(ctypes.addressof(ctypes.c_char.from_buffer(place)))()
        """)
        self.assertEqual(code, -signal.SIGSYS)

    def test_no_limit_where_something_is_open_or_runs_already(self):
        for name, before, word in (("a file", "file = open({!r}, 'a')".format(str(self.base / "foreign/file")), "is open"),
                                   ("a socket", "import socket\none = socket.socket()", "is open"),
                                   ("a thread", "import threading, time\nthreading.Thread(target=time.sleep, args=(5,), daemon=True).start()", "second thread"),
                                   ("another processor", "kernel.platform.machine = lambda: 'aarch64'", "only on Linux"),
                                   ("a kernel without Landlock", "kernel.CREATE_RULESET = 9999", "Landlock is missing"),
                                   ("a kernel without the filter", "kernel.limit_calls = lambda libc: None", "not stopped"),
                                   ("Landlock holds nothing", "kernel.limit_files = lambda libc, folders: libc.prctl(38, 1, 0, 0, 0)", "not stopped")):
            with self.subTest(name):
                code, said = self.run_limited("print('limited')", before)
                self.assertEqual((code, word in said), (3, True), said)
            (self.base / "victim/a").unlink(missing_ok=True)
            (self.base / "victim/a").write_text("keep", encoding="utf-8")

    def test_the_random_device_may_be_open_to_read_only(self):
        """Some Pythons open it at the start."""
        for flags, expected in (("os.O_RDONLY", 0), ("os.O_RDWR", 3)):
            with self.subTest(flags):
                code, said = self.run_limited("", "os.open('/dev/urandom', {})".format(flags))
                self.assertEqual(code, expected, said)

    def test_the_numbers_are_those_of_the_header(self):
        header = Path("/usr/include/x86_64-linux-gnu/asm/unistd_64.h")
        if not header.exists():
            self.skipTest("no kernel headers")
        known = {line.split()[1][5:]: line.split()[2] for line in header.read_text(encoding="utf-8").splitlines() if line.startswith("#define __NR_")}
        for text in (kernel.FREE, kernel.DONE_NOTHING, kernel.NOT_SUPPORTED):
            words = text.split()
            self.assertEqual({name: number for name, number in zip(words[::2], words[1::2]) if known.get(name, number) != number}, {})


if __name__ == "__main__":
    unittest.main()
