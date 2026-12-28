"""A part of test_review_checks__base_clone.py: what the server loads into an incomplete copy."""
import os
import signal
import subprocess
import sys
import time
import unittest

from load_modules import REPO, package_source

from raccode import core    # noqa: E402
from test_review_checks__base import ATTENTION
from test_review_checks__base_clone import TestPartialCloneCase


class TestFetchForAPartialClone(TestPartialCloneCase):
    def test_with_the_server_one_request_gets_everything(self):
        copy = self.clone({"a.py": "def a():\n    return 2\n", "n.py": "def n():\n    return 1\n"})
        self.back()
        packs = len(list((copy / ".git/objects/pack").glob("*.pack")))
        whole = self.root / "whole"
        self.git("clone", "-q", "-b", "work", self.origin.as_uri(), str(whole), folder=self.root)
        result = self.run_checks("--base", "origin/main", folder=copy)
        self.assertEqual(self.run_checks("--base", "origin/main", folder=whole).stdout, result.stdout)
        self.assertIn("in 2 changed files", result.stdout.splitlines()[0])
        self.assertNotIn(ATTENTION, result.stdout)
        self.assertEqual([], self.lost(copy))
        self.assertEqual(packs + 1, len(list((copy / ".git/objects/pack").glob("*.pack"))))

    def test_the_reason_why_nothing_was_fetched(self):
        copy = self.clone({"a.py": "def a():\n    return 2\n", "n.py": "def n():\n    return 1\n"})
        self.assertIn("git could not fetch them: fatal: ", self.run_checks("--base", "origin/main", folder=copy).stdout.splitlines()[1])

    def test_a_server_that_does_not_answer(self):
        """Everything that git started ends: an ssh that waits does not hold the check."""
        self.clone({"a.py": "def a():\n    return 2\n"})
        waits = self.root / "waits.py"
        waits.write_text("import subprocess, sys\nsubprocess.run([sys.executable, '-c', 'import time; time.sleep(60)'])\n", encoding="utf-8")
        begin = time.monotonic()
        self.assertEqual("no answer in 1 seconds", core.run_one_fetch([sys.executable, str(waits)], 1))
        self.assertLess(time.monotonic() - begin, 20)

    @unittest.skipIf(os.name == "nt", "a signal of another process ends Python at once there")
    def test_a_stopped_review_stops_git_too(self):
        begun = self.root / "begun"
        waits = "import os, pathlib, time; pathlib.Path({!r}).write_text(str(os.getpid())); time.sleep(60)".format(str(begun))
        # a shell gives a program in the background SIGINT switched off, and Python leaves it so
        code = "import signal, sys; signal.signal(signal.SIGINT, signal.default_int_handler); from raccode import core; core.run_one_fetch([sys.executable, '-c', {!r}], 50)".format(waits)
        for number in (signal.SIGTERM, signal.SIGINT):
            begun.unlink(missing_ok=True)
            review = subprocess.Popen([sys.executable, "-c", code], cwd=self.root, env=package_source.package_environment(REPO), stderr=subprocess.DEVNULL)
            deadline = time.monotonic() + 30
            while not (begun.exists() and begun.read_text()) and time.monotonic() < deadline:
                time.sleep(0.05)
            review.send_signal(number)
            review.wait(timeout=30)
            with self.assertRaises(ProcessLookupError):
                for _attempt in range(100):   # the system takes a moment to clear a process away
                    os.kill(int(begun.read_text()), 0)
                    time.sleep(0.05)

    def test_only_open_ssh_gets_its_option(self):
        for command, wanted in (("ssh", True), ("/usr/bin/ssh -i key", True), ('"C:/Program Files/Git/usr/bin/ssh.exe" -v', True), ("ssh.exe", True),
                                ("plink -batch", False), ("/opt/my-ssh", False), ("'/opt/with space/plink.exe'", False), ("", False)):
            self.assertEqual(wanted, bool(core.OPEN_SSH.match(command)), command)

    def test_the_password_of_the_address_is_not_told(self):
        code = "import sys; sys.exit(\"fatal: unable to access 'https://me:se@cret@host/x.git?private_token=secret/': no\")"
        self.assertEqual("fatal: unable to access 'https://host/x.git': no", core.run_one_fetch([sys.executable, "-c", code], 30))

    def test_the_command_it_names_gets_the_contents(self):
        copy = self.clone({"a.py": "def a():\n    return 2\n"})
        command = self.run_checks("--base", "origin/main", folder=copy).stdout.split("at once: git ")[1].split(",")[0]
        self.back()
        self.git(*command.split(), folder=copy)
        result = self.run_checks("--base", "origin/main", folder=copy)
        self.assertEqual(0, result.returncode)
        self.assertNotIn(ATTENTION, result.stdout)
        self.assertIn("in 1 changed files", result.stdout.splitlines()[0])

    def test_the_program_that_runs_the_checks_may_fetch_afterwards(self):
        code = "import os; from raccode.__main__ import main; main(['--version']); print([name for name in os.environ if name.startswith('GIT_')])"
        environment = {name: value for name, value in package_source.package_environment(REPO).items() if not name.startswith("GIT_")}
        result = subprocess.run([sys.executable, "-c", code], cwd=self.root, env=environment, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual("[]", result.stdout.splitlines()[-1], result.stderr)

    def test_the_command_for_copies(self):
        copy = self.clone({"a.py": "def a():\n    return 2\n", "n.py": "def n():\n    return 1\n"})
        environment = dict(os.environ, PYTHONPATH=str(package_source.package_folder(REPO).parent))
        for base, words in (("origin/main", "lacks the contents in the base of 2 files: a.py, gone.py."), ("develop", "--changed develop was not used: git knows no such commit")):
            result = subprocess.run([sys.executable, "-m", "raccode.clones", ".", "--no-cache", "--changed", base], cwd=copy, env=environment,
                                    capture_output=True, text=True, encoding="utf-8", timeout=120)
            self.assertEqual(0, result.returncode, result.stderr)
            self.assertIn(words, result.stdout.splitlines()[0])
        self.assertEqual(self.missing, self.lost(copy))

    def test_a_sparse_checkout_of_a_whole_project(self):
        (self.origin / "far").mkdir()
        copy = self.clone({"far/f.py": "def f():\n    return 1\n"}, "--sparse")
        result = self.run_checks("--all", folder=copy)
        self.assertTrue(result.stdout.splitlines()[1].startswith(ATTENTION + "not checked, not on the disk (a sparse checkout): 1 file: far/f.py"), result.stdout)


if __name__ == "__main__":
    unittest.main()
