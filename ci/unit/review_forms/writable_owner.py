"""Forms of WRITABLE_OWNER sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked # <- is flagged)."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

MODELS = '''from ansible_base.rbac.models import AbstractTeam
from django.conf import settings
from django.db import models


class Note(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    text = models.TextField()


class Memo(models.Model):
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    text = models.TextField()


class Team(AbstractTeam):
    description = models.TextField()


class Board(models.Model):
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    title = models.TextField()
'''
VIEWS = '''from rest_framework import viewsets

from notes.models import Note
from notes.serializers import NoteSerializer


class NoteViewSet(viewsets.ModelViewSet):
    queryset = Note.objects.all()
    serializer_class = NoteSerializer
'''
# where the project decides by the field, a router, and views that fill the forms
MINE = '''from django.shortcuts import render
from rest_framework import routers

from notes import views
from notes.forms import NoteForm
from notes.models import Board, Note

router = routers.DefaultRouter()
router.register("notes", views.NoteViewSet)


def my_notes(request):
    return render(request, "mine.html", {"notes": Note.objects.filter(user=request.user), "boards": Board.objects.filter(created_by=request.user)})


def start(request):
    Note.objects.create(user=request.user, text="first")
    return render(request, "start.html")


def add_note(request):
    form = NoteForm(request.POST)
    if form.is_valid():
        form.save()
    return render(request, "add.html", {"form": form})
'''
SUPPORT_FILES = {"notes/__init__.py": "", "notes/fields.py": "from rest_framework import serializers\n\n\nclass OwnerField(serializers.HiddenField):\n    pass\n", "notes/models.py": MODELS, "notes/views.py": VIEWS, "notes/urls.py": MINE}
HEAD = "from rest_framework import serializers\n\nfrom notes.models import Note\n\n\n"
FORM_HEAD = "from django import forms\n\nfrom notes.models import Note\n\n\n"

FORMS = [
    Form("WRITABLE_OWNER/serializer-owner-field", "naming: user in Meta.fields", FLAGGED, HEAD +
         "class NoteSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Note\n"
         "        fields = ['text', 'user']  # <-\n", "notes/serializers.py"),
    Form("WRITABLE_OWNER/serializer-owner-field", "arguments: read_only_fields", NOT_FLAGGED, HEAD +
         "class NoteSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Note\n"
         "        fields = ['text', 'user']\n        read_only_fields = ['user']\n", "notes/serializers.py"),
    Form("WRITABLE_OWNER/serializer-owner-field", "binding: HiddenField CurrentUserDefault", NOT_FLAGGED, HEAD +
         "class NoteSerializer(serializers.ModelSerializer):\n"
         "    user = serializers.HiddenField(default=serializers.CurrentUserDefault())\n\n"
         "    class Meta:\n        model = Note\n        fields = ['text', 'user']\n", "notes/serializers.py"),
    Form("WRITABLE_OWNER/serializer-owner-field", "receiver: created_by of a model the project declares", FLAGGED,
         "from rest_framework import serializers\n\nfrom notes.models import Board\n\n\n"
         "class NoteSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Board\n"
         "        fields = ['title', 'created_by']  # <-\n", "notes/serializers.py"),
    Form("WRITABLE_OWNER/serializer-owner-field", "receiver: created_by that a library parent model declares",
         NOT_FLAGGED, "from rest_framework import serializers\n\nfrom notes.models import Team\n\n\n"
         "class NoteSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Team\n"
         "        fields = ['description', 'created_by']\n", "notes/serializers.py"),
    Form("WRITABLE_OWNER/form-owner-field", "naming: ModelForm", FLAGGED, FORM_HEAD +
         "class NoteForm(forms.ModelForm):\n    class Meta:\n        model = Note\n"
         "        fields = ['text', 'user']  # <-\n", "notes/forms.py"),
    Form("WRITABLE_OWNER/form-owner-field", "binding: the view finds the row by its owner, the form still writes another one", FLAGGED,
         "from django import forms\nfrom django.contrib.auth.decorators import login_required\nfrom django.shortcuts import get_object_or_404, redirect\n\n"
         "from notes.models import Note\n\n\nclass NoteForm(forms.ModelForm):\n    class Meta:\n        model = Note\n        fields = '__all__'  # <-\n\n\n"
         "@login_required\ndef edit(request, pk):\n    note = get_object_or_404(Note, pk=pk, user=request.user)\n    form = NoteForm(request.POST, instance=note)\n"
         "    if form.is_valid():\n        form.save()\n    return redirect('/')\n", "notes/pages.py"),
    Form("WRITABLE_OWNER/form-owner-field", "wrapping: admin form", NOT_FLAGGED, FORM_HEAD +
         "class NoteAdminForm(forms.ModelForm):\n    class Meta:\n        model = Note\n"
         "        fields = ['text', 'user']\n", "notes/admin.py"),
    Form("WRITABLE_OWNER/form-owner-field", "arguments: fields = '__all__' and exclude", NOT_FLAGGED, FORM_HEAD +
         "class NoteForm(forms.ModelForm):\n    class Meta:\n        model = Note\n        fields = '__all__'\n        exclude = ['user']\n", "notes/forms_exclude.py"),
    Form("WRITABLE_OWNER/serializer-owner-field", "inheritance: a hidden field class of the project", NOT_FLAGGED, HEAD.replace("from notes", "from notes.fields import OwnerField\nfrom notes") +
         "class NoteSerializer(serializers.ModelSerializer):\n    user = OwnerField()\n\n"
         "    class Meta:\n        model = Note\n        fields = ['text', 'user']\n", "notes/serializers.py"),
    Form("WRITABLE_OWNER/serializer-owner-field", "naming: StringRelatedField", NOT_FLAGGED, HEAD +
         "class NoteSerializer(serializers.ModelSerializer):\n    user = serializers.StringRelatedField()\n\n"
         "    class Meta:\n        model = Note\n        fields = ['text', 'user']\n", "notes/serializers.py"),
    Form("WRITABLE_OWNER/owner-not-proven", "receiver: nothing in the project asks about the author", FLAGGED,
         "from rest_framework import serializers\n\nfrom notes.models import Memo\n\n\n"
         "class NoteSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Memo\n"
         "        fields = ['text', 'author']  # <-\n", "notes/serializers.py"),
    Form("WRITABLE_OWNER/owner-not-proven", "binding: save() puts the one who asks", FLAGGED, HEAD +
         "class NoteSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Note\n        fields = ['text', 'user']  # <-\n\n"
         "    def save(self, **kwargs):\n        return super().save(user=self.context['request'].user, **kwargs)\n", "notes/serializers.py"),
    Form("WRITABLE_OWNER/owner-not-proven", "binding: create() writes the field itself", NOT_FLAGGED, HEAD +
         "class NoteSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Note\n        fields = ['text', 'user']\n\n"
         "    def create(self, data):\n        data['user'] = self.context['request'].user\n        return super().create(data)\n", "notes/serializers.py"),
    Form("WRITABLE_OWNER/owner-not-proven", "binding: the view writes another table with the same field", FLAGGED,
         "from rest_framework import serializers, viewsets\n\nfrom notes.models import Memo, Note\n\n\n"
         "class NoteSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Note\n        fields = ['text', 'user']  # <-\n\n\n"
         "class NoteViewSet(viewsets.ModelViewSet):\n    serializer_class = NoteSerializer\n    queryset = Note.objects.all()\n\n"
         "    def perform_create(self, serializer):\n        serializer.save()\n        Memo.objects.create(user=self.request.user)\n", "notes/api.py"),
]

AXES = {
    "WRITABLE_OWNER/serializer-owner-field": {
        "receiver": "n/a: the class is the receiver; bases are read by class_base_names",
        "iteration": "n/a: no loop",
        "strings": "n/a: field names are literals of Meta.fields",
        "wrapping": "n/a: output-only serializers are found by is_output_only_serializer (forms of ALL_FIELDS)",
        "async": "n/a: DRF serializers are sync",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: DRF is Python only",
    },
    "WRITABLE_OWNER/form-owner-field": {
        "receiver": "n/a: the class is the receiver",
        "arguments": "n/a: the arguments forms are those of serializer-owner-field (read-only lists)",
        "iteration": "n/a: no loop",
        "binding": "n/a: forms of serializer-owner-field",
        "strings": "n/a: field names are literals of Meta.fields",
        "async": "n/a: Django forms are sync",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: Django forms are Python only",
    },
    "WRITABLE_OWNER/owner-not-proven": {
        "naming": "n/a: forms of serializer-owner-field",
        "arguments": "n/a: forms of serializer-owner-field",
        "iteration": "n/a: no loop",
        "strings": "n/a: field names are literals of Meta.fields",
        "wrapping": "n/a: forms of serializer-owner-field",
        "async": "n/a: DRF serializers are sync",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: DRF is Python only",
    },
}
