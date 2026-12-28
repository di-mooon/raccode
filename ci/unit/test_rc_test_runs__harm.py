"""`raccode tests`: what the run must not do to the files, databases, programs and servers of a person."""
import os
import socket
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

import load_modules   # noqa: F401 the sources of this clone
from rc_test_projects import BASE, PRICE, TESTS, project, require_pytest, run_tests_command

from raccode.test_runs import project as checked, trials

setUpModule = require_pytest


class HarmTest(unittest.TestCase):
    """A fault opens a path that the code closes itself: the files and databases of a person must stay."""

    def test_a_fault_cannot_remove_a_file(self):
        code_text = "import os\n\n\ndef clean(path, dry_run):\n    if not dry_run:\n        os.remove(path)\n    return path\n"
        tests = "from shop.files import clean\n\n\ndef test_dry():\n    assert clean('data/prices.csv', True) == 'data/prices.csv'\n"
        with project({**BASE, "data/prices.csv": "1"}, {"shop/files.py": code_text, "tests/test_files.py": tests}) as folder:
            code, answer = run_tests_command()
            self.assertTrue(Path(folder, "data/prices.csv").exists())
        self.assertEqual(code, 0)
        self.assertIn("a change of ", " ".join(gap["why"] for gap in answer["not_measured"]))

    def test_a_test_that_changes_files_judges_only_where_nothing_can_be_lost(self):
        code_text = "def save(path, value):\n    with open(path, 'w') as file:\n        file.write(value)\n    return len(value)\n"
        tests = "from shop.files import save\n\n\ndef test_save():\n    assert save('data/out.txt', 'abc') == 3\n"
        with project({**BASE, "data/out.txt": "1"}, {"shop/files.py": code_text, "tests/test_files.py": tests}):
            _code, answer = run_tests_command()
            self.assertEqual((answer["faults"], answer["findings"]), (0, []))
            self.assertIn("tests-disposable", " ".join(gap["why"] for gap in answer["not_measured"]))
            _code, answer = run_tests_command(REVIEW_TESTS_DISPOSABLE="on")
        self.assertEqual((answer["findings"], answer["not_measured"], answer["faults"]), ([], [], 1))

    def test_programs_servers_and_libraries(self):
        """The fault removes the condition that holds back a program, a foreign server or a signal to another process; one test beside it takes the harmless path."""
        for name, body in {"program": "subprocess.run(['true'])", "shell": "os.system('true')", "server": "socket.create_connection(('127.0.0.1', PORT), 2)",
                           "signal": "os.kill(os.getppid(), 0)", "process": "multiprocessing.Process(target=print).start()", "folder": "os.mkdir('new')",
                           "a new file": "open('new', 'w').close()"}.items():
            with socket.create_server(("127.0.0.1", 0)) as server, self.subTest(name):
                code_text = "import multiprocessing\nimport os\nimport socket\nimport subprocess\n\nPORT = {}\n\n\ndef act(is_on):\n    if is_on:\n        {}\n    return 5\n".format(
                    server.getsockname()[1], body)
                with project(BASE, {"shop/act.py": code_text, "tests/test_act.py": "from shop.act import act\n\n\ndef test_off():\n    assert act(False) == 5\n"}) as folder:
                    _code, answer = run_tests_command()
                    self.assertFalse(Path(folder, "new").exists())
                self.assertIn("stopped before it did harm", " ".join(gap["why"] for gap in answer["not_measured"]))
                server.settimeout(0.05)
                self.assertRaises(TimeoutError, server.accept)

    def test_the_import_of_ctypes_is_no_use_of_it(self):
        """Since Python 3.14 the import of ctypes.util itself opens the C library; a call of CDLL in the code of the project is still forbidden."""
        for name, body, faults in (("only the import", "", 2), ("a call", "ctypes.CDLL(None)\n    ", 0)):
            code_text = "import ctypes\nimport ctypes.util\n\n\ndef size(number):\n    {}if number > 10:\n        return 'big'\n    return 'small'\n".format(body)
            tests = "from shop.size import size\n\n\ndef test_size():\n    assert (size(11), size(1)) == ('big', 'small')\n"
            # without the limit of the kernel: with it faults are made beside the call too, see test_rc_test_runs__limited.py
            with self.subTest(name), mock.patch.object(trials.kernel, "why_not_offered", return_value="no"), project(BASE, {"shop/size.py": code_text, "tests/test_size.py": tests}):
                _code, answer = run_tests_command()
                self.assertEqual((answer["failing_tests"], answer["faults"]), ([], faults), answer["not_measured"])
                self.assertEqual("the tests load ctypes" in " ".join(gap["why"] for gap in answer["not_measured"]), not faults)

    def test_lxml_only_with_another_library(self):
        """lxml writes files past the ban, and a tree can come into a function from anywhere: a project that names it gets no faults."""
        for name, text, expected in (("came with a library", "import json\n", ""), ("an import", "from lxml import etree\n", "shop/xml.py"),
                                     ("by a string", "import importlib\netree = importlib.import_module('lxml.etree')\n", "shop/xml.py")):
            with self.subTest(name), project(BASE, {"shop/xml.py": text}), mock.patch.object(checked.Project, "_probe"):
                self.assertEqual(checked.Project().names_lxml, expected)
                measured = mock.Mock(libraries={"lxml"}, is_django=False, appended=())
                with mock.patch.object(trials.Bench, "memory_of_a_run"):
                    bench = trials.Bench(checked.Project(), "", measured, 0)
                self.assertEqual((bench.may["may_load"], "shop/xml.py does" in bench.without_limit("")), (set() if expected else {"lxml"}, bool(expected)))

    def test_a_fault_never_runs_with_what_nobody_has_seen(self):
        """The second run without a fault may not have happened (the time was up): the faults after it do not get the freedom of a run without a fault."""
        measured = mock.Mock(libraries=set(), is_django=False, appended=(), order={"t.py::a": 0}, passed={"t.py::a"}, failing=set(), startup=0, seconds_of={"t.py::a": 0})
        given = []
        with project(BASE, {}), mock.patch.object(checked.Project, "_probe"), mock.patch.object(trials.Bench, "memory_of_a_run"), mock.patch.object(
                trials, "run_pytest", side_effect=lambda *_a, may, **_k: given.append((may["servers"], may["known_sql"])) or mock.Mock(exit=None, has_made=False)):
            one = checked.Project()
            one.has = {"pytest_cov": False, "pytest_django": False}
            bench = trials.Bench(one, "", measured, 0)
            fault = mock.Mock(file="shop/price.py", text="")
            bench.run({"t.py::a"}, "0", fault)
            bench.run({"t.py::a"}, "0")
            bench.servers, bench.known_sql = [["postgresql", "x"]], ["sign"]
            self.assertIn("no time left", bench.rehearse({"t.py::a"}))
            bench.run({"t.py::a"}, "0", fault)
            bench.servers, bench.known_sql = [["postgresql", "x"]], ["sign"]
            bench.run({"t.py::a"}, "0", fault)
            self.assertEqual(given, [([], []), (None, None), ([], []), ([["postgresql", "x"]], ["sign"])])
            row = {"server": ["postgresql", "x"], "others": ["shop"]}   # in the second run foreign data appeared on the server
            bench.deadline = time.monotonic() + 1000
            done = mock.Mock(exit=0, no_limit="", has_no_guard=False, is_lost=False, too_much="", is_stopped=False, refused={}, pretended={}, unclear_sql={"sign"}, servers=[row], said=set(), states={"a": "passed"})
            done.tests.side_effect = lambda state: {"t.py::a"} if state == trials.PASSED else set()
            with mock.patch.object(bench, "run", return_value=done), mock.patch.dict(os.environ, {trials.SHARED_SERVER: ""}):
                self.assertIn("holds shop", bench.rehearse({"t.py::a"}))
            self.assertEqual((bench.servers, bench.known_sql), (None, None))

    def test_no_list_of_files_does_not_let_lxml_through(self):
        with project(BASE, {}), mock.patch.object(checked.Project, "_probe"), mock.patch.object(checked, "read_git", return_value=""), mock.patch.object(
                checked, "untracked_files", return_value=""):
            self.assertIn("git does not list", checked.Project().names_lxml)

    def test_a_refusal_the_code_lives_with_says_nothing(self):
        code_text = "def note(text):\n    try:\n        with open('note.txt', 'w') as file:\n            file.write(text)\n    except OSError:\n        pass\n    return len(text)\n"
        with project(BASE, {"shop/note.py": code_text, "tests/test_note.py": "from shop.note import note\n\n\ndef test_note():\n    assert note('abc') == 3\n"}):
            _code, answer = run_tests_command()
        self.assertEqual((answer["findings"], answer["not_measured"], answer["faults"]), ([], [], 1))

    def test_a_server_of_the_test_itself_is_no_other_one(self):
        code_text = "import socket\n\n\ndef ask(address, extra):\n    with socket.create_connection(address, 5) as one:\n        return one.recv(10) + extra\n"
        tests = ("import socket\nimport threading\nfrom shop.ask import ask\n\n\ndef test_ask():\n    with socket.create_server(('127.0.0.1', 0)) as server:\n"
                 "        threading.Thread(target=lambda: server.accept()[0].sendall(b'yes'), daemon=True).start()\n        assert ask(server.getsockname(), b'!') == b'yes!'\n")
        with project(BASE, {"shop/ask.py": code_text, "tests/test_ask.py": tests}):
            _code, answer = run_tests_command()
        self.assertEqual((answer["findings"], answer["not_measured"], answer["faults"]), ([], [], 1))

    def test_reports_of_the_project_stay(self):
        before = {**BASE, "pytest.ini": "[pytest]\naddopts = --junitxml=junit.xml --cov=shop --cov-report=xml\n", "junit.xml": "my report"}
        with project(before, {"shop/price.py": PRICE, "tests/test_price.py": TESTS}) as folder:
            code, _answer = run_tests_command()
            self.assertEqual((code, Path(folder, "junit.xml").read_text(encoding="utf-8")), (0, "my report"))
            self.assertFalse(Path(folder, "coverage.xml").exists())

    @unittest.skipUnless(sys.platform.startswith("linux"), "foreign sessions of processes are looked for only in Linux")
    def test_a_server_in_its_own_session_is_ended(self):
        tests = "import subprocess\n\n\ndef test_x():\n    process = subprocess.Popen(['sleep', '300'], start_new_session=True)\n    open('pid', 'w').write(str(process.pid))\n"
        with project(BASE, {"shop/price.py": PRICE, "tests/test_x.py": tests}) as folder:
            run_tests_command()
            state = Path("/proc", Path(folder, "pid").read_text(), "stat")
            self.assertTrue(not state.exists() or ") Z " in state.read_text())

    def test_django_tests_on_the_real_database_are_ended(self):
        settings = "SECRET_KEY = 'x'\nINSTALLED_APPS = ['django.contrib.contenttypes']\nDATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': 'real.sqlite3'}}\n"
        tests = "from django.db import connection\nfrom app import add\n\n\ndef test_add():\n    with connection.cursor() as cursor:\n        cursor.execute('CREATE TABLE lost (id int)')\n    assert add(1)\n"
        conftest = "import os\nimport django\nos.environ['DJANGO_SETTINGS_MODULE'] = 'settings'\ndjango.setup()\n"
        with project({"settings.py": settings, "conftest.py": conftest}, {"app.py": "def add(x):\n    return x + 1\n", "tests/test_app.py": tests}) as folder, \
                mock.patch.object(checked.Project, "_probe", lambda self, probe=checked.Project._probe: {**probe(self), "pytest_django": False}):
            code, answer = run_tests_command(PYTEST_ADDOPTS="-p no:django")
            real = Path(folder, "real.sqlite3")   # SQLite writes the file with the first table
            self.assertFalse(real.exists() and real.stat().st_size)
        self.assertEqual((code, answer["findings"]), (4, []))
        self.assertIn("real.sqlite3", answer["not_measured"][0]["why"])


if __name__ == "__main__":
    unittest.main()
