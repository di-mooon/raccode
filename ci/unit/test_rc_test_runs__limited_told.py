"""A part of test_rc_test_runs__limited.py: what the report says about calls the kernel refused or that do nothing."""
import unittest
from unittest import mock

from rc_test_projects import BASE, ROWS_ON, found, project, run_tests_command
from test_rc_test_runs__limited import LIBRARY, LimitedCase, setUpModule   # noqa: F401 setUpModule is for unittest

from raccode.test_runs import kernel


class ToldTest(LimitedCase):
    def test_a_change_of_the_mode_does_nothing_so_nobody_is_blamed(self):
        test = "def test_mode(tmp_path):\n    (tmp_path / 'a').touch()\n    act(tmp_path / 'a')\n"
        for call in ("os.chmod(path, 0o600)", "os.utime(path)", "__import__('shutil').copymode(__file__, path)"):
            with self.subTest(call):
                answer, why = self.ask("def act(path):\n    {}\n".format(call), test)
                self.assertEqual((answer["faults"], [finding["code"] for finding in answer["findings"]]), (0, []), answer)
                self.assertIn("did nothing in this run", why)

    def test_what_the_kernel_refuses_is_named(self):
        for body, word in (("__import__('multiprocessing').Lock()", "a lock between processes"), ("connect()", "a connection, also to a server")):
            code = ("import socket\n\n\ndef connect():\n    with socket.create_server(('127.0.0.1', 0)) as server:\n        socket.create_connection(server.getsockname()).close()\n\n\n"
                    "def act(is_on):\n    if is_on:\n        {}\n    return 5\n").format(body)
            with self.subTest(word):
                answer, why = self.ask(code, "def test_on():\n    assert act(True) == 5\n\n\ndef test_off():\n    assert act(False) == 5\n")
                self.assertIn(word, why)
                self.assertEqual([test for test in answer["failing_tests"]], [])

    def test_the_reason_stays_when_another_folder_has_none(self):
        """Every folder with its own pytest.ini has a run of its own, the answer is one."""
        files = {"{}/{}".format(folder, name): text for folder, head in (("one", LIBRARY), ("two", "")) for name, text in (
            ("pytest.ini", "[pytest]\npythonpath = .\n"), ("act_{}.py".format(folder), head + "def act(is_on):\n    return 1 if is_on else 2\n"),
            ("test_{}.py".format(folder), "from act_{} import act\n\n\ndef test_act():\n    assert act(True) == 1\n".format(folder)))}
        with mock.patch.object(kernel.platform, "machine", return_value="aarch64"), project(BASE, files):
            answer = run_tests_command()[1]
        self.assertEqual(answer["faults"], 2, answer)
        self.assertIn("only on Linux", answer["no_kernel_limit"])

    def test_rows_with_a_call_that_does_nothing_are_not_called_one_case(self):
        code = "def act(path, stamp):\n    {}\n    total = stamp * 2\n    if stamp > 5:\n        total += 3\n    if total > 9:\n        total -= 1\n    return total\n"
        test = ("import pytest\n\n\n@pytest.mark.parametrize('stamp, wanted', [(100, 202), (200, 402), (300, 602)])\ndef test_stamp(stamp, wanted):\n"
                "    assert act(__import__('tempfile').gettempdir(), stamp) == wanted\n")
        for call, expected in (("len(path)", 1), ("os.utime(path)", 0)):
            with self.subTest(call):
                answer, why = self.ask(code.format(call), test, ROWS_ON)
                self.assertEqual((len(found(answer, "SAME_PATH_ROWS")), "did nothing in this run" in why), (expected, not expected), answer)
        shared = ("import pytest\n\n\n@pytest.fixture(scope='module')\ndef place():\n    os.utime(__import__('tempfile').gettempdir())\n\n\ndef test_first(place):\n    assert act('', 1) == 2\n\n\n"
                  + test.partition("import pytest\n\n\n")[2].replace("(stamp, wanted)", "(place, stamp, wanted)"))
        answer, _why = self.ask(code.format("len(path)"), shared, ROWS_ON)
        self.assertEqual(found(answer, "SAME_PATH_ROWS"), [])


if __name__ == "__main__":
    unittest.main()
