"""Unit tests of ci/unit_tests.py: module → test file, the choice of tests for --staged, reading the output of unittest."""
import contextlib
import io
import shutil
import sys
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import load_modules
from load_modules import load

unit_tests = load("ci/unit_tests.py")


class TestFileOf(unittest.TestCase):
    def test_name_with_dash_maps_to_underscore(self):
        self.assertEqual(unit_tests.test_file_of("task-flow").name, "test_task_flow.py")

    def test_suffix_and_path_are_dropped(self):
        self.assertEqual(unit_tests.test_file_of("ci/task-flow.py").name, "test_task_flow.py")
        self.assertEqual(unit_tests.test_file_of("ci\\check_package.py").name, "test_check_package.py")

    def test_existing_test_file_maps_to_itself(self):
        self.assertEqual(unit_tests.test_file_of("ci/unit/test_unit_tests.py").name, "test_unit_tests.py")

    def test_result_is_in_unit_folder(self):
        self.assertEqual(unit_tests.test_file_of("edge_scan").parent, unit_tests.UNIT)


class TestFilesOf(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.unit = Path(self.folder.name)
        patcher = mock.patch.object(unit_tests, "UNIT", self.unit)
        patcher.start()
        self.addCleanup(patcher.stop)

    def touch(self, *names):
        for name in names:
            (self.unit / name).write_text("", encoding="utf-8")

    def names(self, module):
        return [path.name for path in unit_tests.test_files_of(module)]

    def test_main_and_parts(self):
        self.touch("test_edge_scan.py", "test_edge_scan__orm.py", "test_edge_scan__errors.py")
        self.assertEqual(self.names("ci/edge_scan.py"),
                         ["test_edge_scan.py", "test_edge_scan__errors.py", "test_edge_scan__orm.py"])

    def test_parts_without_main(self):
        self.touch("test_edge_scan__orm.py")
        self.assertEqual(self.names("edge_scan"), ["test_edge_scan__orm.py"])

    def test_single_underscore_is_another_module(self):
        self.touch("test_task.py", "test_task_flow.py", "test_task__a.py")
        self.assertEqual(self.names("task"), ["test_task.py", "test_task__a.py"])

    def test_part_itself_selects_only_it(self):
        self.touch("test_edge_scan.py", "test_edge_scan__orm.py", "test_edge_scan__errors.py")
        self.assertEqual(self.names("ci/unit/test_edge_scan__orm.py"), ["test_edge_scan__orm.py"])

    def test_nothing_gives_missing_main(self):
        self.assertEqual(self.names("note-search"), ["test_note_search.py"])
        self.assertFalse(unit_tests.test_files_of("note-search")[0].is_file())

    def test_module_of_the_package_runs_its_tests_and_all_of_review_checks(self):
        self.touch("test_rc_files.py", "test_rc_files_ports.py", "test_rc_loops.py", "test_project_rules.py",
                   "test_review_checks.py", "test_review_checks__forms.py")
        package, every = "src/raccode/", ["test_review_checks.py", "test_review_checks__forms.py"]
        for place in ("files/ports.py", "files/yaml.py", "data/files_ports.json"):
            self.assertEqual(self.names(package + place), ["test_rc_files.py", "test_rc_files_ports.py"] + every, place)
        self.assertEqual(self.names(package + "rules/loops.py"), ["test_rc_loops.py"] + every)
        self.assertEqual(self.names(package + "core.py"), every)
        self.assertEqual(self.names(package + "standards/project_rules.py"), ["test_project_rules.py"])

    def test_staged_and_named_use_parts(self):
        self.touch("test_edge_scan.py", "test_edge_scan__orm.py")
        self.assertEqual([path.name for path in unit_tests.staged_test_files(["ci/edge_scan.py"])],
                         ["test_edge_scan.py", "test_edge_scan__orm.py"])
        run = mock.patch.object(unit_tests, "run_test_file", return_value=(1, 0, ""))
        out = io.StringIO()
        copy = mock.patch.object(unit_tests, "working_copy", lambda: contextlib.nullcontext(self.unit))
        with run as runner, copy, mock.patch.object(unit_tests.sys, "argv", ["unit_tests.py", "edge_scan"]), \
                contextlib.redirect_stdout(out):
            self.assertEqual(unit_tests.main(), 0)
        self.assertEqual([call.args[0].name for call in runner.call_args_list],
                         ["test_edge_scan.py", "test_edge_scan__orm.py"])


class TestNeedsAllTests(unittest.TestCase):
    def test_launchers_need_all(self):
        self.assertTrue(unit_tests.needs_all_tests("ci/launch/review_checks.py"))
        self.assertTrue(unit_tests.needs_all_tests("ci/launch/project_rules.py"))

    def test_helper_and_runner_need_all(self):
        self.assertTrue(unit_tests.needs_all_tests("ci/unit/load_modules.py"))
        self.assertTrue(unit_tests.needs_all_tests("ci/unit_tests.py"))

    def test_catalogue_needs_all(self):
        """The catalog switches kinds on and off: tests of modules that the edit does not touch depend on it."""
        self.assertTrue(unit_tests.needs_all_tests("src/raccode/data/review-rules-catalog.json"))
        self.assertTrue(unit_tests.needs_all_tests("src/raccode/data/ops-rules.json"))

    def test_ordinary_files_do_not(self):
        for path in ("ci/unit/test_check_package.py", "ci/noise_bank.py", "ci/launch/defaults.json",
                     "ci/check_package.py"):
            with self.subTest(path=path):
                self.assertFalse(unit_tests.needs_all_tests(path))


class TestStagedTestFiles(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        unit = Path(self.folder.name)
        for name in ("test_check_package.py", "test_task_flow.py", "test_edge_scan.py"):
            (unit / name).write_text("", encoding="utf-8")
        patcher = mock.patch.object(unit_tests, "UNIT", unit)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.unit = unit

    def names(self, paths):
        return [path.name for path in unit_tests.staged_test_files(paths)]

    def test_module_with_test_selects_it_once(self):
        self.assertEqual(self.names(["ci/task-flow.py", "ci/task-flow.py",
                                     "README.md"]), ["test_task_flow.py"])

    def test_several_modules_sorted(self):
        self.assertEqual(self.names(["ci/task-flow.py", "ci/check_package.py"]),
                         ["test_check_package.py", "test_task_flow.py"])

    def test_file_without_py_suffix_selects_nothing(self):
        self.assertEqual(self.names(["ci/task-flow", "docs/edge_scan"]), [])

    def test_module_without_test_selects_nothing(self):
        self.assertEqual(self.names(["ci/note-search.py", "docs/extending.md"]), [])

    def test_changed_test_file_selects_itself(self):
        self.assertEqual(self.names(["ci/unit/test_edge_scan.py"]), ["test_edge_scan.py"])

    def test_launcher_selects_every_test_file(self):
        self.assertEqual(self.names(["ci/launch/review_checks.py"]),
                         ["test_check_package.py", "test_edge_scan.py", "test_task_flow.py"])


class TestStagedPaths(unittest.TestCase):
    def test_lines_are_stripped_and_empty_dropped(self):
        done = subprocess.CompletedProcess([], 0, stdout="a.py\n\n b.md \n", stderr="")
        with mock.patch.object(unit_tests.subprocess, "run", return_value=done) as run:
            self.assertEqual(unit_tests.staged_paths(), ["a.py", "b.md"])
        self.assertIn("--cached", run.call_args.args[0])
        self.assertIn("--diff-filter=ACMRD", run.call_args.args[0])   # a deleted module or helper too

    def test_git_error_raises(self):
        done = subprocess.CompletedProcess([], 128, stdout="", stderr="fatal: not a git repository")
        with mock.patch.object(unit_tests.subprocess, "run", return_value=done):
            with self.assertRaisesRegex(RuntimeError, "not a git repository"):
                unit_tests.staged_paths()


class TestRunTestFile(unittest.TestCase):
    def run_with(self, returncode, stdout="", stderr=""):
        done = subprocess.CompletedProcess([], returncode, stdout=stdout, stderr=stderr)
        with mock.patch.object(unit_tests.subprocess, "run", return_value=done):
            return unit_tests.run_test_file(Path("test_x.py"))

    def test_passed(self):
        tests, failed, _ = self.run_with(0, stderr="....\n------\nRan 4 tests in 0.010s\n\nOK\n")
        self.assertEqual((tests, failed), (4, 0))

    def test_failures_and_errors_are_summed(self):
        tests, failed, _ = self.run_with(1, stderr="Ran 5 tests in 0.1s\n\nFAILED (failures=2, errors=1)\n")
        self.assertEqual((tests, failed), (5, 3))

    def test_expected_failures_are_not_counted(self):
        tests, failed, _ = self.run_with(1, stderr="Ran 4 tests in 0.1s\n\nFAILED (failures=1, expected failures=2)\n")
        self.assertEqual((tests, failed), (4, 1))
        tests, failed, _ = self.run_with(0, stderr="Ran 3 tests in 0.1s\n\nOK (expected failures=3)\n")
        self.assertEqual((tests, failed), (3, 0))

    def test_unexpected_success_counts(self):
        tests, failed, _ = self.run_with(1, stderr="Ran 2 tests in 0.1s\n\nFAILED (unexpected successes=2)\n")
        self.assertEqual((tests, failed), (2, 2))

    def test_import_error_without_ran_line_fails(self):
        tests, failed, output = self.run_with(1, stderr="ImportError: no module\n")
        self.assertEqual((tests, failed), (0, 1))
        self.assertIn("ImportError", output)

    def test_nonzero_code_without_failed_line_fails(self):
        self.assertEqual(self.run_with(1, stderr="Ran 2 tests in 0.1s\n\nOK\n")[:2], (2, 1))

    def test_file_without_tests_fails(self):
        self.assertEqual(self.run_with(0, stderr="Ran 0 tests in 0.000s\n\nNO TESTS RAN\n")[:2], (0, 1))

    def test_runs_outside_repository(self):
        done = subprocess.CompletedProcess([], 0, stdout="", stderr="Ran 1 test in 0.1s\n\nOK\n")
        with mock.patch.object(unit_tests.subprocess, "run", return_value=done) as run:
            unit_tests.run_test_file(Path("test_x.py"))
        folder = Path(run.call_args.kwargs["cwd"]).resolve()
        self.assertNotEqual(folder, unit_tests.REPO)
        self.assertNotIn(unit_tests.REPO, folder.parents)

    def test_timeout_fails(self):
        error = subprocess.TimeoutExpired(cmd="x", timeout=1)
        with mock.patch.object(unit_tests.subprocess, "run", side_effect=error):
            self.assertEqual(unit_tests.run_test_file(Path("test_x.py"))[:2], (0, 1))


class TestEnvironment(unittest.TestCase):
    def test_git_variables_removed(self):
        with mock.patch.dict(unit_tests.os.environ, {"GIT_INDEX_FILE": "/x", "git_prefix": "1", "KEEP_ME": "1"}):
            environment = unit_tests.test_environment()
        self.assertNotIn("GIT_INDEX_FILE", environment)
        self.assertNotIn("git_prefix", environment)
        self.assertEqual(environment["KEEP_ME"], "1")
        self.assertEqual(environment["PYTHONDONTWRITEBYTECODE"], "1")

    def test_git_variables_of_hook_removed(self):
        hook = {"GIT_DIR": "/repo/.git", "GIT_INDEX_FILE": "/repo/.git/index", "GIT_WORK_TREE": "/repo",
                "GIT_PREFIX": "", "git_exec_path": "/x", "PATH": "/bin"}
        with mock.patch.dict(unit_tests.os.environ, hook):
            environment = unit_tests.test_environment()
        self.assertEqual([name for name in environment if name.upper().startswith("GIT_")], [])
        self.assertEqual(environment["PATH"], "/bin")


class TestModuleNames(unittest.TestCase):
    def test_modules_are_named_by_path(self):
        self.assertEqual(load_modules.module_name("ci/task-flow.py"), "repo_ci_task_flow")
        self.assertNotEqual(load_modules.module_name("ci/noise_bank.py"), load_modules.module_name("ci/launch/noise_bank.py"))


class TestMain(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.unit = Path(self.folder.name)
        patcher = mock.patch.object(unit_tests, "UNIT", self.unit)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.results = {}

    def add(self, name, tests, failed, output="output"):
        (self.unit / name).write_text("", encoding="utf-8")
        self.results[name] = (tests, failed, output)

    def main(self, *arguments, staged=None):
        run = mock.patch.object(unit_tests, "run_test_file", side_effect=lambda path: self.results[path.name])
        paths = mock.patch.object(unit_tests, "staged_paths", side_effect=staged if callable(staged) else
                                  (lambda: staged or []))
        copy = mock.patch.multiple(unit_tests, staged_copy=lambda: contextlib.nullcontext(self.unit),
                                   working_copy=lambda: contextlib.nullcontext(self.unit))
        out = io.StringIO()
        with run, paths, copy, mock.patch.object(unit_tests.sys, "argv", ["unit_tests.py"] + list(arguments)), \
                contextlib.redirect_stdout(out):
            code = unit_tests.main()
        return code, out.getvalue()

    def test_all_pass(self):
        self.add("test_a.py", 3, 0)
        self.add("test_b.py", 2, 0)
        code, out = self.main()
        self.assertEqual(code, 0)
        self.assertIn("Total: 2 test files, 5 tests, 0 failed.", out)

    def test_failure_gives_code_1_and_output(self):
        self.add("test_a.py", 3, 0)
        self.add("test_b.py", 4, 2, "AssertionError: x")
        code, out = self.main()
        self.assertEqual(code, 1)
        self.assertIn("=== failed: ci/unit/test_b.py ===\nAssertionError: x", out)
        self.assertIn("Total: 2 test files, 7 tests, 2 failed.", out)
        self.assertNotIn("=== failed: ci/unit/test_a.py", out)

    def test_empty_unit_folder_fails(self):
        code, out = self.main()
        self.assertEqual(code, 1)
        self.assertIn("no test_*.py files", out)

    def test_named_module_without_test_fails(self):
        self.add("test_a.py", 1, 0)
        code, out = self.main("a", "task-flow")
        self.assertEqual(code, 1)
        self.assertIn("no test file: ci/unit/test_task_flow.py", out)

    def test_named_module_runs_only_it(self):
        self.add("test_a.py", 1, 0)
        self.add("test_b.py", 1, 1)
        code, out = self.main("a")
        self.assertEqual(code, 0)
        self.assertIn(": 1 test files, 1 tests, 0 failed.", out)

    def test_staged_without_tests_passes(self):
        self.add("test_a.py", 1, 1)
        code, out = self.main("--staged", staged=["README.md"])
        self.assertEqual(code, 0)
        self.assertIn("no unit tests", out)

    def test_staged_runs_selected_and_fails(self):
        self.add("test_a.py", 1, 1)
        code, out = self.main("--staged", staged=["ci/a.py"])
        self.assertEqual(code, 1)
        self.assertIn(", 1 failed.", out)

    def test_staged_git_error_fails(self):
        def broken():
            raise RuntimeError("git diff --cached: fatal")
        code, out = self.main("--staged", staged=broken)
        self.assertEqual(code, 1)
        self.assertIn("could not get the changed files: git diff --cached: fatal", out)


GIT_TEST = """import subprocess, tempfile, unittest
class T(unittest.TestCase):
    def test_git_in_temp_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            subprocess.run(["git", "init", "-q", folder], check=True)
            open(folder + "/a", "w").close()
            subprocess.run(["git", "-C", folder, "add", "a"], check=True)
            subprocess.run(["git", "-C", folder, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "x"],
                           check=True)
"""


class TestRealPreCommitInWorktree(unittest.TestCase):
    """A real git commit in a worktree of a temporary repository: pre-commit runs unit_tests.py --staged, and a test inside
    runs git in a temporary folder. Git passes the absolute GIT_DIR of the worktree to the hook; without cleaning GIT_* the
    git of the test would work with the repository (core.bare=true in the shared .git/config, a commit into another branch)."""

    def git(self, folder, *arguments):
        environment = {name: value for name, value in unit_tests.os.environ.items() if not name.startswith("GIT_")}
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
                              + list(arguments), cwd=str(folder), env=environment, capture_output=True, text=True,
                              timeout=60)

    def test_repository_unchanged(self):
        with tempfile.TemporaryDirectory() as temporary:
            repository, worktree = Path(temporary) / "repo", Path(temporary) / "wt"
            (repository / "ci" / "unit").mkdir(parents=True)
            (repository / ".githooks").mkdir()
            shutil.copy(str(unit_tests.REPO / "ci" / "unit_tests.py"), str(repository / "ci" / "unit_tests.py"))
            hook = repository / ".githooks" / "pre-commit"
            hook.write_text("#!/bin/sh\nexec \"{}\" ci/unit_tests.py --staged\n".format(sys.executable),
                            encoding="utf-8")
            hook.chmod(0o755)
            (repository / "ci" / "unit" / "test_git_temp.py").write_text(GIT_TEST, encoding="utf-8")
            for arguments in (["init", "-q", "-b", "main"], ["config", "core.hooksPath", ".githooks"], ["add", "-A"],
                              ["commit", "-q", "--no-verify", "-m", "base"],
                              ["worktree", "add", "-q", "-b", "work", str(worktree)]):
                self.assertEqual(self.git(repository, *arguments).returncode, 0, arguments)
            config_before = (repository / ".git" / "config").read_text(encoding="utf-8")
            refs_before = self.git(repository, "for-each-ref", "--format=%(refname) %(objectname)").stdout
            with (worktree / "ci" / "unit" / "test_git_temp.py").open("a", encoding="utf-8") as test_file:
                test_file.write("# change\n")
            self.assertEqual(self.git(worktree, "add", "-A").returncode, 0)
            committed = self.git(worktree, "commit", "-q", "-m", "change")
            self.assertEqual(committed.returncode, 0, committed.stdout + committed.stderr)
            self.assertIn(", 0 failed.", committed.stdout + committed.stderr)
            self.assertEqual((repository / ".git" / "config").read_text(encoding="utf-8"), config_before)
            refs_after = self.git(repository, "for-each-ref", "--format=%(refname) %(objectname)").stdout
            changed = sorted(set(refs_after.splitlines()) ^ set(refs_before.splitlines()))
            self.assertEqual([line.split()[0] for line in changed], ["refs/heads/work", "refs/heads/work"])
            self.assertEqual(self.git(worktree, "log", "-1", "--format=%s").stdout.strip(), "change")


MODULE_TEST = """import sys, unittest
sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__file__), "..", ".."))
import mod
class T(unittest.TestCase):
    def test_value(self):
        self.assertEqual(mod.VALUE, 1)
"""


class TestStagedRunsIndex(unittest.TestCase):
    """--staged checks the index, not the working copy: an unstaged edit does not change the result."""

    def git(self, folder, *arguments):
        environment = {name: value for name, value in unit_tests.os.environ.items() if not name.startswith("GIT_")}
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
                              + list(arguments), cwd=str(folder), env=environment, capture_output=True, text=True,
                              timeout=60)

    def repository(self, temporary):
        repository = Path(temporary) / "repo"
        (repository / "ci" / "unit").mkdir(parents=True)
        shutil.copy(str(unit_tests.REPO / "ci" / "unit_tests.py"), str(repository / "ci" / "unit_tests.py"))
        (repository / "ci" / "unit" / "test_mod.py").write_text(MODULE_TEST, encoding="utf-8")
        (repository / "mod.py").write_text("VALUE = 1\n", encoding="utf-8")
        for arguments in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "base"]):
            self.assertEqual(self.git(repository, *arguments).returncode, 0, arguments)
        return repository

    def staged(self, repository, *arguments):
        environment = {name: value for name, value in unit_tests.os.environ.items() if not name.startswith("GIT_")}
        return subprocess.run([sys.executable, "ci/unit_tests.py", *(arguments or ["--staged"])], cwd=str(repository), env=environment,
                              capture_output=True, text=True, timeout=120)

    def test_unstaged_break_is_not_tested(self):
        with tempfile.TemporaryDirectory() as temporary:
            repository = self.repository(temporary)
            (repository / "mod.py").write_text("VALUE = 1  # staged\n", encoding="utf-8")
            self.git(repository, "add", "mod.py")
            (repository / "mod.py").write_text("VALUE = 2\n", encoding="utf-8")   # not staged
            completed = self.staged(repository)
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            self.assertIn(", 1 tests, 0 failed.", completed.stdout)

    def test_staged_break_fails_though_worktree_is_fixed(self):
        with tempfile.TemporaryDirectory() as temporary:
            repository = self.repository(temporary)
            (repository / "mod.py").write_text("VALUE = 2\n", encoding="utf-8")
            self.git(repository, "add", "mod.py")
            (repository / "mod.py").write_text("VALUE = 1\n", encoding="utf-8")   # fixed, not staged
            completed = self.staged(repository)
            self.assertEqual(completed.returncode, 1, completed.stdout + completed.stderr)
            self.assertIn(", 1 failed.", completed.stdout)

    def test_untracked_test_file_is_not_run(self):
        with tempfile.TemporaryDirectory() as temporary:
            repository = self.repository(temporary)
            (repository / "mod.py").write_text("VALUE = 1  # staged\n", encoding="utf-8")
            self.git(repository, "add", "mod.py")
            (repository / "ci" / "unit" / "test_mod__extra.py").write_text(
                "import unittest\nclass T(unittest.TestCase):\n    def test_x(self):\n        self.fail()\n",
                encoding="utf-8")
            completed = self.staged(repository)
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            self.assertIn(": 1 test files, 1 tests,", completed.stdout)

    def test_without_staged_the_files_of_the_work_tree_are_run(self):
        with tempfile.TemporaryDirectory() as temporary:
            repository = self.repository(temporary)
            (repository / "mod.py").write_text("VALUE = 2\n", encoding="utf-8")   # not staged
            completed = self.staged(repository, "mod")
            self.assertEqual(completed.returncode, 1, completed.stdout + completed.stderr)
            self.assertIn(", 1 failed.", completed.stdout)
            self.assertEqual(list(repository.rglob("*.pyc")), [])


class LimitOfTime(unittest.TestCase):
    def test_a_file_on_all_processors_gets_more_where_there_are_few(self):
        """No other file does: it runs on one processor, whatever their number is."""
        self.assertEqual([unit_tests.time_limit_of("test_review_checks__forms.py", number) for number in (2, 4, 8, 64)], [3600, 1800, 900, 900])
        self.assertEqual({unit_tests.time_limit_of("test_review_checks__noise.py", number) for number in (2, 8)}, {400})
        self.assertEqual({unit_tests.time_limit_of("test_a.py", number) for number in (2, 8)}, {120})


class TestCopy(unittest.TestCase):
    def test_new_files_are_in_it_ignored_deleted_and_hidden_ones_are_not(self):
        with tempfile.TemporaryDirectory() as temporary:
            repository = TestStagedRunsIndex.repository(self, temporary)
            for name in (".gitignore", "new.py", "old.py", "skipped.log", ".copies/a/mod.py"):
                (repository / name).parent.mkdir(parents=True, exist_ok=True)
                (repository / name).write_text("*.log\n" if name == ".gitignore" else "", encoding="utf-8")
            self.assertEqual(self.git(repository, "add", ".gitignore", "old.py").returncode, 0)
            (repository / "old.py").unlink()
            with mock.patch.object(unit_tests, "REPO", repository), unit_tests.working_copy() as unit:
                root = unit.parent.parent
                found = {path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()
                         and path.suffix != ".pyc"}
                compiled = list((root / "__pycache__").glob("mod.*.pyc"))
                self.assertEqual(int.from_bytes(compiled[0].read_bytes()[4:8], "little"), 0b11)   # checked by the source
            self.assertEqual(found, {".gitignore", "new.py", "mod.py", "ci/unit_tests.py", "ci/unit/test_mod.py"})
            self.assertFalse(root.exists())

    git = TestStagedRunsIndex.git


class PythonOfTheTests(unittest.TestCase):
    """The tests of the `tests` command need a Python with Django: .venv-tests of the clone, for a worktree of the main clone."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.main, self.tree = Path(folder.name).resolve() / "main", Path(folder.name).resolve() / "tree"
        self.main.mkdir()
        for command in (["init", "-q"], ["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "x"],
                        ["worktree", "add", "-q", str(self.tree)]):
            TestStagedRunsIndex().git(self.main, *command)

    def python(self, root, place="bin/python"):
        path = root / ".venv-tests" / place
        path.parent.mkdir(parents=True)
        path.write_text("", encoding="utf-8")
        return str(path)

    def test_own_folder_first_then_the_main_clone(self):
        self.assertEqual(unit_tests.python_of_the_tests(self.tree), "")
        main = self.python(self.main, "Scripts/python.exe")
        self.assertEqual(unit_tests.python_of_the_tests(self.tree), main)
        own = self.python(self.tree)
        self.assertEqual(unit_tests.python_of_the_tests(self.tree), own)

    def test_the_variable_of_the_person_wins(self):
        self.python(self.main)
        with mock.patch.object(unit_tests, "REPO", self.main), mock.patch.dict("os.environ", RACCODE_TEST_PYTHON="mine"):
            self.assertEqual(unit_tests.test_environment()["RACCODE_TEST_PYTHON"], "mine")


if __name__ == "__main__":
    unittest.main()
