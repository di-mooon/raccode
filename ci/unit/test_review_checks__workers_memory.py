"""A part of test_review_checks__workers.py: files without an end and lack of memory."""
import contextlib
import functools
import gc
import io
import os
import re
import subprocess
import sys
import tempfile
import unittest
import weakref
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from test_review_checks__workers import EMPTY_TREE
from raccode import core, index, processes, run, shared, source, syntax
from raccode.model import index as model_index
from raccode.model.index import ProjectFiles
from raccode.names import api as names_api
from raccode.rules import loops


class MemoryShortForWorkers(unittest.TestCase):
    @unittest.skipUnless(run.sys.platform.startswith("linux"), "fork")
    def test_asked_again_later(self):
        """Memory ran out during the searches: the files go here, and after FILES_TO_NEXT_TRY files the workers are tried again."""
        workers = run.Workers([], [], {}, EMPTY_TREE, None, False)
        self.addCleanup(workers.close)
        with mock.patch.object(run, "parallel_worker_count", return_value=1), mock.patch.object(run.os, "cpu_count", return_value=8):
            self.assertIsNone(workers.check_files(["a.py"] * 500))
        self.assertEqual([False, True], [workers.may_take(500 - checked) for checked in (99, 100)])


class NoEndlessFile(unittest.TestCase):
    """A file whose check does not end, without processes: it is stopped, the file is named, the others are checked."""

    def check(self, work):
        checked, findings = [], run.FindingList()

        def check_one_file(path, *_rest):
            if path == "b.py":
                work()
            checked.append(path)
            return True
        workers = run.Workers([], [], {}, "", None, False)
        self.addCleanup(workers.close)
        files = ["a.py", "b.py", "c.py"]
        before = processes.signal.getsignal(getattr(processes.signal, "SIGPROF", processes.signal.SIGTERM))
        with mock.patch.object(run, "SECONDS_FOR_A_FILE", .3), mock.patch.object(run, "check_one_file", check_one_file), mock.patch.object(run.os, "cpu_count", return_value=1):
            count = run.check_files(files, {path: set() for path in files}, "", None, findings, [], [], workers)
        self.assertEqual(before, processes.signal.getsignal(getattr(processes.signal, "SIGPROF", processes.signal.SIGTERM)))
        self.assertEqual((2, ["a.py", "c.py"]), (count, checked))
        self.assertEqual([("b.py", "CHECKS_SKIPPED")], [(finding[1], finding[3]) for finding in findings.findings])

    @staticmethod
    def endless():
        while True:
            try:
                sum(range(1000))
            except Exception:   # the checks catch what the code they read throws at them
                pass

    def test_a_loop(self):
        self.check(self.endless)

    @unittest.skipUnless(hasattr(processes.signal, "setitimer"), "no timer of the processor time")
    def test_a_regular_expression(self):
        self.check(lambda: re.match("(a+)+$", "a" * 60 + "b"))

    def test_without_a_timer_of_the_system(self):
        with mock.patch.object(processes, "hasattr", lambda _module, _name: False, create=True):
            self.check(self.endless)

    def test_a_slow_computer(self):
        """The work counts, not the time on the clock: waiting does not take a file away."""
        self.assertEqual((None, True), processes.is_in_time(.3, run.time.sleep, 1))

    def test_nothing_half_learned_stays(self):
        """A stop in the middle of an answer: the table is half full, a stub stands in place of the answer. The next file asks again."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder.name)
        Path("a.py").write_text("def pay(order):\n    save(order)\n", encoding="utf-8")
        shared.keep_branch({"a.py": {2}}, False)
        self.addCleanup(shared.forget_model)
        index.parsed_repository_file("a.py").calls_by_name = {}
        shared.forget_half_learned()
        self.assertEqual(1, len(syntax.calls_to(index.parsed_repository_file("a.py"), "save")))
        self.assertTrue(shared.is_in_branch("a.py", 2))
        stopped = mock.Mock(**{"model_ancestors.side_effect": processes.TooLong})
        with self.assertRaises(processes.TooLong):
            loops.is_lookup_table("Status", stopped)
        self.assertNotIn("Status", loops.LOOKUP_TABLE_CACHE)

    def test_no_lock_stays_taken(self):
        """A stop in a loop that takes the lock of the parsed files or a place for a process all the time: the lock is free afterwards."""
        def forever(work):
            while True:
                work()

        def take_a_place():
            with mock.patch.object(core.subprocess, "run", side_effect=OSError):
                forever(lambda: core.run_process(["git"]))
        for work in (lambda: forever(lambda: index.parsed_repository_file("none.py")), take_a_place):
            for _time in range(40):
                self.assertEqual((None, False), processes.is_in_time(.01, work))
                self.assertFalse(index._parsed_lock.locked())
                self.assertEqual(4, core.PROCESS_SLOTS._value)

    def test_every_cache_goes(self):
        """A cache that keeps nodes of trees that are gone would not know the nodes of new ones."""
        made = []

        class Holder:
            @functools.lru_cache(maxsize=None)   # noqa: B019
            def read(self):
                made.append(self)
        holder, kept = Holder(), functools.lru_cache(maxsize=None)(lambda: made.append(1))
        with mock.patch.object(loops, "some_cache", kept, create=True), mock.patch.object(loops, "Holder", Holder, create=True):
            for _time in range(2):
                holder.read(), kept(), holder.read(), kept()
                shared.forget_half_learned()
        self.assertEqual(4, len(made))

    def test_the_model_goes(self):
        """The checks of names kept the model until the end of the run: after memory ran out there was no room left for the report."""
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "a.py").write_text("class Order:\n    pass\n", encoding="utf-8")
            model = shared.ProjectModel(folder, cache_dir=False)
            names_api.name_checks(model)
            left = weakref.ref(model)
            del model
            shared.forget_half_learned()
            gc.collect()
            self.assertIsNone(left())

    def test_a_check_of_the_callers(self):
        findings = run.FindingList()

        def endless(findings):
            self.endless()

        def told(findings):
            findings.add(run.CHECK, "a.py", 1, "SOME_CODE", "text", "fix")
        with mock.patch.object(run, "SECONDS_FOR_A_FILE", .3):
            run.run_deferred_checks([endless, told], findings)
        self.assertEqual(["CHECKS_SKIPPED", "SOME_CODE"], [finding[3] for finding in findings.findings])


def without_memory(*_arguments, **_keywords):
    raise MemoryError


SMALL_RUN = """
import resource, sys
sys.path.insert(0, sys.argv.pop(1))
resource.setrlimit(resource.RLIMIT_DATA, (300 << 20, 300 << 20))
from raccode import cli
sys.exit(cli.main())
"""


class NoMemory(unittest.TestCase):
    """Memory ran out for one file or one search: it is named, the rest of the report comes out."""

    def setUp(self):
        run.unchecked_for_memory.clear()
        self.addCleanup(run.unchecked_for_memory.clear)
        self.addCleanup(shared.forget_model)

    def test_one_check(self):
        findings = run.FindingList()
        run.run_check(without_memory, "gone.py", set(), findings)
        run.run_check(lambda told: told.add("CHECK", "a.py", 1, "SOME_CODE", "text", "fix"), findings)
        self.assertEqual(["SOME_CODE"], [finding[3] for finding in findings.findings])
        self.assertEqual(["NOT CHECKED in the whole project, there is not enough memory: without_memory. Run it again where more memory is free"],
                         list(run.short_memory_notes()))

    def test_one_file(self):
        checked = []

        def check_one_file(path, *_rest):
            if path == "b.py":
                without_memory()
            checked.append(path)
            return True
        workers = run.Workers([], [], {}, "", None, False)
        self.addCleanup(workers.close)
        files = ["a.py", "b.py", "c.py"]
        with mock.patch.object(run, "check_one_file", check_one_file), mock.patch.object(run.os, "cpu_count", return_value=1):
            self.assertEqual(2, run.check_files(files, {path: set() for path in files}, "", None, run.FindingList(), [], [], workers))
        self.assertEqual(["a.py", "c.py"], checked)
        self.assertIn("NOT CHECKED in full, there is not enough memory: b.py: ", "".join(run.short_memory_notes()))

    def test_the_model_is_not_tried_for_ever(self):
        for _time in range(shared.SHORTAGES_BEFORE_END):
            shared.project_model()
            shared.memory_was_short()
        with self.assertRaises(shared.ModelTooBig):
            shared.project_model()
        shared.forget_model()
        shared.project_model()

    def searched(self, search, name="constants", **patches):
        """What the main process gets of a search in a process of its own"""
        workers = run.Workers([name], [], {}, "", None, False)
        self.addCleanup(workers.close)
        with mock.patch.object(run, "search_whole_project", search), mock.patch.multiple(processes, KILLED=processes.KILLED, **patches), contextlib.redirect_stderr(io.StringIO()):
            workers.searches[name] = run.ForkedSearch([name], [])
            return workers.found(name), name in workers.too_big

    @unittest.skipUnless(run.sys.platform.startswith("linux"), "fork")
    def test_a_search(self):
        """There is even less memory here than in the process of the search: it is not started a second time."""
        for search in without_memory, lambda *_rest: os.kill(os.getpid(), 9):
            run.unchecked_for_memory.clear()
            self.assertEqual((None, True), self.searched(search))
            self.assertIn("DUPLICATE_CONSTANT", "".join(run.short_memory_notes()))

    @unittest.skipUnless(run.sys.platform.startswith("linux"), "fork")
    def test_a_search_tells_of_a_file_it_had_no_room_for(self):
        self.assertEqual((None, False), self.searched(lambda *_rest: source.files_without_room.add("big.py")))
        self.assertIn("big.py: what other files use of it", "".join(run.short_memory_notes()))
        with mock.patch.object(run, "search_whole_project", return_value="found"), mock.patch.dict(run.unchecked_for_memory, {"big.py": {"CODE"}}, clear=True):
            self.assertEqual(("found", {"big.py": {"CODE"}}), run.answer_question(("search", "constants", [], ())))

    def test_the_report_comes_when_the_checks_have_ended(self):
        """The findings are ready, but there is no memory to parse the file for a mark above the function: the finding stays in the report."""
        with mock.patch.object(index, "parsed_repository_file", without_memory):
            self.assertEqual((), core.lines_above_def("a.py", 1))

    @unittest.skipUnless(run.sys.platform.startswith("linux"), "fork")
    def test_a_search_without_a_thread(self):
        """A thread did not start or died at its first step: the answer of the search comes all the same."""
        def refused(*_rest):
            raise RuntimeError("can't start new thread")
        for start in refused, lambda *_rest: 0:
            self.assertEqual(("found", False), self.searched(lambda *_rest: "found", _thread=SimpleNamespace(start_new_thread=start)))

    @unittest.skipUnless(run.sys.platform.startswith("linux"), "the limit of the data of a process")
    def test_a_real_limit(self):
        with tempfile.TemporaryDirectory() as folder:
            block = "def work_{0}(value, other):\n    if value > {0}:\n        return [value, other, '{0}']\n    return {{'a': value + {0}}}\n"
            Path(folder, "big.py").write_text("".join(map(block.format, range(60000))), encoding="utf-8")
            Path(folder, "small.py").write_text("def nobody_asks(value):\n    return value + 1\n", encoding="utf-8")
            for command in (["init", "-q"], ["add", "-A"], ["-c", "user.name=a", "-c", "user.email=a@b", "commit", "-qm", "x"]):
                subprocess.run(["git", "-C", folder, *command], check=True)
            result = subprocess.run([sys.executable, "-c", SMALL_RUN, os.path.dirname(os.path.dirname(run.__file__)), "--all", "--no-django"],
                                    cwd=folder, capture_output=True, text=True, timeout=100)
        self.assertEqual(0, result.returncode, result.stderr[-2000:])
        self.assertIn("small.py:1 [UNUSED_NEW_CODE]", result.stdout)
        self.assertRegex(result.stdout, r"NOT CHECKED in full, there is not enough memory: big\.py")

    def test_a_text_too_deep_and_a_text_too_big(self):
        """The parser says MemoryError also when a text is too deep: this is no lack of memory."""
        readers = (syntax, syntax.parse_python), (model_index, model_index.parse_text)
        for module, read in readers:
            for error, room, is_short in ((MemoryError("too complex to parse"), 0, False), (MemoryError(), 0, True), (MemoryError(), 1, False)):
                with self.subTest(read=read.__name__, error=str(error), room=room), mock.patch.object(module, "parse_source", side_effect=error), \
                        mock.patch.object(source.mmap, "mmap", side_effect=None if room else OSError):
                    if is_short:
                        self.assertRaises(MemoryError, read, "x = 1")
                    else:
                        self.assertIsNone(read("x = 1"))

    def test_a_file_the_index_has_no_room_for(self):
        """It is named, and no empty record gets into the kept index: it would stay there forever."""
        with tempfile.TemporaryDirectory() as folder:
            files = [os.path.join(folder, name) for name in ("a.py", "b.py")]
            for path in files:
                Path(path).write_text("LIMIT = 3\n", encoding="utf-8")
            read, kept = index.index_python_source, []

            def short(text, path, *rest):
                return without_memory() if text and path == files[1] else read(text, path, *rest)
            with mock.patch.object(index, "index_python_source", short), mock.patch.object(index, "index_cache_path", return_value=None), \
                    mock.patch.object(index, "write_index_cache", lambda _path, _key, entries: kept.extend(entries)):
                entries = index.load_index_entries(files)
        self.addCleanup(source.files_without_room.clear)
        self.assertEqual([1, 0], [len(entries[path]["constants"]) for path in files])
        self.assertEqual(files[:1], kept)
        self.assertIn("b.py: what other files use of it", "".join(run.short_memory_notes()))

    def test_a_file_the_model_has_no_room_for(self):
        """One huge file does not switch the model off: it is named, no summary of it is kept, the others are read."""
        self.addCleanup(source.files_without_room.clear)
        read = model_index.parse_text
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "a.py").write_text("class Order:\n    pass\n", encoding="utf-8")
            Path(folder, "big.py").write_text("class Big:\n    pass\n", encoding="utf-8")
            files = ProjectFiles(folder, ["a.py", "big.py"], cache_dir=os.path.join(folder, "kept"))
            with mock.patch.object(model_index, "parse_text", lambda text: without_memory() if "Big" in text else read(text)):
                self.assertEqual([["Order"], []], [list(files.summary(path)["c"]) for path in ("a.py", "big.py")])
                self.assertEqual({"big.py"}, source.files_without_room)
                with mock.patch.object(source, "has_room", return_value=False), self.assertRaises(MemoryError):
                    ProjectFiles(folder, ["big.py"], cache_dir=False).tree("big.py")
            again = ProjectFiles(folder, ["a.py", "big.py"], cache_dir=os.path.join(folder, "kept"))
            self.assertEqual(["Big"], list(again.summary("big.py")["c"]))

    def test_a_worker_tells_what_it_had_no_memory_for(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(run, "check_one_file", without_memory), \
                mock.patch.dict(run.parallel_review, {"index": None, "changed": {"a.py": {1}}, "base": "", "blocking_only": False}):
            self.addCleanup(os.chdir, os.getcwd())
            os.chdir(folder)
            results = run.check_files_part(["a.py"])
        run.unchecked_for_memory.clear()
        run.merge_file_results(results, {"a.py": {1}}, "", None, run.FindingList(), [], [])
        self.assertEqual({"a.py"}, set(run.unchecked_for_memory))

    def test_unused_definitions_of_another_process(self):
        with mock.patch.object(run, "check_unused_new_code", without_memory):
            self.assertTrue(run.unused_definitions([])[3])

    def test_what_is_learned_ahead(self):
        """Before the workers the process reads the shared things in advance: without memory for that the checks go on all the same."""
        workers = run.Workers([], [], {}, "", None, False)
        self.addCleanup(workers.close)
        with mock.patch.object(workers, "_learn_all", without_memory):
            workers._learn()
        with mock.patch.object(run, "can_fork", return_value=True):
            pool = processes.Pool(2, without_memory)
        self.assertFalse(pool.submit("question", None).is_begun)

    def test_equal_files_are_kept_once(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in "a.py", "b.py":
                Path(folder, name).write_text("class Order:\n    pass\n", encoding="utf-8")
            files = ProjectFiles(folder, ["a.py", "b.py"], cache_dir=False)
            self.assertIs(files.text("a.py"), files.text("b.py"))
            self.assertIs(files.summary("a.py"), files.summary("b.py"))
            self.assertIn("Order", files.summary("b.py")["c"])


if __name__ == "__main__":
    unittest.main()
