"""A part of test_review_checks__files.py: repeated messages, --only and paths."""
import unittest
from unittest import mock

from test_review_checks__files import BranchCase, in_folder
from raccode.files import api as files_api
from raccode.files import review as files_review


class SameMessages(BranchCase):
    def test_same_message_twice(self):
        """The first stage already has the same finding: the new one is the one that the base commit did not have."""
        base = "ARG RELEASE=1\nFROM b AS a\nRUN echo $RELEASE\nFROM b\nARG RELEASE\nRUN echo $RELEASE\n"
        self.assertEqual({("DOCKERFILE/argument-not-declared", "Dockerfile", 5)},
                         self.review({"Dockerfile": base}, {"Dockerfile": base.replace("FROM b\nARG RELEASE\n", "FROM b\n")}))
        self.assertEqual(set(), self.review({"Dockerfile": base}, {"Dockerfile": "# x\n# y\n# z\n" + base}))

    def test_same_message_inserted_above(self):
        """A copy of an old line is put above it: only the added one is a finding of the branch."""
        stage = "FROM b AS s{}\nCOPY settings.toml /\n"
        found = {("DOCKERFILE/copy-missing", "Dockerfile", 2)}
        self.assertEqual(found, self.review({"Dockerfile": stage.format(1)}, {"Dockerfile": stage.format(0) + stage.format(1)}))

    def test_paths_with_spaces_and_other_letters(self):
        base = {"мой сервис/Dockerfile": "FROM b\nCOPY данные.txt /\n", "мой сервис/данные.txt": "1\n"}
        self.assertEqual({("DOCKERFILE/copy-missing", "мой сервис/Dockerfile", 2)}, self.review(base, {"мой сервис/данные.txt": None}))

    def test_numbers_of_a_message_do_not_make_it_new(self):
        old = "FROM b\nCOPY . /app\nRUN pip install -r requirements.txt\n"
        base = {"Dockerfile": old, "requirements.txt": "a==1\n", "app.py": ""}
        self.assertEqual(set(), self.review(base, {"Dockerfile": "# the image of the site\n" + old}, REVIEW_ALL_CODES="on"))   # «COPY . (line 2)» became line 3

    def test_python_only_branch_reads_no_config(self):
        self.repository({"Dockerfile": "FROM b\n", "a.py": "x = 1\n"}, {"a.py": "x = 2\n"})
        with in_folder(self.root), mock.patch.object(files_api, "check", side_effect=AssertionError("the repository is read")):
            self.assertEqual([], files_review.findings_of_branch(str(self.root), {"a.py": {1}}, "HEAD", False, []))

    def test_only(self):
        base, change = {"a.py": ""}, {"Dockerfile": "FROM b\nCOPY requirements.txt /\n", "a.sh": "npm ci\nnpm run build\n"}
        both = {("DOCKERFILE/copy-missing", "Dockerfile", 2), ("SHELL/failure-not-seen", "a.sh", 1)}
        self.assertEqual(both, self.review(base, change, REVIEW_ALL_CODES="on"))
        self.assertEqual(both - {("DOCKERFILE/copy-missing", "Dockerfile", 2)}, self.review(base, change, "--base", "HEAD", "--only", "SHELL", REVIEW_ALL_CODES="on"))
        self.assertEqual(set(), self.review(base, change, "--base", "HEAD", "--only", "XSS", REVIEW_ALL_CODES="on"))


if __name__ == "__main__":
    unittest.main()
