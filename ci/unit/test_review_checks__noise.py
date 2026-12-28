"""Unit tests of ci/launch/review_checks.py: forms of false findings (noise) and real forms beside them.

Every test builds a tiny project in a temporary folder (git init there, an empty base commit), writes the files of the
branch on top and runs review_checks.py --base HEAD as a process of its own. The codes of the findings in the function or
line of the sample are compared: a form of noise gives nothing, a real form gives a finding."""
import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from load_modules import TOOLS
from raccode import core

SCRIPT = Path(os.environ.get("RACCODE_SCRIPT", str(TOOLS / "review_checks.py")))   # another version: a before/after run
NOTED_LINE = re.compile(r"Note: (?P<code>[A-Z_]+): \d+ more places? to check by hand, [^:]+: (?P<places>.+?); to list ")
FINDING_LINE = re.compile(r"^\s+(?P<file>[^\s:]+):(?P<line>\d+) \[(?P<code>[^\]]+)\]")
SECTION_LINE = re.compile(r"^(BLOCKING|CHECK) ")
TIME_LIMIT_SECONDS = 120

DJANGO_SETTINGS = "INSTALLED_APPS = ['shop']\n"
USER_MODEL = """
from django.db import models


class User(models.Model):
    email = models.CharField(max_length=200)
"""


def dedent(text):
    return textwrap.dedent(text).lstrip("\n")


class ReviewCase(unittest.TestCase):
    """A temporary git repository: base is the files of the base commit, change the files of the branch (not committed)."""

    def run_checks(self, change, base=None):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        environment = {name: value for name, value in os.environ.items()
                       if not name.startswith(("GIT_", "VIRTUAL_ENV"))}
        environment.update(REVIEW_MAX_OUTPUT_LINES="100000", PATH=os.defpath)

        def git(*arguments):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
                           + list(arguments), cwd=str(root), check=True, capture_output=True, env=environment)

        def write(files):
            for name, text in files.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(dedent(text), encoding="utf-8")

        git("init", "-q")
        write(base or {})
        git("add", "-A")
        git("commit", "-q", "--allow-empty", "-m", "base")
        write(change)
        completed = subprocess.run([sys.executable, "-B", str(SCRIPT), "--base", "HEAD", "--all-lines"], cwd=str(root),
                                   capture_output=True, text=True, encoding="utf-8", errors="replace",
                                   timeout=TIME_LIMIT_SECONDS, env=environment)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        findings, severity = [], None
        for line in completed.stdout.splitlines():
            section = SECTION_LINE.match(line)
            if section:
                severity = section.group(1)
            match = FINDING_LINE.match(line)
            if match:
                findings.append((severity, match.group("file"), int(match.group("line")), match.group("code")))
            noted = NOTED_LINE.match(line)   # a kind that is right too seldom for the list: its places are in a Note
            for path, lines in re.findall(r"([^:;]+):([\d, ]+)(?:; |$)", noted.group("places")) if noted else ():
                findings += [("NOTE", path, int(number), noted.group("code")) for number in lines.split(", ")]
        self.output = completed.stdout
        return findings

    def codes(self, findings, file_name, line_number=None):
        return {code for _, path, line, code in findings
                if path == file_name and (line_number is None or line == line_number)}

    def line_of(self, text, fragment):
        """The number (from 1) of the first line of dedent(text) that has the fragment."""
        for number, line in enumerate(dedent(text).splitlines(), start=1):
            if fragment in line:
                return number
        raise AssertionError("no line with {!r}".format(fragment))


class LeftToLintersTest(ReviewCase):
    """Checks that ruff or wemake-python-styleguide has give no findings here any more."""

    SOURCE = """
    def total(order_list):
        a = order_list
        tmp = a
        return tmp * 37 if a else (1 if tmp else (2 if a else 3))


    def load(path_name):
        try:
            return int(path_name)
        except Exception:
            return 0
        except ValueError:
            return 1
    """

    def test_no_own_findings_of_linter_rules(self):
        findings = self.run_checks({"calc.py": self.SOURCE})
        # NESTED_CONDITIONAL is wemake WPS509; except ValueError after except Exception is WPS448 (built-in exceptions)
        removed = {"SHORT_NAME", "UNCLEAR_NAME", "MAGIC_NUMBER", "LIST_FOR_FIRST", "NESTED_CONDITIONAL", "EXCEPT_ORDER"}
        self.assertEqual(self.codes(findings, "calc.py") & removed, set(), self.output)

    def test_a_later_except_that_runs(self):
        """except Exception takes no KeyboardInterrupt: a bare except, or one that names such a class, runs after it. A class below Exception never does."""
        head = "def load(job):\n    try:\n        return job()\n    except Exception:\n        return None\n"
        for later, is_found in (("except:", False), ("except object:", False), ("except BaseException:", False), ("except (JobError, KeyboardInterrupt):", False), ("except JobError:", True)):
            with self.subTest(later):
                source = "from app.errors import JobError\n\n\n" + head + "    " + later + "\n        raise\n"
                findings = self.run_checks({"load.py": source}, base={"raccode.toml": 'enable = ["EXCEPT_ORDER"]\n'})
                self.assertEqual("EXCEPT_ORDER" in self.codes(findings, "load.py"), is_found, self.output)

    def test_own_code_with_ruff_analog_stays_without_project_ruff_settings(self):
        source = """
        from urllib.request import urlopen


        def fetch(url):
            return urlopen(url)
        """
        findings = self.run_checks({"client.py": source})
        self.assertIn("HTTP_WITHOUT_TIMEOUT", self.codes(findings, "client.py", self.line_of(source, "urlopen(url)")),
                      self.output)


OWNED_MODELS = """
from django.db import models


class User(models.Model):
    email = models.CharField(max_length=200)


class Note(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    text = models.TextField()
"""
# plane: every model inherits created_by from BaseModel; access goes by project membership
AUDIT_MODELS = """
from django.db import models


class User(models.Model):
    email = models.CharField(max_length=200)


class BaseModel(models.Model):
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)

    class Meta:
        abstract = True


class Project(BaseModel):
    name = models.CharField(max_length=200)


class ProjectMember(BaseModel):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="project_projectmember")
    member = models.ForeignKey(User, on_delete=models.CASCADE)


class State(BaseModel):
    project = models.ForeignKey(Project, on_delete=models.CASCADE)
    name = models.CharField(max_length=200)


class Cycle(BaseModel):
    project = models.ForeignKey(Project, on_delete=models.CASCADE)
    name = models.CharField(max_length=200)


class Label(BaseModel):
    project = models.ForeignKey(Project, on_delete=models.CASCADE)
    name = models.CharField(max_length=200)
"""
VIEW_HEADER = """
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from shop.models import Cycle, Note, Project, State
"""


class ObjectNotFilteredTest(ReviewCase):
    def check_view(self, models_text, view_body):
        view_text = VIEW_HEADER + dedent(view_body)
        findings = self.run_checks({"shop/models.py": models_text, "shop/views.py": view_text})
        return self.codes(findings, "shop/views.py")

    def test_own_owner_field_and_only_is_authenticated_is_reported(self):
        codes = self.check_view(OWNED_MODELS.replace("class Note", "class Cycle(models.Model):\n    pass\n\n\n"
                                                     "class Project(models.Model):\n    pass\n\n\n"
                                                     "class State(models.Model):\n    pass\n\n\nclass Note"), """

            class NoteView(APIView):
                permission_classes = [IsAuthenticated]

                def get(self, request, note_id):
                    note = Note.objects.get(pk=note_id)
                    return Response({"text": note.text})
            """)
        self.assertIn("OBJECT_NOT_FILTERED", codes, self.output)

    def test_permission_decorator_of_the_project_is_not_reported(self):
        codes = self.check_view(OWNED_MODELS.replace("class Note", "class Cycle(models.Model):\n    pass\n\n\n"
                                                     "class Project(models.Model):\n    pass\n\n\n"
                                                     "class State(models.Model):\n    pass\n\n\nclass Note"), """
            from shop.permissions import allow_permission


            class NoteView(APIView):
                @allow_permission(allowed_roles=["admin"], level="PROJECT")
                def get(self, request, note_id):
                    note = Note.objects.get(pk=note_id)
                    return Response({"text": note.text})
            """)
        self.assertNotIn("OBJECT_NOT_FILTERED", codes, self.output)

    def test_own_permission_class_is_not_reported(self):
        codes = self.check_view(OWNED_MODELS.replace("class Note", "class Cycle(models.Model):\n    pass\n\n\n"
                                                     "class Project(models.Model):\n    pass\n\n\n"
                                                     "class State(models.Model):\n    pass\n\n\nclass Note"), """
            from shop.permissions import ProjectEntityPermission


            class NoteView(APIView):
                permission_classes = [ProjectEntityPermission]

                def get(self, request, note_id):
                    note = Note.objects.get(pk=note_id)
                    return Response({"text": note.text})
            """)
        self.assertNotIn("OBJECT_NOT_FILTERED", codes, self.output)

    def test_membership_filter_later_in_the_chain_is_not_reported(self):
        codes = self.check_view(OWNED_MODELS.replace("class Note", "class Project(models.Model):\n    pass\n\n\n"
                                                     "class State(models.Model):\n    pass\n\n\n"
                                                     "class Cycle(models.Model):\n    user = models.ForeignKey(User, "
                                                     "on_delete=models.CASCADE)\n\n\nclass Note"), """

            class CycleView(APIView):
                def get(self, request, cycle_id):
                    cycle = (
                        Cycle.objects.filter(pk=cycle_id)
                        .filter(project__project_projectmember__member=self.request.user)
                        .first()
                    )
                    return Response({"name": cycle.name})
            """)
        self.assertNotIn("OBJECT_NOT_FILTERED", codes, self.output)

    def test_audit_created_by_of_a_shared_base_is_not_an_owner_in_a_view(self):
        codes = self.check_view(AUDIT_MODELS, """

            class CycleView(APIView):
                def get(self, request, project_id, cycle_id):
                    cycle = Cycle.objects.get(pk=cycle_id, project_id=project_id)
                    return Response({"name": cycle.name})
            """)
        self.assertNotIn("OBJECT_NOT_FILTERED", codes, self.output)

    def test_related_field_of_any_row_in_a_serializer_stays(self):
        serializer_text = """
        from rest_framework import serializers

        from shop.models import Cycle, State


        class CycleCreateSerializer(serializers.ModelSerializer):
            state_id = serializers.PrimaryKeyRelatedField(queryset=State.objects.all(), source="state")

            class Meta:
                model = Cycle
                fields = ["name", "state_id"]
        """
        view = """
        from shop.serializers import CycleCreateSerializer


        def create_cycle(request):
            serializer = CycleCreateSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            return serializer.save()
        """
        # other code keeps the rows of both tables to the members of their project: only that shows a link to any row to be a defect
        kept = """
        from shop.models import Cycle, State


        def states(request):
            return State.objects.filter(project__project_projectmember__member=request.user)


        def cycles(request):
            return Cycle.objects.filter(project__project_projectmember__member=request.user)


        def state_name(request, pk):
            return State.objects.get(pk=pk, project__project_projectmember__member=request.user).name
        """
        # a serializer some code hands client data (an unused one never takes an id from a client)
        findings = self.run_checks({"shop/models.py": AUDIT_MODELS, "shop/serializers.py": serializer_text},
                                   base={"shop/views.py": view, "shop/states.py": kept})
        self.assertIn("OBJECT_NOT_FILTERED", self.codes(findings, "shop/serializers.py",
                                                       self.line_of(serializer_text, "state_id =")), self.output)


MIGRATION_TEXT = """
from django.db import migrations, models


class Migration(migrations.Migration):
    operations = [
        migrations.CreateModel(
            name="Team",
            fields=[("id", models.AutoField(primary_key=True))],
        ),
        migrations.AddField(
            model_name="team",
            name="title",
            field=models.CharField(max_length=200),
        ),
        migrations.AddField(
            model_name="project",
            name="code",
            field=models.CharField(max_length=20),
        ),
    ]
"""


class MigrationNotNullTest(ReviewCase):
    def setUp(self):
        super().setUp()
        saved = os.environ.get("REVIEW_ALL_CODES")
        os.environ["REVIEW_ALL_CODES"] = "on"   # MIGRATION_NOT_NULL/field-no-default is off by default (noise budget): this class tests detection
        self.addCleanup(lambda: os.environ.pop("REVIEW_ALL_CODES") if saved is None
                        else os.environ.__setitem__("REVIEW_ALL_CODES", saved))

    def test_add_field_to_a_model_of_the_same_migration_is_not_reported(self):
        findings = self.run_checks({"shop/migrations/0002_team.py": MIGRATION_TEXT})
        path = "shop/migrations/0002_team.py"
        self.assertNotIn("MIGRATION_NOT_NULL", self.codes(findings, path, self.line_of(MIGRATION_TEXT, 'model_name="team"') - 1),
                         self.output)
        self.assertIn("MIGRATION_NOT_NULL", self.codes(findings, path, self.line_of(MIGRATION_TEXT, 'model_name="project"') - 1),
                      self.output)

    def test_field_that_is_nullable_itself_is_not_reported(self):
        text = MIGRATION_TEXT.replace("models.CharField(max_length=20)", "oscar.models.fields.NullCharField(max_length=20)")
        findings = self.run_checks({"shop/migrations/0002_team.py": text})
        self.assertNotIn("MIGRATION_NOT_NULL", self.codes(findings, "shop/migrations/0002_team.py"), self.output)
        text = MIGRATION_TEXT.replace("models.CharField(max_length=20)", "models.CharField(max_length=20, null='True')")
        findings = self.run_checks({"shop/migrations/0002_team.py": text})
        self.assertNotIn("MIGRATION_NOT_NULL", self.codes(findings, "shop/migrations/0002_team.py"), self.output)

    def test_auto_now_and_a_wrapped_nullable_field_are_not_reported(self):
        """742: auto_now(_add) — the schema editor fills old rows with now(); encrypt(models.CharField(null=True)) —
        the field inside the wrapper allows null. The wrapped field without null still is a finding."""
        for field in ("models.DateTimeField(auto_now=True)", "models.DateTimeField(auto_now_add=True)",
                      "encrypt(models.CharField(max_length=20, null=True))"):
            text = MIGRATION_TEXT.replace("models.CharField(max_length=20)", field)
            findings = self.run_checks({"shop/migrations/0002_team.py": text})
            self.assertNotIn("MIGRATION_NOT_NULL", self.codes(findings, "shop/migrations/0002_team.py"), field)
        text = MIGRATION_TEXT.replace("models.CharField(max_length=20)", "encrypt(models.CharField(max_length=20))")
        findings = self.run_checks({"shop/migrations/0002_team.py": text})
        self.assertIn("MIGRATION_NOT_NULL", self.codes(findings, "shop/migrations/0002_team.py"), self.output)


INDEX_MODELS = """
from django.conf import settings
from django.db import models


class Label(models.Model):
    name = models.CharField(max_length=200)


class Project(models.Model):
    name = models.CharField(max_length=200)


class Issue(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE)
    labels = models.ManyToManyField(Label)
    title = models.CharField(max_length=200)
    created_at = models.DateTimeField()


class Setting(models.Model):
    key = models.CharField(max_length=100)
    value = models.CharField(max_length=200)


class Membership(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    last_renewal_date = models.DateField(null=True)


class Visit(models.Model):
    path = models.CharField(max_length=200)
    seen = models.DateTimeField(auto_now_add=True)


class Member(AbstractUser):
    nickname = models.CharField(max_length=50)
"""


SAME_NAME_VISIT = """
from django.db import models


class Visit(models.Model):
    path = models.CharField(max_length=200{})
    seen = models.DateTimeField(auto_now_add=True)
"""


class SameNameModelTest(ReviewCase):
    """Visit in two applications, an index on path only in shop.Visit: the model is taken by the import of the file, not the first one."""
    def setUp(self):
        super().setUp()
        saved = os.environ.get("REVIEW_ALL_CODES")
        os.environ["REVIEW_ALL_CODES"] = "on"   # the code is off by default (noise budget): this class tests detection
        self.addCleanup(lambda: os.environ.pop("REVIEW_ALL_CODES") if saved is None
                        else os.environ.__setitem__("REVIEW_ALL_CODES", saved))


    QUERY = """
    {}


    def visits_of(path):
        return Visit.objects.filter(path=path)
    """

    def unindexed_lines(self, file_name, import_line):
        findings = self.run_checks({"blog/models.py": SAME_NAME_VISIT.format(""),
                                    "shop/models.py": SAME_NAME_VISIT.format(", db_index=True"),
                                    file_name: self.QUERY.format(import_line)})
        return {line for _, path, line, code in findings if path == file_name and code == "UNINDEXED_FILTER"}

    def test_model_of_the_import_decides(self):
        self.assertEqual(self.unindexed_lines("core/queries.py", "from shop.models import Visit"), set(), self.output)
        self.assertEqual(self.unindexed_lines("core/queries.py", "from blog.models import Visit"), {5}, self.output)

    def test_relative_import_reaches_the_own_app(self):
        self.assertEqual(self.unindexed_lines("shop/views.py", "from .models import Visit"), set(), self.output)
        self.assertEqual(self.unindexed_lines("blog/views.py", "from .models import Visit"), {5}, self.output)

    def test_ambiguous_model_gives_no_finding(self):
        self.assertEqual(self.unindexed_lines("core/queries.py", "from core.reexports import Visit"), set(), self.output)


class UnindexedFilterTest(ReviewCase):
    def setUp(self):
        super().setUp()
        saved = os.environ.get("REVIEW_ALL_CODES")
        os.environ["REVIEW_ALL_CODES"] = "on"   # the code is off by default (noise budget): this class tests detection
        self.addCleanup(lambda: os.environ.pop("REVIEW_ALL_CODES") if saved is None
                        else os.environ.__setitem__("REVIEW_ALL_CODES", saved))

    def unindexed_lines(self, source):
        findings = self.run_checks({"shop/models.py": INDEX_MODELS, "shop/queries.py": source})
        return {line for _, path, line, code in findings if path == "shop/queries.py" and code == "UNINDEXED_FILTER"}

    def test_narrowed_by_index_m2m_and_sorted_filter_are_not_reported(self):
        source = """
        from shop.models import Issue


        def project_issues(project_id, label_ids, title):
            by_project = Issue.objects.filter(project_id=project_id, title=title)
            by_label = Issue.objects.filter(labels__in=label_ids)
            return by_project, by_label, Issue.objects.filter(project=project_id).order_by("created_at")
        """
        self.assertEqual(self.unindexed_lines(source), set(), self.output)

    def test_lone_unindexed_filter_and_whole_table_sort_stay(self):
        source = """
        from shop.models import Issue


        def find_issues(title):
            by_title = Issue.objects.filter(title=title)
            return by_title, Issue.objects.order_by("-created_at")[:10]
        """
        self.assertEqual(self.unindexed_lines(source), {5, 6}, self.output)

    def test_small_reference_table_is_not_reported(self):
        source = """
        from shop.models import Setting


        def setting_value(key):
            return Setting.objects.get(key=key).value
        """
        self.assertEqual(self.unindexed_lines(source), set(), self.output)

    def test_table_with_auto_now_add_is_reported(self):
        source = """
        from shop.models import Membership, Visit


        def visits_of(path, day):
            visits = Visit.objects.filter(path=path)
            return visits, Membership.objects.filter(last_renewal_date=day)
        """
        self.assertEqual(self.unindexed_lines(source), {5, 6}, self.output)
        self.assertIn("Membership.last_renewal_date", self.output)
        self.assertIn("seen auto_now_add", self.output)

    def test_user_table_is_reported(self):
        source = """
        from shop.models import Member


        def by_nickname(nickname):
            return Member.objects.filter(nickname=nickname)
        """
        self.assertEqual(self.unindexed_lines(source), {5}, self.output)
        self.assertIn("user table", self.output)


ALLOW_ANY_VIEWS = """
from rest_framework.permissions import AllowAny
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from shop.models import Board


class EmailCheckView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [AnonRateThrottle]


class PublicBoardView(APIView):
    permission_classes = [AllowAny]

    def get(self, request, anchor):
        return Board.objects.get(anchor=anchor)


class BoardListView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        return Board.objects.all()
"""


class AllowAnyTest(ReviewCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"REVIEW_ALL_CODES": "on"})   # ALLOW_ANY is off by default: this class tests detection
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_throttled_and_link_key_views_are_not_reported_open_list_stays(self):
        findings = self.run_checks({"shop/views.py": ALLOW_ANY_VIEWS})
        lines = {line for _, path, line, code in findings if path == "shop/views.py" and code == "ALLOW_ANY"}
        self.assertEqual(lines, {self.line_of(ALLOW_ANY_VIEWS, "class BoardListView") + 1}, self.output)

    def test_sign_in_folder_is_not_reported(self):
        findings = self.run_checks({"shop/authentication/views.py": ALLOW_ANY_VIEWS})
        self.assertNotIn("ALLOW_ANY", self.codes(findings, "shop/authentication/views.py"), self.output)


SMALL_MODELS = """
from django.db import models


class Issue(models.Model):
    title = models.CharField(max_length=200)
"""
SMALL_SOURCE = """
from django.db import transaction

from shop.models import Issue
from shop.tasks import notify

AWS_SAMPLE = {"AWSAccessKeyId": "AKIAIOSFODNN7EXAMPLE"}


def duplicates(title):
    issues = Issue.objects.filter(title=title)
    return issues.count() > 1


def present(title):
    issues = Issue.objects.filter(title=title)
    return issues.count() > 0


def pick(index):
    issues = Issue.objects.all()
    return issues[index % len(issues)]


def total():
    issues = Issue.objects.all()
    return len(issues)


def create(title):
    with transaction.atomic():
        issue = Issue.objects.create(title=title)

        def dispatch():
            notify.delay(issue.pk)

        transaction.on_commit(dispatch)
        notify.delay(issue.pk)
"""


class SmallChecksTest(ReviewCase):
    def setUp(self):
        super().setUp()
        saved = os.environ.get("REVIEW_ALL_CODES")
        os.environ["REVIEW_ALL_CODES"] = "on"   # a part of the codes is off by default (noise budget): this class tests detection
        self.addCleanup(lambda: os.environ.pop("REVIEW_ALL_CODES") if saved is None
                        else os.environ.__setitem__("REVIEW_ALL_CODES", saved))

    def test_small_noise_forms_go_and_true_forms_stay(self):
        findings = self.run_checks({"shop/models.py": SMALL_MODELS, "shop/jobs.py": SMALL_SOURCE})
        found = {(line, code) for _, path, line, code in findings if path == "shop/jobs.py"}
        line = lambda fragment: self.line_of(SMALL_SOURCE, fragment)
        self.assertNotIn((line("AKIA"), "SECRET_LITERAL"), found, self.output)
        self.assertNotIn((line("count() > 1"), "COUNT_FOR_EXISTS"), found, self.output)
        self.assertIn((line("count() > 0"), "COUNT_FOR_EXISTS"), found, self.output)
        self.assertNotIn((line("% len(issues)"), "LEN_OF_QUERYSET"), found, self.output)
        self.assertIn((line("return len(issues)"), "LEN_OF_QUERYSET"), found, self.output)
        self.assertNotIn((line("    notify.delay(issue.pk)") - 0, "TASK_BEFORE_COMMIT"), found, self.output)
        self.assertIn((self.line_of(SMALL_SOURCE, "on_commit(dispatch)") + 1, "TASK_BEFORE_COMMIT"), found, self.output)

    def test_base_view_without_rows_is_not_a_list_endpoint(self):
        source = """
        from rest_framework import viewsets


        class BaseViewSet(viewsets.ModelViewSet):
            model = None
        """
        findings = self.run_checks({"shop/views.py": source})
        codes = self.codes(findings, "shop/views.py")
        self.assertFalse({"UNPAGINATED_LIST", "NO_QUERY_COUNT_TEST"} & codes, self.output)


class LoopVariableReusedTest(ReviewCase):
    """The same loop variable in two loops: the change of the first loop belongs to its queryset (bulk_update saves it),
    not to the queryset of the later loop (plane sub_issue.py)."""

    def test_bulk_update_of_the_first_loop_saves_its_change(self):
        source = """
        from shop.models import Issue


        def reparent(ids, parent):
            issues = Issue.objects.filter(id__in=ids)
            for issue in issues:
                issue.title = parent
            Issue.objects.bulk_update(issues, ["title"])
            again = Issue.objects.filter(id__in=ids)
            for issue in again:
                print(issue.pk)
        """
        findings = self.run_checks({"shop/models.py": SMALL_MODELS, "shop/jobs.py": source})
        self.assertNotIn("STATE_NOT_SAVED", self.codes(findings, "shop/jobs.py"), self.output)


LOOP_MODELS = """
from django.db import models


class User(models.Model):
    name = models.CharField(max_length=200)


class Note(models.Model):
    title = models.CharField(max_length=200)
    user = models.ForeignKey(User, on_delete=models.CASCADE)


class Template(models.Model):
    defaults = models.JSONField(default=list)
"""


class QueryInLoopNoiseTest(ReviewCase):
    """A variable named like a reverse relation (rule_set) is a dict, not a queryset."""

    # The project turns on the sub-rules off by default (noise budget); source-not-proven stays off
    ENABLED = ["QUERY_IN_LOOP/count-per-row", "QUERY_IN_LOOP/exists-per-row", "QUERY_IN_LOOP/filter-per-row",
               "QUERY_IN_LOOP/write-per-row", "N_PLUS_ONE/relation-not-prefetched", "QUERY_IN_PROPERTY/relation-property",
               "AGGREGATE_IN_PYTHON/sum-over-rows"]

    def run_checks(self, change, base=None):
        rules = {"raccode.toml": "enable = {}\n".format(json.dumps(self.ENABLED))}
        return super().run_checks(change, base=dict(base or {}, **rules))

    def test_variable_ending_in_set_is_not_a_query(self):
        source = dedent("""
            from shop.models import Order  # a module of the ORM: order.item_set is a related manager


            def names(rule_sets):
                result = []
                for rule_set in rule_sets:
                    result.append(rule_set.get("name"))
                return result


            def counts():
                for order in Order.objects.all():
                    print(order.item_set.count())
            """)
        models = """
            from django.db import models


            class Order(models.Model):
                number = models.IntegerField()


            class Item(models.Model):
                order = models.ForeignKey(Order, on_delete=models.CASCADE)
            """
        findings = self.run_checks({"rules.py": source}, base={"shop/models.py": dedent(models)})
        self.assertNotIn("QUERY_IN_LOOP", self.codes(findings, "rules.py", 7), self.output)
        self.assertTrue({"QUERY_IN_LOOP", "N_PLUS_ONE"} & self.codes(findings, "rules.py", 13), self.output)

    def run_loops(self, source):
        findings = self.run_checks({"shop/models.py": LOOP_MODELS, "shop/loops.py": source})
        return lambda fragment: self.codes(findings, "shop/loops.py", self.line_of(source, fragment))

    def test_bounded_loop_sources_are_not_reported(self):
        source = """
            from django.db import transaction

            from shop.models import Note, User


            class NoteSerializer:
                def create(self, validated_data):
                    rules = validated_data.pop("rules", None)
                    if rules is None:
                        rules = None
                    for rule in rules:
                        Note.objects.create(title=rule)  # payload create


            def check_notes(app_configs, **kwargs):
                for name in ("a", "b"):
                    print(Note.objects.filter(title=name).count())  # system check
                for user in User.objects.all():
                    print(Note.objects.filter(user=user).count())  # system check loop


            def cleanup(limit):
                for user in User.objects.all():
                    deleted, _ = Note.objects.filter(user=user).delete()  # budget
                    limit -= deleted
                    if limit <= 0:
                        return


            def homepage(panels):
                for item in panels:
                    print(item["model"].objects.count())  # registry model


            def allowed(queues, caps):
                for queue in queues:
                    queue_lock(queue)
                    print(Note.objects.filter(title=queue).count())  # locked


            class HostSerializer:
                def validate_hosts(self, value):
                    for name in value:
                        if not User.objects.filter(name=name).exists():  # validate payload
                            raise ValueError(name)
                    return value


            def everyone():
                for user in User.objects.all():
                    print(Note.objects.filter(user=user).count())  # real
                    if Note.objects.filter(user=user).exists():  # real exists
                        print(user)
            """
        codes = self.run_loops(source)
        for fragment in ("# payload create", "# system check", "# system check loop", "# budget",
                         "# registry model", "# locked", "# validate payload"):
            self.assertNotIn("QUERY_IN_LOOP", codes(fragment), fragment + self.output)
        self.assertIn("QUERY_IN_LOOP", codes("# real"), self.output)
        # one finding for the loop names both queries
        exists = next(number for number, line in enumerate(dedent(source).splitlines(), 1) if "# real exists" in line)
        self.assertIn("line {} Note.objects.filter.exists (QUERY_IN_LOOP/exists-per-row)".format(exists), self.output)

    def test_stored_list_and_paged_update(self):
        source = """
            from shop.models import Note, Template, User


            def copy_defaults(template_id):
                template = Template.objects.get(id=template_id)
                for item in template.defaults:
                    Note.objects.create(title=item["title"], user_id=item["user"])  # stored list


            def import_pages(fetch):
                while True:
                    page = fetch()
                    for row in page:
                        note = Note.objects.create(title=row["title"], user_id=1)
                        Note.objects.filter(id=note.id).update(title=row["number"])  # paged update
                    if not page:
                        break


            def rename():
                for user in User.objects.all():
                    Note.objects.filter(user=user).update(title="x")  # real update
            """
        codes = self.run_loops(source)
        self.assertNotIn("QUERY_IN_LOOP", codes("# stored list"), self.output)
        self.assertNotIn("QUERY_IN_LOOP", codes("# paged update"), self.output)
        self.assertIn("QUERY_IN_LOOP", codes("# real update"), self.output)

    def test_comment_bound_and_storage_cleanup(self):
        source = """
            from shop.models import Note, User


            def match(batches):
                # Bound the number of queries when nothing matches.
                for batch in batches:
                    found = Note.objects.filter(title__in=batch).first()  # bounded
                    print(found)


            def purge():
                for note in Note.objects.filter(title=""):
                    # Delete one at a time to clean up the storage.
                    note.delete()


            def purge_all():
                for note in Note.objects.filter(title=""):
                    note.delete()  # real delete
            """
        saved = os.environ.get("REVIEW_ALL_CODES")
        os.environ["REVIEW_ALL_CODES"] = "on"   # SAVE_IN_LOOP/delete-per-row is off by default (noise budget)
        self.addCleanup(lambda: os.environ.pop("REVIEW_ALL_CODES") if saved is None
                        else os.environ.__setitem__("REVIEW_ALL_CODES", saved))
        codes = self.run_loops(source)
        self.assertNotIn("QUERY_IN_LOOP", codes("# bounded"), self.output)
        self.assertNotIn("SAVE_IN_LOOP", codes("note.delete()"), self.output)   # first one: under the comment
        self.assertIn("SAVE_IN_LOOP", codes("# real delete"), self.output)



SOURCE_MODELS = """
from django.db import models


class KindName(models.Model):
    slug = models.CharField(max_length=32, primary_key=True)
    name = models.CharField(max_length=100)
    used = models.BooleanField(default=True)


class KindFeatures(models.Model):
    kind = models.OneToOneField(KindName, primary_key=True, on_delete=models.CASCADE)
    owner_label = models.ForeignKey(KindName, on_delete=models.CASCADE, related_name="labelled")


class Document(models.Model):
    name = models.CharField(max_length=100, primary_key=True)
    state = models.CharField(max_length=20)


class Alias(models.Model):
    name = models.ForeignKey(Document, on_delete=models.CASCADE)
    item = models.ForeignKey("Item", on_delete=models.CASCADE, related_name="aliases")
    label = models.CharField(max_length=100)


class Item(models.Model):
    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="items")
    title = models.CharField(max_length=100)
"""


class UnboundedSourceTest(ReviewCase):
    """A query per row is shown only with proof that the rows grow with a table."""

    # The project turns on the sub-rules off by default (noise budget); source-not-proven stays off
    ENABLED = ["QUERY_IN_LOOP/count-per-row", "QUERY_IN_LOOP/exists-per-row", "QUERY_IN_LOOP/filter-per-row",
               "QUERY_IN_LOOP/write-per-row", "N_PLUS_ONE/relation-not-prefetched", "QUERY_IN_PROPERTY/relation-property",
               "AGGREGATE_IN_PYTHON/sum-over-rows"]

    def run_checks(self, change, base=None):
        rules = {"raccode.toml": "enable = {}\n".format(json.dumps(self.ENABLED))}
        return super().run_checks(change, base=dict(base or {}, **rules))

    def run_source(self, source):
        findings = self.run_checks({"shop/models.py": SOURCE_MODELS, "shop/jobs.py": source})
        return lambda fragment: self.codes(findings, "shop/jobs.py", self.line_of(source, fragment))

    def test_lookup_table_window_and_python_set_are_no_proof(self):
        codes = self.run_source("""
            from shop.models import Document, Item, KindFeatures, KindName


            def seed():
                for kind in KindName.objects.filter(used=True):
                    Document.objects.create(name=kind.slug, state="new")  # lookup table


            def features():
                for features in KindFeatures.objects.all():
                    print(Item.objects.filter(title=features.kind_id).count())  # lookup by one-to-one key


            def remind(since, until):
                for item in Item.objects.filter(title__gt=since, title__lt=until):
                    print(Document.objects.filter(state=item.title).count())  # window


            def related(names):
                select_related = set()
                for item in Item.objects.all():
                    select_related.update(names)  # python set


            def everything():
                for item in Item.objects.filter(title="active"):
                    print(Document.objects.filter(state=item.title).count())  # real
            """)
        for fragment in ("# lookup table", "# lookup by one-to-one key", "# window", "# python set"):
            self.assertNotIn("QUERY_IN_LOOP", codes(fragment), fragment + self.output)
            self.assertNotIn("N_PLUS_ONE", codes(fragment), fragment + self.output)
        self.assertIn("QUERY_IN_LOOP", codes("# real"), self.output)

    def test_rows_of_one_parent_and_relation_of_growing_rows(self):
        codes = self.run_source("""
            from shop.models import Alias, Document, Item


            def one_document(document):
                for item in document.items.all():
                    print(Item.objects.filter(title=item.title).count())  # one parent


            def by_document(document):
                for item in Item.objects.filter(document=document):
                    print(item.document.state)  # one parent n+1


            def every_item():
                for item in Item.objects.filter(title="active"):
                    for alias in item.aliases.all():
                        print(Document.objects.filter(state=alias.label).count())  # nested real
            """)
        self.assertNotIn("QUERY_IN_LOOP", codes("# one parent"), self.output)
        self.assertNotIn("N_PLUS_ONE", codes("# one parent n+1"), self.output)
        self.assertIn("QUERY_IN_LOOP", codes("# nested real"), self.output)

class TemplateXssNoiseTest(ReviewCase):
    """|safe after a filter that cleans the HTML, on developer text, or in a text template is not XSS."""

    def test_cleaned_developer_and_text_templates(self):
        html = "{{ a|bleach|safe }}\n{{ form.f.help_text|safe }}\n{{ b|safe }}\n"
        findings = self.run_checks({"shop/templates/shop/page.html": html,
                                    "shop/templates/shop/sms_message.html": "{{ c|safe }}\n",
                                    "shop/templates/shop/mail.txt": "{% autoescape off %}{{ d }}{% endautoescape %}\n"})
        self.assertNotIn("XSS", self.codes(findings, "shop/templates/shop/page.html", 1), self.output)
        self.assertNotIn("XSS", self.codes(findings, "shop/templates/shop/page.html", 2), self.output)
        self.assertIn("XSS", self.codes(findings, "shop/templates/shop/page.html", 3), self.output)
        self.assertNotIn("XSS", self.codes(findings, "shop/templates/shop/sms_message.html"), self.output)
        self.assertNotIn("XSS", self.codes(findings, "shop/templates/shop/mail.txt"), self.output)



class VendoredAndGeneratedTest(ReviewCase):
    """Copied libraries and generated clients are not the project's code."""

    def test_libraries_and_generated_files_are_skipped(self):
        code = "export const a = '<b>' + x;\ndocument.body.innerHTML = a;\n"
        findings = self.run_checks({
            "docs/js/prettify-1.0.js": code,
            "docs/js/fontawesome.js": "/*!\n * Font Awesome Free 5.13.0\n */\n" + code,
            "web/src/3rdparty/mp4.js": code,
            "web/src/api/index.ts": "/**\n * Generated by orval\n * Do not edit manually.\n */\n" + code,
            "web/src/query.js": "// Generated from grammar/Query.g4 by ANTLR 4.13.2\n" + code,
            "web/src/begun.js": "// Generated from a template by the team\n" + code,
            "web/src/page.js": code,
        })
        self.assertIn("XSS", self.codes(findings, "web/src/begun.js"), self.output)
        for path in ("docs/js/prettify-1.0.js", "docs/js/fontawesome.js", "web/src/3rdparty/mp4.js", "web/src/api/index.ts", "web/src/query.js"):
            self.assertEqual(self.codes(findings, path), set(), path + "\n" + self.output)
        self.assertIn("XSS", self.codes(findings, "web/src/page.js"), self.output)

    def test_a_generator_names_itself_in_the_docstring_of_the_module(self):
        address = '"""\n    Shop API\n\n    Long text of the API.\n\n    Generated by{} (https://openapi-generator.tech)\n"""\n'
        for name, head, is_generated in (
                ("address", address.format(" OpenAPI Generator"), True),
                ("comment before it, colon", "# coding: utf-8\n\n" + address.format(": https://github.com/swagger-api/swagger-codegen.git"), True),
                ("raw string, no address", "r\'\'\'Shop API\n\nNOTE: This file is auto generated by the client writer.\nDo not edit the file manually.\n\'\'\'\n", True),
                ("both in one line", '"""Code generated by the client writer (https://writer.example.org). DO NOT EDIT."""\n', True),
                ("no generator named", '"""Shop in one file.\n\nGENERATED FILE -- DO NOT EDIT BY HAND.\nshop 0.7.1\n"""\n', True),
                ("text about files nobody edits", '"""Checks that generated files are clean: do not edit them."""\n', False),
                ("no generator named, no dash", '"""GENERATED FILE do not edit. Produced by the writer."""\n', True),
                ("a generator quotes the header", '"""Writes sdk/. Header of the output:\n\n    GENERATED FILE -- DO NOT EDIT BY HAND.\n"""\n', False),
                ("quoted without an indent", '"""Writes sdk/ with this header:\n\nGENERATED FILE -- DO NOT EDIT BY HAND.\n"""\n', False),
                ("quoted in a sentence", '"""The first line of every file is\nGENERATED FILE -- DO NOT EDIT BY HAND.\n"""\n', False),
                ("a check of the header", '"""GENERATED FILE -- DO NOT EDIT: the check of this header."""\n', False),
                ("the output is meant", '"""Generated code: do not edit it by hand, run this script."""\n', False),
                ("the middle of a sentence", '"""Writes the models. The output is\ngenerated. Do not edit it: change the templates here.\n"""\n', False),
                ("text about both in one line", '"""Adds the line "Code generated by the writer. DO NOT EDIT." to every file of sdk/."""\n', False),
                ("text about a tool", '"""Code generated by the writer is checked here.\n\nRun it after the writer; the files say that people do not edit them.\n"""\n', False),
                ("cut by the length of the head", address.format(" OpenAPI Generator").rpartition('"""')[0], True),
                ("text about generated files", '"""Checks the clients.\n\nThey are\ngenerated by the writer and lie in sdk/, see https://openapi-generator.tech\n"""\n', False),
                ("text about the ban", '"""Compares the files of sdk/.\n\nTheir header says: Do not edit, generated by OpenAPI Generator (https://openapi-generator.tech)\n"""\n', False),
                ("begun by a tool, written on by hand", '"""Dock of the plugin.\n\nGenerated by Plugin Builder: http://builder.example.org/\n"""\n', False),
                ("comments with CRLF and code", "# a line of the licence\r\n" * 60 + "import os\r\n", False),   # in an instant
                ("comments with CRLF and the docstring", "# a line of the licence\r\n" * 3 + address.format(" OpenAPI Generator").replace("\n", "\r\n"), True),
                ("class", 'class Shop:\n    """NOTE: This class is auto generated by the writer.\n    Do not edit the class manually.\n    """\n', False),
                ("string in the code", 'HEAD = 1\n"""\nGenerated by OpenAPI Generator (https://openapi-generator.tech)\n"""\n', False)):
            with self.subTest(name):
                self.assertEqual(is_generated, core.is_generated_file("shop/api.py", head.encode()))
        self.assertFalse(core.is_generated_file("shop/api.js", address.format(" X").encode()))

    def test_a_zero_byte_below_the_head_is_no_binary_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "shop.ts")
            with open(path, "wb") as script:
                script.write(b"let a = 1;\n" * 400 + b"\0")
            self.assertFalse(core.is_binary(core.read_file_head(path)))

    def test_the_header_of_a_generator_stands_below_the_license(self):
        license_text = "# a line of the license\n" * 40
        header = "#\n# Generated Mon Jun 27 10:13:44 2011 by writer.py version 2.5b.\n#\n"
        for name, path, head, is_generated in (
                ("below the license", "shop/api.py", license_text + header + "import os\n", True),
                ("after an import of __future__", "shop/api.py", license_text + "from __future__ import annotations\n" + header, True),
                ("below the code", "shop/api.py", license_text + "import os\n" + header, False),
                ("settings of the documentation", "docs/conf.py", license_text + header, False),
                ("below a block of comment", "web/api.js", "/*\n" + "a license\n" * 9 + "*/\n// Code generated by writer. DO NOT EDIT.\nlet a;\n", True),
                ("below the code of a script", "web/api.js", "/* a license */\n" + "let a;\n" * 9 + "// Code generated by writer. DO NOT EDIT.\n", False),
                ("source and tool", "shop/api.py", "# Generated from grammar/Shop.g4 by Writer 4.9\n", True),
                ("source and time", "web/api.js", "// Compiled from Source, 2021-05-14 15:01:26\nlet a;\n", True),
                ("source without a tool", "shop/api.py", "# Generated from the table of prices\n", False),
                ("a text about another file", "shop/api.py", license_text + "# The plans are checked against the table\n# generated by the build. Each other size comes later.\n", False),
                ("source and tool in a sentence", "shop/api.py", "# The labels, against the table\n# generated from shop/plans.py by scripts/table.py.\n", False),
                ("a part of the file", "shop/run.sh", license_text + "### START OF CODE GENERATED BY Writer v2.9.0 one line above ###\n", False),
                ("kept by hand since", "shop/api.py", license_text + "# Generated by scripts/slices.py and kept as it was, changes are welcome.\n", False),
                ("nobody edits it, no generator", "shop/run.sh", license_text + "# DO NOT EDIT THIS FILE\n# the settings are in shop/config\n", False),
                ("nobody edits it, a generator below", "web/api.ts", license_text.replace("#", "//") + "// Do not edit the class manually.\n// It is generated from the schema.\n", True),
                ("a component begun by a tool", "web/model.tsx", "/*\nAuto-generated by: https://tool.example.org\nCommand: tool model.glb\n*/\nlet a;\n", False),
                ("a block that forbids to edit", "web/page.css", "/*!\nShop\n\nThis file is generated by `build`, do not edit it by hand.\n*/\na {}\n", True),
                ("not generated", "shop/api.py", license_text + "# This file is not auto-generated by the build, edit it freely.\n", False),
                ("not generated any more", "shop/api.py", license_text + "# This file is no longer auto-generated by the build.\n", False),
                ("it changes generated code", "shop/api.py", license_text + "# This module updates auto-generated code in place.\n", False),
                ("about generated files", "shop/api.py", license_text + "# Generated files are not reviewed: do not edit them by hand.\n", False),
                ("the config is generated", "shop/api.py", license_text + "# This script writes the generated config.\n# Do not edit the config by hand, run this script.\n", False),
                ("the part between the marks", "shop/api.py", license_text + "# The code between BEGIN and END is auto-generated by build.\n", False),
                ("the table between the marks", "shop/api.py", license_text + "# Do not edit the table between the markers, it is generated.\n", False),
                ("begun by a tool, changed since", "shop/api.py", license_text + "# Generated by starter, change it as you like.\n", False),
                ("taken over on a day", "shop/api.py", license_text + "# Imported from shop/x.py, 2021-05-14 15:01:26, and changed here.\n", False),
                ("made by hand", "shop/api.py", license_text + "# Generated from the table of prices by hand.\n", False),
                ("a component begun by a tool, with stars", "web/model.tsx", "/*\n * Auto-generated by: https://tool.example.org\n * Command: tool model.glb\n */\nlet a;\n".replace("/*\n", "/*\n" + " * license\n" * 9), False),
                ("code behind the comment", "web/api.js", "/* a license */ let a = 1;\n" + "// note\n" * 6 + "// Code generated by writer. DO NOT EDIT.\n", False),
                ("code behind the end of the block", "web/api.js", "/*\n" + " * a license\n" * 6 + "*/ let a = 1;\n// Code generated by writer. DO NOT EDIT.\n", False),
                ("markup behind the comment", "web/page.html", "<!-- a --> <p>x</p>\n" + "<!-- note -->\n" * 8 + "<!-- Code generated by writer. DO NOT EDIT. -->\n", False),
                ("generated once", "shop/api.py", license_text + "# This file was generated by scaffold once; edit it freely.\n", False),
                ("everybody may edit it", "shop/api.py", license_text + "# This file was generated by scaffold. Feel free to edit it.\n", False),
                ("edit it as needed", "shop/api.py", license_text + "# Generated by scaffold. Edit as needed.\n", False),
                ("names of files", "shop/api.py", license_text + "# Auto-generated file names start with an underscore.\n", False),
                ("code that is checked", "shop/api.py", license_text + "# Code generated by the writer is checked here.\n", False),
                ("a part of the tables", "shop/api.py", license_text + "# Generated by the build are only the tables below.\n", False),
                ("a version and a day", "shop/api.py", license_text + "# Generated by Writer 4.2 on 2023-01-02 10:11\n", True),
                ("two comments in one line", "web/api.js", "/* lint-disable */ // no-format\n" + "// note\n" * 6 + "// Code generated by writer. DO NOT EDIT.\n", True),
                ("the next line lets one edit it", "shop/api.py", license_text + "# Generated by scaffold 1.2\n# Edit as needed.\n", False),
                ("the next line says it was edited", "shop/api.py", license_text + "# This file was generated by scaffold\n# and is now edited by hand.\n", False),
                ("a migration in another folder", "alembic/versions/0002_prices.py", license_text + "# Generated by Writer 4.2 on 2023-01-02 10:11\nrevision: str = 'b2'\ndown_revision = 'a1'\n\n\ndef upgrade():\n    pass\n", False),
                ("only one of the two names", "shop/api.py", license_text + "# Generated by Writer 4.2 on 2023-01-02 10:11\nrevision = 'b2'\n", True),
                ("a migration under a license", "shop/migrations/0002_prices.py", license_text + "# Generated by Django 4.2.16 on 2024-11-22 12:36\n\ndef fill(apps, editor):\n    pass\n", False),
                ("a sentence with a day", "shop/api.py", "# Copied from the shop on 2021-05-14\n", False)):
            with self.subTest(name):
                self.assertEqual(is_generated, core.is_generated_file(path, head.encode()))

    def test_files_git_leaves_out_and_binary_files_are_skipped(self):
        names = ("own.py", "ignored.py", "excluded.py", "stored.py", "binary.py", "utf16.ps1")
        self.addCleanup(os.chdir, os.getcwd())
        with tempfile.TemporaryDirectory() as folder:
            os.chdir(folder)
            for command in (["init", "-q"], ["add", "-f", "."]):
                subprocess.run(["git", *command], check=True, capture_output=True)
                for name in names:
                    Path(name).write_text("size = 1\n", encoding="utf-8")
                Path("binary.py").write_bytes(b"#\0\n")
                Path("utf16.ps1").write_bytes("$size = 1".encode("utf-16"))
                Path(".gitignore").write_text("ignored.py\n", encoding="utf-8")
                Path(".gitattributes").write_text("stored.py filter=lfs\n", encoding="utf-8")
                Path(".git/info").mkdir(exist_ok=True)
                Path(".git/info/exclude").write_text("excluded.py\n", encoding="utf-8")
            with core.remembered_git_answers():
                reasons = {name: core.skipped_path_reason(name) for name in names}
            os.chdir("/")   # Windows deletes no folder a process stands in
        ignored = "ignored by git (.gitignore, .git/info/exclude)"
        self.assertEqual(reasons, {"own.py": "", "ignored.py": ignored, "excluded.py": ignored, "stored.py": "a Git LFS file",
                                   "binary.py": "a binary file", "utf16.ps1": ""})


class AllFieldsNoiseTest(ReviewCase):
    """fields = "__all__" means every model field only for a ModelSerializer."""
    def setUp(self):
        super().setUp()
        saved = os.environ.get("REVIEW_ALL_CODES")
        os.environ["REVIEW_ALL_CODES"] = "on"   # the code is off by default (noise budget): this class tests detection
        self.addCleanup(lambda: os.environ.pop("REVIEW_ALL_CODES") if saved is None
                        else os.environ.__setitem__("REVIEW_ALL_CODES", saved))


    def test_plain_serializer_meta_is_not_reported(self):
        source = dedent("""
            from rest_framework import serializers


            class StatusSerializer(serializers.Serializer):
                class Meta:
                    fields = "__all__"


            class NoteSerializer(serializers.ModelSerializer):
                class Meta:
                    model = Note
                    fields = "__all__"
            """)
        # a ModelSerializer is reported when it names its model and some code hands it client data
        view = dedent("""
            from shop.serializers import NoteSerializer


            def create_note(request):
                serializer = NoteSerializer(data=request.data)
                serializer.is_valid(raise_exception=True)
                return serializer.save()
            """)
        findings = self.run_checks({"shop/serializers.py": source}, base={"shop/views.py": view})
        self.assertNotIn("ALL_FIELDS", self.codes(findings, "shop/serializers.py", 6), self.output)
        self.assertIn("ALL_FIELDS", self.codes(findings, "shop/serializers.py", 12), self.output)


class DenialTestSameNameModelTest(ReviewCase):
    """NO_DENIAL_TEST runs after the per-file checks: a model name defined in two apps still resolves by the imports."""

    MODELS = """
    from django.conf import settings
    from django.db import models


    class Raffle(models.Model):
        name = models.CharField(max_length=50)


    class Ticket(models.Model):
        owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    """

    VIEW = """
    from rest_framework.viewsets import ModelViewSet

    from shop.models import {model}


    class {model}ViewSet(ModelViewSet):
        queryset = {model}.objects.all()
    """

    MINE = """
    from shop.models import Ticket


    def mine(request):
        return [ticket.pk for ticket in Ticket.objects.filter(owner=request.user)]


    def one(request, pk):
        return Ticket.objects.get(pk=pk, owner=request.user).pk
    """

    ROUTES = """
    from rest_framework.routers import DefaultRouter

    from shop.views import {model}ViewSet

    router = DefaultRouter()
    router.register("rows", {model}ViewSet)
    urlpatterns = router.urls
    """

    def denial_reported(self, model):
        """NO_DENIAL_TEST alone, or its part of ENDPOINT_TESTS («without a test that another user is denied»)."""
        findings = self.run_checks({"shop/views.py": self.VIEW.replace("{model}", model)},
                                   base={"shop/models.py": self.MODELS, "blog/models.py": self.MODELS, "shop/mine.py": self.MINE,
                                         # a view set without a route is called by nobody
                                         "shop/urls.py": self.ROUTES.replace("{model}", model),
                                         # without any test file the endpoint test list is not printed
                                         "shop/tests/test_health.py": "def test_health():\n    assert True\n"})
        return "NO_DENIAL_TEST" in self.codes(findings, "shop/views.py") or "another user is denied" in self.output

    def test_model_of_nobody_in_two_apps_is_not_reported(self):
        self.assertFalse(self.denial_reported("Raffle"), self.output)

    def test_owned_model_in_two_apps_is_reported(self):
        self.assertTrue(self.denial_reported("Ticket"), self.output)



R4_MODELS = """
from django.conf import settings
from django.db import models


class Locale(models.Model):
    name = models.CharField(max_length=10)


class Team(models.Model):
    locale = models.ForeignKey(Locale, on_delete=models.CASCADE)
    name = models.CharField(max_length=10)


class Redirect(models.Model):
    locale = models.CharField(max_length=10, blank=True, db_index=True)
    target = models.CharField(max_length=255)


class Path(models.Model):
    team = models.ForeignKey(Team, on_delete=models.CASCADE)
    name = models.CharField(max_length=10)


class Note(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    text = models.TextField()
"""


class DrfNoiseRound4Test(ReviewCase):
    """Noise round 4 (area drf): facts that make N_PLUS_ONE, DRF_N_PLUS_ONE, WRITABLE_OWNER, OBJECT_NOT_FILTERED,
    ALLOW_ANY, VALIDATOR_CHECKS_NOTHING and DEBUG_ON wrong, next to the shapes that stay."""

    def setUp(self):
        saved = os.environ.get("REVIEW_ALL_CODES")
        os.environ["REVIEW_ALL_CODES"] = "on"
        self.addCleanup(lambda: os.environ.pop("REVIEW_ALL_CODES") if saved is None
                        else os.environ.__setitem__("REVIEW_ALL_CODES", saved))

    def loop_codes(self, body):
        text = "from shop.models import Path, Redirect, Team\n\n\n" + dedent(body)
        findings = self.run_checks({"shop/models.py": R4_MODELS, "shop/services.py": text})
        return self.codes(findings, "shop/services.py")

    def test_indexed_char_field_of_the_loop_model_is_not_a_relation(self):
        self.assertNotIn("N_PLUS_ONE", self.loop_codes("""
            def lowered(locales):
                return [rule for rule in Redirect.objects.exclude(locale="") if rule.locale.lower() in locales]
            """), self.output)

    def test_foreign_key_of_the_loop_model_stays(self):
        self.assertIn("N_PLUS_ONE", self.loop_codes("""
            def names():
                return [team.locale.name for team in Team.objects.all()]
            """), self.output)

    def test_loop_that_writes_each_row_is_not_reported(self):
        self.assertNotIn("N_PLUS_ONE", self.loop_codes("""
            def refresh(pk):
                for path in Path.objects.filter(team__name=pk):
                    team, created = Team.objects.get_or_create(name=path.name)
                    print(path.team.name)
            """), self.output)

    def test_copy_loop_that_saves_each_row_stays(self):
        self.assertIn("N_PLUS_ONE", self.loop_codes("""
            def copy_paths(pk):
                for path in Path.objects.filter(team__name__startswith=pk):
                    path.pk = None
                    path.save()
                    print(path.team.name)
            """), self.output)

    def test_loop_over_ids_of_the_request_is_not_reported(self):
        self.assertNotIn("N_PLUS_ONE", self.loop_codes("""
            def accept(request):
                ids = request.data.get("paths", [])
                for path in Path.objects.filter(pk__in=ids):
                    print(path.team.name)
            """), self.output)

    def test_loop_that_only_reads_stays(self):
        self.assertIn("N_PLUS_ONE", self.loop_codes("""
            def refresh(pk):
                for path in Path.objects.filter(team__name__startswith=pk):
                    print(path.team.name)
            """), self.output)

    OWNER_SERIALIZER = """
    from rest_framework import serializers

    from shop.models import Note


    class NoteSerializer(serializers.ModelSerializer):
        class Meta:
            model = Note
            fields = ["id", "user", "text"]
    """

    def owner_codes(self, view_bases):
        view = dedent("""
        from rest_framework import mixins

        from shop.serializers import NoteSerializer


        class NoteViewSet({}):
            serializer_class = NoteSerializer
        """).format(view_bases)
        findings = self.run_checks({"shop/models.py": R4_MODELS, "shop/serializers.py": self.OWNER_SERIALIZER,
                                    "shop/views.py": view})
        return self.codes(findings, "shop/serializers.py")

    def test_serializer_of_read_and_delete_views_only_takes_no_owner(self):
        self.assertNotIn("WRITABLE_OWNER", self.owner_codes(
            "mixins.DestroyModelMixin, ObjectBulkDestroyViewMixin, ReadOnlyModelViewSet"), self.output)

    def test_serializer_of_a_writing_view_stays(self):
        self.assertIn("WRITABLE_OWNER", self.owner_codes("mixins.CreateModelMixin, ReadOnlyModelViewSet"), self.output)

    def test_model_permission_of_the_looked_up_model_is_not_reported(self):
        view = """
        from django.contrib.auth.decorators import permission_required
        from django.shortcuts import get_object_or_404

        from shop.models import Note


        @permission_required("shop.change_note")
        def update_note(request, note_id):
            note = get_object_or_404(Note, pk=note_id)
            return note.text
        """
        findings = self.run_checks({"shop/models.py": R4_MODELS, "shop/views.py": view})
        self.assertNotIn("OBJECT_NOT_FILTERED", self.codes(findings, "shop/views.py"), self.output)
        findings = self.run_checks({"shop/models.py": R4_MODELS,
                                    "shop/views.py": view.replace("shop.change_note", "shop.change_team")})
        self.assertIn("OBJECT_NOT_FILTERED", self.codes(findings, "shop/views.py"), self.output)
        for custom in ("shop.view_own_note", "shop.access_note"):   # a custom permission may cover only own rows
            findings = self.run_checks({"shop/models.py": R4_MODELS,
                                        "shop/views.py": view.replace("shop.change_note", custom)})
            self.assertIn("OBJECT_NOT_FILTERED", self.codes(findings, "shop/views.py"), self.output)

    VALIDATOR = """
    from rest_framework import serializers


    class RenameTagValidator(serializers.Serializer):
        from_tag = serializers.CharField()
        to_tag = serializers.CharField(required=False)

        def validate_to_tag(self, attrs, source):
            if attrs.get(source) == attrs.get("from_tag"):
                raise serializers.ValidationError("same tag")
            return attrs

        def validate(self, data):
            if "to_tag" not in data:
                data["to_tag"] = data.get("from_tag")
            return data
    """

    def test_validate_that_fills_a_pair_a_field_hook_checks_is_not_reported(self):
        findings = self.run_checks({"shop/validators.py": self.VALIDATOR})
        self.assertNotIn("VALIDATOR_CHECKS_NOTHING", self.codes(findings, "shop/validators.py"), self.output)

    def test_validate_of_a_pair_nobody_checks_stays(self):
        text = self.VALIDATOR.replace('attrs.get("from_tag")', '"x"')
        findings = self.run_checks({"shop/validators.py": text})
        self.assertIn("VALIDATOR_CHECKS_NOTHING", self.codes(findings, "shop/validators.py"), self.output)

    def test_base_settings_every_sibling_overrides_is_not_reported(self):
        files = {"site/settings/base.py": "DEBUG = True\n", "site/settings/test.py": "from .base import *\nDEBUG = False\n",
                 "site/settings/docker.py": "import os\nfrom .base import *\nDEBUG = bool(os.environ.get('D'))\n"}
        findings = self.run_checks(files)
        self.assertNotIn("DEBUG_ON", self.codes(findings, "site/settings/base.py"), self.output)
        files["site/settings/docker.py"] = "from .base import *\n"
        findings = self.run_checks(files)
        self.assertIn("DEBUG_ON", self.codes(findings, "site/settings/base.py"), self.output)

    def test_probe_viewset_without_authentication_is_not_reported(self):
        view = """
        from rest_framework.permissions import AllowAny
        from rest_framework.response import Response
        from rest_framework.viewsets import ViewSet

        from shop.models import Note


        class StatusViewSet(ViewSet):
            authentication_classes = []
            permission_classes = [AllowAny]

            def list(self, request):
                return Response(list(Note.objects.values_list("text", flat=True)))
        """
        findings = self.run_checks({"shop/views.py": view})
        self.assertNotIn("ALLOW_ANY", self.codes(findings, "shop/views.py"), self.output)
        findings = self.run_checks({"shop/views.py": view.replace("    authentication_classes = []\n        ", "")})
        self.assertIn("ALLOW_ANY", self.codes(findings, "shop/views.py"), self.output)


R6_MODELS = """
from datetime import date

from django.db import models


class Owner(models.Model):
    email = models.CharField(max_length=200)


class Box(models.Model):
    name = models.CharField(max_length=20)


class Item(models.Model):
    box = models.ForeignKey(Box, on_delete=models.CASCADE)
    owner = models.ForeignKey(Owner, on_delete=models.CASCADE)
    name = models.CharField(max_length=20)
    created = models.DateField()

    @property
    def age(self):
        return (date.today() - self.created).days


class Place(models.Model):
    name = models.CharField(max_length=20)


class PlaceItem(models.Model):
    place = models.ForeignKey(Place, on_delete=models.CASCADE, related_name="items")
    item = models.ForeignKey(Item, on_delete=models.CASCADE)


class Group(models.Model):
    items = models.ManyToManyField(Item)

    @property
    def size(self):
        return self.items.count()

    @property
    def age(self):
        return max(item.age for item in self.items.all())
"""


class RelNoiseRound6Test(ReviewCase):
    """Noise round 6 (area rel): facts that make N_PLUS_ONE, AGGREGATE_IN_PYTHON, QUERY_IN_PROPERTY,
    DUPLICATE_CONSTANT, USE_EXISTING_CONSTANT and MIGRATION_INCOMPATIBLE wrong, next to the shapes that stay."""

    def setUp(self):
        saved = os.environ.get("REVIEW_ALL_CODES")
        os.environ["REVIEW_ALL_CODES"] = "on"
        self.addCleanup(lambda: os.environ.pop("REVIEW_ALL_CODES") if saved is None
                        else os.environ.__setitem__("REVIEW_ALL_CODES", saved))

    def service_codes(self, body, models=R6_MODELS):
        text = "from django.db.models import Prefetch\n\nfrom shop.models import Box, Group, Item\n\n\n" + dedent(body)
        findings = self.run_checks({"shop/services.py": text}, base={"shop/models.py": models})
        return self.codes(findings, "shop/services.py")

    def test_relation_of_a_prefetch_with_computed_names_is_loaded(self):
        self.assertNotIn("N_PLUS_ONE", self.service_codes("""
            def emails(names):
                boxes = Box.objects.prefetch_related(Prefetch("item_set", queryset=Item.objects.select_related(*names)))
                for box in boxes:
                    for item in box.item_set.all():
                        print(item.owner.email)
            """), self.output)

    def test_relation_the_prefetch_does_not_name_stays(self):
        self.assertIn("N_PLUS_ONE", self.service_codes("""
            def emails():
                boxes = Box.objects.prefetch_related(Prefetch("item_set", queryset=Item.objects.select_related("box")))
                for box in boxes:
                    for item in box.item_set.all():
                        print(item.owner.email)
            """), self.output)

    def test_condition_on_what_a_python_call_returns_is_not_an_aggregate(self):
        self.assertNotIn("AGGREGATE_IN_PYTHON", self.service_codes("""
            def any_marked(table, name):
                return any(table.category_of(item) is not None for item in Item.objects.filter(name=name))
            """), self.output)

    def test_condition_on_a_column_stays_an_aggregate(self):
        self.assertIn("AGGREGATE_IN_PYTHON", self.service_codes("""
            def any_named(name):
                return any(item.name == "x" for item in Item.objects.filter(name__startswith=name))
            """), self.output)

    def test_property_of_the_rows_of_an_own_many_to_many_field_is_theirs(self):
        findings = self.run_checks({"shop/models.py": R6_MODELS})
        self.assertNotIn("QUERY_IN_PROPERTY", self.codes(findings, "shop/models.py"), self.output)

    def test_property_that_queries_for_each_row_stays(self):
        models = R6_MODELS.replace("return (date.today() - self.created).days", "return self.placeitem_set.count()")
        findings = self.run_checks({"shop/models.py": models})
        self.assertIn("QUERY_IN_PROPERTY", self.codes(findings, "shop/models.py"), self.output)

    LOCK = """
    LOCK_NAMESPACE = "{}"
    LOCK_WAIT_SECONDS = 120


    def wait():
        return LOCK_NAMESPACE, LOCK_WAIT_SECONDS
    """

    def test_knob_of_another_component_with_its_own_settings_is_not_a_duplicate(self):
        findings = self.run_checks({"shop/locks/order_lock.py": self.LOCK.format("order_run")},
                                   base={"shop/locks/item_lock.py": self.LOCK.format("item_run")})
        self.assertNotIn("DUPLICATE_CONSTANT", self.codes(findings, "shop/locks/order_lock.py"), self.output)

    def test_same_constant_without_own_settings_stays_a_duplicate(self):
        findings = self.run_checks({"shop/locks/order_lock.py": self.LOCK.format("shared_run")},
                                   base={"shop/locks/item_lock.py": self.LOCK.format("shared_run")})
        self.assertIn("DUPLICATE_CONSTANT", self.codes(findings, "shop/locks/order_lock.py"), self.output)

    def test_one_name_in_two_modules_is_told_where_to_stay(self):
        """An import against the direction the modules have already would be a circular one."""
        kept = 'DELETED_PROPERTY = "deletedDateTime"\n\n\ndef deleted(row):\n    return row[DELETED_PROPERTY]\n'
        self.run_checks({"shop/delta.py": kept, "shop/items.py": "from shop.delta import parse\n\n" + kept})
        self.assertIn("keep the constant of shop/delta.py:1 and import it here", self.output)
        self.assertEqual(self.output.count("DUPLICATE_CONSTANT/same-name"), 1, self.output)
        self.run_checks({"shop/delta.py": "import shop.items\n\n" + kept, "shop/items.py": "import shop.delta\n\n" + kept})
        self.assertIn("move it to a module all of them can import", self.output)

    PACKAGE = {"shop/payments/__init__.py": 'BACKEND_PACKAGE = "shop.payments"\n'}

    def test_app_name_of_its_own_package_is_not_an_existing_constant(self):
        apps = """
        from django.apps import AppConfig


        class PaymentsConfig(AppConfig):
            name = "shop.payments"
        """
        findings = self.run_checks({"shop/payments/apps.py": apps}, base=self.PACKAGE)
        self.assertNotIn("USE_EXISTING_CONSTANT", self.codes(findings, "shop/payments/apps.py"), self.output)

    def test_package_path_written_in_another_package_stays(self):
        loader = """
        import importlib

        import shop.payments


        def load():
            return importlib.import_module("shop.payments")


        def is_loaded(names):
            return shop.payments.BACKEND_PACKAGE in names


        def name_of():
            return shop.payments.BACKEND_PACKAGE
        """
        findings = self.run_checks({"shop/orders/loader.py": loader}, base=self.PACKAGE)
        self.assertIn("USE_EXISTING_CONSTANT", self.codes(findings, "shop/orders/loader.py"), self.output)

    OLD_MODELS = """
    from django.db import models


    class Box(models.Model):
        name = models.CharField(max_length=20)


    class Crate(models.Model):
        name = models.CharField(max_length=20)
    """
    DROP = """
    from django.db import migrations


    class Migration(migrations.Migration):
        dependencies = [("shop", "0001_initial")]

        operations = [
            migrations.DeleteModel(name="Crate"),
        ]
    """

    def drop_codes(self, base_files):
        base = {"shop/models.py": self.OLD_MODELS, "shop/migrations/0001_initial.py": "", **base_files}
        findings = self.run_checks({"shop/migrations/0002_delete_crate.py": self.DROP,
                                    "shop/models.py": self.OLD_MODELS.split("\n\n\nclass Crate")[0] + "\n"},
                                   base=base)
        return self.codes(findings, "shop/migrations/0002_delete_crate.py")

    def test_drop_of_a_model_the_old_code_never_used_is_not_reported(self):
        self.assertNotIn("MIGRATION_INCOMPATIBLE", self.drop_codes({}), self.output)

    def test_drop_of_a_model_the_old_code_still_queries_stays(self):
        views = "from shop.models import Crate\n\n\ndef names():\n    return list(Crate.objects.all())\n"
        self.assertIn("MIGRATION_INCOMPATIBLE", self.drop_codes({"shop/views.py": views}), self.output)


if __name__ == "__main__":
    unittest.main()
