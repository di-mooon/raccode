"""A part of test_review_checks__workers.py: rounds of workers and workers under watch."""
import contextlib
import io
import os
import pickle
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_review_checks__workers import EMPTY_TREE
from raccode import processes, run


def part_told(paths):
    return [[path, os.getpid()] for path in paths]


def part_of_a_broken_worker(paths):
    """The first worker that gets the file is ended by the system."""
    if "b.py" in paths and not os.path.exists("seen"):
        Path("seen").write_text("", encoding="utf-8")
        os._exit(1)
    return part_told(paths)


def part_with_a_deadly_file(paths):
    if "m5.py" in paths:
        os._exit(1)
    return part_told(paths)


def part_with_an_endless_file(paths):
    if "b.py" in paths:
        run.time.sleep(600)
    return part_told(paths)


def always_broken(_paths):
    os._exit(1)


HALF_STARTED = """
import multiprocessing.process, sys, threading, time
from unittest import mock
sys.path.insert(0, {source!r})
from raccode import run

if __name__ == "__main__":
    way, step, is_giant = {way!r}, {step!r}, {is_giant!r}
    starts, start, start_thread = [], multiprocessing.process.BaseProcess.start, threading.Thread.start

    def second_fails(process):
        starts.append(process)
        if len(starts) == 2:
            raise BlockingIOError("no more processes")
        start(process)

    def thread_fails(thread):
        if "executor" in repr(getattr(thread, "_target", None)).lower() or "Executor" in type(thread).__name__:
            raise RuntimeError("can't start new thread")
        start_thread(thread)
    with mock.patch.object(run, "can_fork", return_value=way == "fork"), mock.patch.object(run, "parallel_worker_count", return_value=3), \\
            mock.patch.object(run, "whole_check_places", return_value=0), mock.patch.object(run.os, "cpu_count", return_value=8), \\
            mock.patch.object(run, "PART_OF_GIANT", 1), \\
            mock.patch.object(multiprocessing.process.BaseProcess, "start", second_fails if step == "process" else start), \\
            mock.patch.object(threading.Thread, "start", thread_fails if step == "thread" else start_thread):
        files = ["{{}}.md".format(number) for number in range(12)]
        workers = run.Workers([], [], {{path: set() for path in files}}, "", None, False)
        workers.deadline = time.monotonic() + 60 if is_giant else None
        workers.start()
        found = workers.check_files(files)
        workers.close()
    print(None if found is None else len(found), len(multiprocessing.active_children()))
"""


class HalfStarted(unittest.TestCase):
    """The second worker, or the thread that serves them, cannot start: the first one waits for work and nobody ends it."""

    def run_it(self, **values):
        with tempfile.TemporaryDirectory() as folder:
            script = os.path.join(folder, "half.py")
            with open(script, "w", encoding="utf-8") as file:
                file.write(HALF_STARTED.format(source=os.path.dirname(os.path.dirname(os.path.abspath(run.__file__))), **values))
            return subprocess.run([sys.executable, script], cwd=folder, capture_output=True, text=True, timeout=90)

    def test_the_run_ends_and_says_so(self):
        for way in ("fork", "spawn") if run.sys.platform.startswith("linux") else ("spawn",):
            for step in ("process", "thread"):
                with self.subTest(way=way, step=step):
                    ended = self.run_it(way=way, step=step, is_giant=False)
                    self.assertEqual((0, "12 0"), (ended.returncode, ended.stdout.strip()), ended.stderr)   # the first worker does it all

    @unittest.skipUnless(run.sys.platform.startswith("linux"), "a giant project is read by forks")
    def test_a_giant_project(self):
        ended = self.run_it(way="fork", step="process", is_giant=True)
        self.assertEqual((0, "12 0"), (ended.returncode, ended.stdout.strip()), ended.stderr)   # the first worker does it all
        ended = self.run_it(way="fork", step="thread", is_giant=True)
        self.assertEqual((0, "12 0"), (ended.returncode, ended.stdout.strip()), ended.stderr)


@unittest.skipUnless(run.sys.platform.startswith("linux"), "fork")
class RoundsOfWorkers(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder.name)
        self.files = ["a.py", "tests/test_a.py", "b.py", "notes.md", "c.py"]
        self.workers = run.Workers([], [], {}, EMPTY_TREE, None, False)
        self.addCleanup(self.workers.close)
        self.workers.deadline = run.time.monotonic() + 60

    def check(self, part, counts=2, size=1):
        with mock.patch.object(run, "check_files_part", part), mock.patch.object(run, "PART_OF_GIANT", size), contextlib.redirect_stderr(io.StringIO()) as said, \
                mock.patch.object(run, "parallel_worker_count", return_value=counts), mock.patch.object(run.os, "cpu_count", return_value=8):
            return [result[0] for result in self.workers.check_files(self.files)], "a worker of the files failed" in said.getvalue()

    def test_order_of_the_files(self):
        self.assertEqual((self.files, False), self.check(part_told))
        self.assertEqual([], self.workers.left_out)

    def test_one_worker_when_memory_is_short(self):
        self.assertEqual((self.files, False), self.check(part_told, counts=1))

    def test_workers_start_anew_when_memory_gets_short(self):
        self.files = ["m{}.py".format(number) for number in range(9)]
        with mock.patch.object(run, "is_memory_short", return_value=True), mock.patch.object(run, "PARTS_PER_WORKER", 1), \
                mock.patch.object(self.workers, "_file_workers", wraps=self.workers._file_workers) as started:
            self.assertEqual((self.files, False), self.check(part_told))
        self.assertEqual(3, started.call_count)

    def test_an_ended_worker(self):
        self.assertEqual((self.files, True), self.check(part_of_a_broken_worker))

    def test_workers_that_always_end(self):
        self.assertEqual([], self.check(always_broken)[0])
        self.assertEqual((sorted(self.files), []), (sorted(self.workers.broken), self.workers.left_out))
        self.assertEqual(["NOT CHECKED: 5 files, the process that checked them was ended, failed, took too long or could not be started: " + ", ".join(self.workers.broken)], list(run.left_out_notes(self.workers)))

    def test_a_file_that_ends_its_worker_is_the_only_one_lost(self):
        self.files = ["m{}.py".format(number) for number in range(12)]
        found, is_said = self.check(part_with_a_deadly_file, size=4)
        self.assertEqual(([path for path in self.files if path != "m5.py"], True), (found, is_said))
        self.assertEqual((["m5.py"], []), (self.workers.broken, self.workers.left_out))

    def test_workers_that_cannot_start(self):
        with mock.patch.object(run, "Worker", side_effect=BlockingIOError), mock.patch.object(run.time, "sleep"), contextlib.redirect_stderr(io.StringIO()) as said:
            self.assertIsNone(self.workers.check_files(self.files))
        self.assertEqual((run.MAX_USELESS_STARTS, [], []), (said.getvalue().count("could not be started"), self.workers.broken, self.workers.left_out))

    def test_a_worker_that_ends_in_the_middle_of_its_answer(self):
        """Such an answer cannot be read to its end: to wait for the rest would be to wait forever."""
        def half_an_answer(pipe, *_rest):
            pipe.recv()
            os.write(pipe.fileno(), (1000).to_bytes(4, "big") + b"abc")
            os._exit(1)
        with mock.patch.object(processes, "answer_questions", half_an_answer):
            self.assertEqual(([], True), self.check(part_told))
        self.assertEqual(sorted(self.files), sorted(self.workers.broken))

    def test_a_file_that_takes_too_long(self):
        self.workers.deadline = run.time.monotonic() + 2
        with mock.patch.object(run, "LAST_PARTS_SECONDS", 1):
            began = run.time.monotonic()
            found, is_said = self.check(part_with_an_endless_file)
        self.assertLess(run.time.monotonic() - began, 30)
        self.assertEqual((["a.py", "tests/test_a.py", "notes.md", "c.py"], False, ["b.py"]), (found, is_said, self.workers.broken))
        self.assertEqual([], self.workers.left_out)

    def test_a_slow_file_does_not_hold_the_others(self):
        """One file does not end: its worker is stopped, the other files of the part are checked, it is named apart."""
        self.files = ["b.py"] + ["m{}.py".format(number) for number in range(9)]
        for counts in (1, 2):
            with self.subTest(counts), mock.patch.object(run, "FILE_SECONDS", 1):
                self.workers.broken, began = [], run.time.monotonic()
                self.assertEqual((self.files[1:], True), self.check(part_with_an_endless_file, counts=counts, size=4))
                self.assertEqual((["b.py"], []), (self.workers.broken, self.workers.left_out))
                self.assertLess(run.time.monotonic() - began, 30)

    def test_a_slow_part_keeps_what_is_done(self):
        """The time limit is for a file: a part of many slow files is checked to its end."""
        def slow(paths):
            run.time.sleep(.3)
            return part_told(paths)
        self.files = ["m{}.py".format(number) for number in range(12)]
        with mock.patch.object(run, "FILE_SECONDS", 2):
            self.assertEqual((self.files, False), self.check(slow, counts=1, size=12))
        self.assertEqual(([], []), (self.workers.broken, self.workers.left_out))

    def test_no_time_for_the_second_try(self):
        """A file that failed is named as failed, not as "the project is too large"."""
        def fails(paths):
            if "b.py" in paths:
                raise ValueError("odd code")
            run.time.sleep(3)
            return part_told(paths)
        self.files, self.workers.deadline = ["b.py", "m.py", "n.py"], run.time.monotonic() + 2
        self.assertEqual((["m.py"], True), self.check(fails, counts=1))
        self.assertEqual((["b.py"], ["n.py"]), (self.workers.broken, self.workers.left_out))

    def test_an_answer_that_cannot_be_read(self):
        worker = run.Worker(run.answer_question)
        worker.give([])
        with mock.patch.object(worker, "answers", mock.Mock(**{"recv.side_effect": MemoryError("too big")})):
            self.assertEqual((None, "MemoryError: too big", True), (*worker.answer(), worker.is_ended))
        self.assertFalse(worker.process.is_alive())

    def test_a_search_that_is_stopped_gives_what_it_has_proven(self):
        def slow(_name, _python_files, _paths, hand_over):
            hand_over(["equal"])
            run.time.sleep(600)
        self.workers.names, self.workers.deadline = ["copies"], run.time.monotonic() + 3
        with mock.patch.object(run, "search_whole_project", slow), mock.patch.object(run, "let_trees_go"):
            self.workers.start()
            self.assertEqual(["equal"], self.workers.found("copies"))
        notes = list(run.left_out_notes(self.workers))
        self.assertEqual(1, len(notes))
        self.assertIn("Of them only sure copies of whole functions are in the report; equal parts and similar functions are not. The rest: one run for each folder", notes[0])

    def test_a_search_that_cannot_start(self):
        self.workers.names = ["copies"]
        with mock.patch.object(run, "ForkedSearch", side_effect=BlockingIOError):
            self.workers.start()
        self.assertIsNone(self.workers.found("copies"))
        self.assertEqual(["copies"], list(self.workers.crashed))
        self.workers.deadline = 0   # the time is over: it is still told once
        self.assertIsNone(self.workers.found("copies"))
        self.assertEqual([], self.workers.unfinished)

    def test_a_search_that_fails(self):
        def fails(*_rest):
            raise ValueError("odd code")
        self.workers.names = ["copies"]
        with mock.patch.object(run, "search_whole_project", fails), mock.patch.object(run, "whole_check_places", return_value=0):
            self.workers.start()
            self.assertIsNone(self.workers.found("copies"))
        self.assertEqual(["FAILED, nothing of it is in the report: the search for copies of functions and classes (ValueError: odd code)"], list(run.left_out_notes(self.workers)))

    def test_time_is_over(self):
        self.workers.deadline = run.time.monotonic()
        self.assertEqual([], self.check(part_told)[0])
        self.assertEqual(["notes.md", "a.py", "b.py", "c.py", "tests/test_a.py"], self.workers.left_out)   # tests are the first to be left out


def told_or_killed(pipe, _parent_pid, _answer_to, _begin, _arguments):
    """The process of a worker that the system ends at b.py: before its answer, in the middle of it, after it."""
    while True:
        for _kind, paths in pipe.recv():
            data, moment = pickle.dumps(([[path, os.getpid(), "", (), (), {}, {}] for path in paths], None)), Path("moment").read_text(encoding="utf-8") if "b.py" in paths else ""
            if moment == "in the middle":
                os.write(pipe.fileno(), len(data).to_bytes(4, "big") + data[:9])
            if moment in ("before", "in the middle"):
                os.kill(os.getpid(), 9)
            pipe.send_bytes(data)
            if moment == "after":
                os.kill(os.getpid(), 9)


def all_killed(_pipe, *_rest):
    os.kill(os.getpid(), 9)


@unittest.skipIf(os.name == "nt", "SIGKILL")
class WatchedWorkers(unittest.TestCase):
    """An ordinary run: the system killed a worker. The run ends and names one file, the others are checked."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder.name)
        self.files = ["b.py"] + ["m{}.py".format(number) for number in range(30)]

    def check(self, way, process, counts=2):
        """(the files with an answer, those that come back for this process, the Notes)"""
        with mock.patch.object(run, "can_fork", return_value=way == "fork"), mock.patch.object(processes, "answer_questions", process), \
                mock.patch.object(run, "parallel_worker_count", return_value=counts), mock.patch.object(run.os, "cpu_count", return_value=8), \
                mock.patch.object(run, "whole_check_places", return_value=0), contextlib.redirect_stderr(io.StringIO()):
            workers = run.Workers([], [], {}, "", None, False)
            self.addCleanup(workers.close)
            workers.start()
            found, began = workers.check_files(self.files), run.time.monotonic()
            workers.close()
            self.assertLess(run.time.monotonic() - began, 20)
        if found is None:
            return None, [], list(run.left_out_notes(workers))
        return [result[0] for result in found if result[2] is not None], [result[0] for result in found if result[2] is None], list(run.left_out_notes(workers))

    WAYS = ("fork", "spawn") if run.sys.platform.startswith("linux") else ("spawn",)

    def test_a_killed_worker(self):
        for way in self.WAYS:
            for moment in ("before", "in the middle", "after"):
                with self.subTest(way=way, moment=moment):
                    Path("moment").write_text(moment, encoding="utf-8")
                    found, here, notes = self.check(way, told_or_killed)
                    self.assertEqual([], here)
                    if moment == "after":
                        self.assertEqual((self.files, []), (found, notes))
                    else:
                        self.assertEqual(self.files[1:], found)
                        self.assertEqual(["NOT CHECKED: 1 files, the process that checked them was ended, failed, took too long or could not be started: b.py"], notes)

    def test_every_worker_is_killed(self):
        """No worker answered: this process checks the files, as it does where there are no processes."""
        for way in self.WAYS:
            with self.subTest(way):
                self.assertEqual((None, [], []), self.check(way, all_killed))

    def test_a_worker_that_does_not_answer(self):
        with mock.patch.object(run, "PART_SECONDS", .5), mock.patch.object(run, "SECONDS_FOR_ONE_MORE", 0):
            for way in self.WAYS[:1]:
                Path("moment").write_text("before", encoding="utf-8")
                found, here, notes = self.check(way, told_or_silent)
        self.assertEqual((self.files[1:], [], 1), (found, here, len(notes)))

    def test_a_file_that_raises_beside_a_deadly_one(self):
        """A worker outlived the file on which the check failed: the main process checks this file, and only the one that killed a worker is named."""
        found, here, notes = self.check(self.WAYS[0], killed_and_raised)
        self.assertEqual((self.files[2:], ["m0.py"], 1), (found, here, len(notes)))
        self.assertTrue(notes[0].endswith(": b.py"))

    def test_nothing_is_named_when_this_process_checks_all(self):
        """A file was named already, then the processes ran out and none answered: everything is checked here, there is nothing to name."""
        workers, self.files = run.Workers([], [], {}, "", None, False), ["b.py", "m0.py"]
        self.addCleanup(workers.close)
        ends = {("b.py", "m0.py"): (None, "ended", True), ("b.py",): (None, "ended", True), ("m0.py",): (None, "odd", False)}

        class Failing:
            def __init__(self):
                self.left = 4

            def submit(self, question, _seconds):
                self.left -= 1
                task = processes.Task(self, question, None)
                task.tell(*(ends[tuple(question[1])] if self.left else (None, "no process could be started", False, False)))
                return task
            wait_for_one = staticmethod(lambda tasks: tasks[0])
            cancel = close = lambda *_rest: None
        workers.pool, workers.broken = Failing(), ["m0.py"]
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertIsNone(workers._check_parts([self.files]))
        self.assertEqual([], workers.broken)


def killed_and_raised(pipe, *_rest):
    while True:
        for _kind, paths in pipe.recv():
            if "b.py" in paths:
                os.kill(os.getpid(), 9)
            pipe.send((None, "odd code") if "m0.py" in paths else ([[path, os.getpid(), "", (), (), {}, {}] for path in paths], None))


def told_or_silent(pipe, *_rest):
    while True:
        for _kind, paths in pipe.recv():
            if "b.py" in paths:
                run.time.sleep(600)
            pipe.send(([[path, os.getpid(), "", (), (), {}, {}] for path in paths], None))


if __name__ == "__main__":
    unittest.main()
