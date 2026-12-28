"""Unit tests of ci/launch/review_checks.py: N+1 through a serializer outside a view
(check_nested_serializer_queries with a simple query of a model, managers of models in the index, source with a dot).

The index is built from sources in memory: load_index_entries is replaced, there are no files and no git. Whole forms of
defects are checked by the bank ci/review_bank (kinds 01 and 03); here are the branches and edge inputs of the helpers."""
import ast
import os
import re
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from load_modules import load

review_checks = load("ci/launch/review_checks.py")

MODELS = """
from django.db import models


class GoalLoadingManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().select_related('goal')


class PlainGetQuerysetManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(is_archived=False)


class RecentManager(GoalLoadingManager):
    pass


class Loader(models.Manager):
    def get_queryset(self):
        return super().get_queryset().select_related('goal')


class Child(GoalLoadingManager):
    pass


class DailyGoal(models.Model):
    title = models.CharField(max_length=120)
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def info(self):
        return {}

    @property
    def last_checkin(self):
        return self.checkins.order_by('-id').first()

    @property
    def caption(self):
        return {'text': self.title.upper()}


class Owner(models.Model):
    name = models.CharField(max_length=50)


class Profile(models.Model):
    owner = models.OneToOneField(Owner, on_delete=models.CASCADE)


class Badge(models.Model):
    owner = models.ForeignKey(Owner, on_delete=models.CASCADE)
    level = models.IntegerField(default=0)

    @property
    def owner_name(self):
        return self.owner.name

    @property
    def profile(self):
        return None

    @property
    def rank(self):
        return self.compute_rank()


class RowBase(models.Model):
    objects = GoalLoadingManager()

    class Meta:
        abstract = True


class GoalCheckIn(RowBase):
    goal = models.ForeignKey(DailyGoal, on_delete=models.CASCADE, related_name='checkins')
    note = models.TextField(blank=True)


class Reminder(models.Model):
    goal = models.ForeignKey(DailyGoal, on_delete=models.CASCADE)
    objects = models.Manager()
    with_goal = GoalLoadingManager()
    text = models.CharField(max_length=50)


class Note(models.Model):
    goal = models.ForeignKey(DailyGoal, on_delete=models.CASCADE)
    objects = Loader()


class Memo(models.Model):
    goal = models.ForeignKey(DailyGoal, on_delete=models.CASCADE)
    objects = Child()
"""

SERIALIZERS = """
from rest_framework import serializers


class GoalCountSerializer(serializers.ModelSerializer):
    checkins_count = serializers.IntegerField(source='checkins.count')


class GoalYearSerializer(serializers.ModelSerializer):
    year = serializers.IntegerField(source='created_at.year')


class GoalSettingsSerializer(serializers.ModelSerializer):
    color = serializers.CharField(source='goalsettings.color')


class ReminderSerializer(serializers.ModelSerializer):
    goal_title = serializers.CharField(source='goal.title')


class GoalInfoSerializer(serializers.ModelSerializer):
    color = serializers.CharField(source='info.color')


class GoalLastCheckinSerializer(serializers.ModelSerializer):
    note = serializers.CharField(source='last_checkin.note')
"""


def dedent(text):
    return textwrap.dedent(text).lstrip("\n")


def build_index(sources):
    """A RepositoryIndex from {path: source} without reading files."""
    entries = {path: review_checks.index_python_source(dedent(text), path) for path, text in sources.items()}
    with mock.patch.object(review_checks, "load_index_entries", return_value=entries):
        return review_checks.RepositoryIndex(list(entries))


def function_of(text):
    return ast.parse(dedent(text)).body[0]


def expression(text):
    return ast.parse(text, mode="eval").body


def findings_of(service_text, index):
    tree = ast.parse(dedent(service_text))
    findings = review_checks.FindingList()
    lines = set(range(1, len(dedent(service_text).splitlines()) + 1))
    review_checks.check_nested_serializer_queries("app/services.py", tree, lines, index, findings)
    return [item for item in findings.findings if item[3] == "DRF_N_PLUS_ONE"]


class ManagerSummaryTest(unittest.TestCase):
    def summary(self, text):
        class_node = ast.parse(dedent(text)).body[0]
        return review_checks.manager_summary(class_node, review_checks.class_base_names(class_node))

    def test_not_a_manager(self):
        self.assertIsNone(self.summary("class GoalView(View):\n    def get_queryset(self):\n        return 1\n"))

    def test_loads_without_and_inherited(self):
        loading = self.summary("""
            class GoalManager(models.Manager):
                def get_queryset(self):
                    return super().get_queryset().prefetch_related('checkins')
            """)
        self.assertEqual(loading[0], "GoalManager")
        self.assertIs(loading[2], True)
        self.assertIs(self.summary("""
            class GoalManager(models.Manager):
                def get_queryset(self):
                    return super().get_queryset().filter(a=1)
            """)[2], False)
        self.assertIsNone(self.summary("class Recent(GoalManager):\n    pass\n")[2])


class ModelManagerClassesTest(unittest.TestCase):
    def managers(self, body):
        return review_checks.model_manager_classes(ast.parse(dedent(body)).body[0])

    def test_plain_from_queryset_and_fields(self):
        self.assertEqual(self.managers("""
            class Goal(models.Model):
                objects = GoalManager()
                active = GoalManager.from_queryset(GoalQuerySet)()
                plain = models.Manager()
                title = models.CharField(max_length=10)
                owner = models.ForeignKey(User, on_delete=models.CASCADE)
                published = GoalQuerySet.as_manager()
                loader = Loader()
                parent = ParentalKey('Page', on_delete=models.CASCADE)
            """), [["objects", "GoalManager"], ["active", "GoalManager"], ["plain", "Manager"], ["loader", "Loader"]])


class ManagersOfIndexTest(unittest.TestCase):
    def setUp(self):
        self.index = build_index({"app/models.py": MODELS})

    def test_manager_class_loads_through_bases(self):
        loads = review_checks.manager_class_loads
        self.assertTrue(loads("GoalLoadingManager", self.index))
        self.assertTrue(loads("RecentManager", self.index))
        self.assertFalse(loads("PlainGetQuerysetManager", self.index))
        self.assertFalse(loads("Manager", self.index))   # django's own: not in the repository

    def test_model_managers_from_abstract_parent(self):
        self.assertEqual(review_checks.model_managers("GoalCheckIn", self.index), {"objects": "GoalLoadingManager"})
        self.assertEqual(review_checks.model_managers("DailyGoal", self.index), {})

    def test_manager_loads_relations_by_attribute(self):
        loads = review_checks.manager_loads_relations
        self.assertTrue(loads("GoalCheckIn", "objects", self.index))
        self.assertFalse(loads("GoalCheckIn", "_base_manager", self.index))
        self.assertFalse(loads("Reminder", "objects", self.index))
        self.assertTrue(loads("Reminder", "with_goal", self.index))
        self.assertTrue(loads("Reminder", "", self.index))   # manager unknown: any manager of the model counts
        self.assertFalse(loads("DailyGoal", "objects", self.index))
        self.assertTrue(loads("Note", "objects", self.index))   # the class name does not end with Manager
        self.assertTrue(loads("Memo", "objects", self.index))   # nor does a subclass of a loading manager


class ProcessSlotsTest(unittest.TestCase):
    def test_no_more_than_four_programs_at_once(self):
        import concurrent.futures
        import threading
        import time
        lock, running, peak = threading.Lock(), [0], [0]

        def fake_run(*args, **kwargs):
            with lock:
                running[0] += 1
                peak[0] = max(peak[0], running[0])
            time.sleep(0.02)
            with lock:
                running[0] -= 1
            return mock.Mock(returncode=0, stdout=b"", stderr=b"")

        with mock.patch.object(review_checks.subprocess, "run", side_effect=fake_run), \
                concurrent.futures.ThreadPoolExecutor(8) as pool:
            list(pool.map(lambda _: review_checks.run_process(["git", "grep", "x"]), range(16)))
        self.assertEqual(peak[0], 4)


class FileKindTest(unittest.TestCase):
    """Names that may be tests or product code: the content of the file and the folder decide."""

    FILES = {
        "admin_tests/helpers.py": ("def login(client):\n    pass\n", True),
        "api_tests/base/views.py": ("def view_of(user):\n    pass\n", True),   # below the folder, not an app itself
        "lab_tests/models.py": ("from django.db import models\n", False),   # an app about tests in a laboratory
        "lab_tests/services.py": ("def order_test(patient):\n    pass\n", False),
        "lab_tests/checks.py": ("from django.test import TestCase\n", True),
        "ab_tests/migrations/0001_initial.py": ("from django.db import migrations\n", False),
        "ab_tests/services.py": ("def variant_of(user):\n    pass\n", False),
        "shop/test.py": ("import json\nfrom django import forms, test\n", True),
        "settings/test.py": ("from settings.base import *\nDEBUG = False\n", False),
        "shop/factories.py": ("import factory\n\n\nclass OrderFactory(factory.Factory):\n    pass\n", True),
        "imports/factories.py": ("def create_parser(kind):\n    return PARSERS[kind]()\n", False),
        "factories/file_factory.py": ("def build_file(row):\n    return row\n", False),
        "shop/latest.py": ("import pytest\n", False),
    }

    def test_kinds(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        folder = Path(temporary.name)
        for path, (text, _) in self.FILES.items():
            (folder / path).parent.mkdir(parents=True, exist_ok=True)
            (folder / path).write_text(text, encoding="utf-8")
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder)
        self.assertEqual({path: review_checks.is_test_file(path) for path in self.FILES},
                         {path: is_test for path, (_, is_test) in self.FILES.items()})


class RememberedGitAnswersTest(unittest.TestCase):
    """One run asks git the same question once; the next run and a big answer (show) are read anew."""

    def test_repeated_question(self):
        asked = []

        def run_process(command, working_folder=None):
            asked.append((command[3:], working_folder))
            return (1, "", "") if "HEAD" in command else (0, "answer {}".format(len(asked)), "")

        with mock.patch.object(review_checks, "run_process", run_process):
            with review_checks.remembered_git_answers():
                first = [review_checks.run_git(["ls-files"]) for _ in range(2)]
                self.assertEqual(first, ["answer 1", "answer 1"])
                self.assertEqual(review_checks.run_git(["ls-files"], working_folder="/other"), "answer 2")
                self.assertEqual([review_checks.run_git(["symbolic-ref", "HEAD"]) for _ in range(2)], [None, None])
                self.assertEqual([review_checks.run_git(["show", "a:b"]) for _ in range(2)], ["answer 4", "answer 5"])
            self.assertEqual([review_checks.run_git(["ls-files"]) for _ in range(2)], ["answer 6", "answer 7"])
            with review_checks.remembered_git_answers():
                self.assertEqual(review_checks.run_git(["ls-files"]), "answer 8")


class AppLabelOfForeignKeyTest(unittest.TestCase):
    def test_label_picks_the_model_of_the_app(self):
        visit = "from django.db import models\n\n\nclass Visit(models.Model):\n    path = models.CharField(max_length=9)\n"
        hit = ("from django.db import models\n\n\nclass Hit(models.Model):\n"
               "    visit = models.ForeignKey('{}.Visit', on_delete=models.CASCADE)\n"
               "    page = models.ForeignKey('core.Page', null=True, on_delete=models.CASCADE)\n\n\n"
               "class Page(models.Model):\n    url = models.CharField(max_length=9)\n")
        for label in ("shop", "blog"):
            with self.subTest(label):
                index = build_index({"blog/models.py": visit, "shop/models.py": visit, "core/models.py": hit.format(label)})
                self.assertEqual(index.model_relations("Hit"), {"visit": label + "/models.py::Visit", "page": "Page"})


class PlainColumnTest(unittest.TestCase):
    def test_kinds(self):
        index = build_index({"app/models.py": MODELS})
        self.assertTrue(review_checks.is_plain_column("created_at", index))
        self.assertFalse(review_checks.is_plain_column("checkins", index))   # related_name
        self.assertFalse(review_checks.is_plain_column("goalsettings", index))   # unknown: reverse one-to-one
        for name in ("info", "last_checkin", "caption", "owner_name", "profile", "rank"):
            with self.subTest(name):   # a property is not a column: what its body reads is not known for sure
                self.assertFalse(review_checks.is_plain_column(name, index))
        index.relation_kinds["mixed"] = {"plain", "one"}
        self.assertFalse(review_checks.is_plain_column("mixed", index))

    def test_serializer_paths_drop_only_plain_columns(self):
        index = build_index({"app/models.py": MODELS, "app/serializers.py": SERIALIZERS})
        self.assertEqual(review_checks.serializer_relation_paths("GoalCountSerializer", index), ["checkins"])
        self.assertEqual(review_checks.serializer_relation_paths("GoalYearSerializer", index), [])
        self.assertEqual(review_checks.serializer_relation_paths("GoalSettingsSerializer", index), ["goalsettings"])


class PlainQueryModelTest(unittest.TestCase):
    def test_direct_reads(self):
        plain = review_checks.plain_query_model
        self.assertEqual(plain(expression("Goal.objects.filter(a=1).order_by('x')"), 5, {}, {}), ("Goal", "objects"))
        self.assertEqual(plain(expression("Goal._base_manager.all()"), 5, {}, {}), ("Goal", "_base_manager"))
        for text in ("Goal.objects.none()", "Goal.objects.values('id')", "Goal.objects.select_related('a')",
                     "goals_for(user)", "Goal.objects.filter(a=1)[:10]", "list(Goal.objects.all())"):
            self.assertEqual(plain(expression(text), 5, {}, {}), ("", ""), text)

    def test_variables_and_their_manager(self):
        function_node = function_of("""
            def report(user):
                rows = Reminder._default_manager.filter(user=user)
                rows = rows.order_by('id')
                other = rows.filter(a=1)
                return rows
            """)
        variables = review_checks.queryset_variables_of(function_node, "")
        managers = review_checks.first_manager_of_variables(function_node, variables)
        self.assertEqual(managers, {"rows": "_default_manager"})
        plain = review_checks.plain_query_model
        self.assertEqual(plain(expression("rows"), 5, variables, managers), ("Reminder", "_default_manager"))
        self.assertEqual(plain(expression("rows"), 2, variables, managers), ("", ""))   # used before assigned
        self.assertEqual(plain(expression("other"), 5, variables, managers), ("Reminder", ""))
        self.assertEqual(plain(expression("rows.filter(b=2)"), 5, variables, managers),
                         ("Reminder", "_default_manager"))

    def test_named_manager_is_not_a_plain_query(self):
        """Reminder.with_goal is not one of QUERY_MANAGERS: what it loads is unknown, no finding."""
        self.assertEqual(review_checks.plain_query_model(expression("Reminder.with_goal.filter(a=1)"), 5, {}, {}),
                         ("", ""))


class CheckNestedSerializerQueriesTest(unittest.TestCase):
    def setUp(self):
        self.index = build_index({"app/models.py": MODELS, "app/serializers.py": SERIALIZERS})

    def test_plain_query_in_service(self):
        found = findings_of("""
            def goals_report(user):
                goals = DailyGoal.objects.filter(user=user)
                return GoalCountSerializer(goals, many=True).data
            """, self.index)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0][2], 3)
        self.assertIn("reads checkins, the queryset loads none of them", found[0][4])

    def test_partial_select_related_keeps_old_text(self):
        found = findings_of("""
            def goals_report(user):
                return GoalSettingsSerializer(DailyGoal.objects.select_related('owner'), many=True).data
            """, self.index)
        self.assertEqual(len(found), 1)
        self.assertIn("the queryset loads only owner", found[0][4])

    def test_no_finding(self):
        cases = {
            "prefetch anywhere": """
                def goals_report(user):
                    goals = DailyGoal.objects.filter(user=user)
                    if user.is_staff:
                        goals = goals.prefetch_related('checkins')
                    return GoalCountSerializer(goals, many=True).data
                """,
            "one object": """
                def goal_card(goal_id):
                    return GoalCountSerializer(DailyGoal.objects.get(pk=goal_id)).data
                """,
            "parameter": """
                def payload(goals):
                    return GoalCountSerializer(goals, many=True).data
                """,
            "plain column": """
                def years(user):
                    return GoalYearSerializer(DailyGoal.objects.filter(user=user), many=True).data
                """,
            "loading manager of the abstract parent": """
                def notes():
                    return ReminderSerializer(GoalCheckIn.objects.all(), many=True).data
                """,
            "default manager while a manager loads": """
                def reminders():
                    rows = Reminder._default_manager.filter(text='x')
                    return ReminderSerializer(rows, many=True).data
                """,
            "empty queryset variable": """
                def goals_report(user):
                    goals = DailyGoal.objects.filter(user=user).none()
                    return GoalCountSerializer(goals, many=True).data
                """,
            "queryset from an empty variable": """
                def goals_report(user):
                    empty = DailyGoal.objects.none()
                    goals = empty.order_by('id')
                    return GoalCountSerializer(goals, many=True).data
                """,
            "loading manager named without Manager": """
                def notes():
                    return ReminderSerializer(Note.objects.filter(goal__isnull=False), many=True).data
                """,
            "loading manager subclass named without Manager": """
                def memos():
                    return ReminderSerializer(Memo.objects.all(), many=True).data
                """,
            "nested function parameter": """
                def report(user):
                    goals = DailyGoal.objects.filter(user=user)

                    def render(goals):
                        return GoalCountSerializer(goals, many=True).data

                    return goals.count(), render(selected(user))
                """,
        }
        for name, text in cases.items():
            with self.subTest(name):
                self.assertEqual(findings_of(text, self.index), [])

    def test_property_source_is_relation(self):
        for serializer in ("GoalLastCheckinSerializer", "GoalInfoSerializer"):   # a query or not: not known
            with self.subTest(serializer):
                found = findings_of("""
                    def last_notes(user):
                        return {}(DailyGoal.objects.filter(user=user), many=True).data
                    """.format(serializer), self.index)
                self.assertEqual([item[2] for item in found], [2])

    def test_plain_objects_while_other_manager_loads(self):
        found = findings_of("""
            def reminders():
                rows = Reminder.objects.filter(text='x')
                return ReminderSerializer(rows, many=True).data
            """, self.index)
        self.assertEqual([item[2] for item in found], [3])

    def test_annotated_plain_objects_while_other_manager_loads(self):
        found = findings_of("""
            def reminders():
                rows: QuerySet = Reminder.objects.filter(text='x')
                return ReminderSerializer(rows, many=True).data
            """, self.index)
        self.assertEqual([item[2] for item in found], [3])


PROPERTY_MODELS = """
from django.db import models


class Author(models.Model):
    name = models.CharField(max_length=50)


class StatsBase(models.Model):
    @property
    def base_stats(self):
        return helper(self)

    class Meta:
        abstract = True


class Article(StatsBase):
    author = models.ForeignKey(Author, on_delete=models.CASCADE, related_name='articles')
    title = models.CharField(max_length=50)

    @property
    def stats(self):
        return self.comments.count()

    def summary(self):
        return {'text': self.title}
"""

PROPERTY_SERIALIZERS = """
from rest_framework import serializers


class ArticleStatsSerializer(serializers.ModelSerializer):
    total = serializers.IntegerField(source='stats.total')
    base = serializers.IntegerField(source='base_stats.total')
    text = serializers.CharField(source='summary.text')

    class Meta:
        model = Article
        fields = ['total', 'base', 'text']


class ArticleAuthorSerializer(serializers.ModelSerializer):
    author_name = serializers.CharField(source='author.name')

    class Meta:
        model = Article
        fields = ['author_name']


class AuthorArticlesSerializer(serializers.ModelSerializer):
    first = serializers.CharField(source='articles.first')

    class Meta:
        model = Author
        fields = ['first']


class UnknownModelSerializer(serializers.ModelSerializer):
    total = serializers.IntegerField(source='stats.total')

    class Meta:
        model = Elsewhere
        fields = ['total']
"""


class ModelPropertySourceTest(unittest.TestCase):
    """source='prop.x' of a property or method of Meta.model is not a relation (backlog 391)."""

    def setUp(self):
        self.index = build_index({"app/models.py": PROPERTY_MODELS, "app/serializers.py": PROPERTY_SERIALIZERS})

    def found(self, serializer):
        return findings_of("""
            def report():
                return {}(Article.objects.all(), many=True).data
            """.format(serializer), self.index)

    def test_property_source_not_found(self):
        self.assertEqual(self.found("ArticleStatsSerializer"), [])
        self.assertEqual(review_checks.serializer_relation_paths("ArticleStatsSerializer", self.index), [])

    def test_foreign_key_source_still_found(self):
        found = self.found("ArticleAuthorSerializer")
        self.assertEqual([item[2] for item in found], [2])
        self.assertIn("reads author", found[0][4])

    def test_reverse_related_name_still_found(self):
        self.assertEqual(review_checks.serializer_relation_paths("AuthorArticlesSerializer", self.index), ["articles"])

    def test_unresolved_model_keeps_finding(self):
        self.assertEqual([item[2] for item in self.found("UnknownModelSerializer")], [2])

    def test_changed_serializer_field_of_property_not_found(self):
        views = """
            from rest_framework import generics


            class ArticleList(generics.ListAPIView):
                queryset = Article.objects.all()
                serializer_class = ArticleStatsSerializer
            """
        index = build_index({"app/models.py": PROPERTY_MODELS, "app/serializers.py": PROPERTY_SERIALIZERS,
                             "app/views.py": views})
        findings = review_checks.FindingList()
        lines = set(range(1, len(dedent(PROPERTY_SERIALIZERS).splitlines()) + 1))
        review_checks.check_drf("app/serializers.py", lines, index, findings)
        review_checks.check_drf("app/views.py", set(range(1, 10)), index, findings)
        self.assertEqual([item for item in findings.findings if item[3] == "DRF_N_PLUS_ONE"], [])


class LinterAnalogTests(unittest.TestCase):
    """An own code with the field analog of the catalog is silent on a line where ruff of the project gave the analogous rule."""

    def kept(self, findings_to_add):
        findings = review_checks.FindingList()
        for line_number, code in findings_to_add:
            findings.add(review_checks.BLOCKING, "a.py", line_number, code, "m", "h")
        findings.remove_superseded()
        return sorted((finding[2], finding[3]) for finding in findings.findings)

    def test_analog_ruff_finding_on_the_same_line_silences_own_code(self):
        self.assertEqual(self.kept([(3, "HTTP_WITHOUT_TIMEOUT"), (3, "ruff S113")]), [(3, "ruff S113")])

    def test_analog_ruff_finding_on_another_line_keeps_own_code(self):
        self.assertEqual(self.kept([(3, "HTTP_WITHOUT_TIMEOUT"), (7, "ruff S113")]),
                         [(3, "HTTP_WITHOUT_TIMEOUT"), (7, "ruff S113")])

    def test_analog_comes_from_the_catalog(self):
        catalog = {"OWN_CODE": {"code": "OWN_CODE", "analog": "ruff X100, wemake WPS1"}}
        review_checks.superseded_by_codes.cache_clear()
        self.addCleanup(review_checks.superseded_by_codes.cache_clear)
        with mock.patch.object(review_checks, "read_rules_catalog", return_value=catalog):
            self.assertEqual(self.kept([(2, "OWN_CODE"), (2, "ruff X100")]), [(2, "ruff X100")])
            self.assertEqual(self.kept([(2, "OWN_CODE"), (2, "wemake WPS1")]), [(2, "OWN_CODE"), (2, "wemake WPS1")])

    def test_rule_superseded_by_own_code_stays_as_before(self):
        self.assertEqual(self.kept([(4, "SECRET_LITERAL"), (4, "ruff S105")]), [(4, "SECRET_LITERAL")])

    def test_own_code_without_ruff_finding_stays(self):
        self.assertEqual(self.kept([(5, "HTTP_WITHOUT_TIMEOUT")]), [(5, "HTTP_WITHOUT_TIMEOUT")])


def thread_codes(text):
    """(line, code) of check_shared_state and check_thread_lifecycle on a file where every line is changed."""
    text = dedent(text)
    tree = ast.parse(text)
    findings = review_checks.FindingList()
    lines = set(range(1, len(text.splitlines()) + 1))
    review_checks.check_shared_state("app/jobs.py", tree, lines, findings)
    review_checks.check_thread_lifecycle("app/jobs.py", tree, lines, findings)
    return sorted((item[2], item[3]) for item in findings.findings
                  if item[3] in ("SHARED_STATE_WITHOUT_LOCK", "THREAD_LIFECYCLE"))


SELF_COUNTER = """
    {imports}


    class Loader:
        def one(self, item):
            self.count += 1

        def run(self, items):
            {body}
    """


class OwnNodesOrderTest(unittest.TestCase):
    def test_nodes_come_in_the_order_of_the_code(self):
        function_node = function_of("""
            def load(rows):
                first = 1
                for row in rows:
                    second = row
                    if second:
                        third = 3
                fourth = first + third
            """)
        names = [node.id for node in review_checks.own_nodes(function_node)
                 if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)]
        self.assertEqual(names, ["first", "row", "second", "third", "fourth"])


class ThreadChecksTest(unittest.TestCase):
    def loader(self, body, imports="from concurrent.futures import ThreadPoolExecutor"):
        return thread_codes(SELF_COUNTER.format(imports=imports, body=body))

    def test_executor_import_alias(self):
        self.assertEqual(self.loader("with TPE(4) as pool:\n                list(pool.map(self.one, items))",
                                     "from concurrent.futures import ThreadPoolExecutor as TPE"),
                         [(6, "SHARED_STATE_WITHOUT_LOCK")])
        self.assertEqual(self.loader("with cf.ThreadPoolExecutor(4) as pool:\n                list(pool.map(self.one, items))",
                                     "import concurrent.futures as cf"), [(6, "SHARED_STATE_WITHOUT_LOCK")])
        self.assertEqual(self.loader("with PPE(4) as pool:\n                list(pool.map(self.one, items))",
                                     "from concurrent.futures import ProcessPoolExecutor as PPE"), [])

    def test_lambda_calls_method(self):
        self.assertEqual(self.loader("with ThreadPoolExecutor(4) as pool:\n"
                                     "                list(pool.map(lambda item: self.one(item), items))"),
                         [(6, "SHARED_STATE_WITHOUT_LOCK")])
        self.assertEqual(self.loader("with ThreadPoolExecutor(4) as pool:\n"
                                     "                list(pool.map(lambda self: self.one(1), items))"), [])

    def test_nested_function_own_self_parameter(self):
        found = thread_codes("""
            from concurrent.futures import ThreadPoolExecutor


            class Loader:
                def run(self, items):
                    def work(self):
                        self.count += 1
                    with ThreadPoolExecutor(4) as pool:
                        list(pool.map(work, items))
            """)
        self.assertNotIn("SHARED_STATE_WITHOUT_LOCK", [code for _, code in found])

    def test_nested_function_changes_self(self):
        found = thread_codes("""
            from concurrent.futures import ThreadPoolExecutor


            class Loader:
                def run(self, items):
                    def work(item):
                        self.count += 1
                    with ThreadPoolExecutor(4) as pool:
                        list(pool.map(work, items))
            """)
        self.assertIn((7, "SHARED_STATE_WITHOUT_LOCK"), found)

    def test_nested_function_with_lock(self):
        found = thread_codes("""
            from concurrent.futures import ThreadPoolExecutor


            class Loader:
                def run(self, items):
                    def work(item):
                        with self._lock:
                            self.count += 1
                    with ThreadPoolExecutor(4) as pool:
                        list(pool.map(work, items))
            """)
        self.assertNotIn("SHARED_STATE_WITHOUT_LOCK", [code for _, code in found])

    def test_queue_join_is_not_thread_join(self):
        self.assertEqual(self.loader("for item in items:\n"
                                     "                threading.Thread(target=self.one, args=(item,), daemon=True).start()\n"
                                     "                self.jobs_queue.join()", "import threading"),
                         [(6, "SHARED_STATE_WITHOUT_LOCK")])
        self.assertEqual(self.loader("for item in items:\n"
                                     "                worker = threading.Thread(target=self.one, args=(item,))\n"
                                     "                worker.start()\n"
                                     "                worker.join()", "import threading"), [])
        self.assertEqual(self.loader("for item in items:\n"
                                     "                worker_q, n = threading.Thread(target=self.one, args=(item,)), 1\n"
                                     "                worker_q.start()\n"
                                     "                worker_q.join()", "import threading"), [])
        self.assertEqual(self.loader("for item in items:\n"
                                     "                threads = [threading.Thread(target=self.one, args=(item,))]\n"
                                     "                threads[0].start()\n"
                                     "                threads[0].join()", "import threading"), [])

    def test_map_result_never_read(self):
        found = thread_codes("""
            from concurrent.futures import ThreadPoolExecutor


            def load(items):
                with ThreadPoolExecutor(4) as pool:
                    results = pool.map(fetch, items)
                return True


            def load_read(items):
                with ThreadPoolExecutor(4) as pool:
                    results = pool.map(fetch, items)
                return list(results)
            """)
        self.assertEqual(found, [(6, "THREAD_LIFECYCLE")])

    def test_map_on_pool_parameter(self):
        text = """
            {imports}


            def load(executor, items):
                executor.map(fetch, items)
            """
        self.assertEqual(thread_codes(text.format(imports="import concurrent.futures")), [(5, "THREAD_LIFECYCLE")])
        self.assertEqual(thread_codes(text.format(imports="import concurrent.futures, multiprocessing")), [])
        self.assertEqual(thread_codes(text.format(imports="import os")), [])
        self.assertEqual(thread_codes(text.format(imports="from concurrent import futures")), [(5, "THREAD_LIFECYCLE")])
        self.assertEqual(thread_codes(text.format(
            imports="from concurrent_log_handler import ConcurrentRotatingFileHandler")), [])

    def test_as_completed_without_result(self):
        text = """
            from concurrent.futures import ThreadPoolExecutor, as_completed


            def load(items):
                with ThreadPoolExecutor(4) as pool:
                    futures = [pool.submit(fetch, item) for item in items]
                    for future in as_completed(futures):
                        {body}
            """
        self.assertEqual(thread_codes(text.format(body="pass")), [(6, "THREAD_LIFECYCLE")])
        self.assertEqual(thread_codes(text.format(body="future.result()")), [])


DEFERRED_MODELS = """
from django.db import models


class Article(models.Model):
    title = models.CharField(max_length=200)
    body = models.TextField()
    slug = models.SlugField(unique=True)

    @property
    def summary(self):
        return self.title[:20]
"""


def django_codes(text, index):
    """(line, N_PLUS_ONE) of DjangoVisitor on app/services.py where every line is changed."""
    text = dedent(text)
    findings = review_checks.FindingList()
    lines = set(range(1, len(text.splitlines()) + 1))
    review_checks.DjangoVisitor("app/services.py", lines, index, findings).visit(ast.parse(text))
    return sorted((item[2], item[3]) for item in findings.findings if item[3] == "N_PLUS_ONE")


class LoopOverTheModelSchemaTest(unittest.TestCase):
    """The models and fields of the project: a loop as long as the code, a query in it is no N+1."""
    # sixty classes whose methods of one name call each other: every question about a loop led through all of them
    TREE = "".join("""

class Node{0}(Base):
    def rows(self):
        found = super().rows()
        found = self.rows()
        return found

    def show(self):
        for row in self.rows():
            Article.objects.get(pk=row.pk)
""".format(number) for number in range(60))

    def find(self, text):
        visitor = review_checks.DjangoVisitor("app/services.py", {1}, build_index({}), review_checks.FindingList())
        tree = ast.parse(text)
        visitor.visit(tree)
        return visitor, next(node for node in ast.walk(tree) if isinstance(node, ast.For))

    def test_functions_of_one_name_are_asked_once(self):
        with mock.patch.object(review_checks.DjangoVisitor, "is_returned_variable", return_value=True) as asked:
            self.find(self.TREE)
        self.assertEqual(asked.call_count, 60 * 2)   # each assignment of the functions once, not once for each loop

    def test_models_through_a_variable_and_two_functions(self):
        text = """
from django.apps import apps

def all_models():
    models = apps.get_models()
    return models

def shown():
    return all_models()

def show():
    chosen = shown()
    for model in chosen:
        model.objects.get(pk=1)
"""
        visitor, loop = self.find(text)
        visitor.function_stack = [node for node in ast.walk(ast.parse(text)) if getattr(node, "name", "") == "show"]
        self.assertTrue(visitor.is_model_schema_loop(loop.iter))
        self.assertFalse(visitor.is_model_schema_loop(ast.parse("rows").body[0].value))
        self.assertFalse(visitor.is_model_schema_loop(ast.parse("show()").body[0].value))

    def test_one_variable_name_in_two_functions(self):
        text = """
def of_models():
    chosen = apps.get_models()

def of_rows():
    chosen = Article.objects.all()
"""
        visitor, chosen = self.find(text + "for item in chosen: pass")[0], ast.parse("chosen").body[0].value
        answers = {}
        for name in ("of_models", "of_rows"):
            visitor.function_stack = visitor.module_functions[name]
            answers[name] = visitor.is_model_schema_loop(chosen)
        self.assertEqual(answers, {"of_models": True, "of_rows": False})


class DeferredFieldInLoopTest(unittest.TestCase):
    """A field that .only() did not load (or .defer() put off) is read in a loop: a query for every row."""

    def setUp(self):
        self.index = build_index({"app/models.py": DEFERRED_MODELS})

    def codes(self, query, read):
        text = """
            from app.models import Article


            def titles():
                rows = Article.objects.filter(title__gt='a'){query}
                for row in rows:
                    print(row.{read})
            """
        return django_codes(text.replace("{query}", query).replace("{read}", read), self.index)

    def test_field_left_out_by_only(self):
        self.assertEqual(self.codes(".only('title')", "body"), [(7, "N_PLUS_ONE")])
        self.assertEqual(self.codes(".defer('body')", "body"), [(7, "N_PLUS_ONE")])

    def test_loaded_or_not_a_plain_field(self):
        self.assertEqual(self.codes(".only('title', 'body')", "body"), [])
        self.assertEqual(self.codes(".only('title')", "title"), [])
        self.assertEqual(self.codes(".defer('body')", "title"), [])
        self.assertEqual(self.codes("", "body"), [])
        self.assertEqual(self.codes(".only('title')", "slug"), [])      # indexed: may be the primary key
        self.assertEqual(self.codes(".only('title')", "summary"), [])   # a property
        self.assertEqual(self.codes(".only(*names)", "body"), [])
        self.assertEqual(self.codes(".only('title').values('body')", "body"), [])

    def test_loop_variable_bound_again(self):
        text = """
            from app.models import Article


            def bodies():
                for row in Article.objects.only('title'):
                    row = Article.objects.get(pk=row.pk)
                    print(row.body)
            """
        self.assertEqual(django_codes(text, self.index), [])

class TestEditHookOfTests(unittest.TestCase):
    """--file with REVIEW_ON_EDIT off: MOCK_RECURSION of a Python test and PROJECT_RULE (the rules of the project itself) still run after the edit."""

    def run_hook(self, base_test, new_test):
        import os
        import subprocess
        import sys
        import tempfile
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "launch", "review_checks.py")
        with tempfile.TemporaryDirectory() as folder:
            def write(path, text):
                os.makedirs(os.path.dirname(os.path.join(folder, path)), exist_ok=True)
                with open(os.path.join(folder, path), "w", encoding="utf-8") as handle:
                    handle.write(text)

            def git(*arguments):
                subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *arguments], cwd=folder,
                               check=True, capture_output=True)

            git("init", "-q", "-b", "main")
            write("warehouse/stock.py", "def shelf(item):\n    return item.shelf_code.startswith('WH-')\n")
            write("own/rules.json", '[{"files": "tests/**/*.py", "added": "shelf_code\\\\s*==\\\\s*.BOX-", '
                  '"say": "shelf_code keeps the code of the shelf WH-", "note": "docs/warehouse.md"}]')
            write("tests/test_shelves.py", base_test)
            git("add", "-A")
            git("commit", "-q", "-m", "base")
            git("checkout", "-q", "-b", "task")
            write("tests/test_shelves.py", new_test)
            environment = dict(os.environ, REVIEW_ON_EDIT="off", BASE_BRANCH="main", RACCODE_PROJECT_RULES=os.path.join(folder, "own/rules.json"))
            result = subprocess.run([sys.executable, script, "--file", "tests/test_shelves.py"], cwd=folder,
                                    capture_output=True, text=True, env=environment)
        return result.returncode, result.stdout

    def test_a_rule_of_the_project_blocks_the_edit(self):
        code, output = self.run_hook("def test_stored(item):\n    assert item.shelf_code == 'WH-test'\n",
                                     "def test_stored(item):\n    assert item.shelf_code == 'BOX-abc'\n")
        self.assertEqual(code, 3)
        self.assertIn("[PROJECT_RULE] shelf_code keeps the code of the shelf WH- (a rule of the project: docs/warehouse.md)",
                      output)

    def test_side_effect_calling_the_mock_does_not_block_the_edit(self):
        """The kind is a CHECK of the review: an edit is stopped only for what is sure."""
        new_test = ("from unittest.mock import patch\n\nimport warehouse.stock\n\n\n"
                    "def slow(item):\n    return warehouse.stock.shelf(item)\n\n\n"
                    "def test_stored(item):\n    with patch('warehouse.stock.shelf', side_effect=slow):\n"
                    "        item.store()\n")
        code, output = self.run_hook("def test_stored(item):\n    assert item\n", new_test)
        self.assertEqual((code, output.strip()), (0, ""))

    def test_same_id_form_passes(self):
        code, output = self.run_hook("def test_stored(item):\n    assert item.shelf_code == 'WH-test'\n",
                                     "def test_stored(item):\n    assert item.shelf_code == 'WH-other'\n")
        self.assertEqual((code, output.strip()), (0, ""))




class SearchesOfTheRepositoryTests(unittest.TestCase):
    """The search of classes and import lines: files with any names, with any git settings of a person."""

    def test_settings_of_a_person_and_names_of_files(self):
        files = {"tools/helper.py": "class One: pass\n", "tools/имя.py": "class One: pass\nclass Two: pass\n",
                 "a b/run.py": "from tools import helper\n", "run.py": "import x.tools.helper\r\n",
                 "other.py": "import toolsо\nfrom .tools import a\nimport mytools, tools\n", "помощь/a.py": "from помощь import b\n"}
        with tempfile.TemporaryDirectory() as folder:
            for path, text in files.items():
                Path(folder, path).parent.mkdir(exist_ok=True)
                Path(folder, path).write_text(text, encoding="utf-8", newline="")
            subprocess.run(["git", "init", "-q", folder], check=True)
            for name in ("grep.lineNumber", "grep.column"):
                subprocess.run(["git", "-C", folder, "config", name, "true"], check=True)
            subprocess.run(["git", "-C", folder, "config", "color.ui", "always"], check=True)
            subprocess.run(["git", "-C", folder, "add", "-A"], check=True)
            before = os.getcwd()
            os.chdir(folder)
            self.addCleanup(os.chdir, before)
            caches = [review_checks.files_by_class_name, review_checks.files_by_imported_name, review_checks.files_importing_folder]
            for cache in caches:
                cache.cache_clear()
                self.addCleanup(cache.cache_clear)
            self.addCleanup(review_checks.class_searches.clear)
            review_checks.class_searches.clear()
            for _question in range(review_checks.CLASS_SEARCHES_BEFORE_MAP + 2):   # one search each, then the map of all
                self.assertEqual(list(review_checks.files_with_class("One")), ["tools/helper.py", "tools/имя.py"])
            self.assertEqual(list(review_checks.files_importing_folder("tools")), ["a b/run.py", "run.py"])
            self.assertEqual(list(review_checks.files_importing_folder("помощь")), ["помощь/a.py"])
            self.assertEqual(list(review_checks.files_importing_folder("x")), ["run.py"])
            os.chdir(before)



class CacheKeyTests(unittest.TestCase):
    """The key of the cache changes with an edit of the module from which its content is made, and does not change with an edit of a rule."""
    CACHES = {("index",): ("index.py", "syntax.py", "js.py", "shapes.py", "core.py"),
              ("model.index",): ("model/index.py", "model/base.py"),
              ("clones.api",): ("clones/index.py", "clones/graph.py", "clones/tree.py", "clones/python.py", "clones/script.py",
                                "clones/api.py", "clones/match.py", "clones/report.py", "index.py", "syntax.py", "core.py",
                                "facts.py", "rules/copies.py")}
    RULES = ("rules/loops.py", "rules/access.py", "run.py", "data/review-rules-catalog.json", "data/ops-rules.json")

    def test_an_edit_of_a_source_and_of_a_rule(self):
        runtime = load("src/raccode/runtime.py")
        self.addCleanup(runtime.source_hash.cache_clear)
        with tempfile.TemporaryDirectory() as folder:
            shutil.copytree(runtime.PACKAGE_FOLDER, folder, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))

            def keys():
                runtime.source_hash.cache_clear()
                return {modules: runtime.source_hash(*modules) for modules in [*self.CACHES, ()]}

            with mock.patch.object(runtime, "PACKAGE_FOLDER", folder):
                first = keys()
                for place in sorted({*self.RULES, *(name for sources in self.CACHES.values() for name in sources)}):
                    text = Path(folder, place).read_text(encoding="utf-8")
                    Path(folder, place).write_text(text + "\n", encoding="utf-8")
                    changed = {modules for modules, key in keys().items() if key != first[modules]}
                    Path(folder, place).write_text(text, encoding="utf-8")
                    self.assertIn((), changed, place)
                    for modules, sources in self.CACHES.items():
                        if place in sources or place in self.RULES:
                            self.assertEqual(modules in changed, place in sources, (place, modules))
                self.assertEqual(keys(), first)

    def test_the_switch_of_the_rules_changes_the_key_of_a_report(self):
        """A report that was kept is not shown for the other set of rules; what was read of the code is the same for both."""
        runtime = load("src/raccode/runtime.py")
        self.addCleanup(runtime.source_hash.cache_clear)
        keys = {}
        for value in ("", "on"):
            with mock.patch.dict(os.environ, RACCODE_OPS=value):
                runtime.source_hash.cache_clear()
                keys[value] = [runtime.source_hash(*modules) for modules in [(), *self.CACHES]]
        self.assertNotEqual(keys[""][0], keys["on"][0])
        self.assertEqual(keys[""][1:], keys["on"][1:])

    def test_a_table_a_module_reads(self):
        runtime = load("src/raccode/runtime.py")
        names = {path.relative_to(runtime.PACKAGE_FOLDER).as_posix() for path in runtime.files_of_modules(["model.api"])}
        self.assertLessEqual({"model/library.py", "data/model_library.txt", "model/django.py"}, names)   # imports in a function

    def test_keys_the_caches_use(self):
        """The keys in the code are the same as in the table CACHES."""
        package = Path(load("src/raccode/runtime.py").PACKAGE_FOLDER)
        used = {tuple(re.findall(r'"([\w.]+)"', call)) for path in package.rglob("*.py") if path.name not in ("runtime.py", "__main__.py")
                for call in re.findall(r"source_hash\(([^)]*)\)", path.read_text(encoding="utf-8"))}
        self.assertEqual(used, set(self.CACHES))


if __name__ == "__main__":
    unittest.main()
