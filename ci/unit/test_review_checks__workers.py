"""Unit tests of the split of a review into processes (run.py): one process, fork and workers without fork (Windows, macOS) give one report,
the number of workers is limited by the free memory."""
import ast
import ctypes
import gc
import io
import os
import pickle
import subprocess
import tempfile
import unittest
import weakref
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from load_modules import passed_file
from raccode import core, index, run, shared, syntax
from raccode.model import index as model_index
from raccode.model.index import ProjectFiles
from raccode.rules import constants, contracts, loops, unused
from raccode.sides import variables

EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


class WhenWorkersStart(unittest.TestCase):
    def test_is_worth_workers(self):
        """The first files are costly: the process learns the project. How much is left is told by the second half of the checked ones."""
        for seconds, files_left, forked, alone in (([9, 1, 1], 20, True, False), ([9, .1, .1], 20, False, False), ([1, 1, 1], 2, False, False), ([], 500, False, False)):
            with self.subTest((seconds, files_left)):
                for is_forked, expected in ((True, forked), (False, alone)):
                    self.assertEqual(expected, run.is_worth_workers(seconds, files_left, is_forked))
        self.assertTrue(run.is_worth_workers([9, 1, 1], 50, False))   # each of them learns the project anew


class NumberOfWorkers(unittest.TestCase):
    GIGABYTE = 1 << 30

    def count(self, is_forked, memory, processors=16):
        with mock.patch.object(run, "free_and_own_memory", return_value=memory), mock.patch.object(run.os, "cpu_count", return_value=processors):
            return run.parallel_worker_count(is_forked)

    def test_by_memory(self):
        self.assertEqual(run.MAX_WORKERS, self.count(True, (16 * self.GIGABYTE, self.GIGABYTE)))
        self.assertEqual(4, self.count(True, (3 * self.GIGABYTE, self.GIGABYTE)))     # a fork shares half of the index
        self.assertEqual(2, self.count(False, (3 * self.GIGABYTE, self.GIGABYTE)))    # another worker has an index of its own
        self.assertEqual(1, self.count(False, (self.GIGABYTE, self.GIGABYTE)))
        self.assertEqual(1, self.count(False, (16 * self.GIGABYTE, self.GIGABYTE), processors=1))

    def test_memory_not_known(self):
        self.assertEqual(run.UNKNOWN_MEMORY_WORKERS, self.count(False, None))

    def test_windows(self):
        """The answer of Windows is played here: the sizes of the structures are those of its documentation (64 and 72 bytes)."""
        sizes = []

        class Kernel:
            GetCurrentProcess = mock.Mock(return_value=-1)

            class K32GetProcessMemoryInfo:
                def __new__(cls, _handle, memory, size):
                    sizes.append(size)
                    memory._obj.own = 5
                    return 1

            @staticmethod
            def GlobalMemoryStatusEx(status):
                sizes.append(status._obj.size)
                status._obj.free = 7
                return 1

        with mock.patch.object(ctypes, "WinDLL", lambda name: Kernel, create=True), mock.patch.object(run.sys, "platform", "win32"):
            self.assertEqual((7, 5), run.free_and_own_memory())
        self.assertEqual([64, 72], sizes)

    def test_a_run_stays_within_its_share(self):
        """Searches and workers together take no more than RUN_BYTES, even when more is free; what is promised to the searches is taken already for the workers."""
        with mock.patch.object(run, "free_and_own_memory", return_value=(64 * self.GIGABYTE, self.GIGABYTE // 2)), mock.patch.object(run.os, "cpu_count", return_value=16):
            self.assertEqual([3, 1], [run.whole_check_places(size) for size in (self.GIGABYTE, 2 * self.GIGABYTE)])
            self.assertEqual([4, 3, 1], [run.parallel_worker_count(True, taken, self.GIGABYTE // 2) for taken in (0, 2 * self.GIGABYTE, 3 * self.GIGABYTE)])
        with mock.patch.object(run, "free_and_own_memory", return_value=(self.GIGABYTE, self.GIGABYTE // 2)):
            self.assertEqual(0, run.whole_check_places(self.GIGABYTE))   # the checks run in this process

    @unittest.skipUnless(run.sys.platform.startswith("linux"), "control groups")
    def test_limit_of_a_container(self):
        """The limit of a container and of a CI job: the file cache of the group does not count as used, the tightest of the nested limits applies."""
        files = {"/proc/self/cgroup": "0::/jobs/one\n", "/sys/fs/cgroup/jobs/one/memory.max": "1000\n", "/sys/fs/cgroup/jobs/one/memory.stat": "anon 300\nfile 600\nshmem 100\n",
                 "/sys/fs/cgroup/jobs/memory.max": "max\n", "/sys/fs/cgroup/jobs/memory.stat": "anon 300\n"}

        def opened(path, *_rest, **_options):
            if path not in files:
                raise FileNotFoundError(path)
            return io.StringIO(files[path])
        with mock.patch.object(run, "open", opened, create=True):
            self.assertEqual(600, run.limit_of_group())
            files["/sys/fs/cgroup/jobs/memory.max"] = "700\n"
            self.assertEqual(400, run.limit_of_group())
            files["/proc/self/cgroup"] = "4:memory:/old\n"
            self.assertIsNone(run.limit_of_group())


class FilesForWorkers(unittest.TestCase):
    def test_only_files_with_checks_of_their_own(self):
        """Forty files of Rust and YAML do not start processes, each of which would learn the project again."""
        self.assertEqual([True, True, True, True, False, False], [run.has_own_checks(path) for path in (
            "shop/views.py", "web/api.ts", "shop/tests/test_a.py", "shop/templates/a.html", "src/main.rs", "ci.yaml")])


def ended(_paths):
    """A worker the system has ended."""
    os._exit(1)


class LastTrees(unittest.TestCase):
    """The trees of the last files: a limit both by their number and by the length of the texts."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.paths = [str(Path(folder.name, name)) for name in ("a.py", "b.py", "c.py")]
        for path in self.paths:
            Path(path).write_text("x = 1\n" * 10, encoding="utf-8")
        for name, value in (("_parsed_files", index.collections.OrderedDict()), ("_parsed_text", [0])):
            patched = mock.patch.object(index, name, value)
            patched.start()
            self.addCleanup(patched.stop)

    def kept(self):
        trees = [index.parsed_repository_file(path) for path in self.paths]
        self.assertIs(trees[-1], index.parsed_repository_file(self.paths[-1]))
        return len(index._parsed_files), index._parsed_text[0]

    def test_limits(self):
        for files, text, expected in ((256, 1000, (3, 180)), (2, 1000, (2, 120)), (256, 130, (2, 120)), (256, 1, (1, 60))):
            with self.subTest((files, text)), mock.patch.object(index, "PARSED_FILES_KEPT", files), mock.patch.object(index, "PARSED_TEXT_KEPT", text):
                index.parsed_repository_file.cache_clear()
                self.assertEqual(expected, self.kept())

    def test_less_in_a_giant_project(self):
        self.addCleanup(index.keep_parsed_text, 1)
        index.keep_parsed_text(.25)
        with mock.patch.object(index, "PARSED_TEXT_KEPT", 480):
            self.assertEqual((2, 120), self.kept())
        for size, expected in ((10, 1), (20, .5), (1000, .25)):
            files = ProjectFiles(".", files=self.paths)
            with self.subTest(size), mock.patch.object(model_index, "BIG_PROJECT_BYTES", 10), mock.patch.object(model_index.os.path, "getsize", return_value=size / 3):
                self.assertAlmostEqual(expected, files.share)

    @unittest.skipUnless(run.sys.platform.startswith("linux"), "fork")
    def test_summaries_by_forks(self):
        """Several processes read the summaries of the files of a large project: the same summaries in the same order; if a process fails, the reading goes on here."""
        Path(self.paths[1]).write_text("import os\n\n\ndef path(name):\n    return os.path.abspath(name)\n", encoding="utf-8")
        Path(self.paths[2]).write_text("def broken(:\n", encoding="utf-8")
        folder = os.path.dirname(self.paths[0])

        def summaries():
            return list(ProjectFiles(folder, files=["a.py", "b.py", "c.py"], cache_dir=False).summaries.items())
        one, forks, pool = summaries(), [], model_index.Pool
        self.assertIn("path", dict(one)["b.py"]["n"])
        with mock.patch.object(model_index, "BIG_PROJECT_BYTES", 10), mock.patch.object(model_index.os, "cpu_count", return_value=8), \
                mock.patch.object(model_index, "Pool", side_effect=lambda *a, **k: forks.append(1) or pool(*a, **k)):
            self.assertEqual(one, summaries())
            with mock.patch.object(model_index, "summaries_in_fork", ended):
                self.assertEqual(one, summaries())
        self.assertEqual([1, 1], forks)


class ForgottenNodes(unittest.TestCase):
    def test_no_tree_stays(self):
        """The cache of a function that is asked about a node keeps the whole tree of the file: in a very large project it is let go between files."""
        class Node(ast.FunctionDef):   # only a class of Python code can be pointed at weakly
            pass
        node = Node(name="rows", args=ast.arguments([], [], None, [], [], None, []), body=[ast.Pass()], decorator_list=[])
        loops.subquery_node_ids(node)
        syntax.build_parent_map(node)
        seen = weakref.ref(node)
        del node
        gc.collect()
        self.assertIsNotNone(seen())
        syntax.forget_nodes()
        gc.collect()
        self.assertIsNone(seen())


class CallersInOrder(unittest.TestCase):
    FILES = {"a.py": "from m import f\n\nf(1)\n", "b.py": "from m import f as g\n\ng(1, mode=2)\n", "c.py": "from m import f\n\nCALLBACKS = [f]\n", "d.py": "from m import f\n\nf(3)\n"}

    def calls(self):
        read = []

        def parsed(path):
            read.append(path)
            return ast.parse(self.FILES[path])
        for name, value in (("name_uses", lambda _name: [(path, 1, "") for path in reversed(self.FILES)]), ("parsed_repository_file", parsed)):
            patched = mock.patch.object(contracts, name, value)
            patched.start()
            self.addCleanup(patched.stop)
        return contracts.CallsInOrder("f", contracts.calls_in_file), read

    def test_no_file_is_read_before_it_is_needed(self):
        calls, read = self.calls()
        self.assertTrue(any(call.keywords for _path, call in calls))
        self.assertEqual((["a.py", "b.py"], False), (read, calls.is_open))
        for _time in range(2):   # the next option of the function: what is read already is not read again
            self.assertEqual([("a.py", 0), ("b.py", 1)], [(path, len(call.keywords)) for path, call in calls])
        self.assertEqual((["a.py", "b.py", "c.py"], True), (read, calls.is_open))   # used without a call in c.py: nothing after it matters


class WholeFile(unittest.TestCase):
    def test_all_lines_like_a_set(self):
        """All lines of a file are a range, not a set: the answers are the same."""
        lines, same = core.AllLines(9), set(range(1, 10))
        self.assertEqual(same, lines)
        self.assertEqual([same & {0, 4}, {0, 4} & same, same | {0}, same - {4}, same.intersection([3, 11]), same.union([11]), same.difference([2])],
                         [lines & {0, 4}, {0, 4} & lines, lines | {0}, lines - {4}, lines.intersection([3, 11]), lines.union([11]), lines.difference([2])])
        self.assertEqual([True, False, 1, 9, True], [lines.isdisjoint([0, 10]), lines.isdisjoint([9]), min(lines), len(lines), {2, 3} <= lines])
        self.assertEqual(lines, pickle.loads(pickle.dumps(lines)))


class NamedByText(unittest.TestCase):
    """Many questions about modules: one pass over all texts with dots instead of a search for every question."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.addCleanup(os.chdir, os.getcwd())
        self.addCleanup(core.forget_git_answers)
        self.addCleanup(unused.files_by_module_text.cache_clear)
        core.forget_git_answers()
        unused.files_by_module_text.cache_clear()
        patched = mock.patch.object(unused, "modules_looked_for", {})
        patched.start()
        self.addCleanup(patched.stop)

    def project(self, name, files):
        root = self.root / name
        for path, text in files.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text, encoding="utf-8")
        for command in (["init", "-q"], ["add", "-A"]):
            subprocess.run(["git", "-C", str(root), *command], check=True, capture_output=True)
        return root

    def found(self, tails):
        return [sorted(filter(None, unused.files_with_module_text(tail))) for tail in tails]

    def test_table_and_search_agree(self):
        """Also with a git setting that adds numbers or colours to lines; a module that git does not know is not in the table, it is searched for apart."""
        root = self.project("a", {
            "shop/pay/card.py": "x = 1\n", "shop/pay/__init__.py": "", "shop/api.py": "x = 1\n", "shop/late.py": "x = 1\n", ".gitignore": "made.py\n", "shop/made.py": "x = 1\n",
            "conf.py": "A = ['shop.pay.card', \"shop.pay\", 'pay.cards', 'shop.api.Orders', 'shop.made']\nB = 'pay.card'\n", "more.py": "C = 'other.pay.card'\n"})
        os.chdir(root)
        for setting in (("grep.lineNumber", "true"), ("grep.column", "true")):
            subprocess.run(["git", "-C", str(root), "config", *setting], check=True)
        known = ("pay.card", "shop.pay", "shop.late")
        for most in (99, 0):
            unused.modules_looked_for.clear()
            with self.subTest(most), mock.patch.object(unused, "MODULES_ONE_BY_ONE", most):
                self.assertEqual([["conf.py", "more.py"], ["conf.py"], [], ["conf.py"]], self.found((*known, "shop.made")))
        subprocess.run(["git", "-C", str(root), "config", "color.grep", "always"], check=True)
        unused.files_by_module_text.cache_clear()
        with mock.patch.object(unused, "MODULES_ONE_BY_ONE", 0):
            self.assertEqual([["conf.py", "more.py"], ["conf.py"], []], self.found(known))

    def test_two_folders_in_one_process(self):
        one = self.project("a", {"shop/pay.py": "", "conf.py": "A = 'shop.pay'\n"})
        two = self.project("b", {"till/cash.py": "", "names.py": "A = 'till.cash'\n"})
        with mock.patch.object(unused, "MODULES_ONE_BY_ONE", 0):
            for root, tail, expected in ((one, "shop.pay", ["conf.py"]), (two, "till.cash", ["names.py"]), (one, "shop.pay", ["conf.py"])):
                os.chdir(root)
                core.forget_git_answers()
                self.assertEqual([expected], self.found([tail]))

    def test_notes_of_a_file_belong_to_a_folder_and_a_run(self):
        for name, body in (("a", "return 1"), ("b", "return 2")):
            os.chdir(self.project(name, {"m.py": "def f(order):\n    x = order.a\n    order.save()\n    {}\n".format(body)}))
            notes = index.notes_of_file("m.py")
            self.assertEqual({}, notes)
            notes["seen"] = body
            self.assertEqual({"seen": body}, index.notes_of_file("m.py"))
        shared.forget_model()
        self.assertEqual({}, index.notes_of_file("m.py"))


class TypedLiterals(unittest.TestCase):
    def test_text_written_in_parts(self):
        """Literal['asc' 'ending'] and a text with the code of a character do not stand whole between two quotes: such a file is parsed as before."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder.name)
        for number, (written, expected) in enumerate((("'ascending'", True), ("'asc' 'ending'", True), ("'asc\\x65nding'", True), ("'asc'", False))):
            path = "sort_{}.py".format(number)
            Path(path).write_text("# ascending or not\nfrom typing import Literal\n\n\ndef rows(sort: Literal[{}, 'desc']):\n    return sort == 'ascending'\n".format(written), encoding="utf-8")
            with self.subTest(written):
                self.assertEqual(expected, constants.is_typed_literal_place("ascending", {"sort"}, SimpleNamespace(entries_by_file={path: None}), path))


class SearchByGit(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for name in ("a.py", "ignored.py"):
            (self.root / name).write_text("order.owner = request.user\n", encoding="utf-8")
        (self.root / ".gitignore").write_text("ignored.py\n", encoding="utf-8")
        for command in (["init", "-q"], ["add", "-A"], ["add", "-f", "ignored.py"]):
            subprocess.run(["git", *command], cwd=self.root, check=True, capture_output=True)
        before = os.getcwd()
        self.addCleanup(os.chdir, before)
        os.chdir(self.root)
        core.forget_git_answers()
        self.addCleanup(core.forget_git_answers)

    def test_new_files_are_searched_when_there_are_any(self):
        self.assertEqual(([],), core.searched_scopes())
        (self.root / "new.py").write_text("x = 1\n", encoding="utf-8")
        core.forget_git_answers()
        self.assertEqual(([], ["--untracked"]), core.searched_scopes())

    def test_git_without_pcre(self):
        real = core.run_process

        def run_process(command, *rest, **options):
            return (128, "", "cannot use Perl-compatible regexes") if "-P" in command else real(command, *rest, **options)

        found = core.grep_python_files(r"request\.user\b", "-l")
        self.assertEqual(["a.py", "ignored.py"], sorted(found.split()))
        with mock.patch.object(core, "run_process", run_process):
            self.assertEqual(found, core.grep_python_files(r"request\.user\b", "-l"))
        self.assertEqual("", core.grep_python_files("absent", "-l"))


class SilentCodes(unittest.TestCase):
    def setUp(self):
        self.addCleanup(run.silence_codes, set())
        self.addCleanup(run.asked_codes.clear)
        patcher = mock.patch.dict(os.environ, {"REVIEW_ALL_CODES": "", "STATE_NOT_SAVED_CHECK": ""})
        patcher.start()
        self.addCleanup(patcher.stop)

    def silent(self, asked=(), enable=()):
        with passed_file("RACCODE_DECISIONS", {"enable": list(enable)}):
            return core.find_silent_codes("base", asked)

    def test_which(self):
        silent = self.silent()
        self.assertLessEqual({"STATE_NOT_SAVED", "THREAD_LIFECYCLE", "SIMILAR_QUERY", "ROUTE_MISMATCH/route-name"}, silent)
        self.assertFalse({"ROUTE_MISMATCH", "ROUTE_MISMATCH/route-method", "ENV_VARIABLE", "ENV_VARIABLE/never-read"} & silent)   # one of the sub-rules is on
        self.assertLessEqual(set(variables.PARTS_OF_ENVIRONMENT["a part of ENV_VARIABLE"]), silent)
        self.assertNotIn("UNKNOWN_MEMBER", silent)   # two of its sub-rules are on
        self.assertFalse({code for code in silent if core.is_always_on(code)} | silent & {"USE_EXISTING_CONSTANT", "LEFT_BEHIND"})
        self.assertNotIn("STATE_NOT_SAVED", self.silent(asked=["STATE_NOT_SAVED"]))
        self.assertNotIn("STATE_NOT_SAVED", self.silent(enable=["STATE_NOT_SAVED"]))
        sub_rule = core.sub_rule_ids("SIMILAR_QUERY")[0]
        self.assertNotIn("SIMILAR_QUERY", self.silent(enable=["SIMILAR_QUERY/" + sub_rule]))
        with mock.patch.dict(os.environ, {"STATE_NOT_SAVED_CHECK": "block"}):
            self.assertNotIn("STATE_NOT_SAVED", self.silent())
        with mock.patch.dict(os.environ, {"REVIEW_ALL_CODES": "on"}):
            self.assertEqual(set(), self.silent())

    def test_note_names_only_what_no_check_looked_for(self):
        run.silence_codes({"STATE_NOT_SAVED", "ERROR_LOST_CAUSE"})
        self.assertEqual({"STATE_NOT_SAVED"}, core.codes_not_run)   # check_error_handling still looks for the other one
        self.assertIn("not looked for: STATE_NOT_SAVED;", core.hide_default_off(core.FindingList(), None, []))
        run.silence_codes({"STATE_NOT_SAVED"}, has_code=False)
        self.assertEqual("", core.hide_default_off(core.FindingList(), None, []))

    def test_note_names_the_forms_of_a_code_that_nothing_looked_for(self):
        name = "TEST_PROVES_NOTHING/{}".format
        run.silence_codes({name("prints-verdict"), name("own-stand-in")}, has_code=False)
        self.assertEqual({name("own-stand-in")}, core.codes_not_run)   # prints-verdict is looked for together with answer-not-read
        run.silence_codes({name("prints-verdict"), name("answer-not-read")}, has_code=False)
        self.assertEqual({name("prints-verdict"), name("answer-not-read")}, core.codes_not_run)
        run.silence_codes({name("own-stand-in")}, has_tests=False)
        self.assertEqual(set(), core.codes_not_run)

    def test_variables_are_not_read_for_forms_nobody_sees(self):
        forms = variables.PARTS_OF_ENVIRONMENT["a part of ENV_VARIABLE"]
        self.assertEqual({"ENV_VARIABLE/" + name for name in core.sub_rule_ids("ENV_VARIABLE")} - set(forms), {"ENV_VARIABLE/never-read"})
        with mock.patch.object(variables, "paths_with_reads", return_value=[]) as read:
            run.silence_codes(set(forms))
            self.assertIn("a part of ENV_VARIABLE", core.codes_not_run)
            variables.check_environment({}, "base", core.FindingList(), [])
            read.assert_not_called()
            run.silence_codes(set(forms[1:]))
            self.assertNotIn("a part of ENV_VARIABLE", core.codes_not_run)
            variables.check_environment({}, "", core.FindingList(), [])
            read.assert_called_once()

    def test_hidden_code_takes_no_place_of_a_shown_one(self):
        for silent, left in ((set(), ["TASK_BEFORE_COMMIT"]), ({"TASK_BEFORE_COMMIT"}, ["TASK_BEFORE_COMMIT", "EXTERNAL_IN_TRANSACTION"])):
            findings = core.FindingList()
            for code in ("TASK_BEFORE_COMMIT", "EXTERNAL_IN_TRANSACTION"):
                findings.add("CHECK", "a.py", 1, code, "message", "fix")
            run.silence_codes(silent)
            findings.remove_superseded()
            self.assertEqual(left, [finding[3] for finding in findings.findings])


if __name__ == "__main__":
    unittest.main()
