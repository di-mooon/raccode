"""Forms of ALLOW_ANY sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked # <- is flagged)."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

MODELS = '''from django.conf import settings
from django.db import models


class Note(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    text = models.TextField()
    share_slug = models.SlugField()


class Language(models.Model):
    code = models.CharField(max_length=8)
'''
SUPPORT_FILES = {"notes/__init__.py": "", "notes/models.py": MODELS}
HEAD = ("from rest_framework import permissions\nfrom rest_framework.decorators import api_view, permission_classes\n"
        "from rest_framework.permissions import AllowAny\nfrom rest_framework.response import Response\n"
        "from rest_framework.views import APIView\n\nfrom notes.models import Language, Note\n\n\n")
PATH = "notes/views.py"
OPEN_SETTINGS = ("INSTALLED_APPS = ['rest_framework', 'notes']\nROOT_URLCONF = 'notes.urls'\n"
                 "REST_FRAMEWORK = {'DEFAULT_AUTHENTICATION_CLASSES': ['rest_framework.authentication.TokenAuthentication']}\n")


def open_project(settings=OPEN_SETTINGS, view="class NoteViewSet(viewsets.ModelViewSet):  # <-\n", end="", route="notes"):
    return {"notes/settings.py": settings,
            "notes/urls.py": "from rest_framework.routers import DefaultRouter\n\nfrom notes.views import NoteViewSet\n\nrouter = DefaultRouter()\nrouter.register('" + route + "', NoteViewSet)\nurlpatterns = router.urls\n",
            "notes/api.py": "from rest_framework import serializers\n\nfrom notes.models import Note\n\n\nclass NoteSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Note\n        fields = ['text']\n",
            "notes/views.py": "from rest_framework import viewsets\n\nfrom notes.api import NoteSerializer\nfrom notes.models import Note\n\n\n" + view + "    queryset = Note.objects.all()\n    serializer_class = NoteSerializer\n" + end}


FORMS = [
    # decorator-allow-any
    Form("ALLOW_ANY/decorator-allow-any", "naming: AllowAny", FLAGGED, HEAD +
         "@api_view(['GET'])\n@permission_classes([AllowAny])  # <-\ndef notes(request, pk):\n"
         "    return Response({'text': Note.objects.get(pk=pk).text})\n", PATH),
    Form("ALLOW_ANY/decorator-allow-any", "receiver: permissions.AllowAny", FLAGGED, HEAD +
         "@api_view(['GET'])\n@permission_classes((permissions.AllowAny,))  # <-\ndef notes(request, pk):\n"
         "    return Response({'text': Note.objects.get(pk=pk).text})\n", PATH),
    Form("ALLOW_ANY/decorator-allow-any", "strings: docstring says public", NOT_FLAGGED, HEAD +
         "@api_view(['GET'])\n@permission_classes([AllowAny])\ndef notes(request, pk):\n"
         "    \"\"\"Public endpoint: anyone with the link reads the note.\"\"\"\n"
         "    return Response({'text': Note.objects.get(pk=pk).text})\n", PATH),
    Form("ALLOW_ANY/decorator-allow-any", "binding: no stored state", NOT_FLAGGED, HEAD +
         "@api_view(['GET'])\n@permission_classes([AllowAny])\ndef job_status(request, task_id):\n"
         "    return Response({'finished': True})\n", PATH),
    # class-allow-any
    Form("ALLOW_ANY/class-allow-any", "naming: class attribute", FLAGGED, HEAD +
         "class NoteView(APIView):\n    permission_classes = [AllowAny]  # <-\n\n    def get(self, request, pk):\n"
         "        return Response({'text': Note.objects.get(pk=pk).text})\n", PATH),
    Form("ALLOW_ANY/class-allow-any", "naming: login view", NOT_FLAGGED, HEAD +
         "class SessionLoginView(APIView):\n    permission_classes = [AllowAny]\n\n    def post(self, request):\n"
         "        return Response({'user': Note.objects.filter(pk=1).exists()})\n", PATH),
    Form("ALLOW_ANY/class-allow-any", "naming: webhook without a key check", FLAGGED, HEAD +
         "class PaymentWebhookView(APIView):\n    permission_classes = [AllowAny]  # <-\n\n    def post(self, request, pk):\n"
         "        Note.objects.filter(pk=pk).update(text=request.data['text'])\n        return Response(status=204)\n", PATH),
    Form("ALLOW_ANY/class-allow-any", "wrapping: webhook that checks the HMAC signature", NOT_FLAGGED,
         "import hashlib\nimport hmac\n\n" + HEAD +
         "class PaymentWebhookView(APIView):\n    permission_classes = [AllowAny]\n\n    def post(self, request, pk):\n"
         "        digest = hmac.new(b'key', request.body, hashlib.sha256).hexdigest()\n"
         "        if not hmac.compare_digest(digest, request.headers.get('X-Signature', '')):\n"
         "            return Response(status=403)\n"
         "        Note.objects.filter(pk=pk).update(text=request.data['text'])\n        return Response(status=204)\n", PATH),
    Form("ALLOW_ANY/class-allow-any", "binding: webhook header compared with a settings secret", NOT_FLAGGED,
         "from django.conf import settings\n" + HEAD +
         "class PaymentWebhookView(APIView):\n    permission_classes = [AllowAny]\n\n    def post(self, request, pk):\n"
         "        if request.headers.get('X-Token') != settings.WEBHOOK_SECRET:\n            return Response(status=403)\n"
         "        Note.objects.filter(pk=pk).update(text=request.data['text'])\n        return Response(status=204)\n", PATH),
    Form("ALLOW_ANY/class-allow-any", "naming: Public prefix alone", FLAGGED, HEAD +
         "class PublicNoteView(APIView):\n    permission_classes = [AllowAny]  # <-\n\n    def get(self, request, pk):\n"
         "        return Response({'text': Note.objects.get(pk=pk).text})\n", PATH),
    Form("ALLOW_ANY/class-allow-any", "naming: Public prefix with a share slug lookup", NOT_FLAGGED, HEAD +
         "class PublicNoteView(APIView):\n    permission_classes = [AllowAny]\n\n    def get(self, request, slug):\n"
         "        return Response({'text': Note.objects.get(share_slug=slug).text})\n", PATH),
    Form("ALLOW_ANY/empty-permission-classes", "naming: token refresh view", NOT_FLAGGED, HEAD +
         "class TokenRefreshView(APIView):\n    permission_classes = []\n\n    def post(self, request):\n"
         "        return Response({'ok': Note.objects.filter(pk=1).exists()})\n", PATH),
    Form("ALLOW_ANY/class-allow-any", "arguments: lookup by a share slug", NOT_FLAGGED, HEAD +
         "class SharedNote(APIView):\n    permission_classes = [AllowAny]\n\n    def get(self, request, slug):\n"
         "        return Response({'text': Note.objects.get(share_slug=slug).text})\n", PATH),
    Form("ALLOW_ANY/class-allow-any", "wrapping: AllowAny for some actions in get_permissions", NOT_FLAGGED, HEAD +
         "class NoteView(APIView):\n    def get_permissions(self):\n        if self.request.method == 'GET':\n"
         "            permission_classes = [AllowAny]\n        else:\n"
         "            permission_classes = [permissions.IsAuthenticated]\n"
         "        return [permission() for permission in permission_classes]\n\n    def get(self, request, pk):\n"
         "        return Response({'text': Note.objects.get(pk=pk).text})\n", PATH),
    Form("ALLOW_ANY/class-allow-any", "receiver: reference rows of nobody", NOT_FLAGGED, HEAD +
         "class LanguageView(APIView):\n    permission_classes = [AllowAny]\n\n    def get(self, request):\n"
         "        return Response(list(Language.objects.values_list('code', flat=True)))\n", PATH),
    Form("ALLOW_ANY/class-allow-any", "strings: own authentication by the Authorization header", NOT_FLAGGED, HEAD +
         "class NoteView(APIView):\n    permission_classes = [AllowAny]\n\n    def get(self, request, pk):\n"
         "        key = request.headers.get('Authorization', '')\n"
         "        return Response({'text': Note.objects.get(pk=pk, user__auth_token__key=key).text})\n", PATH),
    # empty-permission-classes
    Form("ALLOW_ANY/empty-permission-classes", "naming: empty list", FLAGGED, HEAD +
         "class NoteView(APIView):\n    permission_classes = []  # <-\n\n    def get(self, request, pk):\n"
         "        return Response({'text': Note.objects.get(pk=pk).text})\n", PATH),
    Form("ALLOW_ANY/empty-permission-classes", "naming: empty tuple", FLAGGED, HEAD +
         "class NoteView(APIView):\n    permission_classes = ()  # <-\n\n    def get(self, request, pk):\n"
         "        return Response({'text': Note.objects.get(pk=pk).text})\n", PATH),
    Form("ALLOW_ANY/empty-permission-classes", "strings: comment says deliberately", NOT_FLAGGED, HEAD +
         "class NoteView(APIView):\n    # deliberately empty: the parent view checks access before it calls this one\n"
         "    permission_classes = []\n\n    def get(self, request, pk):\n"
         "        return Response({'text': Note.objects.get(pk=pk).text})\n", PATH),
    # no-default-permission
    Form("ALLOW_ANY/no-default-permission", "binding: a view that deletes, no default in the settings", FLAGGED, open_project(), "notes/views.py"),
    Form("ALLOW_ANY/no-default-permission", "binding: the settings have the default", NOT_FLAGGED, open_project(settings=OPEN_SETTINGS.replace(
        "'DEFAULT_AUTH", "'DEFAULT_PERMISSION_CLASSES': ['rest_framework.permissions.IsAuthenticated'], 'DEFAULT_AUTH")), "notes/views.py"),
    Form("ALLOW_ANY/no-default-permission", "receiver: a base class closes it", NOT_FLAGGED, open_project(
        view="from rest_framework.permissions import IsAuthenticated\n\n\nclass Closed(viewsets.ModelViewSet):\n    permission_classes = [IsAuthenticated]\n\n\nclass NoteViewSet(Closed):\n"), "notes/views.py"),
    Form("ALLOW_ANY/no-default-permission", "wrapping: initial() asks who comes", NOT_FLAGGED, open_project(
        end="\n    def initial(self, request, *args, **kwargs):\n        ask(request)\n        super().initial(request, *args, **kwargs)\n"), "notes/views.py"),
    Form("ALLOW_ANY/no-default-permission", "naming: the route is public by its name", NOT_FLAGGED, open_project(route="public-notes"), "notes/views.py"),
    Form("ALLOW_ANY/no-default-permission", "receiver: a view that only reads and shows nothing about people", NOT_FLAGGED, open_project(
        view="class NoteViewSet(viewsets.ReadOnlyModelViewSet):\n"), "notes/views.py"),
    Form("ALLOW_ANY/no-default-permission", "binding: nobody signs in anywhere", NOT_FLAGGED, open_project(settings="INSTALLED_APPS = ['rest_framework', 'notes']\nROOT_URLCONF = 'notes.urls'\n"), "notes/views.py"),
]

AXES = {
    "ALLOW_ANY/no-default-permission": {
        "arguments": "n/a: a missing attribute has no arguments",
        "iteration": "n/a: a class stands outside of loops",
        "strings": "n/a: a missing attribute has no text",
        "async": "n/a: Django REST framework views have no async form",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "ALLOW_ANY/decorator-allow-any": {
        "arguments": "n/a: the list given to the decorator is the form (forms naming, receiver)",
        "iteration": "n/a: no loop",
        "wrapping": "n/a: the decorator is the wrapping",
        "async": "n/a: DRF function views are sync",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: DRF is Python only",
    },
    "ALLOW_ANY/class-allow-any": {
        "iteration": "n/a: no loop",
        "async": "n/a: DRF views are sync",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: DRF is Python only",
    },
    "ALLOW_ANY/empty-permission-classes": {
        "receiver": "n/a: the receiver forms are those of class-allow-any (one public_endpoint_evidence helper)",
        "arguments": "n/a: an empty list has no arguments",
        "iteration": "n/a: no loop",
        "binding": "n/a: forms of class-allow-any",
        "wrapping": "n/a: forms of class-allow-any",
        "async": "n/a: DRF views are sync",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: DRF is Python only",
    },
}
