"""A part of test_review_checks__base.py: an incomplete copy of a repository."""
import unittest


from test_review_checks__base import ATTENTION, BaseCase


class TestPartialCloneCase(BaseCase):
    def setUp(self):
        super().setUp()
        self.git("config", "uploadpack.allowFilter", "true")
        self.git("config", "uploadpack.allowAnySHA1InWant", "true")

    def clone(self, files, *options):
        self.git("rm", "-q", "gone.py")
        self.commit(files)
        copy = self.root / "copy"
        self.git("clone", "-q", "--filter=blob:none", *options, "-b", "work", self.origin.as_uri(), str(copy), folder=self.root)
        self.missing = self.lost(copy)
        self.assertTrue(self.missing)
        self.origin.rename(self.root / "away")   # there is no server; back() returns it
        return copy

    def back(self):
        (self.root / "away").rename(self.origin)

    def lost(self, copy):
        return [line for line in self.git("rev-list", "--objects", "--all", "--missing=print", folder=copy).splitlines() if line.startswith("?")]


class TestPartialClone(TestPartialCloneCase):
    """git clone --filter=blob:none: the content of old files is not downloaded one by one, the report names the files without it."""

    def test_without_the_server_the_other_files_are_checked(self):
        copy = self.clone({"a.py": "def a():\n    return 2\n", "n.py": "def n():\n    return open('n').read()\n"})
        result = self.run_checks("--base", "origin/main", folder=copy)
        lines = result.stdout.splitlines()
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("in 1 changed files", lines[0])
        self.assertTrue(lines[1].startswith(ATTENTION + "not checked, this partial clone lacks the contents in the base of 1 file: a.py."), lines[1])
        self.assertIn("n.py:1 ", result.stdout)
        self.assertEqual(self.missing, self.lost(copy))

    def test_a_base_that_is_asked_for_needs_no_setting(self):
        self.commit({"b.py": "def b():\n    return 2\n"})
        self.assertIn(ATTENTION, self.run_checks(BASE_BRANCH="develop").stdout)
        self.assertNotIn(ATTENTION, self.run_checks("--base", "main", BASE_BRANCH="develop").stdout)

    def test_a_whole_project_and_a_folder_need_no_old_contents(self):
        copy = self.clone({"a.py": "def a():\n    return 2\n", "n.py": "def n():\n    return 1\n"})
        self.back()
        for options in (("--all",), ("--path", "n.py")):
            result = self.run_checks(*options, folder=copy)
            self.assertEqual(0, result.returncode)
            self.assertNotIn(ATTENTION, result.stdout)
            self.assertEqual(self.missing, self.lost(copy))

    def test_no_file_can_be_compared(self):
        copy = self.clone({"a.py": "def a():\n    return 2\n"})
        result = self.run_checks("--base", "origin/main", folder=copy)
        self.assertEqual(4, result.returncode)
        self.assertIn("NOT CHECKED, no file was reviewed: this partial clone lacks the contents in the base of 1 file: a.py", result.stdout.splitlines()[0])

    def test_a_deleted_file_is_told(self):
        """What the branch removed together with a file is not seen without its content: this must be said."""
        copy = self.clone({"n.py": "def n():\n    return 1\n"})
        for options in ((), ("--all-lines",)):
            result = self.run_checks("--base", "origin/main", *options, folder=copy)
            self.assertEqual(0, result.returncode, result.stdout)
            self.assertIn("in 1 changed files", result.stdout.splitlines()[0])
            self.assertTrue(result.stdout.splitlines()[1].startswith(ATTENTION + "this partial clone lacks the contents in the base of 1 file: gone.py."), result.stdout)

    def test_new_files_alone_need_no_contents(self):
        self.git("checkout", "-q", "-b", "more")
        self.commit({"n.py": "def n():\n    return 1\n"})
        copy = self.root / "copy"
        self.git("clone", "-q", "--filter=blob:none", "-b", "more", self.origin.as_uri(), str(copy), folder=self.root)
        result = self.run_checks("--base", "origin/main", folder=copy)
        self.assertEqual(0, result.returncode, result.stdout)
        self.assertNotIn(ATTENTION, result.stdout)

    def test_every_line_of_a_file_without_its_old_contents(self):
        copy = self.clone({"a.py": "def a():\n    return 2\n"})
        lines = self.run_checks("--base", "origin/main", "--all-lines", folder=copy).stdout.splitlines()
        self.assertIn("in 1 changed files", lines[0])
        self.assertIn("lacks the contents in the base of 2 files: a.py, gone.py.", lines[1])

    def test_not_checked_files_are_those_of_the_path(self):
        (self.origin / "far").mkdir()
        copy = self.clone({"a.py": "def a():\n    return 2\n", "far/f.py": "def f():\n    return 1\n"})
        attention = [line for line in self.run_checks("--base", "origin/main", "--path", "far", folder=copy).stdout.splitlines() if line.startswith(ATTENTION)]
        self.assertEqual(1, len(attention))   # the folder has no unchecked files, but what the branch removed outside it was not seen
        self.assertTrue(attention[0].startswith(ATTENTION + "this partial clone lacks the contents in the base of 2 files: a.py, gone.py. What the branch took out"), attention)

    def test_more_files_than_a_command_line_holds(self):
        names = ["{}_{}.py".format("a" * 90, number) for number in range(450)]
        self.git("checkout", "-q", "main")
        self.commit({name: "A = {}\n".format(number) for number, name in enumerate(names)})
        self.git("checkout", "-q", "-B", "work")
        copy = self.clone({**{name: "B = 2\n" for name in names[:225]}, **{"n" + name: "def n{}():\n    return 1\n".format(number) for number, name in enumerate(names)}})
        result = self.run_checks("--base", "origin/main", folder=copy)
        self.assertIn("in 450 changed files", result.stdout.splitlines()[0])
        self.assertIn("in the base of 225 files: ", result.stdout.splitlines()[1])
        self.assertNotIn("CHECKS_SKIPPED", result.stdout)
        self.assertNotIn("Traceback", result.stderr)

    def test_nothing_checked_and_another_base_than_asked(self):
        copy = self.clone({"a.py": "def a():\n    return 2\n"})
        lines = self.run_checks("--base", "develop", folder=copy, REVIEW_BASE_BRANCH="origin/main", BASE_BRANCH="origin/main").stdout.splitlines()
        self.assertIn("NOT CHECKED", lines[0])
        self.assertTrue(lines[1].startswith(ATTENTION + "--base develop was not used"), lines)


if __name__ == "__main__":
    unittest.main()
