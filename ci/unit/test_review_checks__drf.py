"""Unit tests of ci/launch/review_checks.py: noise of DRF and of the codes beside it.

Every test builds a tiny project (ReviewCase of test_review_checks__noise) and runs review_checks.py as a process of its
own. A form of noise gives nothing, a real form beside it gives a finding."""
import os
import unittest
from unittest import mock

from test_review_checks__noise import ReviewCase, dedent


SETTINGS = "INSTALLED_APPS = ['shop']\n"
MODELS = """
from django.db import models


class User(models.Model):
    email = models.CharField(max_length=200)


class Kind(models.Model):
    name = models.CharField(max_length=200)


class Tag(models.Model):
    name = models.CharField(max_length=200)


class Item(models.Model):
    kind = models.ForeignKey(Kind, on_delete=models.CASCADE)
    tags = models.ManyToManyField(Tag)
    name = models.CharField(max_length=200)


class Preference(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    kind = models.ForeignKey(Kind, on_delete=models.CASCADE)
"""
SERIALIZERS = """
from rest_framework import serializers

from shop.models import Item, Kind, Preference


class KindSerializer(serializers.ModelSerializer):
    class Meta:
        model = Kind
        fields = ["id", "name"]


class ItemSerializer(serializers.ModelSerializer):
    kind = KindSerializer()

    class Meta:
        model = Item
        fields = ["id", "name", "kind"]


class KindDepthSerializer(serializers.ModelSerializer):
    class Meta:
        model = Kind
        depth = 1
        fields = "__all__"


class ItemDepthSerializer(serializers.ModelSerializer):
    class Meta:
        model = Item
        depth = 1
        exclude = ["tags"]


class PreferenceSerializer(serializers.ModelSerializer):
    kind = KindSerializer()

    class Meta:
        model = Preference
        fields = ["id", "kind"]
"""
VIEW_HEADER = """
from rest_framework import viewsets

from shop.models import Item, Kind, Preference
from shop.serializers import ItemDepthSerializer, ItemSerializer, KindDepthSerializer, PreferenceSerializer
"""


class TestModuleTest(ReviewCase):
    def setUp(self):
        super().setUp()
        saved = os.environ.get("REVIEW_ALL_CODES")
        # this class tests what is found, not what is on by default
        os.environ["REVIEW_ALL_CODES"] = "on"
        self.addCleanup(lambda: os.environ.pop("REVIEW_ALL_CODES") if saved is None
                        else os.environ.__setitem__("REVIEW_ALL_CODES", saved))

    CONSTANTS = """
    RESCHEDULED_PREFIX = "Rescheduled: "


    def title(name):
        return RESCHEDULED_PREFIX + name
    """

    def test_literal_of_a_constant_in_a_test_module_is_not_reported(self):
        test_text = """
        from shop.views import title


        def test_title():
            assert title("x") == "Rescheduled: " + "x"
        """
        findings = self.run_checks({"shop/views.py": self.CONSTANTS, "shop/tests_views.py": test_text})
        self.assertNotIn("USE_EXISTING_CONSTANT", self.codes(findings, "shop/tests_views.py"), self.output)

    def test_literal_of_a_constant_in_code_is_reported(self):
        other = """
        from shop.views import RESCHEDULED_PREFIX


        def heading(name):
            return "Rescheduled: " + name


        def subject(name):
            return RESCHEDULED_PREFIX + name
        """
        findings = self.run_checks({"shop/views.py": self.CONSTANTS, "shop/mail.py": other})
        self.assertIn("USE_EXISTING_CONSTANT", self.codes(findings, "shop/mail.py"), self.output)

    def test_test_class_of_a_test_module_is_used_by_the_runner(self):
        test_text = """
        import unittest


        class ConvertTests(unittest.TestCase):
            def test_convert(self):
                self.assertEqual(1, 1)
        """
        findings = self.run_checks({"shop/tests_helpers.py": test_text})
        self.assertNotIn("UNUSED_NEW_CODE", self.codes(findings, "shop/tests_helpers.py"), self.output)


TENANT_MODELS = """
from django.db import models


class User(models.Model):
    email = models.CharField(max_length=200)


class Organization(models.Model):
    name = models.CharField(max_length=200)


class Network(models.Model):
    org = models.ForeignKey(Organization, on_delete=models.CASCADE)
    name = models.CharField(max_length=200)
"""
MEMBERSHIP = """

class Membership(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE)
"""
NETWORK_VIEW = """
from rest_framework import serializers, viewsets
from rest_framework.permissions import IsAuthenticated

from shop.models import Network


class NetworkSerializer(serializers.ModelSerializer):
    class Meta:
        model = Network
        fields = ["id", "name"]


class NetworkViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [IsAuthenticated]
    queryset = Network.objects.all()
    serializer_class = NetworkSerializer
"""


class QuerysetNotFilteredTest(ReviewCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"REVIEW_ALL_CODES": "on"})   # QUERYSET_NOT_FILTERED is off by default: this class tests detection
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_rows_of_an_organization_users_belong_to_are_reported(self):
        findings = self.run_checks({"shop/settings.py": SETTINGS, "shop/models.py": TENANT_MODELS + MEMBERSHIP,
                                    "shop/views.py": NETWORK_VIEW})
        self.assertIn("QUERYSET_NOT_FILTERED", self.codes(findings, "shop/views.py"), self.output)

    def test_organization_the_user_model_points_to_is_a_tenant(self):
        models_text = TENANT_MODELS.replace(
            "class User(models.Model):\n    email = models.CharField(max_length=200)\n", "")
        models_text = models_text.replace("\n\nclass Network", "\n\nclass User(models.Model):\n"
                                          "    email = models.CharField(max_length=200)\n"
                                          "    organization = models.ForeignKey(Organization, on_delete=models.CASCADE)"
                                          "\n\n\nclass Network")
        findings = self.run_checks({"shop/settings.py": SETTINGS, "shop/models.py": models_text,
                                    "shop/views.py": NETWORK_VIEW})
        self.assertIn("QUERYSET_NOT_FILTERED", self.codes(findings, "shop/views.py"), self.output)

    def test_organization_no_user_belongs_to_scopes_nothing(self):
        findings = self.run_checks({"shop/settings.py": SETTINGS, "shop/models.py": TENANT_MODELS,
                                    "shop/views.py": NETWORK_VIEW})
        self.assertNotIn("QUERYSET_NOT_FILTERED", self.codes(findings, "shop/views.py"), self.output)


SPACE_MODELS = """
from django.db import models


class User(models.Model):
    email = models.CharField(max_length=200)


class Space(models.Model):
    created_by = models.ForeignKey(User, on_delete=models.CASCADE)


class Provider(models.Model):
    space = models.ForeignKey(Space, on_delete=models.CASCADE, null=True)
    name = models.CharField(max_length=200)


class Note(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    text = models.TextField()
"""


class ObjectAccessTest(ReviewCase):
    def view_codes(self, view, extra=None):
        base = {"shop/settings.py": SETTINGS, "shop/models.py": SPACE_MODELS, "shop/mine.py": self.KEPT}
        base.update(extra or {})
        return self.codes(self.run_checks({"shop/views.py": dedent(view)}, base=base), "shop/views.py")

    # other code of the project keeps the providers to their space: only that shows an open read to be a defect
    KEPT = """
from shop.models import Provider


def names(request):
    return [provider.name for provider in Provider.objects.filter(space=request.space)]


def one(request, pk):
    return Provider.objects.get(pk=pk, space=request.space).name
"""
    PROVIDER_VIEW = """
    from django.db.models import Q
    from rest_framework.response import Response
    from rest_framework.views import APIView

    from shop.models import Provider


    class ProviderView(APIView):
        def get(self, request):
            provider = Provider.objects.filter(pk=request.query_params.get("provider")){scope}.first()
            return Response({{"name": provider.name}})
    """

    def test_lookup_without_the_space_is_reported(self):
        self.assertIn("OBJECT_NOT_FILTERED", self.view_codes(self.PROVIDER_VIEW.format(scope="")), self.output)

    def test_lookup_narrowed_by_q_of_the_space_is_not_reported(self):
        scope = ".filter(Q(space=request.space) & Q(name__isnull=False))"
        self.assertNotIn("OBJECT_NOT_FILTERED", self.view_codes(self.PROVIDER_VIEW.format(scope=scope)), self.output)

    def test_q_of_the_space_or_another_condition_is_reported(self):
        for scope in (".filter(Q(space=request.space) | Q(space__isnull=False))",
                      ".filter(Q(space=request.space) | Q(pk=request.query_params.get('other')))"):
            with self.subTest(scope=scope):
                self.assertIn("OBJECT_NOT_FILTERED", self.view_codes(self.PROVIDER_VIEW.format(scope=scope)),
                              self.output)


class AllowAnyTest(ReviewCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"REVIEW_ALL_CODES": "on"})   # ALLOW_ANY is off by default: this class tests detection
        patcher.start()
        self.addCleanup(patcher.stop)

    VIEW = """
    from rest_framework import permissions
    from rest_framework.response import Response
    from rest_framework.views import APIView

    from shop.access import {helper}
    from shop.models import Note


    class NoteCommit(APIView):
        permission_classes = (permissions.AllowAny,)

        def post(self, request, note_id=None):
            note = {helper}(request, note_id)
            note.text = request.data.get("text", "")
            note.save()
            return Response({{"done": True}})
    """
    ACCESS = """
    from rest_framework import exceptions

    from shop.models import Note


    def get_and_check_note(request, note_id, perms=("change_note",)):
        note = Note.objects.get(pk=note_id)
        for perm in perms:
            if not request.user.has_perm(perm, note):
                raise exceptions.NotFound()
        return note


    def get_note(request, note_id):
        return Note.objects.get(pk=note_id)


    def load_note(request, note_id):
        note = Note.objects.get(pk=note_id)
        if note.text is None:
            raise ValueError("broken")
        note.can_edit = request.user.has_perm("change_note", note)
        return note
    """

    def view_codes(self, helper):
        findings = self.run_checks({"shop/views.py": self.VIEW.format(helper=helper)},
                                   base={"shop/settings.py": SETTINGS, "shop/models.py": SPACE_MODELS,
                                         "shop/access.py": self.ACCESS})
        return self.codes(findings, "shop/views.py")

    def test_open_view_that_reads_an_object_is_reported(self):
        self.assertIn("ALLOW_ANY", self.view_codes("get_note"), self.output)

    def test_helper_that_tests_a_permission_without_refusing_is_reported(self):
        self.assertIn("ALLOW_ANY", self.view_codes("load_note"), self.output)

    def test_handler_that_checks_the_permission_first_is_not_reported(self):
        self.assertNotIn("ALLOW_ANY", self.view_codes("get_and_check_note"), self.output)


class SmallCodesTest(ReviewCase):
    def setUp(self):
        super().setUp()
        saved = os.environ.get("REVIEW_ALL_CODES")
        os.environ["REVIEW_ALL_CODES"] = "on"   # VALIDATOR_CHECKS_NOTHING is off by default: this class tests detection
        self.addCleanup(lambda: os.environ.pop("REVIEW_ALL_CODES") if saved is None
                        else os.environ.__setitem__("REVIEW_ALL_CODES", saved))

    FORM = """
    from django import forms


    class LanguageForm(forms.Form):
        lang = forms.CharField()

        def clean_lang(self):
            return {value}
    """

    def test_clean_hook_that_returns_its_value_as_it_came_is_reported(self):
        findings = self.run_checks({"shop/forms.py": self.FORM.format(value='self.cleaned_data["lang"]')})
        self.assertIn("VALIDATOR_CHECKS_NOTHING", self.codes(findings, "shop/forms.py"), self.output)

    def test_clean_hook_that_shapes_the_value_is_not_reported(self):
        findings = self.run_checks({"shop/forms.py": self.FORM.format(value='[self.cleaned_data["lang"]]')})
        self.assertNotIn("VALIDATOR_CHECKS_NOTHING", self.codes(findings, "shop/forms.py"), self.output)

    TASK = """
    from shop.celery import app
    from shop.errors import BusyError


    @app.task(bind=True, max_retries=None)
    def sync_item(task, item_id):
        try:
            return item_id
        except {caught} as error:
            raise task.retry(exc=error, countdown=60)
    """

    ERRORS = {"shop/errors.py": "class BusyError(Exception):\n    pass\n"}   # a lock is held: it passes

    def test_task_that_retries_any_error_for_ever_is_reported(self):
        findings = self.run_checks({"shop/tasks.py": self.TASK.format(caught="Exception")}, base=self.ERRORS)
        self.assertIn("UNBOUNDED_RETRY", self.codes(findings, "shop/tasks.py"), self.output)

    def test_task_that_retries_only_a_named_error_is_not_reported(self):
        findings = self.run_checks({"shop/tasks.py": self.TASK.format(caught="BusyError")}, base=self.ERRORS)
        self.assertNotIn("UNBOUNDED_RETRY", self.codes(findings, "shop/tasks.py"), self.output)

    def test_return_that_keeps_one_of_its_old_kinds_is_not_a_change(self):
        base = """
        from shop.models import Item


        def duplicates(item):
            if item.name:
                return []
            return Item.objects.filter(name=item.name)


        def count_duplicates(item):
            return len(duplicates(item))
        """
        change = base.replace("return []", "return Item.objects.none()")
        findings = self.run_checks({"shop/service.py": change}, base={"shop/models.py": MODELS, "shop/service.py": base})
        self.assertNotIn("CHANGED_RETURN", self.codes(findings, "shop/service.py"), self.output)


if __name__ == "__main__":
    unittest.main()
