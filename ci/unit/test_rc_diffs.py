"""Unit tests of diffs.py and of reading the diff of a branch: headers of git diff with quoted names, lines of a file that look like a header, and the git settings of a person."""
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from load_modules import REPO

sys.path.insert(0, str(REPO / "src"))
from raccode import core  # noqa: E402
from raccode.clones import api as clones  # noqa: E402
from raccode.diffs import PREFIXES, batch_contents, hunks, path_of, plain_names  # noqa: E402

TOTAL = '''def {}(rows, rate):
    result = 0
    lost = []
    for row in rows:
        if row["paid"] and row["price"] > 0:
            result += row["price"] * rate
        elif row["discount"]:
            result -= row["discount"] / 100
        else:
            lost.append(row["id"])
    if lost:
        raise ValueError(", ".join(lost))
    return round(result, 2)
'''
USED = '''import os


def helper(folder):
    return os.path.join(folder, "all.txt")


def run(folder):
    first = "{0}"
    second = 2
    third = "{0}"
    print(first, second, third)
    return {0}
'''


class HeadTests(unittest.TestCase):
    def test_names(self):
        for text, path in (("a/shop/views.py", "shop/views.py"), ("b/two words.py\t", "two words.py"), ("/dev/null", None), ('"b/a \\"b\\".py"', 'a "b".py'),
                           ('"b/tab\\there.py"', "tab\there.py"), ('"a/back\\\\slash.py"\t', "back\\slash.py"), ('"b/bell\\007.py"', "bell\x07.py"), ("b/b/x.py", "b/x.py"), ('"b/\u00e9\\\\200.py"', "\u00e9\\200.py")):
            self.assertEqual(path_of(text), path, text)

    def test_lists_of_names(self):
        listed = '"a \\"b\\".py"\nplain.py\n"\\321\\204.py"\n'
        for command in (["git", "ls-files"], ["git", "-c", "core.quotepath=off", "grep", "-lwF", "-e", "x"], ["git", "diff", "--name-only", "HEAD"]):
            self.assertEqual(plain_names(command, listed), 'a "b".py\nplain.py\n\u0444.py\n', command)
        self.assertEqual(plain_names(["git", "grep", "-n", "-e", "x"], '"a \\"b\\".py":4:"text"\n'), 'a "b".py:4:"text"\n')
        for command in (["git", "ls-files", "-z"], ["git", "grep", "-h", "-e", "-l"], ["git", "show", "HEAD:x"], ["node", "ls-files"]):
            self.assertEqual(plain_names(command, listed), listed, command)

    def test_lines_that_look_like_heads(self):
        text = ('diff --git a/x.sql b/x.sql\n--- a/x.sql\n+++ b/x.sql\n@@ -3,2 +3 @@ create\n--- a/note\n-@@ -1 +1 @@\n+++ b/other\n'
                'diff --git a/new.py b/new.py\nnew file mode 100644\n--- /dev/null\n+++ b/new.py\n@@ -0,0 +1 @@\n+x\n\\ No newline at end of file\n'
                'diff --git a/old.py b/old.py\n--- a/old.py\n+++ /dev/null\n@@ -7 +6,0 @@\n-y\n')
        found = hunks(text)
        self.assertEqual([(one.old_path, one.path, one.old_first, one.old_count, one.first, one.count) for one in found],
                         [("x.sql", "x.sql", 3, 2, 3, 1), (None, "new.py", 0, 0, 1, 1), ("old.py", None, 7, 1, 6, 0)])
        self.assertEqual([(one.removed, one.added) for one in found], [(["-- a/note", "@@ -1 +1 @@"], ["++ b/other"]), ([], ["x"]), (["y"], [])])


class BranchTests(unittest.TestCase):
    """A function that lost its last use and a copy, in files whose names git writes in quotes."""

    @unittest.skipIf(os.name == "nt", "no such file name on Windows")
    def test_quoted_names_and_settings_of_the_person(self):
        with tempfile.TemporaryDirectory() as folder:
            def git(*arguments):
                return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *arguments], cwd=folder, check=True, capture_output=True, text=True).stdout

            def write(name, text):
                Path(folder, name).write_text(text, encoding="utf-8")
            git("init", "-q")
            write('a "b".py', USED.format("helper(folder)"))
            write("base.py", TOTAL.format("total"))
            git("add", "-A")
            git("commit", "-q", "-m", "base")
            write('a "b".py', USED.format("folder"))
            write('c "d".py', TOTAL.format("sum_of") + "\n\nprint(sum_of([], 1))\n")
            git("add", "-A")
            self.assertEqual(sorted({hunk.path for hunk in hunks(git("diff", *PREFIXES, "-U0", "HEAD"))}), ['a "b".py', 'c "d".py'])
            for setting in ("", "diff.noprefix", "diff.mnemonicPrefix", "grep.column", "diff.interHunkContext"):
                if setting:
                    git("config", setting, "5" if setting.endswith("Context") else "true")
                said = subprocess.run([sys.executable, "-m", "raccode", "--base", "HEAD", "--no-django"], cwd=folder, capture_output=True, text=True, encoding="utf-8",
                                      env=dict(os.environ, PYTHONPATH=str(REPO / "src"), REVIEW_MAX_OUTPUT_LINES="1000")).stdout
                self.assertIn('a "b".py:4 [LEFT_BEHIND]', said, setting)
                self.assertIn("1 further similar pair", said, setting)   # no import reaches a file of this name: the copy weighs less
                if setting:
                    git("config", "--unset", setting)

    def test_a_folder_the_branch_takes_away_is_not_read(self):
        """Only the numbers of today's lines are asked: the text of a removed folder of packages, millions of lines, took all the memory."""
        before = os.getcwd()
        with tempfile.TemporaryDirectory() as folder:
            def git(*arguments):
                return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *arguments], cwd=folder, check=True, capture_output=True, text=True).stdout
            git("init", "-q")
            Path(folder, "packages").mkdir()
            Path(folder, "packages", "big.py").write_text("GONE = 1\n" * 50, encoding="utf-8")
            Path(folder, "kept.py").write_text("a = 1\nb = 2\nc = 3\n", encoding="utf-8")
            git("add", "-A")
            git("commit", "-q", "-m", "base")
            base = git("rev-parse", "HEAD").strip()
            Path(folder, "packages", "big.py").unlink()
            Path(folder, "kept.py").write_text("a = 1\nb = 5\nc = 3\nd = 4\n", encoding="utf-8")
            Path(folder, "added.py").write_text("ADDED = 1\nMORE = 2\n", encoding="utf-8")
            git("add", "-A")
            answers, run_process = [], core.run_process

            def remembering(*arguments, **options):
                answers.append(run_process(*arguments, **options))
                return answers[-1]
            os.chdir(folder)
            try:
                with unittest.mock.patch.object(core, "run_process", remembering):
                    lines = {path: set(core.changed_line_numbers(base, path, False)) for path in ("kept.py", "added.py")}
                    of_copies = clones.changed_lines(base)
            finally:
                os.chdir(before)
        self.assertEqual(lines, {"kept.py": {2, 4}, "added.py": {1, 2}})
        self.assertEqual(dict(of_copies), lines)
        self.assertTrue(answers)
        self.assertNotIn("GONE", "".join(output or "" for _code, output, _error in answers))

    def test_contents_of_many_files_at_once(self):
        """Old contents by git's number, in the order asked: with a line that looks like a head, not in UTF-8, empty, with a mark at its start, and one that is not there."""
        contents = [b"a = 1\n" + b"0" * 40 + b" blob 5\n", "# \u0446\u0435\u043d\u0430\n".encode("cp1251"), b"", b"\xef\xbb\xbfb = 2", b"c = 3\r\n"]
        with tempfile.TemporaryDirectory() as folder:
            before = os.getcwd()
            os.chdir(folder)
            try:
                subprocess.run(["git", "init", "-q"], check=True)
                names = [subprocess.run(["git", "hash-object", "-w", "--stdin"], input=content, capture_output=True, check=True).stdout.decode().strip() for content in contents]
                asked = [*names[:2], "1" * 40, *names[2:], names[0]]
                for portion in (core.PORTION_BYTES, 1):
                    with unittest.mock.patch.object(core, "PORTION_BYTES", portion):
                        texts = list(core.texts_of_contents(asked))
                    self.assertEqual(texts, [contents[0].decode(), "# \ufffd\ufffd\ufffd\ufffd\n", "", "", "b = 2", "c = 3\r\n", contents[0].decode()])
                self.assertEqual(list(core.texts_of_contents([])), [])
            finally:
                os.chdir(before)
        self.assertEqual(list(batch_contents(b"", 1)), [None])


if __name__ == "__main__":
    unittest.main()
