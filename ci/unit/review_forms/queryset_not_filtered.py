"""Forms of QUERYSET_NOT_FILTERED sub-rules: data for ci/unit/test_review_checks__forms.py (# <- marks the flagged line)."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

MODELS = '''from django.conf import settings
from django.db import models


class Note(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    text = models.TextField()
'''
PERMISSIONS = '''from rest_framework.permissions import BasePermission


class IsNoteOwner(BasePermission):
    def has_object_permission(self, request, view, obj):
        return obj.user == request.user
'''
SERIALIZERS = '''from rest_framework import serializers

from notes.models import Note


class NoteSerializer(serializers.ModelSerializer):
    class Meta:
        model = Note
        fields = ["id", "text"]
'''
SUPPORT_FILES = {"notes/__init__.py": "", "notes/models.py": MODELS, "notes/permissions.py": PERMISSIONS,
                 "notes/serializers.py": SERIALIZERS}
HEAD = ("from rest_framework import generics, viewsets\nfrom rest_framework.response import Response\n\n"
        "from notes.models import Note\nfrom notes.permissions import IsNoteOwner\n"
        "from notes.serializers import NoteSerializer\n\n\n")
PATH = "notes/views.py"

FORMS = [
    Form("QUERYSET_NOT_FILTERED/list-not-scoped", "naming: ListAPIView", FLAGGED, HEAD +
         "class NoteList(generics.ListAPIView):\n    queryset = Note.objects.all()  # <-\n"
         "    serializer_class = NoteSerializer\n", PATH),
    Form("QUERYSET_NOT_FILTERED/list-not-scoped", "receiver: ReadOnlyModelViewSet", FLAGGED, HEAD +
         "class NoteViewSet(viewsets.ReadOnlyModelViewSet):\n    queryset = Note.objects.all()  # <-\n"
         "    serializer_class = NoteSerializer\n    permission_classes = [IsNoteOwner]\n", PATH),
    Form("QUERYSET_NOT_FILTERED/list-not-scoped", "wrapping: get_queryset filters by the user", NOT_FLAGGED, HEAD +
         "class NoteList(generics.ListAPIView):\n    queryset = Note.objects.all()\n    serializer_class = NoteSerializer\n\n"
         "    def get_queryset(self):\n        return Note.objects.filter(user=self.request.user)\n", PATH),
    Form("QUERYSET_NOT_FILTERED/list-not-scoped", "receiver: detail view with has_object_permission", NOT_FLAGGED, HEAD +
         "class NoteDetail(generics.RetrieveUpdateDestroyAPIView):\n    queryset = Note.objects.all()\n"
         "    serializer_class = NoteSerializer\n    permission_classes = [IsNoteOwner]\n", PATH),
    Form("QUERYSET_NOT_FILTERED/list-not-scoped", "binding: get() never reads the queryset", NOT_FLAGGED, HEAD +
         "class NoteInvite(generics.RetrieveAPIView):\n    queryset = Note.objects.all()\n\n"
         "    def get(self, request, *args, **kwargs):\n        return Response({'user': request.user.pk})\n", PATH),
    Form("QUERYSET_NOT_FILTERED/list-not-scoped", "wrapping: a mixin of the project restricts rows in initial()",
         NOT_FLAGGED, HEAD +
         "class RestrictedQuerysetMixin:\n    def initial(self, request, *args, **kwargs):\n"
         "        super().initial(request, *args, **kwargs)\n"
         "        self.queryset = self.queryset.restrict(request.user, 'view')\n\n\n"
         "class ProjectModelViewSet(RestrictedQuerysetMixin, viewsets.ModelViewSet):\n    pass\n\n\n"
         "class NoteViewSet(ProjectModelViewSet):\n    queryset = Note.objects.all()\n"
         "    serializer_class = NoteSerializer\n", PATH),
    Form("QUERYSET_NOT_FILTERED/list-not-scoped", "wrapping: a mixin's get_queryset uses get_objects_for_user",
         NOT_FLAGGED, HEAD +
         "from guardian.shortcuts import get_objects_for_user\n\n\n"
         "class PermittedObjectsMixin:\n    def get_queryset(self):\n"
         "        return get_objects_for_user(self.request.user, 'notes.view_note', super().get_queryset())\n\n\n"
         "class NoteViewSet(PermittedObjectsMixin, viewsets.ReadOnlyModelViewSet):\n    queryset = Note.objects.all()\n"
         "    serializer_class = NoteSerializer\n", PATH),
    Form("QUERYSET_NOT_FILTERED/list-not-scoped", "wrapping: a mixin's get_queryset only adds select_related",
         FLAGGED, HEAD +
         "class FastQuerysetMixin:\n    def get_queryset(self):\n"
         "        return super().get_queryset().select_related('user')\n\n\n"
         "class NoteViewSet(FastQuerysetMixin, viewsets.ReadOnlyModelViewSet):\n    queryset = Note.objects.all()  # <-\n"
         "    serializer_class = NoteSerializer\n", PATH),
]

AXES = {
    "QUERYSET_NOT_FILTERED/list-not-scoped": {
        "arguments": "n/a: a class attribute; filter()/exclude() in it count as filtered",
        "iteration": "n/a: DRF iterates the rows itself",
        "strings": "n/a: no text is built",
        "async": "n/a: DRF views are sync",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: DRF is Python only",
    },
}
