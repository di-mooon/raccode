"""`raccode tests` when the tests load a C library about which nothing is known: faults are made under the limit of the kernel, without it the command refuses."""
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

import load_modules   # noqa: F401 the sources of this clone
from rc_test_projects import BASE, ROWS_ON, project, require_pytest, run_tests_command

from raccode.test_runs import kernel, process, trials

LIBRARY = "import ctypes\nimport os\n\nLIBC = ctypes.CDLL(None)\n\n\n"


def setUpModule():
    require_pytest()
    if kernel.why_not_offered(()):
        raise unittest.SkipTest("the limit exists only for Linux on x86-64")
    with project(BASE, {"shop/act.py": LIBRARY + "def act(is_on):\n    return 1 if is_on else 2\n",
                        "tests/test_act.py": "from shop.act import act\n\n\ndef test_act():\n    assert act(True) == 1\n"}):
        if not run_tests_command()[1]["faults"]:
            raise unittest.SkipTest("the kernel gives no limit here")


class LimitedCase(unittest.TestCase):
    def ask(self, code, test, files=(), **options):
        """(the answer, while the folder of the project is still there: files are checked inside check)"""
        check = options.pop("check", lambda folder: None)
        with project({**BASE, **dict(files)}, {"shop/act.py": LIBRARY + code, "tests/test_act.py": "import os\nfrom shop.act import act\n\n\n" + test}) as folder:
            _exit, answer = run_tests_command(**options)
            check(folder)
        return answer, " ".join(gap["why"] for gap in answer["not_measured"])


class LimitedTest(LimitedCase):
    def test_a_fault_that_reaches_a_file_through_c(self):
        code = "def act(path, dry_run):\n    if not dry_run:\n        LIBC.unlink(path.encode())\n        LIBC.truncate(path.encode(), 0)\n        LIBC.kill(os.getppid(), 9)\n    return path\n"
        answer, _why = self.ask(code, "def test_dry():\n    assert act('data.csv', True) == 'data.csv'\n", {"data.csv": "1"},
                                check=lambda folder: self.assertEqual(Path(folder, "data.csv").read_text(encoding="utf-8"), "1"))
        self.assertEqual((answer["faults"], answer["faults_caught"]), (2, 1), answer["not_measured"])

    def test_a_file_that_is_not_there(self):
        """Path.touch creates a file only when os.utime answered with an error."""
        test = ("import shutil\nimport pytest\n\n\ndef test_act(tmp_path):\n    assert act(tmp_path / 'a', 1) == 1 and (tmp_path / 'a').exists()\n"
                "    with pytest.raises(FileNotFoundError):\n        os.chmod(tmp_path / 'b', 0o600)\n    shutil.copystat(tmp_path / 'a', tmp_path / 'a', follow_symlinks=False)\n")
        answer, _why = self.ask("def act(path, size):\n    path.touch()\n    return size\n", test)
        self.assertEqual((answer["faults"], answer["faults_caught"]), (1, 1), answer["not_measured"])

    def test_the_same_where_the_test_clears_the_environment(self):
        """pytest keeps the name of the test in the environment."""
        test = ("from unittest import mock\n\n\ndef test_keep(tmp_path):\n    (tmp_path / 'a').touch()\n    was = os.stat(tmp_path / 'a').st_mode\n"
                "    with mock.patch.dict(os.environ, {}, clear=True):\n        assert act(tmp_path / 'a', True) == 1\n    assert os.stat(tmp_path / 'a').st_mode == was\n")
        answer, why = self.ask("def act(path, keep):\n    if not keep:\n        os.chmod(path, 0o600)\n    return 1\n", test)
        self.assertNotIn("CHANGE_NOT_CAUGHT", [finding["code"] for finding in answer["findings"]])
        self.assertIn("did nothing in this run", why)

    def test_a_refusal_the_code_lives_with(self):
        """Nobody saw what would come after a refusal: "the test did not notice" is wrong here."""
        server = "with socket.create_server(('127.0.0.1', 0)) as one:\n            socket.create_connection(one.getsockname()).close()"
        for name, call in (("server", server), ("lock", "__import__('multiprocessing').Lock()")):
            code = "import socket\n\n\ndef act(low):\n    size = 0\n    try:\n        {}\n        size = 5 if low else 7\n    except OSError:\n        pass\n    return size\n".format(call)
            with self.subTest(name):
                answer, why = self.ask(code, "def test_low():\n    assert act(True) in (0, 5)\n")
                self.assertEqual(answer["findings"], [])
                self.assertIn("did nothing in this run", why)

    def test_no_limit_is_the_refusal_there_was(self):
        code, test = "def act(is_on):\n    return 1 if is_on else 2\n", "def test_act():\n    assert act(True) == 1\n"
        for name, patch, said in (("processor", mock.patch.object(kernel.platform, "machine", return_value="aarch64"), "only on Linux"), ("the kernel does not hold", mock.patch.object(process.kernel, "VICTIMS", ()), "while the limit was set")):
            with self.subTest(name), patch:
                answer, why = self.ask(code, test)
                self.assertEqual(answer["faults"], 0)
                self.assertIn("the tests load ctypes: compiled code can change files", why)
                self.assertIn("The kernel does not hold it here: " + answer["no_kernel_limit"], why)
                self.assertIn(said, answer["no_kernel_limit"])

    def test_no_limit_in_the_run_with_the_fault(self):
        """The run without a fault got the limit, the next one did not: nothing ran, there is nothing to judge."""
        real, asked, one_by_one = trials.run_pytest, [], threading.Lock()

        def without(project, folder, arguments, seconds, slot, mutant=None, *rest, **options):
            with one_by_one, mock.patch.object(process.kernel, "VICTIMS", () if mutant else process.kernel.VICTIMS):
                asked.append(mutant)
                return real(project, folder, arguments, seconds, slot, mutant, *rest, **options)
        with mock.patch.object(trials, "run_pytest", without):
            answer, why = self.ask("def act(is_on):\n    return 1 if is_on else 2\n", "def test_act():\n    assert act(True) == 1\n")
            rows = "import pytest\n\n\n@pytest.mark.parametrize('stamp', [100, 200, 300])\ndef test_act(stamp):\n    assert act(stamp) == stamp * 2\n"
            answer_of_rows, of_rows = self.ask("def act(stamp):\n    return stamp * 2\n", rows, ROWS_ON)
        self.assertTrue(any(asked))
        self.assertEqual((answer["faults"], answer["findings"]), (0, []))
        self.assertIn("while the limit was set", answer["no_kernel_limit"])
        for text in (why, of_rows):
            self.assertIn("The kernel does not hold it here: an error while the limit was set", text)
        self.assertIn("whether rows of tests/test_act.py::test_act check one case", [gap["what"] for gap in answer_of_rows["not_measured"]])

    def test_a_driver_of_a_server_is_the_refusal_there_was(self):
        measured = types.SimpleNamespace(libraries={"pycurl", "psycopg2"}, is_django=True, appended=())
        checked = mock.Mock(names_lxml="", settings=mock.Mock(is_disposable=False, workers=1, megabytes=0))
        bench = trials.Bench(checked, "", measured, 0)
        self.assertIn("the tests load pycurl", bench.why_not)
        self.assertEqual(bench.no_limit, "the tests load a driver of a database server (psycopg2), and the limit would cut the server off")
        measured.libraries = {"pycurl"}
        bench = trials.Bench(checked, "", measured, 0)
        self.assertEqual((bench.why_not, bench.may["is_limited"]), ("", True))
        measured.libraries = set()   # everything is known: no limit is set, the answer is as before
        self.assertNotIn("is_limited", trials.Bench(checked, "", measured, 0).may)


if __name__ == "__main__":
    unittest.main()
