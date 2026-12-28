"""A part of test_review_checks__whole.py: the kinds about access that only a note names."""
import shlex
import subprocess
import unittest

from review_forms.object_not_filtered import job_view
from test_review_checks__whole import WholeCase


class TestWeakAccessKinds(WholeCase):
    """A kind about access that is right less than 7 times in 10 is not in the list, and not one place of it is lost."""
    files = job_view("class Import(APIView):\n    def post(self, request, space_id, pk):\n        return Response(ImportJob.objects.get(pk=pk).html)\n")
    LINE = files["jobs/views.py"].splitlines().index("        return Response(ImportJob.objects.get(pk=pk).html)") + 1
    PLACE = "jobs/views.py:{}".format(LINE)
    NOTE = "OBJECT_NOT_FILTERED: 1 more place to check by hand, a finding of this kind is right less often than 7 times in 10: {}; to list it with the reasons: ".format(PLACE)

    def test_the_note_names_the_place_and_the_command(self):
        report = self.report("--all")
        self.assertNotIn("[OBJECT_NOT_FILTERED]", report)
        self.assertEqual(["Note: " + self.NOTE], [line.split("the reasons: ")[0] + "the reasons: " for line in report.splitlines() if "OBJECT_NOT_FILTERED: 1" in line])
        self.assertIn("--all --only OBJECT_NOT_FILTERED", report)

    def test_who_asks_gets_the_finding(self):
        for arguments, settings in ((("--all", "--only", "OBJECT_NOT_FILTERED"), {}), (("--all",), {"REVIEW_ALL_CODES": "on"}),
                                    (("--all",), {"OBJECT_NOT_FILTERED_CHECK": "block"})):
            with self.subTest(arguments=arguments, settings=settings):
                report = self.report(*arguments, **settings)
                self.assertIn(self.PLACE + " [OBJECT_NOT_FILTERED]", report)
                self.assertNotIn("more place to check by hand", report)

    def test_the_command_works_in_another_folder_too(self):
        (self.root / "jobs/use.py").write_text("from jobs.models import ImportJob\nfrom jobs.views import IsMember\n\nprint(IsMember, ImportJob.is_open_to)\n", encoding="utf-8")
        report = self.run_checks("--path", ".", folder="jobs").stdout
        self.assertIn("No findings in the list, but the Notes name places", report)
        command = next(line for line in report.splitlines() if self.NOTE in line).partition("review_checks.py ")[2]
        again = self.run_checks(*shlex.split(command), folder="jobs").stdout
        self.assertIn(self.PLACE + " [OBJECT_NOT_FILTERED]", again)

    def test_a_project_turns_the_kind_on(self):
        (self.root / "raccode.toml").write_text('enable = ["OBJECT_NOT_FILTERED/kept-row-by-id"]\n', encoding="utf-8")
        self.commit_all()
        self.assertIn(self.PLACE + " [OBJECT_NOT_FILTERED]", self.report("--all"))

    def test_a_branch(self):
        (self.root / "jobs/views.py").write_text(self.files["jobs/views.py"].replace("pk=pk)", "id=pk)"), encoding="utf-8")
        self.assertIn(self.NOTE, self.report("--base", "HEAD"))

    def commit_all(self):
        for command in (["add", "-A"], ["-c", "user.name=a", "-c", "user.email=a@b.c", "commit", "-qm", "b"]):
            subprocess.run(["git", *command], cwd=self.root, check=True, capture_output=True)


if __name__ == "__main__":
    unittest.main()
