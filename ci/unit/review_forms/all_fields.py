"""Forms of ALL_FIELDS sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked # <- is flagged)."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

MODELS = '''from django.conf import settings
from django.db import models


class Note(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    text = models.TextField()


class Folder(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)


class Entry(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, editable=False)
    folder = models.ForeignKey(Folder, on_delete=models.CASCADE)
    text = models.TextField()
'''
VIEWS = '''from rest_framework import viewsets

from notes.models import Entry, Note
from notes.serializers import EntrySerializer, NoteSerializer


class NoteViewSet(viewsets.ModelViewSet):
    queryset = Note.objects.all()
    serializer_class = NoteSerializer


class EntryViewSet(viewsets.ModelViewSet):
    queryset = Entry.objects.all()
    serializer_class = EntrySerializer
'''
SUPPORT_FILES = {"notes/__init__.py": "", "notes/models.py": MODELS, "notes/views.py": VIEWS}
HEAD = "from rest_framework import serializers\n\nfrom notes.models import Entry, Note\n\n\n"
PATH = "notes/serializers.py"

FORMS = [
    Form("ALL_FIELDS/model-serializer-all", "naming: ModelSerializer", FLAGGED, HEAD +
         "class NoteSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Note\n"
         "        fields = '__all__'  # <-\n", PATH),
    Form("ALL_FIELDS/model-serializer-all", "strings: double quotes", FLAGGED, HEAD +
         "class NoteSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Note\n"
         "        fields = \"__all__\"  # <-\n", PATH),
    Form("ALL_FIELDS/model-serializer-all", "receiver: plain Serializer", NOT_FLAGGED, HEAD +
         "class NoteSerializer(serializers.Serializer):\n    class Meta:\n        model = Note\n"
         "        fields = '__all__'\n", PATH),
    Form("ALL_FIELDS/model-serializer-all", "wrapping: read_only_fields cover the owner", NOT_FLAGGED, HEAD +
         "class NoteSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Note\n"
         "        fields = '__all__'\n        read_only_fields = ['user']\n", PATH),
    Form("ALL_FIELDS/model-serializer-all", "binding: owner declared editable=False, a link inside the account",
         NOT_FLAGGED, HEAD + "class EntrySerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Entry\n"
         "        fields = '__all__'\n", PATH),
    Form('ALL_FIELDS/model-serializer-all', 'binding: soft delete field of a shared base model writable', NOT_FLAGGED, "from django.conf import settings\nfrom django.db import models\nfrom rest_framework import serializers, viewsets\n\n\nclass SoftDeleteModel(models.Model):\n    deleted_at = models.DateTimeField(null=True)\n\n    class Meta:\n        abstract = True\n\n\nclass Thing0(SoftDeleteModel):\n    name = models.TextField()\n\n\nclass Thing1(SoftDeleteModel):\n    name = models.TextField()\n\n\nclass Thing2(SoftDeleteModel):\n    name = models.TextField()\n\n\nclass Thing3(SoftDeleteModel):\n    name = models.TextField()\n\n\nclass Thing4(SoftDeleteModel):\n    name = models.TextField()\n\n\nclass Card(SoftDeleteModel):\n    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)\n    text = models.TextField()\n\n\nclass CardSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Card\n        fields = '__all__'\n        read_only_fields = ['user']\n\n\nclass CardViewSet(viewsets.ModelViewSet):\n    queryset = Card.objects.all()\n    serializer_class = CardSerializer\n", 'notes/cards_{n}.py'),
    Form('ALL_FIELDS/model-serializer-all', 'binding: owner writable beside the soft delete field', FLAGGED, "from django.conf import settings\nfrom django.db import models\nfrom rest_framework import serializers, viewsets\n\n\nclass SoftDeleteModel(models.Model):\n    deleted_at = models.DateTimeField(null=True)\n\n    class Meta:\n        abstract = True\n\n\nclass Thing0(SoftDeleteModel):\n    name = models.TextField()\n\n\nclass Thing1(SoftDeleteModel):\n    name = models.TextField()\n\n\nclass Thing2(SoftDeleteModel):\n    name = models.TextField()\n\n\nclass Thing3(SoftDeleteModel):\n    name = models.TextField()\n\n\nclass Thing4(SoftDeleteModel):\n    name = models.TextField()\n\n\nclass Card(SoftDeleteModel):\n    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)\n    text = models.TextField()\n\n\nclass CardSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Card\n        fields = '__all__'  # <-\n\n\nclass CardViewSet(viewsets.ModelViewSet):\n    queryset = Card.objects.all()\n    serializer_class = CardSerializer\n", 'notes/cards_{n}.py'),
]

AXES = {
    "ALL_FIELDS/model-serializer-all": {
        "arguments": "n/a: a class attribute, no call",
        "iteration": "n/a: no loop",
        "async": "n/a: DRF serializers are sync",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: DRF is Python only",
    },
}
