"""Unit tests of test_runs without starting pytest: faults in the code, what the branch changed, the comparison of tests, paths and names for Windows."""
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
from rc_test_projects import project, write

from raccode.test_runs import changes, inside, loading, mutants, process, same_rows
from raccode.test_runs.project import Project
from raccode.test_runs.trials import CAUGHT, MISSED, UNKNOWN, Trial, judge

PRICE = '''def discount(amount, percent):
    """A discount."""
    if percent > 50 and amount:
        raise ValueError(
            "too much"
        )
    name = "ё"; rate = amount * percent
    return rate // 100


def rows():
    yield 1
'''


def faults_of(text, name=None):
    tree = ast.parse(text)
    source = mutants.Source(text)
    return [fault for function in changes.functions_in("a.py", tree, range(1, 200)) if name in (None, function.name)
            for fault in mutants.mutants_of(function, source)]


class MutantsTest(unittest.TestCase):
    def test_every_fault_is_python_and_keeps_the_lines(self):
        faults = faults_of(PRICE)
        self.assertGreater(len(faults), 5)
        for fault in faults:
            with self.subTest(fault.what):
                ast.parse(fault.text)
                self.assertEqual(fault.text.count("\n"), PRICE.count("\n"))
                self.assertNotEqual(fault.text, PRICE)
                self.assertIn("A discount", fault.text)

    def test_place_after_a_letter_of_two_bytes(self):
        texts = [fault.text for fault in faults_of(PRICE) if "amount * percent" in fault.what]
        self.assertIn('name = "ё"; rate = (amount + percent)', texts[0])

    def test_body_and_raise(self):
        whats = [fault.what for fault in faults_of(PRICE, "discount")]
        self.assertTrue(any("return None" in what for what in whats))
        self.assertTrue(any("is removed" in what for what in whats))

    def test_a_generator_stays_one(self):
        body = next(fault for fault in faults_of(PRICE, "rows") if fault.kind == mutants.BODY)
        names = {}
        exec(compile(body.text, "a.py", "exec"), names)
        self.assertEqual(list(names["rows"]()), [])

    def test_a_log_line_is_no_work(self):
        text = 'def f():\n    logger.info("x")\n\n\ndef g():\n    return None\n'
        self.assertEqual([fault for fault in faults_of(text) if fault.kind == mutants.BODY], [])

    def test_a_clock_never_shows_the_limit(self):
        text = "def f(end):\n    if end < now():\n        return 1\n    return 2\n"
        found = [mutant.what for mutant in faults_of(text) if "now" in mutant.what]
        self.assertEqual(found, ["`end < now()` is turned into `end >= now()`"])
        for text, wanted in (("start <= timezone.now() - day <= 5", ["start > timezone.now() - day <= 5", "start <= timezone.now() - day > 5"]),
                             ("due < date.today()", ["due <= date.today()"]), ("age(born, now()) >= 18", ["age(born, now()) > 18"])):
            with self.subTest(text):
                whats = [fault.what for fault in faults_of("def f():\n    return {}\n".format(text)) if fault.kind == mutants.BRANCH]
                self.assertEqual(whats, ["`{}` is turned into `{}`".format(text, other) for other in wanted])

    def test_f_string_and_annotation_stay(self):
        whats = " ".join(fault.what for fault in faults_of('def f(a: "int") -> "str":\n    return f"{a:>5} x" + g(a)\n'))
        self.assertNotIn("int", whats)
        self.assertNotIn(">5", whats)


class ChangesTest(unittest.TestCase):
    def test_a_renamed_and_a_moved_test_are_not_new(self):
        old = "def test_a():\n    x = make(1)\n    x.go()\n    assert x.done == 1\n"
        with project({"tests/test_a.py": old}, {"tests/test_a.py": old.replace("test_a", "test_b") + "\n\ndef test_new():\n    assert make(3).size == 3\n"}):
            new, changed = changes.written_tests("main", ["tests/test_a.py"])
        self.assertEqual((new, changed), ({"tests/test_a.py::test_new"}, set()))
        with project({"tests/test_a.py": old}, {"tests/test_a.py": "", "tests/test_c.py": old}):
            new, changed = changes.written_tests("main", ["tests/test_a.py", "tests/test_c.py"])
        self.assertEqual((new, changed), (set(), set()))

    def test_statements_without_those_nobody_runs(self):
        text = "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import a\n\ndef f(x):\n    '''doc'''\n    if x:  # pragma: no cover\n        g()\n    for y in x:\n        g(\n            y)\n"
        self.assertEqual(changes.statements_of(ast.parse(text), text.split("\n")), [(9, 9), (10, 11)])


    def test_the_half_for_another_version(self):
        text = "import sys\nif sys.version_info >= (3, 99):\n    a = 1\nelse:\n    a = 2\nif (4, 2) <= django.VERSION:\n    a = 3\nb = a\n"
        tree = ast.parse(text)
        self.assertEqual(changes.statements_of(tree, text.split("\n")), [(8, 8)])
        self.assertEqual(changes.lines_of_other_systems(tree), {2, 3, 4, 5, 6, 7})
        for own in ("API_VERSION > 5", "CONVERSION[unit] > 1", "self.platform.ready()", "row.os.name", "platform.ready()", "cls.__name__ == 'Order'"):
            with self.subTest(own):
                tree = ast.parse("if {}:\n    a = 1\n".format(own))
                self.assertEqual((changes.lines_of_other_systems(tree), changes.statements_of(tree, ["", ""])), (set(), [(1, 1), (2, 2)]))


class SameRowsTest(unittest.TestCase):
    def test_rows_of_one_kind(self):
        def is_one(row, other, texts=(), numbers=()):
            return same_rows.is_one_kind(row, other, set(texts), set(numbers))
        self.assertTrue(is_one([5, 10], [7, 14]))
        self.assertTrue(is_one(["anna", "anna"], ["boris", "boris"]))
        for name, rows in {"a limit": ([50, 50], [500, 500], (), [100]), "the limit itself": ([99], [100], (), [100]), "order": ([5, 7], [7, 5]), "equality": ([5, 5], [5, 7]),
                           "a word of the code": (["anna", "anna"], ["boris", "boris"], ["anna"]), "the word did not come back": (["anna"], ["boris"]),
                           "equal words": (["anna", "anna", "anna"], ["boris", "boris", "clara"]), "kind": ([12], ["12"])}.items():
            with self.subTest(name):
                self.assertFalse(is_one(*rows))

    def test_numbers_of_the_code(self):
        for text, number in (("-5", -5), ("60 * 60", 3600), ("Decimal('100')", 100), ("True", None), ("name", None), ("read('a')", None)):
            with self.subTest(text):
                self.assertEqual(same_rows.number_of(ast.parse(text).body[0].value), number)

    def test_proof_needs_three_faults_and_a_caught_one(self):
        self.assertFalse(same_rows.is_proven(2, 0))
        self.assertFalse(same_rows.is_proven(0, 9))
        self.assertTrue(same_rows.is_proven(1, 2))


class JudgeTest(unittest.TestCase):
    def verdict(self, states, loaded=True, exit_code=0, is_hang=False):
        outcome = process.Outcome(exit_code, "")
        outcome.loaded = loaded
        for node, state in states.items():
            outcome.items[node] = process.Item(node, node, "", {})
            outcome.states[node] = state
        trial = Trial(mock.Mock(file="a.py"), {"t"})
        judge(trial, outcome, {"t"}, is_hang)
        return trial.verdict

    def test_verdicts(self):
        self.assertEqual(self.verdict({"t": process.FAILED}, exit_code=1), CAUGHT)
        self.assertEqual(self.verdict({"t": process.PASSED}), MISSED)
        self.assertEqual(self.verdict({"t": process.PASSED}, loaded=False), UNKNOWN)
        self.assertEqual(self.verdict({}, exit_code=None, is_hang=True), CAUGHT)
        self.assertEqual(self.verdict({}, exit_code=None), UNKNOWN)
        self.assertEqual(self.verdict({"t": process.SKIPPED}), UNKNOWN)


class InsideTest(unittest.TestCase):
    def test_value_signs(self):
        sign = inside.value_sign
        self.assertEqual(sign(5), sign(70))
        self.assertEqual(sign("ab"), sign("cde"))
        self.assertEqual(sign([5, 6]), sign([7, 8, 9]))
        for one, other in ((0, 5), (-3, 5), ("", "a"), ("a-b", "ab"), (None, 0), (True, 1), ([], [1]), (1.5, 2.0), ("A", "a")):
            with self.subTest((one, other)):
                self.assertNotEqual(sign(one), sign(other))

    def test_addresses(self):
        for host in ("example.com", b"pypi.org", "8.8.8.8", "2001:4860:4860::8888"):
            self.assertTrue(inside.is_outside(host), host)
        for host in ("localhost", "db", "127.0.0.1", "10.0.0.5", "::1", "api.test", "", None):
            self.assertFalse(inside.is_outside(host), host)

    def test_the_same_folder_on_two_machines_has_two_names(self):
        names = {process.database_suffix("/app", slot) for slot in range(3)}
        with mock.patch("platform.node", return_value="another"):
            names |= {process.database_suffix("/app", slot) for slot in range(3)}
        self.assertEqual(len(names), 6)

    def test_two_commands_at_once_have_two_names(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(Project, "_folder_of_locks", folder), mock.patch.object(Project, "_probe"):
            first, second = Project(), Project()
            self.assertEqual((first.lane, second.lane), ("", "2x"))
            first._lock.close()   # the end of its process
            third = Project()
            self.assertEqual(third.lane, "")
            for one in (second, third):
                one._lock.close()

    def test_the_lock_is_one_for_every_temporary_folder(self):
        with project({"a.py": "x = 1\n"}, {}) as folder, mock.patch.object(Project, "_probe"):
            self.assertEqual(Project()._folder_of_locks, os.path.join(os.path.abspath("."), ".git"), folder)

    def test_a_module_is_watched_however_it_is_loaded(self):
        """A foreign loader, a finder, a second load; if somebody put the step of Python back, the event of the next import finds the module."""
        code = """if 1:
            import importlib, importlib.machinery, importlib.util, os, sys, warnings
            sys.path.insert(0, sys.argv[2])
            spec = importlib.util.spec_from_file_location("loading", sys.argv[1])
            loading = importlib.util.module_from_spec(spec)
            real = importlib._bootstrap._load_unlocked
            spec.loader.exec_module(loading)
            seen, done = [], []
            def then():
                seen.append(sys.modules["zz_watched.inner"].value)
                done.append(sys.modules["zz_watched.inner"])
            loading.WhenImported("zz_watched.inner", then, lambda: sys.modules["zz_watched.inner"] in done)
            class First:   # as the hook of pytest: it stands before all and asks only one finder
                def find_spec(self, name, path=None, target=None):
                    return importlib.machinery.PathFinder.find_spec(name, path)
            sys.meta_path.insert(0, First())
            import zz_watched
            importlib.util.find_spec("zz_watched.inner")
            assert seen == []
            with warnings.catch_warnings(record=True) as told:
                warnings.simplefilter("always")
                import zz_watched.inner
            assert seen == [5] and os.path.basename(told[0].filename) == "<string>", (seen, told[0].filename)
            warnings.simplefilter("ignore")
            del sys.modules["zz_watched.inner"]
            import zz_watched.inner
            assert seen == [5, 5]
            done.clear()
            importlib.reload(zz_watched.inner)
            assert seen == [5] * 3
            try:
                import zz_watched.broken
            except ZeroDivisionError as error:
                assert "loading" not in str(error.__traceback__.tb_next.tb_frame.f_code.co_filename)
            del sys.modules["zz_watched.inner"]
            importlib._bootstrap._load_unlocked = real
            import zz_watched.inner
            assert seen == [5] * 3
            import zz_watched.other
            assert seen == [5] * 4
        """
        with tempfile.TemporaryDirectory() as folder:
            write(folder, {"zz_watched/__init__.py": "", "zz_watched/other.py": "", "zz_watched/broken.py": "1 / 0\n",
                           "zz_watched/inner.py": "import warnings\nvalue = 5\nwarnings.warn('old', stacklevel=2)\n"})
            done = subprocess.run([sys.executable, "-c", code, loading.__file__, folder], capture_output=True, text=True, check=False)
        self.assertEqual((done.returncode, done.stderr), (0, ""))

    def test_starts_from_a_file_without_this_package(self):
        """The Python of the checked project does not see the package: the file must work alone."""
        done = subprocess.run([sys.executable, "-I", "-c", "import ast, sys; tree = ast.parse(open(sys.argv[1], encoding='utf-8').read(), feature_version=(3, 7));"
                               "print([node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module.startswith('raccode')])", process.INSIDE],
                              capture_output=True, text=True, check=True)
        self.assertEqual(done.stdout.strip(), "[]")


class WindowsTest(unittest.TestCase):
    """How Windows differs, without Windows itself."""

    def test_nothing_forks(self):
        for path in Path(process.INSIDE).parent.glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            used = {ast.unparse(node) for node in ast.walk(tree) if isinstance(node, ast.Attribute)} | {
                node.arg for node in ast.walk(tree) if isinstance(node, ast.keyword)}
            self.assertEqual(used & {"os.fork", "multiprocessing.Process", "preexec_fn", "os.killpg", "os.setsid", "signal.SIGKILL"}, set(), path.name)

    def test_posix_modules_only_behind_a_platform_check(self):
        tree = ast.parse(Path(process.INSIDE).read_text(encoding="utf-8"))
        blocks = [tree.body, *(node.body for node in tree.body if isinstance(node, ast.With))]   # not in try: Windows has it too
        top = {alias.name for block in blocks for node in block if isinstance(node, ast.Import) for alias in node.names}
        self.assertEqual(top, {"_signal", "_socket", "functools", "gc", "hashlib", "importlib.machinery", "importlib.util", "ipaddress", "json", "os", "re", "sys", "sysconfig",
                               "threading", "time", "urllib.parse"})

    def test_job_limits_have_the_size_of_the_system_structure(self):
        import ctypes
        if ctypes.sizeof(ctypes.c_void_p) != 8:
            self.skipTest("the size is known for 64 bits")
        self.assertEqual(ctypes.sizeof(inside.job_limits(1)), 144)   # JOBOBJECT_EXTENDED_LIMIT_INFORMATION, x64
        self.assertEqual(inside.job_limits(1 << 30).ProcessMemoryLimit, 1 << 30)

    def test_windows_start_has_no_session_and_no_window(self):
        with mock.patch.object(process.os, "name", "nt"), mock.patch.object(process, "NO_WINDOW", {"creationflags": 0x08000000}), \
                mock.patch.object(process.subprocess, "Popen") as popen, mock.patch.object(process, "end_with_children") as end:
            popen.return_value.wait.return_value = 0
            self.assertEqual(process.run_to_the_end(["python"], ".", 5, None, {}), 0)
        self.assertEqual(popen.call_args.kwargs["creationflags"], 0x08000000)
        self.assertNotIn("start_new_session", popen.call_args.kwargs)
        end.assert_not_called()

    def test_other_drive_and_backslashes(self):
        with mock.patch.object(process.os.path, "relpath", side_effect=ValueError):
            self.assertEqual(process.path_in("/x", "/y/a.py"), "/y/a.py")
        self.assertFalse(process.is_code_of_project("../a.py"))
        self.assertFalse(process.is_code_of_project(os.path.abspath("a.py")))

    def test_job_file_is_utf8_whatever_the_console(self):
        with tempfile.TemporaryDirectory() as folder:
            write(folder, {"r.jsonl": json.dumps({"failed": "tests/т.py::test_ж", "why": "ё", "number": 1}, ensure_ascii=True) + "\n{\"cut"})
            outcome = process.Outcome(1, "")
            process.read_results(outcome, os.path.join(folder, "r.jsonl"), folder)
        self.assertEqual(outcome.states, {"tests/т.py::test_ж": process.FAILED})


if __name__ == "__main__":
    unittest.main()
